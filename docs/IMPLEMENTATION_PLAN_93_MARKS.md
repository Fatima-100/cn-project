# Implementation and evidence plan: targeting 93/93 coursework marks

Prepared for Fatima Sajid, Umm-e-Aimen and Manahil Amin.

Baseline reviewed: commit `c57361d`, 17 December 2026. Requirements source: the teacher's `Statement.pdf`, especially sections 2-5 and rubric C1-C9. The last independently run baseline checks were **422 tests passed** and **ruff passed**. Those checks establish the tested behavior, not the validity of every experimental claim.

## What this file provides

This is a file-level implementation specification, acceptance checklist and submission plan. It does not claim the work below is already implemented. New files suggested below are explicitly marked **new**. Existing files must be edited and verified by the team.

**93 marks** is the combined maximum for C1-C9. The remaining **7 marks** are C10: demo, viva and teamwork. No implementation file can guarantee a teacher's score. Full-mark consideration requires working code, sound experiments, genuine evidence, clear analysis and compliance with the teacher's authorship rules.

Do not invent results to fill a table. If a goal is missed, report the actual result, investigate it and justify the trade-off. The specification allows documented, justified target adjustments.

## 1. Definition of finished

The work is finished only when all these conditions hold:

- [ ] F1-F10 have an explicit implementation location and verification result.
- [ ] Both V1 and V3 pass correctness and recovery checks. Optional V2 behavior is compared because this project includes it.
- [ ] Every claimed experiment configuration has at least five completed, distinct-seed runs, or an explicitly disclosed and justified exception.
- [ ] Experiment seeds do not accidentally reuse submitted sessions or another configuration's database.
- [ ] Each network group actually travels through its intended emulated path; labels alone are not accepted as proof.
- [ ] Reported figures and tables are generated from identified raw inputs.
- [ ] All eight transport items have the team's captured counter, socket output or packet evidence, plus an explanation.
- [ ] The analytical model uses appropriate measured quantities and compares predictions against actual measurements.
- [ ] A fresh-clone reproduction succeeds using the documented commands and execution context.
- [ ] The 12-15-page final report, proposal submission record, experiment archive, contribution statements and signed ethics undertaking are available.
- [ ] AI and third-party declarations accurately describe the actual contributions. The group-written-core requirement is resolved with the teacher; wording changes alone do not resolve it.

## 2. Rubric-to-deliverable map

| Criterion | Maximum | Implementation and evidence required for excellent consideration |
|---|---:|---|
| C1 Problem/stakeholder analysis | 8 | Complete stakeholder matrix, numeric requirements, prioritized conflicts and justified decisions |
| C2 System/protocol design | 12 | F1-F10 design, architecture, message sequence/state diagrams and explicit failure semantics |
| C3 Implementation/correctness | 18 | Working concurrency models; framing, idempotency, recovery and timer correctness; meaningful tests |
| C4 Methodology/results | 14 | Realistic generator, controlled settings, E1-E8, five repetitions/configuration, confidence intervals, reproducibility |
| C5 Transport analysis/tuning | 12 | Captured evidence and correct interpretation for all eight transport mechanisms |
| C6 Capacity model | 8 | Correct queue, Little's Law, TIME_WAIT, SYN-loss and detection calculations compared with measurements |
| C7 Security/ethics | 6 | Evaluated SYN/slow-client/NAT defenses, legitimate-client impact, verified isolation and signed undertaking |
| C8 Trade-offs/recommendation | 8 | Quantified latency, durability, fairness, security, cost and stakeholder-specific recommendations |
| C9 Report/communication | 7 | Clear 12-15-page report, readable plots/diagrams, consistent statistics, full references and declarations |
| **Total C1-C9** | **93** | **All rows need evidence; passing unit tests alone does not establish this total.** |

## 3. Implementation order

1. Resolve authorship/declaration questions and finalize the target/requirement matrix.
2. Repair independent experiment execution, E2 metrics and E6 path placement.
3. Finish shutdown, durable-state handling, request limits and observability.
4. Strengthen client correctness and bounded recovery behavior.
5. Complete processing and evidence validation.
6. Run small functional rehearsals, then the required full experiment matrix.
7. Generate model comparisons, figures and report tables from those runs.
8. Perform a fresh-clone reproduction and submission audit.

Suggested ownership: Member A leads orchestration/networking/E2/E7; Member B leads protocol/store/session/recovery/E3/E5; Member C leads generator/metrics/processing/E1/E6/E8/model. Cross-review each task. Record actual contributions rather than assigning credit solely from this suggested split.

## 4. P0: make experiment repetitions independent

### Existing files

- `run_all.sh`
- `experiments/e3_deadline_spike.py`
- `experiments/e1_concurrency.py`
- `experiments/e5_failures.py`
- `labnet/docker-compose.yml`

### Why this must be first

The current E3 client uses the same `S0001...` identities on every seed. The runner targets the existing lab server without resetting its database. A reproduced two-client run completed 2/2 on seed 1 and 0/2 on seed 2 because SAVE returned `ALREADY_SUBMITTED`.

### Required implementation

Add a run identity containing experiment, configuration and seed. Each independent experiment run must have its own answer database AND session database. Keep the same databases only across the intentional crash/restart inside one E5 run.

Use an orchestrator with this lifecycle:

```text
validate configuration and required tools
create output directory; refuse accidental overwrite
record git SHA, config hash, run ID and environment
start a fresh server with run-specific databases and verified settings
wait for readiness with a deadline
verify profiles and capture before-counters
start evidence capture and all planned clients
await every client process and retain every exit status
capture after-counters; stop capture
stop server and preserve databases/checks needed for correctness
write run status and configuration actually applied
mark the run complete only after all required artifacts are written
```

Separate an infrastructure execution error from a measured service failure. A deliberately overloaded baseline can complete as an experiment while containing failed requests; retain those failures in its results. Missing server/profile/capture data must make the run invalid rather than silently successful.

For E3, the existing `--inproc --sweep` path creates fresh temporary server instances for the four NODELAY/flush combinations. It can be used for a local functional rehearsal:

```bash
python experiments/e3_deadline_spike.py --inproc --sweep --seed 1 --n-clients 20 --out results/rehearsal
```

That is a rehearsal, not the final heterogeneous Linux-lab experiment. Final runs must preserve the controlled hardware and network context. Do not run a host-only loopback test and label it a Docker mobile-path experiment.

### Acceptance checks

- [ ] Run the same two-client E3 scenario for seeds 1 and 2 against independent server instances: both complete 2/2.
- [ ] Run the same IDs twice against one submitted database: the second SAVE is rejected, proving protection was not weakened just to make the experiment pass.
- [ ] Every result records its unique DB/run identity and actual server settings.
- [ ] E5 restarts on the original databases inside a run, but the next seed uses fresh databases.
- [ ] Interrupting a run leaves an explicit incomplete/failed marker; it cannot enter aggregation as a completed seed.

## 5. P0: finish E2 login measurement and backlog experiments

### Existing files

- `experiments/e2_burst.py`
- `experiments/configs/e2_burst_10s.yaml`
- `experiments/configs/e2_burst_60s.yaml`
- `run_all.sh`

### Required implementation

1. Keep separate fields for TCP setup time, LOGIN RPC time and total start-to-login-completion time.
2. Aggregate each separately. Current `summarize_results()` only computes percentiles from `connect_ms`, despite recording `login_ms`.
3. Add failed-login reasons, BUSY responses, retry counts and final failure rate after a documented bounded retry policy.
4. Keep attempted-client denominators. Do not hide failures by presenting only successful-client latency.
5. Close the socket in `finally`, including timeout and malformed-response paths.
6. Use real synthetic credentials when authentication is enabled. Otherwise explicitly record authentication disabled as an experimental condition.
7. Have orchestration apply actual listener backlog and `somaxconn`; `--backlog` metadata does not change the running listener.
8. Verify the effective settings with socket/kernel output before the run. Retain both requested and effective values.
9. Measure SYN retransmissions using packet/counter evidence. Latency buckets are hypotheses about retransmission timing, not packet counts.

Recommended output structure:

```json
{
  "attempted": 2000,
  "login_ok": "MEASURED_INTEGER",
  "failed_after_retries": "MEASURED_INTEGER",
  "connect_ms": {"mean": "MEASURED", "p95": "MEASURED", "p99": "MEASURED"},
  "login_rpc_ms": {"mean": "MEASURED", "p95": "MEASURED", "p99": "MEASURED"},
  "login_completion_ms": {"mean": "MEASURED", "p95": "MEASURED", "p99": "MEASURED"},
  "server_settings": {"backlog_requested": 1024, "backlog_effective": "MEASURED", "somaxconn": "MEASURED"}
}
```

These strings are schema placeholders, not result values. Real artifacts must contain numeric measurements.

### Acceptance checks

- [ ] A synthetic sample with 2 ms connect and 2,500 ms LOGIN produces separate summaries containing both values.
- [ ] BUSY followed by successful retry is a recovered login; terminal rejection remains a failure.
- [ ] Both arrival windows use the planned 2,000 clients, or a disclosed target adjustment.
- [ ] A backlog/somaxconn change is verified on the server, not merely written into YAML.
- [ ] Capture counter deltas and interpret zero overflow honestly. If no configuration overflows, state that the tested load did not expose a backlog limit.

## 6. P0: make E6 genuinely heterogeneous

### Existing files

- `run_all.sh`
- `experiments/e6_heterogeneous.py`
- `labnet/docker-compose.yml`
- `labnet/apply_profile.sh`
- `labnet/verify_profile.sh`

### Required implementation

Launch campus, broadband and mobile clients from their respective containers. Running three processes from the same host with different `--group` labels does not create different paths.

Use a common run ID and coordinated start barrier. At 2,000 clients the suggested mix is 1,000 campus, 600 broadband and 400 mobile; split campus across its client containers. Verify that all groups overlap in time.

Apply and verify each profile at its actual interface. Document whether bandwidth is per student, per client container or shared by a group. Document exactly where rate, loss and delay act in each direction. Client egress shaping alone must not be described as symmetric shaping of paper-download traffic.

With the existing CLI, a small path-placement rehearsal can launch commands from the host such as:

```bash
docker exec exam_client_lab_1 python3 experiments/e6_heterogeneous.py --host 10.10.40.10 --group campus --clients 20 --seed 1 --out results/rehearsal_e6/campus/1 &
PID_C=$!
docker exec exam_client_hostel python3 experiments/e6_heterogeneous.py --host 10.10.40.10 --group broadband --clients 20 --seed 1 --out results/rehearsal_e6/broadband/1 &
PID_B=$!
docker exec exam_client_mobile python3 experiments/e6_heterogeneous.py --host 10.10.40.10 --group mobile --clients 20 --seed 1 --out results/rehearsal_e6/mobile/1 &
PID_M=$!
status=0
for pid in "$PID_C" "$PID_B" "$PID_M"; do
    if wait "$pid"; then :; else status=1; fi
done
exit "$status"
```

The lab and verified profiles must already be active. A production orchestrator also needs cleanup traps, bounded waits, a shared start barrier and credentials compatible with its authentication setting. Check every child's status; a single combined `wait` can conceal an earlier child's failure.

In `measure_group()`, validate LOGIN, each SAVE ACK and HEARTBEAT reply. Currently any returned SAVE message contributes latency, including ERR/BUSY. Retain error counts and per-client records instead of silently swallowing exceptions.

### Acceptance checks

- [ ] Server-side addresses/captures demonstrate the NAT route and distinct broadband/mobile paths.
- [ ] Profile verification includes qdisc configuration and observed delay/rate/loss behavior.
- [ ] A forced SAVE rejection is counted as a failed request, never a successful SAVE latency.
- [ ] All groups run together for each seed and produce per-client/per-group latency and goodput.
- [ ] Fairness uses a stated quantity and comparable populations; report within-group and cross-group interpretations separately.

## 7. P1: finish persistence, cancellation and shutdown semantics

### Existing files

- `store.py`
- `server_async.py`
- `server_threaded.py`
- `session.py`
- `metrics.py`

### A. Cancellation-safe Future delivery

The existing cancellation check fixes the common regression, but a Future can still be cancelled between `cancelled()` and `set_result()`/`set_exception()`. Isolate completion delivery from the writer's ability to process later batches.

An implementation pattern to adapt and review:

```python
from concurrent.futures import InvalidStateError

def complete_future(future, error=None):
    try:
        if error is None:
            future.set_result(None)
        else:
            future.set_exception(error)
    except InvalidStateError:
        if not future.cancelled():
            raise  # unexpected double completion must remain visible
```

Use the same policy in successful batches, per-item failures and transaction failures. Decide explicitly whether accepted writes continue after their response waiter is cancelled. Never send ACK before durable commit. A handler's cancellation must not terminate the sole database writer.

### B. Graceful shutdown

1. Stop accepting new connections and requests.
2. Track accepted in-flight operations and drain them within a documented deadline.
3. Close remaining handlers after the drain; report forced cancellations separately.
4. Drain/close the answer store and close the session database.
5. Call `metrics.stop()` explicitly. The current generic `close()` loop does not invoke that method.
6. Retain cleanup errors in logs rather than silently suppressing every exception.

### C. Atomic submission boundary and persistence errors

Enforce the submitted-state guard inside the writer transaction, not only as a pre-check in a connection handler. Concurrent SAVE/SUBMIT activity, including a replaced connection with an in-flight operation, must have a defined order. SAVE after the durable submission boundary must be rejected.

In SessionManager, do not leave a new token or state published in memory after its persistence operation fails. Commit successfully before publishing the new mapping/state, or roll back both consistently. Keep the submission table as a clear durable authority and reconcile redundant session state on restart.

### D. Protocol/state consistency

Document and implement the actual NEW/ACTIVE/SUBMITTED transitions. The current diagram says GET_PAPER/SAVE/HEARTBEAT activates NEW, but session activation currently occurs in resume(). Either implement the intended transition or correct the design and diagram.

Validate integer sequences without accepting booleans or truncating floating-point values. Reject unsupported question-ID types rather than coercing arbitrary objects to strings. Define sequence bounds compatible with storage. Apply the same rules in V1 and V3.

### Acceptance checks

- [ ] Cancellation deliberately interleaved with Future completion does not kill the writer.
- [ ] A later batch commits after a cancelled or invalid request.
- [ ] Graceful stop with pending saves finishes or explicitly reports undrained work within its deadline.
- [ ] Final metrics summary is flushed exactly once on normal shutdown.
- [ ] Concurrent SAVE/SUBMIT cannot modify answers after finalization.
- [ ] Simulated session-persistence failure cannot produce a usable non-durable token on the next LOGIN.
- [ ] Duplicate SAVE/SUBMIT, lost ACK, restart and timer checks still pass.

## 8. P1: explicit overload bounds and usable metrics

### Existing files

- `limits.py`, `store.py`, `server_async.py`, `metrics.py`
- `loadgen/launcher.py`
- `labnet/docker-compose.yml`, `labnet/capture.sh`
- `pyproject.toml`

Add explicit, configurable queue/in-flight capacity and document what counts against each bound. Existing connection caps provide a useful bound on live handlers; make the persistence/admission relationship explicit and observable rather than claiming the server has no bounds.

Use a bounded queue or explicit admission budget before enqueueing work. A full queue must not block the asyncio loop. Define BUSY/backoff behavior, reserve headroom for final submissions/resume where feasible, and state what happens at the hard cap. Do not promise unlimited admission for SUBMIT/RESUME while also claiming finite resources.

Export at least:

- Connections accepted/current/rejected, login rejection reasons and stale-session replacements.
- Accepted, completed, failed and timed-out requests by type.
- Mean/p50/p95/p99/max latency by request type, including steady-state SAVE.
- Store queue depth, in-flight count, batch size, commit latency and rejected work.
- CPU, RSS, file descriptors, threads, TIME_WAIT and relevant TCP counter deltas.

Enable per-run server output using a unique METRICS_DIR in the orchestrated server environment. Forward worker request metrics or merge worker artifacts; the parent currently cannot reconstruct real-time worker activity from final client counts alone.

Bound interval buffers when no sampler is running. Export runs without output must not accumulate an unlimited `_interval_hist`. Declare plotting/resource dependencies, such as matplotlib and psutil, in an appropriate reproducibility extra instead of silently omitting required figures/resource data.

### Acceptance checks

- [ ] Load above the configured queue budget yields bounded queue depth and defined rejection/retry behavior.
- [ ] An overloaded server still provides observable, predictable progress to admitted legitimate clients.
- [ ] A 2,000-client run has server CPU/RSS/FD/queue and SAVE p99 evidence.
- [ ] Metrics-disabled long-running traffic has bounded histogram storage.
- [ ] Fresh installation includes the dependencies needed for the promised plots and measurements.

## 9. P1: strengthen generator and recovery correctness

### Existing files

- `loadgen/client.py`, `loadgen/launcher.py`
- `experiments/e5_failures.py`, `experiments/e8_tcp_tuning.py`
- `docs/loadmodel.md`

Track pending saves individually, using question ID and sequence. Do not assume a high acknowledged sequence means every lower sequence was saved. On RESUME, compare the authoritative held state against the latest intended answer for each question. Treat an older save superseded by a newer answer to the same question differently from an unsaved answer to another question.

Validate ACK type AND sequence during normal requests and replay. Separate recovered transport errors from unresolved terminal failures. Verify the final expected answer state, not just the presence of final SUBMIT ACK. For E5, compare answer contents/hashes as well as qid/sequence to detect corruption; retaining one row per key does not alone prove correct answer contents.

Add total retry/run deadlines to failure experiments. A permanently rejecting or unavailable server must not hang a run forever. Close failed connection attempts reliably.

Make paper download completion explicit. E8 must reject early EOF, wrong chunk totals, missing/duplicate chunks and inconsistent data; currently a truncated download can return a numeric duration. Avoid an endless LOGIN read loop after EOF or an ERR reply.

Either implement think_mean_s as actual answer-edit behavior separate from auto-save or remove the claim that the generator uses it. Document arrival process, message sizes, heartbeat, auto-save jitter, drop model, slow-reader behavior and deadline synchronization.

### Acceptance checks

- [ ] Lost SAVE ACK followed by RESUME/replay preserves the correct answer exactly once.
- [ ] Earlier unsaved Q1 is not skipped merely because a later Q2 save succeeded.
- [ ] Recovered transient errors can end successfully; unresolved SAVE errors cannot.
- [ ] A partial paper download cannot count as a successful complete exam client.
- [ ] Permanent failure terminates within the configured run deadline.
- [ ] The null-server generator validation is repeated at representative concurrency and message volume, with client CPU/RSS/event-loop delay evidence. A 500-client ACK-only test does not by itself prove every 2,000-client paper-download workload is generator-unlimited.

## 10. Required final experiment matrix

Use five distinct seeds per configuration. Suggested parameters below are a concrete starting matrix, not a claim that every optional combination is mandatory. Control other variables when attributing a difference to one setting.

| Experiment | Configurations to execute | Required evidence and interpretation |
|---|---|---|
| E1 | V1/V3 at 100, 500, 1,000, 2,000 clients; characterize V2's persistent-worker limit | Latency, throughput, CPU/RSS/FD/thread scaling, failure/degradation point; state if no failure point was reached |
| E2 | 2,000 logins over 10/60 s; backlog 128/1024/4096; at least two feasible somaxconn settings | Actual/effective queue settings, LOGIN and handshake distributions, retry failures, SYN traces and overflow/drop deltas |
| E3 | 2,000 SUBMITs within 5 s; NODELAY on/off x per-save/group commit | Fresh server/DB per seed/config, p50/p95/p99/max and last completion time, fairness, failures, commit costs and packet evidence |
| E4 | Persistent/per-request at a documented high rate; document active closer | TIME_WAIT on both sides, handshake/RPC latency, failure rate, actual ephemeral range, fin_timeout observation |
| E5 | V1/V3, 5% disconnects plus hard crash/restart | Current 200-client five-seed results are retained; target claimed scale or justify adjustment; verify ACKed state/content, duplicates, timer, recovery distribution |
| E6 | Simultaneous campus/broadband/mobile at a stated 50/30/20 mix | Separate container paths, overlapping run times, per-client/group goodput/latency/failures/fairness; five trials for each claimed dead-peer setting |
| E7 | Baseline and SYN-cookie off/on; slow-client defense comparison; strict per-IP/layered NAT-aware comparison | Isolation proof for every attack run; concurrent legitimate workload; settings, attack counts, legitimate latency/failures, defense benefits and NAT side effects |
| E8 | Controlled default/small receive buffers and normal/slow reader; mobile-loss condition; NODELAY comparisons may reuse valid E3 evidence | Actual buffer values, complete verified paper download, advertised-window/queue/cwnd/retransmission/RTO evidence, fixed-concurrency fairness; compare another congestion algorithm only if chosen |

Do not vary buffer size and reader speed simultaneously and claim the change is solely caused by the buffer. Use a small factorial comparison or hold one constant.

For E7, keep attack execution strictly inside the existing isolated lab and retain the preflight checks. Do not bypass the isolation guard to make orchestration easier. Build/download dependencies before isolated execution as needed. No external or university host is a test target.

For dead-peer experiments, deliberately separate application timeout from kernel keepalive: the shorter mechanism otherwise masks the longer one. Record heartbeat cadence, read timeout, keepalive values and TCP_USER_TIMEOUT. Distinguish an idle read timeout from proof that a heartbeat exchange actually ran.

## 11. P1: processing, statistics and evidence packaging

### Existing files

- `experiments/process.py`
- `experiments/summarize_b.py`
- `run_all.sh`
- `.gitignore`

### Suggested new files

- **new** `experiments/validate_evidence.py`
- **new** `experiments/build_report_tables.py`
- **new** `evidence/manifest.json`

Unify a common summary schema, or write explicit adapters for the E3/E5 results.json outputs. The runner currently does not process E3/E5 through its generic processing loop. Do not silently skip those experiments or mix an old Markdown table with a new configuration's raw data.

The evidence validator must check:

1. Expected experiments/configurations exist.
2. Every required configuration has five distinct completed seeds.
3. Manifest paths exist and match their recorded hashes.
4. Required per-client data, snapshots and mechanism-specific captures are present.
5. Git SHA/configuration identity is retained; results from different code versions are not silently pooled.
6. A run is not duplicated under different seed labels.
7. Correctness fields and denominators are present; failures are retained.
8. Metric names and units match their definitions.

Example manifest entry to implement:

```json
{
  "run_id": "E3_nodelay_on_group_seed1",
  "git_sha": "ACTUAL_FULL_COMMIT_SHA",
  "experiment": "E3",
  "config": "nodelay_on_group",
  "seed": 1,
  "status": "complete",
  "client_count": 2000,
  "config_path": "results/E3_deadline_spike/nodelay_on_group/1/config.yaml",
  "summary_path": "results/E3_deadline_spike/nodelay_on_group/1/summary.json",
  "artifacts": [
    {"path": "ACTUAL_RAW_PATH", "sha256": "ACTUAL_HASH"}
  ]
}
```

Use Student's t confidence intervals across per-run values, with n and degrees of freedom shown. Do not label a one-run point estimate as a measured 95% confidence interval. Distinguish mean of per-run p99 from pooled p99. Preserve raw values and justify any exclusions. Separate between-seed uncertainty from within-run latency distributions.

Write a machine-readable target table for login p95, failure rate after retries, SAVE p99, all-submit completion, correctness and fairness. For fairness, state the exact quantity and population; the current group-commit Jain result below 0.9 needs explanation, not concealment.

Large data can remain outside Git in a submitted archive. Keep a manifest/checksums and a clear archive location in the README. Do not depend on a developer's untracked local results directory being available to the evaluator.

### Acceptance checks

- [ ] Deleting one required seed causes validation to fail with the exact missing configuration/seed.
- [ ] Duplicating one run under a second seed is detected from identity/input evidence where applicable.
- [ ] E3/E5 enter generated aggregate tables without manual copying.
- [ ] Changing a source result changes the generated table and makes a stale report table detectable.
- [ ] A complete archive can be unpacked and processed without rerunning the experiment.

## 12. P1: correct the analytical model

### Existing files

- `docs/model.md`
- `report/final_report.md`

Implement a small calculation script or notebook whose inputs are the measured summaries and actual environment settings. Compare predictions against measurements with units and assumptions.

| Model | Required correction/comparison |
|---|---|
| Arrival/queue sizing | Use N/T and measured/assumed time in each queue; distinguish SYN queue from accept queue; compare with actual effective limits and observed occupancy/drops |
| Little's Law | Use mean W, not median. For transient deadline bursts use an appropriate measurement window/finite-workload analysis; do not assume stationary overload has a finite steady-state L |
| Server capacity | Distinguish independently measured service rate from a rate fitted to the outcome. State batching and scheduling assumptions and compare the curve across load sizes |
| TIME_WAIT/ports | Use the actual ephemeral-port range, active closer, connection rate and observed lifetime. A 5-second burst is not automatically a steady 60-second workload |
| SYN loss | Use the observed retransmission schedule and packet evidence; distinguish a prediction from a latency-bucket inference |
| Dead-peer detection | Compare actual settings and observation cadence with measured detection time. Reconcile older text saying kernel keepalive was not measured |

Instrument queue/in-flight depth so predicted L can be compared against actual request occupancy, not only thread counts. Report disagreement honestly and propose tested causes. Do not say an 800 ms delay was caused by a specific fsync path without an isolation experiment.

### Acceptance checks

- [ ] Every model has formula, inputs, units, assumptions, predicted value, measured value and explanation of difference.
- [ ] No median is substituted for a mean in a mean-response formula.
- [ ] Measured default settings agree with the settings used in the calculations.
- [ ] Plots distinguish predicted curves, measurements and fitted curves.

## 13. P2: complete stakeholder/design/report deliverables

### C1: stakeholder matrix

Include students, invigilators/exam cell, IT security, network administrators, university management and helpdesk. For each, state numeric/observable needs, conflicts, priority and chosen compromise. Include campus uplink/fair sharing and helpdesk troubleshooting, not just server throughput.

### C2: design completeness

Create an F1-F10 traceability table containing requirement, responsible file/function, behavior, test and experiment. Include:

- Framing and malformed-message behavior, partial reads/writes and size limits.
- ACK sequence/time semantics and authoritative deadline behavior.
- Lost ACK, idempotency, RESUME state and submission finalization.
- Bounded admission, backpressure, priority and retry policy.
- Actual state transitions and shutdown/error lifecycle.

Add one message-sequence diagram showing LOGIN, SAVE, lost ACK, disconnect, RESUME, retry and final SUBMIT. Keep architecture and state diagrams consistent with the code. Ensure Mermaid diagrams render in the submitted report format.

### C8: evidence-based recommendation

Separate concurrency model, persistence policy and connection reuse as different experimental factors. Do not attribute a per-save penalty to threading if V1 and V3 used different flush modes.

Report p50 as p50 and p95 as p95. The current recommendation table calls approximately 30 ms a p95 even though the authoritative E3 table identifies approximately 30 ms as p50.

Explain the measured fairness/latency trade-off, why a selected configuration is acceptable despite any missed goal, resource cost and remaining failure modes. Tailor recommendations to each stakeholder. Do not claim zero NAT blocking for unlimited users based on a finite test.

### C9: final report

Produce the teacher's requested 12-15-page report, excluding or including appendices according to the teacher's convention. Page count alone does not establish quality. Use the 11 specified sections:

1. Problem/stakeholder analysis.
2. Transport background with references.
3. Architecture, protocol and diagrams.
4. Implementation/testing.
5. Setup/methodology.
6. Results/evidence for E1-E8 and all eight transport items.
7. Model versus measurements.
8. Security/side effects.
9. Trade-offs/recommendations.
10. Ethics/limitations/lessons.
11. References and AI/third-party declarations.

Minimum useful figures: concurrency scaling; connect versus login CDF; E3 latency/fairness comparison; TIME_WAIT curve; recovery distribution; heterogeneous per-group comparison; legitimate-client security impact; paper-download buffer/loss comparison. Reuse a figure only where it directly supports the claim. Every figure needs axes, units, sample size/configuration and a traceable data source.

Regenerate or mark older member reports as superseded. Do not leave conflicting tables presented as current. Include a measurement-target table with PASS/MISSED/NOT MEASURED rather than implying every goal was met.

Full references should identify the exact source and relevant section. Verify nuanced transport claims against the actual kernel behavior and authoritative sources before finalizing; do not copy broad claims about SYN cookies, retransmission causes or timer interactions without checking their applicability.

### D1-D6 packaging

- D1: include the proposal or identify where/when it was submitted. Do not backdate a missing proposal.
- D2: tag the final code version after checks; preserve balanced, genuine contribution history.
- D3: complete data archive and manifest.
- D4: final paginated report plus editable source.
- D5: keep the live failure/recovery demo and individual explanation preparation; these belong to the separate 7 marks.
- D6: actual individual contributions and signed ethics undertaking.

## 14. Authorship gate

The teacher requires disclosure of AI-generated code and separately requires core logic written by the group. The current declaration explicitly records AI-written core modules. Keep that statement accurate and obtain the teacher's guidance on what remediation or explanation is acceptable. Do not remove evidence, rewrite history, relabel generated code as handwritten or claim a guaranteed 93 despite an unresolved rule conflict.

If the teacher requires the team to implement core components independently, follow that direction and document the actual new work and understanding. Merely asking another tool to rewrite code is not evidence of independent group authorship.

This plan can target the technical rubric; it cannot decide the instructor's integrity assessment.

## 15. Verification commands and execution context

### Current local checks

Run from the project root in a correctly activated Python environment:

```bash
python -m pip install -e ".[dev]"
python -m ruff check .
python -m pytest -q
```

The reviewed baseline has 422 tests. New behavior requires meaningful additional tests; the target is verified requirements, not an inflated test count. Install the declared development dependencies so the asyncio_mode warning is resolved.

### Commands to provide after implementing this plan

The following validator/table commands are **proposed interfaces**, not available merely because they appear here:

```bash
./run_all.sh all
python experiments/validate_evidence.py --root results --manifest evidence/manifest.json
python experiments/process.py results/E1_concurrency
python experiments/build_report_tables.py --manifest evidence/manifest.json --out report/generated
```

Implement and document these interfaces, or replace them with equivalent verified commands. `run_all.sh` should orchestrate host Docker commands and the correct client/server execution contexts. A host command reaching a private Docker subnet must not be assumed to work on every supported platform.

Do not claim one-command reproducibility until a fresh clone plus the documented dependencies/lab setup produces the expected artifacts. A normal experiment run must preserve failures; required processing errors must not be hidden with `|| true`.

## 16. Final acceptance checklist by mark category

| Gate | Evidence to attach | Done |
|---|---|---|
| C1 / 8 | Complete prioritized stakeholder/requirement matrix | [ ] |
| C2 / 12 | F1-F10 traceability; architecture, sequence and accurate state diagrams | [ ] |
| C3 / 18 | Current test log; V1/V3 recovery/content/timer checks; bounded shutdown/admission checks | [ ] |
| C4 / 14 | Complete experiment matrix, five seeds/config, real profiles, fresh-run isolation, validated archive | [ ] |
| C5 / 12 | Item 1-8 evidence index with captured observations and correct interpretation | [ ] |
| C6 / 8 | Reproducible calculations and quantitative predicted/measured comparisons | [ ] |
| C7 / 6 | Isolated defense comparisons, concurrent legitimate-client impact, signed undertaking | [ ] |
| C8 / 8 | Generated trade-off tables, correctly labeled percentiles, stakeholder-specific choices | [ ] |
| C9 / 7 | Readable final report, generated plots, complete references, consistent declarations | [ ] |
| Authorship | Accurate disclosure and teacher's requirement addressed | [ ] |
| Fresh clone | Another member reproduces code checks, a representative lab run and data processing | [ ] |

Passing every gate gives the teacher a defensible basis to consider excellent performance across the 93 coursework marks. It is a target and an evidence standard, not a promised grade.
