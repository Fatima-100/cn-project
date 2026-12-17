# Report Draft Sections — Member C (Task C12)

**Member:** Minahil Amin. **Roll number:** SP25-BSE-062. **Section:** B.

*Sections 1, 5, 6 (E1 and integration), 7, 9 and 11 for the final report. Sections 2-4, 8 and 10 are in `report_member_a.md` and `report_member_b.md`. Numbers come from `results/` (E1, run by Member C), `docs/results_member_a.md`, `docs/results_member_b.md` and `docs/model.md`.*

---

## 1. Problem Analysis and Stakeholders

### 1.1 The problem
An online exam server has to serve **2,000 students** who start within seconds of each other, stay connected for the whole exam, save answers continuously and all submit near the deadline. The server must never lose a submitted answer, must treat every student fairly (including 100 or more behind one campus NAT address), and must survive slow mobile links, dropped connections, overload and hostile clients. Four properties drive the design:

1. **Bursts.** Start-of-exam logins arrive at about 200 per second (2,000 in 10 s); the deadline produces a second burst of SUBMITs (2,000 in 5 s, 400 per second).
2. **Long-lived connections.** Persistent TCP connections avoid per-request handshakes and `TIME_WAIT` build-up, but cost one socket (and, in V1, one thread) per student for the whole exam.
3. **Durability.** An acknowledged SAVE or SUBMIT must survive a server crash, so an acknowledgement is sent only after the commit has reached disk.
4. **Heterogeneous paths.** Lab students sit behind a NAT on a fast network; hostel broadband and mobile students have higher RTT and loss (we model campus about 4 ms, broadband about 30 ms, mobile about 120 ms RTT with 2% loss).

### 1.2 Requirements
| ID | Requirement | Measured by |
| :--- | :--- | :--- |
| R1 | No acknowledged answer is lost or duplicated, including across disconnects and server restarts | E5 (lost = 0, duplicated = 0) |
| R2 | Acknowledgement latency stays low during the deadline spike | E3 (SUBMIT p50/p95/p99) |
| R3 | 2,000 simultaneous connections served without failures | E1 (failed clients) |
| R4 | A start-of-exam burst does not overflow the accept queue or trigger long setup delays | E2 (`ListenOverflows`, connect p99) |
| R5 | Dead peers are detected and their resources reclaimed in bounded time | E6, model §6 |
| R6 | No student is starved; a NAT lab is not penalised for sharing one IP | Jain's index (E1, E3); E7 NAT test |
| R7 | The server survives hold-open and SYN-flood attacks without hurting honest users | E7 |
| R8 | Cost is predictable: memory, threads and CPU grow in a known way with load | E1 (CPU, RSS, threads) |

### 1.3 Stakeholder-requirement matrix
| Stakeholder | What they need most | Metric we report | Conflicts with |
| :--- | :--- | :--- | :--- |
| **Campus-lab students** (behind NAT) | Never blocked because of other students on the same IP; fast saves | Per-IP cap vs lab size; SAVE/SUBMIT latency | Security office (per-IP limits) |
| **Remote and mobile students** | Their answers survive link drops; fast recovery; no unfair timeouts | Resume success, recovery time (E5), connect p99 (E2) | IT operations (shorter timeouts free resources sooner) |
| **Instructors / exam office** | Every submission recorded exactly once; fair timer; complete audit trail | Lost = 0, duplicated = 0 (E5); server-authoritative deadline | Latency (durable commit costs time) |
| **IT operations** | Few moving parts, bounded memory and CPU, simple to run | RSS, CPU, thread count (E1); lines of operational config | Safety margin (more headroom costs more) |
| **Campus network team** | The server must not exhaust NAT ports or state tables | `TIME_WAIT` count, ephemeral ports (E4); connection count | Reconnect storms after an outage |
| **Security / academic-integrity office** | Hostile clients cannot hold connections or flood logins; no cheating via replay | Slow-client eviction (E7), BUSY shedding, per-session buckets | Fairness for NAT labs; availability |

The main trade-offs these conflicts produce are summarised, with numbers, in §9.

### 1.4 Chosen design
A single-process `asyncio` server (V3) with a SQLite-WAL writer thread doing **group commit**, V1 (thread per connection) as the baseline, a length-prefixed JSON protocol, per-session idempotent sequence numbers with RESUME, heartbeat plus socket keep-alive, and NAT-aware layered limits (global cap, loose per-IP cap, per-session token bucket, priority shedding that never drops SUBMIT or RESUME). Details are in §3-§4 (Member B) and §8 (Member A).

---

## 5. Experimental Setup and Methodology

### 5.1 Testbeds
- **Linux Docker lab (Member A).** Four networks and a NAT router, with `tc netem`/`tbf` path profiles (campus, broadband, mobile), `tcpdump` sidecar and capture scripts (`ss`, `nstat`, `pidstat`, `/proc/net/sockstat`). Used for the transport-layer items (E2 backlog and SYN retransmission, E4 `TIME_WAIT`, E7 security, the Nagle/delayed-ACK trace). The security tools run only inside this isolated lab.
- **Local loopback (Member C, E1).** The concurrency comparison runs server and load generator on one Windows laptop (Windows 10 build 19045, AMD64, 4 logical CPUs, Python 3.13.5). Loopback has no propagation delay or loss, so E1 isolates the **concurrency model** (threads vs event loop) and does not say anything about path effects.

### 5.2 Load generator (Tasks C1-C3)
The generator (`loadgen/`) is an asyncio client that implements the whole protocol: LOGIN, GET_PAPER (about 200 KB in 16 KB chunks), periodic SAVE, HEARTBEAT, SUBMIT, and on a dropped connection a reconnect with exponential backoff and jitter followed by RESUME and re-sending of any SAVE the server does not hold (same `seq`, so idempotent). A launcher spreads clients over several worker processes (each with its own event loop) and over several source IPs, because V3 deliberately limits connections per source IP. Behaviour parameters (arrival process, auto-save and heartbeat periods, 5% random disconnects, slow readers) are documented in `docs/loadmodel.md`; everything is driven by one seed. Group labels (50% campus, 30% broadband, 20% mobile) exist in the generator, but delay and loss are only applied in the Docker lab.

### 5.3 Metrics and evidence (Task C5)
`metrics.py` provides the shared contract (`inc`, `observe`, `gauge`), writes a 1 Hz CSV and a JSONL event log, and keeps per-interval and cumulative p50/p95/p99 (bounded reservoir of 100,000 samples). For E1 a sampler reads the server process once per second (CPU %, resident memory, thread count, open handles) with `psutil`. Every run stores its config, an environment snapshot, a per-client CSV and a `summary.json`.

### 5.4 Experimental procedure and statistics (Task C6, C7)
- **One script, one seed, one config.** `experiments/e1_concurrency.py` starts a fresh server in a temporary directory on a free port, runs the launcher, samples the server, stops it and writes `results/E1_concurrency/<server>_n<N>/<seed>/`. Finished runs are skipped, so the whole experiment can be resumed.
- **Design.** Two servers (V1 threaded, V3 asyncio) x four sizes (100, 500, 1,000, 2,000 clients; a 50-client size also ran) x **5 seeds** = 40 runs, each about 32 s (10 s arrivals, 20 s exam).
- **Statistics.** For each configuration we report the mean over seeds with a 95% confidence interval from Student's t ($t = 2.776$ for $n = 5$), latency p95/p99 per run, and **Jain's fairness index** $J = (\sum x_i)^2 / (n \sum x_i^2)$ over per-client SUBMIT latency ($J = 1$ is perfectly fair). `experiments/process.py` produces the tables and plots from the raw runs with one command.
- **Seeds are not independent of the machine.** The five seeds vary the arrival times and which clients drop; they do not remove laptop noise, so wide intervals (for example V1 SUBMIT p95 at $N = 50$) are reported as they are.

### 5.5 Validity threats
- **Generator and server share a CPU** (and, in E1, one host). The generator's own overhead is not subtracted. Task C4 (`docs/loadgen_validation.md`, run in the Linux lab) checked this with a null ACK server: 500 of 500 clients completed and the generator sustained 3,165 RPC/s, about 47 times the steady-state exam demand, so it is not the bottleneck for E1-E8. We did not subtract the generator's own overhead from the E1 laptop numbers.
- **Single-IP throttling.** With one source IP (`127.0.0.1`), V3's per-IP cap (300) and login burst limit throttle the generator: login p95 jumped to about 20 s with more than 1,000 retries at only 500 clients. This is the NAT side effect the limits are designed to have, but it would hide the concurrency comparison, so E1 uses 16 loopback source IPs.
- **Synthetic behaviour.** Answers are one character, think time follows a fixed auto-save timer, and every client takes the same path. See the limitations list in `report_member_a.md` (S4).
- **Virtual disk.** fsync cost on a laptop or VM disk is not that of a production server; B's micro-benchmark (2.1 ms mean) is used as the service time in the model.

---

## 6. Results and Integration

### 6.1 E1 — Concurrency models, V1 (threads) vs V3 (asyncio) (Task C7)
Mean ± 95% CI over 5 seeds. All 40 runs finished with **0 failed clients**.

| Clients | Server | Login p95 (ms) | SUBMIT p95 (ms) | Jain (SUBMIT) | Server CPU peak (%) | Server RSS peak (MB) | Threads peak |
| ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | V1 threaded | 21.4 ± 6.5 | 43.7 ± 13.9 | 0.88 ± 0.10 | 16.9 ± 2.7 | 26.3 ± 0.2 | 105 |
| 100 | V3 asyncio | 3.0 ± 0.9 | 39.5 ± 6.2 | 0.90 ± 0.05 | 24.6 ± 3.0 | 34.5 ± 0.2 | 6 |
| 500 | V1 threaded | 16.4 ± 1.3 | 46.0 ± 0.9 | 0.89 ± 0.01 | 44.3 ± 9.8 | 40.6 ± 0.2 | 504 |
| 500 | V3 asyncio | 6.1 ± 3.5 | 51.5 ± 26.2 | 0.79 ± 0.14 | 65.3 ± 9.7 | 65.1 ± 0.1 | 6 |
| 1000 | V1 threaded | 19.8 ± 4.2 | 55.7 ± 3.8 | 0.88 ± 0.02 | 65.7 ± 14.7 | 58.5 ± 0.3 | 1003 |
| 1000 | V3 asyncio | **818.6 ± 2094.0** | 41.4 ± 0.9 | 0.89 ± 0.01 | 83.3 ± 9.4 | 103.4 ± 0.5 | 6 |
| 2000 | V1 threaded | 42.8 ± 28.8 | 91.7 ± 23.9 | 0.81 ± 0.12 | 77.0 ± 8.8 | 94.2 ± 0.2 | 1999 |
| 2000 | V3 asyncio | **922.3 ± 606.6** | 45.7 ± 7.6 | 0.87 ± 0.06 | 108.1 ± 2.2 | 179.9 ± 0.4 | 6 |

Findings:
1. **Both models serve 2,000 concurrent clients with no failures** on this machine. The expected collapse of thread-per-connection at 2,000 threads did not happen here.
2. **V3 keeps SUBMIT latency flat** (p95 39.5 → 45.7 ms from 100 to 2,000 clients) while V1 rises from 43.7 to 91.7 ms, consistent with 2,000 runnable threads sharing the interpreter lock. V3 uses 6 threads at every size, V1 uses $N$ plus a handful (1,999 at $N = 2000$).
3. **V3 login latency collapses at 1,000 clients and above** (p95 6.1 ms at 500 → 819 ms at 1,000 → 922 ms at 2,000; V1 stays at 16-43 ms). `busy` and `retries` were 0, so this is not admission control. The leading suspect is that `server_async.py` creates each session with a synchronous SQLite commit (`synchronous=FULL`, one fsync) directly on the event loop, blocking all other connections during the login burst; this is analysed in `docs/model.md` §3.3 and **has not yet been confirmed** by moving session creation off the event loop The re-run was not done before submission, so the report states this as a hypothesis..
4. **Memory.** V1 grew about 36 KB per connection, V3 about 77 KB per connection, so at 2,000 clients V3 used more resident memory (180 MB vs 94 MB). Thread stacks are mostly virtual memory and only touched pages count towards RSS, so V1's real cost is hidden in the virtual size and in scheduling overhead.
5. **Single-IP effect (not part of the 40 runs).** With all clients from one IP, V3's per-IP limits throttled the generator already at 500 clients (see §5.5); this is a design decision to defend in §9, not a defect.

### 6.2 Results from the other experiments
Each owner's detailed results are in their section; the numbers used in §9 are:

| Experiment | Result (mean ± 95% CI, 5 seeds unless stated) | Source |
| :--- | :--- | :--- |
| E2 start-of-exam burst, mobile profile | connect p99 **1,067 ± 18 ms** (2.1% of clients hit the 1 s SYN RTO), `ListenOverflows` = 0 with `backlog = 1024` | `results_member_a.md` |
| E3 deadline spike, group commit | SUBMIT p50 **29.5 ms**, p95 74-109 ms, 0 failures | `results_member_b.md` |
| E3 deadline spike, per-save commit | SUBMIT p50 **4.0-4.6 s**, p95 9-10 s | `results_member_b.md` |
| E4 connection reuse | persistent **69,440** vs short-lived **1,341** req/s; short-lived hit the `tcp_max_tw_buckets` cap (14,802 `TIME_WAIT`) | `results_member_a.md` |
| E5 failure and recovery | 200 clients, 10 dropped per run: **lost 0, duplicated 0**, recovery p50 3.8-4.2 s | `results_member_b.md` |
| E7 slow-client eviction | **200 / 200** evicted at 10,058 ± 54 ms (`pre_login_timeout = 10 s`) | `results_member_a.md` |
| Nagle / delayed ACK (Linux trace) | `TCP_NODELAY` on **0.45 ms** vs off **44.1 ms** mean small-request latency | `results_member_a.md` |
| E6 heterogeneous clients and dead-peer detection | cross-group Jain fairness **0.955**; application heartbeat with a 2 s timeout detected a silent peer in **2.01-2.06 s**. The 90 s kernel keep-alive figure (60 + 10 x 3) is **analytical, not measured** | Member A (`e6_heterogeneous.py`) |
| E8 socket buffers, congestion control | 267 KB paper: **58.21 ms** with default buffers vs **1,056.18 ms** with `SO_RCVBUF = 16 KB` (18.1x slower, receive queue 95% full); under mobile 2% loss 249.13 ms with CUBIC | Member A (`e8_tcp_tuning.py`) |

---

## 7. Analytical Model

Full derivations are in `docs/model.md`. Member A models queue sizing, `TIME_WAIT` and SYN-loss setup delay; Member C models concurrency, queueing and dead-peer detection:

- **Little's Law ($L = \lambda W$).** Connections: arrivals at 200/s with a 20 s stay would give 4,000 in the system, more than the 2,000 clients, so the peak is simply $N$. V1's thread count should be $N$ plus a few service threads; measured 1,999 ± 2 at $N = 2000$.
- **M/M/1 for the store writer.** With a per-save fsync of 2.1 ms ($\mu = 472$ commits/s) the writer is stable only below 472 answers/s: $\rho = 0.85$ at 400 saves/s, unstable at 800/s (saves overlapping the deadline spike). With group commit ($\mu \approx 3{,}300$ answers/s for 10-row batches) $\rho \le 0.25$ and latency is dominated by the 10 ms window.
- **M/M/c / CPU capacity.** V3 uses roughly 1 ms of CPU per request and approaches one core near $N = 2000$ (peak 108%).
- **Dead-peer detection.** Kernel keep-alive (60 s + 3 x 10 s) gives 90 s worst case regardless of the application; a heartbeat with a $3H$ read timeout and $H = 10$ s gives about 25 s on average, at the cost of about 133 extra requests per second at 2,000 clients.

**Where the model matches and where it breaks.**

| Item | Prediction | Measured | Verdict |
| :--- | :---: | :---: | :--- |
| V1 peak threads at $N = 2000$ | about 2,005 | 1,999 ± 2 | Matches |
| Group commit keeps latency flat in $N$ | flat | V3 SUBMIT p95 39.5 → 45.7 ms | Matches |
| Per-save commit collapses at the spike | unstable above 472/s | median 4.0-4.6 s | Matches qualitatively |
| Per-save latency, number | 13.9 ms (M/M/1 at $\rho = 0.85$) | **4,000+ ms** | **Breaks**: the micro-benchmark service rate is 2.4-3x too high for the real server (back-solved $\mu_{\text{eff}} \approx 150$-200/s, so $\rho \approx 2$ and no steady state exists) |
| Group-commit median latency | 8-13 ms | 29.5 ms | Under-predicted 2.5-4x (fixed overheads, Windows timer granularity is a hypothesis) |
| V3 login latency | a few ms | 819-922 ms from $N = 1000$ | **Breaks**; blocking session commit is the leading suspect |
| Dead-peer detection | read timeout $T$: detection $\approx T - U$; 82.5 s (keep-alive, $H = 15$ s) / 25 s ($3H$, $H = 10$ s) | 2.01-2.06 s with $T = 2$ s (E6) | Mechanism confirmed (detection time follows the timeout); the 90 s keep-alive value was not measured |

---

## 9. Trade-offs and Recommendation

### 9.1 Quantified trade-offs
| Decision | Option A | Option B | Evidence | Chosen |
| :--- | :--- | :--- | :--- | :--- |
| Connection style | One connection per request | **Persistent connection** | 1,341 vs 69,440 req/s; 14,802 `TIME_WAIT` (cap hit) vs about 500 (E4) | Persistent |
| Commit policy | fsync per SAVE | **Group commit (10 ms, 100 rows)** | SUBMIT p50 4.0-4.6 s vs 29.5 ms at the deadline spike (E3); model says per-save is unstable above 472/s | Group commit |
| Concurrency model | V1 thread per connection | **V3 asyncio** | Same failures (0) up to 2,000 clients; SUBMIT p95 91.7 vs 45.7 ms; 1,999 vs 6 threads; but V3 login p95 922 ms vs 43 ms and 1.9x the memory (E1) | V3, after fixing session creation |
| Small-message delivery | Nagle on | **`TCP_NODELAY`** | 44.1 ms vs 0.45 ms per small request (Linux trace) | NODELAY |
| Per-IP connection cap | Strict | **Loose pre-login cap (300) plus per-session buckets** | A strict cap blocks a 100-student NAT lab; slow-client eviction 200/200 at 10 s; single-IP generator throttled at 500 clients (E7, E1) | Loose cap |
| Dead-peer detection | Kernel keep-alive only (90 s) | **Heartbeat with $3H$ timeout** (about 25 s) | Model only (E6 pending); costs about 133 req/s at 2,000 clients | Heartbeat plus keep-alive |
| Failure semantics | At-most-once without sequence numbers | **Idempotent `seq` + RESUME** | 0 lost, 0 duplicated in 5 seeds (E5) | Idempotent |

### 9.2 Recommendation per stakeholder
| Stakeholder | Recommendation | Why (numbers) | Residual risk |
| :--- | :--- | :--- | :--- |
| Campus-lab students | Loose per-IP cap (300) with per-session rate limits | 100 NAT students pass all admission checks; strict cap would block them | A single abusive NAT user is limited only per session |
| Remote and mobile students | Persistent connections, RESUME, application heartbeat | Recovery p50 about 4 s, 0 lost; mobile connect p99 1.07 s dominated by the SYN RTO | Mobile loss above 2% pushes more clients past the 1 s RTO |
| Instructors / exam office | Group commit with ACK only after the commit | 0 lost, 0 duplicated; spike median 29.5 ms | Last 10 ms window is lost if the disk lies about fsync |
| IT operations | Run V3 (6 threads) but plan **memory about 180 MB and one full core** at 2,000 clients; fix session creation first | E1: 180 MB, CPU peak 108% | One event loop is a single point of saturation |
| Campus network team | Persistent connections only; keep `backlog` at 1,024 or more | `TIME_WAIT` about 500 vs 14,802; no listen drops | Reconnect storms after an outage need the backoff in the client |
| Security / integrity office | `pre_login_timeout` 10 s, global cap 1.5x expected load, BUSY shedding that never drops SUBMIT/RESUME | 200/200 hold-open sockets evicted at about 10.06 s | Limits protect availability, not identity (no credential check in the lab) |

**Overall recommendation.** Deploy the V3 design with persistent connections, idempotent sequence numbers, group commit and `TCP_NODELAY`, after moving session creation off the event loop and re-running E1 to confirm the login latency recovers. V1 is a valid fallback: in our measurements it served 2,000 clients without failure and with lower login latency, and its weakness (thread count and scheduling overhead) shows up as higher SUBMIT latency rather than failures at this size.

---

## 11. References and Tool Declaration

### 11.1 References
1. RFC 9293, *Transmission Control Protocol (TCP)*, IETF, 2022.
2. RFC 4987, *TCP SYN Flooding Attacks and Common Mitigations*, IETF, 2007.
3. RFC 6298, *Computing TCP's Retransmission Timer*, IETF, 2011.
4. RFC 5681, *TCP Congestion Control*, IETF, 2009.
5. RFC 9438, *CUBIC for Fast and Long-Distance Networks*, IETF, 2023.
6. RFC 1122, *Requirements for Internet Hosts: Communication Layers* (delayed ACK, keep-alive), IETF, 1989.
7. J. Nagle, RFC 896, *Congestion Control in IP/TCP Internetworks*, 1984.
8. J. D. C. Little, "A Proof for the Queuing Formula $L = \lambda W$", *Operations Research* 9(3), 1961.
9. R. Jain, D. Chiu, W. Hawe, *A Quantitative Measure of Fairness and Discrimination for Resource Allocation in Shared Computer Systems*, DEC-TR-301, 1984.
10. Linux manual pages `tcp(7)`, `socket(7)`, `tc-netem(8)`.
11. SQLite documentation, *Write-Ahead Logging*, sqlite.org.

### 11.2 AI and third-party tool declaration
- **AI use.** The team used Claude (Anthropic) as an assistant. Every use is listed in `AI_USAGE.md` with tool, purpose, files and date. For Member C's work this covers the load-generator client and launcher, the metrics collector, the results pipeline, the E1 runner, the tests, the analytical-model write-up and the drafting of these report sections, all reviewed, run and checked by Member C. The servers, store, session and limits modules were written by Members A and B as the task book requires.
- **Third-party libraries** are listed in `THIRD_PARTY.md`. Member C added `psutil` (BSD-3-Clause, server CPU and memory sampling in E1) and `matplotlib` (Matplotlib licence, plots), and uses `PyYAML` for configs.
- **No AI-generated data.** All measurements in this report were produced by running the code in this repository; none were written by the assistant.
