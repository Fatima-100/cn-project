# Scalable Online-Exam Server (CN Assignment 3)

This project was developed by our team—Fatima Sajid, Umm-e-Aimen, and Manahil Amin—with AI assistance documented in our [AI usage declaration](AI_USAGE.md).

Transport-layer design, load testing, and hardening of an online-exam server supporting 2,000 concurrent students across heterogeneous networks (NAT-ed campus lab, home broadband, mobile).

## Architecture Overview

- **V3 (`server_async.py`)**: Single-process `asyncio` server with SQLite-WAL group commit (`store.py`), per-socket keep-alive + `TCP_USER_TIMEOUT` + application heartbeat, and layered NAT-aware admission limits (`limits.py`).
- **V1 (`server_threaded.py`)**: Thread-per-connection baseline sharing the same `protocol.py`, `session.py`, and `store.py` modules.
- **V2 (`server_pool.py`, optional)**: Bounded thread-pool server demonstrating worker starvation under persistent connections.
- **Load Generator & Processing (`loadgen/`, `metrics.py`, `experiments/process.py`)**: Multi-process asyncio client generator with 1 Hz CSV / JSONL metrics and 5-seed 95% CI aggregation.
- **Isolated Docker Lab (`labnet/`)**: 4 bridge networks (`lab_net` behind NAT router `10.10.40.2`, `hostel_net`, `mobile_net`, `server_net`), `tc netem`/`tbf` path profiles, `tcpdump` sidecar sharing the server's network namespace, and isolated attacker container guarded by `preflight_isolation.sh`.

## Prerequisites

- **Python 3.11+** (tested on 3.11 Ubuntu CI and 3.13 Windows)
- **Docker + Docker Compose v2** (Linux or Docker Desktop/WSL2 with `sch_netem` / `sch_tbf` support; verify with `bash labnet/check_netem.sh`)

## Quick Start (One-Command Local Verification)

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
ruff check .
pytest -v
```

## Running the Isolated Docker Lab & Experiments

```bash
# 1. Start the isolated multi-network lab (router + NAT, V3 server, tcpdump sidecar, 3 client groups)
make lab-up

# 2. Apply a path profile (campus | broadband | mobile | clear)
docker exec exam_client_mobile bash /app/labnet/apply_profile.sh eth0 mobile

# 3. Run reproducible 5-seed experiments (E1, E2, E3, E4, E5, E7 + aggregation)
./run_all.sh all        # or: ./run_all.sh e2 | e4 | e7 | e1 | e3 | e5 | process

# 4. Run the live crash-and-recovery demo (Task B11 / S7)
python demo/live_demo.py

# 5. Stop and remove all lab containers and networks
make lab-down
```

## Expected Outputs

| Deliverable / Artifact | Location |
| :--- | :--- |
| Raw experiment runs & pcaps (gitignored) | `results/<exp>/<config>/<seed>/` |
| Aggregated 5-seed tables (95% CI) & figures | `results/<exp>/_processed/` |
| Member A results, model, report, viva, contribution | `docs/results_member_a.md`, `docs/model.md`, `docs/report_member_a.md`, `docs/viva_member_a.md`, `docs/contribution_member_a.md` |
| Member B protocol spec, results, report, viva, contribution | `docs/protocol.md`, `docs/test_results_member_b.md`, `docs/report_member_b.md`, `docs/viva_member_b.md`, `docs/contribution_member_b.md` |
| Ethics undertaking & AI/third-party declarations | `docs/ETHICS.md`, `AI_USAGE.md`, `THIRD_PARTY.md` |

## Git Workflow

- `main` is protected; open PRs from `feature/<taskID>-<short-name>`.
- Commit format: `<taskID>: <imperative summary>` (e.g., `A8: add E2 burst runner`).
- Review triangle: **A reviews B**, **B reviews C**, **C reviews A**.
- All AI assistance is logged in [AI_USAGE.md](AI_USAGE.md); third-party tools/packages are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
