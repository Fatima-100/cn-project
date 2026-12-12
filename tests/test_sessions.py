"""Tests for Task B3: session manager contract (session.py).

Contract these tests pin down:
- SessionManager(duration_s=3600.0, db_path=None) and close()
- create(student_id) returns the SAME session for the same student (timer never resets)
- lookup(token) -> Session | None; remaining(token) raises KeyError for unknown tokens
- resume(token, last_seq) -> dict and moves NEW -> ACTIVE; mark_submitted(token) is one-way
- with db_path, sessions and their absolute deadline survive a restart
"""

import threading
import time

import pytest

from session import SessionManager, SessionState


def test_create_returns_128_bit_hex_token_and_new_state() -> None:
    sm = SessionManager()
    s = sm.create("S0001")
    assert len(s.token) == 32 and int(s.token, 16) >= 0
    assert s.student_id == "S0001"
    assert s.state == SessionState.NEW


def test_tokens_are_unique_per_student() -> None:
    sm = SessionManager()
    tokens = {sm.create(f"S{i}").token for i in range(200)}
    assert len(tokens) == 200


def test_relogin_returns_same_session_and_does_not_reset_timer() -> None:
    sm = SessionManager(duration_s=100)
    first = sm.create("S1")
    time.sleep(0.2)
    again = sm.create("S1")
    assert again.token == first.token
    assert sm.remaining(first.token) < 100 - 0.15


def test_lookup_known_and_unknown() -> None:
    sm = SessionManager()
    s = sm.create("S1")
    assert sm.lookup(s.token) is s or sm.lookup(s.token).token == s.token
    assert sm.lookup("nope") is None


def test_remaining_counts_down_and_never_increases() -> None:
    sm = SessionManager(duration_s=50)
    tok = sm.create("S1").token
    values = []
    for _ in range(10):
        values.append(sm.remaining(tok))
        time.sleep(0.02)
    assert values == sorted(values, reverse=True)
    assert 0 < values[0] <= 50


def test_remaining_hits_zero_after_deadline_and_unknown_raises() -> None:
    sm = SessionManager(duration_s=0.05)
    tok = sm.create("S1").token
    time.sleep(0.1)
    assert sm.remaining(tok) == 0.0
    with pytest.raises(KeyError):
        sm.remaining("unknown")


def test_resume_activates_and_returns_dict() -> None:
    sm = SessionManager()
    s = sm.create("S1")
    out = sm.resume(s.token, 3)
    assert isinstance(out, dict)
    assert sm.lookup(s.token).state == SessionState.ACTIVE
    with pytest.raises(KeyError):
        sm.resume("unknown", 0)


def test_submitted_is_one_way_and_idempotent() -> None:
    sm = SessionManager()
    s = sm.create("S1")
    sm.mark_submitted(s.token)
    sm.mark_submitted(s.token)
    assert sm.lookup(s.token).state == SessionState.SUBMITTED
    sm.resume(s.token, 1)
    assert sm.lookup(s.token).state == SessionState.SUBMITTED


def test_concurrent_create_same_student_gives_one_session() -> None:
    sm = SessionManager()
    out: list[str] = []

    def worker() -> None:
        out.append(sm.create("SAME").token)

    threads = [threading.Thread(target=worker) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(out)) == 1


def test_sessions_and_deadline_survive_restart(tmp_path) -> None:
    db = str(tmp_path / "sessions.db")
    sm = SessionManager(duration_s=100, db_path=db)
    s = sm.create("S1")
    sm.mark_submitted(sm.create("S2").token)
    time.sleep(0.3)
    before = sm.remaining(s.token)
    sm.close()

    sm2 = SessionManager(duration_s=100, db_path=db)
    again = sm2.lookup(s.token)
    assert again is not None and again.student_id == "S1"
    after = sm2.remaining(s.token)
    assert after <= before + 0.05  # the deadline is absolute: no fresh 100 s
    assert after > 90
    assert sm2.create("S1").token == s.token
    assert sm2.lookup(sm2.create("S2").token).state == SessionState.SUBMITTED
    sm2.close()