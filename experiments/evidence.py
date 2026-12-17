"""Run provenance and the explicit, configuration-specific assessment matrix."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def write_json_atomic(path: Path, value: dict) -> None:
    """Publish complete JSON across the Windows/Docker bind mount in one rename."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_digest() -> str:
    excluded = {".git", ".venv", "venv", "tmp", "results", "output", "node_modules"}
    files = []
    for directory, subdirectories, names in os.walk(ROOT):
        subdirectories[:] = [name for name in subdirectories if name not in excluded]
        for name in names:
            path = Path(directory) / name
            relative = path.relative_to(ROOT).as_posix()
            if (path.suffix in {".py", ".sh", ".yaml", ".yml", ".toml"}
                    or name.startswith("Dockerfile") or name == ".dockerignore"
                    or relative in {"data/paper.txt", "data/students.csv"}):
                files.append(path)
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(ROOT).as_posix()):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def source_identity() -> dict:
    def git(*arguments):
        return subprocess.check_output(["git", *arguments], cwd=ROOT, text=True,
                                       stderr=subprocess.DEVNULL).strip()

    try:
        if Path(git("rev-parse", "--show-toplevel")).resolve() != ROOT.resolve():
            raise ValueError("The extracted project is not the surrounding repository")
        sha = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain"))
    except (FileNotFoundError, subprocess.CalledProcessError, ValueError):
        # Source archives intentionally omit .git. Runtime-file hashing remains
        # authoritative, and the archive must not inherit an unrelated parent repo.
        origin = ROOT / "SOURCE_IDENTITY.json"
        sha = json.loads(origin.read_text())["git_sha"] if origin.exists() else "unversioned"
        dirty = True
    return {"git_sha": sha, "worktree_dirty": dirty, "source_sha256": source_digest(),
            "digest_scope": "python-and-runtime-config-v4-relative-pruning"}


def matrix() -> dict[str, list[str]]:
    return {
        "E1_concurrency": [
            f"{s}_n{n}" for s in ("v1_threaded", "v2_pool", "v3_async")
            for n in (100, 500, 1000, 2000)
        ],
        "E2_burst": [
            f"t{t}_b{b}_somax{m}" for t in (10, 60) for b in (128, 1024, 4096) for m in (128, 4096)
        ],
        "E3_deadline_spike": [
            f"nodelay_{n}_{f}" for n in ("on", "off") for f in ("group", "per_save")
        ],
        "E4_timewait": ["persistent", "short_lived"],
        "E5_failures": ["v1_threaded", "v3_async"],
        "E6_heterogeneous": ["mixed", "dead_peer_idle5", "dead_peer_keepalive90"],
        "E7_security": [
            "baseline",
            "syn_cookies_off",
            "syn_cookies_on",
            "slow_unprotected",
            "slow_protected",
            "nat_strict",
            "nat_layered",
        ],
        "E8_tcp_tuning": [
            "campus_default_fast",
            "campus_small_fast",
            "campus_default_slow",
            "campus_small_slow",
            "mobile_default_fast",
        ],
    }


def record_run(
    directory: Path,
    experiment: str,
    config: str,
    seed: int,
    context: str,
    settings: dict,
    identity: dict | None = None,
) -> None:
    """Record only after clients/captures terminate; never infer a run from a filename."""
    directory.mkdir(parents=True, exist_ok=True)
    artifacts = [
        {"path": p.relative_to(directory).as_posix(), "sha256": file_hash(p)}
        for p in sorted(directory.rglob("*"))
        if p.is_file()
        and p.name != "run.json"
        and p.suffix not in {".db", ".sessions"}
        and "-wal" not in p.name
        and "-shm" not in p.name
    ]
    data = {
        "schema_version": 2,
        "run_id": f"{experiment}/{config}/{seed}",
        "experiment": experiment,
        "config_name": config,
        "seed": seed,
        "context": context,
        "status": "complete",
        "identity": identity or source_identity(),
        "runtime": {"python": sys.version, "os": platform.platform()},
        "runtime_role": "host orchestrator; target runtime is in environment.txt",
        "settings": settings,
        "artifacts": artifacts,
    }
    write_json_atomic(directory / "run.json", data)


def validate_suite(
    root: Path,
    seeds: tuple[int, ...] = (1, 2, 3, 4, 5),
    expected: dict[str, list[str]] | None = None,
) -> list[str]:
    errors: list[str] = []
    for experiment, configs in (expected if expected is not None else matrix()).items():
        identities: set[str] = set()
        for config in configs:
            for seed in seeds:
                folder = root / experiment / config / str(seed)
                meta = folder / "run.json"
                if not meta.exists():
                    errors.append(f"Missing completed run: {experiment}/{config}/{seed}")
                    continue
                try:
                    data = json.loads(meta.read_text(encoding="utf-8"))
                    if (data.get("experiment"), data.get("config_name"), data.get("seed")) != (
                        experiment,
                        config,
                        seed,
                    ) or data.get("status") != "complete":
                        errors.append(f"Wrong run identity/status: {meta}")
                    if data.get("context") != "linux_lab":
                        errors.append(f"Final lab context not verified: {meta}")
                    if data.get("settings", {}).get("scope") != "full":
                        errors.append(f"Rehearsal cannot establish full-scale coverage: {meta}")
                    identity = data.get("identity", {}).get("source_sha256")
                    if not identity:
                        errors.append(f"Missing source provenance: {meta}")
                    else:
                        identities.add(identity)
                    artifacts = data.get("artifacts", [])
                    names = {a["path"] for a in artifacts}
                    if not {"summary.json", "settings.json", "environment.txt"} <= names:
                        errors.append(f"Missing summary/settings/environment artifacts: {meta}")
                    summary_file = folder / "summary.json"
                    if summary_file.exists():
                        summary = json.loads(summary_file.read_text(encoding="utf-8"))
                        required = {
                            "E1_concurrency": {"n_clients", "ok", "failed", "server"},
                            "E2_burst": {"attempted", "login_ok", "failed", "login_completion_ms"},
                            "E3_deadline_spike": {
                                "n_clients",
                                "completed",
                                "failed",
                                "submit_ms",
                                "late_submissions",
                                "last_ack_offset_s",
                                "ready_clients", "submission_attempts", "setup_s",
                            },
                            "E4_timewait": {
                                "n_clients",
                                "total_ok",
                                "other_errors",
                                "time_wait_delta", "new_time_wait_sockets",
                            },
                            "E5_failures": {
                                "completed",
                                "lost_answers",
                                "duplicated_answers",
                                "content_mismatches", "timer_inconsistencies",
                                "server_crashed",
                                "clients_logged_in_before_exam",
                            },
                            "E6_heterogeneous": (
                                {"groups", "seed"}
                                if config == "mixed"
                                else {"server_detected_s", "max_wait_s"}
                            ),
                            "E7_security": {"legitimate", "defense", "seed"},
                            "E8_tcp_tuning": {"n_clients", "completed", "failed", "downloads"},
                        }[experiment]
                        if not required <= summary.keys():
                            errors.append(f"Missing required measured metrics: {summary_file}")
                        if "seed" in summary and summary["seed"] != seed:
                            errors.append(f"Summary seed does not match run: {summary_file}")
                        if (
                            experiment == "E1_concurrency"
                            and not {"cpu_pct_peak", "rss_mb_peak", "handles_peak"}
                            <= summary.get("server", {}).keys()
                        ):
                            errors.append(f"Missing server resource samples: {summary_file}")
                        if experiment == "E6_heterogeneous" and config == "mixed":
                            for group, subnet in (
                                ("campus", "10.10.10."),
                                ("broadband", "10.10.20."),
                                ("mobile", "10.10.30."),
                            ):
                                rows = summary.get("groups", {}).get(group, {}).get("clients", [])
                                if not rows or any(
                                    not r.get("source_ip", "").startswith(subnet) for r in rows
                                ):
                                    errors.append(
                                        f"Group source path unverified: {group} in {meta}"
                                    )
                    if experiment not in {"E1_concurrency", "E5_failures"}:
                        if not any(n.endswith(".pcap") for n in names):
                            errors.append(f"Missing packet capture: {meta}")
                        if "counters.txt" not in names:
                            errors.append(f"Missing kernel counters: {meta}")
                    for a in artifacts:
                        target = (folder / a["path"]).resolve()
                        if not target.is_relative_to(folder.resolve()):
                            errors.append(f"Artifact escapes run folder: {meta}")
                        elif not target.is_file() or file_hash(target) != a["sha256"]:
                            errors.append(f"Missing/changed artifact: {target}")
                except (ValueError, KeyError, TypeError, OSError) as exc:
                    errors.append(f"Malformed run {meta}: {exc}")
        if len(identities) > 1:
            errors.append(f"Mixed implementation versions in {experiment}: {sorted(identities)}")
    return errors
