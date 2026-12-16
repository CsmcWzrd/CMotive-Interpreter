#!/usr/bin/env python3
"""Preserve corrected runtime proof without duplicating the extracted input ZIP."""
import hashlib
import json
from pathlib import Path
import shutil
import stat

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "cmotive-phase2"


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    source = BASE / "recovery/development-runtime-validation-2"
    target = ROOT / "evidence/phase2/runtime-distribution-corrected"
    if target.exists():
        raise ValueError("Never overwrite preserved runtime proof")
    old_map_path = ROOT / "evidence/phase2/runtime-distribution/PRESERVATION-MAP.json"
    if sha(old_map_path) != "943d9885ecd80c24102b413a6ae04467324a10fcfb5e06b5e448bc0ff18bf0ce":
        raise ValueError("Original v0 preservation map changed")
    old_map = json.loads(old_map_path.read_text())
    for row in old_map["files"]:
        if sha(ROOT / row["retained_path"]) != row["sha256"]:
            raise ValueError("Original v0 retained evidence changed")
    report = json.loads((source / "runtime-validation.json").read_text())
    if report["status"] != "DEVELOPMENT_RUNTIME_VALIDATION_PASS_NOT_PRODUCTION":
        raise ValueError("Fresh corrected runtime validation has not passed")
    if sha(report["archive"]["path"]) != report["archive"]["sha256"]:
        raise ValueError("Validated runtime ZIP changed")
    target.mkdir(parents=True)
    rows = []

    def retain(original, relative):
        if original.is_symlink() or not original.is_file():
            raise ValueError("Evidence must be an ordinary file: " + str(original))
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        before = sha(original)
        shutil.copy2(original, destination)
        mode = stat.S_IMODE(original.stat().st_mode)
        if sha(destination) != before or sha(original) != before or stat.S_IMODE(destination.stat().st_mode) != mode:
            raise ValueError("Evidence copy identity mismatch")
        rows.append({"original_path": str(original), "path_below_preservation_root": relative.as_posix(),
                     "retained_path": destination.relative_to(ROOT).as_posix(), "sha256": before,
                     "bytes": original.stat().st_size, "mode": mode})

    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if relative.parts[0] == "relocated runtime with spaces café":
            continue
        if path.is_file():
            retain(path, relative)
    for name in ("phase2-corrected-runtime-report.json", "phase2-corrected-runtime-package-launch.json",
                 "phase2-corrected-runtime-package.stderr", "package_phase2.py", "run_corrected_runtime_package.py"):
        retain(BASE / "recovery" / name, Path("package-controller") / name)
    retain(Path(__file__).resolve(), Path("preserve_corrected_runtime_proof.executed.py"))
    record = {"format": 1, "status": "CORRECTED_RUNTIME_PROOF_PRESERVED", "production_ready": False,
              "qualification_credit": False, "release_gate_promoted": False, "archive": report["archive"],
              "original_validation_directory": str(source), "preservation_directory": str(target),
              "original_report": str(source / "runtime-validation.json"),
              "retained_report_sha256": sha(target / "runtime-validation.json"),
              "path_mapping_policy": "Reports preserve the exact observed absolute paths. Map raw results and generated outputs through this file inventory; no historical path is rewritten.",
              "excluded_paths": [{"path": str(source / "relocated runtime with spaces café"),
                                  "reason": "Extracted input tree remains externally retained and is exactly reproducible from the pinned saved runtime ZIP. It is excluded here to avoid duplicating the runtime payload.",
                                  "archive_sha256": report["archive"]["sha256"]}],
              "original_v0_evidence": {"preservation_map_path": str(old_map_path), "preservation_map_sha256": sha(old_map_path),
                                       "verified_unchanged_retained_files": len(old_map["files"]),
                                       "prior_archive_sha256": old_map["archive"]["sha256"],
                                       "prior_archive_saved_in_library_by_root": True},
              "retained_file_count": len(rows), "retained_bytes": sum(row["bytes"] for row in rows), "files": rows}
    (target / "PRESERVATION-MAP.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": record["status"], "files": len(rows), "bytes": record["retained_bytes"],
                      "map_sha256": sha(target / "PRESERVATION-MAP.json"),
                      "original_v0_files_unchanged": len(old_map["files"])}, indent=2))


if __name__ == "__main__":
    main()
