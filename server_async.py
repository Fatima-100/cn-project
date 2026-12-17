"""V3 single-process asyncio exam server (Task A7).

Features:
- Uses shared protocol, session, store, limits, and metrics interfaces (Task Book §3).
- Per-socket SO_KEEPALIVE (TCP_KEEPIDLE / TCP_KEEPINTVL / TCP_KEEPCNT),
  Linux TCP_USER_TIMEOUT, configurable TCP_NODELAY, and configurable listen backlog.
- Pre-login deadline and idle read timeout.
- Group-commit integration: ACK is sent ONLY after store.save / mark_submitted Future completes.
- NAT-aware admission control, one-connection-per-session replacement, BUSY with retry_after_ms.
- Graceful shutdown and observability metrics hooks.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
import signal
import socket
import sys
import time
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any

import auth
import protocol as protocol_mod
from limits import AdmissionController, Decision, LimitsConfig
from store import AlreadySubmittedError, QueueFullError

logger = logging.getLogger("exam.server_async")


def _parse_strict_int(value: Any, *, min_value: int) -> int:
    """Parse an integer without accepting booleans or truncating floats."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("must be an exact integer")
    if value < min_value or value >= 2**63:
        raise ValueError("integer out of range")
    return value


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 9000
    backlog: int = 1024
    nodelay: bool = True
    keepalive: bool = True
    keepidle_s: int = 60
    keepintvl_s: int = 10
    keepcnt: int = 3
    tcp_user_timeout_ms: int = 30_000
    read_timeout_s: float = 90.0
    pre_login_timeout_s: float = 10.0
    read_chunk_size: int = 4096
    paper_bytes: bytes = b"EXAM QUESTION PAPER\n" * 10_000  # ~200 KB default
    paper_chunk_size: int = protocol_mod.PAPER_CHUNK_SIZE
    students: dict[str, str] | None = None
    db_path: str = "exam.db"
    max_per_ip_connections: int = 300
    session_rate_per_sec: float = 5.0
    session_burst: float = 20.0
    max_pending_writes: int = 1024
    shutdown_timeout_s: float = 10.0
    flush_mode: str = "group"
    group_window_ms: int = 10
    max_batch: int = 100
    ip_login_rate: float = 50.0
    ip_login_burst: float = 200.0
    retain_ip_slot_after_login: bool = False


class _NullMetrics:
    """No-op fallback when metrics collector is not supplied."""

    def inc(self, name: str, delta: int = 1) -> None:
        pass

    def observe(self, name: str, value: float) -> None:
        pass

    def gauge(self, name: str, value: float) -> None:
        pass


def configure_client_socket(sock: socket.socket | None, cfg: ServerConfig) -> None:
    """Apply TCP_NODELAY, SO_KEEPALIVE, keepalive timers, and TCP_USER_TIMEOUT."""
    if sock is None:
        return
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1 if cfg.nodelay else 0)
    except OSError:
        pass

    if cfg.keepalive:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass
        for opt_name, value in (
            ("TCP_KEEPIDLE", cfg.keepidle_s),
            ("TCP_KEEPINTVL", cfg.keepintvl_s),
            ("TCP_KEEPCNT", cfg.keepcnt),
        ):
            opt = getattr(socket, opt_name, None)
            if opt is not None:
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, opt, value)
                except OSError:
                    pass

    if sys.platform.startswith("linux") and cfg.tcp_user_timeout_ms > 0:
        tcp_user_timeout = getattr(socket, "TCP_USER_TIMEOUT", 18)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, tcp_user_timeout, cfg.tcp_user_timeout_ms)
        except OSError:
            pass


class ExamAsyncServer:
    """Single-process asyncio exam server (V3)."""

    def __init__(
        self,
        *,
        session_mgr: Any,
        store: Any,
        protocol: Any = protocol_mod,
        limits: AdmissionController | None = None,
        metrics: Any | None = None,
        config: ServerConfig | None = None,
    ) -> None:
        self.config = config or ServerConfig()
        self.protocol = protocol
        self.session_mgr = session_mgr
        self.store = store
        reconcile = getattr(session_mgr, "reconcile_submitted", None)
        submitted = getattr(store, "submitted_tokens", None)
        if reconcile is not None and submitted is not None:
            reconcile(submitted())
        self.limits = limits or AdmissionController(
            LimitsConfig(pre_login_timeout_s=self.config.pre_login_timeout_s)
        )
        self.metrics = metrics or _NullMetrics()

        self._server: asyncio.Server | None = None
        self._conn_seq: int = 0
        self._connections: dict[int, asyncio.StreamWriter] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._dispatching: set[asyncio.Task[Any]] = set()
        self._closing = False

    @property
    def bound_port(self) -> int:
        if self._server is None or not self._server.sockets:
            return self.config.port
        return int(self._server.sockets[0].getsockname()[1])

    async def start(self) -> None:
        self._closing = False
        self._server = await asyncio.start_server(
            self._on_connect,
            host=self.config.host,
            port=self.config.port,
            backlog=self.config.backlog,
            reuse_address=True,
        )
        logger.info(
            "V3 asyncio server listening on %s:%d (backlog=%d, nodelay=%s)",
            self.config.host,
            self.bound_port,
            self.config.backlog,
            self.config.nodelay,
        )

    async def serve_forever(self) -> None:
        if self._server is None:
            await self.start()
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    async def stop(self) -> None:
        """Gracefully stop accepting new connections and close active handlers."""
        self._closing = True
        if self._server is not None:
            self._server.close()

        tasks = set(self._tasks)
        # Idle readers have no accepted operation to drain. Keep active handlers
        # alive until their durable write and response have completed.
        for task in tasks - self._dispatching:
            task.cancel()
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=self.config.shutdown_timeout_s)
            self.metrics.inc("shutdown_forced_handlers", len(pending))
            for task in pending:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        if self._server is not None:
            await self._server.wait_closed()
            self._server = None

    def _on_connect(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if self._closing:
            writer.close()
            return
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(
        self,
        writer: asyncio.StreamWriter,
        msg_type: str,
        payload: dict[str, Any],
    ) -> None:
        frame = self.protocol.encode(msg_type, payload)
        writer.write(frame)
        await writer.drain()

    async def _await_store_future(self, fut: Any) -> Any:
        if isinstance(fut, Future):
            return await asyncio.wrap_future(fut)
        if asyncio.isfuture(fut) or asyncio.iscoroutine(fut):
            return await fut
        return fut

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        peer = writer.get_extra_info("peername")
        peer_ip = peer[0] if peer else "unknown"

        admit = self.limits.admit_connection(peer_ip)
        if admit.decision != Decision.ALLOW:
            self.metrics.inc("connections_dropped")
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            return

        self._conn_seq += 1
        conn_id = self._conn_seq
        self._connections[conn_id] = writer
        self.metrics.inc("connections_accepted")
        self.metrics.gauge("active_connections", self.limits.active_connections)

        sock = writer.get_extra_info("socket")
        configure_client_socket(sock, self.config)

        decoder = self.protocol.FrameDecoder()
        bound_session: str | None = None
        ip_counted = True
        login_deadline = time.monotonic() + self.limits.pre_login_timeout_s

        try:
            while not self._closing:
                if bound_session is None:
                    timeout = login_deadline - time.monotonic()
                    if timeout <= 0:
                        self.metrics.inc("pre_login_timeouts")
                        await self._send(
                            writer,
                            "ERR",
                            {"code": "PRE_LOGIN_TIMEOUT", "text": "Login deadline exceeded"},
                        )
                        break
                else:
                    timeout = self.config.read_timeout_s

                try:
                    chunk = await asyncio.wait_for(
                        reader.read(self.config.read_chunk_size),
                        timeout=timeout,
                    )
                except TimeoutError:
                    if bound_session is None:
                        self.metrics.inc("pre_login_timeouts")
                        await self._send(
                            writer,
                            "ERR",
                            {"code": "PRE_LOGIN_TIMEOUT", "text": "Login deadline exceeded"},
                        )
                    else:
                        self.metrics.inc("idle_timeouts")
                    break

                if not chunk:
                    break

                try:
                    messages = decoder.feed(chunk)
                except Exception as exc:
                    self.metrics.inc("protocol_errors")
                    await self._send(
                        writer,
                        "ERR",
                        {"code": "BAD_FRAME", "text": str(exc)},
                    )
                    break

                for msg in messages:
                    if self._closing:
                        return
                    t0 = time.monotonic()
                    task = asyncio.current_task()
                    assert task is not None
                    self._dispatching.add(task)
                    self.metrics.gauge("requests_in_flight", len(self._dispatching))
                    try:
                        bound_session, keep_open = await self._dispatch(
                            msg=msg,
                            peer_ip=peer_ip,
                            conn_id=conn_id,
                            bound_session=bound_session,
                            writer=writer,
                        )
                    finally:
                        self._dispatching.discard(task)
                        self.metrics.gauge("requests_in_flight", len(self._dispatching))
                    if (bound_session is not None and ip_counted
                            and not self.config.retain_ip_slot_after_login):
                        self.limits.release_ip_slot(peer_ip)
                        ip_counted = False
                    elapsed_ms = (time.monotonic() - t0) * 1000.0
                    kind = str(msg.get("type", "")).upper()
                    known = {v.value for v in protocol_mod.MessageType}
                    kind = kind.lower() if kind in known else "unknown"
                    self.metrics.observe("request_latency_ms", elapsed_ms)
                    self.metrics.observe(f"{kind}_latency_ms", elapsed_ms)
                    if hasattr(self.store, "queue_depth"):
                        self.metrics.gauge("store_queue_depth", self.store.queue_depth)
                    if not keep_open:
                        return
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass
        finally:
            self._connections.pop(conn_id, None)
            self.limits.release_connection(
                peer_ip, session=bound_session, conn_id=conn_id, ip_counted=ip_counted
            )
            self.metrics.gauge("active_connections", self.limits.active_connections)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    def _close_stale_connection(self, old_conn_id: int | None) -> None:
        if old_conn_id is None:
            return
        old_writer = self._connections.get(old_conn_id)
        if old_writer is not None:
            self.metrics.inc("stale_connections_replaced")
            old_writer.close()

    async def _activate_session(self, token: str) -> None:
        activate = getattr(self.session_mgr, "activate", None)
        if activate is not None:
            await asyncio.to_thread(activate, token)

    async def _dispatch(
        self,
        *,
        msg: dict[str, Any],
        peer_ip: str,
        conn_id: int,
        bound_session: str | None,
        writer: asyncio.StreamWriter,
    ) -> tuple[str | None, bool]:
        msg_type = str(msg.get("type", "")).upper()
        self.metrics.inc(f"msg_{msg_type.lower()}")

        if msg_type == "LOGIN":
            student_id = str(msg.get("student_id", ""))
            if not student_id:
                await self._send(
                    writer, "ERR", {"code": "BAD_REQUEST", "text": "Missing student_id"}
                )
                return bound_session, True

            if not auth.credential_ok(self.config.students, student_id, msg.get("credential")):
                await self._send(
                    writer, "ERR", {"code": "BAD_CREDENTIALS", "text": "Wrong ID or password"}
                )
                return bound_session, True

            decision = self.limits.on_login_attempt(student_id, peer_ip)
            if decision.decision != Decision.ALLOW:
                self.metrics.inc("busy_responses")
                await self._send(writer, "BUSY", {"retry_after_ms": decision.retry_after_ms})
                return bound_session, True

            sess = await asyncio.to_thread(self.session_mgr.create, student_id)
            token = sess.token if hasattr(sess, "token") else str(sess)
            old_conn = self.limits.bind_session_connection(token, conn_id)
            self._close_stale_connection(old_conn)

            remaining = await asyncio.to_thread(self.session_mgr.remaining, token)
            held = await asyncio.to_thread(self.store.held, token)
            last_seq = max((q for _, q in held), default=0)
            await self._send(
                writer,
                "LOGIN_OK",
                {"session": token, "remaining": remaining, "last_seq": last_seq},
            )
            return token, True

        if msg_type == "RESUME":
            token = str(msg.get("session", ""))
            try:
                last_seq = _parse_strict_int(msg.get("last_seq", 0), min_value=0)
            except ValueError:
                await self._send(
                    writer,
                    "ERR",
                    {"code": "BAD_REQUEST", "text": "last_seq must be an integer >= 0"},
                )
                return bound_session, True
            if not token or await asyncio.to_thread(self.session_mgr.lookup, token) is None:
                await self._send(
                    writer, "ERR", {"code": "INVALID_SESSION", "text": "Unknown session"}
                )
                return bound_session, True

            # Priority rule: RESUME is never shed
            self.limits.admit_request(token, "RESUME")
            old_conn = self.limits.bind_session_connection(token, conn_id)
            self._close_stale_connection(old_conn)

            await asyncio.to_thread(self.session_mgr.resume, token, last_seq)
            held = await asyncio.to_thread(self.store.held, token)
            remaining = await asyncio.to_thread(self.session_mgr.remaining, token)
            await self._send(writer, "RESUME_OK", {"held": held, "remaining": remaining})
            return token, True

        # All other commands require a valid session token
        token = str(msg.get("session", bound_session or ""))
        if not token or await asyncio.to_thread(self.session_mgr.lookup, token) is None:
            await self._send(
                writer, "ERR", {"code": "UNAUTHORIZED", "text": "Valid session required"}
            )
            return bound_session, True

        admit = self.limits.admit_request(token, msg_type)
        if admit.decision != Decision.ALLOW:
            self.metrics.inc("busy_responses")
            await self._send(writer, "BUSY", {"retry_after_ms": admit.retry_after_ms})
            return bound_session, True

        if msg_type == "GET_PAPER":
            await self._activate_session(token)
            paper = self.config.paper_bytes
            chunk_sz = self.config.paper_chunk_size
            total = max(1, (len(paper) + chunk_sz - 1) // chunk_sz)
            for idx in range(total):
                raw_chunk = paper[idx * chunk_sz : (idx + 1) * chunk_sz]
                await self._send(
                    writer,
                    "PAPER_CHUNK",
                    {
                        "i": idx,
                        "n": total,
                        "data": base64.b64encode(raw_chunk).decode("ascii"),
                    },
                )
            return bound_session, True

        if msg_type == "SAVE":
            sess = await asyncio.to_thread(self.session_mgr.lookup, token)
            if (getattr(sess, "state", None) == "SUBMITTED"
                    or await asyncio.to_thread(self.store.is_submitted, token)):
                await self._send(
                    writer,
                    "ERR",
                    {"code": "ALREADY_SUBMITTED", "text": "Exam already submitted"},
                )
                return bound_session, True
            if await asyncio.to_thread(self.session_mgr.remaining, token) <= 0:
                await self._send(writer, "ERR", {"code": "TIME_UP", "text": "Exam time is over"})
                return bound_session, True

            try:
                seq = _parse_strict_int(msg["seq"], min_value=1)
                raw_qid = msg["qid"]
                if not isinstance(raw_qid, str) or not raw_qid.strip():
                    raise ValueError("qid must be a non-empty string")
                qid = raw_qid
                answer = str(msg.get("answer", ""))
            except (KeyError, TypeError, ValueError):
                await self._send(
                    writer,
                    "ERR",
                    {"code": "BAD_REQUEST", "text": "SAVE needs integer seq >= 1 and qid"},
                )
                return bound_session, True
            if hasattr(self.store, "queue_depth"):
                self.metrics.gauge("store_queue_depth", self.store.queue_depth)
            await self._activate_session(token)
            try:
                fut = self.store.save(token, qid, seq, answer)
                # Durability guarantee: ACK only after store Future completes!
                await self._await_store_future(fut)
            except AlreadySubmittedError:
                await self._send(
                    writer,
                    "ERR",
                    {"code": "ALREADY_SUBMITTED", "text": "Exam already submitted"},
                )
                return bound_session, True
            except QueueFullError:
                self.metrics.inc("busy_responses")
                await self._send(writer, "BUSY", {"retry_after_ms": 250})
                return bound_session, True
            remaining = await asyncio.to_thread(self.session_mgr.remaining, token)
            await self._send(writer, "ACK", {"seq": seq, "remaining": remaining})
            return bound_session, True

        if msg_type == "HEARTBEAT":
            await self._activate_session(token)
            remaining = await asyncio.to_thread(self.session_mgr.remaining, token)
            await self._send(writer, "ACK", {"remaining": remaining})
            return bound_session, True

        if msg_type == "SUBMIT":
            try:
                seq = _parse_strict_int(msg["seq"], min_value=1)
            except (KeyError, TypeError, ValueError):
                await self._send(
                    writer,
                    "ERR",
                    {"code": "BAD_REQUEST", "text": "SUBMIT needs integer seq >= 1"},
                )
                return bound_session, True
            try:
                fut = self.store.mark_submitted(token, seq)
                await self._await_store_future(fut)
            except QueueFullError:
                self.metrics.inc("busy_responses")
                await self._send(writer, "BUSY", {"retry_after_ms": 250})
                return bound_session, True
            mark_final = getattr(
                self.session_mgr, "mark_submitted_after_commit", self.session_mgr.mark_submitted
            )
            await asyncio.to_thread(mark_final, token)
            remaining = await asyncio.to_thread(self.session_mgr.remaining, token)
            await self._send(
                writer,
                "ACK",
                {"seq": seq, "remaining": remaining, "final": True},
            )
            return bound_session, True

        await self._send(
            writer, "ERR", {"code": "UNKNOWN_TYPE", "text": f"Unsupported message type: {msg_type}"}
        )
        return bound_session, True


async def run_server(
    host: str = "0.0.0.0",
    port: int = 9000,
    config: ServerConfig | None = None,
) -> None:
    """Start the V3 asyncio server with graceful SIGINT/SIGTERM handling."""
    import metrics as metrics_mod
    import session as session_mod
    import store as store_mod

    cfg = config or ServerConfig(host=host, port=port)
    metrics_inst: Any = metrics_mod.Metrics()
    try:
        metrics_inst.inc("server_start", 0)
    except NotImplementedError:
        logger.warning("metrics.py is still a stub; falling back to _NullMetrics")
        metrics_inst = _NullMetrics()

    answer_store = store_mod.AnswerStore(cfg.db_path, max_pending=cfg.max_pending_writes)
    answer_store.set_flush_mode(cfg.flush_mode, cfg.group_window_ms, cfg.max_batch)
    server = ExamAsyncServer(
        session_mgr=session_mod.SessionManager(db_path=cfg.db_path + ".sessions"),
        store=answer_store,
        protocol=protocol_mod,
        limits=AdmissionController(
            LimitsConfig(
                pre_login_timeout_s=cfg.pre_login_timeout_s,
                max_per_ip_connections=cfg.max_per_ip_connections,
                session_rate_per_sec=cfg.session_rate_per_sec,
                session_burst=cfg.session_burst,
                ip_login_rate_per_sec=cfg.ip_login_rate,
                ip_login_burst=cfg.ip_login_burst,
            )
        ),
        metrics=metrics_inst,
        config=cfg,
    )
    await server.start()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        await stop_event.wait()
    finally:
        await server.stop()
        for resource in (server.store, server.session_mgr):
            close_fn = getattr(resource, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception as exc:
                    logger.warning("Cleanup error on %s: %s", type(resource).__name__, exc)
        stop_metrics = getattr(server.metrics, "stop", None)
        if callable(stop_metrics):
            try:
                stop_metrics()
            except Exception as exc:
                logger.warning("Metrics stop error: %s", exc)


def _parse_args() -> ServerConfig:
    parser = argparse.ArgumentParser(description="V3 asyncio online-exam server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--backlog", type=int, default=1024)
    parser.add_argument("--no-nodelay", action="store_true", help="Disable TCP_NODELAY")
    parser.add_argument("--keepidle", type=int, default=60)
    parser.add_argument("--keepintvl", type=int, default=10)
    parser.add_argument("--keepcnt", type=int, default=3)
    parser.add_argument("--user-timeout-ms", type=int, default=30_000)
    parser.add_argument("--read-timeout", type=float, default=90.0)
    parser.add_argument("--db", default="exam.db", help="answers DB (sessions: <db>.sessions)")
    parser.add_argument("--students", default=None, help="CSV of student_id,credential")
    parser.add_argument("--max-per-ip", type=int, default=300)
    parser.add_argument("--session-rate", type=float, default=5.0)
    parser.add_argument("--session-burst", type=float, default=20.0)
    parser.add_argument("--max-pending-writes", type=int, default=1024)
    parser.add_argument("--shutdown-timeout", type=float, default=10.0)
    parser.add_argument("--pre-login-timeout", type=float, default=10.0)
    parser.add_argument("--flush-mode", choices=["group", "per_save"], default="group")
    parser.add_argument("--group-window-ms", type=int, default=10)
    parser.add_argument("--max-batch", type=int, default=100)
    parser.add_argument("--ip-login-rate", type=float, default=50.0)
    parser.add_argument("--ip-login-burst", type=float, default=200.0)
    parser.add_argument("--retain-ip-slot", action="store_true",
                        help="Strict per-IP comparison baseline; normally leave disabled")
    args = parser.parse_args()
    return ServerConfig(
        host=args.host,
        port=args.port,
        backlog=args.backlog,
        nodelay=not args.no_nodelay,
        keepidle_s=args.keepidle,
        keepintvl_s=args.keepintvl,
        keepcnt=args.keepcnt,
        tcp_user_timeout_ms=args.user_timeout_ms,
        read_timeout_s=args.read_timeout,
        db_path=args.db,
        students=auth.load_students(args.students) if args.students else None,
        max_per_ip_connections=args.max_per_ip,
        session_rate_per_sec=args.session_rate,
        session_burst=args.session_burst,
        max_pending_writes=args.max_pending_writes,
        shutdown_timeout_s=args.shutdown_timeout,
        pre_login_timeout_s=args.pre_login_timeout,
        flush_mode=args.flush_mode,
        group_window_ms=args.group_window_ms,
        max_batch=args.max_batch,
        ip_login_rate=args.ip_login_rate,
        ip_login_burst=args.ip_login_burst,
        retain_ip_slot_after_login=args.retain_ip_slot,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_server(config=_parse_args()))
