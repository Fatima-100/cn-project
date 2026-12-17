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
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402


def jains_fairness(values: list[float]) -> float:
    if not values or sum(values) == 0:
        return 0.0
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
    seed: int = 1,
    start_at: float = 0.0,
    duration_s: float = 0.0,
    arrival_s: float = 0.0,
) -> dict[str, Any]:
    latencies_ms: list[float] = []
    clients: list[dict[str, Any]] = []
    ok = 0

    async def _one(idx: int) -> None:
        nonlocal ok
        writer = None
        rec: dict[str, Any] = {"client": idx, "ok": False, "saves": 0, "error": None}
        clients.append(rec)
        rng = random.Random(seed * 100003 + idx)
        work_started = time.monotonic()
        try:
            await asyncio.sleep(max(0.0, start_at - time.time()) + rng.uniform(0, arrival_s))
            work_started = time.monotonic()
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=5.0
            )
            dec = protocol.FrameDecoder()
            rec["source_ip"] = writer.get_extra_info("sockname")[0]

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
            if login.get("type") != "LOGIN_OK":
                raise RuntimeError(f"LOGIN failed: {login}")
            tok = login["session"]
            seq = 0
            while seq < n_saves:
                if seq and duration_s:
                    await asyncio.sleep(duration_s / max(n_saves - 1, 1) * rng.uniform(0.8, 1.2))
                seq += 1
                t0 = time.perf_counter()
                reply = await rpc(
                    "SAVE", {"session": tok, "seq": seq, "qid": f"q{seq}", "answer": "B"}
                )
                if reply.get("type") != "ACK" or reply.get("seq") != seq:
                    raise RuntimeError(f"SAVE failed: {reply}")
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                rec["saves"] += 1
            hb = await rpc("HEARTBEAT", {"session": tok})
            if hb.get("type") != "ACK":
                raise RuntimeError(f"HEARTBEAT failed: {hb}")
            ok += 1
            rec["ok"] = True
        except Exception as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            elapsed = max(time.monotonic() - work_started, 1e-9)
            rec["elapsed_s"] = elapsed
            rec["goodput_saves_per_s"] = rec["saves"] / elapsed
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass

    await asyncio.gather(*(_one(i) for i in range(n_clients)))
    s = sorted(latencies_ms)
    return {
        "group": group_name,
        "n_clients": n_clients,
        "ok_clients": ok,
        "failed_clients": n_clients - ok,
        "clients": clients,
        "latencies_ms": latencies_ms,
        "jain_goodput": jains_fairness([float(c["goodput_saves_per_s"]) for c in clients]),
        "samples": len(s),
        "mean_ms": round(statistics.fmean(s), 3) if s else 0.0,
        "p50_ms": round(s[len(s) // 2], 3) if s else 0.0,
        "p95_ms": round(s[int(len(s) * 0.95)], 3) if s else 0.0,
    }


def measure_server_dead_peer(
    server_container: str,
    client_container: str,
    server_ip: str = "10.10.40.10",
    port: int = 9000,
    max_wait_s: int = 120,
) -> dict[str, Any]:
    """Fix 8: Real server-side dead-peer detection measurement.

    1. Opens a logged-in connection from `client_container` to `server_ip:port`.
    2. Silently blackholes client traffic (`iptables -A OUTPUT -p tcp --dport <port> -j DROP`)
       without sending FIN/RST.
    3. Polls `ss -tn` on `server_container` every 1 s until the client's socket disappears.
    """
    import subprocess

    # Start a persistent logged-in client inside client_container
    holder = subprocess.Popen(
        [
            "docker",
            "exec",
            client_container,
            "python3",
            "-c",
            (
                "import socket, time, protocol; "
                f"s = socket.create_connection(({server_ip!r}, {port}), timeout=5); "
                "s.sendall(protocol.encode('LOGIN', "
                "{'student_id': 'deadpeer', 'credential': 'pw'})); "
                "s.recv(4096); print('LOGGED_IN', s.getsockname()[1], flush=True); "
                f"time.sleep({max_wait_s + 10})"
            ),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None
    line = holder.stdout.readline().strip()
    if not line.startswith("LOGGED_IN "):
        holder.kill()
        raise RuntimeError(f"Dead-peer client failed to log in: {line!r}")
    src_port = line.split()[1]

    # Cut off client silently without closing the socket
    t_cut = time.monotonic()
    subprocess.run(
        [
            "docker",
            "exec",
            client_container,
            "iptables",
            "-A",
            "OUTPUT",
            "-p",
            "tcp",
            "--dport",
            str(port),
            "-j",
            "DROP",
        ],
        check=True,
    )
    detected_s: float | None = None
    try:
        for _ in range(max_wait_s):
            out = subprocess.check_output(
                [
                    "docker",
                    "exec",
                    server_container,
                    "ss",
                    "-tn",
                    "state",
                    "established",
                    f"sport = :{port}",
                ],
                text=True,
            )
            if f":{src_port}" not in out:
                detected_s = round(time.monotonic() - t_cut, 2)
                break
            time.sleep(1.0)
    finally:
        subprocess.run(
            [
                "docker",
                "exec",
                client_container,
                "iptables",
                "-D",
                "OUTPUT",
                "-p",
                "tcp",
                "--dport",
                str(port),
                "-j",
                "DROP",
            ],
            check=False,
        )
        holder.kill()
        holder.wait()

    return {
        "client_src_port": int(src_port),
        "server_detected_s": detected_s,
        "max_wait_s": max_wait_s,
        "kernel_keepalive_formula_s": 60 + 10 * 3,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="E6: Heterogeneous clients & dead-peer detection")
    p.add_argument("--host", default="10.10.40.10")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--group", default="campus")
    p.add_argument("--clients", type=int, default=20)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--start-at", type=float, default=0)
    p.add_argument("--duration", type=float, default=0)
    p.add_argument("--arrival-s", type=float, default=0)
    p.add_argument("--dead-peer-docker", action="store_true", help="Run server-side dead-peer test")
    p.add_argument("--server-container", default="exam_server")
    p.add_argument("--client-container", default="exam_client_hostel")
    p.add_argument("--max-wait-s", type=int, default=120)
    p.add_argument("--out", default=None)
    a = p.parse_args()

    if a.dead_peer_docker:
        res = measure_server_dead_peer(
            a.server_container, a.client_container, a.host, a.port, a.max_wait_s
        )
        res["seed"] = a.seed
        default_dir = Path("results") / "E6_heterogeneous" / "dead_peer" / str(a.seed)
        out_dir = Path(a.out) if a.out else default_dir
    else:
        res = asyncio.run(measure_group(a.host, a.port, a.group, a.clients,
                                       seed=a.seed, start_at=a.start_at,
                                       duration_s=a.duration, arrival_s=a.arrival_s))
        res["seed"] = a.seed
        default_dir = Path("results") / "E6_heterogeneous" / a.group / str(a.seed)
        out_dir = Path(a.out) if a.out else default_dir

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
