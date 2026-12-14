# Third-Party Libraries and Tools

| Package / Tool | Version / Source | License | Used In | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| Python standard library (`asyncio`, `sqlite3`, `socket`, `json`, `secrets`, `struct`) | Python 3.11+ | PSF | All modules | Core networking, persistence, serialization |
| `PyYAML` | `>=6.0` | MIT | `experiments/`, `loadgen/` | Experiment configuration parsing |
| `pytest` / `pytest-asyncio` | `>=8.0` / `>=0.23` | MIT / Apache-2.0 | `tests/`, CI | Automated unit and correctness testing |
| `ruff` | `>=0.6` | MIT | CI | Linting and import/style checks |
| Docker / Docker Compose | Host runtime | Apache-2.0 | `labnet/` | Isolated multi-network testbed |
| `iproute2` (`tc`, `ss`, `nstat`), `tcpdump`, `iperf3`, `sysstat` (`pidstat`) | Linux container packages | GPL-2.0 / BSD | `labnet/` | Path emulation and kernel/packet evidence capture |
| `hping3`, `scapy` | Attacker container only | GPL-2.0 | `labnet/` (isolated E7 only) | Controlled SYN-flood and slow-client hardening tests |
| `psutil` | `>=5` (E1 only, optional) | BSD-3-Clause | `experiments/e1_concurrency.py` | Server CPU, memory, thread and handle sampling during E1 |
| `matplotlib` | `>=3.8` | Matplotlib (PSF-based) | `experiments/process.py` | Result plots (CDFs, scaling and bar charts); optional, skipped if missing |
