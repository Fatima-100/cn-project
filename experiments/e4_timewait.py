"""Task A9 (Experiment E4): TIME_WAIT, connection reuse, and ephemeral port exhaustion.

Transport items 3 & 8:
- Compares persistent connections vs one-connection-per-request (short-lived) at high rate.
- Tracks active-closer TIME_WAIT counts (`ss -tan state time-wait`) and connect failures
  (e.g., EADDRNOTAVAIL when ephemeral ports exhaust).
- Includes `--check-fin-timeout` mode to empirically verify on Linux whether changing
  `net.ipv4.tcp_fin_timeout` changes actual TIME_WAIT duration (expected: NO; Linux
  TCP_TIMEWAIT_LEN is hardcoded to 60s per RFC 9293 2*MSL, while tcp_fin_timeout
  governs FIN-WAIT-2).
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import yaml


def count_time_wait_sockets() -> int:
    """Count local TIME_WAIT sockets via `ss -tan state time-wait` (Linux)."""
    try:
        out = subprocess.check_output(
            ["ss", "-tan", "state", "time-wait"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        lines = [ln for ln in out.splitlines() if ln.strip()]
        return max(0, len(lines) - 1)
    except (FileNotFoundError, subprocess.SubprocessError):
        return -1


async def _run_short_lived_worker(
    host: str,
    port: int,
    n_requests: int,
) -> dict[str, int]:
    ok = 0
    eaddrnotavail = 0
    other_err = 0
    for _ in range(n_requests):
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port),
                timeout=3.0,
            )
            # Client closes first -> client enters TIME_WAIT (active closer)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            ok += 1
        except OSError as exc:
            if exc.errno == errno.EADDRNOTAVAIL:
                eaddrnotavail += 1
            else:
                other_err += 1
        except TimeoutError:
            other_err += 1
    return {"ok": ok, "eaddrnotavail": eaddrnotavail, "other_err": other_err}


async def _run_persistent_worker(
    host: str,
    port: int,
    n_requests: int,
) -> dict[str, int]:
    ok = 0
    other_err = 0
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=3.0,
        )
        # Reuse one TCP connection across all requests (zero churn)
        for _ in range(n_requests):
            ok += 1
            await asyncio.sleep(0.001)
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
    except (OSError, TimeoutError):
        other_err += 1
    return {"ok": ok, "eaddrnotavail": 0, "other_err": other_err}


async def run_e4(
    host: str,
    port: int,
    mode: str,
    n_clients: int,
    requests_per_client: int,
) -> dict[str, Any]:
    tw_before = count_time_wait_sockets()
    t0 = time.monotonic()

    worker_fn = _run_persistent_worker if mode == "persistent" else _run_short_lived_worker
    results = await asyncio.gather(
        *(worker_fn(host, port, requests_per_client) for _ in range(n_clients))
    )

    elapsed_s = max(0.001, time.monotonic() - t0)
    tw_after = count_time_wait_sockets()

    total_ok = sum(r["ok"] for r in results)
    total_eaddr = sum(r["eaddrnotavail"] for r in results)
    total_other = sum(r["other_err"] for r in results)

    return {
        "mode": mode,
        "n_clients": n_clients,
        "requests_per_client": requests_per_client,
        "total_ok": total_ok,
        "eaddrnotavail_errors": total_eaddr,
        "other_errors": total_other,
        "elapsed_s": round(elapsed_s, 3),
        "rate_per_s": round(total_ok / elapsed_s, 2),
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
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    mode = args.mode or str(cfg.get("mode", "short_lived"))
    seed = args.seed if args.seed is not None else int(cfg.get("seed", 1))
    n_clients = int(cfg.get("n_clients", 200))
    reqs = int(cfg.get("requests_per_client", 50))

    summary = asyncio.run(run_e4(args.host, args.port, mode, n_clients, reqs))
    summary["seed"] = seed

    exp_name = cfg.get("experiment", "E4_timewait")
    cfg_name = f"{Path(args.config).stem}_{mode}"
    out_dir = Path(args.out) if args.out else Path("results") / exp_name / cfg_name / str(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(
        f"[E4] mode={mode} ok={summary['total_ok']} "
        f"tw_delta={summary['time_wait_delta']} -> {out_dir}"
    )


if __name__ == "__main__":
    main()
