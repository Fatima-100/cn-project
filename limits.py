"""Layered NAT-aware admission control, rate limiting, and overload shedding (Task A6).

Shared contract (Task Book §3):
- admit_connection(ip) -> AdmitResult (Decision.ALLOW / BUSY / DROP)
- admit_request(session, msg_type) -> AdmitResult
- on_login_attempt(student_id, ip) -> AdmitResult

Design goals (Task A6):
- Global connection cap (~1.5x expected 2,000-student load = 3,000).
- Loose per-IP connection cap pre-login (e.g. 300) so a 100-student NAT lab is
  never blocked while a single-IP connection flood is stopped.
- Per-session token bucket and one-active-connection-per-session after login.
- Per-student login throttle + loose per-IP login bucket.
- Pre-login deadline parameter (enforced by server_async.py).
- SUBMIT/RESUME bypass session throttling; finite connection/store caps still apply.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

NEVER_SHED_TYPES = frozenset({"SUBMIT", "RESUME"})


class Decision(StrEnum):
    ALLOW = "ALLOW"
    BUSY = "BUSY"
    DROP = "DROP"


@dataclass(frozen=True)
class AdmitResult:
    decision: Decision
    retry_after_ms: int = 0
    reason: str = ""


@dataclass
class LimitsConfig:
    max_global_connections: int = 3000
    overload_soft_ratio: float = 0.85
    max_per_ip_connections: int = 300
    pre_login_timeout_s: float = 10.0
    # Per-session request token bucket (after login)
    session_rate_per_sec: float = 5.0
    session_burst: float = 20.0
    # Login throttling: strict per student_id, loose per IP (NAT-friendly)
    student_login_rate_per_sec: float = 0.2   # 1 per 5s sustained
    student_login_burst: float = 5.0          # up to 5 quick retries
    ip_login_rate_per_sec: float = 50.0       # NAT lab burst friendly
    ip_login_burst: float = 200.0
    default_retry_after_ms: int = 1000


class _TokenBucket:
    __slots__ = ("rate", "capacity", "tokens", "last_ts")

    def __init__(self, rate: float, capacity: float, now: float) -> None:
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.last_ts = now

    def consume(self, now: float, cost: float = 1.0) -> tuple[bool, int]:
        elapsed = max(0.0, now - self.last_ts)
        self.last_ts = now
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        if self.tokens >= cost:
            self.tokens -= cost
            return True, 0
        deficit = cost - self.tokens
        wait_ms = int((deficit / self.rate) * 1000) + 1 if self.rate > 0 else 1000
        return False, wait_ms


class AdmissionController:
    """Layered NAT-aware connection, login, and per-session admission controller."""

    def __init__(
        self,
        config: LimitsConfig | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config or LimitsConfig()
        self._clock = clock
        self._global_connections: int = 0
        self._per_ip_connections: dict[str, int] = defaultdict(int)
        self._session_conn: dict[str, int] = {}
        self._session_buckets: dict[str, _TokenBucket] = {}
        self._student_login_buckets: dict[str, _TokenBucket] = {}
        self._ip_login_buckets: dict[str, _TokenBucket] = {}

    @property
    def active_connections(self) -> int:
        return self._global_connections

    @property
    def pre_login_timeout_s(self) -> float:
        return self.config.pre_login_timeout_s

    def is_overloaded(self) -> bool:
        soft_limit = int(self.config.max_global_connections * self.config.overload_soft_ratio)
        return self._global_connections >= soft_limit

    def admit_connection(self, ip: str) -> AdmitResult:
        """Admit or reject a newly accepted TCP connection before login."""
        if self._global_connections >= self.config.max_global_connections:
            return AdmitResult(
                Decision.DROP,
                retry_after_ms=self.config.default_retry_after_ms,
                reason="global_connection_cap",
            )
        if self._per_ip_connections[ip] >= self.config.max_per_ip_connections:
            return AdmitResult(
                Decision.DROP,
                retry_after_ms=self.config.default_retry_after_ms,
                reason="per_ip_connection_cap",
            )

        self._global_connections += 1
        self._per_ip_connections[ip] += 1
        return AdmitResult(Decision.ALLOW)

    def release_ip_slot(self, ip: str) -> None:
        """Stop counting one connection against the per-IP (pre-login) cap."""
        if self._per_ip_connections[ip] > 1:
            self._per_ip_connections[ip] -= 1
        else:
            self._per_ip_connections.pop(ip, None)

    def release_connection(
        self,
        ip: str,
        session: str | None = None,
        conn_id: int | None = None,
        ip_counted: bool = True,
    ) -> None:
        """Decrement connection counters and unbind session if owned by conn_id."""
        if self._global_connections > 0:
            self._global_connections -= 1
        if ip_counted:
            self.release_ip_slot(ip)

        if session is not None and conn_id is not None:
            if self._session_conn.get(session) == conn_id:
                self._session_conn.pop(session, None)

    def bind_session_connection(self, session: str, conn_id: int) -> int | None:
        """Enforce one active connection per session.

        Returns the previous conn_id if this session already had another active
        connection (so the server can close the stale socket on RESUME/reconnect),
        or None if no prior connection was bound.
        """
        previous = self._session_conn.get(session)
        self._session_conn[session] = conn_id
        if previous is not None and previous != conn_id:
            return previous
        return None

    def on_login_attempt(self, student_id: str, ip: str) -> AdmitResult:
        """Gate LOGIN attempts with priority shedding and per-student/per-IP throttles."""
        # Priority shedding: under overload, shed new LOGIN first with BUSY.
        if self.is_overloaded():
            return AdmitResult(
                Decision.BUSY,
                retry_after_ms=self.config.default_retry_after_ms,
                reason="server_overload_shed_login",
            )

        now = self._clock()

        student_bucket = self._student_login_buckets.get(student_id)
        if student_bucket is None:
            student_bucket = _TokenBucket(
                self.config.student_login_rate_per_sec,
                self.config.student_login_burst,
                now,
            )
            self._student_login_buckets[student_id] = student_bucket

        ok, wait_ms = student_bucket.consume(now)
        if not ok:
            return AdmitResult(
                Decision.BUSY,
                retry_after_ms=wait_ms,
                reason="student_login_throttle",
            )

        ip_bucket = self._ip_login_buckets.get(ip)
        if ip_bucket is None:
            ip_bucket = _TokenBucket(
                self.config.ip_login_rate_per_sec,
                self.config.ip_login_burst,
                now,
            )
            self._ip_login_buckets[ip] = ip_bucket

        ok, wait_ms = ip_bucket.consume(now)
        if not ok:
            return AdmitResult(
                Decision.BUSY,
                retry_after_ms=wait_ms,
                reason="ip_login_throttle",
            )

        return AdmitResult(Decision.ALLOW)

    def admit_request(self, session: str, msg_type: str) -> AdmitResult:
        """Admit or throttle an authenticated request using per-session token bucket."""
        msg_upper = msg_type.upper()

        # Bypass session throttling, not the server's finite connection/store capacity.
        if msg_upper in NEVER_SHED_TYPES:
            return AdmitResult(Decision.ALLOW)

        # Shed new LOGIN if routed through admit_request under overload.
        if msg_upper == "LOGIN" and self.is_overloaded():
            return AdmitResult(
                Decision.BUSY,
                retry_after_ms=self.config.default_retry_after_ms,
                reason="server_overload_shed_login",
            )

        now = self._clock()
        bucket = self._session_buckets.get(session)
        if bucket is None:
            bucket = _TokenBucket(
                self.config.session_rate_per_sec,
                self.config.session_burst,
                now,
            )
            self._session_buckets[session] = bucket

        ok, wait_ms = bucket.consume(now)
        if not ok:
            return AdmitResult(
                Decision.BUSY,
                retry_after_ms=wait_ms,
                reason="session_rate_limit",
            )
        return AdmitResult(Decision.ALLOW)
