# Teammate handover

Section B: Fatima Sajid (SP25-BSE-041), Umme Aiman (SP25-BSE-137), Minahil Amin (SP25-BSE-062).

## Get the latest work

From your existing clone, first preserve your own uncommitted work, then run:

```bash
git fetch origin
git switch main
git pull --ff-only origin main
```

The recovery-client fix is in `experiments/e5_failures.py`, with behavioral regressions in `tests/test_e5_retry_policy.py`. Read `docs/RECOVERY_FIX.md` for the cause and `docs/RECOVERY_RESULTS.md` for all ten corrected trials. The code suite passed 452 tests and Ruff; all 20,000 client exams across those recovery trials completed with zero correctness errors. The selected experiment matrix contains 235 completed runs across 47 settings. Other measured performance limits remain disclosed.

## Files to review and submit

| File | Purpose |
|---|---|
| `output/pdf/final_report.pdf` | Current 15-page report with roll numbers, Section B, corrected recovery results, and remaining limitations. |
| `report/final_report.md` | Editable report text; `report/generated/` contains figures and analysis. |
| `output/pdf/design_plan.pdf` | Three-page reconstructed design plan. |
| `output/pdf/contributions_and_ethics_for_signature.pdf` | Contribution and ethics statements for actual member review and signatures. |
| `docs/contribution_member_a.md`, `docs/contribution_member_b.md`, `docs/contribution_member_c.md` | Original individual contribution statements. Review your own statement; preserve genuine history. |
| `docs/DEMO.md`, `docs/VIVA_FINAL.md`, `docs/viva_member_*.md` | Demo and individual viva preparation. |
| `docs/teacher_statement.pdf` | Teacher requirements. |
| `AI_USAGE.md`, `THIRD_PARTY.md` | Assistance and dependency disclosures. |
| `evidence/verification_recovery_fix.json`, `results/verification_recovery_fix/tests.xml` | Actual 452-test verification record and JUnit output. |
| `results/recovery_fixed/E5_failures/*/*/summary.json` | Small original summaries of the ten corrected recovery trials. |
| `output/recovery_fixed_status.json` | Final recovery acceptance record: ten passing trials and zero correctness errors. |
| `evidence/recovery_change_scope.json` | Byte comparison proving that server, storage, session, configuration, and non-E5 driver code did not change during the recovery correction. |
| `output/report_tools/` | Reporting scripts used for the final report. |

## Raw evidence and exact source

The full raw-evidence bundle is a separate file held by Fatima:

`cn-project-submission-RECOVERY-FIXED.zip`

SHA-256: `7190e5383018c2ecaa2a6bc18d6392adeb7374c3e5d76a29ee5db0d5463a469f`

Ask Fatima for that bundle when you need the complete submission, packet captures, per-client checks, or full evidence validation. The Git repository contains reports, verification records, and small recovery summaries; these alone do not replace the teacher's raw-data deliverable. `evidence/submission_manifest.json` inventories the full submission bundle, not just the Git checkout. Earlier recovery failures remain in the bundle as baseline evidence; they were excluded from corrected recovery confidence intervals.

`output/recovery-fixed-source.zip` preserves the exact tested source bytes. `output/final-tested-source.zip` preserves the preceding source used for comparison. Git may normalize line endings, which changes raw file hashes. For byte-for-byte reproduction of the supplied measurements, extract the full submission ZIP into a separate folder and use its included source and reporting scripts. The selected data root is `results/submission_recovery_fixed_20261218_021925`.

## Local checks and fresh experiments

```bash
python -m pip install -e '.[dev,repro]'
python -m ruff check .
python -m pytest -q
python demo/live_demo.py --auto
```

To collect a fresh recovery cohort with a working Docker Linux engine, use a new output directory:

```bash
python -m experiments.suite --only E5_failures --root results/reproduced_recovery --shuffle-seed 20261218
```

Do not overwrite the supplied evidence. A fresh run records its own source identity. Running the default full-matrix validator on an E5-only output correctly reports the other seven experiment groups as missing.

Each member should review their genuine contribution, cross-check the report against the teacher's requirements, supply required real signatures, and rehearse the viva. See `SUBMIT_FIRST.md` for the complete deliverable checklist.
