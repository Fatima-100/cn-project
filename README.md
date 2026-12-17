# Scalable online-exam server

For this deadline submission, read [SUBMIT_FIRST.md](SUBMIT_FIRST.md) first. The report names the sealed snapshot containing current-version measurements and states its actual coverage. `results/current` retains earlier baselines with their original source identities. Reproduce into a new root such as `results/reproduced` rather than overwriting supplied evidence.

A course project by Fatima Sajid, Umm-e-Aimen and Manahil Amin, with AI-assisted contributions declared in [AI_USAGE.md](AI_USAGE.md). The teacher's separate core-authorship constraint must be addressed honestly with the instructor.

## Current implementation

V1 is thread-per-connection, V3 is asyncio with off-loop session persistence and one bounded SQLite-WAL writer, and V2 demonstrates bounded-pool starvation. SAVE/SUBMIT ACK follows durable commit. Session deadlines survive restart. Strict field validation, per-question replay, atomic finalization, NAT-aware caps and bounded retry hints are implemented.

`server_async.py --max-pending-writes 1024 --shutdown-timeout 10` bounds persistence admission and drains accepted active operations before forced shutdown. SUBMIT/RESUME bypass session request throttling; hard connection/queue limits still apply. Queue-full work receives BUSY with a retry hint, not an early durable ACK.

## Install and check

Use Python 3.11+ in an activated virtual environment:

```bash
python -m pip install -e ".[dev,repro]"
python -m ruff check .
python -m pytest -q
```

See `evidence/verification.json` and the recorded test log for the verified count. Test success does not establish complete experiment coverage.

The corrected recovery experiment keeps usable connections on BUSY, honors retry hints, and preserves operation backoff across RESUME. See [the fix explanation](docs/RECOVERY_FIX.md) and the final cohort record in `output/recovery_fixed_status.json`. Selected non-E5 measurements retain their original source identities; `evidence/recovery_change_scope.json` proves that the server and other experiment drivers are unchanged.

## Full isolated Linux experiment campaign

Start Docker Desktop's Linux engine and enable the required WSL integration first. Run these commands from the HOST, not a client container:

```bash
python -m experiments.suite --only all --root results/current
python experiments/validate_evidence.py --root results/current
```

The driver builds the lab, verifies source hashes and isolation, assigns each group to its actual container, applies/records profiles, and starts a fresh database/server per configuration and seed. E5 alone preserves its database across the intentional crash. Failed child processes, unsupported required sysctls, missing captures and reused output directories are not silently accepted. Existing port 9000 is separate from the experimental worker at 10.10.40.20:9010, in a separate temporary server container.

Individual experiments can be run with `--only E3_deadline_spike`, `--only E6_heterogeneous`, etc. `--configs` selects named configurations. Every invocation rebuilds/verifies by default. `--no-build` still checks image source identity. Use `--resume` to continue interrupted work with the identical source: completed runs are checked before skipping, and incomplete folders are preserved under `_incomplete`. Use a new root for a changed implementation.

The complete matrix contains 47 configurations, five seeds each (235 runs), including V1/V2/V3 concurrency, both E2 arrival windows/backlog/kernel combinations, all four E3 settings, simultaneous network groups, detection trials and bounded security comparisons. It also records five Linux disk microbenchmarks and five isolated `tcp_fin_timeout=5` trials. E1/E5 intentionally co-locate generator/server inside the constrained server container; report that limitation.

The shell wrapper remains available: `PYTHON=python ./run_all.sh e3`. On Windows, the Python module command above avoids Bash/Python alias differences.

## Local verification is a separate evidence class

Docker's Linux engine has been restored. Current Linux runs are collected under `results/current`; use the coverage validator to establish their completion. The 20-client smoke test under `results/docker_smoke` verifies orchestration and cannot pass the full-scale gate. Earlier Windows E3 measurements are in `results/local_verified_retry`; the refusal-exposing batch is preserved in `results/local_verification`. Neither local dataset can pass the Linux context gate.

```bash
python -m experiments.suite --context local --only E3_deadline_spike --root results/new_local_run --clients 2000
```

Both settings and five-seed repetitions are retained with raw per-client data. Baseline failures remain in results; latency among successful clients must not be used to hide failures.

## Evidence and report

```bash
python experiments/validate_evidence.py --integrity-only
python experiments/build_report_tables.py --root results/current --out report/generated/current_tables.md
python experiments/capacity_model.py
python -m experiments.build_submission --local-root results/local_verified_retry
```

Default validation checks the full experiment/configuration/seed matrix and writes `report/generated/coverage.json`; hash-only validation is explicitly labelled and does not prove coverage. Historical data retains its original provenance. A manifest's archive commit is not necessarily the commit that generated the measurements.

Editable report: `report/final_report.md`. Paginated report: `output/pdf/final_report.pdf`. Generated plots/model/status: `report/generated/`. The generator automatically adds current Linux tables and figures once the complete evidence gate passes. Current Linux results, local rehearsals and historical evidence retain separate provenance. A report does not guarantee a grade or establish a proposal/submission date.

Large raw outputs remain gitignored. Use the evidence archive/manifest supplied with the submission; do not assume another evaluator has your untracked `results/` directory. Read `docs/IMPLEMENTATION_PLAN_93_MARKS.md` and `docs/model.md` for assessment gates and model assumptions.

## Security and operation

Attack-style comparisons run only in the preflight-checked Docker lab against the fixed private server endpoint. SYN work is bounded; temporary attacker RST filtering and server sysctls are restored. Never run these comparisons against university/public networks. The signed undertaking is in `docs/ETHICS.md`.

For normal authenticated operation, use `python server_async.py --students data/students.csv`. Synthetic load configurations explicitly disable authentication to isolate transport behavior; do not confuse that condition with deployment authentication.

Use `python demo/live_demo.py` for the original recovery demonstration. Preserve genuine contribution history and review generated core changes; changing an authorship sentence is not remediation of an instructor's authorship rule.
