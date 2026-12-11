"""Unit tests for Task A6: NAT-aware admission control and rate limiting."""

from limits import AdmissionController, Decision, LimitsConfig


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_nat_lab_100_students_never_blocked() -> None:
    """A 100-student NAT lab behind one IP must all connect, log in, and save."""
    clock = FakeClock()
    ctrl = AdmissionController(clock=clock)
    nat_ip = "10.10.40.2"

    for i in range(100):
        res_conn = ctrl.admit_connection(nat_ip)
        assert res_conn.decision == Decision.ALLOW

        res_login = ctrl.on_login_attempt(f"student-{i:04d}", nat_ip)
        assert res_login.decision == Decision.ALLOW

        res_save = ctrl.admit_request(f"sess-{i:04d}", "SAVE")
        assert res_save.decision == Decision.ALLOW

    assert ctrl.active_connections == 100


def test_flooding_single_ip_blocked_at_per_ip_cap() -> None:
    """A single flooding IP must be dropped once it exceeds the loose per-IP cap."""
    cfg = LimitsConfig(max_global_connections=1000, max_per_ip_connections=150)
    ctrl = AdmissionController(config=cfg)
    attacker_ip = "10.10.20.99"

    for _ in range(150):
        assert ctrl.admit_connection(attacker_ip).decision == Decision.ALLOW

    dropped = ctrl.admit_connection(attacker_ip)
    assert dropped.decision == Decision.DROP
    assert dropped.reason == "per_ip_connection_cap"

    # Legitimate users on a different IP can still connect.
    assert ctrl.admit_connection("10.10.40.2").decision == Decision.ALLOW


def test_flooding_single_session_throttled_with_busy_and_recovers() -> None:
    """Per-session token bucket throttles excessive SAVE requests with retry_after_ms."""
    clock = FakeClock()
    cfg = LimitsConfig(session_rate_per_sec=2.0, session_burst=5.0)
    ctrl = AdmissionController(config=cfg, clock=clock)

    for _ in range(5):
        assert ctrl.admit_request("sess-1", "SAVE").decision == Decision.ALLOW

    throttled = ctrl.admit_request("sess-1", "SAVE")
    assert throttled.decision == Decision.BUSY
    assert throttled.retry_after_ms > 0

    # After 1 second (2 tokens refilled), SAVE succeeds again.
    clock.advance(1.0)
    assert ctrl.admit_request("sess-1", "SAVE").decision == Decision.ALLOW


def test_priority_rule_never_sheds_submit_or_resume() -> None:
    """Under overload and exhausted token bucket, SUBMIT and RESUME are never shed,
    while new LOGIN is shed first with BUSY."""
    clock = FakeClock()
    cfg = LimitsConfig(
        max_global_connections=100,
        overload_soft_ratio=0.80,
        max_per_ip_connections=100,
        session_rate_per_sec=1.0,
        session_burst=1.0,
    )
    ctrl = AdmissionController(config=cfg, clock=clock)

    # Push into soft overload (85 >= 80)
    for i in range(85):
        assert ctrl.admit_connection(f"10.10.20.{i}").decision == Decision.ALLOW
    assert ctrl.is_overloaded()

    # New LOGIN is shed with BUSY
    login_res = ctrl.on_login_attempt("student-new", "10.10.20.200")
    assert login_res.decision == Decision.BUSY
    assert login_res.retry_after_ms > 0

    # Exhaust session token bucket
    assert ctrl.admit_request("sess-active", "SAVE").decision == Decision.ALLOW
    assert ctrl.admit_request("sess-active", "SAVE").decision == Decision.BUSY

    # SUBMIT and RESUME must STILL be allowed!
    assert ctrl.admit_request("sess-active", "SUBMIT").decision == Decision.ALLOW
    assert ctrl.admit_request("sess-active", "RESUME").decision == Decision.ALLOW


def test_student_login_throttle() -> None:
    """Repeated login attempts for the same student_id are throttled."""
    clock = FakeClock()
    cfg = LimitsConfig(student_login_rate_per_sec=0.2, student_login_burst=3.0)
    ctrl = AdmissionController(config=cfg, clock=clock)

    for _ in range(3):
        assert ctrl.on_login_attempt("student-42", "10.10.20.11").decision == Decision.ALLOW

    res = ctrl.on_login_attempt("student-42", "10.10.20.11")
    assert res.decision == Decision.BUSY
    assert res.reason == "student_login_throttle"


def test_one_connection_per_session_and_release() -> None:
    """Binding a new connection to an existing session returns the old conn_id."""
    ctrl = AdmissionController()
    assert ctrl.admit_connection("10.10.20.11").decision == Decision.ALLOW
    assert ctrl.bind_session_connection("sess-1", conn_id=101) is None

    # Reconnect replaces conn_id 101 with 202
    assert ctrl.admit_connection("10.10.20.11").decision == Decision.ALLOW
    old = ctrl.bind_session_connection("sess-1", conn_id=202)
    assert old == 101

    # Releasing old connection does not unbind 202
    ctrl.release_connection("10.10.20.11", session="sess-1", conn_id=101)
    assert ctrl.active_connections == 1
    assert ctrl.bind_session_connection("sess-1", conn_id=202) is None

    ctrl.release_connection("10.10.20.11", session="sess-1", conn_id=202)
    assert ctrl.active_connections == 0
