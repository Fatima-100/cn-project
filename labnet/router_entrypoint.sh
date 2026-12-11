#!/usr/bin/env bash
set -euo pipefail

# Strip any Docker-injected default route so the lab has zero internet reachability
ip route del default 2>/dev/null || true

# Verify IPv4 forwarding is enabled (set via docker-compose sysctls; write only if needed)
if [[ "$(cat /proc/sys/net/ipv4/ip_forward 2>/dev/null || echo 0)" != "1" ]]; then
    sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || echo 1 > /proc/sys/net/ipv4/ip_forward
fi

# Identify the interface attached to server_net (10.10.40.0/24)
SERVER_IF=$(ip -o -4 addr show | awk '$4 ~ /^10\.10\.40\./ {print $2; exit}')
if [[ -z "${SERVER_IF}" ]]; then
    echo "[router] ERROR: Could not find interface on server_net (10.10.40.0/24)" >&2
    exit 1
fi

# Flush previous rules
iptables -t nat -F
iptables -F FORWARD

# NAT (MASQUERADE) for lab_net (10.10.10.0/24): all campus-lab clients appear to server as one IP
iptables -t nat -A POSTROUTING -s 10.10.10.0/24 -o "${SERVER_IF}" -j MASQUERADE

# Allow forwarding across internal lab subnets
iptables -A FORWARD -s 10.10.0.0/16 -d 10.10.0.0/16 -j ACCEPT
iptables -A FORWARD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT

echo "[router] IP forwarding enabled; MASQUERADE active for 10.10.10.0/24 -> ${SERVER_IF}"
exec sleep infinity
