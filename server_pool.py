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

from server_threaded import ThreadedExamServer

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
        self._paper_bytes = (
            Path(paper_path).read_bytes()
            if paper_path and Path(paper_path).exists()
            else b"EXAM QUESTION PAPER\n" * 10_000
        )
        self._handler = ThreadedExamServer(
            host, port, db=db_path, paper=self._paper_bytes, nodelay=nodelay
        )
        self._store = self._handler.store
        self._sessions = self._handler.sessions
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="v2-worker")
        self._connections: set[socket.socket] = set()
        self._connections_lock = threading.Lock()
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
            with self._connections_lock:
                if len(self._connections) >= 4096:
                    conn.close()
                    continue
                self._connections.add(conn)
            self._pool.submit(self._handle_conn, conn, addr)

    def _handle_conn(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        # Use exactly the V1 protocol, validation and persistence behavior so the
        # controlled difference is pinned worker admission, not missing messages.
        try:
            self._handler._serve_connection(conn)
        finally:
            with self._connections_lock:
                self._connections.discard(conn)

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
        with self._connections_lock:
            for conn in self._connections:
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                conn.close()
        self._pool.shutdown(wait=True, cancel_futures=True)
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
