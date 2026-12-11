"""Session management, state machine, idempotency, and server-authoritative timer.

Owner: Member B (Task B3).
Shared contract (Task Book §3):
- create(student_id)
- lookup(token)
- resume(token, last_seq)
- remaining(token)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class SessionState(StrEnum):
    NEW = "NEW"
    ACTIVE = "ACTIVE"
    SUBMITTED = "SUBMITTED"


@dataclass
class Session:
    token: str
    student_id: str
    state: SessionState
    deadline_epoch: float
    deadline_monotonic: float


class SessionManager:
    """Manages exam sessions, resume state, and idempotency tracking."""

    def create(self, student_id: str) -> Session:
        raise NotImplementedError("Implemented by Member B (Task B3)")

    def lookup(self, token: str) -> Session | None:
        raise NotImplementedError("Implemented by Member B (Task B3)")

    def resume(self, token: str, last_seq: int) -> dict[str, Any]:
        raise NotImplementedError("Implemented by Member B (Task B3)")

    def remaining(self, token: str) -> float:
        """Return remaining exam seconds using monotonic clock at runtime."""
        raise NotImplementedError("Implemented by Member B (Task B3)")
