# Submit these files

The main bundle is `output/cn-project-submission-RECOVERY-FIXED.zip`. If the portal accepts one file, upload
that ZIP. If it asks for separate documents, also upload `output/pdf/final_report.pdf`.

| Teacher deliverable | Included location / action |
|---|---|
| D1: 2-3-page proposal | `output/pdf/design_plan.pdf`, editable `docs/PROPOSAL.md`. This is a current reconstruction, not a Week1 submission receipt. Add your genuine earlier receipt if required. |
| D2: code repository | Source, tests, Docker/lab scripts, README and `run_all.sh`; existing repository history in `output/project-history.bundle` and readable `evidence/git_history.txt`. |
| D3: experiment data | `results/submission_recovery_fixed_20261218_021925` contains 235 verified selected runs; per-run identities and any scope proof explain provenance. Earlier baselines are retained separately. |
| D4: 12-15-page report | `output/pdf/final_report.pdf`; editable `report/final_report.md`, generated figures/model/tables. |
| D5: demo and viva | `demo/live_demo.py`, `docs/DEMO.md`, `docs/VIVA_FINAL.md`. Rehearse `python demo/live_demo.py --auto`; attend the live individual viva. |
| D6: individual contributions and ethics | `output/pdf/contributions_and_ethics_for_signature.pdf`, original `docs/contribution_member_a.md`, `docs/contribution_member_b.md`, `docs/contribution_member_c.md`, `docs/ETHICS.md`. Each member must review and supply the required real signatures. |
| AI / third-party declaration | `AI_USAGE.md`, `THIRD_PARTY.md`. Generated core code is declared; instructor acceptance of the separate group-written-core rule remains necessary. |

## Actual verification

452 tests pass, Ruff passes. The selected snapshot has **235/235 runs**,
covering **47/47 settings**. All 47 settings have five completed repetitions. Measured target failures remain results.
Single-run statistics have no fabricated confidence interval.
Recorded overload failures and missed targets are retained. Corrected E5 trials have separate provenance; unchanged non-E5 runs retain their original identities. No setting's CI pools different driver versions. See evidence/recovery_change_scope.json.
This package does not promise93/93.

## Reproduce

Use Python3.11+ and an activated environment:

```bash
python -m pip install -e '.[dev,repro]'
python -m ruff check .
python -m pytest -q
python results/submission_recovery_fixed_20261218_021925/model_inputs/build_recovery_report.py --snapshot-root results/submission_recovery_fixed_20261218_021925
```

With Docker Desktop Linux running, collect a fresh full matrix without overwriting the supplied data:

```bash
python -m experiments.suite --root results/reproduced --shuffle-seed 20261217
python experiments/validate_evidence.py --root results/reproduced
```

Run full-coverage validation against the supplied snapshot; incomplete snapshots must report missing seeds.
File integrity is recorded in `evidence/submission_manifest.json`. Actual test output is in
`results/verification_recovery_fix/tests.xml`. The original teacher requirements are `docs/teacher_statement.pdf`.
