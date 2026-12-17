"""Task A8 (Experiment E2): Start-of-exam burst (Transport items 1 & 2).

Measures TCP connection setup latency, listen-queue overflows/drops, SYN-queue
behaviour, and SYN retransmission delays (~1s, 3s, 7s) for 2,000 logins over
10s and 60s arrival windows across listen backlog values (128, 1024, 4096).

Outputs under results/<exp>/<config>/<seed>/:
- connect_latencies.csv : per-client connect_ms, outcome, retransmit_bucket
- summary.json          : p50/p95/p99, failure counts, retransmit bucket counts
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402


def classify_retransmit_bucket(connect_ms: float) -> str:
    """Bucket TCP handshake latency against Linux SYN RTO schedule (~1s, 3s, 7s)."""
    if connect_ms < 800.0:
        return "0_rto"
    if connect_ms < 2500.0:
        return "1_rto_1s"
    if connect_ms < 6000.0:
        return "2_rto_3s"
    return "3plus_rto_7s"


async def _single_connect(
    host: str,
    port: int,
    delay_s: float,
    timeout_s: float,
    hold_s: float,
    client_idx: int = 0,
    send_login: bool = True,
) -> dict[str, Any]:
    if delay_s > 0:
        await asyncio.sleep(delay_s)

    t0 = time.monotonic()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout_s,
        )
        connect_ms = (time.monotonic() - t0) * 1000.0
        login_ms = 0.0
        outcome = "ok"

        if send_login:
            t_login = time.monotonic()
            writer.write(
                protocol.encode(
                    "LOGIN", {"student_id": f"E2-{client_idx}", "credential": "pw"}
                )
            )
            await writer.drain()
            dec = protocol.FrameDecoder()
            reply = None
            while reply is None:
                chunk = await asyncio.wait_for(reader.read(4096), timeout=timeout_s)
                if not chunk:
                    break
                msgs = dec.feed(chunk)
                if msgs:
                    reply = msgs[0]
            login_ms = (time.monotonic() - t_login) * 1000.0
            if not reply or reply.get("type") != "LOGIN_OK":
                outcome = f"login_{reply.get('type') if reply else 'eof'}"

        if hold_s > 0:
            await asyncio.sleep(hold_s)
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return {
            "connect_ms": round(connect_ms, 3),
            "login_ms": round(login_ms, 3),
            "outcome": outcome,
            "bucket": classify_retransmit_bucket(connect_ms),
        }
    except TimeoutError:
        connect_ms = (time.monotonic() - t0) * 1000.0
        return {
            "connect_ms": round(connect_ms, 3),
            "login_ms": 0.0,
            "outcome": "timeout",
            "bucket": "timeout",
        }
    except OSError as exc:
        connect_ms = (time.monotonic() - t0) * 1000.0
        return {
            "connect_ms": round(connect_ms, 3),
            "login_ms": 0.0,
            "outcome": f"oserror_{exc.errno}",
            "bucket": "error",
        }
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


async def run_burst(
    host: str,
    port: int,
    n_clients: int,
    arrival_s: float,
    seed: int,
    timeout_s: float = 15.0,
    hold_s: float = 0.5,
    send_login: bool = True,
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    delays = sorted(rng.uniform(0.0, arrival_s) for _ in range(n_clients))

    async def retrying(idx: int, delay: float) -> dict[str, Any]:
        await asyncio.sleep(delay)
        started = time.monotonic()
        history = []
        jitter = random.Random(seed * 100003 + idx)
        for attempt in range(4):
            record = await _single_connect(
                host, port, 0, timeout_s, hold_s, idx, send_login
            )
            history.append(record["outcome"])
            if record["outcome"] == "ok":
                break
            if attempt < 3:
                await asyncio.sleep(jitter.uniform(0.05, min(2.0, 0.25 * 2 ** attempt)))
        record["attempts"] = len(history)
        record["attempt_outcomes"] = "|".join(history)
        # Exclude the deliberate connection hold after the successful LOGIN.
        record["completion_ms"] = round(
            (time.monotonic() - started - (hold_s if record["outcome"] == "ok" else 0)) * 1000,
            3,
        )
        return record

    tasks = [
        asyncio.create_task(retrying(idx, d))
        for idx, d in enumerate(delays)
    ]
    return list(await asyncio.gather(*tasks))


def summarize_results(records: list[dict[str, Any]]) -> dict[str, Any]:
    ok_recs = [r for r in records if r["outcome"] == "ok"]
    ok_conn = sorted(float(r["connect_ms"]) for r in ok_recs)
    ok_login = sorted(float(r.get("login_ms", 0.0)) for r in ok_recs)
    ok_total = sorted(
        float(r.get("completion_ms", float(r["connect_ms"]) + float(r.get("login_ms", 0))))
        for r in ok_recs
    )
    buckets: dict[str, int] = {}
    outcomes: dict[str, int] = {}
    for r in records:
        b = str(r["bucket"])
        buckets[b] = buckets.get(b, 0) + 1
        o = str(r["outcome"])
        outcomes[o] = outcomes.get(o, 0) + 1

    def stats(values: list[float]) -> dict[str, float]:
        if not values:
            return {"mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}

        def pct(p: float) -> float:
            idx = min(len(values) - 1, int(round((p / 100.0) * (len(values) - 1))))
            return round(values[idx], 3)

        return {
            "mean": round(statistics.fmean(values), 3),
            "p50": pct(50),
            "p95": pct(95),
            "p99": pct(99),
            "max": round(values[-1], 3),
        }

    conn_s = stats(ok_conn)
    login_s = stats(ok_login)
    total_s = stats(ok_total)
    return {
        "total": len(records),
        "attempted": len(records),
        "ok": len(ok_recs),
        "login_ok": len(ok_recs),
        "failed": len(records) - len(ok_recs),
        "connection_attempts": sum(r.get("attempts", 1) for r in records),
        "recovered_clients": sum(r.get("attempts", 1) > 1 for r in ok_recs),
        "mean_ms": conn_s["mean"],
        "p50_ms": conn_s["p50"],
        "p95_ms": conn_s["p95"],
        "p99_ms": conn_s["p99"],
        "max_ms": conn_s["max"],
        "connect_ms": conn_s,
        "login_rpc_ms": login_s,
        "login_completion_ms": total_s,
        "outcomes": outcomes,
        "retransmit_buckets": buckets,
    }


def write_outputs(out_dir: Path, records: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "connect_latencies.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["client_id", "connect_ms", "login_ms", "outcome", "bucket",
                           "attempts", "attempt_outcomes", "completion_ms"]
        )
        writer.writeheader()
        for idx, rec in enumerate(records):
            writer.writerow({"client_id": idx, "login_ms": 0.0, **rec})

    summary = {**meta, **summarize_results(records)}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="E2: Start-of-exam burst experiment")
    parser.add_argument("--config", default="experiments/configs/e2_burst_10s.yaml")
    parser.add_argument("--host", default="10.10.40.10")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--n-clients", type=int, default=None)
    parser.add_argument("--arrival-s", type=float, default=None)
    parser.add_argument(
        "--backlog", type=int, default=None, help="Server backlog used for this run"
    )
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    seed = args.seed if args.seed is not None else int(cfg.get("seed", 1))
    n_clients = args.n_clients if args.n_clients is not None else int(cfg.get("n_clients", 2000))
    arrival_s = args.arrival_s if args.arrival_s is not None else float(cfg.get("arrival_s", 10.0))
    backlog = args.backlog if args.backlog is not None else cfg.get("backlog")

    exp_name = cfg.get("experiment", "E2_burst")
    cfg_name = Path(args.config).stem
    out_dir = Path(args.out) if args.out else Path("results") / exp_name / cfg_name / str(seed)

    records = asyncio.run(run_burst(args.host, args.port, n_clients, arrival_s, seed))
    write_outputs(
        out_dir,
        records,
        meta={
            "experiment": exp_name,
            "config": cfg_name,
            "seed": seed,
            "n_clients": n_clients,
            "arrival_s": arrival_s,
            "backlog": backlog,
        },
    )
    print(f"[E2] Completed {n_clients} connects over {arrival_s}s -> {out_dir}")


if __name__ == "__main__":
    main()
