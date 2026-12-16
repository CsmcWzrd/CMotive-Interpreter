#!/usr/bin/env python3
"""Capture the unchanged development runtime packager invocation and identities."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.dont_write_bytecode = True
BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "cmotive-phase2"
sys.path.insert(0, str(ROOT / "tools"))
from release_gate import source_fingerprint, test_fingerprint


def sha(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(data)
    return value.hexdigest()


def main():
    report = BASE / "recovery/phase2-corrected-runtime-report.json"
    errors = report.with_name("phase2-corrected-runtime-package.stderr")
    launch = report.with_name("phase2-corrected-runtime-package-launch.json")
    if any(path.exists() for path in (report, errors, launch)):
        raise ValueError("Do not overwrite an existing package execution record")
    helper = BASE / "recovery/package_phase2.py"
    if sha(helper) != "d3782b083ed474a37b5da422fc20e5e6e8a5e9f969904ec9d78829b4ef93a369":
        raise ValueError("Reviewed packager identity changed")
    source, tests = source_fingerprint(), test_fingerprint()
    if source != "9ba89eab017a51367376f198e369ef097ca0a06e8b335e59e69016200c0ec5ff" or tests != "7e737b63fb8934b55d1bae9abb86fe867d0edee25dd7bd6ba81fdb097e792a6e":
        raise ValueError("Canonical source/tests differ from root's publication identities")
    archive = BASE / "deliverables/CMotive-Interpreter-0.9.0-dev-Linux-x86_64-development-runtime.zip"
    argv = [sys.executable, "-B", str(helper), "--root", str(ROOT), "--profile", "runtime",
            "--require-complete", "--format", "zip", "--output", str(archive)]
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C", "LC_ALL": "C", "TZ": "UTC",
           "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    record = {"format": 1, "status": "RUNNING", "scope": "Corrected development runtime archive; no release gate promotion",
              "argv": argv, "cwd": str(BASE), "environment": env, "timeout_seconds": 300,
              "controller_sha256": sha(__file__), "helper_sha256": sha(helper),
              "source_fingerprint": source, "test_fingerprint": tests,
              "replaced_local_archive_sha256": sha(archive), "prior_archive_preserved_by_root_in_library": True}
    launch.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    begin = time.monotonic()
    try:
        with report.open("xb") as stdout, errors.open("xb") as stderr:
            result = subprocess.run(argv, cwd=BASE, env=env, stdout=stdout, stderr=stderr, timeout=300)
        record.update(exit_status=result.returncode, seconds=time.monotonic() - begin,
                      stdout_sha256=sha(report), stderr_sha256=sha(errors))
        if result.returncode or errors.stat().st_size:
            raise ValueError("Corrected runtime packager failed; raw report/errors retained")
        packaged = json.loads(report.read_text())
        if packaged["status"] != "ARCHIVE_INTEGRITY_PASS_NOT_PRODUCTION" or sha(archive) != packaged["sha256"]:
            raise ValueError("Runtime archive/report identity mismatch")
        record.update(status="PASS", archive=packaged, source_identity_unchanged=source_fingerprint() == source,
                      test_identity_unchanged=test_fingerprint() == tests, helper_identity_unchanged=sha(helper) == record["helper_sha256"])
        if not all(record[key] for key in ("source_identity_unchanged", "test_identity_unchanged", "helper_identity_unchanged")):
            raise ValueError("Publication inputs changed")
        print(json.dumps(packaged, indent=2), flush=True)
    except BaseException as error:
        record.update(status="FAIL", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        launch.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
