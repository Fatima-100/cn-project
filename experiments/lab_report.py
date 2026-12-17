"""Measured Linux results for the submission; never substitute rehearsals."""

from __future__ import annotations

import json
from pathlib import Path

from experiments.capacity_model import calculations
from experiments.evidence import ROOT, matrix
from experiments.process import aggregate, mean_ci95, write_tables
from experiments.transport_analysis import analyze


def at(row: dict, path: str, default=0):
    value = row
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return default
        value = value[part]
    return value


def ci(rows: list[dict], key: str, digits: int = 1) -> str:
    values = [at(row, key, None) for row in rows]
    values = [v for v in values if isinstance(v, (int, float))]
    if not values:
        return "not estimable"
    stat = mean_ci95(values)
    half = (stat["ci95_high"] - stat["ci95_low"]) / 2
    return f"{stat['mean']:.{digits}f} +/- {half:.{digits}f}"


def attach_results(content: list[dict], root: Path, figures: Path, errors: list[str]) -> None:
    runs: dict[str, dict[str, list[dict]]] = {}
    total = sum(len(configs) for configs in matrix().values()) * 5
    completed = 0
    for experiment, configs in matrix().items():
        runs[experiment] = {}
        for config in configs:
            rows = []
            for seed in range(1, 6):
                folder = root / experiment / config / str(seed)
                if (folder / "run.json").exists() and (folder / "summary.json").exists():
                    rows.append(json.loads((folder / "summary.json").read_text()))
                    completed += 1
            runs[experiment][config] = rows
        if (root / experiment).exists():
            agg = aggregate(root / experiment)
            write_tables(agg, root / experiment / "_processed", [])
    state = f"{completed}/{total} completed Linux runs; {len(errors)} unresolved evidence checks"
    content[0]["paragraphs"][-1] = (
        "Submission status: " + state + ". Completion establishes experiment coverage, "
        "not that every performance target was met. The teacher determines the final score."
    )
    content[-1]["table"][4][1] = state
    content[10]["paragraphs"][-1] = (
        "The isolated comparisons record legitimate-client outcomes, attack traffic and kernel "
        "counters. Their current coverage is " + state + ". Original ethics dates and signatures "
        "are preserved; no proposal submission record or signature is invented."
    )
    if errors:
        return
    (figures.parent / "linux_summary.json").write_text(json.dumps(runs, indent=2))
    transport = analyze(root, figures.parent / "transport_observations.json")
    content[0]["paragraphs"][1] = (
        f"Evidence-qualified report: the Linux campaign contains {total // 5} configurations "
        "with five seeds each. Windows rehearsals and the historical archive remain separate. "
        "Tables show mean +/- 95% Student-t confidence intervals across five runs."
    )
    content[0]["table"][3][1] = "Retained for comparison; current conclusions use results/current"

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    e1 = runs["E1_concurrency"]
    e2 = runs["E2_burst"]
    fig, grid = plt.subplots(2, 2, figsize=(7, 3.5))
    axes = grid.flat
    for model in ("v1_threaded", "v2_pool", "v3_async"):
        sizes = (100, 500, 1000, 2000)
        for ax, metric, label in (
            (axes[0], "login_ms.p95", "Login p95 (ms)"),
            (axes[1], "server.cpu_pct_peak", "Peak CPU (% one core)"),
            (axes[2], "server.rss_mb_peak", "Peak RSS (MB)"),
            (axes[3], "server.handles_peak", "Peak open FDs"),
        ):
            stats = [mean_ci95([at(r, metric) for r in e1[f"{model}_n{n}"]]) for n in sizes]
            ax.errorbar(sizes, [s["mean"] for s in stats],
                        yerr=[(s["ci95_high"] - s["ci95_low"]) / 2 for s in stats],
                        marker="o", capsize=3, label=model)
            ax.set(xlabel="Clients", ylabel=label)
            ax.tick_params(labelsize=8)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, ncol=3, loc="upper center", fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(figures / "linux_e1.png", dpi=150)
    plt.close(fig)
    table = [["E2 configuration", "Failures / 10000", "Login p95 ms (95% CI)"]]
    for config, rows in e2.items():
        table.append([config, str(sum(r["failed"] for r in rows)),
                      ci(rows, "login_completion_ms.p95")])
    content[7] = {
        "title": "7. Linux concurrency and login bursts (E1-E2)",
        "image": "linux_e1.png", "table": table,
        "paragraphs": [
            "E1 compares V1, V2 and V3 at 100, 500, 1000 and 2000 clients. Each run uses a fresh "
            "database and a two-CPU, 2-GB container; local generator processes share this CPU "
            "budget. The client timeout/retry budget is identical across models. V2 uses the "
            "same complete protocol as V1, with a pinned pool of 64 workers. Raw resources "
            "and per-client data are retained. E2 uses "
            "the shaped campus path and actual LOGIN RPCs, with bounded jittered retries. "
            "Backlog and somaxconn are controlled independently; kernel counters are captured."
        ],
    }
    e2_observations = [row for key, row in transport.items() if key.startswith("E2_burst/")]
    overflows = sum(at(r, "counter_deltas.TcpExtListenOverflows") for r in e2_observations)
    drops = sum(at(r, "counter_deltas.TcpExtListenDrops") for r in e2_observations)
    content[7]["paragraphs"].append(
        f"Captured E2 kernel deltas: ListenOverflows={overflows}, ListenDrops={drops}. "
        "Zero deltas indicate no observed queue overflow under that tested workload; "
        "they do not prove a larger backlog was necessary."
    )
    e3 = runs["E3_deadline_spike"]
    e4 = runs["E4_timewait"]
    e5 = runs["E5_failures"]
    table = [["Configuration", "Failure / integrity outcome", "Latency / ACK timing (95% CI)"]]
    for config, rows in e3.items():
        table.append([config, f"{sum(r['failed'] for r in rows)}/10000 failed",
                      "Setup SAVE p99 " + ci(rows, "save_ms.p99") + " ms; last ACK "
                      + ci(rows, "last_ack_offset_s", 2) + " s"])
    for config, rows in e4.items():
        table.append(["E4 " + config, f"{sum(r['other_errors'] for r in rows)} RPC errors",
                      "New TIME_WAIT " + ci(rows, "new_time_wait_sockets")])
    for config, rows in e5.items():
        lost = sum(r["lost_answers"] for r in rows)
        dup = sum(r["duplicated_answers"] for r in rows)
        mismatch = sum(r["content_mismatches"] for r in rows)
        timers = sum(r.get("timer_inconsistencies", 0) for r in rows)
        table.append(["E5 " + config, f"Lost{lost}; dup{dup}; bad content{mismatch}; "
                      f"timer errors{timers}",
                      "Recovery p95 " + ci(rows, "recovery_s.p95", 2) + " s"])
    fig, axes = plt.subplots(1, 2, figsize=(9, 2.6))
    labels = [c.replace("nodelay_", "") for c in e3]
    for ax, metric, label in (
        (axes[0], "save_ms.p99", "Setup SAVE p99 (ms)"),
        (axes[1], "submit_ms.p99", "SUBMIT p99 (ms)"),
    ):
        stats = [mean_ci95([at(r, metric) for r in rows]) for rows in e3.values()]
        ax.bar(range(4), [s["mean"] for s in stats],
               yerr=[(s["ci95_high"] - s["ci95_low"]) / 2 for s in stats], capsize=3)
        ax.set(ylabel=label)
        ax.set_xticks(range(4), labels, rotation=20)
    fig.tight_layout()
    fig.savefig(figures / "linux_e3.png", dpi=150)
    plt.close(fig)
    content[8] = {
        "title": "8. Linux submission, connection reuse and recovery (E3-E5)",
        "table": table, "image": "linux_e3.png",
        "paragraphs": [
            "E3 waits for preparation to finish, then schedules final submissions across five "
            "seconds. Failed preparations remain failures and readiness/attempt counts are "
            "reported. The last-ACK clock "
            "starts at the beginning of that window; ten seconds is the target. Late submissions "
            "and all failed clients remain in the raw data. E4 measures real heartbeat RPCs "
            "and client-side TIME_WAIT with the client as active closer. E5 drops 5% of clients "
            "and hard-kills/restarts the server; per-client held sequences, acknowledged answers "
            "and final database content are checked. All configurations have five seeds."
        ],
    }
    e6 = runs["E6_heterogeneous"]
    e7 = runs["E7_security"]
    table = [["Defense setting", "Legitimate failures / 500", "SAVE p95 ms (95% CI)"]]
    for config, rows in e7.items():
        table.append([config, str(sum(at(r, "legitimate.failed_clients") for r in rows)),
                      ci(rows, "legitimate.p95_ms")])
    content[10]["table"] = table
    for config in ("syn_cookies_off", "syn_cookies_on"):
        rows = [r for key, r in transport.items() if key.startswith("E7_security/" + config + "/")]
        sent = sum(at(r, "counter_deltas.TcpExtSyncookiesSent") for r in rows)
        intervals = [v for r in rows for v in r["syn_retransmission_intervals_s"]]
        content[10]["paragraphs"].append(
            f"{config}: captured SyncookiesSent delta={sent}; "
            f"{len(intervals)} repeated SYN/SYN-ACK intervals. "
            "Exact intervals and per-run counters are in transport_observations.json."
        )
    content[10]["paragraphs"][-1] = (
        "The table reports the legitimate workload during each isolated comparison, with "
        "five runs per setting. Packet captures, attack logs and before/after TCP counters "
        "permit independent inspection of cookie activation and queue pressure. Defense "
        "effectiveness must be judged alongside legitimate-client harm, especially behind NAT."
    )
    e8 = runs["E8_tcp_tuning"]
    table = [["Path / setting", "Failures", "SAVE or download ms; fairness (95% CI)"]]
    mixed = e6["mixed"]
    for group in ("campus", "broadband", "mobile"):
        rows = [r["groups"][group] for r in mixed]
        tail = [{**r, "p99": sorted(r["latencies_ms"])[
            min(len(r["latencies_ms"]) - 1, round(.99 * (len(r["latencies_ms"]) - 1)))
        ] if r["latencies_ms"] else 0} for r in rows]
        table.append(["E6 " + group, str(sum(r["failed_clients"] for r in rows)),
                      "SAVE p99 " + ci(tail, "p99") + "; Jain "
                      + ci(rows, "jain_goodput", 3)])
    for config in ("dead_peer_idle5", "dead_peer_keepalive90"):
        table.append([config, "n/a", "Detection " + ci(e6[config], "server_detected_s", 2) + " s"])
    for config, rows in e8.items():
        table.append(["E8 " + config.replace("campus_", ""),
                      str(sum(r["failed"] for r in rows)),
                      "Download " + ci(rows, "download_ms") + "; Jain "
                      + ci(rows, "jain_goodput", 3)])
    content[11] = {
        "title": "11. Heterogeneous paths, flow control and trade-offs (E6-E8)",
        "table": table,
        "paragraphs": [
            "E6 runs campus/broadband/mobile containers simultaneously with a 50/30/20 split "
            "of 2000 clients arriving over 60 seconds. Each sends five saves over an accelerated "
            "20-second observation period. Bidirectional shaping and source addresses are "
            "recorded. Fairness is compared within a path; unlike paths have different budgets. "
            "Fairness uses actual acknowledged saves per elapsed second, including failed "
            "clients' delivered progress; zero progress counts as zero. Dead-peer trials "
            "blackhole client traffic without FIN/RST, separately testing idle and keepalive.",
            "E8 uses 20 simultaneous downloads per run. Receive buffer size, reader pacing "
            "and mobile loss are controlled; incomplete or invalid paper chunks fail the "
            "download. Five seeds per setting quantify variation. Buffer observations are "
            "per-connection socket evidence, not a claim that every congestion-control "
            "algorithm was compared (that extension is optional).",
            "Operational recommendation: retain persistent connections and durable group "
            "commit, use post-login session limits to protect NAT users, and validate the "
            "measured timeout/heartbeat balance for mobile users. Recheck failed targets "
            "before deployment; a completed campaign does not make every configuration suitable."
        ],
    }
    content[9]["table"][3][1] = (
        "Expected 3100 short-lived closes including login; newly observed TIME_WAIT "
        + ci(e4["short_lived"], "new_time_wait_sockets")
    )
    content[9]["table"][-2][1] = (
        "Keepalive approx. 90 s; current detection "
        + ci(e6["dead_peer_keepalive90"], "server_detected_s", 2) + " s"
    )
    model = calculations(ROOT, root)
    occupancy = at(model, "request_occupancy_comparison.measurements", [])
    selected = [r for r in occupancy if "v3_async_n2000/" in r["source"]]
    deadline = [r for r in occupancy if "nodelay_on_group/" in r["source"]]
    content[9]["paragraphs"] = [
        "Little's Law uses request counts, mean server dispatch latency and independently "
        "time-integrated in-flight gauges from the same complete observation window. "
        "The whole workload starts and ends empty. This is a finite-window conservation "
        "check; it does not independently validate stationary M/M/1 assumptions.",
        "Five actual FULL/WAL writer calibrations provide the independent service-rate "
        f"input, mu={model['inputs']['service_rate_per_s']:.1f} commits/s. M/M/1 disk-only "
        "predictions omit network delay, session writes and batching waits, so they are "
        "compared as a simplified baseline. E1 curves show the actual latency as load rises. "
        "Group commit is bulk service; synchronized arrivals and shared CPU violate M/M/1.",
        "At 2000 clients, observed mean dispatch latency is "
        + ci(selected, "mean_response_ms") + " ms, versus disk-only M/M/1 "
        + ci(selected, "disk_only_mm1_response_ms", 3)
        + " ms (assuming one commit/request). Heartbeats perform no disk commit, paper "
        "writes can wait for the socket, and batching changes effective service; this "
        "assumption is intentionally exposed rather than fitted to the measured latency.",
    ]
    content[9]["table"][-1][1] = (
        "E1 n2000: predicted L " + ci(selected, "predicted_L", 3) + "; observed "
        + ci(selected, "observed_L", 3) + ". E3 group: predicted "
        + ci(deadline, "predicted_L", 3) + "; observed " + ci(deadline, "observed_L", 3)
    )
    fin = [json.loads(p.read_text()) for p in sorted(
        (root / "model_inputs").glob("fin_timeout5_*.json")
    )]
    retained = sum(at(r, "at_11s.count") for r in fin)
    content[8]["paragraphs"].append(
        f"Fresh kernel check: tcp_fin_timeout=5 retained {retained}/{30 * len(fin)} "
        "client TIME_WAIT sockets at 11 seconds across five isolated trials. The setting "
        "controls FIN-WAIT-2 behavior and did not shorten the observed TIME_WAIT lifetime."
    )
    for config in ("nodelay_on_group", "nodelay_off_group"):
        observations = [r for key, r in transport.items()
                        if key.startswith("E3_deadline_spike/" + config + "/")]
        content[8]["paragraphs"].append(
            config + ": captured " + str(sum(r["small_data_segments"] for r in observations))
            + " small data segments and " + str(sum(r["pure_acks"] for r in observations))
            + " pure ACKs. Compare timestamped packets with the controlled latency table; "
            "packet counts alone do not prove delayed-ACK causation."
        )
    content[12]["paragraphs"][0] = (
        "Independent packet loss cannot reproduce every cellular outage. This single-host "
        "Docker campaign shares host CPU and storage; containers use a two-CPU server budget "
        "and container-local SQLite, with closed database copies exported afterward. E1/E5 "
        "use loopback transport to isolate concurrency/recovery; E2-E4 and E6-E8 traverse "
        "the routed lab. Windows rehearsals and historical results are retained separately. "
        "Confidence intervals describe these five runs and are not production guarantees."
    )

    add_supplemental(content, root, runs, transport)


def add_supplemental(content, root, runs, transport):
    model = calculations(ROOT, root)
    syn = model["initial_syn_loss_model"]
    if "tcp_syn_linear_timeouts" in syn:
        content[9]["table"][6][1] = (
            f"Active SYN: linear={syn['tcp_syn_linear_timeouts']}, "
            f"retries={syn['tcp_syn_retries']}; independent p={syn['p']}: "
            f"mean extra {1000 * syn['expected_additional_delay_s']:.3f} ms. "
            "First intervals captured; later intervals follow the documented kernel schedule."
        )
    ports = model["inputs"]["captured_port_range"]
    content[9]["table"][4][1] = (
        f"Captured {ports[0]}-{ports[1]}: {model['port_budget']} ports; "
            f"illustrative {model['port_rate_limit_60s_no_reuse_per_tuple']:.2f}/s at 60 s."
    )
    narrow = {}
    for mode in ("persistent", "short_lived"):
        rows = [json.loads(p.read_text()) for p in sorted(
            (root / "model_inputs/port_budget" / mode).glob("*/summary.json")
        )]
        if rows:
            narrow[mode] = sum(r["eaddrnotavail_errors"] for r in rows)
    if len(narrow) == 2:
        content[9]["table"].append([
            "Controlled exhaustion",
            "Fresh loopback namespaces, 128 ports, reuse disabled, five trials/mode: "
            f"EADDRNOTAVAIL persistent={narrow['persistent']}, "
            f"short-lived={narrow['short_lived']}. Normal lab uses its captured wider range.",
        ])

    occupancy = at(model, "request_occupancy_comparison.measurements", [])
    selected = [r for r in occupancy if "v3_async_n2000/" in r["source"]]
    if any(r.get("disk_only_mm1_response_ms") is None for r in selected):
        content[9]["paragraphs"][-1] = (
            "Observed mean dispatch latency at 2000 clients is "
            + ci(selected, "mean_response_ms") + " ms. At least one run has lambda>=mu "
            "under the one-commit-per-request model, so no finite stationary prediction is "
            "pooled. Finite arrivals, disk variability, session writes and bulk commits "
            "explain why this simplified queue is an imperfect description."
        )

    null = []
    for summary in sorted((root / "model_inputs/null_actual").glob("*/summary.json")):
        row = json.loads(summary.read_text())
        metrics_path = summary.parent / "server_metrics/metrics.jsonl"
        if metrics_path.exists():
            records = [json.loads(line) for line in metrics_path.read_text().splitlines() if line]
            final = next(r for r in reversed(records) if r.get("kind") == "summary")
            count = at(final, "histograms.request_latency_ms.count")
            window = at(final, "gauge_integrals.requests_in_flight.window_s", 1)
            row["rpc_rate"] = count / window
        null.append(row)
    if null:
        content[5]["paragraphs"].append(
            "Actual-generator check: loadgen.launcher with four workers, 2000 clients, five seeds, "
            "against V3 with an in-memory store and a small paper: "
            f"{sum(r['ok'] for r in null)}/{sum(r['clients'] for r in null)} completed; "
            "measured RPC rate " + ci(null, "rpc_rate") + "/s. "
            "This validates RPC-generation headroom for that baseline; bulk-paper parsing "
            "and durable storage are evaluated separately. Raw client records are retained."
        )

    security = content[10]["paragraphs"][:3]
    security.append(
        "Each setting has five trials. Legitimate failures and latency are reported together; "
        "enabling a kernel flag alone does not establish that its defense activated."
    )
    for config in ("syn_cookies_off", "syn_cookies_on"):
        rows = [r for key, r in transport.items() if key.startswith("E7_security/" + config + "/")]
        cookies = sum(at(r, "counter_deltas.TcpExtSyncookiesSent") for r in rows)
        security.append(f"{config}: actual SyncookiesSent delta={cookies}. "
                        "Timestamped captures and retry intervals are preserved.")
    evictions = []
    for config in ("slow_unprotected", "slow_protected"):
        rows = [json.loads(p.read_text()) for p in sorted(
            (root / "E7_security" / config).glob("*/attack/summary.json")
        )]
        evictions.append(f"{config}: {sum(r['evicted_by_server'] for r in rows)}/"
                         f"{sum(r['opened'] for r in rows)} opened idle sockets evicted")
    security.append("; ".join(evictions) + ".")
    for config in ("nat_strict", "nat_layered"):
        rows = [json.loads(p.read_text()) for p in sorted(
            (root / "E7_security" / config).glob("*/attack.json")
        )]
        busy = sum(at(r, "replies_by_type.BUSY") for r in rows)
        sent = sum(r.get("requests_sent", 0) for r in rows)
        security.append(f"{config}: bounded abuser sent {sent} heartbeats; BUSY replies={busy}. "
                        "Batches exercise the session bucket; legitimate clients remain paced.")
    content[10]["paragraphs"] = security

    slow = [r for key, r in transport.items() if key.startswith("E8_tcp_tuning/campus_small_slow/")]
    mobile = [r for key, r in transport.items()
              if key.startswith("E8_tcp_tuning/mobile_default_fast/")]
    windows = sum(r.get("zero_window_advertisements", 0) for r in slow)
    retrans = sum(at(r, "counter_deltas.TcpRetransSegs") for r in mobile)
    algorithms = sorted({a for r in mobile for a in r.get("congestion_algorithms", [])})
    content[11]["paragraphs"].append(
        f"Packet evidence: small-buffer/slow-reader captures contain {windows} zero-window "
        f"advertisements; mobile server RetransSegs delta={retrans}, "
        f"captured algorithms={algorithms}. "
        "Server ss-tim samples expose cwnd, RTO and skmem; client diagnostics run after the "
        "timed transfer. A file smaller than the sender buffer need not block the application "
        "even when the advertised receive window limits actual transmission."
    )
    schedule = root / "confirmation_schedule.json"
    if schedule.exists():
        data = json.loads(schedule.read_text())
        content[6]["paragraphs"].append(
            f"Confirmatory runs use deterministic shuffled order, seed {data['shuffle_seed']}. "
            "Original runs and source snapshots are retained. V3 moves session and SQLite "
            "reads off-loop; the load-generator client discards failed recovery streams. "
            "All E1-E8 configurations are repeated. Protocol, session, store and V1/V2 "
            "files are byte-identical to the baseline."
        )
    interruptions = root / "interrupted_runs.json"
    if interruptions.exists():
        content[12]["paragraphs"].insert(1,
            "Host/VM pauses are identified from independent wall/monotonic clock gaps. "
            "Their original data are retained outside the final matrix and reruns are logged. "
            "Ordinary overload failures remain results; latency percentiles describe completed "
            "requests alongside the reported failure counts. E6 uses rolling 20-second clients "
            "over 60-second arrivals; E1 supplies the 2000-connection capacity comparison."
        )
    content[-1]["paragraphs"][3] = (
        "Generate current tables with experiments/build_report_tables.py --root results/current. "
        "Rebuild this report with python -m experiments.build_submission. Source snapshots, "
        "JUnit output, the full raw matrix and supplemental calibrations accompany the archive."
    )
    content[12]["paragraphs"][-1] = (
        "Current evidence: results/current; report/generated/transport_observations.json; "
        "report/generated/model.json; evidence/current_manifest.json; evidence/verification.json. "
        "Original measurements remain archived with their own source identities."
    )
    content[12]["title"] = "13. Limitations, provenance and references"
    content[13]["title"] = "14. Reproduction and remaining submission gates"
    e1, e3, e5, e6, e7 = (runs[name] for name in (
        "E1_concurrency", "E3_deadline_spike", "E5_failures", "E6_heterogeneous", "E7_security"
    ))
    failures = {model: sum(r["failed"] for r in e1[f"{model}_n2000"])
                for model in ("v1_threaded", "v2_pool", "v3_async")}
    lost = sum(r["lost_answers"] for rows in e5.values() for r in rows)
    duplicates = sum(r["duplicated_answers"] for rows in e5.values() for r in rows)
    timers = sum(r["timer_inconsistencies"] for rows in e5.values() for r in rows)
    nat = {config: sum(at(r, "legitimate.failed_clients") for r in e7[config])
           for config in ("nat_strict", "nat_layered")}
    qualified = [n for n in (100, 500, 1000, 2000)
                 if all(r["failed"] == 0 and at(r, "login_ms.p95") < 2000
                        and at(r, "save_ms.p99") < 1000 for r in e1[f"v3_async_n{n}"])]
    observed_capacity = max(qualified) if qualified else 0
    content.insert(12, {
        "title": "12. Evidence-based stakeholder decisions",
        "table": [
            ["Stakeholder", "Measured finding / decision"],
            ["Students / NAT labs",
             f"Strict IP cap: {nat['nat_strict']}/500 legitimate failures; "
             f"layered policy: {nat['nat_layered']}/500. Release IP slots after login; "
             "apply session limits, preserve SUBMIT/RESUME and use bounded jittered retries."],
            ["Exam cell / invigilators",
             f"Crash tests: lost {lost}, duplicate {duplicates}, timer inconsistencies {timers}. "
             "Keep durable ACK and authoritative persisted deadlines; do not trade integrity "
             "for an early ACK."],
            ["IT security",
             "Use cookies and a short pre-login deadline; compare counter activation and "
             "legitimate outcomes in E7. Keep authenticated read timeout 90 s for mobile users."],
            ["Network administrators",
             "Prefer persistent sessions. E4 short-lived mode created "
             + ci(runs["E4_timewait"]["short_lived"], "new_time_wait_sockets")
             + " new TIME_WAIT sockets/run; group bandwidth is shared, not per student."],
            ["Management",
             f"At 2000 clients, V1/V2/V3 failures per10000: "
             f"{failures['v1_threaded']}/{failures['v2_pool']}/{failures['v3_async']}. "
             "V3 peak RSS " + ci(e1["v3_async_n2000"], "server.rss_mb_peak")
             + " MB. Prefer V3 on the tested two-CPU, 2-GB budget; validate new hardware."],
            ["Helpdesk",
             "Record run/session identifiers and retry hints. Kernel dead-peer detection was "
             + ci(e6["dead_peer_keepalive90"], "server_detected_s", 2)
             + " s; the 5-s idle experiment is a diagnostic comparison, not the mobile default."],
        ],
        "paragraphs": [
            f"The highest V3 scale with zero failed clients, login p95 below 2 s and SAVE p99 "
            f"below 1 s in every E1 seed was {observed_capacity} clients. This is an observed "
            "limit for this shared server/generator test, not a guaranteed capacity bound. "
            "Use it as a qualification limit and require further evidence for larger loads.",
            "Group-commit last ACK: " + ci(e3["nodelay_on_group"], "last_ack_offset_s", 2)
            + " s; per-save: " + ci(e3["nodelay_on_per_save"], "last_ack_offset_s", 2)
            + " s. Choose durable group commit and persistent V3 as the candidate configuration. "
            "Interpret successful-request latency together with failed-client counts. "
            "Batching preserves the durable-ACK boundary; it adds bounded waiting and complexity.",
            "A bounded 64-worker V2 holds one worker per persistent session, so queued students "
            "can time out before a worker is available. V1 consumes a thread per connection. "
            "V3 avoids those thread costs but shares one event loop: CPU-heavy work and disk "
            "operations must remain bounded or off-loop. E1 isolates these limits on loopback.",
            "The candidate is supported only within this lab workload. Normal autosave is "
            "30 s; E6 accelerates activity to five saves/20 s. A real 2000-student deployment "
            "also needs longer soak tests, real authentication traffic and uplink coexistence "
            "tests. These are stated deployment limits, not invented passing measurements.",
        ],
    })
