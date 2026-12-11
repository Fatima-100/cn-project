# Isolated Docker Lab Network (`labnet/`)

Owner: Member A (Tasks A3, A4, A5).

Will contain:
- `Dockerfile.server`, `Dockerfile.client`, `Dockerfile.router`, `Dockerfile.attacker`
- `docker-compose.yml` (`lab_net`, `hostel_net`, `mobile_net`, `server_net` — all `internal: true`)
- `apply_profile.sh`, `verify_profile.sh`, `preflight_isolation.sh`
- `capture.sh`, `env_report.sh`, `sysctl.baseline.conf`
