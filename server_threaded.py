"""V1 thread-per-connection baseline exam server.

Owner: Member B (Task B5).

One OS thread per client connection with blocking sockets. It speaks the same protocol as
the V3 asyncio server, uses the same SessionManager and AnswerStore, and sends the ACK for
SAVE and SUBMIT only after the store's Future says the data is durably committed.

Run:  python server_threaded.py --port 9000 --db exam.db --paper data/paper.txt
Sessions are persisted next to the answers in "<db>.sessions".
"""

from __future__ import annotations

import argparse
import logging
import socket
import threading
from pathlib import Path
from typing import Any

import auth
import protocol
import session as session_mod
import store as store_mod


def _sequence(value: Any, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value < 2**63:
        raise ValueError("sequence must be an exact, bounded integer")
    return value

logger = logging.getLogger("exam.server_threaded")

DEFAULT_PAPER = b"EXAM QUESTION PAPER\n" * 10_000  # about 200 KB


class ThreadedExamServer:
    """Accept loop plus one handler thread per connection."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 9000,
        *,
        db: str = "exam.db",
        paper: bytes = DEFAULT_PAPER,
        nodelay: bool = True,
        read_timeout_s: float = 90.0,
        pre_login_timeout_s: float = 10.0,
        backlog: int = 1024,
        students: dict[str, str] | None = None,
        flush_mode: str = "group",
    ) -> None:
        self.host, self.port = host, port
        self.nodelay = nodelay
        self.read_timeout_s = read_timeout_s
        self.pre_login_timeout_s = pre_login_timeout_s
        self.backlog = backlog
        self.students = students
        self.sessions = session_mod.SessionManager(db_path=db + ".sessions")
        self.store = store_mod.AnswerStore(db)
        self.store.set_flush_mode(flush_mode)
        self.sessions.reconcile_submitted(self.store.submitted_tokens())
        self._paper_wire = b"".join(
            protocol.encode("PAPER_CHUNK", chunk) for chunk in protocol.chunk_paper(paper)
        )
        self._listener: socket.socket | None = None
        self._stopping = threading.Event()

    # ---------------------------------------------------------------- lifecycle
    def serve_forever(self) -> None:
        self._listener = socket.create_server((self.host, self.port), backlog=self.backlog)
        logger.info("V1 threaded server listening on %s:%d", self.host, self.port)
        try:
            while not self._stopping.is_set():
                try:
                    conn, _addr = self._listener.accept()
                except OSError:
                    break
                threading.Thread(target=self._serve_connection, args=(conn,), daemon=True).start()
        finally:
            self.stop()

    def stop(self) -> None:
        self._stopping.set()
        if self._listener is not None:
            try:
                self._listener.close()
            except OSError:
                pass
        self.store.close()
        self.sessions.close()

    # ---------------------------------------------------------------- one connection
    @staticmethod
    def _send(conn: socket.socket, msg_type: str, payload: dict[str, Any] | None = None) -> None:
        conn.sendall(protocol.encode(msg_type, payload))

    def _error(self, conn: socket.socket, code: str, text: str) -> None:
        self._send(conn, "ERR", {"code": code, "text": text})

    def _serve_connection(self, conn: socket.socket) -> None:
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1 if self.nodelay else 0)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            decoder = protocol.FrameDecoder()
            logged_in = False
            conn.settimeout(self.pre_login_timeout_s)
            while True:
                try:
                    data = conn.recv(4096)
                except TimeoutError:
                    if not logged_in:
                        self._error(conn, "PRE_LOGIN_TIMEOUT", "Login deadline exceeded")
                    return  # idle too long: close
                if not data:
                    return  # client closed
                try:
                    messages = decoder.feed(data)
                except protocol.ProtocolError as exc:
                    self._error(conn, "BAD_FRAME", str(exc))
                    return
                for msg in messages:
                    try:
                        if self._handle(conn, msg):
                            logged_in = True
                            conn.settimeout(self.read_timeout_s)
                    except store_mod.QueueFullError:
                        self._send(conn, "BUSY", {"retry_after_ms": 250})
                    except store_mod.AlreadySubmittedError:
                        self._error(conn, "ALREADY_SUBMITTED", "Exam already submitted")
        except OSError:
            pass  # peer reset, broken pipe, etc.
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _handle(self, conn: socket.socket, msg: dict[str, Any]) -> bool:
        """Handle one message. Returns True if it authenticated the connection."""
        msg_type = str(msg.get("type", "")).upper()

        if msg_type == "LOGIN":
            student_id = str(msg.get("student_id", ""))
            if not student_id:
                self._error(conn, "BAD_REQUEST", "Missing student_id")
                return False
            if not auth.credential_ok(self.students, student_id, msg.get("credential")):
                self._error(conn, "BAD_CREDENTIALS", "Wrong ID or password")
                return False
            sess = self.sessions.create(student_id)  # same student -> same session
            self._send(
                conn,
                "LOGIN_OK",
                {
                    "session": sess.token,
                    "remaining": self.sessions.remaining(sess.token),
                    "last_seq": max((q for _, q in self.store.held(sess.token)), default=0),
                },
            )
            return True

        token = str(msg.get("session", ""))

        if msg_type == "RESUME":
            if not token or self.sessions.lookup(token) is None:
                self._error(conn, "INVALID_SESSION", "Unknown session")
                return False
            try:
                last_seq = _sequence(msg.get("last_seq", 0), 0)
            except (TypeError, ValueError):
                self._error(conn, "BAD_REQUEST", "last_seq must be an integer")
                return False
            self.sessions.resume(token, last_seq)
            self._send(
                conn,
                "RESUME_OK",
                {"held": self.store.held(token), "remaining": self.sessions.remaining(token)},
            )
            return True

        # Everything else needs a valid session token.
        if not token or self.sessions.lookup(token) is None:
            self._error(conn, "UNAUTHORIZED", "Valid session required")
            return False

        if msg_type == "GET_PAPER":
            self.sessions.activate(token)
            conn.sendall(self._paper_wire)
        elif msg_type == "HEARTBEAT":
            self.sessions.activate(token)
            self._send(conn, "ACK", {"remaining": self.sessions.remaining(token)})
        elif msg_type == "SAVE":
            sess_obj = self.sessions.lookup(token)
            if (
                (sess_obj is not None and sess_obj.state == "SUBMITTED")
                or self.store.is_submitted(token)
            ):
                self._error(conn, "ALREADY_SUBMITTED", "Exam already submitted")
                return False
            if self.sessions.remaining(token) <= 0:
                self._error(conn, "TIME_UP", "Exam time is over")
                return False
            try:
                seq, qid = _sequence(msg["seq"]), msg["qid"]
                answer = str(msg.get("answer", ""))
                if not isinstance(qid, str) or not qid.strip():
                    raise ValueError("bad seq or qid")
            except (KeyError, TypeError, ValueError):
                self._error(conn, "BAD_REQUEST", "SAVE needs integer seq >= 1 and qid")
                return False
            self.sessions.activate(token)
            self.store.save(token, qid, seq, answer).result()  # ACK only after durable commit
            self._send(conn, "ACK", {"seq": seq, "remaining": self.sessions.remaining(token)})
        elif msg_type == "SUBMIT":
            try:
                seq = _sequence(msg["seq"])
            except (KeyError, TypeError, ValueError):
                self._error(conn, "BAD_REQUEST", "SUBMIT needs an integer seq")
                return False
            self.store.mark_submitted(token, seq).result()  # durable before the final ACK
            self.sessions.mark_submitted_after_commit(token)
            self._send(
                conn,
                "ACK",
                {"seq": seq, "remaining": self.sessions.remaining(token), "final": True},
            )
        else:
            self._error(conn, "UNKNOWN_TYPE", f"Unsupported message type: {msg_type}")
        return False


def run_server(host: str = "0.0.0.0", port: int = 9000, **options: Any) -> None:
    """Start the V1 server and block until interrupted (extra options: see the class)."""
    server = ThreadedExamServer(host, port, **options)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.stop()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="V1 thread-per-connection exam server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--db", default="exam.db", help="answers DB (sessions: <db>.sessions)")
    parser.add_argument("--paper", default=None, help="paper file (default data/paper.txt)")
    parser.add_argument("--no-nodelay", action="store_true", help="Disable TCP_NODELAY")
    parser.add_argument("--read-timeout", type=float, default=90.0)
    parser.add_argument("--pre-login-timeout", type=float, default=10.0)
    parser.add_argument("--students", default=None, help="CSV of student_id,credential")
    parser.add_argument("--flush-mode", choices=["group", "per_save"], default="group")
    return parser.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = _parse_args()
    paper_path = Path(args.paper) if args.paper else Path("data/paper.txt")
    paper_bytes = paper_path.read_bytes() if paper_path.exists() else DEFAULT_PAPER
    run_server(
        args.host,
        args.port,
        db=args.db,
        paper=paper_bytes,
        nodelay=not args.no_nodelay,
        read_timeout_s=args.read_timeout,
        pre_login_timeout_s=args.pre_login_timeout,
        students=auth.load_students(args.students) if args.students else None,
        flush_mode=args.flush_mode,
    )
