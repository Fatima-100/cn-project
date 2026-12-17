"""Behavioral regressions for the full-mark implementation work."""

from __future__ import annotations

import asyncio
import json
import socket
import threading

import pytest

import protocol
from experiments.e3_deadline_spike import run_spike
from experiments.evidence import record_run, validate_suite
from server_async import ExamAsyncServer, ServerConfig
from session import SessionManager, SessionState
from store import AlreadySubmittedError, AnswerStore, QueueFullError
from tests.test_server_async import _MockSessionManager, _MockStore


def test_occupancy_is_integrated_over_actual_time(monkeypatch):
    import metrics

    now = [0.0]
    monkeypatch.setattr(metrics.time, "monotonic", lambda: now[0])
    collector = metrics.Metrics()
    now[0] = 1
    collector.gauge("in_flight", 2)
    now[0] = 3
    collector.gauge("in_flight", 4)
    now[0] = 5
    integral = collector.summary()["gauge_integrals"]["in_flight"]
    assert integral == {"area": 12.0, "window_s": 5.0, "mean": 2.4}


def test_pool_uses_complete_shared_protocol(tmp_path):
    from server_pool import BoundedPoolExamServer

    srv = BoundedPoolExamServer(port=0, max_workers=2, db_path=str(tmp_path / "pool.db"))
    srv.start()
    try:
        with socket.create_connection(("127.0.0.1", srv.bound_port), timeout=2) as conn:
            decoder = protocol.FrameDecoder()
            pending = []

            def receive():
                while not pending:
                    chunk = conn.recv(65536)
                    assert chunk, "pool closed before a complete response"
                    pending.extend(decoder.feed(chunk))
                return pending.pop(0)

            conn.sendall(protocol.encode("LOGIN", {"student_id": "pool-student"}))
            token = receive()["session"]
            conn.sendall(protocol.encode("GET_PAPER", {"session": token}))
            first = receive()
            assert first["type"] == "PAPER_CHUNK"
            for _ in range(first["n"] - 1):
                assert receive()["type"] == "PAPER_CHUNK"
            conn.sendall(protocol.encode("SAVE", {"session": token, "qid": "Q1",
                                                  "seq": 1, "answer": "A"}))
            assert receive()["seq"] == 1
            conn.sendall(protocol.encode("SUBMIT", {"session": token, "seq": 2}))
            assert receive()["final"] is True
            conn.sendall(protocol.encode("SAVE", {"session": token, "qid": "Q1",
                                                  "seq": 3, "answer": "B"}))
            assert receive()["code"] == "ALREADY_SUBMITTED"
    finally:
        srv.stop()


def test_submission_ledger_restores_state_without_second_commit(tmp_path):
    path = str(tmp_path / "final.db")
    sm = SessionManager(db_path=path + ".sessions")
    store = AnswerStore(path)
    sess = sm.create("ledger-student")
    token = sess.token
    store.save(token, "Q1", 1, "A").result(timeout=2)
    store.mark_submitted(token, 2).result(timeout=2)
    # Crash boundary: the durable final marker exists but no cached state update ran.
    sm.close()
    store.close()
    sm = SessionManager(db_path=path + ".sessions")
    store = AnswerStore(path)
    try:
        srv = ExamAsyncServer(session_mgr=sm, store=store)
        assert srv.session_mgr.lookup(token).state == SessionState.SUBMITTED
        assert store.get_answer(token, "Q1") == "A"
        with pytest.raises(AlreadySubmittedError, match="already submitted"):
            store.save(token, "Q1", 3, "B").result(timeout=2)
    finally:
        sm.close()
        store.close()


def test_deadline_window_waits_for_slow_preparation(tmp_path, monkeypatch):
    from experiments import e3_deadline_spike as e3

    request = e3._Conn.request

    async def slow_setup(self, kind, **fields):
        result = await request(self, kind, **fields)
        if kind == "SAVE":
            await asyncio.sleep(2.2)
        return result

    monkeypatch.setattr(e3._Conn, "request", slow_setup)
    cfg = {"experiment": "E3_deadline_spike", "n_clients": 3,
           "arrival_s": 0.01, "spike_s": 0.1, "saves_per_client": 1,
           "flush_mode": {"policy": "group"}}
    summary = e3.run_one(cfg, 1, "127.0.0.1", 0, True, tmp_path)
    assert summary["ready_clients"] == summary["submission_attempts"] == 3
    assert summary["completed"] == 3
    assert summary["setup_s"] >= 2.2
    assert summary["late_submissions"] == 0


def test_full_store_queue_rejects_without_blocking_then_recovers(tmp_path):
    class GatedStore(AnswerStore):
        def _commit_batch(self, db, batch):
            entered.set()
            assert release.wait(timeout=5)
            super()._commit_batch(db, batch)

    entered, release = threading.Event(), threading.Event()
    st = GatedStore(str(tmp_path / "queue.db"), max_pending=1)
    st.set_flush_mode("per_save")
    try:
        first = st.save("s", "Q1", 1, "A")
        assert entered.wait(timeout=2)
        second = st.save("s", "Q2", 2, "B")
        with pytest.raises(QueueFullError):
            st.save("s", "Q3", 3, "C")
        release.set()
        first.result(timeout=2)
        second.result(timeout=2)
        st.save("s", "Q3", 3, "C").result(timeout=2)
        assert len(st.held("s")) == 3
    finally:
        release.set()
        st.close()


def test_shutdown_drains_accepted_save_and_sends_ack():
    async def scenario():
        st = _MockStore(defer_commit=True)
        srv = ExamAsyncServer(
            session_mgr=_MockSessionManager(),
            store=st,
            config=ServerConfig(host="127.0.0.1", port=0, shutdown_timeout_s=1),
        )
        await srv.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", srv.bound_port)
        decoder = protocol.FrameDecoder()

        async def recv():
            while True:
                data = await asyncio.wait_for(reader.read(4096), 2)
                assert data, "server closed before acknowledging the accepted save"
                messages = decoder.feed(data)
                if messages:
                    return messages[0]

        writer.write(protocol.encode("LOGIN", {"student_id": "S1"}))
        await writer.drain()
        token = (await recv())["session"]
        writer.write(
            protocol.encode("SAVE", {"session": token, "seq": 1, "qid": "Q1", "answer": "A"})
        )
        await writer.drain()
        async with asyncio.timeout(2):
            while not st.pending_futures:
                await asyncio.sleep(0)
        stopping = asyncio.create_task(srv.stop())
        await asyncio.sleep(0)
        assert not stopping.done()
        st.flush_all()
        assert (await recv())["type"] == "ACK"
        await stopping
        writer.close()
        await writer.wait_closed()

    asyncio.run(scenario())


def test_independent_e3_seeds_do_not_reuse_submitted_sessions(tmp_path, monkeypatch):
    original_open = asyncio.open_connection
    attempts = 0

    async def transient_refusal(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionRefusedError("injected transient refusal")
        return await original_open(*args, **kwargs)

    monkeypatch.setattr(asyncio, "open_connection", transient_refusal)

    async def scenario():
        st = AnswerStore(str(tmp_path / "e3.db"))
        sm = SessionManager()
        srv = ExamAsyncServer(
            session_mgr=sm, store=st, config=ServerConfig(host="127.0.0.1", port=0)
        )
        await srv.start()
        try:
            cfg = {"n_clients": 2, "arrival_s": 0, "spike_s": 0.001, "saves_per_client": 1}
            runs = [await run_spike("127.0.0.1", srv.bound_port, cfg, s, True) for s in (1, 2)]
            assert [r["completed"] for r in runs] == [2, 2]
            assert runs[0]["run_id"] != runs[1]["run_id"]
            assert sum(r["connect_retries"] for r in runs) == 1
        finally:
            await srv.stop()
            st.close()
            sm.close()

    asyncio.run(scenario())


def test_missing_or_rehearsal_seed_cannot_pass_evidence_gate(tmp_path):
    expected = {"E1_concurrency": ["v1_threaded_n100"]}
    for seed in range(1, 6):
        folder = tmp_path / "E1_concurrency/v1_threaded_n100" / str(seed)
        folder.mkdir(parents=True)
        for name in ("summary.json", "settings.json", "environment.txt"):
            (folder / name).write_text("{}")
        (folder / "summary.json").write_text(
            json.dumps(
                {
                    "n_clients": 100,
                    "ok": 100,
                    "failed": 0,
                    "server": {"cpu_pct_peak": 50, "rss_mb_peak": 25, "handles_peak": 100},
                }
            )
        )
        record_run(
            folder,
            "E1_concurrency",
            "v1_threaded_n100",
            seed,
            "linux_lab",
            {"scope": "full"},
            {"source_sha256": "test-source"},
        )
    assert validate_suite(tmp_path, expected=expected) == []
    meta = tmp_path / "E1_concurrency/v1_threaded_n100/5/run.json"
    meta.unlink()
    assert any("/5" in e for e in validate_suite(tmp_path, expected=expected))
    record_run(
        meta.parent,
        "E1_concurrency",
        "v1_threaded_n100",
        5,
        "local_rehearsal",
        {"scope": "rehearsal"},
        {"source_sha256": "test-source"},
    )
    assert any("context" in e for e in validate_suite(tmp_path, expected=expected))
    record_run(
        meta.parent,
        "E1_concurrency",
        "v1_threaded_n100",
        5,
        "linux_lab",
        {"scope": "full"},
        {"source_sha256": "test-source"},
    )
    (meta.parent / "summary.json").write_text('{"tampered": true}')
    assert any("changed artifact" in e for e in validate_suite(tmp_path, expected=expected))


def test_failed_persistence_does_not_publish_session(monkeypatch):
    sm = SessionManager()
    persist = sm._persist

    def fail(_):
        raise OSError("disk unavailable")

    monkeypatch.setattr(sm, "_persist", fail)
    with pytest.raises(OSError):
        sm.create("S1")
    assert sm._by_student == {}
    monkeypatch.setattr(sm, "_persist", persist)
    sess = sm.create("S1")
    monkeypatch.setattr(sm, "_persist", fail)
    with pytest.raises(OSError):
        sm.mark_submitted(sess.token)
    assert sess.state == SessionState.NEW
    monkeypatch.setattr(sm, "_persist", persist)
    sm.activate(sess.token)
    assert sess.state == SessionState.ACTIVE


def test_results_json_is_aggregated(tmp_path):
    from experiments.process import aggregate

    folder = tmp_path / "E3/nodelay_on_group/1"
    folder.mkdir(parents=True)
    (folder / "results.json").write_text(json.dumps({"completed": 20}))
    assert aggregate(tmp_path / "E3")["nodelay_on_group"]["completed"]["mean"] == 20


def test_capacity_model_uses_mean_and_finite_burst():
    from experiments.capacity_model import finite_timewait, little, mm1

    assert little(400, 25) == 10
    assert finite_timewait(400, 5) == 2000
    assert finite_timewait(400, 120) == 24000
    assert mm1(800, 472)["stable"] is False
    assert mm1(800, 472)["mean_response_ms"] is None
    assert mm1(400, 500)["mean_response_ms"] == 10


def test_invalid_save_does_not_activate_session(tmp_path):
    class Writer:
        def write(self, data):
            pass

        async def drain(self):
            pass

    async def scenario():
        sm = SessionManager()
        sess = sm.create("S1")
        st = AnswerStore(str(tmp_path / "state.db"))
        srv = ExamAsyncServer(session_mgr=sm, store=st)
        fields = {"peer_ip": "127.0.0.1", "conn_id": 1,
                  "bound_session": sess.token, "writer": Writer()}
        try:
            await srv._dispatch(msg={"type": "SAVE", "session": sess.token,
                                     "seq": False, "qid": "Q1"}, **fields)
            assert sess.state == SessionState.NEW
            await srv._dispatch(msg={"type": "SAVE", "session": sess.token,
                                     "seq": 1, "qid": "Q1", "answer": "A"}, **fields)
            assert sess.state == SessionState.ACTIVE
        finally:
            st.close()
            sm.close()
    asyncio.run(scenario())
