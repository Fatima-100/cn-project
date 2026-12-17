"""Generate an evidence-qualified 12-15-page report, diagrams and measured plots.

No missing laboratory result is invented or promoted from local loopback data.
"""

from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path

from experiments.capacity_model import calculations
from experiments.evidence import ROOT, matrix, source_identity, validate_suite
from experiments.process import mean_ci95


def load_runs(root: Path) -> dict[str, list[dict]]:
    return {
        p.name: [
            json.loads(f.read_text(encoding="utf-8")) for f in sorted(p.glob("*/summary.json"))
        ]
        for p in sorted((root / "E3_deadline_spike").glob("*"))
        if p.is_dir()
    }


def plots(local: dict[str, list[dict]], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.size": 10,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.2,
        }
    )
    out.mkdir(parents=True, exist_ok=True)
    if local:
        fig, axes = plt.subplots(1, 2, figsize=(9, 3.3))
        labels = [c.replace("nodelay_", "").replace("_per_save", "/save") for c in local]
        values = [mean_ci95([r["submit_ms"]["p95"] for r in rs]) for rs in local.values()]
        axes[0].bar(
            range(len(values)),
            [v["mean"] for v in values],
            yerr=[(v["ci95_high"] - v["ci95_low"]) / 2 for v in values],
            capsize=3,
        )
        axes[0].set_ylabel("Mean run p95 SUBMIT latency (ms)")
        axes[0].set_title("Local loopback, 95% CI across seeds")
        axes[1].bar(
            range(len(values)),
            [sum(r["failed"] for r in rs) for rs in local.values()],
            color="#a83d44",
        )
        axes[1].set_ylabel("Failed clients across all five runs")
        axes[1].set_title("Failures retained, not discarded")
        for ax in axes:
            ax.set_xticks(range(len(labels)), labels, rotation=20)
        fig.tight_layout()
        fig.savefig(out / "local_e3.png", dpi=160)
        plt.close(fig)
    e4 = {}
    for mode in ("persistent", "short_lived"):
        e4[mode] = [
            json.loads(p.read_text())
            for p in sorted((ROOT / "evidence").glob(f"e4_{mode}_real_seed*.json"))
        ]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3))
    for ax, key, label in (
        (axes[0], "rate_per_s", "Throughput (RPC/s)"),
        (axes[1], "time_wait_delta", "TIME_WAIT increase"),
    ):
        vals = [mean_ci95([r[key] for r in rs]) for rs in e4.values()]
        ax.bar(
            list(e4),
            [v["mean"] for v in vals],
            yerr=[(v["ci95_high"] - v["ci95_low"]) / 2 for v in vals],
            capsize=4,
        )
        ax.set_ylabel(label)
    fig.suptitle("Archived Linux E4: five runs per mode; mean and 95% CI")
    fig.tight_layout()
    fig.savefig(out / "historical_e4.png", dpi=160)
    plt.close(fig)
    old = [json.loads(p.read_text()) for p in sorted((ROOT / "evidence").glob("e5_v3_seed*.json"))]
    fig, ax = plt.subplots(figsize=(9, 2.8))
    ax.plot([r["seed"] for r in old], [r["recovery_s"]["p95"] for r in old], "o-")
    ax.set(
        xlabel="Seed",
        ylabel="Recovery p95 (seconds)",
        title="Archived V3 E5: 200 clients/run, zero lost/duplicate answers reported",
    )
    fig.tight_layout()
    fig.savefig(out / "historical_e5.png", dpi=160)
    plt.close(fig)


def sections(
    local: dict[str, list[dict]], model: dict, missing: list[str], identity: dict
) -> list[dict]:
    verification_path = ROOT / "evidence/verification.json"
    verification = json.loads(verification_path.read_text()) if verification_path.exists() else {}
    test_count = str(verification.get("passed", "See verification log"))
    e3_table = [["Local configuration", "Runs", "Mean run p95 ms", "Failures / attempts"]]
    for config, runs in local.items():
        stats = mean_ci95([r["submit_ms"]["p95"] for r in runs])
        half = (stats["ci95_high"] - stats["ci95_low"]) / 2
        e3_table.append(
            [
                config,
                str(len(runs)),
                f"{stats['mean']:.2f} +/- {half:.2f}",
                f"{sum(r['failed'] for r in runs)} / {sum(r['n_clients'] for r in runs)}",
            ]
        )
    total_runs = sum(len(configs) for configs in matrix().values()) * 5
    return [
        {
            "title": "Scalable online-exam server",
            "subtitle": "Transport-layer design, load testing and hardening",
            "paragraphs": [
                "Computer Networks - Assignment 3. Team: Fatima Sajid, Umm-e-Aimen and Manahil "
                "Amin. "
                "Team contributions and AI-assisted implementation are disclosed in AI_USAGE.md.",
                "Evidence-qualified implementation report, 17 December 2026. This document "
                "distinguishes "
                "current automated verification, newly collected Windows loopback measurements, "
                "and "
                "historical Linux artifacts. These datasets are not pooled or represented as "
                "equivalent.",
                f"Code base: {identity['git_sha'][:12]}; "
                f"uncommitted changes: {identity['worktree_dirty']}. "
                "The source digest and per-run records are preserved with the measurements.",
                "Submission status: implementation and local verification are available. The new "
                "full "
                "Linux experiment matrix is not complete. The operator deferred those runs "
                "because the "
                "Docker Linux engine was unresponsive. No target score is asserted by this report.",
            ],
            "table": [
                ["Evidence class", "Meaning"],
                [
                    "Automated verification",
                    f"{test_count} tests passed; see evidence/verification.json",
                ],
                ["Local E3", "2,000 clients, four settings, five runs each; loopback only"],
                ["Historical archive", "Original E2/E4/E5/E6/E8 JSONs and selected TCP captures"],
                [
                    "Full Linux matrix",
                    f"{total_runs} required runs; {len(missing)} unresolved gate checks",
                ],
            ],
        },
        {
            "title": "1. Problem analysis and stakeholder requirements",
            "paragraphs": [
                "The workload has four distinct phases: a 2,000-person arrival burst, auto-save "
                "and "
                "heartbeat traffic over persistent connections, reconnects after failures, and "
                "synchronized "
                "final submission. Durable acknowledgment and bounded resource use are the primary "
                "correctness and availability requirements.",
                "At a 30-second auto-save interval the mean offered SAVE rate is 66.67/s. A "
                "five-second "
                "deadline window offers up to 400 SUBMIT/s. Burst averages alone do not describe "
                "peak "
                "queue occupancy, scheduling stalls or variation between network paths.",
                "Priority is given to preventing acknowledged-answer loss, preserving the "
                "authoritative "
                "timer, then completing final submissions. Latency, fairness and cost are "
                "optimized within "
                "those requirements. A missed goal must be reported and justified rather than "
                "hidden.",
            ],
            "table": [
                ["Stakeholder", "Need / design conflict"],
                [
                    "Students",
                    "Login p95 <2 s; SAVE p99 <1 s; zero lost ACKed answers; NAT fairness",
                ],
                [
                    "Invigilators / exam cell",
                    "Authoritative deadline, idempotent submission; durability adds latency",
                ],
                ["IT security", "Resist SYN/slow-client abuse; strict IP limits can block a lab"],
                [
                    "Network administrators",
                    "Document uplink demand, shared bandwidth, queues and other traffic",
                ],
                ["Management", "Commodity hardware; explicit CPU/RSS/FD measurements at scale"],
                ["Helpdesk", "Predictable ERR/BUSY responses, retry hints and traceable run logs"],
            ],
        },
        {
            "title": "2. Transport background and interpretation",
            "paragraphs": [
                "TCP is an ordered byte stream: the application must frame messages and handle "
                "partial "
                "reads and writes. Connection establishment and application login are separate "
                "milestones. "
                "A successful connect call is not evidence that the server promptly processed "
                "LOGIN. "
                "The report uses RFC 9293 as the TCP reference.",
                "Listen-queue behavior depends on effective application backlog and kernel "
                "limits. SYN "
                "pressure and completed-handshake accept pressure must be measured separately. "
                "RFC 4987 "
                "describes defense trade-offs; this report does not claim that every kernel loses"
                " all "
                "TCP options when SYN cookies are used. Negotiation must be checked in the actual"
                " trace.",
                "Retransmission timing is investigated using RFC 6298 and captured packet "
                "sequences. "
                "Approximately one-, three- and seven-second setup delays are consistent with "
                "cumulative "
                "retry intervals under particular assumptions; latency buckets alone do not prove"
                " how "
                "many SYNs were retransmitted.",
                "Connection reuse reduces handshakes and active closes. TIME_WAIT observations "
                "must identify "
                "the closer, source/destination tuple, duration and port range. FIN-WAIT-2 "
                "settings are not "
                "a general TIME_WAIT tuning mechanism; use the Linux IP-sysctl documentation and "
                "the run's "
                "captured settings rather than assuming a configuration file was applied.",
                "Flow control, receive buffers and application read speed interact during paper "
                "transfer. "
                "Congestion behavior must be supported by cwnd/retransmission/RTO observations "
                "over time. "
                "Changing buffer size and reader pacing together cannot isolate the buffer's "
                "effect.",
            ],
        },
        {
            "title": "3. Architecture and concurrency design",
            "diagram": "architecture",
            "paragraphs": [
                "V1 uses a blocking handler thread per connection. V3 uses a single asyncio "
                "accept/read "
                "loop plus off-loop session persistence and one SQLite writer. V2 is an optional "
                "bounded "
                "pool used to demonstrate persistent-connection worker starvation, not the "
                "recommendation.",
                "The server issues a token and stores an absolute deadline; runtime remaining "
                "time uses "
                "a monotonic clock. Re-login returns the same session. Answer rows use "
                "(session,qid) as "
                "their unique key and retain the highest client sequence. Submission is checked "
                "inside "
                "the writer transaction so late concurrent saves cannot change finalized answers.",
                "The Linux driver starts a run-specific server and database for every "
                "setting/seed. "
                "Within E5 only, restart deliberately reuses that run's database. Client groups "
                "run in "
                "their own containers; client and router-egress shaping document both directions.",
            ],
        },
        {
            "title": "4. Protocol, state and recovery sequence",
            "diagram": "sequence",
            "paragraphs": [
                "Frames contain a four-byte big-endian length followed by UTF-8 JSON, with a 64 "
                "KiB body "
                "limit and base64 paper chunks. Sequence fields reject booleans, floats and "
                "out-of-range "
                "integers; question IDs are nonempty strings. V1 and V3 use the same field "
                "semantics.",
                "State transitions are NEW to ACTIVE on valid exam activity or RESUME, and then to "
                "SUBMITTED on durable finalization. Repeated SUBMIT is idempotent. SAVE after "
                "finalization "
                "is rejected. A save ACK is emitted only after durable commit; a lost ACK is "
                "resolved "
                "through RESUME and same-sequence retry. Client replay compares per-question "
                "state rather "
                "than assuming that one high acknowledged sequence covers every earlier question.",
            ],
        },
        {
            "title": "5. Implementation and correctness verification",
            "paragraphs": [
                "The persistence queue now has an explicit capacity and nonblocking enqueue. A "
                "full "
                "queue produces a retryable BUSY response, including final submissions when hard "
                "capacity "
                "is exhausted. SUBMIT/RESUME priority does not mean unlimited resources. The "
                "client must "
                "retry the same sequence, respecting the retry hint.",
                "Future delivery tolerates cancellation without killing the writer. Session "
                "mutations "
                "are published only after persistence succeeds. An accepted active request is "
                "drained "
                "during normal shutdown before forced cancellation at the configured deadline. "
                "Store, "
                "session and metrics resources have explicit finalization paths.",
                "New behavioral tests hold a commit pending while initiating shutdown, saturate a "
                "one-slot queue and verify subsequent recovery, inject a transient connect "
                "refusal, run "
                "independent E3 seeds against an already used server, and reject "
                "missing/rehearsal/tampered "
                "evidence. These tests complement framing, hard-kill durability, timer and "
                "concurrency tests.",
                "A passing suite proves the exercised cases. It does not replace the required "
                "Linux "
                "measurements or establish behavior under arbitrary hardware failures. E5 "
                "additionally "
                "checks stored answer content; bounded total deadlines prevent permanent failure "
                "hangs.",
            ],
            "table": [
                ["Requirement", "Implementation / verification"],
                ["F1-F2", "protocol.py; strict framing/field and partial-I/O tests"],
                ["F3-F5", "session.py, store.py; resume, timer, retry, transaction and kill tests"],
                ["F6-F8", "V1/V2/V3, limits.py; concurrency, queue and shutdown tests"],
                ["F9-F10", "metrics.py, loadgen; graphable counters and client-result checks"],
            ],
        },
        {
            "title": "6. Experimental setup and methodology",
            "paragraphs": [
                "Every run has a configuration, seed, unique database, source digest, environment "
                "snapshot and completed-run marker. A measured baseline may have service "
                "failures; those "
                "are retained. Infrastructure failures and interrupted runs cannot count as "
                "completed evidence.",
                "The matrix requests five distinct seeds per configuration. Confidence intervals "
                "are "
                "computed across run-level quantities using Student's t. Mean run p99 and pooled "
                "p99 are "
                "different statistics and must be labelled accordingly. One run is not presented "
                "with "
                "a measured five-run confidence interval.",
                "The server container is limited to 2 CPU and 2 GB in Compose. E1/E5 are "
                "documented as "
                "same-container generator/server workloads. Mixed-path experiments use separate "
                "client "
                "containers. Bandwidth applies to the shaped group/interface, not an assumed "
                "dedicated "
                "2 Mbps link for every mobile student. Verify actual settings before interpreting"
                " results.",
            ],
            "table": [
                ["Experiment", "Required configurations"],
                ["E1", "V1/V3 x 100/500/1000/2000 clients; V2 starvation characterization"],
                ["E2", "10/60 s x backlog 128/1024/4096 x somaxconn 128/4096"],
                ["E3", "NODELAY on/off x per-save/group, fresh runs, 2000 submits/5 s"],
                ["E4-E5", "Persistent/short-lived; V1/V3 disconnect and crash recovery"],
                ["E6", "Simultaneous 50/30/20 mix plus idle/keepalive detection"],
                ["E7", "Baseline, cookie, slow-client and NAT-defense comparisons"],
                ["E8", "Controlled buffer/reader combinations plus mobile-loss download"],
            ],
        },
        {
            "title": "7. Current local deadline-spike measurements",
            "table": e3_table,
            "image": "local_e3.png",
            "paragraphs": [
                "These are newly collected Windows loopback measurements with 2,000 clients per "
                "run. "
                "The generator and server share this machine. They do not reproduce the Linux "
                "qdisc "
                "profiles or prove mixed-network fairness. Configuration-specific raw JSON, "
                "per-client "
                "records, CSV and provenance are retained under results/local_verified_retry.",
                "An earlier local batch exposed initial connection refusals. It is preserved "
                "separately "
                "under results/local_verification. The revised driver uses bounded jittered "
                "connection "
                "retries, records retries and late submissions, and retains failures. It does not"
                " silently "
                "turn a failed first attempt into a zero-latency observation.",
                "The graph reports mean per-run p95 with between-run uncertainty and total "
                "failures. "
                "A configuration with low latency among successful clients but many failures is "
                "not "
                "automatically preferable. The all-submit goal also needs actual submission "
                "offsets and "
                "last-ACK time, not only successful-request median latency.",
            ],
        },
        {
            "title": "8. Archived Linux transport and recovery observations",
            "image": "historical_e4.png",
            "image2": "historical_e5.png",
            "paragraphs": [
                "Archived E4 contains five real HEARTBEAT-RPC runs per mode, 100 clients and 30 "
                "RPCs/client. "
                "Persistent reuse reduces connection churn. The observed short-lived TIME_WAIT "
                "count is "
                "consistent with 3,000 RPC connections plus 100 login connections, rather than "
                "evidence "
                "that the client exhausted its ports.",
                "Archived V3 E5 reports 200/200 completed on five seeds with zero lost/duplicate "
                "answers. "
                "This supports recovery at that tested scale; it is not a 2,000-client crash "
                "proof for "
                "the modified implementation. Archived Nagle pcaps and selected E2/E6/E8 "
                "socket/counter "
                "artifacts remain available. Their hashes protect integrity, not missing-run "
                "completeness.",
            ],
        },
        {
            "title": "9. Analytical model versus observations",
            "paragraphs": [
                "Calculations are executable in experiments/capacity_model.py and explained in "
                "docs/model.md. "
                "Little's Law uses a mean response time in a matching observation window. The "
                "earlier "
                "median-based request-occupancy inference is withdrawn; observed same-window "
                "occupancy "
                "is still required to complete that comparison.",
                "The historical disk benchmark is a Windows microbenchmark. Its service rate is an "
                "input assumption, not a measured Linux server capacity. Group commit is a "
                "bulk-service "
                "system; variable batches and scheduling break simple M/M/1 assumptions. Rates "
                "fitted "
                "to observed latency must not be represented as independent predictions.",
            ],
            "table": [
                ["Quantity", "Prediction / observation / limit"],
                ["Arrival", "2000/10 = 200 connections/s; assumed 35 ms SYN residence -> mean 7"],
                ["Accept stall", "Backlog 128 / 200 per second = 0.64 s; verify effective limit"],
                [
                    "Finite E4 closes",
                    f"Expected {model['e4_expected_timewait_including_login_connections']}; "
                    f"archived mean {model['e4_measured_timewait_mean']:.1f}",
                ],
                [
                    "Port budget",
                    "Captured 32768-60999 -> 28232 ports; illustrative 470.53/s at 60 s",
                ],
                ["Five-second burst", "400 closes/s x 5 s -> 2000; not steady-state 24000"],
                [
                    "SYN-loss model",
                    "p=0.02, 1 s doubling intervals -> mean extra 20.83 ms under assumptions",
                ],
                ["Detection", "Approx. 90 s predicted; archived 92.59 s, only one kernel trial"],
                ["Request occupancy", "NOT MEASURED: collect same-window mean W and observed L"],
            ],
        },
        {
            "title": "10. Security hardening, NAT effects and ethics",
            "paragraphs": [
                "All attack-style runs are confined to the isolated Docker lab. The driver checks"
                " the "
                "server, router, clients and attacker with the preflight guard before execution. "
                "The "
                "attack endpoint is fixed to 10.10.40.20 on the experimental port; no public or "
                "university "
                "host is accepted as a target.",
                "The SYN comparison is bounded to 1,000 probes. Automatic RST replies from the "
                "attacker "
                "are suppressed only for that private endpoint during the run so genuine half-open "
                "pressure can be observed. The rule and modified kernel settings are restored "
                "during "
                "cleanup. Counter evidence must show whether cookies actually activated; merely "
                "enabling "
                "the setting is not evidence of defense effectiveness.",
                "Slow-client defense is compared with a long pre-login baseline. NAT experiments "
                "compare "
                "a strict retained per-IP slot policy against post-login release and session "
                "throttling. "
                "One hundred legitimate NAT clients run during the bounded workload; their "
                "failures, "
                "latency and saved-answer progress are the outcomes of interest, not only "
                "attacker eviction.",
                "These new comparisons are implemented but NOT MEASURED here because Linux "
                "execution was "
                "deferred. The signed undertaking is in docs/ETHICS.md. The original "
                "dates/signatures are "
                "preserved; this report does not fabricate new signatures or an earlier proposal "
                "submission.",
            ],
        },
        {
            "title": "11. Trade-offs and stakeholder recommendations",
            "paragraphs": [
                "Recommend V3 as the controlled deployment candidate, with durable SQLite WAL "
                "storage, "
                "persistent connections, validated credentials, bounded queues and explicit retry"
                " hints. "
                "This is conditional on the remaining Linux comparison; no claim is made that it "
                "is "
                "universally fastest or uses less RSS than V1 on every machine.",
                "Separate concurrency model from flush policy when attributing a result. Do not "
                "label a "
                "per-save penalty as a threading penalty if the compared servers used different "
                "policies. "
                "Likewise distinguish p50 from p95; approximately 30 ms in the older E3 table was"
                " a "
                "median, not the p95. Historical group-commit fairness below 0.9 is a missed goal"
                " requiring "
                "explanation, not a number to reverse or omit.",
            ],
            "table": [
                ["Stakeholder", "Recommended compromise"],
                [
                    "Students / NAT labs",
                    "Loose pre-login IP cap, post-login session limits; bounded retries",
                ],
                [
                    "Mobile users",
                    "Persistent token-based RESUME; documented heartbeat/read-timeout balance",
                ],
                [
                    "Exam cell",
                    "Durable ACK, persisted timer, idempotent finalization; accept measured flush"
                    " cost",
                ],
                ["Network team", "Verify per-group aggregate rate; keep connection churn low"],
                [
                    "Security / operations",
                    "Resource caps, isolated defense evidence, actual counter monitoring",
                ],
                [
                    "Management / helpdesk",
                    "Measured CPU/RSS/FD cost; simple logs and reproducible diagnostics",
                ],
            ],
        },
        {
            "title": "12. Limitations, provenance and references",
            "paragraphs": [
                "Independent packet loss does not model every real cellular outage. Single-host "
                "testing "
                "shares CPU and virtual-disk effects. Historical captures predate the current "
                "code and "
                "must not be presented as current-version validation. Only one kernel-keepalive "
                "trial "
                "and three short-idle trials are currently archived. E1/E3 original raw data and "
                "the "
                "complete E6/E8 matrix remain missing from the historical archive.",
                "The group attribution is preserved with transparent AI disclosure. The teacher's "
                "separate group-written-core requirement still requires the team's direct "
                "discussion "
                "with the instructor. Generated remediation, including core changes, is logged "
                "accurately "
                "in AI_USAGE.md; a successful test run does not resolve an authorship constraint.",
                "References: W. Eddy (ed.), RFC 9293, Transmission Control Protocol, August 2022. "
                "https://www.rfc-editor.org/rfc/rfc9293.html",
                "W. Eddy, RFC 4987, TCP SYN Flooding Attacks and Common Mitigations, August 2007. "
                "https://www.rfc-editor.org/rfc/rfc4987.html",
                "V. Paxson et al., RFC 6298, Computing TCP's Retransmission Timer, June 2011. "
                "https://www.rfc-editor.org/rfc/rfc6298.html",
                "Linux kernel documentation, IP Sysctl, accessed 17 December 2026. "
                "https://docs.kernel.org/networking/ip-sysctl.html",
                "Project evidence: evidence/manifest.json; evidence/e5_v3_seed1..5.json; "
                "evidence/e4_*_real_seed*.json; results/local_verified_retry; docs/model.md. "
                "Run metadata includes source digest, settings, context and artifact hashes.",
            ],
        },
        {
            "title": "13. Reproduction and remaining submission gates",
            "paragraphs": [
                "Install the declared development and reproduction extras in an activated "
                "environment: "
                "python -m pip install -e '.[dev,repro]'. Run python -m ruff check . and python "
                "-m pytest -q.",
                "On a host with a working Docker Linux engine, run python -m experiments.suite "
                "--only all. "
                "This builds/verifies the images and records results/current. The driver refuses "
                "stale "
                "images, reused run directories, missing required settings and failed child "
                "processes. "
                "Use a new output root for a new campaign; do not overwrite the earlier evidence.",
                "Run python experiments/validate_evidence.py --root results/current. Its default "
                "is the "
                "full configuration/seed gate, not a hash-only check. The complete failure list "
                "is written "
                "to report/generated/coverage.json. Archive-only validation requires "
                "--integrity-only "
                "and cannot establish experiment completeness.",
                "Generate current tables with experiments/build_report_tables.py --root "
                "results/current. "
                "Regenerate this report with python -m experiments.build_submission after "
                "collecting "
                "the remaining runs. Review changed measurements and conclusions before final "
                "submission.",
                "Attach the original proposal or its genuine submission record, the full data "
                "archive, "
                "individual contributions and ethics undertaking. Rehearse the failure/recovery "
                "demo "
                "and prepare each member to explain both their own component and its interactions.",
            ],
            "table": [
                ["Gate", "Current status"],
                ["Code correctness checks", f"{test_count} verified tests; see stored log"],
                [
                    "Local E3 matrix",
                    f"{sum(len(v) for v in local.values())} completed loopback runs",
                ],
                [
                    "Historical integrity",
                    "Hash manifest checked; completeness is a separate question",
                ],
                [
                    "New Linux campaign",
                    f"{len(missing)} unresolved checks; execution deferred by operator",
                ],
                ["Report", "Editable source, measured figures and paginated PDF generated"],
                ["Final grade", "Instructor assessment; no guaranteed 93/93 claim"],
            ],
        },
    ]


def diagram(kind: str):
    from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String

    drawing = Drawing(490, 285)

    def arrow(x1, y1, x2, y2, label=""):
        from math import hypot

        drawing.add(Line(x1, y1, x2, y2, strokeColor="#345d77"))
        length = hypot(x2 - x1, y2 - y1)
        dx, dy = (x2 - x1) / length, (y2 - y1) / length
        drawing.add(
            Polygon(
                [x2, y2, x2 - 6 * dx - 3 * dy, y2 - 6 * dy + 3 * dx,
                 x2 - 6 * dx + 3 * dy, y2 - 6 * dy - 3 * dx],
                fillColor="#345d77",
            )
        )
        if label:
            drawing.add(String((x1 + x2) / 2, y1 + 5, label, fontSize=8, textAnchor="middle"))

    def box(x, y, w, h, rows):
        drawing.add(Rect(x, y, w, h, fillColor="#edf3f7", strokeColor="#345d77"))
        for i, text in enumerate(rows):
            drawing.add(
                String(x + w / 2, y + h - 15 - 13 * i, text, fontSize=9, textAnchor="middle")
            )

    if kind == "state":
        drawing = Drawing(490, 95)
        box(20, 40, 110, 40, ["NEW", "LOGIN token issued"])
        box(190, 40, 110, 40, ["ACTIVE", "Exam activity / RESUME"])
        box(360, 40, 110, 40, ["SUBMITTED", "Durable finalization"])
        arrow(130, 60, 190, 60, "activity")
        arrow(300, 60, 360, 60, "SUBMIT")
        drawing.add(Line(75, 40, 75, 12, strokeColor="#345d77"))
        drawing.add(Line(75, 12, 415, 12, strokeColor="#345d77"))
        arrow(415, 12, 415, 40)
        drawing.add(String(245, 18, "SUBMIT may also finalize NEW", fontSize=8,
                           textAnchor="middle"))
    elif kind == "architecture":
        for x, rows in (
            (0, ["Campus / NAT", "10.10.10.0/24", "50% of clients"]),
            (170, ["Broadband", "10.10.20.0/24", "30% of clients"]),
            (340, ["Mobile", "10.10.30.0/24", "20% of clients"]),
        ):
            box(x, 215, 145, 60, rows)
            arrow(x + 72, 215, 245, 180)
        box(
            100,
            135,
            290,
            45,
            ["Router: NAT for campus; explicit qdisc profiles",
             "Bidirectional shaping recorded in each run"],
        )
        arrow(245, 135, 245, 110)
        box(
            115,
            65,
            260,
            45,
            ["V3 asyncio + admission + session manager", "One accepted request per handler"],
        )
        arrow(245, 65, 245, 40)
        box(
            115,
            0,
            260,
            40,
            ["Bounded SQLite writer / durable ACK", "Metrics, counters and packet capture"],
        )
    else:
        for x, label in ((70, "Student"), (265, "Server"), (435, "SQLite")):
            drawing.add(String(x, 275, label, fontSize=10, textAnchor="middle"))
            drawing.add(Line(x, 10, x, 262, strokeColor="#9cabb5"))
        rows = [
            (70, 265, "LOGIN"),
            (265, 70, "token + remaining time"),
            (70, 265, "SAVE(qid,seq)"),
            (265, 435, "durable commit"),
            (265, 70, "ACK lost: connection breaks"),
            (70, 265, "RESUME(token,last_seq)"),
            (265, 70, "held state + remaining"),
            (70, 265, "same-sequence retry if absent"),
            (70, 265, "SUBMIT(seq)"),
            (265, 435, "atomic finalization"),
            (265, 70, "ACK(final=true)"),
        ]
        for i, (x1, x2, label) in enumerate(rows):
            arrow(x1, 246 - i * 22, x2, 246 - i * 22, label)
    return drawing


def build(local_root: Path, lab_root: Path, output: Path) -> dict:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import (
        Image,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    local = load_runs(local_root)
    if len(local) != 4 or any(len(r) != 5 for r in local.values()):
        raise ValueError("Report requires all four local E3 configurations with five runs each")
    model = calculations(ROOT, lab_root)
    missing = validate_suite(lab_root)
    identity = source_identity()
    figures = ROOT / "report/generated/figures"
    plots(local, figures)
    content = sections(local, model, missing, identity)
    from experiments.lab_report import attach_results

    attach_results(content, lab_root, figures, missing)
    assert len(content) in {14, 15}
    (ROOT / "report/generated/model.json").write_text(json.dumps(model, indent=2))
    (ROOT / "report/generated/coverage.json").write_text(
        json.dumps({"complete": not missing, "root": str(lab_root), "errors": missing}, indent=2)
    )
    styles = getSampleStyleSheet()
    normal = ParagraphStyle(
        "ReportBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=12.5,
        spaceAfter=8,
        alignment=TA_LEFT,
    )
    small = ParagraphStyle("ReportCell", parent=normal, fontSize=8.5, leading=11, spaceAfter=0)
    story = []
    md = []
    for index, section in enumerate(content):
        title = section["title"]
        story.append(
            Paragraph(escape(title), styles["Title"] if index == 0 else styles["Heading1"])
        )
        md.extend([f"# {title}" if index == 0 else f"## {title}", ""])
        if section.get("subtitle"):
            story.append(Paragraph(escape(section["subtitle"]), styles["Heading2"]))
        if section.get("diagram"):
            story.append(diagram(section["diagram"]))
            if section["diagram"] == "sequence":
                story.append(Paragraph("Session state transitions", styles["Heading3"]))
                story.append(diagram("state"))
            md.append("Diagram rendered as vector artwork in the accompanying PDF.\n")
        if section.get("table"):
            rows = [[Paragraph(escape(str(c)), small) for c in row] for row in section["table"]]
            count = len(rows[0])
            widths = [511 / count] * count
            if count == 2:
                widths = [137, 374]
            table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dbe8f1")),
                        (
                            "ROWBACKGROUNDS",
                            (0, 1),
                            (-1, -1),
                            [colors.white, colors.HexColor("#f5f7f9")],
                        ),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#c5d1da")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.extend([table, Spacer(1, 12)])
            md.append("| " + " | ".join(section["table"][0]) + " |")
            md.append("|" + "---|" * count)
            md.extend("| " + " | ".join(row) + " |" for row in section["table"][1:])
            md.append("")
        for key in ("image", "image2"):
            if section.get(key):
                img = Image(str(figures / section[key]))
                img.drawHeight *= 490 / img.drawWidth
                img.drawWidth = 490
                story.extend([img, Spacer(1, 10)])
                md.append(f"![{section[key]}](generated/figures/{section[key]})\n")
        for text in section.get("paragraphs", []):
            story.append(Paragraph(escape(text), normal))
            md.extend([text, ""])
        if index < len(content) - 1:
            story.append(PageBreak())
    output.parent.mkdir(parents=True, exist_ok=True)

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#4d6070"))
        canvas.drawString(
            42, 25, "Online-exam server | evidence-qualified report | 17 December 2026"
        )
        canvas.drawRightString(A4[0] - 42, 25, str(doc.page))
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(output),
        pagesize=A4,
        leftMargin=42,
        rightMargin=42,
        topMargin=40,
        bottomMargin=44,
        title="Scalable online-exam server",
        author="Fatima Sajid; Umm-e-Aimen; Manahil Amin; declared AI assistance",
    )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    old = ROOT / "report/final_report.md"
    legacy = ROOT / "report/legacy_report_91b9e8d.md"
    if old.exists() and not legacy.exists():
        legacy.write_bytes(old.read_bytes())
    old.write_text("\n".join(md), encoding="utf-8")
    status = {
        "pdf": str(output),
        "local_runs": sum(len(r) for r in local.values()),
        "missing_lab_checks": len(missing),
        "identity": identity,
    }
    (ROOT / "report/generated/submission_status.json").write_text(json.dumps(status, indent=2))
    return status


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--local-root", type=Path, default=ROOT / "results/local_verified_retry")
    ap.add_argument("--lab-root", type=Path, default=ROOT / "results/current")
    ap.add_argument("--out", type=Path, default=ROOT / "output/pdf/final_report.pdf")
    args = ap.parse_args()
    print(json.dumps(build(args.local_root, args.lab_root, args.out), indent=2))


if __name__ == "__main__":
    main()
