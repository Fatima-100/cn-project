# Scalable online-exam server

| Evidence | Status |
|---|---|
| Code verification | 452 tests passed; Ruff passed; actual JUnit retained |
| Selected Docker data | 235/235 selected runs; 47/47 settings with five seeds |
| Recovery | 10/10 corrected trials; 20,000 clients; zero loss, duplicates or timer errors |
| Remaining gates | Measured performance limits, team review, signatures and viva |

Computer Networks - Assignment 3. Section B. Team: Fatima Sajid (SP25-BSE-041); Umme Aiman (SP25-BSE-137); Minahil Amin (SP25-BSE-062). Team contributions and AI-assisted implementation are disclosed in AI_USAGE.md.

Evidence-qualified report updated 18 December 2026. All server, storage, session, deployment and non-E5 driver bytes are unchanged from the previous campaign. E5 uses a corrected retry client and a separate ten-run cohort. Per-run source identities and the byte-comparison proof are retained; previous E5 trials are excluded from new CIs.

Code base: e314ee0b3ca7; uncommitted changes: True. The source digest and per-run records are preserved with the measurements.

Verification status: 235/235 selected runs; 47/47 settings with five seeds. The coverage and integrity gates pass. Recovery passes ten 2,000-client trials. Overload failures and other missed targets remain results; complete coverage does not mean every performance target passed.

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

A regression reproduced event-loop blocking on a session mutex held during another student's persistence. V3 now offloads session and SQLite reads as well as writes. The client also discards failed RESUME/replay streams, preventing late replies from being interpreted as the next RPC response. Both fixes have behavioral regressions.

Actual four-process generator baseline: 5 seeds at 2000 clients, V3 with an in-memory store and small paper; 3559/10000 completed. RPC rate 302.4 +/- 60.3/s. There were 6441 failed clients. This shared generator/server CPU baseline does not establish headroom or isolate the generator from V3 executor overhead.

## 6. Experimental setup and methodology

| Experiment | Completed final runs | Settings with data |
|---|---|---|
| E1_concurrency | 60/60 | 12/12 |
| E2_burst | 60/60 | 12/12 |
| E3_deadline_spike | 20/20 | 4/4 |
| E4_timewait | 10/10 | 2/2 |
| E5_failures | 10/10 | 2/2 |
| E6_heterogeneous | 15/15 | 3/3 |
| E7_security | 35/35 | 7/7 |
| E8_tcp_tuning | 25/25 | 5/5 |

Every run has a configuration, seed, unique database, source digest, environment snapshot and completed-run marker. A measured baseline may have service failures; those are retained. Infrastructure failures and interrupted runs cannot count as completed evidence.

The matrix requests five distinct seeds per configuration. Confidence intervals are computed across run-level quantities using Student's t. Mean run p99 and pooled p99 are different statistics and must be labelled accordingly. One run is not presented with a measured five-run confidence interval.

The server container is limited to 2 CPU and 2 GB in Compose. E1/E5 are documented as same-container generator/server workloads. Mixed-path experiments use separate client containers. Bandwidth applies to the shaped group/interface, not an assumed dedicated 2 Mbps link for every mobile student. Verify actual settings before interpreting results.

The selected matrix contains 225 unchanged non-E5 runs and ten corrected E5 runs. Original V3 seed4 was the first reproduction; the other nine E5 trials use shuffled seed 20261218. The previous E5 cohort, including eight timeouts, is preserved under baseline_recovery. Each setting's CI uses one driver version and five distinct seeds. evidence/recovery_change_scope.json proves the narrow code change.

## 7. Current concurrency and login results (E1-E2)

| E2 setting (n runs) | Failed / attempted | Total login p95 ms |
|---|---|---|
| t10_b128_somax128 (5) | 0/10000 | 2213.0 +/- 2007.4 |
| t10_b128_somax4096 (5) | 0/10000 | 1181.7 +/- 582.8 |
| t10_b1024_somax128 (5) | 0/10000 | 2425.0 +/- 2504.4 |
| t10_b1024_somax4096 (5) | 0/10000 | 1767.5 +/- 3068.8 |
| t10_b4096_somax128 (5) | 0/10000 | 916.0 +/- 549.8 |
| t10_b4096_somax4096 (5) | 0/10000 | 1003.3 +/- 580.1 |
| t60_b128_somax128 (5) | 0/10000 | 58.7 +/- 40.1 |
| t60_b128_somax4096 (5) | 0/10000 | 168.0 +/- 328.6 |
| t60_b1024_somax128 (5) | 0/10000 | 41.0 +/- 11.8 |
| t60_b1024_somax4096 (5) | 0/10000 | 194.8 +/- 310.4 |
| t60_b4096_somax128 (5) | 0/10000 | 50.9 +/- 23.3 |
| t60_b4096_somax4096 (5) | 0/10000 | 45.9 +/- 15.4 |

![deadline_e1.png](generated/figures/deadline_e1.png)

E1 points are means of available final-version runs; absent points are not zeros. Server and generator share the two-CPU, 2-GB container. Full paper parsing and disk work can therefore compete with request generation. E2 measures actual LOGIN RPCs over the campus path; it separates TCP setup from total login completion. The table states the repetition count; single runs cannot establish repeatability.

E1 uses roughly 5-s autosave and heartbeat periods and a 20-s simulated exam; normal autosave is 30 s. Its overall-client failures are not synonymous with lost acknowledged answers. The separate E2 sixty-second arrival test measures the specified login target.

## 8. Current deadline, reuse and recovery results (E3-E5)

| Setting (n) | Correctness / failures | Timing / fairness |
|---|---|---|
| E3 nodelay_on_group (5) | 0 failed | Last ACK 5.06 +/- 0.05 s; Jain 0.699 +/- 0.110 |
| E3 nodelay_on_per_save (5) | 1764 failed | Last ACK 7.09 +/- 1.54 s; Jain 0.826 +/- 0.083 |
| E3 nodelay_off_group (5) | 0 failed | Last ACK 5.23 +/- 0.31 s; Jain 0.643 +/- 0.069 |
| E3 nodelay_off_per_save (5) | 1508 failed | Last ACK 7.00 +/- 1.71 s; Jain 0.808 +/- 0.063 |
| E4 persistent (5) | 0 RPC errors | New TIME_WAIT 100.0 +/- 0.0 |
| E4 short_lived (5) | 0 RPC errors | New TIME_WAIT 3068.2 +/- 42.4 |
| E5 v1_threaded (5) | Lost 0; dup 0; timer 0 | Recovery p95 8.97 +/- 0.47 s |
| E5 v3_async (5) | Lost 0; dup 0; timer 0 | Recovery p95 12.22 +/- 3.83 s |

E3 waits until preparation finishes, then schedules submissions across five seconds. Its setup SAVE latency is not the steady-state SAVE target. The last ACK clock starts at that submission window. Failed clients, late attempts and readiness are retained. A deadline run with all ACKs can still have a late attempt or low latency fairness.

E5 starts its crash timer after every student logs in, drops 5%, and hard-kills and restarts the server on the same database. Per-client acknowledged state, duplicate rows, content and remaining-time observations are checked. Zero measured loss is evidence for the tested workloads, not proof against arbitrary hardware failures.

E4 counts newly observed TIME_WAIT tuples, retaining raw before/after sets. The client is the active closer. Normal wide-port-range reuse tests and controlled port-exhaustion probes must be identified separately.

Earlier E5 evidence includes eight 300-s timeouts. Its client closed usable connections on BUSY, ignored retry hints and reset operation backoff after successful RESUME. The corrected client keeps BUSY connections, honors retry delays, and retains backoff until the original SAVE/SUBMIT is acknowledged. Terminal errors fail explicitly. All ten corrected trials completed 2,000 clients with zero lost/duplicate answers, content mismatches or timer inconsistencies. Original failed trials remain baseline evidence.

E5 still sends 20 answers/client with uniform 0.2-1.0s think time. The think-only offered load can approach 3333 saves/s at 2000 active clients, versus 66.67/s nominal saves. This is not measured throughput. The 300-s experiment deadline, 5-s RPC timeout, 100 dropped clients/trial, crash timing, packet capture and durable ACK rules were unchanged.

## 9. Analytical model and measured comparisons

| Quantity | Prediction / available observation |
|---|---|
| Login arrivals | 2000/10=200/s; 2000/60=33.33/s. Assumed 35-ms SYN residence gives mean 7. |
| Accept stall | 128/200=0.64s at the mean burst rate; compare captured effective limits and drops. |
| Writer service | Independent actual FULL/WAL writer mu=358.0/s; not a full-server throughput measurement. |
| Port budget | Captured range [32768, 60999]; 28232 ports; illustrative 470.53/s at 60 s/no reuse. |
| TIME_WAIT | 100*(30+1)=3100 short-lived closes; current new tuples 3068.2 +/- 42.4 |
| Keepalive | 60+10*3~90s; observed 92.36 +/- 0.33 s |
| E1 V3 n2000 occupancy | Predicted L 687.843 +/- 163.886; integrated L 830.172 +/- 273.139 |
| E3 group occupancy | Predicted L 1219.262 +/- 170.173; integrated L 1219.258 +/- 170.173 |
| fin_timeout experiment | tcp_fin_timeout=5: 150/150 TIME_WAIT sockets retained at 11 s over 5 isolated trials; this is FIN-WAIT-2 tuning. |
| 128-port probe: persistent | 5 fresh namespaces; EADDRNOTAVAIL total=0. Normal lab port range differs. |
| 128-port probe: short_lived | 5 fresh namespaces; EADDRNOTAVAIL total=14860. Normal lab port range differs. |

Little's Law uses mean dispatch latency and independently integrated request gauges from the same complete observation window. It checks finite-workload conservation; it does not independently validate a stationary M/M/1 model. A single mean or p99 cannot establish a stable queue. Per-run calculations and input sources are retained.

The service input is five actual AnswerStore calibrations from the byte-identical FULL/WAL store. Disk-only M/M/1 omits session writes, network, CPU and batching waits. Group commit is bulk service. These simplifications explain model limitations rather than fitting the service rate to the measured latency.

Five isolated active-SYN probes captured the early retries. Kernel linear retries=4; tcp_syn_retries=6. At independent SYN loss p=0.02, the model gives mean extra 20.408 ms. Later intervals follow the documented kernel schedule, not a claim that the full timeout was captured. Active SYN and passive SYN-ACK schedules differ.

The overloaded E1 occupancy comparison can disagree substantially: integrated gauges include time spent by dispatches that end in cancellation or connection errors, while the latency histogram records completed dispatches. Those populations need not match. Treat that row as a limitation of the measurement, not a successful Little's Law validation.

## 10. Security defenses, NAT effects and ethics

| E7 setting (n) | Legitimate failures / attempted | SAVE p95 ms |
|---|---|---|
| baseline (5) | 0/500 | 1017.2 +/- 337.6 |
| syn_cookies_off (5) | 500/500 | NO SUCCESSFUL SAVEs |
| syn_cookies_on (5) | 0/500 | 879.0 +/- 252.4 |
| slow_unprotected (5) | 0/500 | 994.2 +/- 370.3 |
| slow_protected (5) | 0/500 | 869.5 +/- 260.9 |
| nat_strict (5) | 405/500 | 243.1 +/- 54.0 |
| nat_layered (5) | 0/500 | 977.6 +/- 240.8 |

Every security run passes the isolation guard on server, router, clients and attacker. There is no default route. The fixed private target is 10.10.40.20:9010. SYN work is bounded at 1000 probes; application abuse at 2000 messages. Temporary RST filtering and kernel settings are cleaned up. The original signed undertaking is preserved.

Available cookie counter deltas: off=0, on=3329. Enabling a flag does not establish activation; inspect the corresponding counter and pcap. Missing trials are not zero-impact observations.

The NAT comparison retains a strict IP slot versus releasing it after login and applying session limits. The batched bot sends 20 messages/100ms, enough to exercise the 100/s experimental session bucket. Judge legitimate-client failures and latency alongside BUSY/eviction counts; attack rejection alone is insufficient.

Observed defense activation: slow_unprotected: 0/1000 idle sockets evicted; slow_protected: 1000/1000 idle sockets evicted; layered NAT bot: 10000 requests, 4984 BUSY replies.

## 11. Mixed paths, TCP behavior and buffers (E6-E8)

| Path / setting (n) | Failures | Latency or detection; fairness |
|---|---|---|
| E6 campus (5) | 0 | SAVE p99 1320.9 +/- 1667.5 ms; Jain 0.995 +/- 0.003 |
| E6 broadband (5) | 0 | SAVE p99 1347.2 +/- 1660.6 ms; Jain 0.995 +/- 0.003 |
| E6 mobile (5) | 0 | SAVE p99 1566.3 +/- 1566.5 ms; Jain 0.995 +/- 0.002 |
| dead_peer_idle5 (5) | n/a | 5.44 +/- 0.14 s |
| dead_peer_keepalive90 (5) | n/a | 92.36 +/- 0.33 s |
| E8 default_fast (5) | 0 | Download 76.6 +/- 25.2 ms; Jain 0.880 +/- 0.065 |
| E8 small_fast (5) | 0 | Download 93.7 +/- 14.6 ms; Jain 0.959 +/- 0.029 |
| E8 default_slow (5) | 0 | Download 1279.5 +/- 90.4 ms; Jain 0.999 +/- 0.001 |
| E8 small_slow (5) | 0 | Download 1252.9 +/- 92.1 ms; Jain 1.000 +/- 0.000 |
| E8 mobile_default_fast (5) | 0 | Download 19111.9 +/- 666.7 ms; Jain 0.968 +/- 0.019 |

E6 uses real campus/broadband/mobile containers with a 50/30/20 split. 2000 clients arrive over 60 s and each sends five saves over 20 s. This accelerated rolling workload is not 2000 continuously active clients. Within-path fairness uses acknowledged saves per actual elapsed time; failed clients' delivered progress remains included.

E8 controls receive buffers independently of reader pacing, with 20 downloads per run. Buffers are set before connect; incomplete chunks fail; diagnostics follow the timed transfer. Saved ss-tim samples contain cwnd, RTO and skmem. Available mobile RetransSegs delta=973. Default-algorithm observations do not constitute a comparison of algorithms.

Captured small/slow zero-window advertisements=264; sender buffer limits=87040-374272 (15 distinct) bytes. Saved mobile samples: algorithm=['cubic'], cwnd=1-23 segments, RTO=256-2440 ms. A paper smaller than the sender buffer can be queued without blocking the application even while the receive window limits wire transmission.

## 12. Stakeholder trade-offs and recommendation

| Stakeholder | Recommended compromise / evidence boundary |
|---|---|
| Students / NAT labs | Persistent sessions, per-session limits and bounded jittered retries; judge E7 legitimate failures. |
| Exam cell | Keep durable ACK and authoritative timer; use the measured group-commit deadline/recovery observations. |
| Security | Cookie/slow-client defenses plus session throttling; verify actual activation and NAT harm. |
| Network team | Avoid handshake churn; group bandwidth is shared. Interpret E6/E8 loss and slow-reader evidence. |
| Management | Treat V3 as a candidate, not a validated 2000-client deployment. E1 shares CPU with the generator. |
| Helpdesk | Preserve run/session IDs, explicit BUSY hints, reconnect and timer logs; explain retry limits. |

Current V3 n2000 failed clients: 7949/10000. Login p95 4726.4 +/- 187.9 ms. Missed targets remain results. Use the highest measured satisfactory scale as a qualification limit and collect five-seed evidence before promising larger deployments.

V2 pins 64 workers to persistent sessions, so kernel-connect success can precede a long application-login wait. V1 spends a thread per connection. V3 avoids that thread-per-client cost but still competes for CPU, disk and executor capacity. The measured hardware constraint and observed missed targets limit the recommendation.

Keep durability when optimizing latency. Corrected recovery passes five distinct seeds per server; this does not make every throughput target pass. Further improvement should address shared generator/server resource contention and the reported latency limits.

## 13. Limitations, provenance and references

235/235 selected runs; 47/47 settings with five seeds. The corrected E5 driver has its own source identity; application bytes and all other drivers match the previous tested snapshot. The scope proof records every unchanged file hash. Older E5 results are not pooled into corrected CIs. Single-host Docker shares CPU and storage; E1/E5 co-locate generator/server. Independent loss is not a complete cellular outage model. Full coverage does not eliminate measured failures.

The group attribution is preserved with transparent AI disclosure. The teacher's separate group-written-core requirement still requires the team's direct discussion with the instructor. Generated remediation, including core changes, is logged accurately in AI_USAGE.md; a successful test run does not resolve an authorship constraint.

References: W. Eddy (ed.), RFC 9293, Transmission Control Protocol, August 2022. https://www.rfc-editor.org/rfc/rfc9293.html

W. Eddy, RFC 4987, TCP SYN Flooding Attacks and Common Mitigations, August 2007. https://www.rfc-editor.org/rfc/rfc4987.html

V. Paxson et al., RFC 6298, Computing TCP's Retransmission Timer, June 2011. https://www.rfc-editor.org/rfc/rfc6298.html

Linux kernel documentation, IP Sysctl, accessed 17 December 2026. https://docs.kernel.org/networking/ip-sysctl.html

Selected snapshot: results/submission_recovery_fixed_20261218_021925; baseline_recovery retains earlier E5 trials. Every completed run retains settings, source identity and artifact hashes. evidence/recovery_change_scope.json records compatibility; evidence/submission_manifest.json inventories delivered files.

## 14. Reproduction and submission gates

| Gate | Current status |
|---|---|
| Code correctness checks | 452 verified tests; see stored log |
| Local E3 matrix | 20 completed loopback runs |
| Historical integrity | Hash manifest checked; completeness is a separate question |
| New Linux campaign | 235/235 selected runs; 47/47 settings with five seeds |
| Report | Editable source, measured figures and paginated PDF generated |
| Final grade | Instructor assessment; no guaranteed 93/93 claim |

Install the declared development and reproduction extras in an activated environment: python -m pip install -e '.[dev,repro]'. Run python -m ruff check . and python -m pytest -q.

On a host with a working Docker Linux engine, run python -m experiments.suite --only all. This builds/verifies the images and records results/current. The driver refuses stale images, reused run directories, missing required settings and failed child processes. Use a new output root for a new campaign; do not overwrite the earlier evidence.

Run python experiments/validate_evidence.py --root results/current. Its default is the full configuration/seed gate, not a hash-only check. The complete failure list is written to report/generated/coverage.json. Archive-only validation requires --integrity-only and cannot establish experiment completeness.

Rebuild this report using model_inputs/build_recovery_report.py --snapshot-root results/submission_recovery_fixed_20261218_021925. Run experiments/validate_evidence.py --root on that snapshot; its full-coverage and artifact checks must pass. Reproduced experiments should use a fresh output root.

Attach the original proposal or its genuine submission record, the full data archive, individual contributions and ethics undertaking. Rehearse the failure/recovery demo and prepare each member to explain both their own component and its interactions.
