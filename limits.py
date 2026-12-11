"""Layered NAT-aware admission control, rate limiting, and overload shedding.

Owner: Member A (Task A6) — core logic to be hand-written by Member A.
Shared contract (Task Book §3):
- admit_connection(ip) -> Decision
- admit_request(session, msg_type) -> Decision
- on_login_attempt(student_id, ip) -> Decision
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Decision(StrEnum):
    ALLOW = "ALLOW"
    BUSY = "BUSY"
    DROP = "DROP"


@dataclass(frozen=True)
class AdmitResult:
    decision: Decision
    retry_after_ms: int = 0


class AdmissionController:
    """NAT-aware connection caps, per-session token bucket, and priority shedding.

    Priority rule (Task A6):
    - Never shed SUBMIT or RESUME.
    - Shed new LOGIN first under overload.
    - Keep per-IP cap loose pre-login so a 100-student NAT lab is never blocked.
    """

    def admit_connection(self, ip: str) -> AdmitResult:
        raise NotImplementedError("To be hand-written by Member A (Task A6)")

    def admit_request(self, session: str, msg_type: str) -> AdmitResult:
        raise NotImplementedError("To be hand-written by Member A (Task A6)")

    def on_login_attempt(self, student_id: str, ip: str) -> AdmitResult:
        raise NotImplementedError("To be hand-written by Member A (Task A6)")
