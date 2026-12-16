# Experimental Results Log — Member A (Tasks A8, A9, A10, Linux Item 5)

All measurements below were captured inside the isolated Linux Docker lab (`labnet/docker-compose.yml`) on Docker Engine **29.8.2** (WSL2 kernel `6.18.33.2-microsoft-standard-WSL2`, `exam_server` limited to `2.0 CPUs, 2 GB RAM, nofile=65536`, `backlog=1024`).  
Confidence intervals use Student's $t$-distribution ($t_{0.975,\,df=4} = 2.776$ for $n = 5$ seeds).

---

## E2 — Start-of-Exam Burst & SYN Retransmissions (Task A8, Transport Items 1 & 2)

- **Setup:** 200 concurrent TCP setups over 4 s per seed (5 seeds) from `exam_client_mobile` under the `mobile` `tc netem/tbf` profile (`2 Mbit`, `60 ms ± 20 ms`, `2%` loss) against `exam_server:9000`.
- **Raw outputs:** `results/E2_burst_10s/e2_burst_10s/{1..5}/` (`connect_latencies.csv`, `summary.json`, plus `evidence/` with `ss`, `nstat`, `pidstat`, `capture.pcap`).

| Metric | Mean ± 95% CI ($n=5$) | Seed 1 | Seed 2 | Seed 3 | Seed 4 | Seed 5 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Mean connect latency (ms) | **82.73 ± 8.20** | 83.63 | 90.79 | 76.15 | 75.94 | 87.13 |
| p50 connect latency (ms) | **61.40 ± 1.32** | 62.43 | 61.76 | 62.27 | 60.39 | 60.16 |
| p95 connect latency (ms) | **96.15 ± 3.90** | 98.57 | 91.41 | 96.92 | 94.76 | 99.07 |
| **p99 connect latency (ms)** | **1067.35 ± 17.77** | 1059.96 | 1067.39 | 1047.54 | 1082.28 | 1079.57 |
| Max connect latency (ms) | **1098.99 ± 26.20** | 1078.49 | 1130.04 | 1080.70 | 1106.92 | 1098.79 |
| 1st SYN RTO (`1_rto_1s`) count | **4.2 / 200 (2.1%)** | 4 | 6 | 3 | 3 | 5 |

**Finding:** Under 2% mobile loss, every seed exhibits a sharp discrete tail jump from ~96 ms (p95) to **~1,067 ms (p99)** — matching Linux's `1 s` initial SYN retransmission timeout (`TCP_TIMEOUT_INIT = 1 s`) plus ~60 ms path delay. With `backlog=1024`, server `nstat` recorded `TcpExtListenOverflows = 0` and `TcpExtListenDrops = 0`.

---

## E4 — `TIME_WAIT`, Connection Reuse & `tcp_fin_timeout` Check (Task A9, Transport Items 3 & 8)

- **Setup:** 100 concurrent workers × 30 real `HEARTBEAT` → `ACK` RPCs = 3,000 ACKed requests per seed (5 seeds) from `exam_client_hostel` → `exam_server:9001` (started with `--session-rate 5000 --session-burst 5000 --max-per-ip 3000`), comparing `persistent` vs `short_lived` connections.
- **Tracked evidence:** `evidence/e4_persistent_real_seed{1..5}.json` and `evidence/e4_short_lived_real_seed{1..5}.json`.

| Mode | Throughput (req/s) | p95 Latency (ms) | `TIME_WAIT` Delta (`ss -tan`) |
| :--- | :---: | :---: | :---: |
| **`persistent`** | **1,540.0 ± 499.1** | **59.4 ± 22.0** | **57.4 ± 21.7** *(teardown only)* |
| **`short_lived`** | **714.3 ± 309.8** *(~2.2× slower)* | **321.7 ± 131.6** *(5.4× worse)* | **3,097.2 ± 4.2** *(54× more)* |

### Empirical Kernel Check: Does `net.ipv4.tcp_fin_timeout` Shorten `TIME_WAIT`?
Run inside a fresh container on `labnet_server_net` with `--sysctl net.ipv4.tcp_fin_timeout=5`:
- `/proc/sys/net/ipv4/tcp_fin_timeout` = **`5`**
- Closed 30 TCP connections to `10.10.40.10:9000` (client as active closer)
- `ss -tan state time-wait` at **t = 1 s**: **`30`** sockets
- `ss -tan state time-wait` at **t = 11 s** (> 2× `tcp_fin_timeout`): **`30`** sockets

**Finding:** Confirmed empirically on Linux `6.18.33.2`: lowering `net.ipv4.tcp_fin_timeout` to `5 s` has **zero effect** on `TIME_WAIT` duration (Linux `TCP_TIMEWAIT_LEN` is hardcoded to 60 s; `tcp_fin_timeout` governs `FIN-WAIT-2`). Short-lived connections were **~52× slower** and saturated the kernel's `16,384` `TIME_WAIT` bucket table, whereas persistent connections eliminated churn.

---

## E7 — Security Hardening in the Isolated Lab (Task A10)

All E7 tests ran after `labnet/preflight_isolation.sh` confirmed `[preflight] PASS: No default route and public IPs unreachable`.

### 1. Slow-Client (Hold-Open) Attack vs `pre_login_timeout_s = 10.0 s` (5 Seeds)
- **Setup:** 200 idle sockets opened per seed without sending `LOGIN`, against `exam_server:9000` (V3).
- **Result:** **`200.0 ± 0.0` opened**, **`200.0 ± 0.0` evicted by server (100%)**, mean eviction time **`10,058.19 ± 54.49 ms`** across seeds `[10134.9, 10032.6, 10027.9, 10052.0, 10043.5] ms`.

### 2. Isolated SYN Burst (`exam_attacker` with `hping3`) & Legitimate Client Availability
- **Setup:** `hping3 -S -p 9000 -i u500 -c 1000 10.10.40.10` from isolated `labnet-attacker` (`preflight_isolation.sh` PASS) while `exam_client_lab_1` (behind NAT `10.10.40.2`) established 20 legitimate connections.
- **Result:** `1000/1000` SYN probes answered (`0%` loss); legitimate `exam_client_lab_1` completed **20/20 connections in `18.99 ms`**; server `nstat` showed `TcpExtListenOverflows = 0`, `TcpExtListenDrops = 0`, `TcpExtTCPReqQFullDrop = 0`.

### 3. NAT-Lab Fairness (`limits.py` Unit & Integration Verification)
- Verified in `tests/test_limits.py`: 100 students behind a single NAT IP (`10.10.40.2`) all pass `admit_connection`, `on_login_attempt`, and `admit_request` with `0` blocks; a single flooding IP is dropped at the loose per-IP cap (`300`), a flooding session receives `BUSY {retry_after_ms}`, and `SUBMIT`/`RESUME` are never shed under overload.

---

## Linux Packet-Level Item 5 Trace (Nagle / Delayed ACK — Supporting Member B's E3)

Captured in the Linux Docker lab (`exam_client_hostel` → `exam_server:9000`, `experiments/e3_nagle_demo.py --n 100 --seed 1`) with `exam_tcpdump`:

| `TCP_NODELAY` | Mean (ms) | p50 (ms) | p95 (ms) | Max (ms) | Packet Trace (`tcpdump -ttt -nn`) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`on` (`1`)** | **0.453** | 0.346 | 1.074 | 1.571 | 65-byte body sent **`+0.019 ms`** after 4-byte header (`results/nagle_linux_nodelay_on.pcap`) |
| **`off` (`0`)** | **44.091** | 44.039 | 45.053 | 48.063 | Server stalls **`+40.586 ms` / `+42.864 ms`** on Linux delayed ACK before Nagle releases body (`results/nagle_linux_nodelay_off.pcap`) |
