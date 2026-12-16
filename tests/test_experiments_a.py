"""Unit tests for Member A's experiment scripts (E2, E4, E7) and analytical helpers."""

from __future__ import annotations

import asyncio
from pathlib import Path

from experiments.e2_burst import classify_retransmit_bucket, summarize_results
from experiments.e4_timewait import run_e4
from experiments.e7_security import run_slow_client_attack
from limits import AdmissionController, LimitsConfig
from server_async import ExamAsyncServer, ServerConfig
from tests.test_server_async import _MockProtocol, _MockSessionManager, _MockStore


def test_e2_retransmit_bucketing_and_summary() -> None:
    assert classify_retransmit_bucket(15.0) == "0_rto"
    assert classify_retransmit_bucket(1050.0) == "1_rto_1s"
    assert classify_retransmit_bucket(3100.0) == "2_rto_3s"
    assert classify_retransmit_bucket(7200.0) == "3plus_rto_7s"

    records = [
        {"connect_ms": 10.0, "outcome": "ok", "bucket": "0_rto"},
        {"connect_ms": 1100.0, "outcome": "ok", "bucket": "1_rto_1s"},
        {"connect_ms": 15000.0, "outcome": "timeout", "bucket": "timeout"},
    ]
    summary = summarize_results(records)
    assert summary["total"] == 3
    assert summary["ok"] == 2
    assert summary["failed"] == 1
    assert summary["retransmit_buckets"]["1_rto_1s"] == 1


def test_e4_persistent_and_short_lived_against_v3() -> None:
    async def _run() -> None:
        limits = AdmissionController(
            LimitsConfig(session_rate_per_sec=1000.0, session_burst=1000.0)
        )
        server = ExamAsyncServer(
            session_mgr=_MockSessionManager(),
            store=_MockStore(),
            protocol=_MockProtocol,
            limits=limits,
            config=ServerConfig(host="127.0.0.1", port=0),
        )
        await server.start()
        try:
            res_p = await run_e4("127.0.0.1", server.bound_port, "persistent", 5, 4)
            assert res_p["total_ok"] == 20
            assert res_p["eaddrnotavail_errors"] == 0
            assert res_p["p95_ms"] >= 0.0

            res_s = await run_e4("127.0.0.1", server.bound_port, "short_lived", 3, 3)
            assert res_s["total_ok"] == 9
            assert res_s["p95_ms"] >= 0.0
        finally:
            await server.stop()

    asyncio.run(_run())


def test_e7_slow_client_evicted_by_v3() -> None:
    async def _run() -> None:
        limits = AdmissionController(LimitsConfig(pre_login_timeout_s=0.15))
        server = ExamAsyncServer(
            session_mgr=_MockSessionManager(),
            store=_MockStore(),
            protocol=_MockProtocol,
            limits=limits,
            config=ServerConfig(host="127.0.0.1", port=0, pre_login_timeout_s=0.15),
        )
        await server.start()
        try:
            res = await run_slow_client_attack("127.0.0.1", server.bound_port, 5, hold_s=1.0)
            assert res["opened"] == 5
            assert res["evicted_by_server"] == 5
        finally:
            await server.stop()

    asyncio.run(_run())


def test_member_a_docs_exist() -> None:
    assert Path("docs/model.md").exists()
    assert Path("docs/report_member_a.md").exists()
