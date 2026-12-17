# Report Draft Sections — Member A (Task A13 & S4)

**Member:** Fatima Sajid. **Roll number:** SP25-BSE-041. **Section:** B.

*Ready for peer review and integration into the final report (`report/`) by Member C (Task C12).*

---

## §2 Transport-Layer Background (Items 1, 2, 3, 8)

### Item 1 & 2: Listen Backlog, SYN Queue, and SYN Retransmissions
When a TCP server calls `listen(fd, backlog)`, Linux maintains two distinct kernel queues per listening socket (RFC 9293 §3.5):
1. **SYN queue (incomplete connection queue):** holds half-open `SYN-RECV` requests awaiting the client's final `ACK`. Its size is bounded by `net.ipv4.tcp_max_syn_backlog` (and `somaxconn`). Under SYN floods or extreme start-of-exam bursts, enabling **SYN cookies** (`net.ipv4.tcp_syncookies=1`, RFC 4987 §3.6) encodes minimal state into the initial sequence number (ISN) so the server can continue completing handshakes without exhausting kernel memory — at the trade-off of losing TCP options such as window scaling and SACK when cookies trigger.
2. **Accept queue (completed connection queue):** holds fully established connections waiting for the application to call `accept()`. Its capacity is `min(backlog, net.core.somaxconn)`. When full, incoming final `ACK`s are dropped (`TcpExtListenOverflows` / `TcpExtListenDrops`), forcing clients into exponential SYN retransmission backoff (~1 s, 3 s, 7 s per RFC 6298), which directly manifests as multi-second tail spikes in E2.

### Item 3 & 8: `TIME_WAIT`, Ephemeral Port Exhaustion, and Connection Reuse
Per RFC 9293 §3.5, the endpoint that initiates active TCP close enters `TIME_WAIT` for $2 \cdot \text{MSL}$ to (a) ensure the peer receives the final `ACK` and (b) prevent delayed duplicate segments from corrupting a reincarnated 4-tuple. On Linux, `TCP_TIMEWAIT_LEN` is hardcoded to **60 seconds**; a common operational misconception is that lowering `net.ipv4.tcp_fin_timeout` shortens `TIME_WAIT`, whereas it actually governs `FIN-WAIT-2`.

Under a naive one-connection-per-request model, high request rates or a 2,000-student deadline spike rapidly accumulate tens of thousands of `TIME_WAIT` sockets and exhaust the default 28,232 ephemeral ports (`32768–60999`), causing `EADDRNOTAVAIL` failures — especially severe behind a campus NAT gateway where 100+ students share one public IP. **Persistent TCP connections** (Item 8) with application heartbeats and `RESUME` eliminate connection churn entirely, reducing `TIME_WAIT` to near zero during steady-state exams.

---

## §8 Security Hardening and NAT Side Effects

An online exam faces three primary transport/application availability threats:
1. **SYN Flood (RFC 4987):** Spoofed `SYN` packets fill the SYN queue and block legitimate logins. Enabling `net.ipv4.tcp_syncookies=1` with `tcp_max_syn_backlog=4096` preserves legitimate login availability under flood, with the known trade-off that SYN-cookie connections cannot negotiate TCP window scaling or timestamps while the queue is saturated.
2. **Slow-Client (Hold-Open) Attack:** Attackers open TCP connections and never authenticate, tying up file descriptors and worker threads (fatal to V1's thread-per-connection model). V3 (`server_async.py`) enforces a strict `pre_login_timeout_s` (10 s) and closes unauthenticated sockets with `ERR {code: PRE_LOGIN_TIMEOUT}`, keeping FD usage bounded.
3. **Request Flooding & NAT Side Effects:** Strict per-IP rate limits or low per-IP connection caps cause severe **collateral damage** to a campus exam lab (`lab_net`) where 100+ legitimate students appear behind a single NAT IP (`10.10.40.2`). Our layered `limits.py` design avoids this by combining:
   - a **global connection cap** ($1.5\times$ expected load = 3,000),
   - a **loose pre-login per-IP cap** (300) so a 100-student NAT lab is never blocked,
   - **per-session token buckets** and **one-connection-per-session** enforcement after authentication,
   - **per-student login throttling**, and
   - **priority shedding** that returns `BUSY {retry_after_ms}` to new `LOGIN` attempts first under overload while **never shedding `SUBMIT` or `RESUME`**.

---

## §10 Ethics, Limitations (Task S4), and Lessons Learned

### Ethics and Safe Lab Isolation
All security and stress experiments (E7, including `hping3` / `scapy`) are strictly confined to our isolated Docker topology (`labnet/docker-compose.yml`). Bridge masquerading is disabled, default routes are stripped from every container, and `labnet/preflight_isolation.sh` refuses to start the attacker container if any route to the public internet exists. All team members have signed the ethics undertaking in `docs/ETHICS.md`.

### Limitations of Emulation vs. Real Exam Day (S4)
1. **Synthetic network paths (`tc netem`):** `netem` approximates average delay, jitter, and independent packet loss, whereas real campus Wi-Fi and cellular links exhibit bursty correlated loss, handovers, and shared-queue bufferbloat.
2. **Virtual disk `fsync` behaviour:** Running SQLite-WAL inside Docker on WSL2/virtualized storage may mask true physical NVMe/HDD `fsync` latency; B7's micro-benchmark documents this baseline explicitly.
3. **Synthetic client workload:** Load-generator students follow parameterized think-time and auto-save distributions rather than human reading/burst patterns (e.g., everyone reading a long question simultaneously).
4. **Single-host resource sharing:** Server, router, and load-generator containers share the host CPU/kernel scheduler, though container CPU/memory limits (`2 CPUs, 2 GB RAM` on `exam_server`) and C4's null-server validation bound generator overhead.

### Lessons Learned
- Running a **Day-1 kernel capability check** (`sch_netem`, `sch_tbf`, writable sysctls) prevented late-stage environment surprises; testing live also caught Docker Engine 29's `internal: true` `br_netfilter` cross-subnet drop behavior early.
- **Transport-layer correctness requires cross-layer design:** persistent connections solve `TIME_WAIT` (Item 3/8), `TCP_NODELAY` + group commit solve deadline-spike latency without sacrificing durability (Item 5), and NAT-aware per-session limits protect availability without penalizing campus labs.
