#!/usr/bin/env python3
"""Retain the focused receipt-consistency evidence; never run full qualification."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True
PACKET = Path(__file__).resolve().parent
ROOT = PACKET.parents[1]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(name, value):
    (PACKET / name).write_text(json.dumps(value, indent=2) + "\n")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    gate = load("retained_consistency_gate", ROOT / "tools/release_gate.py")
    before = {"source_fingerprint": gate.source_fingerprint(),
              "test_fingerprint": gate.test_fingerprint()}
    command = [sys.executable, "-B", "tests/test_release_evidence.py"]
    started = time.monotonic()
    log = PACKET / "focused-tests.log"
    with log.open("wb") as output:
        result = subprocess.run(command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT,
                                env=dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1"),
                                timeout=120)
    text = log.read_text(errors="replace")
    errors = gate.network_unittest_result_errors(text, 29, 0, "focused receipt-consistency tests")
    focused = {"scope": "focused synthetic receipt-regression suite; not compiler/VM qualification",
               "command": command, "cwd": str(ROOT), "exit": result.returncode,
               "status": "PASS" if result.returncode == 0 and not errors else "FAIL",
               "test_methods": 29, "skipped_methods": 0,
               "elapsed_seconds": round(time.monotonic() - started, 6),
               "log": log.name, "log_sha256": sha(log), "raw_result_errors": errors}
    save("focused-result.json", focused)
    if focused["status"] != "PASS":
        raise RuntimeError("Focused tests failed; retained raw log must be reviewed")

    # Reapply the same inconsistent metadata/log combination to the corrected
    # gate using the existing fixture's temporary mocked ROOT. No real receipt
    # is read, rewritten or relabeled by this regression.
    fixture = load("retained_consistency_fixture", ROOT / "tests/test_release_evidence.py")
    case = fixture.ReleaseEvidence(methodName="test_current_complete_network_evidence_is_accepted")
    case.setUp()
    try:
        baseline = case.errors("network", case.network)
        report = copy.deepcopy(case.network)
        row = report["suites"][0]
        row["log_sha256"] = case.write(row["log"], b"Ran 1 test in 0.1s\n\nFAILED (failures=1)\n")
        rejected = case.errors("network", report)
        if baseline or not any(": raw unittest result " in item for item in rejected):
            raise AssertionError("Corrected gate did not distinguish valid and contradictory receipts")
        save("counterexample-after-fix.json", {
            "scope": "isolated synthetic receipt validation; canonical files unchanged",
            "baseline_errors": baseline,
            "contradictory_failed_unittest_log_errors": rejected,
            "failure_log_was_accepted": not rejected,
        })
    finally:
        case.doCleanups()

    (PACKET / "real-logs").mkdir(exist_ok=True)
    rows = []
    for name in ("test_web_backend", "test_backend_services", "test_network_transfer",
                 "test_ssh_snmp", "test_tls_quic", "test_database", "test_noncopyable",
                 "ssh-snmp-asan-ubsan"):
        source = ROOT / "evidence" / ("network-" + name + ".log")
        retained = PACKET / "real-logs" / source.name
        data = source.read_bytes()
        retained.write_bytes(data)
        count = 4 if name == "ssh-snmp-asan-ubsan" else gate.platform_evidence.unittest_count(
            ROOT / "tests" / (name + ".py"))
        skipped = int(name == "test_tls_quic")
        errors = gate.network_unittest_result_errors(
            data.decode("utf-8", "replace"), count, skipped, name,
            allow_strict_lsan_skip=name == "test_tls_quic")
        rows.append({"name": name, "expected_methods": count, "expected_skips": skipped,
                     "source_log": source.relative_to(ROOT).as_posix(),
                     "retained_log": retained.relative_to(PACKET).as_posix(),
                     "log_sha256": sha(retained), "raw_result_accepted": not errors,
                     "raw_result_errors": errors})
    save("real-log-assessment.json", {
        "scope": "read-only raw-format assessment of prior completed and interrupted logs",
        "execution_rerun": False,
        "qualification_receipt_freshness_claim": False,
        "accepted_complete_logs": sum(row["raw_result_accepted"] for row in rows),
        "rejected_logs": sum(not row["raw_result_accepted"] for row in rows),
        "logs": rows,
    })

    patch_command = ["git", "apply", "--reverse", "--check", str(PACKET / "minimal.patch")]
    checked = subprocess.run(patch_command, cwd=ROOT, capture_output=True, text=True, timeout=30)
    save("minimal-diff-check.json", {"command": patch_command, "cwd": str(ROOT),
         "exit": checked.returncode, "stdout": checked.stdout, "stderr": checked.stderr,
         "status": "PASS" if checked.returncode == 0 else "FAIL",
         "patch_sha256": sha(PACKET / "minimal.patch"),
         "scope": "read-only reverse-application check; source files were not modified"})
    if checked.returncode:
        raise RuntimeError("Minimal patch does not match the current files")
    after = {"source_fingerprint": gate.source_fingerprint(),
             "test_fingerprint": gate.test_fingerprint()}
    if after != before:
        raise AssertionError("Implementation or test inputs changed during focused retention")
    save("fingerprints.json", {**after, "unchanged_during_focused_retention": True,
         "changed_file_sha256": {name: sha(ROOT / name) for name in
                                ("tools/release_gate.py", "tests/test_release_evidence.py")},
         "retention_harness_sha256": sha(__file__)})
    print(json.dumps({"status": "PASS", "focused_test_methods": 29,
                      "accepted_complete_raw_logs": sum(row["raw_result_accepted"] for row in rows),
                      "rejected_raw_logs": sum(not row["raw_result_accepted"] for row in rows),
                      **after}, indent=2))


if __name__ == "__main__":
    main()
