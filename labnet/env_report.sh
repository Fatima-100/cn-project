#!/usr/bin/env bash
# Task A5: Capture environment snapshot (kernel, Python, sysctls, CPU, RAM, cgroup limits).
# Usage: env_report.sh [output_file]
set -euo pipefail

OUT="${1:-/dev/stdout}"

{
    echo "=== Environment Snapshot ==="
    echo "Timestamp (UTC): $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
    echo "Hostname: $(hostname)"
    echo "Kernel: $(uname -a)"
    echo "Python: $(python3 --version 2>/dev/null || python --version 2>/dev/null || echo 'not found')"
    echo ""
    echo "=== CPU & Memory ==="
    nproc 2>/dev/null | sed 's/^/CPUs: /' || true
    free -h 2>/dev/null || true
    echo ""
    echo "=== Container cgroup Limits ==="
    if [[ -f /sys/fs/cgroup/cpu.max ]]; then
        echo "cgroup v2 cpu.max: $(cat /sys/fs/cgroup/cpu.max)"
        echo "cgroup v2 memory.max: $(cat /sys/fs/cgroup/memory.max 2>/dev/null || echo n/a)"
    elif [[ -f /sys/fs/cgroup/cpu/cpu.cfs_quota_us ]]; then
        echo "cgroup v1 cpu.cfs_quota_us: $(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us)"
        echo "cgroup v1 memory.limit_in_bytes: $(cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null || echo n/a)"
    fi
    echo "ulimit -n: $(ulimit -n)"
    echo ""
    echo "=== Key TCP / Socket Sysctls ==="
    for key in \
        net.core.somaxconn \
        net.core.netdev_max_backlog \
        net.ipv4.tcp_max_syn_backlog \
        net.ipv4.tcp_syncookies \
        net.ipv4.tcp_synack_retries \
        net.ipv4.tcp_syn_retries \
        net.ipv4.tcp_fin_timeout \
        net.ipv4.tcp_tw_reuse \
        net.ipv4.ip_local_port_range \
        net.ipv4.tcp_congestion_control \
        net.ipv4.tcp_rmem \
        net.ipv4.tcp_wmem \
        net.ipv4.tcp_keepalive_time \
        net.ipv4.tcp_keepalive_intvl \
        net.ipv4.tcp_keepalive_probes
    do
        sysctl "${key}" 2>/dev/null || echo "${key} = <unavailable>"
    done
} > "${OUT}"
