#!/usr/bin/env python3
"""Run the unchanged sorting oracle once with retained evidence.

This diagnostic preserves its generated CMotive/EXZ fixtures, every subprocess
argument, the existing 60-second compilation / 30-second VM limits, output and
immediate failure traceback. It never turns a diagnostic result into a release
qualification receipt or automatically retries a failure.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import time
import traceback
import types
import unittest


TEST_METHOD = "test_all_sort_algorithms_against_independent_oracle"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bytes_from(value):
    if value is None:
        return b""
    return value if isinstance(value, bytes) else value.encode("utf-8", errors="surrogateescape")


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


class ProcessRecorder:
    """A module-local subprocess proxy; forwards every original call unchanged."""

    def __init__(self, directory, report, save, expected_timeouts):
        self.directory = Path(directory)
        self.report = report
        self.save = save
        self.expected_timeouts = tuple(expected_timeouts)

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def run(self, *args, **kwargs):
        index = len(self.report["commands"])
        if index >= len(self.expected_timeouts) or kwargs.get("timeout") != self.expected_timeouts[index]:
            raise RuntimeError("Unexpected diagnostic subprocess count or changed timeout; no child started")
        argv = args[0] if args else kwargs["args"]
        row = {
            "index": index,
            "argv": [os.fspath(value) for value in argv],
            "cwd": os.fspath(kwargs.get("cwd", Path.cwd())),
            "timeout_seconds": kwargs["timeout"],
            "status": "RUNNING",
        }
        self.report["commands"].append(row)
        self.save()
        started = time.monotonic()
        result = None
        stdout = stderr = None
        try:
            result = subprocess.run(*args, **kwargs)
            stdout, stderr = result.stdout, result.stderr
            row.update(status="EXITED", exit=result.returncode, timed_out=False)
            return result
        except BaseException as error:
            stdout, stderr = getattr(error, "stdout", None), getattr(error, "stderr", None)
            row.update(status="ERROR", exit=None, timed_out=isinstance(error, subprocess.TimeoutExpired), exception_class=type(error).__name__, exception=str(error))
            raise
        finally:
            row["wall_seconds"] = round(time.monotonic() - started, 6)
            for label, value in (("stdout", stdout), ("stderr", stderr)):
                path = self.directory / ("command-" + str(index) + "." + label)
                path.write_bytes(bytes_from(value))
                row[label + "_file"] = path.name
                row[label + "_sha256"] = digest(path)
            self.save()


class ImmediateResult(unittest.TextTestResult):
    """Emit traceback when a failure arrives, before fixture cleanup or waiting."""

    def _immediate(self, test, error):
        self.stream.writeln("\nIMMEDIATE FAILURE: " + test.id())
        self.stream.writeln(self._exc_info_to_string(error, test))
        self.stream.flush()

    def addError(self, test, error):
        self._immediate(test, error)
        super().addError(test, error)

    def addFailure(self, test, error):
        self._immediate(test, error)
        super().addFailure(test, error)

    def addSubTest(self, test, subtest, error):
        if error is not None:
            self._immediate(subtest, error)
        super().addSubTest(test, subtest, error)


def input_inventory(source_root, artifact_root):
    result = {}
    selected = [("test", source_root / "tests/test_sys_stdlib.py")]
    for directory in ("src", "stdlib", "bin", "lib", "libexec", "3rd_party/install/lib"):
        for path in (artifact_root / directory).rglob("*"):
            if path.is_file() and path.suffix != ".pyc" and "__pycache__" not in path.parts:
                selected.append((path.relative_to(artifact_root).as_posix(), path))
    for name, path in sorted(selected):
        result[name] = {"sha256": digest(path), "bytes": path.stat().st_size, "mode": stat.S_IMODE(path.stat().st_mode)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True, help="Preserved root containing the unchanged test")
    parser.add_argument("--artifact-root", type=Path, help="Isolated compiler/VM/stdlib root; defaults to source-root")
    parser.add_argument("--output", type=Path, required=True, help="Fresh evidence directory; existing directories are refused")
    parser.add_argument("--profile", choices=("ordinary", "thread"), required=True)
    args = parser.parse_args()
    source_root = args.source_root.resolve(strict=True)
    artifact_root = (args.artifact_root or source_root).resolve(strict=True)
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    fixture = directory / "fixture"
    fixture.mkdir()
    original_test = source_root / "tests/test_sys_stdlib.py"
    before = input_inventory(source_root, artifact_root)
    write_json(directory / "input-before.json", before)
    report = {
        "format": 1,
        "status": "RUNNING",
        "scope": "One preserved sorting-oracle test, new diagnostic only",
        "qualification_credit": False,
        "original_interrupted_cause_resolved": False,
        "profile": args.profile,
        "source_root": str(source_root),
        "artifact_root": str(artifact_root),
        "test_method": TEST_METHOD,
        "test_source_sha256": digest(original_test),
        "runner_sha256": digest(__file__),
        "commands": [],
        "host": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
        "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "compile_timeout_seconds": 60,
        "vm_timeout_seconds": 30,
        "fixture_directory": str(fixture),
        "fixture_retention": "Always retained, including exceptions and timeouts",
    }
    for name in ("TSAN_OPTIONS", "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS", "LD_PRELOAD", "LD_LIBRARY_PATH"):
        if name in os.environ:
            report.setdefault("runtime_environment", {})[name] = os.environ[name]

    def save():
        write_json(directory / "result.json", report)

    save()
    sys.dont_write_bytecode = True
    result = None
    started = time.monotonic()
    try:
        specification = importlib.util.spec_from_file_location("cmotive_preserved_sorting_test", original_test)
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        module.COMPILER = artifact_root / "bin/CMotiveBCC"
        module.VM = artifact_root / "bin/CMotive"
        module.INCLUDE = artifact_root / "stdlib/include"
        module.ROOT = artifact_root
        module.subprocess = ProcessRecorder(directory, report, save, (60, 30))

        def retained_setup(self):
            self.directory = fixture
            self.temp = types.SimpleNamespace(name=str(fixture), cleanup=lambda: None)

        retained_class = type("RetainedSortingOracle", (module.SysExecution,), {"setUp": retained_setup})
        suite = unittest.TestSuite([retained_class(TEST_METHOD)])
        with (directory / "unittest.log").open("w", buffering=1) as stream:
            runner = unittest.TextTestRunner(stream=stream, verbosity=2, failfast=True, resultclass=ImmediateResult)
            result = runner.run(suite)
        report.update(tests_run=result.testsRun, errors=len(result.errors), failures=len(result.failures), skips=len(result.skipped))
        report["status"] = "DIAGNOSTIC_PASS" if result.wasSuccessful() and result.testsRun == 1 and not result.skipped else "DIAGNOSTIC_FAIL"
        if report["status"] == "DIAGNOSTIC_PASS" and [item["timeout_seconds"] for item in report["commands"]] != [60, 30]:
            report["status"] = "DIAGNOSTIC_CONTRACT_FAILURE"
    except BaseException as error:
        report.update(status="DIAGNOSTIC_INTERRUPTED_OR_ERROR", exception_class=type(error).__name__, exception=str(error))
        with (directory / "harness-traceback.log").open("w") as stream:
            traceback.print_exc(file=stream)
        raise
    finally:
        after = input_inventory(source_root, artifact_root)
        write_json(directory / "input-after.json", after)
        report["input_identity_unchanged"] = before == after
        if before != after:
            report["status"] = "DIAGNOSTIC_INPUT_CHANGED"
        report["wall_seconds"] = round(time.monotonic() - started, 6)
        report["fixture_files"] = {p.relative_to(fixture).as_posix(): {"bytes": p.stat().st_size, "sha256": digest(p)} for p in sorted(fixture.rglob("*")) if p.is_file()}
        report["evidence_files"] = {p.name: digest(p) for p in sorted(directory.iterdir()) if p.is_file() and p.name != "result.json"}
        save()
    print(json.dumps({"status": report["status"], "commands": len(report["commands"]), "fixture": str(fixture), "qualification_credit": False}), flush=True)
    return 0 if report["status"] == "DIAGNOSTIC_PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
