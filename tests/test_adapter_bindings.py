#!/usr/bin/env python3
"""Synthetic command-binding tests; no compiler, VM or provider is executed.

The manifest uses the existing non-executable native/EXZ metadata fixtures.
Every attempted child process is intercepted before launch. These tests verify
test-harness selection and environment policy, never product qualification.
"""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import native_evidence as native
import test_native_evidence as fixtures
import test_regex as regex_suite
import test_unicode as unicode_suite


class ChildIntercepted(Exception):
    pass


class AdapterBindingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="cmotive-adapter-binding-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        host = native.host_identity()
        artifacts = {}
        for role in sorted(native.REQUIRED_ARTIFACTS):
            path = self.directory / "synthetic-artifacts" / role
            path.parent.mkdir(exist_ok=True)
            data = (fixtures.object_bytes(host["system"], host["architecture"])
                    if role in native.BINARY_ROLES else fixtures.archive_bytes(role.endswith("_image")))
            path.write_bytes(data)
            artifacts[role] = {"path": path.relative_to(self.directory).as_posix(), "sha256": native.sha(path)}
        self.manifest = self.directory / "synthetic-native-artifacts.json"
        self.manifest.write_text(json.dumps({"format": 1, "scope": "native-test-artifacts",
                                             "host": host, "artifacts": artifacts}), encoding="utf-8")
        self.paths = {role: (self.directory / item["path"]).resolve() for role, item in artifacts.items()}
        self.environment = {
            "PATH": os.environ.get("PATH", ""),
            "CMOTIVE_NATIVE_ARTIFACT_MANIFEST": str(self.manifest),
            "LD_LIBRARY_PATH": "synthetic-unused-directory", "LD_PRELOAD": "synthetic-unused-library",
            "LD_AUDIT": "synthetic-unused-auditor", "DYLD_INSERT_LIBRARIES": "synthetic-unused-library",
            "PARROT_RUNTIME": "synthetic-unused-runtime", "OPENSSL_CONF": "synthetic-unused-config",
            "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1:allocator_may_return_null=1",
            "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1",
            "TSAN_OPTIONS": "halt_on_error=1:exitcode=66:history_size=4",
            "LSAN_OPTIONS": "exitcode=23:verbosity=1",
        }

    def harnesses(self):
        for module, name, deadline in ((regex_suite, "RegexServices", 45),
                                       (unicode_suite, "UnicodeServices", 60)):
            case = getattr(module, name)()
            case.setUp()
            self.addCleanup(case.doCleanups)
            yield module, case, deadline

    def intercepted(self, module, callback):
        calls = []

        def intercept(argv, **arguments):
            calls.append((list(argv), copy.deepcopy(arguments)))
            raise ChildIntercepted()

        with mock.patch.object(module.subprocess, "run", side_effect=intercept):
            with self.assertRaises(ChildIntercepted):
                callback()
        self.assertEqual(len(calls), 1)
        return calls[0]

    def assert_clean(self, environment):
        self.assertFalse(any(name.startswith(("LD_", "DYLD_")) for name in environment))
        self.assertNotIn("PARROT_RUNTIME", environment)
        self.assertNotIn("OPENSSL_CONF", environment)

    def test_manifest_selects_verified_tools_and_preserves_diagnostic_options(self):
        for module, case, deadline in self.harnesses():
            with self.subTest(harness=module.__name__), mock.patch.dict(os.environ, self.environment, clear=True):
                for role, callback, limit in (
                    ("compiler", lambda: case.compile("I32 main () { Return 0; }"), 90),
                    ("vm", lambda: case.execute(self.directory / "not-created.exz", "argument"), deadline),
                ):
                    argv, arguments = self.intercepted(module, callback)
                    self.assertEqual(Path(argv[0]), self.paths[role])
                    self.assertEqual(arguments["timeout"], limit)
                    self.assert_clean(arguments["env"])
                    for name in ("ASAN_OPTIONS", "UBSAN_OPTIONS", "TSAN_OPTIONS", "LSAN_OPTIONS"):
                        self.assertEqual(arguments["env"][name], self.environment[name])
                self.assertEqual(dict(os.environ), self.environment)

    def test_manifest_conflicting_overrides_stop_before_a_child(self):
        for module, case, deadline in self.harnesses():
            for role, aliases in (("compiler", ("CMOTIVE_BCC", "CMOTIVE_TEST_BCC", "CMOTIVE_TEST_COMPILER")),
                                  ("vm", ("CMOTIVE_VM", "CMOTIVE_TEST_VM"))):
                for alias in aliases:
                    environment = dict(self.environment, **{alias: str(self.directory / "different-command")})
                    with self.subTest(harness=module.__name__, alias=alias), \
                            mock.patch.dict(os.environ, environment, clear=True), \
                            mock.patch.object(module.subprocess, "run") as child:
                        with self.assertRaisesRegex(ValueError, alias + " differs from the verified native artifact"):
                            if role == "compiler":
                                case.compile("I32 main () { Return 0; }")
                            else:
                                case.execute(self.directory / "not-created.exz")
                        child.assert_not_called()

    def test_changed_manifest_artifact_stops_before_a_child(self):
        self.paths["vm"].write_bytes(b"SYNTHETIC CORRUPTED METADATA; NEVER EXECUTE")
        for module, case, deadline in self.harnesses():
            with self.subTest(harness=module.__name__), \
                    mock.patch.dict(os.environ, self.environment, clear=True), \
                    mock.patch.object(module.subprocess, "run") as child:
                with self.assertRaisesRegex(ValueError, "Native artifact bytes changed: vm"):
                    case.execute(self.directory / "not-created.exz")
                child.assert_not_called()

    def test_local_command_aliases_are_resolved_at_call_time(self):
        base = dict(self.environment)
        del base["CMOTIVE_NATIVE_ARTIFACT_MANIFEST"]
        for module, case, deadline in self.harnesses():
            for role, aliases in (("compiler", ("CMOTIVE_BCC", "CMOTIVE_TEST_BCC", "CMOTIVE_TEST_COMPILER")),
                                  ("vm", ("CMOTIVE_VM", "CMOTIVE_TEST_VM"))):
                for alias in aliases:
                    chosen = (self.directory / (alias + "-selected-after-import")).resolve()
                    with self.subTest(harness=module.__name__, alias=alias), \
                            mock.patch.dict(os.environ, dict(base, **{alias: str(chosen)}), clear=True):
                        callback = (lambda: case.compile("I32 main () { Return 0; }")) if role == "compiler" \
                                   else (lambda: case.execute(self.directory / "not-created.exz"))
                        argv, arguments = self.intercepted(module, callback)
                        self.assertEqual(Path(argv[0]), chosen)
                        self.assertEqual(arguments["timeout"], 90 if role == "compiler" else deadline)

    def test_explicit_unicode_environment_keeps_icu_and_instrumentation_controls(self):
        case = unicode_suite.UnicodeServices()
        case.setUp()
        self.addCleanup(case.doCleanups)
        supplied = dict(self.environment, ICU_DATA=str(self.directory / "empty-data"), LC_ALL="C")
        before = supplied.copy()
        with mock.patch.dict(os.environ, self.environment, clear=True):
            argv, arguments = self.intercepted(unicode_suite, lambda: case.execute(
                self.directory / "not-created.exz", environment=supplied))
        self.assertEqual(Path(argv[0]), self.paths["vm"])
        self.assertEqual(arguments["timeout"], 60)
        self.assert_clean(arguments["env"])
        for name in ("ICU_DATA", "LC_ALL", "ASAN_OPTIONS", "UBSAN_OPTIONS", "TSAN_OPTIONS", "LSAN_OPTIONS"):
            self.assertEqual(arguments["env"][name], supplied[name])
        self.assertEqual(supplied, before)

    def test_native_profile_preserves_build_and_run_deadlines_and_sanitizer_policy(self):
        for module, case, deadline in self.harnesses():
            calls = []

            def intercept(argv, **arguments):
                calls.append((list(argv), copy.deepcopy(arguments)))
                if len(calls) == 1:
                    # Only the compiler completion is simulated so the next
                    # invocation's policy can be inspected; no binary exists.
                    return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
                raise ChildIntercepted()

            with self.subTest(harness=module.__name__), \
                    mock.patch.dict(os.environ, self.environment, clear=True), \
                    mock.patch.object(module.Path, "is_file", return_value=True), \
                    mock.patch.object(module.subprocess, "run", side_effect=intercept):
                with self.assertRaises(ChildIntercepted):
                    case.native_contracts("asan-ubsan")
            self.assertEqual(len(calls), 2)
            self.assertEqual([item[1]["timeout"] for item in calls], [180, 90])
            self.assertIn("-fsanitize=address,undefined", calls[0][0])
            for argv, arguments in calls:
                self.assert_clean(arguments["env"])
                for name in ("TSAN_OPTIONS", "LSAN_OPTIONS"):
                    self.assertEqual(arguments["env"][name], self.environment[name])
            self.assertEqual(calls[0][1]["env"]["ASAN_OPTIONS"], self.environment["ASAN_OPTIONS"])
            self.assertEqual(calls[1][1]["env"]["ASAN_OPTIONS"], "detect_leaks=0:halt_on_error=1")
            self.assertEqual(calls[1][1]["env"]["UBSAN_OPTIONS"], "halt_on_error=1:print_stacktrace=1")
            self.assertFalse(Path(calls[1][0][0]).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
