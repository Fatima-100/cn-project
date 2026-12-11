"""Task A10 (Experiment E7): Security hardening in the isolated lab ONLY.

Safety rule:
- Always runs `labnet/preflight_isolation.sh` before any attack simulation and
  aborts immediately if any external/internet route exists.

Scenarios:
1. slow_client  : Opens N idle sockets without logging in; verifies server_async.py
                  evicts them after `pre_login_timeout_s` while legitimate clients succeed.
2. nat_fairness : Simulates 100 legitimate students behind a single NAT IP alongside
                  a flooding client to quantify per-IP vs per-session limits.
3. syn_flood    : Invokes `hping3 -S -p <port> --flood` inside the isolated attacker
                  container against `10.10.40.10` with `tcp_syncookies=0` vs `1`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import yaml


def enforce_isolation_preflight(preflight_script: str = "labnet/preflight_isolation.sh") -> None:
    """Abort if the environment is not proven isolated from the internet."""
    script = Path(preflight_script)
    if not script.exists():
        raise RuntimeError(f"Isolation preflight script missing: {preflight_script}")
    proc = subprocess.run(["bash", str(script)], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ISOLATION PREFLIGHT FAILED — refusing to run E7:\n{proc.stdout}\n{proc.stderr}"
        )


async def run_slow_client_attack(
    host: str,
    port: int,
    n_sockets: int,
    hold_s: float,
) -> dict[str, Any]:
    """Open `n_sockets` TCP connections and send nothing (hold-open attack)."""
    opened = 0
    evicted = 0
    failed = 0
    evict_times_ms: list[float] = []

    async def _hold_one() -> None:
        nonlocal opened, evicted, failed
        t0 = time.monotonic()
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port),
                timeout=3.0,
            )
            opened += 1
            try:
                # Wait for server to close or send PRE_LOGIN_TIMEOUT
                data = await asyncio.wait_for(reader.read(4096), timeout=hold_s)
                if data or reader.at_eof():
                    evicted += 1
                    evict_times_ms.append(round((time.monotonic() - t0) * 1000.0, 2))
            except TimeoutError:
                pass
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass
        except (OSError, TimeoutError):
            failed += 1

    await asyncio.gather(*(_hold_one() for _ in range(n_sockets)))
    return {
        "attack_type": "slow_client",
        "target": f"{host}:{port}",
        "attempted": n_sockets,
        "opened": opened,
        "evicted_by_server": evicted,
        "connect_failed": failed,
        "mean_evict_ms": round(sum(evict_times_ms) / len(evict_times_ms), 2)
        if evict_times_ms
        else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="E7: Security hardening (isolated lab only)")
    parser.add_argument("--config", default="experiments/configs/e7_security.yaml")
    parser.add_argument("--host", default="10.10.40.10")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    # Mandatory security lab rule: abort if internet is reachable
    enforce_isolation_preflight()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    seed = args.seed if args.seed is not None else int(cfg.get("seed", 1))
    attack_type = str(cfg.get("attack_type", "slow_client"))
    n_sockets = int(cfg.get("hold_open_sockets", 200))
    duration_s = float(cfg.get("attack_duration_s", 15.0))

    if attack_type == "slow_client":
        summary = asyncio.run(run_slow_client_attack(args.host, args.port, n_sockets, duration_s))
    else:
        raise SystemExit(
            f"Attack type '{attack_type}' must be executed via exam_attacker container "
            "after `make lab-security-up`."
        )

    summary["seed"] = seed
    exp_name = cfg.get("experiment", "E7_security")
    cfg_name = Path(args.config).stem
    out_dir = Path(args.out) if args.out else Path("results") / exp_name / cfg_name / str(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"[E7] {attack_type} summary saved -> {out_dir}")


if __name__ == "__main__":
    main()
