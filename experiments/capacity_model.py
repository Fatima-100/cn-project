"""Reproducible capacity calculations with explicit assumptions and measured inputs."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def mm1(arrival_per_s: float, service_per_s: float) -> dict:
    if arrival_per_s < 0 or service_per_s <= 0:
        raise ValueError("Rates must be physically valid")
    rho = arrival_per_s / service_per_s
    return {
        "arrival_per_s": arrival_per_s,
        "service_per_s": service_per_s,
        "rho": rho,
        "stable": rho < 1,
        "mean_response_ms": 1000 / (service_per_s - arrival_per_s) if rho < 1 else None,
    }


def little(arrival_per_s: float, mean_response_ms: float) -> float:
    """Mean in-flight requests; callers must use a matching stable observation window."""
    if arrival_per_s < 0 or mean_response_ms < 0:
        raise ValueError("Inputs cannot be negative")
    return arrival_per_s * mean_response_ms / 1000


def finite_timewait(rate: float, burst_seconds: float, lifetime_seconds: float = 60) -> float:
    return rate * min(burst_seconds, lifetime_seconds)


def calculations(root: Path, lab_root: Path | None = None) -> dict:
    lab_root = lab_root or root / "results/current"
    bench = json.loads((root / "data/fsync_bench.json").read_text())
    mu = 1000 / bench["sqlite_commit"]["batch_1"]["mean_ms"]
    linux_files = sorted((lab_root / "model_inputs").glob("linux_fsync_*.json"))
    linux = [json.loads(p.read_text()) for p in linux_files]
    if linux:
        mu = 1000 / (sum(r["sqlite_commit"]["batch_1"]["mean_ms"] for r in linux) / len(linux))
    store_samples = [json.loads(p.read_text()) for p in sorted(
        (lab_root / "model_inputs/actual_store/per_save").glob("*.json")
    )]
    if store_samples:
        mu = 1000 / (sum(r["mean_batch_commit_ms"] for r in store_samples) / len(store_samples))
    port_range = [32768, 60999]
    port_source = "results/E2_burst_10s/e2_burst_10s/1/evidence/env_snapshot.txt"
    for environment in sorted((lab_root / "E2_burst").glob("*/*/environment.txt")):
        match = re.search(r"net\.ipv4\.ip_local_port_range\s*=\s*(\d+)\s+(\d+)",
                          environment.read_text())
        if match:
            port_range = [int(match[1]), int(match[2])]
            port_source = environment.relative_to(root).as_posix()
            break
    syn_trials = [json.loads(p.read_text()) for p in sorted(
        (lab_root / "model_inputs/syn_retry").glob("*/summary.json")
    )]
    syn_model = {
        "p": 0.02, "first_rto_s": 1,
        "expected_additional_delay_s": 0.02 / (1 - 2 * 0.02),
        "assumptions": "Illustrative unbounded doubling; not a measured kernel schedule",
    }
    if syn_trials:
        probe = syn_trials[0]
        syn_model = {
            "p": probe["model"]["independent_syn_loss_probability"],
            "expected_additional_delay_s": probe["model"]["conditional_mean_extra_delay_s"],
            "tcp_syn_linear_timeouts": probe["tcp_syn_linear_timeouts"],
            "tcp_syn_retries": probe["tcp_syn_retries"],
            "retry_intervals_s": probe["model"]["retry_intervals_s"],
            "captured_retry_intervals_s": [
                r["capture"]["syn_retransmission_intervals_s"] for r in syn_trials
            ],
            "assumptions": probe["model"]["scope"],
        }
    old = [
        json.loads(p.read_text())
        for p in sorted((root / "evidence").glob("e4_short_lived_real_seed*.json"))
    ]
    measured = sum(r["time_wait_delta"] for r in old) / len(old) if old else None
    expected = old[0]["n_clients"] * (old[0]["requests_per_client"] + 1) if old else None
    current_e4 = [json.loads(p.read_text()) for p in sorted(
        (lab_root / "E4_timewait/short_lived").glob("*/summary.json")
    )]
    if current_e4:
        measured = sum(r.get("new_time_wait_sockets", r["time_wait_delta"])
                       for r in current_e4) / len(current_e4)
        expected = current_e4[0]["n_clients"] * (current_e4[0]["requests_per_client"] + 1)
    occupancy = []
    for experiment, pattern in (
        ("E1_concurrency", "v3_async_n*/*/server_metrics/metrics.jsonl"),
        ("E3_deadline_spike", "*/*/metrics/metrics.jsonl"),
    ):
        for file in sorted((lab_root / experiment).glob(pattern)):
            records = [json.loads(line) for line in file.read_text().splitlines() if line]
            summary = next((r for r in reversed(records) if r.get("kind") == "summary"), None)
            if not summary:
                continue
            histogram = summary.get("histograms", {}).get("request_latency_ms", {})
            integral = summary.get("gauge_integrals", {}).get("requests_in_flight", {})
            if not histogram or not integral:
                continue
            arrival = histogram["count"] / integral["window_s"]
            predicted = little(arrival, histogram["mean"])
            occupancy.append({
                "source": file.relative_to(root).as_posix(),
                "window_s": integral["window_s"], "requests": histogram["count"],
                "arrival_per_s": arrival, "mean_response_ms": histogram["mean"],
                "predicted_L": predicted, "observed_L": integral["mean"],
                "absolute_error": abs(predicted - integral["mean"]),
                "disk_only_mm1_response_ms": mm1(arrival, mu)["mean_response_ms"],
            })
    return {
        "inputs": {
            "benchmark": ("results/current/model_inputs/actual_store/per_save/1..5.json"
                          if store_samples else
                          "results/current/model_inputs/linux_fsync_1..5.json" if linux
                          else "data/fsync_bench.json"),
            "service_rate_per_s": mu,
            "scope": ("Five actual FULL/WAL writer calibrations; "
                      "ordinary host activity uncontrolled"
                      if store_samples else
                      "Five independent Linux container-local microbenchmarks" if linux else
                      "Historical Windows fsync benchmark; not assumed Linux capacity"),
            "captured_port_range": port_range,
            "port_range_source": port_source,
        },
        "steady_save": mm1(2000 / 30, mu),
        "deadline_submit": mm1(2000 / 5, mu),
        "overlap_save_and_submit": mm1(2000 / 30 + 2000 / 5, mu),
        "syn_queue_mean_assuming_35ms": 200 * 0.035,
        "accept_queue_stall_limit_128_s": 128 / 200,
        "short_burst_timewait_400_per_s_for_5s": finite_timewait(400, 5),
        "port_budget": port_range[1] - port_range[0] + 1,
        "port_rate_limit_60s_no_reuse_per_tuple": (port_range[1] - port_range[0] + 1) / 60,
        "e4_expected_timewait_including_login_connections": expected,
        "e4_measured_timewait_mean": measured,
        "initial_syn_loss_model": syn_model,
        "keepalive_worst_case_approx_s": 60 + 10 * 3,
        "request_occupancy_comparison": {
            "scope": "Finite-window flow conservation using independently integrated gauge; "
                     "not an independent validation of an M/M/1 latency prediction",
            "measurements": occupancy,
        } if occupancy else (
            "NOT MEASURED: requires mean latency and observed occupancy in one window"
        ),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("report/generated/model.json"))
    args = ap.parse_args()
    result = calculations(Path(__file__).resolve().parent.parent)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
