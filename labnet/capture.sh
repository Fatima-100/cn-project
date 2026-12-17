#!/usr/bin/env bash
# Task A5: Evidence capture tooling.
# Samples ss -s, ss -tim, nstat, /proc/net/sockstat, pidstat, FD count, TIME_WAIT count,
# and optionally starts/stops tcpdump pcap capture.
#
# Usage:
#   capture.sh start <output_dir> [server_pid] [pcap_iface]
#   capture.sh stop  <output_dir>
set -euo pipefail

ACTION="${1:-}"
OUT_DIR="${2:-}"
SERVER_PID="${3:-}"
PCAP_IFACE="${4:-any}"
TCP_PORT="${5:-9000}"

if [[ -z "${ACTION}" || -z "${OUT_DIR}" ]]; then
    echo "Usage: $0 <start|stop> <output_dir> [server_pid] [pcap_iface]" >&2
    exit 2
fi

PID_FILE="${OUT_DIR}/.capture.pids"

case "${ACTION}" in
    start)
        mkdir -p "${OUT_DIR}"
        : > "${PID_FILE}"

        # Save initial environment snapshot
        SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
        if [[ -x "${SCRIPT_DIR}/env_report.sh" ]]; then
            "${SCRIPT_DIR}/env_report.sh" "${OUT_DIR}/env_snapshot.txt"
        fi

        # 1 Hz socket/kernel sampler loop
        (
            echo "ts,time_wait,estab,listen_syn_recv,fd_count" > "${OUT_DIR}/socket_counts.csv"
            while true; do
                TS=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
                {
                    echo "=== ${TS} ==="
                    ss -s 2>/dev/null || true
                } >> "${OUT_DIR}/ss_summary.log"

                {
                    echo "=== ${TS} ==="
                    ss -tim 2>/dev/null | head -n 200 || true
                } >> "${OUT_DIR}/ss_ti.log"

                {
                    echo "=== ${TS} ==="
                    nstat -az 2>/dev/null | grep -E "TcpExtListen|TcpExtTCP|TcpRetrans|TcpInSegs|TcpOutSegs|TcpCurrEstab|TcpAttemptFails" || true
                } >> "${OUT_DIR}/nstat.log"

                {
                    echo "=== ${TS} ==="
                    cat /proc/net/sockstat 2>/dev/null || true
                } >> "${OUT_DIR}/sockstat.log"

                TW=$(ss -tan state time-wait 2>/dev/null | tail -n +2 | wc -l | tr -d ' ')
                ESTAB=$(ss -tan state established 2>/dev/null | tail -n +2 | wc -l | tr -d ' ')
                SYNRECV=$(ss -tan state syn-recv 2>/dev/null | tail -n +2 | wc -l | tr -d ' ')
                FDS=0
                if [[ -n "${SERVER_PID}" && -d "/proc/${SERVER_PID}/fd" ]]; then
                    FDS=$(ls "/proc/${SERVER_PID}/fd" 2>/dev/null | wc -l | tr -d ' ')
                fi
                echo "${TS},${TW},${ESTAB},${SYNRECV},${FDS}" >> "${OUT_DIR}/socket_counts.csv"

                sleep 1
            done
        ) &
        echo $! >> "${PID_FILE}"

        # pidstat sampler if installed
        if command -v pidstat >/dev/null 2>&1; then
            if [[ -n "${SERVER_PID}" ]]; then
                pidstat -u -r -d -p "${SERVER_PID}" 1 > "${OUT_DIR}/pidstat.log" 2>&1 &
            else
                pidstat -u -r 1 > "${OUT_DIR}/pidstat.log" 2>&1 &
            fi
            echo $! >> "${PID_FILE}"
        fi

        # Optional tcpdump pcap capture
        if command -v tcpdump >/dev/null 2>&1; then
            FILTER="tcp port ${TCP_PORT}"
            [[ "${TCP_PORT}" == "any" ]] && FILTER="tcp"
            tcpdump -i "${PCAP_IFACE}" -s 128 -w "${OUT_DIR}/capture.pcap" "${FILTER}" >"${OUT_DIR}/tcpdump.log" 2>&1 &
            echo $! >> "${PID_FILE}"
        fi

        echo "[capture] Started evidence samplers -> ${OUT_DIR}"
        ;;
    stop)
        if [[ -f "${PID_FILE}" ]]; then
            while read -r pid; do
                [[ -n "${pid}" ]] && kill "${pid}" 2>/dev/null || true
            done < "${PID_FILE}"
            # tcpdump must flush and all samplers must stop before artifact hashes.
            for _ in {1..100}; do
                RUNNING=0
                while read -r pid; do
                    STATE=$(ps -o stat= -p "${pid}" 2>/dev/null || true)
                    [[ -n "${STATE}" && "${STATE}" != Z* ]] && RUNNING=1
                done < "${PID_FILE}"
                [[ "${RUNNING}" == 0 ]] && break
                sleep 0.1
            done
            [[ "${RUNNING}" == 0 ]] || { echo "Capture processes failed to stop" >&2; exit 1; }
            rm -f "${PID_FILE}"
        fi
        echo "[capture] Stopped evidence samplers for ${OUT_DIR}"
        ;;
    *)
        echo "Usage: $0 <start|stop> <output_dir> [server_pid] [pcap_iface]" >&2
        exit 2
        ;;
esac
