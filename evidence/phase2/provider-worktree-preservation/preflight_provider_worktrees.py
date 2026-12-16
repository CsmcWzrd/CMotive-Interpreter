#!/usr/bin/env python3
"""Read-only verification of this packet and optional live worktree/SDK inputs.

The original preflight used inline inspection commands. This retained helper
reproduces its scoped file comparisons and worktree-denied SDK inventory check;
it does not claim to be the original command transcript or run product tests.
Output goes only to stdout. No source files, SDK records, or worktrees are changed.
"""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def metadata(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode), "not a regular file: " + str(path))
    data = path.read_bytes()
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "mode": format(stat.S_IMODE(info.st_mode), "04o")}


def compare(path, expected):
    actual = metadata(path)
    require(actual == {key: expected[key] for key in actual}, "metadata mismatch: " + str(path))


def sdk_inventory(root):
    forbidden = [str(root / "3rd_party/build"), str(root / "3rd_party/sources")]
    attempts = []

    def audit(event, arguments):
        if event not in {"open", "os.scandir", "os.listdir"} or not arguments:
            return
        value = arguments[0]
        if not isinstance(value, (str, bytes, os.PathLike)):
            return
        absolute = os.path.abspath(os.fsdecode(value))
        if any(absolute == prefix or absolute.startswith(prefix + os.sep) for prefix in forbidden):
            attempts.append({"event": event, "path": absolute})
            raise RuntimeError("read of generated worktree denied: " + absolute)

    sys.addaudithook(audit)
    sys.path.insert(0, str(root / "tools"))
    network = importlib.import_module("network_build")
    native = importlib.import_module("native_evidence")
    clean = importlib.import_module("check_clean_build")
    require(clean.ROOT.resolve() == root, "clean-build helper belongs to another source tree")
    states = network.verify_sdk(root)
    sdk = network.sdk_manifest(root)
    inputs = network.source_inputs(root)
    dependencies = native.dependency_sources(root)
    clean_inputs = clean.snapshot_paths()
    lock = json.loads((root / "3rd_party/lock.json").read_text())
    return {
        "status": "PASS",
        "method": "Audit hook denied open/scandir/listdir under generated build/source prefixes",
        "curl_state": states["curl_patch"]["status"],
        "backend_state": states["backend_providers"]["status"],
        "sdk_files": len(sdk),
        "sdk_manifest_sha256": hashlib.sha256(json.dumps(sdk, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "locked_libraries": len(lock["libraries"]),
        "dependency_sources_validated": isinstance(dependencies, dict),
        "shared_source_inputs": len(inputs),
        "clean_build_source_inputs": len(clean_inputs),
        "forbidden_access_attempts": attempts,
        "broad_tests_executed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--compare-originals", action="store_true")
    parser.add_argument("--sdk-read-only", action="store_true")
    args = parser.parse_args()
    packet = args.packet.resolve()
    manifest_path = packet / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    require(manifest.get("format") == 1 and manifest.get("diagnostic_file_count") == 48,
            "invalid preservation manifest")
    rows = manifest["diagnostic_files"]
    require(len(rows) == 48 and len({row["retained_path"] for row in rows}) == 48,
            "unexpected retained diagnostic inventory")
    root = args.project.resolve() if args.project else None
    require(not (args.compare_originals or args.sdk_read_only) or root is not None,
            "live inspection requires --project")
    for row in rows:
        compare(packet / row["retained_path"], row)
        if args.compare_originals:
            compare(root / row["source_path"], row)
    for row in manifest["auxiliary_files"]:
        compare(packet / row["path"], row)
    expected = {row["retained_path"] for row in rows}
    actual = {p.relative_to(packet).as_posix() for p in (packet / "diagnostics").rglob("*") if p.is_file()}
    require(expected == actual, "unexpected or missing retained diagnostic files")
    total = sum(row["bytes"] for row in rows)
    require(total == manifest["diagnostic_logical_bytes"] == 4310348, "diagnostic size mismatch")
    result = {
        "format": 1,
        "status": "PASS",
        "scope": "Archival hash/mode/readback and optional read-only inventory checks; no execution or qualification credit.",
        "manifest": metadata(manifest_path),
        "diagnostic_files_verified": len(rows),
        "diagnostic_logical_bytes": total,
        "auxiliary_files_verified": len(manifest["auxiliary_files"]),
        "compared_original_files": bool(args.compare_originals),
        "files_deleted_or_moved": False,
        "broad_tests_executed": False,
    }
    if args.sdk_read_only:
        result["sdk_read_only_inventory"] = sdk_inventory(root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
