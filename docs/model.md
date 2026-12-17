# Capacity model and quantitative comparisons

The executable calculations are in `experiments/capacity_model.py`; generate `report/generated/model.json`. This replaces the previous model, retained in `docs/model_legacy.md` for provenance. Historical measurements are explicitly separated from current implementation verification.

## 1. Arrival and queue sizing

For N=2,000 arrivals over T=10 seconds, lambda=N/T=200 connections/s. Over 60 seconds it is 33.33/s. Under an assumed mean handshake residence of 35 ms, mean half-open occupancy is lambda*W=7. This is a mean occupancy estimate, not a safe worst-case queue size.

A backlog of 128 fills after a 128/200=0.64 second accept-loop stall at the average burst rate. Effective accept capacity also depends on the actual somaxconn and the listener. The existing captures show zero listen overflows/drops in their tested conditions. They therefore do not prove that a backlog increase prevented overflows. The new matrix tests requested/effective settings and records counters before and after each configuration.

Keep SYN-queue residence separate from completed-handshake accept-queue residence. A completed client connect does not guarantee timely application LOGIN. E2 now reports TCP connect, LOGIN RPC, and total login-completion latency separately.

## 2. Mean request occupancy: Little's Law

Use L=lambda*W with a **mean** response time measured over a matching stable observation window. A p50 or p99 cannot replace mean W. The previous calculation used a 4-second median to infer 1,600 queued requests; that inference is withdrawn.

At steady state, 2,000 students saving every 30 seconds offer 66.67 SAVE/s. A measured same-window mean of W milliseconds would imply L=66.67*W/1000. W and observed request occupancy must be sampled in the same run; the current historical archive does not contain this complete comparison, so it remains NOT MEASURED.

For finite synchronized deadline bursts, use a time-varying backlog/drain analysis or a complete finite-workload observation window. Do not apply a stationary finite mean formula to an unstable overloaded queue. For connections, 2,000 people arriving over 10 seconds and staying 20 seconds can have a peak of 2,000, not the 4,000 implied by treating the short arrival window as a stationary population.

## 3. Server capacity and batching

The historical Windows fsync benchmark is `data/fsync_bench.json`. One-row SQLite commits averaged 2.1187 ms, giving a benchmark service rate near 472 commits/s. This benchmark is not the Linux deployment service rate.

M/M/1 predicts mean W=1/(mu-lambda) only when lambda<mu and the assumptions are appropriate. The script computes steady SAVE demand, 400 deadline SUBMIT/s, and their overlap. Its inputs and results are saved as JSON. Independent service rate measurement must precede prediction; a service rate fitted to observed latency must be labelled fitted, not predictive validation.

Group commit is a bulk-service system. A ten-row microbenchmark yields about 3,318 rows/s from a 3.014 ms batch, but it does not establish real-server sustainable throughput. Batching waits, variable batch size, Python scheduling, session persistence and generator contention all matter. Do not insert a rows/s bulk-service capacity into M/M/1 without explaining that approximation.

Compare predictions with measured mean latency as load rises, measured queue/in-flight counts, batch sizes and commit duration. State where synchronized arrivals, non-exponential service and sharing the machine violate the model. Current loopback E3 verification is separate from the historical Linux transport captures.

## 4. TIME_WAIT: finite bursts and port budget

For constant rate R sustained for at least a TIME_WAIT lifetime H, N_TW is approximately R*H. For a shorter burst lasting B, the corresponding finite-burst estimate is R*min(B,H). Thus 400 closes/s for 5 seconds creates about 2,000 sockets, not 24,000 unless the workload persists much longer.

The E4 short-lived worker opens one LOGIN connection plus 30 RPC connections per client. With 100 clients, the expected number of active closes is **100*(30+1)=3,100**, not 3,000. The five archived measurements average about 3,097.2, a close quantitative match. Poll timing and sockets not yet in TIME_WAIT can explain small differences but must not be asserted as isolated causes without a trace.

The captured E2 environment reports the actual range 32768-60999: 28,232 ports. With a 60-second lifetime and no applicable reuse, an illustrative steady per-source/destination-tuple budget is 28,232/60=470.53 connections/s. The baseline configuration file proposes a different range (10240-65535); it is not evidence that that range was applied. Always use each run's actual settings and account for multiple source IPs/destinations, active closer and applicable reuse behavior.

E4 provides evidence of reduced connection churn, not demonstrated port exhaustion: its archived EADDRNOTAVAIL count is zero. The empirical fin_timeout test retained 30/30 TIME_WAIT sockets at 11 seconds despite fin_timeout=5; retain that observation and its kernel context. Do not generalize FIN-WAIT-2 tuning to TIME_WAIT lifetime.

## 5. Simplified SYN-loss delay

For independently lost SYNs with probability p on every attempt, first retry delay 1 second and doubling retry intervals, extra expected delay in the unbounded simplified model is sum(p^k*2^(k-1), k>=1)=p/(1-2p), for p<0.5. At p=0.02 it is about 20.83 ms. This is an expectation, not a p99.

The latency after one, two and three failed attempts follows cumulative retry delays 1, 3 and 7 seconds under those assumptions. Use the captured kernel retry schedule, not an assumed schedule, in the final comparison. Loss of SYN-ACKs and correlated path loss require an effective/extended model. A latency bucket alone is not a packet-level retransmission count.

## 6. Dead-peer detection

For the tested keepalive parameters, an approximate worst-case prediction is 60+10*3=90 seconds. The archive contains an actual server-side keepalive measurement of 92.59 seconds, plus three five-second idle-timeout trials near 5.54 seconds. The old statement that no kernel keepalive trial was performed is withdrawn.

These counts are fewer than the required five repetitions/configuration. They cannot support a five-seed claim. Detection has kernel timer and polling effects; their individual contribution has not been isolated. The read-timeout test detects idle silence; do not label it proof that an application heartbeat exchange ran every five seconds unless the client/server settings and trace show that exchange.

When measuring kernel keepalive, increase the application timeout and disable competing user-timeout behavior so it is not masked. For heartbeat/idle measurement, record the actual heartbeat interval, timeout, missed-heartbeat policy and traffic cost. Document NAT mapping assumptions rather than declaring every NAT has the same idle lifetime.

## 7. Evidence required to close the model gate

- Same-window mean latency, arrival rate and observed occupancy for Little's Law.
- Independently measured service-rate assumptions and response curves for capacity.
- Actual queue settings and measured occupancy/drop deltas for arrival sizing.
- Active closer, actual port range and finite workload duration for TIME_WAIT.
- Packet evidence for the retry schedule and loss interpretation.
- Five trials per claimed detection configuration with actual timer settings.

A missing comparison is labelled NOT MEASURED. It is never replaced with a fitted or invented observation.
