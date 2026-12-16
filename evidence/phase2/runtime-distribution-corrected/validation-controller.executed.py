#!/usr/bin/env python3
"""Retain the exact unchanged runtime-validator invocation and controller output."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parents[1]


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    output = BASE / "recovery/development-runtime-validation-2"
    launch = BASE / "recovery/phase2-corrected-runtime-validation-launch.json"
    stdout = BASE / "recovery/phase2-corrected-runtime-validation.stdout"
    stderr = BASE / "recovery/phase2-corrected-runtime-validation.stderr"
    if any(path.exists() for path in (output, launch, stdout, stderr)):
        raise ValueError("Never overwrite a prior runtime validation")
    validator = BASE / "recovery/validate_phase2_runtime.py"
    helper = BASE / "cmotive-phase2/tools/native_evidence.py"
    expected_validator = "69493b77bcd4c8124243a0691c95808370e230edfc859c8d4f8130f6c7d7ebbb"
    expected_helper = "029f63101fc588c97df49b137f5cefda1bb4dca70aab290757848caaad3f3a0b"
    if sha(validator) != expected_validator or sha(helper) != expected_helper:
        raise ValueError("Reviewed validator/helper changed")
    archive = BASE / "deliverables/CMotive-Interpreter-0.9.0-dev-Linux-x86_64-development-runtime.zip"
    argv = [sys.executable, "-B", str(validator), "--archive", str(archive),
            "--archive-sha256", "2f785a37b71ecb089e8e98299439b95c4c9bbca0ba77d8378c20b7dea7d3fffc",
            "--output-dir", str(output), "--native-helper", str(helper),
            "--native-helper-sha256", expected_helper]
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C", "LC_ALL": "C", "TZ": "UTC",
           "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    record = {"format": 1, "status": "RUNNING", "argv": argv, "cwd": str(BASE), "environment": env,
              "timeout_seconds": 300, "validator_sha256": expected_validator, "native_helper_sha256": expected_helper,
              "controller_sha256": sha(__file__), "qualification_credit": False}
    launch.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    begin = time.monotonic()
    try:
        with stdout.open("xb") as out, stderr.open("xb") as err:
            result = subprocess.run(argv, cwd=BASE, env=env, stdout=out, stderr=err, timeout=300)
        record.update(exit_status=result.returncode, seconds=time.monotonic() - begin,
                      stdout_sha256=sha(stdout), stderr_sha256=sha(stderr),
                      runtime_report_sha256=sha(output / "runtime-validation.json"))
        observed = json.loads((output / "runtime-validation.json").read_text())
        if result.returncode or observed["status"] != "DEVELOPMENT_RUNTIME_VALIDATION_PASS_NOT_PRODUCTION":
            raise ValueError("Corrected runtime validation failed; evidence retained")
        record["status"] = "PASS"
        print(stdout.read_text(), end="", flush=True)
    except BaseException as error:
        record.update(status="FAIL", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        launch.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
        if output.is_dir():
            shutil.copy2(launch, output / "controller-invocation.json")
            shutil.copy2(__file__, output / "validation-controller.executed.py")
            for source in (stdout, stderr):
                if source.is_file():
                    shutil.copy2(source, output / source.name)


if __name__ == "__main__":
    main()
