#!/usr/bin/env bash
# HOST entry point; the driver places clients in their real Docker networks.
set -euo pipefail
TARGET="${1:-all}"
PYTHON="${PYTHON:-python3}"
SEEDS="${SEEDS:-1 2 3 4 5}"
ROOT_OUT="${RESULTS_ROOT:-results/current}"
case "$TARGET" in
  all) EXP=all ;;
  e1) EXP=E1_concurrency ;;
  e2) EXP=E2_burst ;;
  e3) EXP=E3_deadline_spike ;;
  e4) EXP=E4_timewait ;;
  e5) EXP=E5_failures ;;
  e6) EXP=E6_heterogeneous ;;
  e7) EXP=E7_security ;;
  e8) EXP=E8_tcp_tuning ;;
  process)
    "$PYTHON" experiments/validate_evidence.py --root "$ROOT_OUT"
    for d in "$ROOT_OUT"/E*; do
      [[ -d "$d" ]] && "$PYTHON" experiments/process.py "$d"
    done
    "$PYTHON" experiments/build_report_tables.py --root "$ROOT_OUT" --out report/generated/current_tables.md
    exit 0 ;;
  *) echo "Usage: $0 [all|e1|e2|e3|e4|e5|e6|e7|e8|process]" >&2; exit 2 ;;
esac
# Word splitting is intentional: each seed is a distinct argument.
"$PYTHON" -m experiments.suite --only "$EXP" --root "$ROOT_OUT" --seeds $SEEDS
if [[ "$TARGET" == all ]]; then
  "$PYTHON" experiments/validate_evidence.py --root "$ROOT_OUT"
fi
