"""Tests for P0/P1 hardening: atomic submit guard, strict int/qid validation,
E2 login summary separation, evidence validator, and report table builder."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import protocol
import session as session_mod
import store as store_mod
from experiments.build_report_tables import build_tables
from experiments.e2_burst import summarize_results
from experiments.validate_evidence import build_manifest, validate_manifest
from server_async import ExamAsyncServer, ServerConfig
from store import AlreadySubmittedError


def test_store_atomic_submit_boundary_rejects_save_in_same_batch() -> None:
    """Atomic submission boundary inside _commit_batch rejects SAVE after SUBMIT."""
    with tempfile.TemporaryDirectory() as tmp:
        st = store_mod.AnswerStore(str(Path(tmp) / "atomic.db"))
        st.set_flush_mode("group", window_ms=25, max_batch=50)
        try:
            f_sub = st.mark_submitted("sess-1", 1)
            f_save = st.save("sess-1", "Q1", 2, "late-edit")
            f_sub.result(timeout=2.0)
            try:
                f_save.result(timeout=2.0)
                raise AssertionError("Expected AlreadySubmittedError inside writer transaction")
            except AlreadySubmittedError:
                pass
            assert st.held("sess-1") == []
        finally:
            st.close()


def test_v3_rejects_bool_and_float_seq_and_non_str_qid() -> None:
    """Strict type validation: bool/float seq and non-string qid must return BAD_REQUEST."""

    async def _run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "strict.db")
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

                async def rpc(t: str, p: dict) -> dict:
                    w.write(protocol.encode(t, p))
                    await w.drain()
                    dec = protocol.FrameDecoder()
                    while True:
                        msgs = dec.feed(await asyncio.wait_for(r.read(4096), timeout=2.0))
                        if msgs:
                            return msgs[0]

                tok = (await rpc("LOGIN", {"student_id": "S1", "credential": "pw"}))["session"]
                for bad in (
                    {"session": tok, "seq": True, "qid": "Q1", "answer": "A"},
                    {"session": tok, "seq": 1.9, "qid": "Q1", "answer": "A"},
                    {"session": tok, "seq": 1, "qid": 123, "answer": "A"},
                ):
                    res = await rpc("SAVE", bad)
                    assert res["type"] == "ERR" and res["code"] == "BAD_REQUEST"
                w.close()
                await w.wait_closed()
            finally:
                await srv.stop()
                st.close()
                sm.close()

    asyncio.run(_run())


def test_e2_summarize_separates_connect_login_and_total_ms() -> None:
    """Synthetic 2 ms connect + 2500 ms LOGIN produces distinct summaries."""
    recs = [
        {"connect_ms": 2.0, "login_ms": 2500.0, "outcome": "ok", "bucket": "0_rto"},
        {"connect_ms": 4.0, "login_ms": 100.0, "outcome": "ok", "bucket": "0_rto"},
    ]
    s = summarize_results(recs)
    assert s["attempted"] == 2 and s["login_ok"] == 2
    assert s["connect_ms"]["max"] == 4.0
    assert s["login_rpc_ms"]["max"] == 2500.0
    assert s["login_completion_ms"]["max"] == 2502.0


def test_validate_evidence_and_build_report_tables() -> None:
    """Validate real evidence/manifest.json and table builder."""
    assert validate_manifest(Path("evidence/manifest.json")) == []
    md = build_tables(Path("evidence"))
    assert "E4 — Connection Reuse" in md
    assert "E5 — Failures & Recovery on V3" in md

    # Deleting a file or tampering hash must fail validation
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "a_seed1.json").write_text('{"x": 1}', encoding="utf-8")
        m_path = d / "manifest.json"
        build_manifest(d, m_path)
        assert validate_manifest(m_path) == []
        (d / "a_seed1.json").write_text('{"x": 2}', encoding="utf-8")
        errs = validate_manifest(m_path)
        assert any("SHA-256 mismatch" in e for e in errs)
