# Current implementation: viva supplement

Use this alongside `DEMO.md`, the final report and the actual raw results. Earlier member notes contain historical measurements. Review the code before answering in your own words; these notes do not establish an individual's contribution.

**Why discard a connection after a recovery timeout?** TCP preserves byte order but does not identify which application request a reply belongs to. The client sends one RPC at a time. A late RESUME_OK or replay ACK can still arrive after its timeout. Reusing that stream can mistake the late reply for the next SAVE/SUBMIT response. The corrected client closes the stream, reconnects, resumes and retries with the same sequence within a bounded budget. Tests exercise both RESUME and replay timeouts.

**Why move a cache lookup to a worker thread?** `SessionManager.lookup()` and `remaining()` take the same mutex used while another student's session is committed. The lookup itself is small, but acquiring that mutex can wait for disk I/O. Doing so on the asyncio event loop stalls every connection. V3 now moves session reads and SQLite reads off-loop as well as session persistence. The regression holds the persistence mutex and verifies that unrelated event-loop work still runs.

**What makes an ACK durable?** SAVE and SUBMIT await the SQLite writer's commit future. WAL plus FULL synchronization defines the tested durable boundary; the server never reports success just because work entered the queue. Queue-full work receives BUSY. The crash tests verify acknowledged state after a hard process restart; they do not simulate arbitrary hardware/firmware failure.

**Why is the submission ledger authoritative?** The answer-store transaction atomically finalizes the session. The session manager's final state is then cached without a redundant second fsync. Startup reconciles that cache from the durable ledger. A crash between those steps cannot reopen a finalized exam. The writer also prevents a concurrent late SAVE from changing finalized answers.

**Why return held sequences per question?** A single maximum sequence does not prove every earlier question exists. RESUME returns held `(qid, seq)` pairs. The client compares each question's latest intended answer with that state and resends missing versions using the same sequence. Repeating a SAVE or SUBMIT is idempotent.

**Why can V2 fail with persistent sessions?** Each connected student occupies one of the 64 workers. Later connections can complete a TCP handshake while waiting for a worker, then time out at application login. V1 spends a thread per connection; V3 multiplexes sockets but must keep blocking work off-loop. Use E1's actual failures, CPU, RSS and FD measurements to compare them.

**How does the design account for NAT?** Before login, admission uses a generous IP budget. After authentication, the normal policy releases the IP connection slot and applies limits to the session. E7 compares this with a strict retained IP cap. Explain both the abuser's BUSY count and legitimate students' failures; neither measure alone establishes a good policy. Synthetic experiment rates differ from deployment defaults and are recorded explicitly.

**What do the timeout experiments establish?** The five-second idle setting is a diagnostic comparison, not the recommended mobile read timeout. The normal read timeout is 90 seconds; pre-login timeout is 10 seconds. Keepalive uses idle 60 seconds, interval 10 and three probes, giving an approximate 90-second bound with kernel/polling effects. The kernel trial disables competing user timeout so it measures the intended mechanism. Read the actual five-run detection intervals from the report.

**What does the deadline barrier do?** E3 finishes preparation before starting the final five-second submission window. Readiness, real attempt offsets, late attempts, failed clients and the last ACK are all recorded. A low successful-request p99 cannot substitute for acknowledging all 2,000 submissions within ten seconds.

**Why are some baselines allowed to fail?** The assignment asks for comparisons and justified decisions, and permits explained target adjustments. A deliberately limited worker pool or expensive flush policy may degrade. Keep those failures, explain their cause and recommend from the measured trade-offs. Never rewrite a result to make a target appear met.

**What is the difference between E1 and E6?** E1 isolates concurrency on loopback with server and generator sharing the constrained container. E6 uses the actual routed campus/broadband/mobile containers, 50/30/20, with arrivals over 60 seconds and five paced saves during each client's accelerated 20-second activity window. This is not a claim that 2,000 E6 clients were simultaneously active throughout a long exam.

**How is fairness calculated?** E6 uses acknowledged saves per actual elapsed client time. Failed clients' delivered progress remains included and zero progress counts as zero. Compare Jain's index within comparable paths; different bandwidth/delay groups have different budgets. Report failures alongside latency and fairness.

**What does the TIME_WAIT evidence show?** The client actively closes the per-request connection. With 100 clients and 30 heartbeat RPCs each, short-lived mode also creates 100 login connections: 3,100 expected closes. Count newly observed socket tuples, since old TIME_WAIT entries can expire during a run. The ordinary wide-port-range test and the controlled 128-port exhaustion probe answer different questions. `tcp_fin_timeout` concerns FIN-WAIT-2 and did not shorten the measured TIME_WAIT lifetime.

**Why does the SYN schedule differ from 1, 3, 7 seconds?** Those cumulative delays assume doubling intervals. The tested kernel exposes linear active-SYN retries first. The supplemental loopback capture records the early intervals; the remaining model schedule comes from the kernel documentation. Distinguish active SYN and passive SYN-ACK retransmission. Latency buckets alone are not packet-level retransmission counts.

**What does the capacity model prove?** Independent actual-writer calibration supplies a disk-service input. A disk-only M/M/1 approximation omits network, session I/O, CPU contention and batching waits. Group commit is bulk service. Matching mean dispatch latency and integrated occupancy over a complete workload checks finite-window Little's Law; it does not independently prove stationary queue assumptions. Explain where prediction and observation differ.

**How should five repetitions be reported?** The report uses a mean and 95% Student-t interval over five run-level measurements. A mean of five p99 values is not a pooled request p99. Distinguish completed experiments, successful clients, correctness outcomes and performance-target passes.

**What must each member explain honestly?** Their actual changes, review and understanding, with genuine commit/contribution evidence. `AI_USAGE.md` declares generated core code. The instructor decides whether this satisfies the separate group-written-core requirement. Do not claim that these notes, passing tests or an edited attribution sentence resolve that requirement.
