#!/usr/bin/env bash
# Task A4: Apply tc netem + tbf path profiles per assignment table:
#   campus    : 100 Mbps,  2 ms delay,           0% loss
#   broadband :  10 Mbps, 15 ms delay,         0.1% loss
#   mobile    :   2 Mbps, 60 ms +/- 20 ms,       2% loss
#   clear     : remove qdisc
#
# Usage: apply_profile.sh <interface> <campus|broadband|mobile|clear>
set -euo pipefail

if [[ $# -lt 2 ]]; then
    echo "Usage: $0 <interface> <campus|broadband|mobile|clear>" >&2
    exit 2
fi

IFACE="$1"
PROFILE="$2"

# Remove existing root qdisc if present
tc qdisc del dev "${IFACE}" root 2>/dev/null || true

case "${PROFILE}" in
    campus)
        # 100 Mbps rate limit + 2 ms one-way delay (4 ms RTT if applied symmetrically)
        tc qdisc add dev "${IFACE}" root handle 1: tbf rate 100mbit burst 128kbit latency 50ms
        tc qdisc add dev "${IFACE}" parent 1:1 handle 10: netem delay 2ms
        ;;
    broadband)
        # 10 Mbps rate limit + 15 ms delay + 0.1% loss
        tc qdisc add dev "${IFACE}" root handle 1: tbf rate 10mbit burst 32kbit latency 100ms
        tc qdisc add dev "${IFACE}" parent 1:1 handle 10: netem delay 15ms loss 0.1%
        ;;
    mobile)
        # 2 Mbps rate limit + 60 ms +/- 20 ms jitter (normal dist) + 2% loss
        tc qdisc add dev "${IFACE}" root handle 1: tbf rate 2mbit burst 16kbit latency 400ms
        tc qdisc add dev "${IFACE}" parent 1:1 handle 10: netem delay 60ms 20ms distribution normal loss 2%
        ;;
    clear)
        echo "[tc] Cleared qdisc on ${IFACE}"
        exit 0
        ;;
    *)
        echo "[tc] ERROR: Unknown profile '${PROFILE}'. Expected campus|broadband|mobile|clear" >&2
        exit 2
        ;;
esac

echo "[tc] Applied profile '${PROFILE}' on ${IFACE}:"
tc qdisc show dev "${IFACE}"
