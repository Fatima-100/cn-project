# Viva Preparation — Member A (Task S5)

## My modules (Infrastructure, Docker Lab, `limits.py`, `server_async.py`, E2/E4/E7)

1. **Why did we choose a single-process `asyncio` server (V3) over thread-per-connection (V1)?**
   With 2,000 persistent exam connections, V1 spawns 2,000 OS threads (high stack memory, context-switch overhead, and thread-creation stalls during start-of-exam bursts). V3 multiplexes all 2,000 sockets on one event loop using `epoll`, keeping memory and CPU overhead low while offloading durable SQLite commits to Member B's single writer thread via `Future`s.
2. **How does `server_async.py` preserve durability while staying non-blocking?**
   When a client sends `SAVE` or `SUBMIT`, `server_async.py` calls `store.save(...)` / `store.mark_submitted(...)`, which returns a `concurrent.futures.Future`, and awaits `asyncio.wrap_future(fut)`. The event loop serves other connections while the writer thread batches and commits the transaction, and `ACK` is sent **only after** the `Future` completes.
3. **Why does `limits.py` use a loose per-IP cap (300) before login instead of a strict per-IP cap?**
   In a university exam lab (`lab_net`), 100+ legitimate students sit behind one NAT router (`10.10.40.2`). A strict per-IP cap or rate limit would cause collateral damage and block honest students. Instead, we enforce a loose pre-login per-IP cap (300) and apply strict token buckets per authenticated `session` and per `student_id`.
4. **What is the priority shedding rule in `limits.py`?**
   Under overload (active connections ≥ 85% of the global cap), new `LOGIN` attempts are shed first with `BUSY {retry_after_ms}`. `SUBMIT` and `RESUME` are **never** shed (`NEVER_SHED_TYPES`), even if a session's token bucket is empty, so students can always reconnect or submit their final exam.
5. **How does `server_async.py` defend against slow-client (hold-open) attacks?**
   Every newly accepted socket has a strict `pre_login_timeout_s` (10 s). If the client does not complete `LOGIN` or `RESUME` before the deadline, the server sends `ERR {code: PRE_LOGIN_TIMEOUT}` and closes the socket, reclaiming the FD and connection slot.
6. **What TCP socket options does `server_async.py` configure and why?**
   - `TCP_NODELAY` (switchable): disables Nagle's algorithm to avoid ~40 ms Linux delayed-ACK stalls on small request/reply frames (Item 5).
   - `SO_KEEPALIVE` with `TCP_KEEPIDLE=60`, `TCP_KEEPINTVL=10`, `TCP_KEEPCNT=3` (90 s dead-peer detection) plus Linux `TCP_USER_TIMEOUT=30000 ms` to detect silently dropped mobile peers.
   - Configurable `listen(backlog)` (Item 1).
7. **What happens when the listen accept queue (`min(backlog, somaxconn)`) overflows in E2?**
   Completed handshakes cannot enter the accept queue, so the kernel drops final `ACK`s (incrementing `TcpExtListenOverflows` and `TcpExtListenDrops` in `nstat`). Clients hit exponential SYN retransmission backoff (~1 s, 3 s, 7 s), creating multi-second tail spikes in login latency.
8. **Does lowering `net.ipv4.tcp_fin_timeout` shorten `TIME_WAIT` on Linux (E4)?**
   No. On Linux, `TCP_TIMEWAIT_LEN` is hardcoded to **60 s** (RFC 9293 $2 \cdot \text{MSL}$); `tcp_fin_timeout` governs `FIN-WAIT-2`, not `TIME_WAIT`. We verified this empirically in E4 (`tcp_fin_timeout=5` still leaves closed sockets in `TIME_WAIT` past 10 s). Persistent connections eliminate `TIME_WAIT` churn altogether.
9. **How do SYN cookies (`net.ipv4.tcp_syncookies=1`) help during a SYN flood (E7), and what is the trade-off?**
   When the SYN queue fills, the kernel encodes handshake state into the server's ISN instead of allocating a `SYN-RECV` entry, allowing legitimate clients to complete handshakes (RFC 4987). The trade-off is that TCP options like window scaling and SACK are lost for cookie-completed connections.
10. **How did you guarantee attack tooling in E7 cannot affect external networks?**
    All lab networks disable bridge masquerading, every container strips its default route on startup, and `labnet/preflight_isolation.sh` checks that no default route exists and `1.1.1.1`/`8.8.8.8` are unreachable — aborting `exam_attacker` and `e7_security.py` immediately if any external route is detected.

## Other members' modules (B and C)

11. **(B) How does `protocol.py` handle partial TCP reads and oversize frames?**
    `FrameDecoder` buffers incoming bytes until it has the 4-byte big-endian length header, immediately rejects any length > 64 KB (`ProtocolError`) before buffering the body, and yields complete UTF-8 JSON frames as they arrive.
12. **(B) How does `store.py` guarantee zero lost or duplicated answers on crash or retry?**
    SQLite runs in `WAL` mode with `synchronous=FULL` and `UNIQUE(session, qid)`. Saves use `ON CONFLICT DO UPDATE ... WHERE excluded.seq > answers.seq` so duplicate or stale retries are idempotent, and `ACK` is sent only after the durable commit finishes.
13. **(B) How does `session.py` keep the exam timer accurate across restarts and clock jumps?**
    It persists an absolute deadline (`deadline_epoch`) for crash recovery and computes remaining time at runtime with `time.monotonic()` so NTP/system-clock adjustments cannot add or remove exam time.
14. **(C) Why does `loadgen/launcher.py` bind multiple source IPs/containers and run a null-server validation?**
    A single client IP has only ~28,232 ephemeral ports and bounded CPU/FD capacity; spreading load across multiple source hosts avoids client-side port exhaustion, and the null-server check proves the generator is not the bottleneck.
15. **(C) How does `experiments/process.py` quantify variability and fairness across runs?**
    It aggregates 5 independent random seeds using mean and 95% confidence intervals (Student's $t = 2.776$ for $n = 5$), p95/p99 tail latencies, and Jain's fairness index across heterogeneous client groups.
