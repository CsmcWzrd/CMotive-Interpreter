#!/usr/bin/env python3
"""Preserve the fixed diagnostic allowlist; never remove a source or worktree.

This is archival bookkeeping, not a build, test, or qualification command.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import stat

REPORT_SHA256 = "fd6ec594858343fe0ad6105e8bba7a7c93906716c9da91a32710e76a723cfded"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def metadata(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode), "not a regular file: " + str(path))
    data = path.read_bytes()
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "mode": format(stat.S_IMODE(info.st_mode), "04o")}


def safe_relative(value):
    path = PurePosixPath(value)
    require(not path.is_absolute() and path.as_posix() == value and
            all(part not in {"", ".", ".."} for part in path.parts),
            "unsafe relative path: " + repr(value))
    return Path(*path.parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--packet", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    root, packet = args.project.resolve(), args.packet.resolve()
    require(packet == Path(__file__).resolve().parent, "packet must contain this helper")
    require(not (packet / "manifest.json").exists(), "preservation manifest already exists")
    require(metadata(args.report)["sha256"] == REPORT_SHA256, "preflight report identity changed")
    report = json.loads(args.report.read_text())
    rows = report["supplemental_diagnostics"]
    require(len(rows) == 48 and len({row["path"] for row in rows}) == 48,
            "expected 48 distinct diagnostic files")
    require(sum(row["bytes"] for row in rows) == 4310348, "unexpected diagnostic byte total")
    candidates = [safe_relative(row["path"]) for row in report["generated_worktree_candidates"]]
    sources = []
    for row in rows:
        relative = safe_relative(row["path"])
        require(any(relative.is_relative_to(candidate) for candidate in candidates),
                "diagnostic lies outside generated worktree allowlist")
        source = root / relative
        require(source.resolve() == source, "source path traverses a symlink: " + str(source))
        expected = {key: row[key] for key in ("sha256", "bytes", "mode")}
        require(metadata(source) == expected, "source diagnostic changed: " + row["path"])
        target = packet / "diagnostics" / relative
        require(not target.exists() and not target.is_symlink(), "destination already exists: " + str(target))
        sources.append((row, source, target))

    # Validate the whole allowlist before the first diagnostic copy.
    saved_rows = []
    for row, source, target in sources:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        expected = {key: row[key] for key in ("sha256", "bytes", "mode")}
        require(metadata(source) == expected, "source changed during copy: " + row["path"])
        require(metadata(target) == expected, "copied diagnostic mismatch: " + row["path"])
        saved_rows.append({"source_path": row["path"],
                           "retained_path": target.relative_to(packet).as_posix(), **expected})

    retained_report = packet / "provider-disk-preflight.json"
    require(not retained_report.exists(), "retained report already exists")
    shutil.copy2(args.report, retained_report)
    require(metadata(retained_report) == metadata(args.report), "retained report mismatch")
    auxiliary = []
    for name in ("README.md", "preserve_diagnostics.py", "preflight_provider_worktrees.py",
                 "provider-disk-preflight.json"):
        path = packet / name
        auxiliary.append({"path": name, **metadata(path)})
    manifest = {
        "format": 1,
        "status": "PRESERVED_AND_BYTE_VERIFIED",
        "scope": "Supplemental configure/CTest diagnostic preservation only; no execution or qualification credit.",
        "source_project_at_capture": str(root),
        "preflight_report_sha256": REPORT_SHA256,
        "generated_full_worktrees_and_objects_omitted": True,
        "archives_recipes_sdk_and_raw_command_proof_retained_in_project": True,
        "files_deleted_or_moved": False,
        "diagnostic_file_count": len(saved_rows),
        "diagnostic_logical_bytes": sum(row["bytes"] for row in saved_rows),
        "diagnostic_files": saved_rows,
        "auxiliary_files": auxiliary,
        "generated_worktree_candidates": report["generated_worktree_candidates"],
        "retain_unchanged": report["retain_unchanged"],
    }
    target = packet / "manifest.json"
    with target.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    target.chmod(0o644)
    print(json.dumps({"status": manifest["status"], "diagnostic_files": len(saved_rows),
                      "diagnostic_logical_bytes": manifest["diagnostic_logical_bytes"],
                      "manifest": metadata(target), "files_deleted_or_moved": False,
                      "execution_credit": False}, indent=2))


if __name__ == "__main__":
    main()
