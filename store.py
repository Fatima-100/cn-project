"""SQLite-WAL persistence layer with single writer thread and group commit.

Owner: Member B (Task B4).
Shared contract (Task Book §3):
- save(session, qid, seq, answer) -> Future (completes only after durable commit)
- held(session) -> list[tuple[str, int]]
- mark_submitted(session, seq)
- set_flush_mode(mode, window_ms, max_batch)

Design notes
- Exactly one writer thread owns the write connection. Requests are put on a queue and the
  writer applies them, so there are no write races and no "database is locked" errors.
- Durability: PRAGMA synchronous=FULL + WAL means a COMMIT only returns after the data
  reached the disk. A Future is completed ONLY after its COMMIT, so the server can send the
  ACK after ``future.result()`` and an ACKed answer survives kill -9.
- Group commit: in "group" mode the writer collects requests for up to ``window_ms`` (or
  ``max_batch`` items) and commits them together, paying for one fsync instead of many.
  In "per_save" mode every request gets its own commit.
- Idempotency: for each (session, qid) the row with the HIGHEST seq wins. A duplicate or
  older seq changes nothing, so a client can safely retry after a lost ACK.
"""

from __future__ import annotations

import queue
import sqlite3
import threading
import time
from concurrent.futures import Future, InvalidStateError
from typing import Any, Literal

FlushMode = Literal["per_save", "group"]

_SAVE = "save"
_SUBMIT = "submit"
_STOP = None  # sentinel that tells the writer thread to exit


class AlreadySubmittedError(Exception):
    """Raised atomically inside the writer transaction when saving to a submitted session."""


class QueueFullError(Exception):
    """Raised when the bounded store write queue is full."""


def _complete_future(future: Future[None], error: BaseException | None = None) -> None:
    """Deliver a Future result or exception safely even if the caller cancelled concurrently."""
    try:
        if error is None:
            future.set_result(None)
        else:
            future.set_exception(error)
    except InvalidStateError:
        if not future.cancelled():
            raise


class AnswerStore:
    """Durable SQLite-WAL store supporting per-save and group-commit flush policies."""

    def __init__(self, db_path: str, *, max_pending: int = 1024) -> None:
        if max_pending < 1:
            raise ValueError("max_pending must be positive")
        self.db_path = db_path
        self._mode: FlushMode = "group"
        self._window_s = 0.010
        self._max_batch = 100
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=max_pending)
        self._lifecycle_lock = threading.Lock()
        self._closed = False
        self._ready = threading.Event()
        self._init_error: BaseException | None = None

        self._writer = threading.Thread(target=self._writer_loop, name="store-writer", daemon=True)
        self._writer.start()
        self._ready.wait()
        if self._init_error is not None:
            raise self._init_error

        # Readers use their own connection (WAL lets readers run beside the writer).
        self._read_lock = threading.Lock()
        self._read_db = sqlite3.connect(db_path, check_same_thread=False)

    # ---------------------------------------------------------------- writer thread
    def _writer_loop(self) -> None:
        try:
            db = sqlite3.connect(self.db_path, isolation_level=None)  # we manage BEGIN/COMMIT
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA busy_timeout=5000")
            db.execute(
                "CREATE TABLE IF NOT EXISTS answers ("
                "session TEXT NOT NULL, qid TEXT NOT NULL, seq INTEGER NOT NULL, "
                "answer TEXT NOT NULL, UNIQUE (session, qid))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS submissions ("
                "session TEXT PRIMARY KEY, seq INTEGER NOT NULL)"
            )
        except BaseException as exc:  # noqa: BLE001 - reported to the constructor
            self._init_error = exc
            self._ready.set()
            return
        self._ready.set()

        while True:
            first = self._queue.get()
            if first is _STOP:
                break
            batch = [first]
            stop_after = False
            if self._mode == "group":
                deadline = time.monotonic() + self._window_s
                while len(batch) < self._max_batch:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    try:
                        item = self._queue.get(timeout=left)
                    except queue.Empty:
                        break
                    if item is _STOP:
                        stop_after = True
                        break
                    batch.append(item)
            self._commit_batch(db, batch)
            if stop_after:
                break
        db.close()

    @staticmethod
    def _commit_batch(db: sqlite3.Connection, batch: list[Any]) -> None:
        """Apply a batch in ONE transaction; isolate per-item errors with SAVEPOINT."""
        failed: dict[int, Exception] = {}  # position in batch -> that item's own error
        try:
            db.execute("BEGIN")
            for i, (kind, args, _future) in enumerate(batch):
                db.execute("SAVEPOINT item")
                try:
                    if kind == _SAVE:
                        # Atomic submission boundary: reject SAVE if session already submitted.
                        if db.execute(
                            "SELECT 1 FROM submissions WHERE session = ?", (args[0],)
                        ).fetchone():
                            raise AlreadySubmittedError("Exam already submitted")
                        # Insert, or update only when the new seq is HIGHER (idempotent retry).
                        db.execute(
                            "INSERT INTO answers (session, qid, seq, answer) VALUES (?, ?, ?, ?) "
                            "ON CONFLICT (session, qid) DO UPDATE "
                            "SET seq = excluded.seq, answer = excluded.answer "
                            "WHERE excluded.seq > answers.seq",
                            args,
                        )
                    else:
                        db.execute(
                            "INSERT OR IGNORE INTO submissions (session, seq) VALUES (?, ?)", args
                        )
                except Exception as exc:  # noqa: BLE001 - only this item fails
                    db.execute("ROLLBACK TO item")
                    failed[i] = exc
                db.execute("RELEASE item")
            db.execute("COMMIT")
        except BaseException as exc:  # noqa: BLE001 - every waiting Future must learn of it
            try:
                db.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            for _kind, _args, future in batch:
                _complete_future(future, exc)
            return
        for i, (_kind, _args, future) in enumerate(batch):
            _complete_future(future, failed.get(i))

    # ---------------------------------------------------------------- public API
    @property
    def queue_depth(self) -> int:
        """Current number of queued write operations awaiting commit."""
        return self._queue.qsize()
    def _enqueue(self, kind: str, args: tuple[Any, ...]) -> Future[None]:
        with self._lifecycle_lock:
            if self._closed:
                raise RuntimeError("AnswerStore is closed")
            future: Future[None] = Future()
            try:
                self._queue.put_nowait((kind, args, future))
            except queue.Full as exc:
                raise QueueFullError("Persistence queue is full; retry the same sequence") from exc
        return future

    def save(self, session: str, qid: str, seq: int, answer: str) -> Future[None]:
        """Enqueue a save; returned Future completes only after durable commit."""
        return self._enqueue(_SAVE, (session, qid, seq, answer))

    def held(self, session: str) -> list[tuple[str, int]]:
        """Return persisted (qid, seq) pairs for RESUME."""
        with self._read_lock:
            rows = self._read_db.execute(
                "SELECT qid, seq FROM answers WHERE session = ? ORDER BY qid", (session,)
            ).fetchall()
        return [(qid, seq) for qid, seq in rows]

    def mark_submitted(self, session: str, seq: int) -> Future[None]:
        """Durably record final submission for a session."""
        return self._enqueue(_SUBMIT, (session, seq))

    def set_flush_mode(
        self,
        mode: FlushMode,
        window_ms: int = 10,
        max_batch: int = 100,
    ) -> None:
        """Configure 'per_save' or 'group' commit flush policy."""
        if mode not in ("per_save", "group"):
            raise ValueError(f"unknown flush mode: {mode!r}")
        self._mode = mode
        self._window_s = window_ms / 1000.0
        self._max_batch = max_batch

    # ---------------------------------------------------------------- helpers
    def get_answer(self, session: str, qid: str) -> str | None:
        with self._read_lock:
            row = self._read_db.execute(
                "SELECT answer FROM answers WHERE session = ? AND qid = ?", (session, qid)
            ).fetchone()
        return row[0] if row else None

    def is_submitted(self, session: str) -> bool:
        with self._read_lock:
            row = self._read_db.execute(
                "SELECT 1 FROM submissions WHERE session = ?", (session,)
            ).fetchone()
        return row is not None

    def submitted_tokens(self) -> list[str]:
        """Durable finalization ledger used to restore the session-state cache."""
        with self._read_lock:
            return [row[0] for row in self._read_db.execute("SELECT session FROM submissions")]

    def close(self) -> None:
        """Finish queued writes, stop the writer thread and close the connections."""
        with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
            self._queue.put(_STOP, timeout=30)
        self._writer.join(timeout=30)
        if self._writer.is_alive():
            raise TimeoutError("Store writer did not drain within 30 seconds")
        with self._read_lock:
            self._read_db.close()
