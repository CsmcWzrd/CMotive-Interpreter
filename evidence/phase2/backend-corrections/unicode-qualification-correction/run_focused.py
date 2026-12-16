#!/usr/bin/env python3
"""Retain two real Unicode tests against external staged headers and Sys.exz.

Original test bodies/deadlines run unchanged except the additive contract case.
Only fixture cleanup is replaced by explicit retention. No canonical writes.
"""
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
import unittest

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1] / "cmotive-phase2"
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}
os.environ.clear()
os.environ.update(ENV)
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]
sha = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    target = OUT / "focused-result.json"
    if target.exists():
        raise ValueError("Do not overwrite a focused observation")
    logs = OUT / "focused-logs"
    logs.mkdir()
    original = json.loads((OUT / "input-identities.json").read_text())
    canonical = original["files"] + [
        {"source": str(ROOT / name), "sha256": sha(ROOT / name)}
        for name in ("libexec/CMotive.exz", "libexec/CMotiveBCC.exz")]
    for row in canonical:
        if sha(row["source"]) != row["sha256"]:
            raise ValueError("Canonical input changed before focused run: " + row["source"])
    staged = {name: sha(OUT / "candidate" / name) for name in
              ("stdlib/include/Sys/Unicode.HMOT", "tests/test_unicode.py", "stdlib/Sys.CMOT")}
    report = {"format": 1, "status": "RUNNING", "qualification_credit": False,
              "scope": "External staged Unicode wrapper and log-parser correction",
              "controller_argv": sys.argv, "controller_cwd": str(Path.cwd()),
              "helper_sha256": sha(__file__), "environment": ENV,
              "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "canonical_inputs": canonical, "staged_inputs": staged, "commands": []}

    def save():
        target.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")

    real_run = subprocess.run

    def observed_run(argv, **kwargs):
        label = "command-" + str(len(report["commands"]) + 1).zfill(3)
        stdout, stderr = [logs / (label + "." + stream) for stream in ("stdout", "stderr")]
        args = [str(part) for part in argv]
        row = {"id": label, "argv": args, "cwd": str(kwargs.get("cwd", Path.cwd())),
               "environment": kwargs.get("env"), "timeout_seconds": kwargs.get("timeout"),
               "tool_sha256": sha(args[0]), "stdout": str(stdout.relative_to(OUT)),
               "stderr": str(stderr.relative_to(OUT)), "status": "RUNNING"}
        row["input_files"] = [{"path": arg, "sha256": sha(arg)} for arg in args[1:]
                              if Path(arg).is_absolute() and Path(arg).is_file()]
        report["commands"].append(row)
        save()
        started = time.monotonic()
        try:
            result = real_run(argv, **kwargs)
            stdout.write_bytes(result.stdout or b"")
            stderr.write_bytes(result.stderr or b"")
            row.update(exit_status=result.returncode,
                       status="COMPLETED" if result.returncode == 0 else "FAILED")
            if "-o" in args:
                artifact = Path(args[args.index("-o") + 1])
                if artifact.is_file():
                    row["output_artifact"] = {"path": str(artifact), "sha256": sha(artifact),
                                              "bytes": artifact.stat().st_size}
            return result
        except BaseException as error:
            row.update(status="FAILED", error_type=type(error).__name__, error=str(error))
            stdout.write_bytes(getattr(error, "stdout", None) or b"")
            stderr.write_bytes(getattr(error, "stderr", None) or b"")
            raise
        finally:
            row.update(elapsed_seconds=time.monotonic() - started,
                       stdout_sha256=sha(stdout), stderr_sha256=sha(stderr),
                       stdout_bytes=stdout.stat().st_size, stderr_bytes=stderr.stat().st_size,
                       tool_sha256_after=sha(args[0]))
            save()

    started = time.monotonic()
    save()
    try:
        binary = ROOT / "bin/CMotiveBCC"
        library = OUT / "candidate/stdlib/Sys.exz"
        result = observed_run([str(binary), str(OUT / "candidate/stdlib/Sys.CMOT"),
                               "-I", str(OUT / "candidate/stdlib/include"), "--library",
                               "--module", "Sys", "-o", str(library)],
                              cwd=OUT / "candidate", env=ENV, capture_output=True, timeout=90)
        if result.returncode or result.stderr or not library.is_file():
            raise ValueError("External staged Sys.exz build failed")
        spec = importlib.util.spec_from_file_location("staged_unicode_suite", OUT / "candidate/tests/test_unicode.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        class RetainedUnicodeCase(module.UnicodeServices):
            def setUp(self):
                self.directory = OUT / "retained-fixtures" / self._testMethodName
                self.directory.mkdir(parents=True)
                self.sequence = 0

        names = ("test_mode_flags_and_null_locale_reject",
                 "test_null_locale_preserves_host_error_in_header_and_library")
        subprocess.run = observed_run
        try:
            with (OUT / "focused-unittest.log").open("x") as stream:
                result = unittest.TextTestRunner(stream=stream, verbosity=2).run(
                    unittest.TestSuite(RetainedUnicodeCase(name) for name in names))
        finally:
            subprocess.run = real_run
        report["tests"] = {"names": names, "run": result.testsRun, "successful": result.wasSuccessful(),
                           "failures": len(result.failures), "errors": len(result.errors),
                           "log": "focused-unittest.log", "log_sha256": sha(OUT / "focused-unittest.log")}
        if not result.wasSuccessful():
            raise ValueError("Focused staged Unicode cases failed; fixtures retained")
        for row in canonical:
            if sha(row["source"]) != row["sha256"]:
                raise ValueError("Canonical input changed during focused run: " + row["source"])
        if any(sha(OUT / "candidate" / name) != value for name, value in staged.items()):
            raise ValueError("Staged input changed during focused run")
        if sha(__file__) != report["helper_sha256"]:
            raise ValueError("Focused helper changed")
        report.update(status="FOCUSED_STAGED_UNICODE_PASS", canonical_inputs_unchanged=True,
                      staged_inputs_unchanged=True, staged_library={"path": str(library), "sha256": sha(library),
                                                                   "bytes": library.stat().st_size})
    except BaseException as error:
        report.update(status="FOCUSED_STAGED_UNICODE_FAILED", error_type=type(error).__name__,
                      error=str(error), traceback=traceback.format_exc())
        print(report["traceback"], file=sys.stderr, flush=True)
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        save()
    print(json.dumps({"status": report["status"], "tests": report.get("tests"),
                      "commands": len(report["commands"]), "elapsed_seconds": report["elapsed_seconds"]}, indent=2))
    return 0 if report["status"] == "FOCUSED_STAGED_UNICODE_PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
