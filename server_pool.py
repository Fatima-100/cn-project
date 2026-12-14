"""V2 bounded thread-pool exam server (Task C10, optional).

Demonstrates why a bounded ThreadPoolExecutor starves new clients under
long-lived persistent connections: once `max_workers` clients stay connected,
client `max_workers + 1` queues indefinitely until a worker is released.
"""

from __future__ import annotations

import argparse
import logging
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import protocol
import session as session_mod
import store as store_mod

logger = logging.getLogger("exam.server_pool")


class BoundedPoolExamServer:
    """Bounded thread-pool server reusing Member B's protocol/session/store."""

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        port: int = 9000,
        max_workers: int = 64,
        db_path: str = "exam_v2.db",
        paper_path: str | Path | None = None,
        backlog: int = 1024,
        nodelay: bool = True,
    ) -> None:
        self.host = host
        self.port = port
        self.max_workers = max_workers
        self.backlog = backlog
        self.nodelay = nodelay
        self._store = store_mod.AnswerStore(db_path)
        self._sessions = session_mod.SessionManager(db_path=db_path)
        self._paper_bytes = (
            Path(paper_path).read_bytes()
            if paper_path and Path(paper_path).exists()
            else b"EXAM QUESTION PAPER\n" * 10_000
        )
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="v2-worker")
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._accept_thread: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        if self._sock is None:
            return self.port
        return int(self._sock.getsockname()[1])

    def start(self) -> None:
        self._stop.clear()
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.host, self.port))
        s.listen(self.backlog)
        s.settimeout(0.2)
        self._sock = s
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()
        logger.info(
            "V2 bounded-pool server listening on %s:%d (max_workers=%d)",
            self.host,
            self.bound_port,
            self.max_workers,
        )

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, addr = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            if self.nodelay:
                try:
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
            # Pinned worker model: each persistent socket consumes one pool slot
            self._pool.submit(self._handle_conn, conn, addr)

    def _handle_conn(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        # Delegate directly to the shared protocol framing loop
        dec = protocol.FrameDecoder()
        bound_session: str | None = None
        conn.settimeout(30.0)
        try:
            while not self._stop.is_set():
                try:
                    data = conn.recv(4096)
                except TimeoutError:
                    break
                if not data:
                    break
                for msg in dec.feed(data):
                    mtype = str(msg.get("type", "")).upper()
                    if mtype == "LOGIN":
                        sess = self._sessions.create(str(msg["student_id"]))
                        bound_session = sess.token
                        rem = self._sessions.remaining(sess.token)
                        conn.sendall(
                            protocol.encode("LOGIN_OK", {"session": sess.token, "remaining": rem})
                        )
                    elif mtype == "HEARTBEAT":
                        tok = str(msg.get("session", bound_session or ""))
                        rem = self._sessions.remaining(tok)
                        conn.sendall(protocol.encode("ACK", {"remaining": rem}))
                    elif mtype == "SAVE":
                        tok = str(msg.get("session", bound_session or ""))
                        fut = self._store.save(
                            tok, str(msg["qid"]), int(msg["seq"]), str(msg.get("answer", ""))
                        )
                        fut.result()
                        rem = self._sessions.remaining(tok)
                        conn.sendall(
                            protocol.encode("ACK", {"seq": int(msg["seq"]), "remaining": rem})
                        )
                    elif mtype == "SUBMIT":
                        tok = str(msg.get("session", bound_session or ""))
                        fut = self._store.mark_submitted(tok, int(msg["seq"]))
                        fut.result()
                        rem = self._sessions.remaining(tok)
                        conn.sendall(
                            protocol.encode(
                                "ACK", {"seq": int(msg["seq"]), "remaining": rem, "final": True}
                            )
                        )
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._accept_thread is not None:
            self._accept_thread.join(timeout=2.0)
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._store.close()
        if hasattr(self._sessions, "close"):
            self._sessions.close()


def run_server(host: str = "0.0.0.0", port: int = 9000, max_workers: int = 64) -> None:
    srv = BoundedPoolExamServer(host=host, port=port, max_workers=max_workers)
    srv.start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="V2 bounded thread-pool exam server")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--max-workers", type=int, default=64)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    run_server(host=a.host, port=a.port, max_workers=a.max_workers)
