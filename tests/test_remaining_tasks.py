"""Unit tests for C4 null-server validation, E6, E8, and V2 bounded thread pool."""

from __future__ import annotations

import asyncio
import socket
import tempfile
from pathlib import Path

import protocol
from experiments.c4_null_validation import run_validation
from experiments.e6_heterogeneous import jains_fairness
from server_pool import BoundedPoolExamServer


def test_c4_null_server_validation() -> None:
    res = asyncio.run(run_validation(n_clients=20, msgs_per_client=5))
    assert res["ok_clients"] == 20
    assert res["failed_clients"] == 0
    assert res["total_rpcs"] == 120  # 20 * (1 LOGIN + 5 SAVE)
    assert res["throughput_rpc_s"] > 0


def test_e6_jains_fairness() -> None:
    assert jains_fairness([10.0, 10.0, 10.0]) == 1.0
    assert 0.3 < jains_fairness([1.0, 10.0, 100.0]) < 0.6


def test_v2_bounded_pool_starves_beyond_max_workers() -> None:
    """Prove V2 bounded thread pool serves max_workers persistent clients
    and starves client max_workers + 1 until a slot frees up."""
    with tempfile.TemporaryDirectory() as tmp:
        srv = BoundedPoolExamServer(
            host="127.0.0.1",
            port=0,
            max_workers=2,
            db_path=str(Path(tmp) / "v2.db"),
        )
        srv.start()
        sockets: list[socket.socket] = []
        try:
            # 2 persistent clients occupy all 2 worker threads
            for i in range(2):
                s = socket.create_connection(("127.0.0.1", srv.bound_port), timeout=2.0)
                s.settimeout(2.0)
                s.sendall(protocol.encode("LOGIN", {"student_id": f"v2-{i}", "credential": "pw"}))
                dec = protocol.FrameDecoder()
                msgs = dec.feed(s.recv(4096))
                assert msgs and msgs[0]["type"] == "LOGIN_OK"
                sockets.append(s)

            # 3rd client connects (kernel accepts) but receives no reply while workers are pinned
            s3 = socket.create_connection(("127.0.0.1", srv.bound_port), timeout=2.0)
            s3.settimeout(0.25)
            s3.sendall(protocol.encode("LOGIN", {"student_id": "v2-starved", "credential": "pw"}))
            try:
                s3.recv(4096)
                raise AssertionError("Expected worker starvation timeout on 3rd client")
            except TimeoutError:
                pass
            s3.close()
        finally:
            for s in sockets:
                s.close()
            srv.stop()
