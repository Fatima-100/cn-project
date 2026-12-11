#!/usr/bin/env bash
# Task A4 / Security Lab Rule:
# Refuse to start attack tooling if ANY route to the public internet exists.
set -euo pipefail

echo "[preflight] Checking network isolation..."

# 1. Check for default route outside 10.10.0.0/16
if ip route show default | grep -q .; then
    echo "[preflight] FAIL: Default route detected! Refusing to run attacker container." >&2
    ip route show >&2
    exit 1
fi

# 2. Probe well-known public IPs (must fail immediately with network unreachable)
for target in 1.1.1.1 8.8.8.8; do
    if ping -c 1 -W 1 "${target}" >/dev/null 2>&1; then
        echo "[preflight] FAIL: Public IP ${target} is reachable! Aborting." >&2
        exit 1
    fi
done

echo "[preflight] PASS: No default route and public IPs unreachable. Isolated lab confirmed."
