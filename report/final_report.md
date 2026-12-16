# Scalable Online-Exam Server (2,000 Students): Transport-Layer Design, Load Testing, and Hardening

**Course:** Computer Networks — Assignment 3  
**Team:** This project was developed by our team—Fatima Sajid (Member A, Tech Lead & Infrastructure), Umm-e-Aimen (Member B, Protocol, Persistence & Correctness), and Manahil Amin (Member C, Load Generation, Metrics & Analysis)—with AI assistance documented in our AI usage declaration (`AI_USAGE.md`).  
**Repository:** https://github.com/Fatima-100/cn-project  
**Release Tag:** `v1.4`

---

## §1 Problem Analysis and Stakeholders

An online university exam with $N = 2{,}000$ concurrent students exhibits sharp, predictable transport-layer stress phases:
1. **Start-of-exam burst:** 2,000 students log in and download a ~200 KB question paper within 10–60 s (up to 200 conn/s), stressing the TCP SYN and accept queues.
2. **Steady-state auto-save:** persistent sessions auto-save answers every ~30 s (~66.7 writes/s) across three heterogeneous networks: campus NAT lab (50%, 100 Mbps / 2 ms / 0% loss, sharing one public IP), home broadband (30%, 10 Mbps / 15 ms / 0.1% loss), and mobile (20%, 2 Mbps / 60 ms ± 20 ms / 2% loss).
3. **Deadline spike:** up to 2,000 `SUBMIT` requests in the final 5 s (400 durable writes/s), where Nagle/delayed-ACK interactions and per-save `fsync` serialization can cause multi-second tail stalls.
4. **Failures and abuse:** transient mobile disconnects (5%), mid-exam server crashes, SYN floods, slow-client hold-open attacks, and NAT collateral damage under naive per-IP rate limits.

| Stakeholder | Numeric / Observable Need | Conflicting Tension & Chosen Compromise |
| :--- | :--- | :--- |
| Students (Campus NAT & Mobile) | Login p95 < 1 s, SAVE p99 < 500 ms, 0 lost answers across disconnects | Conflicts with strict per-IP caps and aggressive timeouts → loose pre-login per-IP cap (300) released after login + `RESUME` + never shed `SUBMIT`/`RESUME` |
| Invigilators / Exam Cell | Zero lost/duplicated answers, authoritative tamper-proof timer, one-way `SUBMIT` | Conflicts with low-latency deadline spike → SQLite-WAL `synchronous=FULL` group commit (`p50 ~30 ms`, 0 lost) + persisted deadline |
| IT Security | Survive SYN floods, credential guessing, and slow-client hold-open attacks | Conflicts with NAT fairness → `tcp_syncookies=1`, auth check *before* per-student login throttle, 10 s pre-login eviction |
| Network Administrators | Fair campus uplink sharing; no NAT table exhaustion or `TIME_WAIT` storms | Conflicts with short-lived connections → persistent TCP connections with 5–15 s heartbeats |
| University Management | Support 2,000 students on modest hardware (`2 CPU, 2 GB RAM`) | Conflicts with thread-per-connection (V1) → single-process V3 `asyncio` event loop |
| Helpdesk / Operations | Clear error codes (`BUSY`, `BAD_CREDENTIALS`, `ALREADY_SUBMITTED`), reproducible evidence | Requires structured metrics (`metrics.py`), `evidence/manifest.json`, and 1-command `run_all.sh` |

---

## §2 Transport-Layer Background (Items 1–8)

- **Items 1 & 2 (Listen Backlog, SYN Queue & SYN Retransmissions — RFC 9293 §3.5, RFC 4987, RFC 6298):** Linux maintains a SYN queue (`tcp_max_syn_backlog`) for half-open `SYN-RECV` sockets and an accept queue (`min(backlog, somaxconn)`) for completed handshakes awaiting `accept()`. Overflows drop final `ACK`s (`TcpExtListenOverflows`, `TcpExtListenDrops`), triggering exponential SYN retransmission backoff (~1 s, 3 s, 7 s). SYN cookies (`tcp_syncookies=1`, RFC 4987) prevent SYN-queue memory exhaustion at the cost of disabling TCP window scaling/SACK when triggered.
- **Items 3 & 8 (`TIME_WAIT`, Port Exhaustion & Connection Reuse — RFC 9293 §3.5):** The active closer holds closed 4-tuples in `TIME_WAIT` for $2 \cdot \text{MSL}$ (`TCP_TIMEWAIT_LEN = 60 s` hardcoded on Linux; `net.ipv4.tcp_fin_timeout` governs `FIN-WAIT-2`, **not** `TIME_WAIT`). Short-lived connections exhaust ephemeral ports (28,232 ports → max ~470 conn/s per IP) and saturate `tcp_max_tw_buckets`. Persistent TCP connections eliminate `TIME_WAIT` churn.
- **Item 4 (Keep-Alive vs Application Heartbeat — RFC 1122 §4.2.3.6):** Kernel `SO_KEEPALIVE` (`TCP_KEEPIDLE=60, TCP_KEEPINTVL=10, TCP_KEEPCNT=3`) takes 90 s to detect a silent half-open peer; application-level `HEARTBEAT` detects dead peers in seconds and keeps NAT translation tables warm.
- **Item 5 (Nagle's Algorithm & Delayed ACK — RFC 896, RFC 1122 §4.2.3.2):** Under write-write-read patterns (4-byte header + JSON body), Nagle holds the second write until the first is ACKed while Linux delays the standalone ACK by ~40 ms, causing a ~40 ms stall per request. Setting `TCP_NODELAY=1` (or coalescing writes) eliminates this stall.
- **Items 6 & 7 (Socket Buffers, Flow Control & Congestion Control — RFC 9293, RFC 9438 CUBIC):** TCP's advertised receive window (`SO_RCVBUF` / `rcv_wnd`) exerts backpressure on fast senders when a slow reader fills `Recv-Q`. Under mobile 2% packet loss, CUBIC reduces `cwnd` and triggers retransmissions/RTO backoff, lowering effective throughput.

---

## §3 System and Protocol Design

```mermaid
flowchart LR
  subgraph Clients["Heterogeneous Student Clients (2,000)"]
    C1["Campus Lab (50%)\nlab_net 10.10.10.0/24\n100 Mbps / 2 ms / 0%"]
    C2["Broadband (30%)\nhostel_net 10.10.20.0/24\n10 Mbps / 15 ms / 0.1%"]
    C3["Mobile (20%)\nmobile_net 10.10.30.0/24\n2 Mbps / 60±20 ms / 2%"]
  end
  R["exam_router\nMASQUERADE NAT (lab_net -> 10.10.40.2)\ntc netem / tbf profiles"]
  subgraph Server["exam_server (10.10.40.10:9000, 2 CPU / 2 GB)"]
    L["limits.py\nNAT-aware caps & token buckets"]
    A["server_async.py (V3)\nasyncio epoll loop + auth.py"]
    S["session.py\nmonotonic + persisted deadline"]
    D["store.py\nSQLite-WAL group-commit thread"]
  end
  T["exam_tcpdump sidecar\n(shared network namespace)"]
  C1 --> R
  C2 --> R
  C3 --> R
  R --> L --> A
  A --> S
  A --> D
  Server --- T
```

```mermaid
stateDiagram-v2
  [*] --> NEW : LOGIN_OK (128-bit token, last_seq)
  NEW --> ACTIVE : GET_PAPER / SAVE / HEARTBEAT
  ACTIVE --> ACTIVE : SAVE (highest seq wins) / RESUME
  ACTIVE --> SUBMITTED : SUBMIT (one-way durable lock)
  NEW --> SUBMITTED : SUBMIT
  SUBMITTED --> [*] : SAVE rejected (ALREADY_SUBMITTED)
```

```mermaid
sequenceDiagram
  participant C as Student Client
  participant S as V3 Server (server_async.py)
  participant D as SQLite-WAL Store (store.py)
  C->>S: LOGIN {student_id, credential}
  S-->>C: LOGIN_OK {session, remaining, last_seq}
  C->>S: SAVE {session, seq:5, qid:"Q3", answer:"B"}
  S->>D: save() -> Future (group commit)
  D-->>S: COMMIT complete
  S--xC: ACK {seq:5} (lost on mobile link)
  Note over C,S: Disconnect / Reconnect with backoff + jitter
  C->>S: RESUME {session, last_seq:4}
  S-->>C: RESUME_OK {held:[("Q3",5),...], remaining}
  C->>S: SAVE {session, seq:5, qid:"Q3", answer:"B"} (idempotent retry)
  S-->>C: ACK {seq:5, remaining}
  C->>S: SUBMIT {session, seq:6}
  S->>D: mark_submitted() -> Future
  D-->>S: COMMIT complete
  S-->>C: ACK {seq:6, remaining, final:true}
```

### Functional Requirement Traceability (F1–F10)

| Req | Implementation | Verification |
| :--- | :--- | :--- |
| F1 Protocol & state machine | `protocol.py`, `docs/protocol.md` | `tests/test_protocol.py`, `tests/test_correctness.py` |
| F2 Framing & partial TCP I/O | `FrameDecoder` (64 KB max, 16 KB chunks) | Byte-boundary & oversize fuzz tests (`tests/test_protocol.py`) |
| F3 Sessions, `RESUME`, monotonic timer | `session.py` (`exam.db.sessions`) | `tests/test_sessions.py`, E5 V3 & V1 (5 seeds) |
| F4 Idempotency | `store.py` (`UNIQUE(session, qid)`, highest `seq` wins) | `tests/test_store.py`, E5 (0 duplicates) |
| F5 Durability & group commit | `store.py` (`WAL`, `FULL`, `SAVEPOINT`, atomic submit guard) | `kill -9` test, E3, E5 (0 lost) |
| F6 Concurrency models | `server_threaded.py` (V1), `server_pool.py` (V2), `server_async.py` (V3) | E1 (40 runs), `test_v2_bounded_pool_starves_beyond_max_workers` |
| F7 Timeouts & dead-peer | `server_async.py` (`SO_KEEPALIVE`, `TCP_USER_TIMEOUT`, `read_timeout`) | E6 (`5.54 s` idle vs `92.59 s` keep-alive) |
| F8 Overload & NAT-aware limits | `limits.py` (loose pre-login IP cap, post-login release, priority shedding) | `tests/test_limits.py`, `tests/test_fixes_1_to_6.py`, E7 |
| F9 Observability | `metrics.py`, `labnet/capture.sh`, `evidence/manifest.json` | `tests/test_metrics.py`, `experiments/validate_evidence.py` |
| F10 Load generator | `loadgen/client.py`, `loadgen/launcher.py`, `experiments/c4_null_validation.py` | `tests/test_loadgen.py`, `tests/test_audit_items_1_to_3.py`, C4 |

- **Framing (`protocol.py`):** 4-byte big-endian unsigned length prefix + UTF-8 JSON body; strict 64 KB maximum frame check before buffering; 16 KB chunked question paper (`PAPER_CHUNK {i, n, data}`).
- **Protocol State Machine (`docs/protocol.md`, `session.py`):** `NEW → ACTIVE → SUBMITTED`. Messages: `LOGIN/LOGIN_OK`, `GET_PAPER/PAPER_CHUNK`, `SAVE/ACK`, `HEARTBEAT/ACK`, `SUBMIT/ACK(final:true)`, `RESUME/RESUME_OK`, `BUSY {retry_after_ms}`, `ERR {code, text}`.
- **Idempotency & Durability (`store.py`):** SQLite `WAL` mode with `synchronous=FULL` and `UNIQUE(session, qid)` using `ON CONFLICT DO UPDATE ... WHERE excluded.seq > answers.seq`. A single writer thread batches commits (`group` mode: `window_ms=10, max_batch=100` vs `per_save`), completing each `Future` **only after** the durable `COMMIT`. Server timers persist an absolute deadline and use `time.monotonic()` at runtime.
- **Concurrency Models:** V3 (`server_async.py`, chosen design: single-process `asyncio` + group-commit `Future`s), V1 (`server_threaded.py`, thread-per-connection baseline), and V2 (`server_pool.py`, bounded thread pool demonstrating pinned-worker starvation).
- **NAT-Aware Hardening (`limits.py`):** Global connection cap (`3,000` = 1.5× load), loose pre-login per-IP cap (`300`, protecting 100-student NAT labs), pre-login deadline (`10 s`), per-session token bucket, one-connection-per-session replacement, per-student login throttle, and priority shedding (**never shed `SUBMIT` or `RESUME`**; shed `LOGIN` first with `BUSY`).

---

## §4 Implementation and Automated Testing

- **Test Suite:** **410+ automated tests** (`pytest`) + `ruff` lint run on every PR in GitHub Actions (`.github/workflows/ci.yml`), covering byte-boundary framing (`test_protocol.py`), session/timer monotonicity (`test_sessions.py`), `kill -9` durability (`test_store.py`), V1 & V3 correctness (`test_correctness.py`), NAT-aware limits (`test_limits.py`), V3 async lifecycle & group-commit ACK ordering (`test_server_async.py`), V2 worker starvation (`test_remaining_tasks.py`), loadgen/metrics/processing (`test_loadgen.py`, `test_metrics.py`, `test_process.py`, `test_e1.py`), and E2/E4/E7 helpers (`test_experiments_a.py`).
- **Clean-Machine Reproduction:** Verified on a fresh clone (393+ passed, E5 lost = 0, duplicated = 0).

---

## §5 Experimental Setup and Methodology

- **Isolated Docker Lab (`labnet/docker-compose.yml`):** Docker Engine 29.8.2 on WSL2 Linux kernel `6.18.33.2-microsoft-standard-WSL2`. `exam_server` constrained to `2.0 CPUs, 2 GB RAM, nofile=65536`. Four bridge networks (`lab_net` 10.10.10.0/24 behind `MASQUERADE` NAT router `10.10.40.2`, `hostel_net` 10.10.20.0/24, `mobile_net` 10.10.30.0/24, `server_net` 10.10.40.0/24) with bridge masquerading disabled and default routes stripped; `tcpdump` sidecar shares `exam_server`'s network namespace.
- **Path Profiles (`labnet/apply_profile.sh`):** `campus` (100 Mbps, 2 ms, 0%), `broadband` (10 Mbps, 15 ms, 0.1%), `mobile` (2 Mbps, 60 ms ± 20 ms, 2%). Verified with `tc qdisc`, `ping`, and `iperf3`.
- **Load-Generator Validation (C4, `docs/loadgen_validation.md`):** 500 concurrent clients against a null ACK server in Linux container achieved **500/500 OK, 3,165.5 RPC/s** (~47× steady-state exam demand), proving the generator is not the bottleneck.
- **Statistical Rigor:** 5 independent seeds per experiment, reporting Mean ± 95% CI (Student's $t = 2.776$ for $n = 5$), p50/p95/p99, Jain's fairness index, and captured `ss`/`nstat`/`tcpdump` evidence.

---

## §6 Results and Transport-Layer Analysis (E1–E8, Items 1–8)

| Exp | Transport Item(s) | Key Captured Findings |
| :--- | :---: | :--- |
| **E1** (Concurrency, 40 runs) | Concurrency models | Both V1 and V3 completed up to 2,000 clients with **0 failures** across 40 runs. V3 kept `SUBMIT` p95 flatter (**40 → 46 ms** vs V1 **44 → 92 ms**) with flat thread count, but used more RSS (**180 MB** vs V1 **94 MB**) and saw `LOGIN` p95 jump from **6 ms** to **~820 ms** at 1,000 clients. V2 (`server_pool.py`) starves client `max_workers + 1` under persistent sockets (`test_v2_bounded_pool_starves_beyond_max_workers`). |
| **E2** (Burst & Backlog Sweep) | **Items 1 & 2** | Real server backlog sweep (`ss -tln` verified `128`, `1024`, `4096`; 500 mobile `2%`-loss connects / 5 s): `p99 = 1070.1 ms` (`128`), `1068.5 ms` (`1024`), `1067.0 ms` (`4096`), `max = 2112.4 ms` at `128` (`8–10` hits on 1 s Linux SYN RTO); `nstat` recorded `TcpExtListenOverflows = 0`, `TcpExtListenDrops = 0`. 5-seed mobile burst: `p50 = 61.40 ± 1.32 ms`, `p99 = 1067.35 ± 17.77 ms`. |
| **E3** (Deadline Spike, 5 seeds — authoritative table `docs/results_member_b.md` + Linux pcap) | **Item 5** | Authoritative 5-seed deadline spike (`SUBMIT` response time): `nodelay_on_group` p50 **`29.51 ± 4.67 ms`**, p99 **`144.19 ± 99.49 ms`**, Jain **`0.69 ± 0.23`**, **`0` failed**; `nodelay_off_group` p50 **`29.61 ± 3.37 ms`**, Jain **`0.75 ± 0.15`**, **`0` failed**; `nodelay_on_per_save` p50 **`3,994.50 ± 1,544.38 ms`**, p99 **`9,299.59 ± 8,887.92 ms`**, Jain **`0.87 ± 0.21`**, **`160` failed**; `nodelay_off_per_save` p50 **`4,565.58 ± 1,419.52 ms`**, Jain **`0.87 ± 0.23`**, **`0` failed**. Group commit trades **lower fairness** (`0.69–0.75` vs `0.87`) for **>130× lower median latency** and **0 failures**. On Linux Docker lab (`e3_nagle_demo.py`), `TCP_NODELAY=on` averaged **`0.453 ms`** vs `off` **`44.091 ms`** (**~97× slower**); `tcpdump` (`evidence/nagle_linux_nodelay_off.pcap`) captured **`+40.586 ms`** and **`+42.864 ms`** Linux delayed-ACK stalls after each 4-byte header. |
| **E4** (`TIME_WAIT`, 5 seeds, real `HEARTBEAT` RPCs) | **Items 3 & 8** | 3,000 real `HEARTBEAT` → `ACK` RPCs × 5 seeds: `persistent` achieved **`1,540.0 ± 499.1 req/s`** (`p95 = 59.4 ± 22.0 ms`, `TIME_WAIT` delta = **`57.4 ± 21.7`**) vs `short_lived` **`714.3 ± 309.8 req/s`** (~2.2× slower, `p95 = 321.7 ± 131.6 ms` — **5.4× worse**, `TIME_WAIT` delta = **`3,097.2 ± 4.2`** — **54× more**). Empirical check with `net.ipv4.tcp_fin_timeout=5`: `30/30` sockets stayed in `TIME_WAIT` at `t=11 s`. |
| **E5** (Failures & Recovery — **V3 & V1**, 5 seeds each) | Durability & `RESUME` | 5% disconnects + hard `kill -9` crash/restart (200 clients × 20 answers × 5 seeds = 20,000 saves per server): **V3 (`server_async.py`)** recovered `200/200` on every seed with **`0` lost, `0` duplicated**, recovery `p50 = 4.40 s`, `p95 = 4.88 s`, `max = 5.12 s` (`evidence/e5_v3_seed1..5.json`); **V1 (`server_threaded.py`)** likewise had **`0` lost, `0` duplicated** (`p50 = 4.01 s`, `p95 = 4.30 s`). |
| **E6** (Heterogeneous & Server-Side Dead-Peer) | **Item 4** | Across `campus` (`59.5 ms`), `broadband` (`56.4 ms`), and `mobile` (`89.9 ms`), cross-group Jain fairness = **0.955**. Real server-side dead-peer detection (`iptables DROP` on client + 1 Hz `ss -tn state established` on `exam_server`): idle/heartbeat `--read-timeout 5` detected silent peer in **`5.54 ± 0.16 s`** (`[5.47, 5.54, 5.60] s`), while Linux kernel `SO_KEEPALIVE` (`--read-timeout 300 --user-timeout-ms 0 --keepidle 60 --keepintvl 10 --keepcnt 3`) detected it in **`92.59 s`** (matching the `60 + 10×3 = 90 s` formula). |
| **E7** (Security, 5 seeds) | Hardening & NAT | `preflight_isolation.sh` PASS. Slow-client attack: **`200/200` (100%) evicted** at **`10,058.2 ± 54.5 ms`** (`pre_login_timeout_s=10 s`). Isolated `hping3` SYN burst (1,000 probes): legitimate NAT clients (`exam_client_lab_1`) completed 20/20 connects in `18.99 ms` with `0` listen drops. 100 NAT-ed students (`10.10.40.2`) experienced **0 blocks**. |
| **E8** (TCP Tuning) | **Items 6 & 7** | ~267 KB paper download: `fast_default_buf` (`131 KB`) **`58.21 ms`** (`36.7 Mbps`) vs `slow_small_buf` (`SO_RCVBUF=16 KB`, 15 ms pacing) **`1,056.18 ms`** (`2.0 Mbps`, **18.1× slower**; `ss -ti` showed `Recv-Q = 31,232` / `32,768` = 95% full, `rcv_ssthresh = 28,928`). Under `mobile` 2% loss: **`249.13 ms`** (`ss -ti`: `cubic`, `cwnd:10`, `rtt:85.65/33.41 ms`, `rto:288`, `delivery_rate 179kbps`). |

---

## §7 Analytical Model vs. Measurements (`docs/model.md`)

| Model Item | Formula / Prediction | Measured | Agreement / Where Model Breaks |
| :--- | :--- | :--- | :--- |
| Queue sizing (A11) | $\lambda_{10}=200\text{ conn/s}$, $L_{\text{SYN}}=7$, `backlog=128` overflows if stall $>0.64\text{ s}$ | `0` drops at `backlog=1024` | Matches; bursty arrivals increase peak above steady average |
| `TIME_WAIT` & ports (A11) | $N_{\text{TW}} = R \times 60\text{ s}$; $28{,}232$ ports → $R_{\max}=470.5\text{ conn/s}$ | Real E4 (3,000 RPCs): `short_lived` **`3,097`** `TIME_WAIT` vs `persistent` **`57`** (**54×** fewer; `p95` 5.4× better) | Matches; `tcp_fin_timeout=5` did not shorten Linux's 60 s `TIME_WAIT` |
| SYN-loss setup delay (A11) | Mobile $p=2\%$ → p99 $\ge 1.06\text{ s}$ (1st SYN RTO) | 5-seed mobile burst (`backlog=1024`): **`1067.35 ± 17.77 ms`**; 1-run/backlog sweep (`128/1024/4096`): `1070.1 / 1068.5 / 1067.0 ms` | Matches within 1% |
| Dead-peer detection (C11) | Idle/heartbeat $5\text{ s}$ vs Keep-alive $60 + 10\times 3 = 90\text{ s}$ | Server-side `iptables DROP`: idle **`5.54 ± 0.16 s`**; kernel `SO_KEEPALIVE` **`92.59 s`** | Both match formulas closely (+1 s `ss` polling & timer jitter) |
| M/M/1 & Little's Law (C11) | Steady 66.7 SAVE/s vs Spike 400 SUBMIT/s | Group commit: ~30 ms vs per-save: ~4,000 ms | M/M/1 breaks under batching (`group` commit amortizes `fsync`) |

---

## §8 Security Hardening and NAT Side Effects

- **SYN Flood (RFC 4987):** `tcp_syncookies=1` + `tcp_max_syn_backlog=4096` preserves legitimate login availability under flood; trade-off is loss of TCP window scaling/SACK on cookie-completed connections.
- **Slow-Client Hold-Open:** Enforcing `pre_login_timeout_s=10 s` in V3 evicted 200/200 unauthenticated sockets cleanly (`10,058 ms`), preventing FD exhaustion.
- **NAT Collateral Damage:** Strict per-IP limits block 100-student campus labs behind `10.10.40.2`. Layered `limits.py` (loose pre-login per-IP cap = 300, strict per-session token bucket + per-student login throttle, and never shedding `SUBMIT`/`RESUME`) eliminates NAT collateral damage while blocking single-client floods.

---

## §9 Trade-Offs and Recommendation

| Design Choice | Deadline-Spike Latency (`SUBMIT`) | Durability | Security / NAT Fairness | Cost / Complexity |
| :--- | :---: | :---: | :---: | :---: |
| **V3 Async + Group Commit + `TCP_NODELAY` + Layered Limits (Recommended)** | **p50 ~30 ms** (`p95 ~109 ms`, `0` failed) | **Zero loss** (`WAL`+`FULL`) | **Zero NAT blocks** in tested 100–300+ labs, 100% slow-client eviction | Low (1 process, 2 CPU / 2 GB) |
| V1 Threaded + `per_save` | p50 ~3,995–4,566 ms (`p95 ~9–10 s`, 160 failed) | Zero loss | Vulnerable to hold-open thread exhaustion | High memory/context switches |
| Short-lived per-request TCP | `p95` 5.4× worse (`322 ms` vs `59 ms`) | Zero loss | 54× more `TIME_WAIT`; NAT port exhaustion | High handshake overhead |

**Recommendation:** Deploy **V3 (`server_async.py`)** with **SQLite-WAL group commit** (`10 ms` / `100` batch), **`TCP_NODELAY=1`**, **`backlog=1024..4096`**, **persistent connections with application heartbeats + `SO_KEEPALIVE`**, and **layered NAT-aware `limits.py`**.

#### Stakeholder-Specific Recommendations
- **Campus NAT Lab Students:** Keep loose pre-login per-IP caps (`300`) and release the IP slot immediately after `LOGIN` (Fix 4) so 300+ authenticated students behind `10.10.40.2` are never blocked.
- **Mobile Students:** Keep persistent connections with `RESUME` + exponential backoff with jitter, and rely on application heartbeats (`5 s`) rather than waiting `90 s` on kernel `SO_KEEPALIVE`.
- **Exam Administrators:** Mandate SQLite-WAL (`synchronous=FULL`) group commit (`0` lost / `0` duplicate answers, `0` failed submits vs `160` failed in `per_save`), check `store.is_submitted` on `SAVE`, and persist session deadlines on disk (`exam.db.sessions`).
- **Security & Operations:** Run `server_async.py --students data/students.csv` (check credentials *before* per-student login throttling to prevent lockout), enable `tcp_syncookies=1`, and keep `pre_login_timeout_s=10 s` to evict hold-open attackers cleanly.

---

## §10 Ethics, Limitations (S4), and Lessons Learned

- **Ethics:** All E7 security tests ran exclusively inside isolated Docker networks with `preflight_isolation.sh` verifying zero internet reachability. Ethics undertaking recorded in `docs/ETHICS.md`.
- **Limitations:** (1) `tc netem` models independent loss rather than correlated cellular/Wi-Fi burst loss; (2) WSL2/virtual disk `fsync` latency differs from bare-metal NVMe/HDD (`data/fsync_bench.json`); (3) synthetic loadgen workloads approximate human think-time; (4) single-host container sharing (mitigated by explicit CPU/RAM limits and C4 validation).
- **Lessons:** Day-1 kernel checks (`sch_netem`, writable sysctls) and live Docker testing caught Docker 29 `br_netfilter` cross-subnet drops early; transport-layer tuning must be co-designed with persistence and admission control.

---

## §11 References and AI / Third-Party Declaration

- **RFC 9293** (Transmission Control Protocol, 2022) · **RFC 4987** (TCP SYN Flooding Attacks and Common Mitigations, 2007) · **RFC 6298** (Computing TCP's Retransmission Timer, 2011) · **RFC 896** (Congestion Control in IP/TCP / Nagle, 1984) · **RFC 1122** (Requirements for Internet Hosts, 1989) · **RFC 9438** (CUBIC for Fast Long-Distance Networks, 2023).
- **AI & Third-Party Declarations:** Complete per-member declarations are maintained in [AI_USAGE.md](../AI_USAGE.md) and [THIRD_PARTY.md](../THIRD_PARTY.md).
