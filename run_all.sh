#!/usr/bin/env bash
# Task A12: Reproducible end-to-end 5-seed experiment runner (E1-E8 + processing).
# Every configuration runs for 5 seeds (override via SEEDS="1 2 ..."), writes raw
# outputs under results/<exp>/<config>/<seed>/, and fails loudly if processing fails.
#
# Usage:
#   ./run_all.sh                    # runs E1-E8 (5 seeds each) + process.py
#   ./run_all.sh e5                 # runs E5 (V3 + V1) for 5 seeds
#   ./run_all.sh process            # aggregates existing results/ into tables + plots
set -euo pipefail

TARGET="${1:-all}"
HOST="${HOST:-10.10.40.10}"
PORT="${PORT:-9000}"
SEEDS="${SEEDS:-1 2 3 4 5}"

run_e1() {
    echo "[run_all] === E1: Concurrency comparison (5 seeds) ==="
    python3 experiments/e1_concurrency.py \
        --config experiments/configs/e1_concurrency.yaml \
        --seeds ${SEEDS}
}

run_e2() {
    echo "[run_all] === E2: Start-of-exam burst (10s & 60s, 5 seeds each) ==="
    for CFG in experiments/configs/e2_burst_10s.yaml experiments/configs/e2_burst_60s.yaml; do
        for SEED in ${SEEDS}; do
            python3 experiments/e2_burst.py \
                --config "${CFG}" --host "${HOST}" --port "${PORT}" --seed "${SEED}"
        done
    done
}

run_e3() {
    echo "[run_all] === E3: Deadline spike (5 seeds) ==="
    for SEED in ${SEEDS}; do
        python3 experiments/e3_deadline_spike.py \
            --config experiments/configs/e3_deadline_spike.yaml --seed "${SEED}"
    done
}

run_e4() {
    echo "[run_all] === E4: TIME_WAIT and connection reuse (5 seeds) ==="
    echo "[run_all] NOTE: Start server with --session-rate 5000 --session-burst 5000 --max-per-ip 3000"
    for MODE in persistent short_lived; do
        for SEED in ${SEEDS}; do
            python3 experiments/e4_timewait.py \
                --config experiments/configs/e4_timewait.yaml \
                --host "${HOST}" --port "${PORT}" --mode "${MODE}" \
                --n-clients 100 --reqs 30 --seed "${SEED}"
        done
    done
}

run_e5() {
    echo "[run_all] === E5: Failures and recovery on V3 and V1 (5 seeds each) ==="
    for CFG in experiments/configs/e5_failures_v3.yaml experiments/configs/e5_failures.yaml; do
        for SEED in ${SEEDS}; do
            python3 experiments/e5_failures.py --config "${CFG}" --seed "${SEED}"
        done
    done
}

run_e6() {
    echo "[run_all] === E6: Heterogeneous clients simultaneously (campus+broadband+mobile, 5 seeds) ==="
    for SEED in ${SEEDS}; do
        python3 experiments/e6_heterogeneous.py --host "${HOST}" --port "${PORT}" --group campus --clients 20 --seed "${SEED}" &
        PID_C=$!
        python3 experiments/e6_heterogeneous.py --host "${HOST}" --port "${PORT}" --group broadband --clients 20 --seed "${SEED}" &
        PID_B=$!
        python3 experiments/e6_heterogeneous.py --host "${HOST}" --port "${PORT}" --group mobile --clients 20 --seed "${SEED}" &
        PID_M=$!
        wait "${PID_C}" "${PID_B}" "${PID_M}"
    done
}

run_e7() {
    echo "[run_all] === E7: Security hardening (isolated lab only, 5 seeds) ==="
    bash labnet/preflight_isolation.sh
    for SEED in ${SEEDS}; do
        python3 experiments/e7_security.py \
            --config experiments/configs/e7_security.yaml \
            --host "${HOST}" --port "${PORT}" --seed "${SEED}"
    done
}

run_e8() {
    echo "[run_all] === E8: TCP buffers, flow control & congestion control (5 seeds) ==="
    for SEED in ${SEEDS}; do
        python3 experiments/e8_tcp_tuning.py \
            --host "${HOST}" --port "${PORT}" --label fast_default_buf --seed "${SEED}"
        python3 experiments/e8_tcp_tuning.py \
            --host "${HOST}" --port "${PORT}" --label slow_small_buf \
            --rcvbuf 16384 --slow-delay-ms 15 --seed "${SEED}"
    done
}

run_process() {
    echo "[run_all] === Processing results with experiments/process.py ==="
    for EXP_DIR in results/E1_concurrency results/E2_burst_10s results/E2_burst_60s results/E4_timewait results/E6_heterogeneous results/E7_security results/E8_tcp_tuning; do
        if [[ -d "${EXP_DIR}" ]]; then
            python3 experiments/process.py "${EXP_DIR}"
        fi
    done
}

# Save top-level environment snapshot
mkdir -p results
if [[ -f labnet/env_report.sh ]]; then
    bash labnet/env_report.sh results/env_snapshot_latest.txt || true
fi

case "${TARGET}" in
    all)
        run_e1
        run_e2
        run_e3
        run_e4
        run_e5
        run_e6
        run_e7
        run_e8
        run_process
        ;;
    e1) run_e1 ;;
    e2) run_e2 ;;
    e3) run_e3 ;;
    e4) run_e4 ;;
    e5) run_e5 ;;
    e6) run_e6 ;;
    e7) run_e7 ;;
    e8) run_e8 ;;
    process) run_process ;;
    *)
        echo "Usage: $0 [all|e1|e2|e3|e4|e5|e6|e7|e8|process]" >&2
        exit 2
        ;;
esac

echo "[run_all] Completed target='${TARGET}'."
