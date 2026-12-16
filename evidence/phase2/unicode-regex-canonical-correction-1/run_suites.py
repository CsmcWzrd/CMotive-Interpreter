#!/usr/bin/env python3
"""Run the unchanged full canonical Unicode and Regex suites sequentially.

This evidence-only controller preserves the aggregate's 900-second suite bound
and each canonical test's original child deadlines. It grants no broad gate pass.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import traceback

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from release_gate import source_fingerprint, test_fingerprint

EXPECTED_SOURCE = "9ba89eab017a51367376f198e369ef097ca0a06e8b335e59e69016200c0ec5ff"
EXPECTED_TESTS = "012d40395bf23dbaaed5937a51e0408a241dc85a7b58238c16827050c0333735"
ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
       "TZ": "UTC", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def sha(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(data)
    return value.hexdigest()


def main():
    receipt = OUT / "receipt.json"
    if receipt.exists():
        raise ValueError("Do not overwrite a retained suite observation")
    build_path = ROOT / "evidence/phase2/product-build-20261215T105052487414Z/receipt.json"
    build = json.loads(build_path.read_text())
    if build["status"] != "PASS" or not build["source_and_sdk_identity_unchanged"]:
        raise ValueError("Required current canonical build receipt is not passing")
    files = dict(build["input_sha256"])
    files.update(build["product_sha256"])
    for name in ("tests/test_unicode.py", "tests/test_unicode.c", "tests/test_regex.py", "tests/test_regex.c",
                 "tests/native_tools.py", "tools/native_evidence.py", "tools/network_build.py", "tools/release_gate.py"):
        files[name] = sha(ROOT / name)
    report = {"format": 1, "status": "RUNNING", "scope": "Full canonical Unicode and Regex suites after coordinated correction",
              "broad_qualification_credit": False, "production_ready": False,
              "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "controller_argv": sys.argv, "controller_cwd": str(Path.cwd()), "helper_sha256": sha(__file__),
              "source_fingerprint": source_fingerprint(), "test_fingerprint": test_fingerprint(),
              "build_receipt": {"path": str(build_path), "sha256": sha(build_path)},
              "environment": ENV, "file_sha256": files, "commands": [],
              "tools": {"python": {"path": str(Path(sys.executable).resolve()), "sha256": sha(Path(sys.executable).resolve())},
                        "cc": {"path": str(Path(shutil.which("cc")).resolve()), "sha256": sha(Path(shutil.which("cc")).resolve())}},
              "original_child_deadlines": {"test_unicode.py": {"compile": 90, "vm": 60, "native_build": 180, "native_run": 90},
                                           "test_regex.py": {"compile": 90, "vm": 45, "native_build": 180, "native_run": 90}}}

    def save():
        staged = receipt.with_suffix(".stage")
        staged.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        staged.replace(receipt)

    started = time.monotonic()
    save()
    try:
        if report["source_fingerprint"] != EXPECTED_SOURCE or report["test_fingerprint"] != EXPECTED_TESTS:
            raise ValueError("Canonical fingerprints differ from root's command-ready identities")
        if any(sha(ROOT / name) != digest for name, digest in files.items()):
            raise ValueError("Canonical inputs or products differ from the successful build receipt")
        report["pre_execution_identity_check"] = True
        save()
        for name, expected in (("test_unicode", 22), ("test_regex", 21)):
            argv = [sys.executable, "-B", "tests/" + name + ".py"]
            stdout, stderr = OUT / (name + ".stdout.log"), OUT / (name + ".stderr.log")
            row = {"name": name, "argv": argv, "cwd": str(ROOT), "environment": ENV,
                   "timeout_seconds": 900, "expected_test_methods": expected, "status": "RUNNING",
                   "stdout": stdout.name, "stderr": stderr.name}
            report["commands"].append(row)
            save()
            print(name + ": RUNNING", flush=True)
            begin = time.monotonic()
            try:
                with stdout.open("xb") as out, stderr.open("xb") as err:
                    process = subprocess.run(argv, cwd=ROOT, env=ENV, stdout=out, stderr=err, timeout=900)
                row["exit_status"] = process.returncode
            except subprocess.TimeoutExpired:
                row.update(exit_status=124, timeout_expired=True)
            finally:
                row.update(elapsed_seconds=time.monotonic() - begin, stdout_sha256=sha(stdout), stderr_sha256=sha(stderr),
                           stdout_bytes=stdout.stat().st_size, stderr_bytes=stderr.stat().st_size)
                save()
            output = stdout.read_text() + stderr.read_text()
            counts = re.findall(r"^Ran (\d+) tests? in ([0-9.]+)s$", output, re.M)
            passed = re.findall(r"^OK(?: \(skipped=(\d+)\))?$", output, re.M)
            row["observed_counts"] = counts
            row["skipped_methods"] = sum(int(value) for value in passed if value)
            row["native_summaries"] = [line for line in stdout.read_text().splitlines()
                                       if line.startswith(("Unicode native ", "Regex native "))]
            row["status"] = "PASS" if (row["exit_status"] == 0 and len(counts) == 1 and
                                                 int(counts[0][0]) == expected and len(passed) == 1 and
                                                 row["skipped_methods"] == 0) else "FAIL"
            save()
            print(name + ": " + row["status"] + " " + str(counts), flush=True)
        report["source_identity_unchanged"] = source_fingerprint() == report["source_fingerprint"]
        report["test_identity_unchanged"] = test_fingerprint() == report["test_fingerprint"]
        report["files_identity_unchanged"] = all(sha(ROOT / name) == digest for name, digest in files.items())
        report["build_receipt_unchanged"] = sha(build_path) == report["build_receipt"]["sha256"]
        report["helper_unchanged"] = sha(__file__) == report["helper_sha256"]
        report["tool_identities_unchanged"] = all(sha(row["path"]) == row["sha256"] for row in report["tools"].values())
        stable = all(report[key] for key in ("source_identity_unchanged", "test_identity_unchanged", "files_identity_unchanged",
                                             "build_receipt_unchanged", "helper_unchanged", "tool_identities_unchanged"))
        report["status"] = "FOCUSED_CANONICAL_SUITES_PASS" if stable and all(row["status"] == "PASS" for row in report["commands"]) else "FOCUSED_CANONICAL_SUITES_FAILED"
    except BaseException as error:
        report.update(status="FOCUSED_CANONICAL_SUITES_FAILED", error_type=type(error).__name__,
                      error=str(error), traceback=traceback.format_exc())
        print(report["traceback"], file=sys.stderr, flush=True)
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        save()
    print(json.dumps({"status": report["status"], "elapsed_seconds": report["elapsed_seconds"],
                      "suites": [{"name": row["name"], "status": row["status"], "observed_counts": row.get("observed_counts")}
                                 for row in report["commands"]]}, indent=2), flush=True)
    return 0 if report["status"] == "FOCUSED_CANONICAL_SUITES_PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
