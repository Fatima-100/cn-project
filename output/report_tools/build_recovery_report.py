"""Build the complete selected matrix with explicit provenance for the corrected E5 driver."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import time
import zipfile

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
sys.path.insert(0, str(ROOT))
import build_deadline_report as base
from experiments import build_submission, lab_report
from experiments.evidence import file_hash, matrix, source_identity, validate_suite


def archive_corrected_source(identity):
    excluded = {".git", ".venv", "venv", "tmp", "results", "output", "node_modules",
                "__pycache__", ".pytest_cache", ".ruff_cache"}
    with zipfile.ZipFile(ROOT / "output/recovery-fixed-source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for directory, children, names in os.walk(ROOT):
            children[:] = [name for name in children if name not in excluded]
            for name in names:
                path = Path(directory) / name
                relative = path.relative_to(ROOT).as_posix()
                if path.suffix not in {".db", ".pyc", ".pcap", ".zip"}:
                    if relative == "SOURCE_IDENTITY.json":
                        archive.writestr(relative, json.dumps(identity, indent=2))
                    else:
                        archive.write(path, relative)


def attach(content, root, figures, errors):
    base.attach(content, root, figures, errors)
    assert not errors, errors
    verification = json.loads((ROOT / "evidence/verification_recovery_fix.json").read_text())
    passed = verification["passed"]
    state = "235/235 selected runs; 47/47 settings with five seeds"
    content[0]["paragraphs"][1] = (
        "Evidence-qualified report updated 18 December 2026. All server, storage, session, "
        "deployment and non-E5 driver bytes are unchanged from the previous campaign. E5 "
        "uses a corrected retry client and a separate ten-run cohort. Per-run source identities "
        "and the byte-comparison proof are retained; previous E5 trials are excluded from new CIs."
    )
    content[0]["paragraphs"][-1] = (
        "Verification status: " + state + ". The coverage and integrity gates pass. "
        "Recovery passes ten 2,000-client trials. Overload failures and other missed targets "
        "remain results; complete coverage does not mean every performance target passed."
    )
    content[0]["table"] = [
        ["Evidence", "Status"],
        ["Code verification", f"{passed} tests passed; Ruff passed; actual JUnit retained"],
        ["Selected Docker data", state],
        ["Recovery", "10/10 corrected trials; 20,000 clients; zero loss, duplicates or timer errors"],
        ["Remaining gates", "Measured performance limits, team review, signatures and viva"],
    ]
    content[6]["paragraphs"][-1] = (
        "The selected matrix contains 225 unchanged non-E5 runs and ten corrected E5 runs. "
        "Original V3 seed4 was the first reproduction; the other nine E5 trials use shuffled "
        "seed20261218. The previous E5 cohort, including eight timeouts, is preserved under "
        "baseline_recovery. Each setting's CI uses one driver version and five distinct seeds. "
        "evidence/recovery_change_scope.json proves the narrow code change."
    )
    content[8]["paragraphs"] = content[8]["paragraphs"][:3] + [
        "Earlier E5 evidence includes eight 300-s timeouts. Its client closed usable connections "
        "on BUSY, ignored retry hints and reset operation backoff after successful RESUME. "
        "The corrected client keeps BUSY connections, honors retry delays, and retains backoff "
        "until the original SAVE/SUBMIT is acknowledged. Terminal errors fail explicitly. "
        "All ten corrected trials completed 2,000 clients with zero lost/duplicate answers, "
        "content mismatches or timer inconsistencies. Original failed trials remain baseline evidence.",
        "E5 still sends20 answers/client with uniform0.2-1.0s think time. The think-only offered "
        "load can approach3333 saves/s at2000 active clients, versus66.67/s nominal saves. "
        "This is not measured throughput. The 300-s experiment deadline, 5-s RPC timeout, "
        "100 dropped clients/trial, crash timing, packet capture and durable ACK rules were unchanged."
    ]
    content[12]["paragraphs"][1] = content[12]["paragraphs"][1].replace(
        "and incomplete repetitions", "and observed missed targets")
    content[12]["paragraphs"][-1] = (
        "Keep durability when optimizing latency. Corrected recovery passes five distinct seeds "
        "per server; this does not make every throughput target pass. Further improvement should "
        "address shared generator/server resource contention and the reported latency limits."
    )
    content[13]["paragraphs"][0] = (
        state + ". The corrected E5 driver has its own source identity; application bytes and "
        "all other drivers match the previous tested snapshot. The scope proof records every "
        "unchanged file hash. Older E5 results are not pooled into corrected CIs. Single-host "
        "Docker shares CPU and storage; E1/E5 co-locate generator/server. Independent loss is "
        "not a complete cellular outage model. Full coverage does not eliminate measured failures."
    )
    content[13]["paragraphs"][-1] = (
        "Selected snapshot: " + root.relative_to(ROOT).as_posix()
        + "; baseline_recovery retains earlier E5 trials. Every completed run retains settings, "
        "source identity and artifact hashes. evidence/recovery_change_scope.json records "
        "compatibility; evidence/submission_manifest.json inventories delivered files."
    )
    content[14]["table"][4][1] = state
    content[14]["paragraphs"][3] = (
        "Rebuild this report using model_inputs/build_recovery_report.py --snapshot-root "
        + root.relative_to(ROOT).as_posix()
        + ". Run experiments/validate_evidence.py --root on that snapshot; its full-coverage "
        "and artifact checks must pass. Reproduced experiments should use a fresh output root."
    )
    # The base renderer retains the actual verification count except for its fixed cover cell.
    for section in content:
        section["paragraphs"] = [p.replace("448 tests", f"{passed} tests")
                                 for p in section.get("paragraphs", [])]
        section["paragraphs"] = [base.apply_replacements(p, {
            "seed20261218": "seed 20261218", "sends20": "sends 20",
            "uniform0.2": "uniform 0.2", "approach3333": "approach 3333",
            "at2000": "at 2000", "versus66.67": "versus 66.67",
        }) for p in section["paragraphs"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot-root", type=Path)
    args = parser.parse_args()
    status = json.loads((ROOT / "output/recovery_fixed_status.json").read_text())
    assert status["passed"] and status["runs"] == 10
    proof = json.loads((ROOT / "evidence/recovery_change_scope.json").read_text())
    current = source_identity()
    assert proof["corrected_source_identity"]["source_sha256"] == current["source_sha256"]
    for name, digest in proof["byte_identical_files"].items():
        assert file_hash(ROOT / name) == digest, name
    baseline = ROOT / "results/final_confirmation"
    corrected = ROOT / "results/recovery_fixed"
    snapshot = args.snapshot_root.resolve() if args.snapshot_root else (
        ROOT / "results" / ("submission_recovery_fixed_" + time.strftime("%Y%m%d_%H%M%S")))
    if not args.snapshot_root:
        snapshot.mkdir()
        for marker in baseline.glob("E*/*/*/run.json"):
            if marker.parent.parent.parent.name != "E5_failures":
                shutil.copytree(marker.parent, snapshot / marker.parent.relative_to(baseline))
        shutil.copytree(corrected / "E5_failures", snapshot / "E5_failures")
        shutil.copytree(baseline / "model_inputs", snapshot / "model_inputs")
        shutil.copytree(ROOT / "results/current/model_inputs/actual_store",
                        snapshot / "model_inputs/actual_store", dirs_exist_ok=True)
        historical = snapshot / "baseline_recovery"
        historical.mkdir()
        for name in ("E5_failures", "failed_runs"):
            shutil.copytree(baseline / name, historical / name)
        shutil.copyfile(baseline / "failed_attempts.json", historical / "failed_attempts.json")
        (historical / "README.txt").write_text(
            "Original E5 cohort: 2 completed trials and 8 timed-out attempts. Excluded from corrected E5 CIs.\n"
            "Original run and failure records retain their historical source identities and workspace paths.\n"
            "The preserved raw artifacts are in E5_failures/ and failed_runs/ beside this file.\n")
    shutil.copyfile(ROOT / "evidence/recovery_change_scope.json",
                    snapshot / "model_inputs/recovery_change_scope.json")
    records = list(snapshot.glob("E*/*/*/run.json"))
    assert len(records) == 235
    for marker in records:
        e = marker.parent.parent.parent.name
        expected = current["source_sha256"] if e == "E5_failures" else proof["baseline_source_sha256"]
        assert json.loads(marker.read_text())["identity"]["source_sha256"] == expected, marker
    errors = validate_suite(snapshot)
    assert not errors, errors
    verification = json.loads((ROOT / "evidence/verification_recovery_fix.json").read_text())
    assert verification["identity"]["source_sha256"] == current["source_sha256"]
    assert verification["passed"] == 452 and verification["failures"] == verification["errors"] == 0
    verification["junit"] = verification["junit"].replace("\\", "/")
    old_record = ROOT / "evidence/verification.json"
    previous = json.loads(old_record.read_text())
    if previous["identity"]["source_sha256"] == proof["baseline_source_sha256"]:
        shutil.copyfile(old_record, ROOT / "evidence/verification_50be.json")
    old_record.write_text(json.dumps(verification, indent=2))
    lab_report.attach_results = attach
    from reportlab.pdfgen.canvas import Canvas
    original_draw_string = Canvas.drawString
    def current_footer(self, x, y, text, *args, **kwargs):
        if text == "Online-exam server | evidence-qualified report | 17 December 2026":
            text = text.replace("17 December", "18 December")
        return original_draw_string(self, x, y, text, *args, **kwargs)
    Canvas.drawString = current_footer
    try:
        result = build_submission.build(ROOT / "results/local_verified_retry", snapshot,
                                         ROOT / "output/pdf/final_report.pdf")
    finally:
        Canvas.drawString = original_draw_string
    import fitz
    with fitz.open(ROOT / "output/pdf/final_report.pdf") as document:
        assert 12 <= len(document) <= 15, len(document)
        metadata = document.metadata
        team = json.loads((ROOT / "docs/team_details.json").read_text())
        metadata["author"] = "; ".join(f"{m['name']} ({m['roll_number']})" for m in team["members"])
        metadata["subject"] = "Section B; full selected matrix with corrected E5 recovery client"
        document.set_metadata(metadata)
        document.saveIncr()
    for source in (Path(__file__).resolve(), Path(base.__file__).resolve()):
        target = snapshot / "model_inputs" / source.name
        if source != target.resolve():
            shutil.copyfile(source, target)
    info = {"snapshot_root": snapshot.relative_to(ROOT).as_posix(), "completed_runs": 235,
            "required_runs": 235, "complete": True, "settings_represented": len([c for v in matrix().values() for c in v]),
            "source_identity": current, "report": result,
            "provenance": {"non_E5_source": proof["baseline_source_sha256"],
                           "E5_source": current["source_sha256"],
                           "scope_proof": "evidence/recovery_change_scope.json",
                           "baseline_E5_excluded_from_corrected_CIs": True},
            "report_processor": "build_recovery_report.py"}
    (ROOT / "output/submission_snapshot.json").write_text(json.dumps(info, indent=2))
    if not args.snapshot_root:
        archive_corrected_source(current)
    print(json.dumps(info, indent=2), flush=True)


if __name__ == "__main__":
    main()
