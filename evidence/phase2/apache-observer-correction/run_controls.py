#!/usr/bin/env python3
"""Deterministic local observer controls; these do not qualify Apache itself."""
import ast
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time
import unittest

STAGE = Path(__file__).resolve().parent
ROOT = STAGE.parent.parent / "cmotive-phase2"
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


before = load("observer_before", STAGE / "before/tests/test_apache_backend.py")
after = load("observer_after", STAGE / "after/tests/test_apache_backend.py")
tree = ast.parse((STAGE / "after/tests/test_apache_backend.py").read_text())
concurrency = next(node for node in ast.walk(tree)
                   if isinstance(node, ast.FunctionDef) and node.name == "concurrency")
loop = next(node for node in ast.walk(concurrency)
            if isinstance(node, ast.For) and isinstance(node.target, ast.Tuple))
assert len(loop.body) == 3
assert all(isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
           and isinstance(node.value.func, ast.Attribute)
           and node.value.func.attr in ("assertEqual", "assertNotIn") for node in loop.body)
definition = ast.FunctionDef(
    name="verify_captured_arguments",
    args=ast.arguments(posonlyargs=[], args=[ast.arg(arg="self"), ast.arg(arg="arguments")],
                       kwonlyargs=[], kw_defaults=[], defaults=[]),
    body=loop.body, decorator_list=[])
namespace = {}
exec(compile(ast.fix_missing_locations(ast.Module(body=[definition], type_ignores=[])),
             str(STAGE / "after/tests/test_apache_backend.py"), "exec"), namespace)
verify = namespace["verify_captured_arguments"]
case = unittest.TestCase()
fixture = STAGE / "owned_child.py"
fixture.write_text("import sys\nprint('ready', flush=True)\nsys.stdin.buffer.read(1)\n")
record = {"format": 1, "status": "RUNNING", "started_utc": datetime.now(timezone.utc).isoformat(),
          "scope": "Owned local child processes and the actual staged observer assertions; no HTTP or production qualification", "cases": [],
          "inputs": {str(path.relative_to(STAGE)): sha(path) for path in (
              Path(__file__), fixture, STAGE / "before/tests/test_apache_backend.py",
              STAGE / "after/tests/test_apache_backend.py", STAGE / "apache-observer.patch")}}

try:
    scenarios = (
        ("normal_exit_snapshot", ["--", "/proc/self/fd/3"], True),
        ("malformed_descriptor_detected", ["--", "/proc/self/fd/4"], False),
        ("authorization_leak_detected", ["--", "/proc/self/fd/3", "local-metadata-sentinel"], False),
        ("cookie_leak_detected", ["--", "/proc/self/fd/3", "metadata-cookie"], False),
    )
    for name, suffix, should_accept in scenarios:
        argv = [sys.executable, str(fixture), *suffix]
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, start_new_session=True)
        entry = {"name": name, "argv": argv, "pid": process.pid}
        record["cases"].append(entry)
        try:
            assert select.select([process.stdout], [], [], 5)[0], "child readiness timeout"
            assert process.stdout.readline() == b"ready\n"
            assert process.pid in before.active_workers(sys.executable, fixture)
            snapshots = after.active_worker_arguments(sys.executable, fixture)
            assert process.pid in snapshots
            captured = snapshots[process.pid]
            assert captured == [os.fsencode(value) for value in argv] + [b""]
            assert process.pid in after.active_workers(sys.executable, fixture)
            try:
                verify(case, captured)
                accepted = True
            except AssertionError as error:
                accepted = False
                entry["assertion_failure"] = str(error)
            assert accepted == should_accept
            entry["live_snapshot_accepted"] = accepted
            process.stdin.write(b"x")
            process.stdin.flush()
            deadline = time.monotonic() + 5
            state = None
            while time.monotonic() < deadline:
                state = Path(f"/proc/{process.pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
                if state == "Z":
                    break
                time.sleep(.002)
            assert state == "Z", "owned child did not reach exited-but-unreaped state"
            second_read = Path(f"/proc/{process.pid}/cmdline").read_bytes()
            assert second_read == b"", second_read
            assert second_read.split(b"\0")[2:4] != [b"--", b"/proc/self/fd/3"]
            assert captured == [os.fsencode(value) for value in argv] + [b""]
            assert process.pid not in after.active_workers(sys.executable, fixture)
            entry.update(exited_state=state, old_second_read_hex=second_read.hex(),
                         retained_snapshot=[os.fsdecode(value) for value in captured],
                         old_two_read_assertion_would_fail=True)
            assert process.wait(timeout=5) == 0
            assert not Path(f"/proc/{process.pid}").exists()
            entry.update(status="PASS", exit_code=process.returncode, reaped=True)
            print(name + ": PASS", flush=True)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()
    record["status"] = "PASS"
except BaseException as error:
    record["status"] = "FAIL"
    record["error"] = repr(error)
    raise
finally:
    record["canonical_test_sha256"] = sha(ROOT / "tests/test_apache_backend.py")
    record["canonical_unchanged"] = record["canonical_test_sha256"] == sha(STAGE / "before/tests/test_apache_backend.py")
    record["finished_utc"] = datetime.now(timezone.utc).isoformat()
    (STAGE / "controls.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
