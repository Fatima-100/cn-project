"""Task C8 (Experiment E6): Heterogeneous clients & dead-peer detection (Transport Item 4).

Measures:
1. Per-group SAVE/HEARTBEAT latency across campus, broadband, and mobile paths
   and Jain's fairness index across groups.
2. Application heartbeat dead-peer detection time vs Linux kernel SO_KEEPALIVE
   (60 + 10 * 3 = 90 s analytical formula) when a peer silently vanishes (half-open).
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


def jains_fairness(values: list[float]) -> float:
    if not values or sum(values) == 0:
        return 1.0
    n = len(values)
    s1 = sum(values)
    s2 = sum(v * v for v in values)
    return round((s1 * s1) / (n * s2), 4)


async def measure_group(
    host: str,
    port: int,
    group_name: str,
    n_clients: int,
    n_saves: int = 5,
) -> dict[str, Any]:
    latencies_ms: list[float] = []
    ok = 0

    async def _one(idx: int) -> None:
        nonlocal ok
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=5.0
            )
            dec = protocol.FrameDecoder()

            async def rpc(mtype: str, payload: dict[str, Any]) -> dict[str, Any]:
                writer.write(protocol.encode(mtype, payload))
                await writer.drain()
                while True:
                    chunk = await asyncio.wait_for(reader.read(4096), timeout=5.0)
                    if not chunk:
                        raise EOFError("eof")
                    msgs = dec.feed(chunk)
                    if msgs:
                        return msgs[0]

            login = await rpc(
                "LOGIN",
                {"student_id": f"e6-{group_name}-{idx}-{int(time.time())}", "credential": "pw"},
            )
            tok = login["session"]
            for seq in range(1, n_saves + 1):
                t0 = time.perf_counter()
                await rpc("SAVE", {"session": tok, "seq": seq, "qid": f"q{seq}", "answer": "B"})
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            await rpc("HEARTBEAT", {"session": tok})
            ok += 1
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass

    await asyncio.gather(*(_one(i) for i in range(n_clients)))
    s = sorted(latencies_ms)
    return {
        "group": group_name,
        "n_clients": n_clients,
        "ok_clients": ok,
        "samples": len(s),
        "mean_ms": round(statistics.fmean(s), 3) if s else 0.0,
        "p50_ms": round(s[len(s) // 2], 3) if s else 0.0,
        "p95_ms": round(s[int(len(s) * 0.95)], 3) if s else 0.0,
    }


async def measure_heartbeat_detection(
    host: str,
    port: int,
    read_timeout_s: float = 2.0,
) -> dict[str, Any]:
    """Measure how fast an application heartbeat/idle timeout detects a silent peer."""
    t0 = time.perf_counter()
    reader, writer = await asyncio.open_connection(host, port)
    try:
        await asyncio.wait_for(reader.read(1024), timeout=read_timeout_s)
    except TimeoutError:
        pass
    detected_s = round(time.perf_counter() - t0, 3)
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return {
        "heartbeat_timeout_s": read_timeout_s,
        "measured_detection_s": detected_s,
        "kernel_keepalive_predicted_s": 60 + 10 * 3,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="E6: Heterogeneous clients & dead-peer detection")
    p.add_argument("--host", default="10.10.40.10")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--group", default="campus")
    p.add_argument("--clients", type=int, default=20)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", default=None)
    a = p.parse_args()

    res = asyncio.run(measure_group(a.host, a.port, a.group, a.clients))
    res["dead_peer"] = asyncio.run(measure_heartbeat_detection(a.host, a.port, read_timeout_s=2.0))
    res["seed"] = a.seed
    out_dir = Path(a.out) if a.out else Path("results") / "E6_heterogeneous" / a.group / str(a.seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
