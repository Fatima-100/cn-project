# Scalable Online-Exam Server (CN Assignment 3)

Transport-layer design, load testing, and hardening of an online-exam server supporting 2,000 concurrent students across heterogeneous networks (NAT-ed campus lab, home broadband, mobile).

## Architecture Overview

- **V3 (`server_async.py`)**: Single-process `asyncio` server with SQLite-WAL group commit, per-socket keep-alive + application heartbeat, and layered NAT-aware admission limits (`limits.py`).
- **V1 (`server_threaded.py`)**: Thread-per-connection baseline sharing the same `protocol.py`, `session.py`, and `store.py` modules.
- **V2 (`server_pool.py`, optional)**: Bounded thread-pool server demonstrating worker starvation under persistent connections.
- **Lab Environment (`labnet/`)**: Isolated Docker Compose topology (`lab_net` behind NAT router, `hostel_net`, `mobile_net`, `server_net`, plus `tcpdump` sidecar and isolated attacker container).

## Repository Layout

```text
.
├── protocol.py           # Length-prefixed JSON framing & message codecs (Member B)
├── session.py            # Session tokens, state machine, idempotency, timer (Member B)
├── store.py              # SQLite-WAL persistence & group-commit writer (Member B)
├── limits.py             # NAT-aware connection/request admission & throttling (Member A)
├── metrics.py            # Counters, gauges, histograms, 1 Hz CSV & JSONL logs (Member C)
├── server_threaded.py    # V1 thread-per-connection baseline (Member B)
├── server_async.py       # V3 asyncio server (Member A)
├── server_pool.py        # V2 bounded thread pool, optional (Member C)
├── loadgen/              # Asyncio client & multi-process launcher (Member C)
├── labnet/               # Docker lab, tc netem profiles, capture scripts (Member A)
├── experiments/          # Experiment configs, runner scripts, analysis pipeline
├── docs/                 # Protocol spec, load model, analytical model, ethics
├── tests/                # Unit and correctness test suite (Member B / All)
└── results/              # Experiment outputs: results/<exp>/<config>/<seed>/
```

## Quick Start (Development)

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
ruff check .
pytest
```

## Git Workflow

- `main` is protected; open PRs from `feature/<taskID>-<short-name>`.
- Commit format: `<taskID>: <imperative summary>` (e.g., `A1: initialize repo skeleton`).
- Review triangle: **A reviews B**, **B reviews C**, **C reviews A**.
- Core logic (`server_*.py`, `store.py`, `session.py`, `limits.py`) is hand-written. Any AI use for boilerplate, tests, or scripts must be logged in [AI_USAGE.md](AI_USAGE.md).
