"""Multi-process load-generator launcher (Owner: Member C, Task C3).

Reads a scenario YAML (same schema as experiments/configs/example.yaml, plus client keys from
docs/loadmodel.md), spreads the clients over several worker processes and source IPs (so the
generator does not run out of ephemeral ports), and writes under
``results/<experiment>/<config>/<seed>/``:

    clients.csv     one row per simulated client
    summary.json    ok/failed counts, connect/login/paper/submit percentiles, per-group stats,
                    Jain's fairness index over SUBMIT latency
    metrics.csv / metrics.jsonl   1 Hz generator-side metrics (metrics.py)
    config.yaml     the effective config (with seed)
    env.txt         environment snapshot

Usage:
    python -m loadgen.launcher --config experiments/configs/e1_concurrency.yaml \\
        --host 10.10.40.10 --port 9000 --seed 1 [--workers 4] [--n-clients 500]
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import multiprocessing as mp
import platform
import random
import sys
import time
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

import yaml

from loadgen.client import ClientParams, ClientRecord, run_client
from metrics import Metrics, percentile

GROUPS = ("campus", "broadband", "mobile")


def jain_index(values: list[float]) -> float:
    """Jain's fairness index (sum x)^2 / (n * sum x^2); 1.0 means perfectly fair."""
    if not values:
        return 0.0
    total = sum(values)
    squares = sum(v * v for v in values)
    return (total * total) / (len(values) * squares) if squares else 1.0


def raise_fd_limit(target: int = 65536) -> int:
    """Raise RLIMIT_NOFILE where supported (Linux/macOS); returns the resulting soft limit."""
    try:
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        new = min(target, hard) if hard != resource.RLIM_INFINITY else target
        if soft < new:
            resource.setrlimit(resource.RLIMIT_NOFILE, (new, hard))
        return resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    except (ImportError, ValueError, OSError):
        return -1


def plan_clients(cfg: dict[str, Any], seed: int) -> list[dict[str, Any]]:
    """Deterministic per-client plan: id, group, arrival offset, rng seed, source IP."""
    rng = random.Random(seed)
    n = int(cfg.get("n_clients", 100))
    window = float(cfg.get("arrival_s", 10))
    dist = cfg.get("arrival_dist", "uniform")
    mix = cfg.get("profile_mix", {"campus": 0.5, "broadband": 0.3, "mobile": 0.2})
    ips = cfg.get("source_ips") or []
    ids = [f"S{i + 1:04d}" for i in range(n)]
    if dist == "poisson":
        t, offsets = 0.0, []
        rate = n / window if window > 0 else 1e9
        for _ in range(n):
            t += rng.expovariate(rate)
            offsets.append(t)
    else:
        offsets = sorted(rng.uniform(0, window) for _ in range(n))
    names = list(mix)
    weights = [mix[g] for g in names]
    plan = []
    for i, sid in enumerate(ids):
        group = rng.choices(names, weights)[0]
        if isinstance(ips, dict):
            pool = ips.get(group) or []
        else:
            pool = ips
        plan.append(
            {
                "student_id": sid,
                "group": group,
                "start_delay_s": offsets[i],
                "seed": rng.randrange(2**31),
                "source_ip": pool[i % len(pool)] if pool else None,
            }
        )
    return plan


def make_params(cfg: dict[str, Any]) -> ClientParams:
    allowed = {f.name for f in fields(ClientParams)}
    return ClientParams(**{k: v for k, v in (cfg.get("client") or {}).items() if k in allowed})


async def _run_chunk(
    host: str, port: int, plan: list[dict[str, Any]], params: ClientParams, slow_frac: float
) -> list[ClientRecord]:
    metrics = Metrics()  # in-memory only inside workers; the parent writes the CSV
    tasks = []
    for item in plan:
        rng = random.Random(item["seed"])
        pr = ClientParams(**asdict(params))
        pr.slow_reader = rng.random() < slow_frac
        tasks.append(
            run_client(
                host,
                port,
                item["student_id"],
                params=pr,
                rng=rng,
                group=item["group"],
                source_ip=item["source_ip"],
                metrics=metrics,
                start_delay_s=item["start_delay_s"],
            )
        )
    return list(await asyncio.gather(*tasks))


def _worker(args: tuple[Any, ...]) -> list[dict[str, Any]]:
    host, port, plan, params_dict, slow_frac = args
    raise_fd_limit()
    recs = asyncio.run(_run_chunk(host, port, plan, ClientParams(**params_dict), slow_frac))
    return [asdict(r) for r in recs]


def _pcts(values: list[float]) -> dict[str, float]:
    s = sorted(values)
    return {
        "n": len(s),
        "mean": sum(s) / len(s) if s else 0.0,
        "p50": percentile(s, 50),
        "p95": percentile(s, 95),
        "p99": percentile(s, 99),
        "max": s[-1] if s else 0.0,
    }


def summarize(records: list[dict[str, Any]], wall_s: float) -> dict[str, Any]:
    def col(name: str, recs: list[dict[str, Any]]) -> list[float]:
        return [r[name] for r in recs if r.get(name) is not None]

    out: dict[str, Any] = {
        "clients": len(records),
        "ok": sum(1 for r in records if r["ok"]),
        "failed": sum(1 for r in records if not r["ok"]),
        "retries": sum(r["retries"] for r in records),
        "busy": sum(r["busy"] for r in records),
        "reconnects": sum(r["reconnects"] for r in records),
        "saves_acked": sum(r["saves_acked"] for r in records),
        "wall_s": round(wall_s, 3),
    }
    for name in ("connect_ms", "login_ms", "paper_ms", "submit_ms"):
        out[name] = _pcts(col(name, records))
    out["save_ms"] = _pcts([v for r in records
                            for v in r.get("latencies_ms", {}).get("save", [])])
    out["jain_submit"] = jain_index(col("submit_ms", records))
    out["jain_login"] = jain_index(col("login_ms", records))
    out["per_group"] = {}
    for g in GROUPS:
        sub = [r for r in records if r["group"] == g]
        if sub:
            out["per_group"][g] = {
                "clients": len(sub),
                "ok": sum(1 for r in sub if r["ok"]),
                "login_ms": _pcts(col("login_ms", sub)),
                "submit_ms": _pcts(col("submit_ms", sub)),
            }
    return out


def write_results(out_dir: Path, records: list[dict[str, Any]], summary: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cols = [
        "student_id", "group", "ok", "connect_ms", "login_ms", "paper_ms", "submit_ms",
        "saves_acked", "retries", "busy", "reconnects", "held_after_resume", "final_seq",
        "errors",
    ]
    with (out_dir / "clients.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in records:
            w.writerow([";".join(r[c]) if c == "errors" else r[c] for c in cols])
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with (out_dir / "requests.jsonl").open("w", encoding="utf-8") as stream:
        for rec in records:
            stream.write(json.dumps({"student_id": rec["student_id"],
                                     "latencies_ms": rec.get("latencies_ms", {}),
                                     "errors": rec.get("errors", [])}) + "\n")


def env_snapshot() -> str:
    lines = [f"python={sys.version.split()[0]}", f"platform={platform.platform()}",
             f"machine={platform.machine()}", f"fd_limit={raise_fd_limit()}",
             f"time={time.strftime('%Y-%m-%dT%H:%M:%S%z')}"]
    try:
        import os

        lines.append(f"cpus={os.cpu_count()}")
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(lines) + "\n"


def run_scenario(
    cfg: dict[str, Any], host: str, port: int, seed: int, workers: int, out_dir: Path
) -> dict[str, Any]:
    plan = plan_clients(cfg, seed)
    params = make_params(cfg)
    client_cfg = cfg.get("client") or {}
    slow_frac = float(client_cfg.get("slow_reader_frac", cfg.get("slow_reader_frac", 0.0)))
    workers = max(1, min(workers, len(plan)))
    chunks = [plan[i::workers] for i in range(workers)]
    jobs = [(host, port, c, asdict(params), slow_frac) for c in chunks if c]
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics = Metrics(out_dir=out_dir, prefix="metrics")
    metrics.gauge("clients_planned", len(plan))
    t0 = time.monotonic()
    if len(jobs) == 1:
        results = [_worker(jobs[0])]
    else:
        with mp.get_context("spawn").Pool(len(jobs)) as pool:
            results = pool.map(_worker, jobs)
    wall = time.monotonic() - t0
    records = [r for chunk in results for r in chunk]
    records.sort(key=lambda r: r["student_id"])
    summary = summarize(records, wall)
    metrics.gauge("clients_ok", summary["ok"])
    metrics.gauge("clients_failed", summary["failed"])
    metrics.stop()
    write_results(out_dir, records, summary)
    (out_dir / "config.yaml").write_text(yaml.safe_dump({**cfg, "seed": seed}), encoding="utf-8")
    (out_dir / "env.txt").write_text(env_snapshot(), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Exam load generator (Task C3)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--n-clients", type=int, default=None, help="override n_clients")
    ap.add_argument("--out", default=None, help="output dir (default results/<exp>/<cfg>/<seed>)")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8")) or {}
    if a.n_clients is not None:
        cfg["n_clients"] = a.n_clients
    exp = cfg.get("experiment", "loadgen")
    out = Path(a.out) if a.out else Path("results") / exp / Path(a.config).stem / str(a.seed)
    summary = run_scenario(cfg, a.host, a.port, a.seed, a.workers, out)
    keys = ("clients", "ok", "failed", "retries", "busy", "wall_s")
    print(json.dumps({k: summary[k] for k in keys}))
    print(f"results written to {out}")


if __name__ == "__main__":
    main()
