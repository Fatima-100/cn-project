# Scalable online-exam server

| Evidence class | Meaning |
|---|---|
| Automated verification | 434 tests passed; see evidence/verification.json |
| Local E3 | 2,000 clients, four settings, five runs each; loopback only |
| Historical archive | Original E2/E4/E5/E6/E8 JSONs and selected TCP captures |
| Full Linux matrix | 215 required runs; 214 unresolved gate checks |

Computer Networks - Assignment 3. Team: Fatima Sajid, Umm-e-Aimen and Manahil Amin. Team contributions and AI-assisted implementation are disclosed in AI_USAGE.md.

Evidence-qualified implementation report, 17 December 2026. This document distinguishes current automated verification, newly collected Windows loopback measurements, and historical Linux artifacts. These datasets are not pooled or represented as equivalent.

Code base: 91b9e8d7153a; uncommitted changes: True. The source digest and per-run records are preserved with the measurements.

Submission status: 1/215 completed Linux runs; 214 unresolved evidence checks. Completion establishes experiment coverage, not that every performance target was met. The teacher determines the final score.

## 1. Problem analysis and stakeholder requirements

| Stakeholder | Need / design conflict |
|---|---|
| Students | Login p95 <2 s; SAVE p99 <1 s; zero lost ACKed answers; NAT fairness |
| Invigilators / exam cell | Authoritative deadline, idempotent submission; durability adds latency |
| IT security | Resist SYN/slow-client abuse; strict IP limits can block a lab |
| Network administrators | Document uplink demand, shared bandwidth, queues and other traffic |
| Management | Commodity hardware; explicit CPU/RSS/FD measurements at scale |
| Helpdesk | Predictable ERR/BUSY responses, retry hints and traceable run logs |

The workload has four distinct phases: a 2,000-person arrival burst, auto-save and heartbeat traffic over persistent connections, reconnects after failures, and synchronized final submission. Durable acknowledgment and bounded resource use are the primary correctness and availability requirements.

At a 30-second auto-save interval the mean offered SAVE rate is 66.67/s. A five-second deadline window offers up to 400 SUBMIT/s. Burst averages alone do not describe peak queue occupancy, scheduling stalls or variation between network paths.

Priority is given to preventing acknowledged-answer loss, preserving the authoritative timer, then completing final submissions. Latency, fairness and cost are optimized within those requirements. A missed goal must be reported and justified rather than hidden.

## 2. Transport background and interpretation

TCP is an ordered byte stream: the application must frame messages and handle partial reads and writes. Connection establishment and application login are separate milestones. A successful connect call is not evidence that the server promptly processed LOGIN. The report uses RFC 9293 as the TCP reference.

Listen-queue behavior depends on effective application backlog and kernel limits. SYN pressure and completed-handshake accept pressure must be measured separately. RFC 4987 describes defense trade-offs; this report does not claim that every kernel loses all TCP options when SYN cookies are used. Negotiation must be checked in the actual trace.

Retransmission timing is investigated using RFC 6298 and captured packet sequences. Approximately one-, three- and seven-second setup delays are consistent with cumulative retry intervals under particular assumptions; latency buckets alone do not prove how many SYNs were retransmitted.

Connection reuse reduces handshakes and active closes. TIME_WAIT observations must identify the closer, source/destination tuple, duration and port range. FIN-WAIT-2 settings are not a general TIME_WAIT tuning mechanism; use the Linux IP-sysctl documentation and the run's captured settings rather than assuming a configuration file was applied.

Flow control, receive buffers and application read speed interact during paper transfer. Congestion behavior must be supported by cwnd/retransmission/RTO observations over time. Changing buffer size and reader pacing together cannot isolate the buffer's effect.

## 3. Architecture and concurrency design

Diagram rendered as vector artwork in the accompanying PDF.

V1 uses a blocking handler thread per connection. V3 uses a single asyncio accept/read loop plus off-loop session persistence and one SQLite writer. V2 is an optional bounded pool used to demonstrate persistent-connection worker starvation, not the recommendation.

The server issues a token and stores an absolute deadline; runtime remaining time uses a monotonic clock. Re-login returns the same session. Answer rows use (session,qid) as their unique key and retain the highest client sequence. Submission is checked inside the writer transaction so late concurrent saves cannot change finalized answers.

The Linux driver starts a run-specific server and database for every setting/seed. Within E5 only, restart deliberately reuses that run's database. Client groups run in their own containers; client and router-egress shaping document both directions.

## 4. Protocol, state and recovery sequence

Diagram rendered as vector artwork in the accompanying PDF.

Frames contain a four-byte big-endian length followed by UTF-8 JSON, with a 64 KiB body limit and base64 paper chunks. Sequence fields reject booleans, floats and out-of-range integers; question IDs are nonempty strings. V1 and V3 use the same field semantics.

State transitions are NEW to ACTIVE on valid exam activity or RESUME, and then to SUBMITTED on durable finalization. Repeated SUBMIT is idempotent. SAVE after finalization is rejected. A save ACK is emitted only after durable commit; a lost ACK is resolved through RESUME and same-sequence retry. Client replay compares per-question state rather than assuming that one high acknowledged sequence covers every earlier question.

## 5. Implementation and correctness verification

| Requirement | Implementation / verification |
|---|---|
| F1-F2 | protocol.py; strict framing/field and partial-I/O tests |
| F3-F5 | session.py, store.py; resume, timer, retry, transaction and kill tests |
| F6-F8 | V1/V2/V3, limits.py; concurrency, queue and shutdown tests |
| F9-F10 | metrics.py, loadgen; graphable counters and client-result checks |

The persistence queue now has an explicit capacity and nonblocking enqueue. A full queue produces a retryable BUSY response, including final submissions when hard capacity is exhausted. SUBMIT/RESUME priority does not mean unlimited resources. The client must retry the same sequence, respecting the retry hint.

Future delivery tolerates cancellation without killing the writer. Session mutations are published only after persistence succeeds. An accepted active request is drained during normal shutdown before forced cancellation at the configured deadline. Store, session and metrics resources have explicit finalization paths.

New behavioral tests hold a commit pending while initiating shutdown, saturate a one-slot queue and verify subsequent recovery, inject a transient connect refusal, run independent E3 seeds against an already used server, and reject missing/rehearsal/tampered evidence. These tests complement framing, hard-kill durability, timer and concurrency tests.

A passing suite proves the exercised cases. It does not replace the required Linux measurements or establish behavior under arbitrary hardware failures. E5 additionally checks stored answer content; bounded total deadlines prevent permanent failure hangs.

## 6. Experimental setup and methodology

| Experiment | Required configurations |
|---|---|
| E1 | V1/V3 x 100/500/1000/2000 clients; V2 starvation characterization |
| E2 | 10/60 s x backlog 128/1024/4096 x somaxconn 128/4096 |
| E3 | NODELAY on/off x per-save/group, fresh runs, 2000 submits/5 s |
| E4-E5 | Persistent/short-lived; V1/V3 disconnect and crash recovery |
| E6 | Simultaneous 50/30/20 mix plus idle/keepalive detection |
| E7 | Baseline, cookie, slow-client and NAT-defense comparisons |
| E8 | Controlled buffer/reader combinations plus mobile-loss download |

Every run has a configuration, seed, unique database, source digest, environment snapshot and completed-run marker. A measured baseline may have service failures; those are retained. Infrastructure failures and interrupted runs cannot count as completed evidence.

The matrix requests five distinct seeds per configuration. Confidence intervals are computed across run-level quantities using Student's t. Mean run p99 and pooled p99 are different statistics and must be labelled accordingly. One run is not presented with a measured five-run confidence interval.

The server container is limited to 2 CPU and 2 GB in Compose. E1/E5 are documented as same-container generator/server workloads. Mixed-path experiments use separate client containers. Bandwidth applies to the shaped group/interface, not an assumed dedicated 2 Mbps link for every mobile student. Verify actual settings before interpreting results.

## 7. Current local deadline-spike measurements

| Local configuration | Runs | Mean run p95 ms | Failures / attempts |
|---|---|---|---|
| nodelay_off_group | 5 | 84.76 +/- 27.16 | 0 / 10000 |
| nodelay_off_per_save | 5 | 1003.46 +/- 2309.79 | 0 / 10000 |
| nodelay_on_group | 5 | 328.76 +/- 635.30 | 0 / 10000 |
| nodelay_on_per_save | 5 | 2110.21 +/- 3416.69 | 563 / 10000 |

![local_e3.png](generated/figures/local_e3.png)

These are newly collected Windows loopback measurements with 2,000 clients per run. The generator and server share this machine. They do not reproduce the Linux qdisc profiles or prove mixed-network fairness. Configuration-specific raw JSON, per-client records, CSV and provenance are retained under results/local_verified_retry.

An earlier local batch exposed initial connection refusals. It is preserved separately under results/local_verification. The revised driver uses bounded jittered connection retries, records retries and late submissions, and retains failures. It does not silently turn a failed first attempt into a zero-latency observation.

The graph reports mean per-run p95 with between-run uncertainty and total failures. A configuration with low latency among successful clients but many failures is not automatically preferable. The all-submit goal also needs actual submission offsets and last-ACK time, not only successful-request median latency.

## 8. Archived Linux transport and recovery observations

![historical_e4.png](generated/figures/historical_e4.png)

![historical_e5.png](generated/figures/historical_e5.png)

Archived E4 contains five real HEARTBEAT-RPC runs per mode, 100 clients and 30 RPCs/client. Persistent reuse reduces connection churn. The observed short-lived TIME_WAIT count is consistent with 3,000 RPC connections plus 100 login connections, rather than evidence that the client exhausted its ports.

Archived V3 E5 reports 200/200 completed on five seeds with zero lost/duplicate answers. This supports recovery at that tested scale; it is not a 2,000-client crash proof for the modified implementation. Archived Nagle pcaps and selected E2/E6/E8 socket/counter artifacts remain available. Their hashes protect integrity, not missing-run completeness.

## 9. Analytical model versus observations

| Quantity | Prediction / observation / limit |
|---|---|
| Arrival | 2000/10 = 200 connections/s; assumed 35 ms SYN residence -> mean 7 |
| Accept stall | Backlog 128 / 200 per second = 0.64 s; verify effective limit |
| Finite E4 closes | Expected 3100; archived mean 3097.2 |
| Port budget | Captured 32768-60999 -> 28232 ports; illustrative 470.53/s at 60 s |
| Five-second burst | 400 closes/s x 5 s -> 2000; not steady-state 24000 |
| SYN-loss model | p=0.02, 1 s doubling intervals -> mean extra 20.83 ms under assumptions |
| Detection | Approx. 90 s predicted; archived 92.59 s, only one kernel trial |
| Request occupancy | NOT MEASURED: collect same-window mean W and observed L |

Calculations are executable in experiments/capacity_model.py and explained in docs/model.md. Little's Law uses a mean response time in a matching observation window. The earlier median-based request-occupancy inference is withdrawn; observed same-window occupancy is still required to complete that comparison.

The historical disk benchmark is a Windows microbenchmark. Its service rate is an input assumption, not a measured Linux server capacity. Group commit is a bulk-service system; variable batches and scheduling break simple M/M/1 assumptions. Rates fitted to observed latency must not be represented as independent predictions.

## 10. Security hardening, NAT effects and ethics

All attack-style runs are confined to the isolated Docker lab. The driver checks the server, router, clients and attacker with the preflight guard before execution. The attack endpoint is fixed to 10.10.40.20 on the experimental port; no public or university host is accepted as a target.

The SYN comparison is bounded to 1,000 probes. Automatic RST replies from the attacker are suppressed only for that private endpoint during the run so genuine half-open pressure can be observed. The rule and modified kernel settings are restored during cleanup. Counter evidence must show whether cookies actually activated; merely enabling the setting is not evidence of defense effectiveness.

Slow-client defense is compared with a long pre-login baseline. NAT experiments compare a strict retained per-IP slot policy against post-login release and session throttling. One hundred legitimate NAT clients run during the bounded workload; their failures, latency and saved-answer progress are the outcomes of interest, not only attacker eviction.

The isolated comparisons record legitimate-client outcomes, attack traffic and kernel counters. Their current coverage is 1/215 completed Linux runs; 214 unresolved evidence checks. Original ethics dates and signatures are preserved; no proposal submission record or signature is invented.

## 11. Trade-offs and stakeholder recommendations

| Stakeholder | Recommended compromise |
|---|---|
| Students / NAT labs | Loose pre-login IP cap, post-login session limits; bounded retries |
| Mobile users | Persistent token-based RESUME; documented heartbeat/read-timeout balance |
| Exam cell | Durable ACK, persisted timer, idempotent finalization; accept measured flush cost |
| Network team | Verify per-group aggregate rate; keep connection churn low |
| Security / operations | Resource caps, isolated defense evidence, actual counter monitoring |
| Management / helpdesk | Measured CPU/RSS/FD cost; simple logs and reproducible diagnostics |

Recommend V3 as the controlled deployment candidate, with durable SQLite WAL storage, persistent connections, validated credentials, bounded queues and explicit retry hints. This is conditional on the remaining Linux comparison; no claim is made that it is universally fastest or uses less RSS than V1 on every machine.

Separate concurrency model from flush policy when attributing a result. Do not label a per-save penalty as a threading penalty if the compared servers used different policies. Likewise distinguish p50 from p95; approximately 30 ms in the older E3 table was a median, not the p95. Historical group-commit fairness below 0.9 is a missed goal requiring explanation, not a number to reverse or omit.

## 12. Limitations, provenance and references

Independent packet loss does not model every real cellular outage. Single-host testing shares CPU and virtual-disk effects. Historical captures predate the current code and must not be presented as current-version validation. Only one kernel-keepalive trial and three short-idle trials are currently archived. E1/E3 original raw data and the complete E6/E8 matrix remain missing from the historical archive.

The group attribution is preserved with transparent AI disclosure. The teacher's separate group-written-core requirement still requires the team's direct discussion with the instructor. Generated remediation, including core changes, is logged accurately in AI_USAGE.md; a successful test run does not resolve an authorship constraint.

References: W. Eddy (ed.), RFC 9293, Transmission Control Protocol, August 2022. https://www.rfc-editor.org/rfc/rfc9293.html

W. Eddy, RFC 4987, TCP SYN Flooding Attacks and Common Mitigations, August 2007. https://www.rfc-editor.org/rfc/rfc4987.html

V. Paxson et al., RFC 6298, Computing TCP's Retransmission Timer, June 2011. https://www.rfc-editor.org/rfc/rfc6298.html

Linux kernel documentation, IP Sysctl, accessed 17 December 2026. https://docs.kernel.org/networking/ip-sysctl.html

Project evidence: evidence/manifest.json; evidence/e5_v3_seed1..5.json; evidence/e4_*_real_seed*.json; results/local_verified_retry; docs/model.md. Run metadata includes source digest, settings, context and artifact hashes.

## 13. Reproduction and remaining submission gates

| Gate | Current status |
|---|---|
| Code correctness checks | 434 verified tests; see stored log |
| Local E3 matrix | 20 completed loopback runs |
| Historical integrity | Hash manifest checked; completeness is a separate question |
| New Linux campaign | 1/215 completed Linux runs; 214 unresolved evidence checks |
| Report | Editable source, measured figures and paginated PDF generated |
| Final grade | Instructor assessment; no guaranteed 93/93 claim |

Install the declared development and reproduction extras in an activated environment: python -m pip install -e '.[dev,repro]'. Run python -m ruff check . and python -m pytest -q.

On a host with a working Docker Linux engine, run python -m experiments.suite --only all. This builds/verifies the images and records results/current. The driver refuses stale images, reused run directories, missing required settings and failed child processes. Use a new output root for a new campaign; do not overwrite the earlier evidence.

Run python experiments/validate_evidence.py --root results/current. Its default is the full configuration/seed gate, not a hash-only check. The complete failure list is written to report/generated/coverage.json. Archive-only validation requires --integrity-only and cannot establish experiment completeness.

Generate current tables with experiments/build_report_tables.py --root results/current. Regenerate this report with python -m experiments.build_submission after collecting the remaining runs. Review changed measurements and conclusions before final submission.

Attach the original proposal or its genuine submission record, the full data archive, individual contributions and ethics undertaking. Rehearse the failure/recovery demo and prepare each member to explain both their own component and its interactions.
