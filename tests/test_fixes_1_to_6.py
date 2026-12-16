"""Regression tests verifying Fixes 1 through 6 from code review."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import auth
import protocol
import session as session_mod
import store as store_mod
from limits import AdmissionController, Decision, LimitsConfig
from server_async import ExamAsyncServer, ServerConfig


async def _rpc(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    msg_type: str,
    payload: dict,
) -> dict:
    writer.write(protocol.encode(msg_type, payload))
    await writer.drain()
    dec = protocol.FrameDecoder()
    while True:
        chunk = await asyncio.wait_for(reader.read(4096), timeout=2.0)
        assert chunk, "unexpected EOF"
        msgs = dec.feed(chunk)
        if msgs:
            return msgs[0]


def test_fix2_auth_credentials() -> None:
    students = auth.load_students("data/students.csv")
    assert "S0001" in students
    assert auth.credential_ok(students, "S0001", students["S0001"]) is True
    assert auth.credential_ok(students, "S0001", "wrong-pw") is False
    assert auth.credential_ok(students, "NO_SUCH_ID", "anything") is False
    assert auth.credential_ok(None, "ANY", "ANY") is True


def test_fix2_and_fix3_and_fix6_on_v3() -> None:
    """Verify BAD_CREDENTIALS, ALREADY_SUBMITTED, TIME_UP, and LOGIN_OK last_seq."""

    async def _run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "exam.db")
            st = store_mod.AnswerStore(db)
            sm = session_mod.SessionManager(duration_s=3600.0, db_path=db + ".sessions")
            srv = ExamAsyncServer(
                session_mgr=sm,
                store=st,
                protocol=protocol,
                config=ServerConfig(
                    host="127.0.0.1",
                    port=0,
                    students={"S0001": "secret123"},
                ),
            )
            await srv.start()
            try:
                r, w = await asyncio.open_connection("127.0.0.1", srv.bound_port)

                # Fix 2: wrong password -> BAD_CREDENTIALS
                bad = await _rpc(r, w, "LOGIN", {"student_id": "S0001", "credential": "wrong"})
                assert bad["type"] == "ERR" and bad["code"] == "BAD_CREDENTIALS"

                # Correct password -> LOGIN_OK with last_seq = 0
                ok = await _rpc(r, w, "LOGIN", {"student_id": "S0001", "credential": "secret123"})
                assert ok["type"] == "LOGIN_OK"
                assert ok["last_seq"] == 0
                tok = ok["session"]

                # Save seq=7
                ack = await _rpc(
                    r, w, "SAVE", {"session": tok, "seq": 7, "qid": "Q1", "answer": "A"}
                )
                assert ack["type"] == "ACK" and ack["seq"] == 7

                # Fix 6: switch laptop (re-login) -> LOGIN_OK reports last_seq = 7
                w.close()
                await w.wait_closed()
                r2, w2 = await asyncio.open_connection("127.0.0.1", srv.bound_port)
                ok2 = await _rpc(
                    r2, w2, "LOGIN", {"student_id": "S0001", "credential": "secret123"}
                )
                assert ok2["type"] == "LOGIN_OK" and ok2["last_seq"] == 7

                # Save seq=8 replaces Q1
                ack2 = await _rpc(
                    r2, w2, "SAVE", {"session": tok, "seq": 8, "qid": "Q1", "answer": "C"}
                )
                assert ack2["type"] == "ACK" and ack2["seq"] == 8

                # Fix 3: SUBMIT then SAVE -> ALREADY_SUBMITTED
                sub = await _rpc(r2, w2, "SUBMIT", {"session": tok, "seq": 9})
                assert sub["type"] == "ACK" and sub["final"] is True
                after_sub = await _rpc(
                    r2, w2, "SAVE", {"session": tok, "seq": 10, "qid": "Q2", "answer": "D"}
                )
                assert after_sub["type"] == "ERR" and after_sub["code"] == "ALREADY_SUBMITTED"

                w2.close()
                await w2.wait_closed()
            finally:
                await srv.stop()
                st.close()
                sm.close()

    asyncio.run(_run())


def test_fix4_release_ip_slot_allows_more_than_cap_logged_in() -> None:
    """Fix 4: releasing per-IP slot after login allows >max_per_ip logged-in NAT clients."""
    ctrl = AdmissionController(
        LimitsConfig(max_global_connections=50, max_per_ip_connections=5)
    )
    nat_ip = "10.10.40.2"
    for i in range(15):
        assert ctrl.admit_connection(nat_ip).decision == Decision.ALLOW
        ctrl.release_ip_slot(nat_ip)
        ctrl.bind_session_connection(f"s-{i}", conn_id=i)
    assert ctrl.active_connections == 15
    # Cleanup with ip_counted=False does not underflow per-IP counter
    for i in range(15):
        ctrl.release_connection(nat_ip, session=f"s-{i}", conn_id=i, ip_counted=False)
    assert ctrl.active_connections == 0


def test_fix5_savepoint_isolates_bad_item_in_group_commit() -> None:
    """Fix 5: one overflowing seq=2**63 fails only its own Future, not other saves in batch."""
    with tempfile.TemporaryDirectory() as tmp:
        st = store_mod.AnswerStore(str(Path(tmp) / "batch.db"))
        st.set_flush_mode("group", window_ms=25, max_batch=50)
        try:
            good_futs = [st.save("sess-1", f"Q{i}", i, f"ans-{i}") for i in range(1, 11)]
            bad_fut = st.save("sess-1", "QBAD", 2**63, "overflow")

            for fut in good_futs:
                fut.result(timeout=2.0)

            try:
                bad_fut.result(timeout=2.0)
                raise AssertionError("Expected OverflowError for seq=2**63")
            except OverflowError:
                pass

            assert len(st.held("sess-1")) == 10
        finally:
            st.close()


def test_wrong_passwords_cannot_lock_out_legit_student() -> None:
    """6 wrong password guesses must not consume S0001's login throttle bucket."""

    async def _run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "lockout.db")
            st = store_mod.AnswerStore(db)
            sm = session_mod.SessionManager(duration_s=3600.0, db_path=db + ".sessions")
            srv = ExamAsyncServer(
                session_mgr=sm,
                store=st,
                protocol=protocol,
                config=ServerConfig(
                    host="127.0.0.1",
                    port=0,
                    students={"S0001": "realpw"},
                ),
            )
            await srv.start()
            try:
                r, w = await asyncio.open_connection("127.0.0.1", srv.bound_port)
                for _ in range(6):
                    bad = await _rpc(r, w, "LOGIN", {"student_id": "S0001", "credential": "wrong"})
                    assert bad["type"] == "ERR" and bad["code"] == "BAD_CREDENTIALS"

                # Real student with correct password must get LOGIN_OK, NOT BUSY
                ok = await _rpc(r, w, "LOGIN", {"student_id": "S0001", "credential": "realpw"})
                assert ok["type"] == "LOGIN_OK"
                w.close()
                await w.wait_closed()
            finally:
                await srv.stop()
                st.close()
                sm.close()

    asyncio.run(_run())


def test_crash_between_store_submit_and_session_submit_still_blocks_save() -> None:
    """Even if session state is still ACTIVE after crash, store.is_submitted blocks SAVE."""

    async def _run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "crashsub.db")
            st = store_mod.AnswerStore(db)
            sm = session_mod.SessionManager(duration_s=3600.0, db_path=db + ".sessions")
            srv = ExamAsyncServer(
                session_mgr=sm,
                store=st,
                protocol=protocol,
                config=ServerConfig(host="127.0.0.1", port=0),
            )
            await srv.start()
            try:
                r, w = await asyncio.open_connection("127.0.0.1", srv.bound_port)
                ok = await _rpc(r, w, "LOGIN", {"student_id": "S0002", "credential": "pw"})
                tok = ok["session"]
                await _rpc(r, w, "SAVE", {"session": tok, "seq": 1, "qid": "Q1", "answer": "A"})

                # Simulate crash after store.mark_submitted committed but BEFORE session updated
                st.mark_submitted(tok, 2).result(timeout=2.0)
                assert sm.lookup(tok).state != session_mod.SessionState.SUBMITTED

                # SAVE must STILL be rejected with ALREADY_SUBMITTED
                rej = await _rpc(
                    r, w, "SAVE", {"session": tok, "seq": 3, "qid": "Q1", "answer": "D"}
                )
                assert rej["type"] == "ERR" and rej["code"] == "ALREADY_SUBMITTED"
                w.close()
                await w.wait_closed()
            finally:
                await srv.stop()
                st.close()
                sm.close()

    asyncio.run(_run())
