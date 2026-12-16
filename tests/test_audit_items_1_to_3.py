"""Regression tests for Audit Items 1, 2, and 3."""

from __future__ import annotations

import asyncio
import base64
import tempfile
from pathlib import Path

import protocol
import session as session_mod
import store as store_mod
from loadgen.client import ClientParams, run_client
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


def test_item1_cancelled_save_future_does_not_kill_writer() -> None:
    """Item 1: Cancelling a pending save Future must not crash the SQLite writer thread."""
    with tempfile.TemporaryDirectory() as tmp:
        st = store_mod.AnswerStore(str(Path(tmp) / "cancel.db"))
        st.set_flush_mode("group", window_ms=30, max_batch=50)
        try:
            f_cancel = st.save("sess-1", "Q1", 1, "A")
            f_cancel.cancel()
            f_ok = st.save("sess-1", "Q2", 2, "B")
            f_ok.result(timeout=2.0)

            # Follow-up save in a new batch must still commit cleanly
            f_later = st.save("sess-1", "Q3", 3, "C")
            f_later.result(timeout=2.0)
            held = dict(st.held("sess-1"))
            assert held["Q2"] == 2 and held["Q3"] == 3
        finally:
            st.close()


def test_item2_v3_rejects_malformed_save_submit_resume_with_bad_request() -> None:
    """Item 2: Malformed SAVE/SUBMIT/RESUME return BAD_REQUEST and server stays healthy."""

    async def _run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "val.db")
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
                tok = (await _rpc(r, w, "LOGIN", {"student_id": "S1", "credential": "pw"}))[
                    "session"
                ]

                for bad_save in (
                    {"session": tok, "qid": "Q1", "answer": "A"},  # missing seq
                    {"session": tok, "seq": "abc", "qid": "Q1", "answer": "A"},  # non-int seq
                    {"session": tok, "seq": -1, "qid": "Q1", "answer": "A"},  # negative seq
                    {"session": tok, "seq": 0, "qid": "Q1", "answer": "A"},  # zero seq
                    {"session": tok, "seq": 1, "qid": "", "answer": "A"},  # empty qid
                ):
                    res = await _rpc(r, w, "SAVE", bad_save)
                    assert res["type"] == "ERR" and res["code"] == "BAD_REQUEST"

                for bad_sub in (
                    {"session": tok},  # missing seq
                    {"session": tok, "seq": -5},  # negative seq
                    {"session": tok, "seq": "bad"},  # non-int seq
                ):
                    res = await _rpc(r, w, "SUBMIT", bad_sub)
                    assert res["type"] == "ERR" and res["code"] == "BAD_REQUEST"

                for bad_res in (
                    {"session": tok, "last_seq": -1},
                    {"session": tok, "last_seq": "nope"},
                ):
                    res = await _rpc(r, w, "RESUME", bad_res)
                    assert res["type"] == "ERR" and res["code"] == "BAD_REQUEST"

                # Server must still accept valid SAVE afterwards
                ok = await _rpc(
                    r, w, "SAVE", {"session": tok, "seq": 1, "qid": "Q1", "answer": "B"}
                )
                assert ok["type"] == "ACK" and ok["seq"] == 1
                w.close()
                await w.wait_closed()
            finally:
                await srv.stop()
                st.close()
                sm.close()

    asyncio.run(_run())


def test_item3_loadgen_client_fails_when_saves_rejected_despite_submit_ack() -> None:
    """Item 3: loadgen client must report rec.ok=False if earlier SAVEs failed."""

    async def _reject_save_handler(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        dec = protocol.FrameDecoder()
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                for msg in dec.feed(data):
                    t = msg.get("type")
                    if t == "LOGIN":
                        writer.write(
                            protocol.encode(
                                "LOGIN_OK", {"session": "tok1", "remaining": 3600, "last_seq": 0}
                            )
                        )
                    elif t == "GET_PAPER":
                        writer.write(
                            protocol.encode(
                                "PAPER_CHUNK",
                                {"i": 0, "n": 1, "data": base64.b64encode(b"Q1").decode()},
                            )
                        )
                    elif t == "SAVE":
                        writer.write(
                            protocol.encode("ERR", {"code": "REJECTED", "text": "forced failure"})
                        )
                    elif t == "HEARTBEAT":
                        writer.write(protocol.encode("ACK", {"remaining": 3599}))
                    elif t == "SUBMIT":
                        writer.write(
                            protocol.encode(
                                "ACK", {"seq": msg.get("seq", 1), "remaining": 3598, "final": True}
                            )
                        )
                await writer.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass
        finally:
            writer.close()

    async def _run() -> None:
        srv = await asyncio.start_server(_reject_save_handler, "127.0.0.1", 0)
        port = int(srv.sockets[0].getsockname()[1])
        try:
            params = ClientParams(
                exam_s=0.4,
                autosave_s=0.1,
                autosave_jitter=0.0,
                heartbeat_s=0.5,
                disconnect_prob=0.0,
            )
            rec = await run_client("127.0.0.1", port, "S0001", params=params)
            assert rec.saves_acked == 0
            assert len(rec.errors) >= 1
            assert rec.ok is False
        finally:
            srv.close()
            await srv.wait_closed()

    asyncio.run(_run())
