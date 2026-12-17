import asyncio
import random
from importlib import import_module

import pytest

import protocol


def e8_module():
    module = import_module("experiments.e8_tcp_tuning")
    return module


@pytest.mark.asyncio
async def test_invalid_paper_closes_peer_even_when_error_traceback_is_retained():
    module = e8_module()
    closed = asyncio.Event()

    async def peer(reader, writer):
        decoder = protocol.FrameDecoder()
        try:
            while data := await reader.read(4096):
                for message in decoder.feed(data):
                    if message["type"] == "LOGIN":
                        writer.write(protocol.encode("LOGIN_OK", {"session": "test-token"}))
                    elif message["type"] == "GET_PAPER":
                        writer.write(protocol.encode("PAPER_CHUNK", {
                            "i": 0, "n": 0, "data": "QQ==",
                        }))
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            closed.set()

    server = await asyncio.start_server(peer, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        with pytest.raises(ValueError) as failure:
            await module.download_paper("127.0.0.1", port)
        assert failure.value is not None
        await asyncio.wait_for(closed.wait(), timeout=2)
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_timewait_new_sockets_are_distinct_from_net_count(monkeypatch):
    module = import_module("experiments.e4_timewait")
    snapshots = iter([{"kept", "expired"}, {"kept", "new1", "new2"}])
    monkeypatch.setattr(module, "snapshot_time_wait_sockets", lambda: next(snapshots))

    async def worker(*args):
        return {"ok": 1, "eaddrnotavail": 0, "other_err": 0, "lats_ms": [1.0]}

    monkeypatch.setattr(module, "_run_persistent_worker", worker)
    result = await module.run_e4("127.0.0.1", 1, "persistent", 1, 1)
    assert result["time_wait_delta"] == 1
    assert result["new_time_wait_sockets"] == 2
    assert result["expired_time_wait_sockets"] == 1


@pytest.mark.asyncio
async def test_bounded_batches_consume_all_coalesced_replies(monkeypatch):
    module = import_module("experiments.security_traffic")
    received = 0

    async def peer(reader, writer):
        nonlocal received
        decoder = protocol.FrameDecoder()
        try:
            while data := await reader.read(65536):
                response = []
                for message in decoder.feed(data):
                    if message["type"] == "LOGIN":
                        response.append(protocol.encode("LOGIN_OK", {"session": "t"}))
                    else:
                        received += 1
                        response.append(protocol.encode("ACK" if received <= 5 else "BUSY"))
                writer.write(b"".join(response))
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(peer, "127.0.0.1", 0)
    connect = asyncio.open_connection
    port = server.sockets[0].getsockname()[1]

    async def redirect(host, requested_port):
        assert host == "10.10.40.20"
        assert requested_port == port
        return await connect("127.0.0.1", port)

    monkeypatch.setattr(module.asyncio, "open_connection", redirect)
    try:
        result = await module.requests(port, 0.3)
        assert result["requests_sent"] == received
        assert 20 <= received <= 80
        assert result["replies_by_type"] == {"ACK": 5, "BUSY": received - 5}
    finally:
        server.close()
        await server.wait_closed()


def test_timer_observations_retain_and_flag_an_increase():
    module = import_module("experiments.e5_failures")
    student = module.Student(1, 0, {}, random.Random(1))
    for remaining in (100.0, 99.0, 98.0, 100.0):
        student._observe_remaining({"remaining": remaining})
    assert student.timer_inconsistencies == 1
    assert [r["remaining"] for r in student.remaining_samples] == [100.0, 99.0, 98.0, 100.0]


def test_source_signature_works_under_a_tmp_parent(tmp_path, monkeypatch):
    module = import_module("experiments.evidence")
    root = tmp_path / "tmp" / "graded_project"
    root.mkdir(parents=True)
    source = root / "app.py"
    source.write_text("value = 1\n")
    monkeypatch.setattr(module, "ROOT", root)
    first = module.source_digest()
    source.write_text("value = 2\n")
    second = module.source_digest()
    assert first != second
    (root / "results").mkdir()
    (root / "results" / "generated.py").write_text("ignored = True\n")
    assert module.source_digest() == second


def test_source_archive_runs_without_git(tmp_path, monkeypatch):
    module = import_module("experiments.evidence")
    (tmp_path / "app.py").write_text("value = 1\n")
    monkeypatch.setattr(module, "ROOT", tmp_path)

    def no_git(*args, **kwargs):
        raise FileNotFoundError("git is not installed")

    monkeypatch.setattr(module.subprocess, "check_output", no_git)
    identity = module.source_identity()
    assert identity["git_sha"] == "unversioned"
    assert identity["worktree_dirty"] is True
    assert len(identity["source_sha256"]) == 64
