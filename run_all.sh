#!/usr/bin/env bash
# Task A12 (draft): Reproducible end-to-end experiment runner.
# Stores raw output under results/<exp>/<config>/<seed>/ with an environment snapshot.
set -euo pipefail

CONFIG_FILE="${1:-experiments/configs/example.yaml}"
SEEDS="${SEEDS:-1 2 3 4 5}"

if [[ ! -f "${CONFIG_FILE}" ]]; then
    echo "ERROR: Config file not found: ${CONFIG_FILE}" >&2
    exit 1
fi

EXP_NAME=$(python3 -c "import yaml; d=yaml.safe_load(open('${CONFIG_FILE}')); print(d.get('experiment', 'exp'))")
CFG_NAME=$(basename "${CONFIG_FILE}" .yaml)

echo "[run_all] Experiment=${EXP_NAME} Config=${CFG_NAME} Seeds=(${SEEDS})"

for SEED in ${SEEDS}; do
    OUT_DIR="results/${EXP_NAME}/${CFG_NAME}/${SEED}"
    mkdir -p "${OUT_DIR}"
    cp "${CONFIG_FILE}" "${OUT_DIR}/config.yaml"
    echo "[run_all] Running seed=${SEED} -> ${OUT_DIR}"
    # Environment snapshot (host or container)
    if [[ -x labnet/env_report.sh ]]; then
        bash labnet/env_report.sh "${OUT_DIR}/env_snapshot.txt" || true
    fi
    # Placeholder hook: invoke loadgen/launcher.py once Member C completes C2/C3
    echo "[run_all] Ready to invoke loadgen/launcher.py --config ${CONFIG_FILE} --seed ${SEED} --out ${OUT_DIR}"
done

echo "[run_all] Done."
