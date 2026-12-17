# Online-exam server: design and validation plan

Prepared 17 December 2026. Section B.

Fatima Sajid (SP25-BSE-041); Umme Aiman (SP25-BSE-137); Minahil Amin (SP25-BSE-062).

This is a current reconstruction of the design and validation plan. It is not evidence of a Week 1 submission, instructor feedback or work completed by a particular member. Existing contribution statements and AI declarations remain authoritative about their stated history; current remediation is declared in `AI_USAGE.md`.

## Problem and priorities

Support 2,000 timed-exam clients over TCP, including a one-minute login burst, periodic saves and heartbeats, intermittent disconnections and a five-second final-submission burst. The server clock controls the deadline. Acknowledged answers must survive a hard process crash. Prioritize durable correctness and a consistent deadline, then admission and final submission, then latency, fairness and resource cost.

| Stakeholder | Acceptance need | Conflict and planned resolution |
|---|---|---|
| Students | Login p95 below 2 s, SAVE p99 below 1 s; resume without acknowledged loss | NAT shares an IP. Release its connection slot after login and limit authenticated sessions. |
| Exam cell / invigilators | Authoritative timer, exactly one final state, zero acknowledged-answer loss | Durable writes add delay. ACK after FULL/WAL commit; evaluate bounded group commit. |
| IT security | Resist SYN pressure, idle unauthenticated sockets and abusive sessions | Aggressive limits block students. Compare legitimate failures under each defense. |
| Network administrators | Respect shared uplinks; avoid connection churn | Fast downloads can consume a whole group link. Shape and measure each group; reuse connections. |
| Management | Run on commodity hardware | Extra threads increase memory and scheduling. Compare CPU, RSS and FDs on a two-CPU, 2-GB budget. |
| Helpdesk | Predictable recovery and diagnosable failure | Complex policies hide causes. Use explicit ERR/BUSY, bounded retry hints and structured records. |

Targets are design goals. A failed target remains a result and requires an explanation; a completed experiment is not a performance pass.

## Requirements and architecture

Implement LOGIN, GET_PAPER, SAVE(qid,seq), HEARTBEAT, RESUME and SUBMIT over a four-byte-length-prefixed JSON byte stream. Handle partial reads/writes and reject invalid fields. Login issues an unpredictable session token. RESUME returns per-question held sequences; retries preserve the original sequence. Enforce idempotency inside the writer transaction and acknowledge only after durable completion. Store the absolute deadline across restarts and use monotonic time during execution.

```text
Campus/NAT ------\
Broadband --------+-- isolated router + shaped group paths -- TCP exam server
Mobile -----------/                                           |
Bounded lab attacker -----------------------------------------+
                                                      bounded SQLite writer
                                                      sessions + metrics
```

Compare V1 thread-per-connection and V3 asyncio; retain V2's 64-worker pool as a measured persistent-session starvation comparison. Bound connections, dispatch and persistence admission. Preserve accepted work during graceful shutdown. Compare per-save flush with a 10-ms / 100-operation group-commit policy. Client retries use capped exponential backoff with jitter. Authentication is tested separately from synthetic transport loads.

## Experimental plan and evidence

| ID | Controlled comparison | Evidence / decision |
|---|---|---|
| E1 | V1/V2/V3 at 100, 500, 1,000 and 2,000 clients | Latency, failure point, throughput, CPU/RSS/FDs; loopback isolates concurrency. |
| E2 | 2,000 logins over 10/60 s; backlog 128/1,024/4,096 and somaxconn 128/4,096 | TCP setup, total login completion, retries, listen drops/overflows. |
| E3 | 2,000 submits over 5 s; NODELAY on/off and both flush policies | Preparation readiness, actual attempt times, last ACK, errors, latency/fairness and traces. |
| E4 | Persistent versus one connection per heartbeat | Active closer, new TIME_WAIT tuples, RPC latency/errors; separate controlled port-exhaustion probe. |
| E5 | V1/V3, 5% disconnects, hard crash/restart | Check every ACKed answer against recovered DB; duplicates, content, timer and recovery latency. |
| E6 | Concurrent campus/broadband/mobile groups, 50/30/20 | Actual source paths, per-group p99 and goodput Jain; separate idle/keepalive detection. |
| E7 | Cookies off/on, slow-client protection, strict IP versus layered limits | Bounded private traffic, actual defense counters and legitimate-client harm. |
| E8 | Buffer size and reader pacing independently; mobile loss | Valid paper completion, decoded goodput, receive windows, cwnd/RTO/retransmissions and skmem. |

Use five distinct seeds per setting and report mean with a 95% Student-t interval over run-level statistics. Keep successful latency separate from failures. Every run receives a new server namespace/database, except the intended restart within E5. Record actual sysctls, runtime/kernel, resource limits, captures, configuration, source hash and artifact hashes. Distinguish infrastructure interruptions from genuine overload; preserve interrupted raw data and log reruns. Confirm revised harness cases in a deterministic shuffled order.

Validate the actual four-process load generator at 2,000 clients against an in-memory/small-paper baseline. This measures RPC headroom, not disk durability or bulk-transfer capacity. E6 accelerates five saves into a 20-second client window over 60-second arrivals; disclose this difference from 30-second production autosave and use E1 for the 2,000-connection comparison.

## Model, risks and work split

Model 200 and 33.33 logins/s, separate SYN/accept queue residence, and compare settings with observed drops. Compare Little's Law with independently integrated request occupancy over the same complete window. Calibrate the actual FULL/WAL writer independently before queue predictions; state where batching, finite bursts and shared CPU invalidate stationary M/M/1 assumptions. Estimate finite-burst TIME_WAIT and per-tuple port budgets. Capture the running kernel's SYN schedule and compare predicted/observed dead-peer times.

| Risk | Mitigation / completion evidence |
|---|---|
| Host sleep or Docker interruption | Preserve per-run checkpoints; audit wall/monotonic gaps and repeat interrupted cases. |
| Synthetic labels mask wrong paths | Use real group containers, source-address checks and bidirectional shaping records. |
| Disk or generator contention distorts capacity | Record shared-resource limits, run calibrations separately and qualify causal claims. |
| Unsafe security experiment | No default route, mandatory preflight, fixed private target and bounded probes; preserve ethics undertaking. |
| Attribution or viva gap | Declare AI/third-party code; obtain real team review and instructor guidance on the group-written-core rule. |

Suggested review split: Fatima reviews topology, E2/E7 and isolation; Umme Aiman reviews framing, sessions, durability and E3/E5; Minahil reviews generator, metrics, E1/E6/E8 and analysis. This is a proposed review allocation, not a claim that those reviews occurred. Each member should cross-review another component and record their real contribution.

Deliver source/tests and reproduction commands, the complete raw experiment archive, generated tables/models, a 12–15-page report, original contribution/ethics records and a rehearsed 10-minute crash/recovery demo. Preserve any genuine earlier proposal receipt separately. The instructor assesses the final rubric and viva; this plan does not guarantee a mark.
