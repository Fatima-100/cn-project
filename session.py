"""Session management, state machine, idempotency, and server-authoritative timer.

Owner: Member B (Task B3).
Shared contract (Task Book §3):
- create(student_id)
- lookup(token)
- resume(token, last_seq)
- remaining(token)

Design notes
- A session is identified by an unguessable 128-bit token (32 hex characters).
- Re-login by the same student returns the SAME session, so logging in again can never
  reset the exam timer.
- Time is tracked twice. ``deadline_monotonic`` drives the countdown at runtime because the
  monotonic clock never jumps when the system clock is adjusted. ``deadline_epoch`` is the
  absolute wall-clock deadline that is saved to disk, so after a server restart the
  monotonic deadline can be rebuilt without giving the student extra time.
- State machine: NEW -> ACTIVE -> SUBMITTED. SUBMITTED is one-way.
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass, replace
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

    def __init__(self, duration_s: float = 3600.0, db_path: str | None = None) -> None:
        self.duration_s = duration_s
        self.db_path = db_path
        self._lock = threading.RLock()
        self._by_token: dict[str, Session] = {}
        self._by_student: dict[str, str] = {}
        self._db: sqlite3.Connection | None = None
        if db_path:
            self._open_db(db_path)

    # ---------------------------------------------------------------- persistence
    def _open_db(self, db_path: str) -> None:
        """Open the sessions table and reload every saved session (restart recovery)."""
        db = sqlite3.connect(db_path, check_same_thread=False)
        # WAL + synchronous=FULL keeps every commit durable but needs only one fsync into the
        # log (the default rollback journal creates and deletes a file per commit, which is very
        # slow on Windows and would eat into the student's exam time).
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS sessions ("
            "token TEXT PRIMARY KEY, student_id TEXT NOT NULL UNIQUE, "
            "deadline_epoch REAL NOT NULL, state TEXT NOT NULL)"
        )
        db.commit()
        now_epoch, now_mono = time.time(), time.monotonic()
        for token, student_id, deadline_epoch, state in db.execute(
            "SELECT token, student_id, deadline_epoch, state FROM sessions"
        ):
            # Rebuild the monotonic deadline from the absolute one: the time already used
            # (even while the server was down) stays used.
            session = Session(
                token=token,
                student_id=student_id,
                state=SessionState(state),
                deadline_epoch=deadline_epoch,
                deadline_monotonic=now_mono + (deadline_epoch - now_epoch),
            )
            self._by_token[token] = session
            self._by_student[student_id] = token
        self._db = db

    def _persist(self, session: Session) -> None:
        """Save one session row (caller holds the lock)."""
        if self._db is None:
            return
        try:
            self._db.execute(
                "INSERT OR REPLACE INTO sessions (token, student_id, deadline_epoch, state) "
                "VALUES (?, ?, ?, ?)",
                (session.token, session.student_id, session.deadline_epoch, str(session.state)),
            )
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise

    # ---------------------------------------------------------------- public API
    def create(self, student_id: str) -> Session:
        with self._lock:
            existing = self._by_student.get(student_id)
            if existing is not None:
                return self._by_token[existing]  # re-login: same session, same deadline

            token = secrets.token_hex(16)  # 128-bit random token
            session = Session(
                token=token,
                student_id=student_id,
                state=SessionState.NEW,
                deadline_epoch=time.time() + self.duration_s,
                deadline_monotonic=time.monotonic() + self.duration_s,
            )
            self._persist(session)
            self._by_token[token] = session
            self._by_student[student_id] = token
            return session

    def lookup(self, token: str) -> Session | None:
        with self._lock:
            return self._by_token.get(token)

    def resume(self, token: str, last_seq: int) -> dict[str, Any]:
        with self._lock:
            self.activate(token)
            session = self._by_token[token]
            return {"token": token, "last_seq": last_seq, "state": str(session.state)}

    def activate(self, token: str) -> None:
        with self._lock:
            session = self._by_token[token]
            if session.state == SessionState.NEW:
                updated = replace(session, state=SessionState.ACTIVE)
                self._persist(updated)
                session.state = updated.state

    def remaining(self, token: str) -> float:
        """Return remaining exam seconds using monotonic clock at runtime."""
        with self._lock:
            session = self._by_token[token]  # KeyError for an unknown token
            return max(0.0, session.deadline_monotonic - time.monotonic())

    def mark_submitted(self, token: str) -> None:
        """One-way transition to SUBMITTED; calling it again changes nothing."""
        with self._lock:
            session = self._by_token[token]
            if session.state != SessionState.SUBMITTED:
                updated = replace(session, state=SessionState.SUBMITTED)
                self._persist(updated)
                session.state = updated.state

    def mark_submitted_after_commit(self, token: str) -> None:
        """Cache final state only AFTER the durable AnswerStore submission commit.

        The submission ledger is authoritative and is reconciled at server startup.
        This avoids a second fsync without weakening the durable final ACK.
        """
        with self._lock:
            self._by_token[token].state = SessionState.SUBMITTED

    def reconcile_submitted(self, tokens: list[str]) -> None:
        """Restore cached final states from the durable submission ledger."""
        with self._lock:
            for token in tokens:
                if token in self._by_token:
                    self._by_token[token].state = SessionState.SUBMITTED

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
