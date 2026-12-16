#!/usr/bin/env python3
"""Focused tests for retaining failed diagnostic output and immediate traceback."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
specification = importlib.util.spec_from_file_location("diagnose_sorting", ROOT / "tools/diagnose_sorting.py")
diagnostic = importlib.util.module_from_spec(specification)
specification.loader.exec_module(diagnostic)


class SortingDiagnosticTests(unittest.TestCase):
    def test_nonzero_process_keeps_exact_stdout_stderr_and_exit(self):
        with tempfile.TemporaryDirectory() as folder:
            report = {"commands": []}
            recorder = diagnostic.ProcessRecorder(folder, report, lambda: None, (5,))
            result = recorder.run([sys.executable, "-c", "import sys;sys.stdout.buffer.write(b'a\\x00b');sys.stderr.write('error\\n');sys.exit(7)"], capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 7)
            self.assertEqual((Path(folder) / "command-0.stdout").read_bytes(), b"a\x00b")
            self.assertEqual((Path(folder) / "command-0.stderr").read_bytes(), b"error\n")
            self.assertEqual(report["commands"][0]["exit"], 7)

    def test_timeout_keeps_partial_output_and_reraises_original_error(self):
        with tempfile.TemporaryDirectory() as folder:
            report = {"commands": []}
            recorder = diagnostic.ProcessRecorder(folder, report, lambda: None, (0.5,))
            with self.assertRaises(subprocess.TimeoutExpired):
                recorder.run([sys.executable, "-c", "import sys,time;print('started',flush=True);sys.stderr.write('partial error\\n');sys.stderr.flush();time.sleep(10)"], capture_output=True, text=True, timeout=0.5)
            self.assertEqual((Path(folder) / "command-0.stdout").read_bytes(), b"started\n")
            self.assertEqual((Path(folder) / "command-0.stderr").read_bytes(), b"partial error\n")
            self.assertTrue(report["commands"][0]["timed_out"])
            self.assertEqual(report["commands"][0]["exception_class"], "TimeoutExpired")

    def test_immediate_traceback_precedes_cleanup_and_failfast_stops_next_case(self):
        output = io.StringIO()
        events = []

        class Failure(unittest.TestCase):
            def test_fails(self):
                self.addCleanup(lambda: events.append("traceback-before-cleanup" if "IMMEDIATE FAILURE" in output.getvalue() and "ValueError: original diagnostic failure" in output.getvalue() else "missing"))
                raise ValueError("original diagnostic failure")

            def test_must_not_run(self):
                events.append("unwanted-second-test")

        result = unittest.TextTestRunner(stream=output, resultclass=diagnostic.ImmediateResult, failfast=True).run(unittest.TestSuite([Failure("test_fails"), Failure("test_must_not_run")]))
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(result.testsRun, 1)
        self.assertEqual(events, ["traceback-before-cleanup"])

    def test_changed_timeout_is_rejected_before_subprocess_start(self):
        with tempfile.TemporaryDirectory() as folder:
            report = {"commands": []}
            recorder = diagnostic.ProcessRecorder(folder, report, lambda: None, (60, 30))
            forbidden = Path(folder) / "should-not-exist"
            with self.assertRaisesRegex(RuntimeError, "changed timeout"):
                recorder.run([sys.executable, "-c", "from pathlib import Path;Path(" + repr(str(forbidden)) + ").touch()"], timeout=61)
            self.assertFalse(forbidden.exists())
            self.assertEqual(report["commands"], [])

    def test_failed_case_retains_fixture_traceback_and_original_deadlines(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "fixture-root"
            (root / "tests").mkdir(parents=True)
            (root / "tests/test_sys_stdlib.py").write_text('''import subprocess, sys, tempfile, unittest
from pathlib import Path
class SysExecution(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
    def test_all_sort_algorithms_against_independent_oracle(self):
        (self.directory / "test.CMOT").write_bytes(b"retained original fixture")
        compiled = subprocess.run([sys.executable, "-c", "pass"], capture_output=True, timeout=60)
        self.assertEqual(compiled.returncode, 0)
        ran = subprocess.run([sys.executable, "-c", "raise SystemExit(7)"], capture_output=True, timeout=30)
        self.assertEqual(ran.returncode, 0, "intentional diagnostic fixture failure")
''')
            output = Path(folder) / "diagnostic"
            ran = subprocess.run([sys.executable, "-B", ROOT / "tools/diagnose_sorting.py", "--source-root", root, "--output", output, "--profile", "ordinary"], capture_output=True, text=True, timeout=10)
            self.assertEqual(ran.returncode, 1, ran.stdout + ran.stderr)
            report = json.loads((output / "result.json").read_text())
            self.assertEqual(report["status"], "DIAGNOSTIC_FAIL")
            self.assertEqual(report["failures"], 1)
            self.assertEqual([item["timeout_seconds"] for item in report["commands"]], [60, 30])
            self.assertEqual((output / "fixture/test.CMOT").read_bytes(), b"retained original fixture")
            self.assertIn("test.CMOT", report["fixture_files"])
            self.assertIn("IMMEDIATE FAILURE", (output / "unittest.log").read_text())
            self.assertIn("intentional diagnostic fixture failure", (output / "unittest.log").read_text())
            self.assertFalse(report["qualification_credit"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
