"""SQLite-WAL persistence layer with single writer thread and group commit.

Owner: Member B (Task B4).
Shared contract (Task Book §3):
- save(session, qid, seq, answer) -> Future (completes only after durable commit)
- held(session) -> list[tuple[str, int]]
- mark_submitted(session, seq)
- set_flush_mode(mode, window_ms, max_batch)
"""

from __future__ import annotations

from concurrent.futures import Future
from typing import Literal

FlushMode = Literal["per_save", "group"]


class AnswerStore:
    """Durable SQLite-WAL store supporting per-save and group-commit flush policies."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def save(self, session: str, qid: str, seq: int, answer: str) -> Future[None]:
        """Enqueue a save; returned Future completes only after durable commit."""
        raise NotImplementedError("Implemented by Member B (Task B4)")

    def held(self, session: str) -> list[tuple[str, int]]:
        """Return persisted (qid, seq) pairs for RESUME."""
        raise NotImplementedError("Implemented by Member B (Task B4)")

    def mark_submitted(self, session: str, seq: int) -> Future[None]:
        """Durably record final submission for a session."""
        raise NotImplementedError("Implemented by Member B (Task B4)")

    def set_flush_mode(
        self,
        mode: FlushMode,
        window_ms: int = 10,
        max_batch: int = 100,
    ) -> None:
        """Configure 'per_save' or 'group' commit flush policy."""
        raise NotImplementedError("Implemented by Member B (Task B4)")
