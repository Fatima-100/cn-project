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
from pathlib import Path
from typing import Any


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
    for p in sorted(evidence_dir.iterdir()):
        if not p.is_file() or p.resolve() == manifest_path.resolve():
            continue
        entries.append(
            {
                "path": p.as_posix(),
                "size_bytes": p.stat().st_size,
                "sha256": sha256_file(p),
                "git_sha": sha,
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
    args = ap.parse_args()

    manifest_path = Path(args.manifest)
    if args.build:
        m = build_manifest(Path(args.dir), manifest_path)
        print(f"Built {manifest_path} with {m['artifact_count']} artifacts.")
        return

    errs = validate_manifest(manifest_path, required_prefixes=args.require_5_seeds)
    if errs:
        for e in errs:
            print(f"[FAIL] {e}")
        raise SystemExit(1)
    print(f"[OK] Validated {manifest_path} cleanly.")


if __name__ == "__main__":
    main()
