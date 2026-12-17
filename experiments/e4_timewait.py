"""Task A9 (Experiment E4, Fix 7): TIME_WAIT, connection reuse, and ephemeral port exhaustion.

Transport items 3 & 8:
- Both `persistent` and `short_lived` modes send REAL protocol messages and wait for
  the server's `ACK` reply before counting `ok += 1`.
  - `persistent`: connect + LOGIN once, then send N HEARTBEATs and await each ACK.
  - `short_lived`: LOGIN once to obtain a token, then for each of N requests open a fresh
    TCP connection, send HEARTBEAT, await ACK, and close (client is active closer -> TIME_WAIT).
- Reports req/s, p50/p95/p99 latency, EADDRNOTAVAIL errors, and `TIME_WAIT` socket counts.
- Note: start `server_async.py` with `--session-rate 5000 --session-burst 5000 --max-per-ip 3000`
  during E4 so per-session rate limits do not return BUSY.
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402


def snapshot_time_wait_sockets() -> set[str] | None:
    """Stable local/peer tuples distinguish new sockets from old expirations."""
    try:
        output = subprocess.check_output(
            ["ss", "-H", "-tan", "state", "time-wait"],
            text=True, stderr=subprocess.DEVNULL,
        )
        return {" ".join(parts[-2:]) for line in output.splitlines()
                if len(parts := line.split()) >= 4}
    except (FileNotFoundError, subprocess.SubprocessError):
        return None


def count_time_wait_sockets() -> int:
    sockets = snapshot_time_wait_sockets()
    return len(sockets) if sockets is not None else -1




async def _rpc(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    dec: protocol.FrameDecoder,
    msg_type: str,
    payload: dict[str, Any],
    timeout_s: float = 5.0,
) -> dict[str, Any]:
    writer.write(protocol.encode(msg_type, payload))
    await writer.drain()
    while True:
        chunk = await asyncio.wait_for(reader.read(4096), timeout=timeout_s)
        if not chunk:
            raise EOFError("connection closed")
        msgs = dec.feed(chunk)
        if msgs:
            return msgs[0]


async def _obtain_token(host: str, port: int, student_id: str) -> str:
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=5.0)
    try:
        dec = protocol.FrameDecoder()
        reply = await _rpc(
            reader, writer, dec, "LOGIN", {"student_id": student_id, "credential": "pw"}
        )
        if reply.get("type") != "LOGIN_OK":
            raise RuntimeError(f"LOGIN failed: {reply}")
        return str(reply["session"])
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


async def _run_short_lived_worker(
    host: str,
    port: int,
    n_requests: int,
    worker_id: int,
) -> dict[str, Any]:
    ok = 0
    eaddrnotavail = 0
    other_err = 0
    lats_ms: list[float] = []
    try:
        token = await _obtain_token(host, port, f"e4-short-{worker_id}-{int(time.time())}")
    except Exception:
        return {"ok": 0, "eaddrnotavail": 0, "other_err": n_requests, "lats_ms": []}

    for _ in range(n_requests):
        t0 = time.perf_counter()
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port),
                timeout=3.0,
            )
            dec = protocol.FrameDecoder()
            reply = await _rpc(reader, writer, dec, "HEARTBEAT", {"session": token})
            # Client closes first -> client enters TIME_WAIT (active closer)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            if reply.get("type") == "ACK":
                ok += 1
                lats_ms.append((time.perf_counter() - t0) * 1000.0)
            else:
                other_err += 1
        except OSError as exc:
            if exc.errno == errno.EADDRNOTAVAIL:
                eaddrnotavail += 1
            else:
                other_err += 1
        except (TimeoutError, EOFError):
            other_err += 1
    return {
        "ok": ok,
        "eaddrnotavail": eaddrnotavail,
        "other_err": other_err,
        "lats_ms": lats_ms,
    }


async def _run_persistent_worker(
    host: str,
    port: int,
    n_requests: int,
    worker_id: int,
) -> dict[str, Any]:
    ok = 0
    other_err = 0
    lats_ms: list[float] = []
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=5.0,
        )
        dec = protocol.FrameDecoder()
        login = await _rpc(
            reader,
            writer,
            dec,
            "LOGIN",
            {"student_id": f"e4-persist-{worker_id}-{int(time.time())}", "credential": "pw"},
        )
        if login.get("type") != "LOGIN_OK":
            other_err = n_requests
        else:
            token = str(login["session"])
            for _ in range(n_requests):
                t0 = time.perf_counter()
                reply = await _rpc(reader, writer, dec, "HEARTBEAT", {"session": token})
                if reply.get("type") == "ACK":
                    ok += 1
                    lats_ms.append((time.perf_counter() - t0) * 1000.0)
                else:
                    other_err += 1
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
    except (OSError, TimeoutError, EOFError):
        other_err += max(1, n_requests - ok)
    return {"ok": ok, "eaddrnotavail": 0, "other_err": other_err, "lats_ms": lats_ms}


async def run_e4(
    host: str,
    port: int,
    mode: str,
    n_clients: int,
    requests_per_client: int,
) -> dict[str, Any]:
    before = snapshot_time_wait_sockets()
    tw_before = len(before) if before is not None else -1
    t0 = time.monotonic()

    worker_fn = _run_persistent_worker if mode == "persistent" else _run_short_lived_worker
    results = await asyncio.gather(
        *(worker_fn(host, port, requests_per_client, i) for i in range(n_clients))
    )

    elapsed_s = max(0.001, time.monotonic() - t0)
    await asyncio.sleep(0.2)  # allow the final FIN exchange to settle
    after = snapshot_time_wait_sockets()
    tw_after = len(after) if after is not None else -1

    total_ok = sum(r["ok"] for r in results)
    total_eaddr = sum(r["eaddrnotavail"] for r in results)
    total_other = sum(r["other_err"] for r in results)
    all_lats = sorted(x for r in results for x in r["lats_ms"])

    def pct(vals: list[float], p: float) -> float:
        if not vals:
            return 0.0
        idx = min(len(vals) - 1, int(round((p / 100.0) * (len(vals) - 1))))
        return round(vals[idx], 3)

    return {
        "mode": mode,
        "n_clients": n_clients,
        "requests_per_client": requests_per_client,
        "total_ok": total_ok,
        "eaddrnotavail_errors": total_eaddr,
        "other_errors": total_other,
        "elapsed_s": round(elapsed_s, 3),
        "rate_per_s": round(total_ok / elapsed_s, 2),
        "mean_ms": round(statistics.fmean(all_lats), 3) if all_lats else 0.0,
        "p50_ms": pct(all_lats, 50),
        "p95_ms": pct(all_lats, 95),
        "p99_ms": pct(all_lats, 99),
        "clients": [{"client": i, **r} for i, r in enumerate(results)],
        "time_wait_snapshot_before": sorted(before) if before is not None else None,
        "time_wait_snapshot_after": sorted(after) if after is not None else None,
        "new_time_wait_sockets": (
            len(after - before) if before is not None and after is not None else -1
        ),
        "expired_time_wait_sockets": (
            len(before - after) if before is not None and after is not None else -1
        ),
        "time_wait_settle_s": 0.2,
        "time_wait_before": tw_before,
        "time_wait_after": tw_after,
        "time_wait_delta": (tw_after - tw_before) if (tw_before >= 0 and tw_after >= 0) else -1,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="E4: TIME_WAIT and connection reuse experiment")
    parser.add_argument("--config", default="experiments/configs/e4_timewait.yaml")
    parser.add_argument("--host", default="10.10.40.10")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--mode", choices=["persistent", "short_lived"], default=None)
    parser.add_argument("--n-clients", type=int, default=None)
    parser.add_argument("--reqs", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    mode = args.mode or str(cfg.get("mode", "short_lived"))
    seed = args.seed if args.seed is not None else int(cfg.get("seed", 1))
    n_clients = args.n_clients if args.n_clients is not None else int(cfg.get("n_clients", 200))
    reqs = args.reqs if args.reqs is not None else int(cfg.get("requests_per_client", 50))

    summary = asyncio.run(run_e4(args.host, args.port, mode, n_clients, reqs))
    summary["seed"] = seed

    exp_name = cfg.get("experiment", "E4_timewait")
    cfg_name = f"{Path(args.config).stem}_{mode}"
    out_dir = Path(args.out) if args.out else Path("results") / exp_name / cfg_name / str(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(
        f"[E4] mode={mode} ok={summary['total_ok']} rate={summary['rate_per_s']}/s "
        f"p95={summary['p95_ms']}ms tw_delta={summary['time_wait_delta']} -> {out_dir}"
    )


if __name__ == "__main__":
    main()
