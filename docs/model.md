# Analytical Model (Tasks A11 & C11)

This document records Member A's transport-layer analytical calculations (items 1, 4, and 5) and Member C's queueing, Little's Law and dead-peer calculations (§2, §3, §6) so predictions and measured values sit side by side.

---

## 1. SYN Queue and Accept Queue Sizing (Member A — A11)

### Arrival Rate During Start-of-Exam Burst (E2)
For $N = 2{,}000$ students arriving over window $T$:
- **10 s burst:** $\lambda_{10} = \frac{2000}{10} = 200\text{ conn/s}$
- **60 s ramp:** $\lambda_{60} = \frac{2000}{60} \approx 33.3\text{ conn/s}$

### SYN Queue Occupancy (Half-Open `SYN-RECV` Sockets)
By Little's Law, the expected number of concurrent half-open handshakes in the SYN queue is:

$$L_{\text{SYN}} = \lambda \cdot \overline{\text{RTT}}$$

Using the heterogeneous group mix (50% campus @ 4 ms RTT, 30% broadband @ 30 ms RTT, 20% mobile @ 120 ms RTT):

$$\overline{\text{RTT}} = 0.50(0.004) + 0.30(0.030) + 0.20(0.120) = 0.002 + 0.009 + 0.024 = 0.035\text{ s (35 ms)}$$

- Steady average SYN queue under 10 s burst: $L_{\text{SYN}} = 200 \times 0.035 = 7$ slots.
- **Peak with mobile loss/retransmissions and micro-bursts (10× burst factor + 3 s SYN-ACK wait):** up to $\sim 200 \times 3 = 600$ slots.
- **Sizing recommendation:** set `net.ipv4.tcp_max_syn_backlog = 4096` and `net.core.somaxconn = 4096` with `listen(backlog=1024..4096)` so neither the SYN queue nor the accept queue overflows during a 10 s exam-start burst or transient event-loop stall.

### Accept Queue Overflow Condition
If the application pauses for $\Delta t$ (e.g., GC, disk flush, or thread creation in V1) while accepting connections, the accept queue accumulates $\lambda \cdot \Delta t$ completed handshakes. With `backlog = 128` (`somaxconn = 128`), a stall of just:

$$\Delta t_{\text{overflow}} = \frac{128}{200} = 0.64\text{ s}$$

overflows the accept queue, incrementing `TcpExtListenOverflows` and `TcpExtListenDrops` (measured in E2).

---

## 4. `TIME_WAIT` Estimate and Ephemeral-Port Limit (Member A — A11)

### `TIME_WAIT` Count Under Short-Lived Connections (E4)
Per RFC 9293 §3.5, the active closer holds each closed 4-tuple in `TIME_WAIT` for $2 \cdot \text{MSL}$. On Linux, `TCP_TIMEWAIT_LEN` is hardcoded to **$60\text{ s}$** (and is **not** modified by `net.ipv4.tcp_fin_timeout`, which governs `FIN-WAIT-2`).

For a connection close rate $R$ (connections/s):

$$N_{\text{TW}} = R \times 60\text{ s}$$

### Ephemeral Port Exhaustion Limit
With the default Linux ephemeral port range `net.ipv4.ip_local_port_range = 32768 60999`:

$$P_{\text{ephem}} = 60999 - 32768 + 1 = 28{,}232\text{ ports}$$

To a single `(server_ip, 9000)` destination from one client IP (or one NAT gateway IP like `lab_net`'s `10.10.40.2`), the maximum sustainable short-lived connection rate without port reuse is:

$$R_{\max} = \frac{28{,}232}{60\text{ s}} \approx 470.5\text{ conn/s}$$

| Mode (2,000 students, 1 SAVE / 30 s) | Close Rate $R$ | Expected $N_{\text{TW}}$ | Ephemeral Port Risk |
| :--- | :---: | :---: | :--- |
| Short-lived (1 conn/req, steady) | $66.7\text{ conn/s}$ | $\sim 4{,}000$ | High under NAT / deadline spike |
| Short-lived (deadline spike: 2,000 in 5 s) | $400\text{ conn/s}$ | $24{,}000$ (or exhaustion) | **Exhausts 28,232 ports** when combined with retries/NAT |
| **Persistent connections (chosen design)** | $\approx 0\text{ conn/s}$ | $\approx 0$ (only on disconnects) | **Eliminated** |

---

## 5. Expected TCP Setup Delay Under SYN Loss (Member A — A11)

Linux uses exponential backoff for initial SYN retransmissions (RFC 6298 / Linux `TCP_TIMEOUT_INIT = 1 s`, `tcp_syn_retries = 6`):
- 0 losses: $\text{RTT}$
- 1 loss: $1\text{ s} + \text{RTT}$
- 2 losses: $1 + 2 = 3\text{ s} + \text{RTT}$
- 3 losses: $1 + 2 + 4 = 7\text{ s} + \text{RTT}$
- $k$ losses: $(2^k - 1)\text{ s} + \text{RTT}$

For independent packet loss probability $p$ on the SYN/SYN-ACK handshake (effective handshake loss probability $q = 1 - (1 - p)^2 \approx 2p$ for small $p$):

$$\mathbb{E}[T_{\text{setup}}] = \text{RTT} + \sum_{k=1}^{K} q^k (1 - q) (2^k - 1)$$

For $K = 6$ retries:

| Path Profile | One-Way Loss $p$ | Handshake Loss $q = 1-(1-p)^2$ | Base RTT | $\mathbb{E}[\text{Backoff}]$ | $\mathbb{E}[T_{\text{setup}}]$ | Tail (1-loss / 2-loss) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Campus | $0\%$ | $0.00\%$ | $4\text{ ms}$ | $0\text{ ms}$ | $4.0\text{ ms}$ | — |
| Broadband | $0.1\%$ | $0.20\%$ | $30\text{ ms}$ | $2.0\text{ ms}$ | $32.0\text{ ms}$ | $1.03\text{ s}$ / $3.03\text{ s}$ |
| Mobile | $2.0\%$ | $3.96\%$ | $120\text{ ms}$ | $42.9\text{ ms}$ | $162.9\text{ ms}$ | $1.12\text{ s}$ / $3.12\text{ s}$ |

Note that even at $2\%$ mobile loss, **~3.96% of clients** experience a $\ge 1.12\text{ s}$ setup delay (pushing p99 above $1\text{ s}$), and **~0.16%** experience $\ge 3.12\text{ s}$ — matching the discrete latency steps captured in E2.

---

## Comparison: Analytical Predictions vs. Measurements (Member A — E2, E4, E7)

| Metric | Model Prediction | Measured (Mean ± 95% CI, $n=5$) | Where Model Breaks / Notes |
| :--- | :---: | :---: | :--- |
| E2 `backlog=1024` listen drops | $0$ drops (queue $\gg L_{\text{SYN}}$) | `TcpExtListenOverflows = 0`, `Drops = 0` | Matches; small `backlog=128` overflows if app stalls $>0.64\text{ s}$ |
| E2 Mobile p99 connect latency (`2%` loss) | $\ge 1.06\text{ s}$ (1st SYN RTO + RTT) | **`1067.35 ± 17.77 ms`** (`2.1%` hit 1 s RTO) | Matches closely; client-side egress loss is one-way ($p=2\%$) vs symmetric ($q=3.96\%$) |
| E4 `short_lived` `TIME_WAIT` accumulation | $R \times 60\text{ s}$ (1 `TIME_WAIT` per closed request) | Real E4 (3,000 `HEARTBEAT` RPCs × 5 seeds): `short_lived` **`3,097.2 ± 4.2`** `TIME_WAIT` vs `persistent` **`57.4 ± 21.7`** (**54×** fewer) | Matches; `tcp_fin_timeout=5` did **not** shorten Linux's 60 s `TIME_WAIT` (`30/30` still active at $11\text{ s}$) |
| E4 `persistent` vs `short_lived` throughput | Persistent eliminates handshake/TW churn | **`1,540.0 ± 499.1`** vs **`714.3 ± 309.8`** req/s (~2.2× faster; `p95` `59.4 ms` vs `321.7 ms`, **5.4×** better) | Matches; persistent `TIME_WAIT` occurs only on final teardown |
| E7 Slow-client eviction (`pre_login_timeout_s=10`) | Evict 100% at $10{,}000\text{ ms}$ | **`200/200` evicted** at **`10,058.2 ± 54.5 ms`** | Matches within $0.6\%$ (event-loop scheduling overhead) |

---

---

## 2. Little's Law (Member C — C11)

Little's Law, $L = \lambda W$, holds for any stable system, whatever the arrival or service distribution. We apply it at two levels. Inputs are the E1 scenario (`experiments/configs/e1_concurrency.yaml`): $N$ clients arrive uniformly over 10 s, stay about 20 s, send one SAVE and one HEARTBEAT every 5 s each, then SUBMIT.

### 2.1 Connections in the server (start-of-exam burst)
- Arrival rate $\lambda = N / 10\text{ s}$ (200 conn/s at $N = 2000$); time in system $W \approx 20\text{ s}$ (exam) plus about 0.1 s setup.
- $L = \lambda W = 200 \times 20 = 4{,}000 > N$. The formula says more clients would be inside than exist, which means **the window is shorter than the session**: nobody leaves before the last one arrives (first leave at $t \approx 20\text{ s}$, last arrive at $t = 10\text{ s}$). So the peak is simply $L_{\max} = N$ persistent connections.
- For V1 (one thread per connection) this predicts $N + b$ threads, where $b$ is a small constant of service threads (main, store writer, metrics).

### 2.2 Requests in flight
- Request rate $\lambda_{\text{req}} = N\,(1/5 + 1/5) = 0.4N$, i.e. 800 req/s at $N = 2000$. Only SAVE (0.2$N$ = 400/s) touches the store.
- With group commit (10 ms window) the predicted mean commit latency is $W_{\text{save}} \approx w/2 + S \approx 5 + 3 = 8\text{ ms}$ (window wait plus one fsync, $S = 3.0\text{ ms}$ for a 10-row batch, `data/fsync_bench.json`). Then $L_{\text{save}} = 400 \times 0.008 \approx 3$ saves in flight, so the writer is far from saturated.
- Deadline spike (E3): 2,000 SUBMITs in 5 s is $\lambda = 400/s$. By the same law, a mean in-flight count $L = 400\,W$: with 8 ms commits $L \approx 3$, with a 4 s median wait (per-save mode, measured by B) $L \approx 1{,}600$ requests queued, i.e. almost every student is waiting at once.

| Quantity | Prediction | Measured (E1, mean ± 95% CI, $n = 5$) | Verdict |
| :--- | :---: | :---: | :--- |
| V1 peak threads, $N = 500$ | $N + b \approx 505$ | **504.4 ± 0.7** | Matches |
| V1 peak threads, $N = 1000$ | $\approx 1005$ | **1002.6 ± 1.9** | Matches |
| V1 peak threads, $N = 2000$ | $\approx 2005$ | **1999.2 ± 2.4** | Within 0.3% (1 Hz sampling, 5% of clients drop and reconnect) |
| V3 peak threads | constant (event loop + writer) | **6.0 at every $N$** | Matches: concurrency does not cost threads |

---

## 3. M/M/1 and M/M/c Latency Models (Member C — C11)

### 3.1 The store writer as an M/M/1 queue
Service rates come from B's fsync benchmark (`data/fsync_bench.json`, `data/bench_result.txt`): one answer per commit gives $\mu_1 = 1/2.12\text{ ms} = 472$ commits/s; batching 10 rows gives $\mu_{10} \approx 3{,}318$ answers/s; batching 100 gives about 32,630 rows/s. For arrival rate $\lambda$ the M/M/1 mean time in system is

$$W = \frac{1}{\mu - \lambda},\qquad \rho = \frac{\lambda}{\mu}$$

| Load | $\lambda$ (answers/s) | Per-save ($\mu = 472$): $\rho$, $W$ | Group commit ($\mu = 3{,}318$): $\rho$, $W$ |
| :--- | :---: | :---: | :---: |
| Steady, $N = 500$ | 100 | 0.21, 2.7 ms | 0.03, 0.3 ms (+ ~5 ms window wait) |
| Steady, $N = 1000$ | 200 | 0.42, 3.7 ms | 0.06, 0.3 ms (+ ~5 ms) |
| Steady, $N = 2000$ | 400 | 0.85, 13.9 ms | 0.12, 0.3 ms (+ ~5 ms) |
| Spike: SAVE + SUBMIT overlap | 800 | **1.7, unstable** | 0.24, 0.4 ms (+ ~5 ms) |

Prediction: per-save commit is stable only below 472 answers/s, so it should collapse during the deadline spike, while group commit keeps $\rho \le 0.25$ and the latency is dominated by the 10 ms window, not by queueing. This is the quantitative reason for choosing group commit.

### 3.2 Comparison with measurements, and where the model breaks

| Metric | Model | Measured | Notes |
| :--- | :---: | :---: | :--- |
| E3 spike, group commit, median SUBMIT | $\approx 8\text{–}13\text{ ms}$ | **29.5 ± 4.7 ms** (B, `docs/results_member_b.md`) | Model under-predicts by 2.5–4×. Probable causes: fixed overheads not in the model (Python event loop, client scheduling, the generator sharing the CPU) and Windows timer granularity of about 15.6 ms on the 10 ms window wait. The timer cause is a hypothesis, not tested. |
| E3 spike, per-save commit, median SUBMIT | $W = 13.9\text{ ms}$ if $\mu = 472$ (M/M/1, $\rho = 0.85$) | **3,995–4,566 ms** (p95 9–10 s) | **Model breaks badly.** The benchmark service rate is not the real one. Back-solving a fluid model (backlog grows at $\lambda - \mu_{\text{eff}}$) from the measured median gives $\mu_{\text{eff}} \approx 150$–200 commits/s, 2.4–3× below the micro-benchmark, because the benchmark has no thread hand-off, Python overhead or CPU contention from 2,000 clients. With $\mu_{\text{eff}} < \lambda = 400$ the system is overloaded ($\rho \approx 2$) and the steady-state formula does not apply at all. |
| E1 SUBMIT p95, V3, $N = 50 \to 2000$ | rises sharply only as $\rho \to 1$ | **39.1 → 45.7 ms (flat)** | Matches: with group commit $\rho$ stays low, so queueing does not grow with $N$ |
| E1 SUBMIT p95, V1, $N = 50 \to 2000$ | flat (same store) | **37.1 → 91.7 ms** | Model misses the cost of 2,000 runnable threads sharing the interpreter lock; this is CPU scheduling, not the store |

Assumption failures to state in the report: (i) fsync service time is almost deterministic, not exponential; the M/D/1 mean wait $W_q = \rho / (2\mu(1-\rho))$ halves the queueing part (for $\rho = 0.85$: 8.1 ms instead of 13.9 ms); (ii) arrivals are not Poisson (clients are synchronised by the deadline); (iii) the benchmark disk is a virtual disk, so fsync cost may differ from a real exam server (see S4 limitations); (iv) B's benchmark was run on B's machine, E1 on C's laptop.

### 3.3 M/M/c: pool size and CPU capacity
- **V1/V3 CPU.** Measured peak CPU in E1 at $N = 2000$ is 77% of one core for V1 and 108% for V3, at about 800 req/s plus the login burst. That is roughly 0.9–1.3 ms of CPU per request. V3's single event loop therefore approaches one core near $N \approx 2000$, and the model predicts the first latency knee for V3 here, not for V1 (which can use all cores, $c$ = number of cores).
- **E1 evidence.** V3's login p95 jumps from **6.1 ms at $N = 500$** to **819 ms at $N = 1000$ and 922 ms at $N = 2000$** (V1: 16–43 ms), while CPU rises from 65% to 83% to 108%. The E1 summaries rule out admission control and network retries: `busy = 0` and `retries = 0` for V3 at $N = 500$ and $N = 1000$, so `limits.py` did not reject anything and no connect or request timed out.
- **Likely cause (to be confirmed).** `server_async.py` calls `session_mgr.create()` directly inside the event loop (line 334). That method does a SQLite commit with `synchronous=FULL` (`session.py`), i.e. one fsync of about 2–4 ms (B's benchmark) that blocks every other connection on the loop. During the login burst the loop spends about $\lambda_{\text{login}} \times S = (N/10\text{ s}) \times 2\text{–}4\text{ ms}$ = 20–40% of its time on this at $N = 1000$ and 40–80% at $N = 2000$, on top of encoding and sending a 200 KB paper per login. V1 is not affected because each connection has its own thread and an fsync releases the interpreter lock. This arithmetic alone does not prove 800 ms (bursts and fsync spikes of 12–25 ms matter), so the claim to make in the report is "consistent with", not "caused by". **Test:** run the session creation in an executor (`await loop.run_in_executor(None, ...)`) and repeat E1 for V3; if login p95 at $N = 1000$ falls back to a few ms, the cause is confirmed.
- **V2 bounded pool (optional C10), prediction.** With persistent connections each worker is pinned for the whole 20 s session. Offered load is $a = \lambda S = 200 \times 20 = 4{,}000$ Erlangs against $c = 64$ workers, so $\rho = a/c \gg 1$ and the M/M/c delay formula (Erlang C) has no steady state: the 65th student waits for the first SUBMIT, about 20 s. This is why a pool only works with short, non-persistent requests.

### 3.4 Other E1 observations for the trade-off table (S3)
- Memory: V1 grew from 26.3 MB ($N$=100) to 94.2 MB ($N$=2000), about 36 KB per connection (thread stacks are mostly virtual memory, so resident size stays small). V3 grew from 34.5 MB to 179.9 MB, about 77 KB per connection (buffers, per-session state, limits). On this machine V1 is not worse in memory at 2,000 clients.
- Zero failed clients for both servers at all 5 sizes, 5 seeds each (40 runs). The advantage of V3 at this scale is predictable thread and handle count (6 vs about 2,000), not lower latency; the thread-per-connection cost model only turns against V1 well above 2,000 connections.

---

## 6. Dead-Peer Detection (Member C — C11)

Let a peer die at a uniformly random moment inside a heartbeat cycle of length $H$; the last packet from it was then $U \sim \text{Uniform}(0, H)$ seconds earlier, so $\mathbb{E}[U] = H/2$.

| Mechanism | Parameters | Detection time after peer death | Mean for $H = 15$ s |
| :--- | :--- | :--- | :---: |
| Kernel TCP keep-alive (`SO_KEEPALIVE`) | idle 60 s, 3 probes × 10 s | $60 + 10 \times 3 - U = 90 - U$ | **82.5 s** |
| Server read timeout, default | 90 s without any frame | $90 - U$ | **82.5 s** |
| Heartbeat with tight read timeout | timeout $= 3H$ (e.g. $H = 10$ s, 30 s) | $3H - U$ | **25 s** ($H = 10$) |
| `TCP_USER_TIMEOUT` | 30 s | at most 30 s, **only while the server has unacknowledged data** | $\le 30$ s |

Predictions: kernel keep-alive alone gives a **90 s** worst case regardless of the application heartbeat; an idle half-open connection (no data in flight) is not covered by `TCP_USER_TIMEOUT`. Tightening the application timeout to $3H$ with $H = 10$ s cuts the worst case to **30 s** at the cost of $(1/10 - 1/30) = 0.067$ extra heartbeat/s per client compared with the protocol's suggested 30 s heartbeat (about 133 req/s more at $N = 2000$, i.e. about 17% of the 800 req/s E1 request rate). A NAT idle-mapping timeout shorter than 60 s would kill the connection before the first keep-alive probe; heartbeats every $H \le 30$ s keep the mapping alive.

**Measured (E6, run by Member A):** with the server's idle read timeout set to 2 s, the application heartbeat mechanism detected a silent peer in **2.01-2.06 s**, as the formula $T - U$ predicts for a short timeout. The kernel keep-alive value of 90 s in this section is **analytical only**; E6 did not measure it, because a half-open connection with `SO_KEEPALIVE` needs 90 s per trial and no such run was made. So the experiment confirms the mechanism (detection time is governed by the timeout), not the 82.5 s and 25 s predictions for the default timeouts.

---

## Comparison: Predictions vs. Measurements (Member C summary)

| Item | Prediction | Measured | Match? |
| :--- | :---: | :---: | :---: |
| Peak connections = $N$ (Little) | $N + b$ | 1999.2 ± 2.4 threads at $N$=2000 (V1) | Yes |
| Group commit keeps $\rho$ low | latency flat in $N$ | V3 SUBMIT p95 39.1 → 45.7 ms | Yes |
| Per-save collapses at spike | unstable above 472/s | median 4.0–4.6 s (E3) | Yes (qualitatively); the magnitude needs $\mu_{\text{eff}}$ fitted |
| Per-save latency (numbers) | 13.9 ms | 4,000+ ms | **No** — see §3.2 |
| V3 login latency stays low | few ms | login p95 819–922 ms from $N$=1000 (V1: 16–43 ms) | **No**; blocking session commit on the event loop is the leading suspect (§3.3) |
| Dead-peer detection | $T - U$ for read timeout $T$ | 2.01-2.06 s for $T = 2$ s (E6); 90 s keep-alive not measured | Mechanism yes, default numbers untested |
