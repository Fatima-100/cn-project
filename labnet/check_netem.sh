#!/usr/bin/env bash
# Task A4 (Day-1 Risk Check): Verify Docker host kernel supports sch_netem & sch_tbf.
set -euo pipefail

echo "[check-netem] Testing tc netem/tbf inside a temporary privileged container..."
docker run --rm --cap-add=NET_ADMIN debian:bookworm-slim bash -c '
    apt-get update -qq && apt-get install -y -qq iproute2 >/dev/null
    ip link add dummy0 type dummy
    ip link set dummy0 up
    tc qdisc add dev dummy0 root handle 1: tbf rate 10mbit burst 32kbit latency 100ms
    tc qdisc add dev dummy0 parent 1:1 handle 10: netem delay 15ms 5ms loss 0.1%
    tc qdisc show dev dummy0
    tc qdisc del dev dummy0 root
    ip link del dummy0
    echo "[check-netem] PASS: sch_tbf and sch_netem are supported!"
'
