"""Build an honest deadline report from a sealed snapshot of completed runs."""
import argparse
import json
import math
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
sys.path.insert(0, str(ROOT))
from experiments import build_submission, lab_report
from experiments.capacity_model import calculations
from experiments.evidence import file_hash, matrix, source_identity, validate_suite
from experiments.lab_report import at
from experiments.process import mean_ci95
from experiments.transport_analysis import analyze


def estimate(rows, key, digits=1):
    values = [at(r, key, None) for r in rows]
    values = [v for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
    if not values:
        return "NOT MEASURED"
    if len(values) == 1:
        return f"{values[0]:.{digits}f} (single run)"
    stat = mean_ci95(values)
    return f"{stat['mean']:.{digits}f} +/- {(stat['ci95_high']-stat['ci95_low'])/2:.{digits}f}"


def attach(content, root, figures, errors):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    team = json.loads((ROOT / "docs/team_details.json").read_text(encoding="utf-8"))
    member_labels = "; ".join(f"{m['name']} ({m['roll_number']})" for m in team["members"])
    content[0]["paragraphs"][0] = (
        f"Computer Networks - Assignment 3. Section {team['section']}. Team: {member_labels}. "
        "Team contributions and AI-assisted implementation are disclosed in AI_USAGE.md."
    )

    runs = {e: {c: [json.loads(p.read_text()) for p in sorted((root / e / c).glob("*/summary.json"))]
                for c in configs} for e, configs in matrix().items()}
    total = sum(len(rows) for configs in runs.values() for rows in configs.values())
    covered = sum(bool(rows) for configs in runs.values() for rows in configs.values())
    complete = sum(len(rows) == 5 for configs in runs.values() for rows in configs.values())
    state = f"{total}/235 final-version runs; {covered}/47 settings represented; {complete}/47 with five seeds"
    transport = analyze(root, figures.parent / "transport_observations.json")
    # ss -tim can prefix the TCP line with skmem. Its first token is then
    # memory accounting, not the congestion-control name.
    for record in transport.values():
        if "socket_samples" in record:
            sample_text = "\n".join(record["socket_samples"])
            record["congestion_algorithms"] = sorted(set(re.findall(
                r"(?:^|\s)([a-z][a-z0-9_]*)\s+(?=(?:wscale|rto|rtt):)", sample_text
            )))
            record["algorithm_parser"] = "name before TCP timing fields; ignore skmem prefix"
    (figures.parent / "transport_observations.json").write_text(json.dumps(transport, indent=2))
    (figures.parent / "linux_summary.json").write_text(json.dumps(runs, indent=2))
    content[0]["paragraphs"][1] = (
        "Deadline submission report, 17 December 2026. Current Linux measurements use one final "
        "source version. Earlier baselines and Windows rehearsals retain their own provenance. "
        "Single-run values have no confidence interval; +/- intervals require at least two seeds."
    )
    content[0]["paragraphs"][-1] = (
        "Verification status: " + state + ". The required five-seed matrix is incomplete. "
        "Measured failures and unavailable observations are shown explicitly. No grade is guaranteed."
    )
    content[0]["table"] = [
        ["Evidence", "Status"],
        ["Code verification", "448 tests passed; Ruff passed; stored JUnit and exact source digest"],
        ["Current Docker data", state],
        ["Earlier data", "Retained separately; different versions are not pooled into current CIs"],
        ["Main remaining gate", "Finish five repetitions per setting; team review, attribution and viva"],
    ]
    content[5]["paragraphs"].append(
        "A regression reproduced event-loop blocking on a session mutex held during another "
        "student's persistence. V3 now offloads session and SQLite reads as well as writes. "
        "The client also discards failed RESUME/replay streams, preventing late replies from "
        "being interpreted as the next RPC response. Both fixes have behavioral regressions."
    )
    null = []
    for file in sorted((root / "model_inputs/null_actual").glob("*/summary.json")):
        row = json.loads(file.read_text())
        metrics = file.parent / "server_metrics/metrics.jsonl"
        if metrics.exists():
            records = [json.loads(line) for line in metrics.read_text().splitlines() if line]
            final = next(r for r in reversed(records) if r.get("kind") == "summary")
            row["rpc_rate"] = at(final, "histograms.request_latency_ms.count") / at(
                final, "gauge_integrals.requests_in_flight.window_s", 1)
        null.append(row)
    if null:
        failed_null = sum(r["failed"] for r in null)
        conclusion = (
            f"There were {failed_null} failed clients. This shared generator/server CPU baseline "
            "does not establish headroom or isolate the generator from V3 executor overhead."
            if failed_null else
            "This establishes completion for the small-paper memory baseline, not disk "
            "durability or bulk-paper capacity."
        )
        content[5]["paragraphs"].append(
            f"Actual four-process generator baseline: {len(null)} seeds at2000 clients, V3 "
            f"with an in-memory store and small paper; {sum(r['ok'] for r in null)}/"
            f"{sum(r['clients'] for r in null)} completed. RPC rate "
            + estimate(null, "rpc_rate") + "/s. " + conclusion
        )
    content[6]["table"] = [["Experiment", "Completed final runs", "Settings with data"]]
    for e, configs in runs.items():
        content[6]["table"].append([e, str(sum(map(len, configs.values()))) + "/" + str(len(configs)*5),
                                      str(sum(bool(r) for r in configs.values())) + "/" + str(len(configs))])
    content[6]["paragraphs"].append(
        "Execution was interrupted and resumed. A submission-deadline pass prioritizes missing "
        "settings, then continues repetitions. Saved schedules and run records document this "
        "order; it is not represented as an uninterrupted, fully randomized campaign. "
        "The snapshot contains only runs with completed markers and verified artifact hashes."
    )
    e1, e2, e3, e4, e5, e6, e7, e8 = (runs[e] for e in matrix())
    fig, grid = plt.subplots(2, 2, figsize=(7, 3.1))
    for model in ("v1_threaded", "v2_pool", "v3_async"):
        for ax, metric, label in zip(grid.flat,
                ("login_ms.p95", "server.cpu_pct_peak", "server.rss_mb_peak", "server.handles_peak"),
                ("Login p95 (ms)", "Peak CPU (% one core)", "Peak RSS MB", "Peak FDs")):
            xs, ys = [], []
            for n in (100, 500, 1000, 2000):
                values = [at(r, metric, None) for r in e1[f"{model}_n{n}"]]
                values = [v for v in values if isinstance(v, (int, float))]
                xs.append(n)
                ys.append(sum(values)/len(values) if values else math.nan)
            ax.plot(xs, ys, "o-", label=model)
            ax.set(xlabel="Clients", ylabel=label)
            ax.tick_params(labelsize=8)
    handles, labels = grid.flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, .92))
    fig.savefig(figures / "deadline_e1.png", dpi=150)
    plt.close(fig)
    table = [["E2 setting (n runs)", "Failed / attempted", "Total login p95 ms"]]
    for config, rows in e2.items():
        table.append([f"{config} ({len(rows)})", f"{sum(r['failed'] for r in rows)}/{2000*len(rows)}"
                      if rows else "NOT MEASURED", estimate(rows, "login_completion_ms.p95")])
    content[7] = {"title": "7. Current concurrency and login results (E1-E2)",
                  "image": "deadline_e1.png", "table": table, "paragraphs": [
        "E1 points are means of available final-version runs; absent points are not zeros. "
        "Server and generator share the two-CPU, 2-GB container. Full paper parsing and disk "
        "work can therefore compete with request generation. E2 measures actual LOGIN RPCs "
        "over the campus path; it separates TCP setup from total login completion. "
        "The table states the repetition count; single runs cannot establish repeatability."
    ]}
    content[7]["paragraphs"].append(
        "E1 uses roughly5-s autosave and heartbeat periods and a20-s simulated exam; normal "
        "autosave is30s. Its overall-client failures are not synonymous with lost acknowledged "
        "answers. The separate E2 sixty-second arrival test measures the specified login target."
    )
    table = [["Setting (n)", "Correctness / failures", "Timing / fairness"]]
    for config, rows in e3.items():
        table.append([f"E3 {config} ({len(rows)})", str(sum(r["failed"] for r in rows)) + " failed"
                      if rows else "NOT MEASURED", "Last ACK " + estimate(rows, "last_ack_offset_s", 2)
                      + " s; Jain " + estimate(rows, "jain_index", 3) if rows else "NOT MEASURED"])
    for config, rows in e4.items():
        table.append([f"E4 {config} ({len(rows)})", str(sum(r["other_errors"] for r in rows)) + " RPC errors"
                      if rows else "NOT MEASURED", "New TIME_WAIT " + estimate(rows, "new_time_wait_sockets")])
    for config, rows in e5.items():
        outcome = (f"Lost {sum(r['lost_answers'] for r in rows)}; dup {sum(r['duplicated_answers'] for r in rows)}; "
                   f"timer {sum(r['timer_inconsistencies'] for r in rows)}") if rows else "NOT MEASURED"
        table.append([f"E5 {config} ({len(rows)})", outcome,
                      "Recovery p95 " + estimate(rows, "recovery_s.p95", 2) + " s"])
    content[8] = {"title": "8. Current deadline, reuse and recovery results (E3-E5)",
                  "table": table, "paragraphs": [
        "E3 waits until preparation finishes, then schedules submissions across five seconds. "
        "Its setup SAVE latency is not the steady-state SAVE target. The last ACK clock starts "
        "at that submission window. Failed clients, late attempts and readiness are retained. "
        "A deadline run with all ACKs can still have a late attempt or low latency fairness.",
        "E5 starts its crash timer after every student logs in, drops 5%, and hard-kills and "
        "restarts the server on the same database. Per-client acknowledged state, duplicate "
        "rows, content and remaining-time observations are checked. Zero measured loss is "
        "evidence for the tested workloads, not proof against arbitrary hardware failures.",
        "E4 counts newly observed TIME_WAIT tuples, retaining raw before/after sets. The "
        "client is the active closer. Normal wide-port-range reuse tests and controlled "
        "port-exhaustion probes must be identified separately."
    ]}
    failed_path = root / "failed_attempts.json"
    if failed_path.exists():
        failed = json.loads(failed_path.read_text())
        content[8]["paragraphs"].append(
            f"Uncompleted stress attempts: {len(failed)}. Affected repetitions: "
            + ", ".join(f["run"] for f in failed)
            + ". Original V3 recovery seed4 exceeded the 300-s experiment deadline. "
            "Raw logs and failure reasons are preserved in failed_runs and failed_attempts.json. "
            "These are failures, excluded from completed-run latency statistics; full-scale "
            "recovery is not validated across five seeds. Failed repetitions were not retried "
            "until successful or silently replaced."
        )
    content[8]["paragraphs"].append(
        "E5 is accelerated:20 answers/client with uniform0.2-1.0s think time, rather than one "
        "autosave/30s. With zero RPC delay that think time alone offers up to about3333 saves/s "
        "at2000 active clients, versus66.67/s nominal exam saves. This is an offered-load "
        "estimate, not measured throughput. The stress timeout still prevents a five-seed "
        "full-scale recovery validation."
    )
    model = calculations(ROOT, root)
    occupancy = at(model, "request_occupancy_comparison.measurements", [])
    model_rows = [["Quantity", "Prediction / available observation"],
        ["Login arrivals", "2000/10=200/s; 2000/60=33.33/s. Assumed 35-ms SYN residence gives mean7."],
        ["Accept stall", "128/200=0.64s at the mean burst rate; compare captured effective limits and drops."],
        ["Writer service", f"Independent actual FULL/WAL writer mu={model['inputs']['service_rate_per_s']:.1f}/s; "
                           "not a full-server throughput measurement."],
        ["Port budget", f"Captured range {model['inputs']['captured_port_range']}; {model['port_budget']} ports; "
                        f"illustrative {model['port_rate_limit_60s_no_reuse_per_tuple']:.2f}/s at60s/no reuse."],
        ["TIME_WAIT", "100*(30+1)=3100 short-lived closes; current new tuples "
                     + estimate(e4["short_lived"], "new_time_wait_sockets")],
        ["Keepalive", "60+10*3~90s; observed " + estimate(e6["dead_peer_keepalive90"], "server_detected_s", 2) + " s"],
    ]
    for label, token in (("E1 V3 n2000", "v3_async_n2000/"), ("E3 group", "nodelay_on_group/")):
        selected = [r for r in occupancy if token in r["source"]]
        model_rows.append([label + " occupancy", "Predicted L " + estimate(selected, "predicted_L", 3)
                           + "; integrated L " + estimate(selected, "observed_L", 3)])
    content[9] = {"title": "9. Analytical model and measured comparisons", "table": model_rows,
                  "paragraphs": [
        "Little's Law uses mean dispatch latency and independently integrated request gauges "
        "from the same complete observation window. It checks finite-workload conservation; "
        "it does not independently validate a stationary M/M/1 model. A single mean or p99 "
        "cannot establish a stable queue. Per-run calculations and input sources are retained.",
        "The service input is five actual AnswerStore calibrations from the byte-identical "
        "FULL/WAL store. Disk-only M/M/1 omits session writes, network, CPU and batching waits. "
        "Group commit is bulk service. These simplifications explain model limitations rather "
        "than fitting the service rate to the measured latency.",
        "The SYN-loss calculation must use the running kernel's active retry schedule. "
        "Until the supplemental active-SYN capture is supplied, the executable doubling "
        "example is illustrative, not a measured kernel schedule. Repeated SYN/SYN-ACK "
        "intervals from available captures remain in transport_observations.json."
    ]}
    content[9]["paragraphs"].append(
        "The overloaded E1 occupancy comparison can disagree substantially: integrated gauges "
        "include time spent by dispatches that end in cancellation or connection errors, while "
        "the latency histogram records completed dispatches. Those populations need not match. "
        "Treat that row as a limitation of the measurement, not a successful Little's Law validation."
    )
    syn = model["initial_syn_loss_model"]
    if "tcp_syn_linear_timeouts" in syn:
        content[9]["paragraphs"][2] = (
            f"Five isolated active-SYN probes captured the early retries. Kernel linear retries="
            f"{syn['tcp_syn_linear_timeouts']}; tcp_syn_retries={syn['tcp_syn_retries']}. "
            f"At independent SYN loss p={syn['p']}, the model gives mean extra "
            f"{1000*syn['expected_additional_delay_s']:.3f} ms. Later intervals follow the "
            "documented kernel schedule, not a claim that the full timeout was captured. "
            "Active SYN and passive SYN-ACK schedules differ."
        )
    fin = [json.loads(p.read_text()) for p in (root / "model_inputs").glob("fin_timeout5_*.json")]
    if fin:
        content[9]["table"].append(["fin_timeout experiment",
            f"tcp_fin_timeout=5: {sum(at(r,'at_11s.count') for r in fin)}/{30*len(fin)} TIME_WAIT "
            f"sockets retained at11s over{len(fin)} isolated trials; this is FIN-WAIT-2 tuning."])
    for mode in ("persistent", "short_lived"):
        trials = [json.loads(p.read_text()) for p in (root / "model_inputs/port_budget" / mode).glob("*/summary.json")]
        if trials:
            content[9]["table"].append(["128-port probe: " + mode,
                f"{len(trials)} fresh namespaces; EADDRNOTAVAIL total="
                f"{sum(r['eaddrnotavail_errors'] for r in trials)}. Normal lab port range differs."])
    table = [["E7 setting (n)", "Legitimate failures / attempted", "SAVE p95 ms"]]
    for config, rows in e7.items():
        successful = [r for r in rows if at(r, "legitimate.latencies_ms", [])]
        table.append([f"{config} ({len(rows)})",
                      f"{sum(at(r,'legitimate.failed_clients') for r in rows)}/{100*len(rows)}"
                      if rows else "NOT MEASURED", estimate(successful, "legitimate.p95_ms")
                      if successful else "NO SUCCESSFUL SAVEs" if rows else "NOT MEASURED"])
    cookies = {config: sum(at(r, "counter_deltas.TcpExtSyncookiesSent") for key, r in transport.items()
                           if key.startswith("E7_security/" + config + "/"))
               for config in ("syn_cookies_off", "syn_cookies_on")}
    content[10] = {"title": "10. Security defenses, NAT effects and ethics", "table": table,
                   "paragraphs": [
        "Every security run passes the isolation guard on server, router, clients and attacker. "
        "There is no default route. The fixed private target is10.10.40.20:9010. SYN work is "
        "bounded at1000 probes; application abuse at2000 messages. Temporary RST filtering "
        "and kernel settings are cleaned up. The original signed undertaking is preserved.",
        f"Available cookie counter deltas: off={cookies['syn_cookies_off']}, "
        f"on={cookies['syn_cookies_on']}. Enabling a flag does not establish activation; "
        "inspect the corresponding counter and pcap. Missing trials are not zero-impact observations.",
        "The NAT comparison retains a strict IP slot versus releasing it after login and "
        "applying session limits. The batched bot sends20 messages/100ms, enough to exercise "
        "the100/s experimental session bucket. Judge legitimate-client failures and latency "
        "alongside BUSY/eviction counts; attack rejection alone is insufficient."
    ]}
    effects = []
    for config in ("slow_unprotected", "slow_protected"):
        attacks = [json.loads(p.read_text()) for p in (root / "E7_security" / config).glob("*/attack/summary.json")]
        if attacks and all("opened" in r and "evicted_by_server" in r for r in attacks):
            effects.append(config + ": " + str(sum(r["evicted_by_server"] for r in attacks))
                           + "/" + str(sum(r["opened"] for r in attacks)) + " idle sockets evicted")
    bot = [json.loads(p.read_text()) for p in (root / "E7_security/nat_layered").glob("*/attack.json")]
    if bot:
        effects.append(f"layered NAT bot: {sum(r.get('requests_sent',0) for r in bot)} requests, "
                       f"{sum(at(r,'replies_by_type.BUSY') for r in bot)} BUSY replies")
    if effects:
        content[10]["paragraphs"].append("Observed defense activation: " + "; ".join(effects) + ".")
    table = [["Path / setting (n)", "Failures", "Latency or detection; fairness"]]
    for group in ("campus", "broadband", "mobile"):
        rows = [r["groups"][group] for r in e6["mixed"]]
        tail = [{**r, "p99": sorted(r["latencies_ms"])[round(.99*(len(r["latencies_ms"])-1))]
                 if r["latencies_ms"] else 0} for r in rows]
        table.append([f"E6 {group} ({len(rows)})", str(sum(r["failed_clients"] for r in rows)) if rows else "NOT MEASURED",
                      "SAVE p99 " + estimate(tail, "p99") + " ms; Jain " + estimate(rows, "jain_goodput", 3)])
    for config in ("dead_peer_idle5", "dead_peer_keepalive90"):
        table.append([f"{config} ({len(e6[config])})", "n/a", estimate(e6[config], "server_detected_s", 2) + " s"])
    for config, rows in e8.items():
        table.append([f"E8 {config.replace('campus_','')} ({len(rows)})",
                      str(sum(r["failed"] for r in rows)) if rows else "NOT MEASURED",
                      "Download " + estimate(rows, "download_ms") + " ms; Jain " + estimate(rows, "jain_goodput", 3)])
    mobile = [r for key, r in transport.items() if key.startswith("E8_tcp_tuning/mobile")]
    content[11] = {"title": "11. Mixed paths, TCP behavior and buffers (E6-E8)", "table": table,
                   "paragraphs": [
        "E6 uses real campus/broadband/mobile containers with a50/30/20 split.2000 clients "
        "arrive over60s and each sends five saves over20s. This accelerated rolling workload "
        "is not2000 continuously active clients. Within-path fairness uses acknowledged saves "
        "per actual elapsed time; failed clients' delivered progress remains included.",
        "E8 controls receive buffers independently of reader pacing, with20 downloads per "
        "run. Buffers are set before connect; incomplete chunks fail; diagnostics follow the "
        "timed transfer. Saved ss-tim samples contain cwnd, RTO and skmem. "
        f"Available mobile RetransSegs delta={sum(at(r,'counter_deltas.TcpRetransSegs') for r in mobile)}. "
        "Default-algorithm observations do not constitute a comparison of algorithms."
    ]}
    slow = [r for key, r in transport.items() if key.startswith("E8_tcp_tuning/campus_small_slow/")]
    sender_buffers = sorted({value for r in slow for value in r.get("send_buffer_limits", [])})
    buffer_summary = (f"{min(sender_buffers)}-{max(sender_buffers)} ({len(sender_buffers)} distinct)"
                      if sender_buffers else "not captured")
    algorithms = sorted({value for r in mobile for value in r.get("congestion_algorithms", [])})
    samples = "\n".join(s for r in mobile for s in r.get("socket_samples", []))
    sampled = {}
    for name in ("cwnd", "rto"):
        values = [float(v) for v in re.findall(r"\b" + name + r":([\d.]+)", samples)]
        sampled[name] = f"{min(values):g}-{max(values):g}" if values else "not captured"
    content[11]["paragraphs"].append(
        f"Captured small/slow zero-window advertisements={sum(r.get('zero_window_advertisements',0) for r in slow)}; "
        f"sender buffer limits={buffer_summary} bytes. Saved mobile samples: algorithm={algorithms}, "
        f"cwnd={sampled['cwnd']} segments, RTO={sampled['rto']} ms. A paper smaller than the "
        "sender buffer can be queued without blocking the application even while the receive "
        "window limits wire transmission."
    )
    recommendations = {"title": "12. Stakeholder trade-offs and recommendation", "table": [
        ["Stakeholder", "Recommended compromise / evidence boundary"],
        ["Students / NAT labs", "Persistent sessions, per-session limits and bounded jittered retries; judge E7 legitimate failures."],
        ["Exam cell", "Keep durable ACK and authoritative timer; use the measured group-commit deadline/recovery observations."],
        ["Security", "Cookie/slow-client defenses plus session throttling; verify actual activation and NAT harm."],
        ["Network team", "Avoid handshake churn; group bandwidth is shared. Interpret E6/E8 loss and slow-reader evidence."],
        ["Management", "Treat V3 as a candidate, not a validated2000-client deployment. E1 shares CPU with the generator."],
        ["Helpdesk", "Preserve run/session IDs, explicit BUSY hints, reconnect and timer logs; explain retry limits."],
    ], "paragraphs": [
        "Current V3 n2000 failed clients: " + str(sum(r["failed"] for r in e1["v3_async_n2000"]))
        + f"/{2000*len(e1['v3_async_n2000'])}. Login p95 "
        + estimate(e1["v3_async_n2000"], "login_ms.p95") + " ms. "
        "Missed targets remain results. Use the highest measured satisfactory scale as a "
        "qualification limit and collect five-seed evidence before promising larger deployments.",
        "V2 pins64 workers to persistent sessions, so kernel-connect success can precede "
        "a long application-login wait. V1 spends a thread per connection. V3 avoids that "
        "thread-per-client cost but still competes for CPU, disk and executor capacity. "
        "The measured hardware constraint and incomplete repetitions limit the recommendation.",
        "Keep durability when optimizing latency. A completed crash trial with zero lost ACKed "
        "answers supports correctness at that tested scale; it does not make every throughput "
        "target pass. Finishing the remaining repetitions is the principal experimental improvement."
    ]}
    content[12]["title"] = "13. Limitations, provenance and references"
    content[12]["paragraphs"][0] = (
        state + ". This deadline report is incomplete experimental evidence. Its raw snapshot "
        "is sealed separately from the continuing campaign. Single-host Docker shares CPU "
        "and storage; E1/E5 co-locate generator/server. Independent loss is not a full cellular "
        "outage model. Different-version baselines and Windows data are not pooled. "
        "No missing metric is replaced by a successful zero or a fabricated confidence interval."
    )
    content[12]["paragraphs"][-1] = (
        "Current raw snapshot: " + root.relative_to(ROOT).as_posix()
        + "; report/generated/model.json; report/generated/transport_observations.json; "
        "evidence/submission_manifest.json. Each completed run retains settings, source identity "
        "and artifact hashes. The instructor determines the score and authorship compliance."
    )
    content[13]["title"] = "14. Reproduction and submission gates"
    content[13]["table"][4][1] = state
    content[13]["paragraphs"][3] = (
        "Regenerate the deadline report using the supplied build_deadline_report.py with "
        "--snapshot-root " + root.relative_to(ROOT).as_posix()
        + ". Run the full experiment suite into a new root to finish all five repetitions. "
        "A missing-coverage exit from the validator is expected for this partial snapshot; "
        "it must not be suppressed or represented as a full pass."
    )
    content.insert(12, recommendations)
    replacements = {
        "target is10.10": "target is 10.10", "at1000 probes": "at 1000 probes",
        "at2000 messages": "at 2000 messages", "sends20 messages": "sends 20 messages",
        "the100/s": "the 100/s", "with20 downloads": "with 20 downloads",
        "a50/30/20": "a 50/30/20", ".2000 clients": ". 2000 clients",
        "over60s": "over 60 s", "over20s": "over 20 s", "not2000": "not 2000",
        "validated2000": "validated 2000", "pins64": "pins 64", "mean7": "mean 7",
        "at60s": "at 60 s", "at11s": "at 11 s", "over5 isolated": "over 5 isolated",
        "roughly5-s": "roughly 5-s", "a20-s": "a 20-s", "is30s": "is 30 s",
        "accelerated:20": "accelerated: 20", "uniform0.2": "uniform 0.2",
        "about3333": "about 3333", "at2000 active": "at 2000 active", "versus66.67": "versus 66.67",
    }
    for section in content:
        section["paragraphs"] = [apply_replacements(p, replacements) for p in section.get("paragraphs", [])]
        if "table" in section:
            section["table"] = [[apply_replacements(str(c), replacements) for c in row] for row in section["table"]]


def apply_replacements(value, replacements):
    for before, after in replacements.items():
        value = value.replace(before, after)
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-root", type=Path, default=ROOT / "results/final_confirmation")
    parser.add_argument("--snapshot-root", type=Path)
    args = parser.parse_args()
    if args.snapshot_root:
        snapshot = args.snapshot_root.resolve()
    else:
        snapshot = ROOT / "results" / ("submission_snapshot_" + time.strftime("%Y%m%d_%H%M%S"))
        snapshot.mkdir()
        for marker in args.live_root.glob("E*/*/*/run.json"):
            source = marker.parent
            target = snapshot / source.relative_to(args.live_root)
            shutil.copytree(source, target)
        shutil.copytree(args.live_root / "model_inputs", snapshot / "model_inputs")
        for name in ("actual_store",):
            shutil.copytree(ROOT / "results/current/model_inputs" / name,
                            snapshot / "model_inputs" / name, dirs_exist_ok=True)
        for name in ("schedule.json", "deadline_priority_schedule.json", "isolation.txt"):
            if (args.live_root / name).exists():
                shutil.copyfile(args.live_root / name, snapshot / name)
        if (args.live_root / "failed_attempts.json").exists():
            shutil.copyfile(args.live_root / "failed_attempts.json", snapshot / "failed_attempts.json")
            shutil.copytree(args.live_root / "failed_runs", snapshot / "failed_runs")
        shutil.copyfile(__file__, snapshot / "model_inputs/build_deadline_report.py")
    records = list(snapshot.glob("E*/*/*/run.json"))
    identities = {json.loads(p.read_text())["identity"]["source_sha256"] for p in records}
    assert identities == {source_identity()["source_sha256"]}, identities
    for marker in records:
        e, c, s = marker.parent.relative_to(snapshot).parts
        errors = validate_suite(snapshot, (int(s),), {e: [c]})
        assert not errors, errors
    lab_report.attach_results = attach
    result = build_submission.build(ROOT / "results/local_verified_retry", snapshot,
                                     ROOT / "output/pdf/final_report.pdf")
    import fitz
    with fitz.open(ROOT / "output/pdf/final_report.pdf") as document:
        metadata = document.metadata
        team = json.loads((ROOT / "docs/team_details.json").read_text(encoding="utf-8"))
        metadata["author"] = "; ".join(
            f"{m['name']} ({m['roll_number']})" for m in team["members"]
        ) + f"; Section {team['section']}; declared AI assistance"
        document.set_metadata(metadata)
        document.saveIncr()
    info = {"snapshot_root": snapshot.relative_to(ROOT).as_posix(), "completed_runs": len(records),
            "required_runs": 235, "complete": len(records) == 235,
            "settings_represented": len({p.parent.parent.relative_to(snapshot).as_posix() for p in records}),
            "source_identity": source_identity(), "report": result}
    report_helper = snapshot / "model_inputs/build_deadline_report.py"
    if Path(__file__).resolve() != report_helper.resolve():
        shutil.copyfile(__file__, report_helper)
    info["report_processor_sha256"] = file_hash(report_helper)
    (ROOT / "output/submission_snapshot.json").write_text(json.dumps(info, indent=2))
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
