## Summary
- Task ID: <!-- e.g. A1, B2, C3 -->
- What changed:

## Verification
- [ ] `ruff check .` passes locally
- [ ] `pytest` passes locally
- [ ] Changes follow shared contracts in `docs/protocol.md` / Task Book §3

## Academic Integrity & AI Declaration
- [ ] Core logic (`server_*.py`, `store.py`, `session.py`, `limits.py`) is hand-written
- [ ] Any AI-assisted boilerplate, tests, or scripts are logged in `AI_USAGE.md`
- [ ] Any new external dependencies are logged in `THIRD_PARTY.md`

## Security Lab Check (if touching `labnet/` or E7)
- [ ] Attack tooling remains strictly inside the isolated Docker network (`internal: true`)
- [ ] Isolation preflight check is intact
