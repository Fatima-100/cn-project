# Analytical Model (Tasks A11 & C11)

This document records Member A's transport-layer analytical calculations (items 1, 4, and 5) and leaves designated sections for Member C's queueing and dead-peer calculations (items 2, 3, and 6) so predictions and measured values sit side by side.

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
| E4 `short_lived` `TIME_WAIT` accumulation | $R \times 60\text{ s}$ (hits port/bucket cap) | **`14,802 ± 3,217`** (hit `16,384` `tcp_max_tw_buckets` cap) | Kernel `tcp_max_tw_buckets=16384` caps `TIME_WAIT` before ephemeral port exhaustion; `tcp_fin_timeout=5` did **not** shorten `TIME_WAIT` (`30/30` still active at $11\text{ s}$) |
| E4 `persistent` vs `short_lived` throughput | Persistent eliminates handshake/TW churn | **`69,440`** vs **`1,341`** req/s (**~52×** faster) | Matches; persistent `TIME_WAIT` occurs only on final teardown |
| E7 Slow-client eviction (`pre_login_timeout_s=10`) | Evict 100% at $10{,}000\text{ ms}$ | **`200/200` evicted** at **`10,058.2 ± 54.5 ms`** | Matches within $0.6\%$ (event-loop scheduling overhead) |

---

## Sections Owned by Member C (Task C11)
- **§2 Little's Law** (steady state and deadline spike) — *Member C*
- **§3 M/M/1 and M/M/c latency model** — *Member C*
- **§6 Dead-peer detection** (`60 + 10 × 3 = 90 s` keep-alive vs application heartbeat) — *Member C*
