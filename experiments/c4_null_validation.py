"""Task C4: Load-generator validation against a null echo/ACK server.

Proves the asyncio load generator itself (CPU, ephemeral ports, file descriptors)
is NOT the bottleneck when driving high concurrency.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402


async def _null_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    dec = protocol.FrameDecoder()
    try:
        while True:
            data = await reader.read(4096)
            if not data:
                break
            for msg in dec.feed(data):
                mtype = msg.get("type")
                if mtype == "LOGIN":
                    writer.write(
                        protocol.encode("LOGIN_OK", {"session": "null-tok", "remaining": 3600})
                    )
                else:
                    writer.write(
                        protocol.encode("ACK", {"seq": msg.get("seq", 0), "remaining": 3600})
                    )
            await writer.drain()
    except (ConnectionResetError, BrokenPipeError):
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


async def _run_null_client(host: str, port: int, n_msgs: int) -> tuple[bool, list[float]]:
    lats: list[float] = []
    try:
        reader, writer = await asyncio.open_connection(host, port)
        dec = protocol.FrameDecoder()

        async def rpc(mtype: str, payload: dict[str, Any]) -> None:
            t0 = time.perf_counter()
            writer.write(protocol.encode(mtype, payload))
            await writer.drain()
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    raise EOFError("closed")
                if dec.feed(chunk):
                    break
            lats.append((time.perf_counter() - t0) * 1000.0)

        await rpc("LOGIN", {"student_id": "null", "credential": "pw"})
        for i in range(1, n_msgs + 1):
            await rpc("SAVE", {"session": "null-tok", "seq": i, "qid": f"q{i}", "answer": "A"})

        writer.close()
        await writer.wait_closed()
        return True, lats
    except Exception:
        return False, lats


async def run_validation(n_clients: int = 500, msgs_per_client: int = 10) -> dict[str, Any]:
    server = await asyncio.start_server(_null_handler, "127.0.0.1", 0, backlog=2048)
    port = int(server.sockets[0].getsockname()[1])
    t0 = time.perf_counter()
    try:
        results = await asyncio.gather(
            *(_run_null_client("127.0.0.1", port, msgs_per_client) for _ in range(n_clients))
        )
    finally:
        server.close()
        await server.wait_closed()

    elapsed_s = max(0.001, time.perf_counter() - t0)
    ok_clients = sum(1 for ok, _ in results if ok)
    all_lats = sorted(lat for _, ls in results for lat in ls)
    total_msgs = len(all_lats)
    p50 = all_lats[len(all_lats) // 2] if all_lats else 0.0
    p95 = all_lats[int(len(all_lats) * 0.95)] if all_lats else 0.0
    p99 = all_lats[int(len(all_lats) * 0.99)] if all_lats else 0.0

    return {
        "n_clients": n_clients,
        "ok_clients": ok_clients,
        "failed_clients": n_clients - ok_clients,
        "msgs_per_client": msgs_per_client,
        "total_rpcs": total_msgs,
        "elapsed_s": round(elapsed_s, 3),
        "throughput_rpc_s": round(total_msgs / elapsed_s, 1),
        "mean_ms": round(statistics.fmean(all_lats), 3) if all_lats else 0.0,
        "p50_ms": round(p50, 3),
        "p95_ms": round(p95, 3),
        "p99_ms": round(p99, 3),
    }


def main() -> None:
    p = argparse.ArgumentParser(description="C4: Null-server load-generator validation")
    p.add_argument("--clients", type=int, default=500)
    p.add_argument("--msgs", type=int, default=10)
    p.add_argument("--out", default="results/C4_null_validation/summary.json")
    a = p.parse_args()
    res = asyncio.run(run_validation(a.clients, a.msgs))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
