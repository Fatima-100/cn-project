# Contribution Statement: Member A (Task S6 / D6)

**Name:** Fatima Sajid (`@Fatima-100`)  
**Role:** Tech Lead and Infrastructure (~40% share)

| Task | What I did | Evidence |
| :--- | :--- | :--- |
| A1 | GitHub repo setup, folder layout, shared API stubs, `pyproject.toml`, `.gitignore`, `README.md`, `AI_USAGE.md`, `THIRD_PARTY.md`, PR template, `CODEOWNERS` | Repo root, `.github/` |
| A2 | GitHub Actions CI running `ruff` and `pytest` on every push/PR | `.github/workflows/ci.yml` |
| A3 | Isolated Docker lab (`Dockerfile.server/client/router/attacker`), 4 networks, NAT router (`MASQUERADE` for `lab_net`), `tcpdump` sidecar, `Makefile` | `labnet/docker-compose.yml`, `labnet/Dockerfile.*`, `labnet/router_entrypoint.sh`, `Makefile` |
| A4 | `tc netem`/`tbf` path profiles (`campus`, `broadband`, `mobile`), verification script, Day-1 `sch_netem` kernel check, isolation preflight | `labnet/apply_profile.sh`, `labnet/verify_profile.sh`, `labnet/check_netem.sh`, `labnet/preflight_isolation.sh` |
| A5 | Evidence capture tooling (`ss -s`, `ss -ti`, `nstat`, `/proc/net/sockstat`, `pidstat`, FD/`TIME_WAIT` CSV, `tcpdump`), environment snapshot, sysctl baseline | `labnet/capture.sh`, `labnet/env_report.sh`, `labnet/sysctl.baseline.conf` |
| A6 | NAT-aware admission control & rate limiting (`limits.py`): global cap, loose per-IP cap, per-session token bucket, one-conn-per-session, login throttle, priority rule (`SUBMIT`/`RESUME` bypass session throttling; hard resource bounds still apply) + unit tests | `limits.py`, `tests/test_limits.py` |
| A7 | V3 single-process `asyncio` server (`server_async.py`): keep-alive/user-timeout/nodelay/backlog options, pre-login & idle timeouts, group-commit `Future` ACK wait, `BUSY` shedding, graceful shutdown + integration tests | `server_async.py`, `tests/test_server_async.py` |
| A8 | E2 start-of-exam burst experiment runner, configs, 5-seed Docker lab runs, and SYN RTO evidence | `experiments/e2_burst.py`, `experiments/configs/e2_*.yaml`, `docs/results_member_a.md` |
| A9 | E4 `TIME_WAIT` & connection reuse experiment, 5-seed runs, and empirical Linux `tcp_fin_timeout` check | `experiments/e4_timewait.py`, `experiments/configs/e4_timewait.yaml`, `docs/results_member_a.md` |
| A10 | E7 isolated security hardening experiment (slow-client eviction, isolated SYN flood, NAT fairness) + preflight enforcement | `experiments/e7_security.py`, `experiments/configs/e7_security.yaml`, `docs/results_member_a.md` |
| A11 | Analytical model calculations for queue sizing, `TIME_WAIT`/ephemeral-port limit, and SYN-loss setup delay compared against measurements | `docs/model.md` |
| A12 | Reproducible end-to-end runner script `run_all.sh` and `README.md` | `run_all.sh`, `README.md` |
| A13 | Report draft sections (§2 items 1/2/3/8 citing RFC 9293 & 4987, §8 security & NAT side effects, §10 ethics, S4 limitations, lessons) + Linux Item 5 Nagle/delayed-ACK pcap capture for Member B | `docs/report_member_a.md`, `docs/ETHICS.md`, `docs/results_member_a.md` |
| A14 | Integration lead, PR/CI maintenance, `v0.1` baseline release tag | Git history & tags |
| S5 | Viva preparation Q&As (10 own + 5 teammates') | `docs/viva_member_a.md` |

All AI assistance is transparently declared in [AI_USAGE.md](../AI_USAGE.md).
