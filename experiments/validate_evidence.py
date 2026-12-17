"""Validate experiment evidence manifest and detect missing seeds, tampered hashes, or duplicates.

Usage:
    python experiments/validate_evidence.py --manifest evidence/manifest.json
    python experiments/validate_evidence.py --build --dir evidence --manifest evidence/manifest.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from experiments.evidence import validate_suite  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def current_git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (FileNotFoundError, subprocess.SubprocessError):
        return "unknown"


def build_manifest(evidence_dir: Path, manifest_path: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    sha = current_git_sha()
    for p in sorted(evidence_dir.rglob("*")):
        if not p.is_file() or p.resolve() == manifest_path.resolve():
            continue
        entries.append(
            {
                "path": p.as_posix(),
                "size_bytes": p.stat().st_size,
                "sha256": sha256_file(p),
                "archived_at_git_sha": sha,
            }
        )
    manifest = {
        "schema_version": 1,
        "git_sha": sha,
        "artifact_count": len(entries),
        "artifacts": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def validate_manifest(manifest_path: Path, required_prefixes: list[str] | None = None) -> list[str]:
    errors: list[str] = []
    if not manifest_path.exists():
        return [f"Manifest not found: {manifest_path}"]
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = data.get("artifacts", [])
    seen_paths: set[str] = set()
    seed_hashes: dict[str, str] = {}

    for item in artifacts:
        p = Path(item["path"])
        if item["path"] in seen_paths:
            errors.append(f"Duplicate manifest entry: {item['path']}")
        seen_paths.add(item["path"])
        if not p.exists():
            errors.append(f"Missing artifact: {p}")
            continue
        actual = sha256_file(p)
        if actual != item.get("sha256"):
            errors.append(f"SHA-256 mismatch for {p}: expected {item.get('sha256')}, got {actual}")
        # Detect identical JSON copied under multiple seed labels
        if p.suffix == ".json" and "_seed" in p.stem:
            prefix = p.stem.split("_seed")[0]
            key = f"{prefix}:{actual}"
            if key in seed_hashes:
                errors.append(f"Duplicate seed content: {p} identical to {seed_hashes[key]}")
            seed_hashes[key] = p.as_posix()

    for pref in required_prefixes or []:
        matches = [a for a in artifacts if Path(a["path"]).name.startswith(pref)]
        if len(matches) < 5:
            errors.append(f"Expected >=5 seeds for prefix '{pref}', found {len(matches)}")

    return errors


def main() -> None:
    ap = argparse.ArgumentParser(description="Build or validate evidence/manifest.json")
    ap.add_argument("--build", action="store_true", help="Generate manifest from --dir")
    ap.add_argument("--dir", default="evidence")
    ap.add_argument("--manifest", default="evidence/manifest.json")
    ap.add_argument("--require-5-seeds", nargs="*", default=[])
    ap.add_argument("--root", default="results/current")
    ap.add_argument("--integrity-only", action="store_true",
                    help="Check historical archive hashes only, NOT experiment completeness")
    ap.add_argument("--report", default="report/generated/coverage.json")
    args = ap.parse_args()

    manifest_path = Path(args.manifest)
    if args.build:
        m = build_manifest(Path(args.dir), manifest_path)
        print(f"Built {manifest_path} with {m['artifact_count']} artifacts.")
        return

    errs = validate_manifest(manifest_path, required_prefixes=args.require_5_seeds)
    if not args.integrity_only:
        errs.extend(validate_suite(Path(args.root)))
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"complete": not errs, "integrity_only": args.integrity_only,
                                  "root": args.root, "errors": errs}, indent=2), encoding="utf-8")
    if errs:
        for e in errs[:25]:
            print(f"[FAIL] {e}")
        if len(errs) > 25:
            print(f"... {len(errs)} total failures; full details: {report}")
        raise SystemExit(1)
    scope = "archive integrity only" if args.integrity_only else "full required experiment matrix"
    print(f"[OK] Validated {scope}: {manifest_path}.")


if __name__ == "__main__":
    main()
