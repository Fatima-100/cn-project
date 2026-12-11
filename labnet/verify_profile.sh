#!/usr/bin/env bash
# Task A4: Verify applied tc profile using ping (RTT + loss) and iperf3 (rate).
# Usage: verify_profile.sh <target_ip> <campus|broadband|mobile> [output_log]
set -euo pipefail

if [[ $# -lt 2 ]]; then
    echo "Usage: $0 <target_ip> <campus|broadband|mobile> [output_log]" >&2
    exit 2
fi

TARGET="$1"
PROFILE="$2"
LOG_FILE="${3:-/tmp/verify_${PROFILE}.log}"

{
    echo "=== Profile Verification: ${PROFILE} -> ${TARGET} ==="
    date -u +"%Y-%m-%dT%H:%M:%SZ"
    echo "--- ping (50 packets, 0.2s interval) ---"
    ping -c 50 -i 0.2 "${TARGET}" || true
    echo "--- iperf3 (5s TCP throughput, if iperf3 -s is running on target) ---"
    if command -v iperf3 >/dev/null 2>&1; then
        iperf3 -c "${TARGET}" -t 5 --connect-timeout 3000 || echo "[warn] iperf3 server not reachable on ${TARGET}:5201"
    else
        echo "[warn] iperf3 not installed"
    fi
} | tee "${LOG_FILE}"

echo "[verify] Saved verification log to ${LOG_FILE}"
