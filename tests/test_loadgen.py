"""Tests for Tasks C2/C3: load-generator client and launcher.

Integration tests start the real V1 (threaded) and V3 (async) servers as subprocesses.
"""

from __future__ import annotations

import asyncio
import random
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from loadgen.client import ClientParams, _backoff, run_client
from loadgen.launcher import jain_index, plan_clients, summarize

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(script: str, port: int, cwd: Path) -> subprocess.Popen:
    env = {"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin:/usr/local/bin"}
    import os

    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / script), "--host", "127.0.0.1", "--port", str(port)],
        cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return proc
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError(f"{script} did not start")


@pytest.mark.parametrize("script", ["server_threaded.py", "server_async.py"])
def test_clients_complete_against_real_servers(script, tmp_path):
    port = _free_port()
    proc = _start_server(script, port, tmp_path)
    try:
        params = ClientParams(
            exam_s=1.5, autosave_s=0.4, heartbeat_s=0.5, disconnect_prob=0.3, request_timeout_s=5
        )

        async def go():
            return await asyncio.gather(
                *[
                    run_client("127.0.0.1", port, f"S{i:04d}", params, random.Random(i))
                    for i in range(1, 21)
                ]
            )

        recs = asyncio.run(go())
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    assert all(r.ok for r in recs), [r.errors for r in recs if not r.ok]
    assert sum(r.saves_acked for r in recs) > 20
    assert sum(r.reconnects for r in recs) >= 1, "some clients should have dropped and resumed"


def test_plan_is_deterministic_and_matches_mix():
    mix = {"campus": 0.5, "broadband": 0.3, "mobile": 0.2}
    cfg = {"n_clients": 1000, "arrival_s": 10, "profile_mix": mix}
    a, b = plan_clients(cfg, 7), plan_clients(cfg, 7)
    assert a == b
    assert plan_clients(cfg, 8) != a
    share = sum(1 for c in a if c["group"] == "campus") / len(a)
    assert 0.44 < share < 0.56
    assert all(0 <= c["start_delay_s"] <= 10 for c in a)


def test_poisson_arrivals_are_increasing():
    plan = plan_clients({"n_clients": 50, "arrival_s": 10, "arrival_dist": "poisson"}, 1)
    t = [c["start_delay_s"] for c in plan]
    assert t == sorted(t)


def test_jain_index():
    assert jain_index([5, 5, 5, 5]) == pytest.approx(1.0)
    assert jain_index([1, 0, 0, 0]) == pytest.approx(0.25)
    assert jain_index([]) == 0.0


def test_backoff_respects_retry_hint_and_cap():
    p = ClientParams(backoff_base_s=0.5, backoff_cap_s=30)
    rng = random.Random(1)
    assert _backoff(0, p, rng) <= 0.75
    assert _backoff(20, p, rng) <= 45  # cap 30 * 1.5
    assert _backoff(0, p, rng, floor_s=2.0) >= 2.0


def test_summarize_counts():
    recs = [
        {"ok": True, "group": "campus", "retries": 0, "busy": 0, "reconnects": 0, "saves_acked": 2,
         "connect_ms": 1.0, "login_ms": 2.0, "paper_ms": 3.0, "submit_ms": 4.0},
        {"ok": False, "group": "mobile", "retries": 2, "busy": 1, "reconnects": 1, "saves_acked": 0,
         "connect_ms": None, "login_ms": None, "paper_ms": None, "submit_ms": None},
    ]
    s = summarize(recs, 1.0)
    assert (s["ok"], s["failed"], s["retries"], s["busy"]) == (1, 1, 2, 1)
    assert s["per_group"]["campus"]["ok"] == 1
