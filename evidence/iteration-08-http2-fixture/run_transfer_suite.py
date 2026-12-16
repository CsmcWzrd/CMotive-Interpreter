#!/usr/bin/env python3
"""Retain one full transfer-suite execution after the reviewed fixture fix."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
spec = importlib.util.spec_from_file_location("http2_fixture_gate", ROOT / "tools/release_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def identity():
    return {"source_fingerprint": gate.source_fingerprint(),
            "test_fingerprint": gate.test_fingerprint(),
            "binary_sha256": gate.current_binary_hashes(),
            "fixture_sha256": {name: gate.sha(ROOT / name) for name in
                              ("tests/network_fixtures.py", "tests/test_network_transfer.py")}}


def main():
    before = identity()
    environment = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    for name in list(environment):
        if name.startswith("CMOTIVE_") or name.startswith("LD_"):
            environment.pop(name)
    command = [sys.executable, "-B", "tests/test_network_transfer.py"]
    log = OUT / "transfer-suite.log"
    started = time.monotonic()
    with log.open("wb") as output:
        result = subprocess.run(command, cwd=ROOT, env=environment, stdout=output,
                                stderr=subprocess.STDOUT, timeout=300)
    errors = gate.network_unittest_result_errors(log.read_text(errors="replace"), 48, 0,
                                                "complete transfer suite after HTTP/2 fixture fix")
    unchanged = before == identity()
    report = {"scope": "one complete 48-method transfer suite; no retry of a failed qualification",
              "status": "PASS" if result.returncode == 0 and not errors and unchanged else "FAIL",
              "command": command, "cwd": str(ROOT), "exit": result.returncode,
              "test_methods": 48, "skipped_methods": 0, "raw_result_errors": errors,
              "identity_unchanged": unchanged, **before,
              "elapsed_seconds": round(time.monotonic() - started, 6),
              "log": log.name, "log_sha256": gate.sha(log),
              "harness_sha256": gate.sha(Path(__file__))}
    (OUT / "transfer-suite-result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2), flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
