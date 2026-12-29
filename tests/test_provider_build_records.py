#!/usr/bin/env python3
"""Provider lifecycle and private ELF loader regressions.

Provider lifecycle tests simulate external build and loader commands. The
loader-path regression additionally compiles and moves a tiny native Linux
ELF fixture; neither mode is full provider or product qualification.
"""
from __future__ import annotations

from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
import os
import subprocess
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "3rd_party"))
import backend_providers as backend
import curl_patch as curl
import relocate
# Include the dual-native-target guard suite in the existing strict provider suite.
from test_native_provider_targets import NativeTargetTests


FEATURES = {
    "format": 1, "status": "PASS",
    "libxml2": {"version": "2.15.4", "encoded_version": "21504", "required_features": True},
    "pcre2": {"version": "10.49", "unicode_version": "17.0.0", "unicode": 1, "jit": 0,
              "never_backslash_c": 1, "newline": 2, "bsr": 1, "captures": True},
    "icu": {"version": "79.1", "unicode_version": "18.0", "data_version": "79.1",
            "no_files": True, "normalization_and_fold": True, "locale_data_and_casing": True},
}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, dict):
        path.write_text(json.dumps(value, indent=2) + "\n")
    else:
        path.write_bytes(value if isinstance(value, bytes) else value.encode())


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive(path, files):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w") as package:
        for name, contents in files.items():
            data = contents.encode()
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = 0o644
            package.addfile(entry, io.BytesIO(data))


class BackendFixture:
    def __init__(self, root):
        self.base = root / "3rd_party"
        self.prefix = self.base / "install"
        self.fail_phase = None
        self.outside_loader = False
        self.features = copy.deepcopy(FEATURES)
        self.providers = copy.deepcopy(read(ROOT / "3rd_party/backend-profiles.json")["providers"])
        for name in ("logs", "provenance", "build", "downloads", "sources", "source-verification"):
            (self.base / name).mkdir(parents=True, exist_ok=True)
        for name in backend.RECIPES:
            if name != "backend-profiles.json":
                write(self.base / name, (ROOT / "3rd_party" / name).read_bytes())
        write(self.base / "source-verification/fixture.txt", "SYNTHETIC TEST ONLY\n")
        libraries = []
        for provider in self.providers:
            name = provider["name"]
            filename = "synthetic-" + name + ".tar"
            path = self.base / "downloads" / filename
            archive(path, {provider["archive_root"] + "/source/configure": "synthetic configure\n"})
            provider["archive"] = {"filename": filename, "sha256": digest(path)}
            libraries.append({"name": name, "version": provider["version"], "filename": filename,
                              "sha256": digest(path), "source_build_required": True, "linkage": "shared"})
            for name in provider["notice_files"]:
                write(self.base / name, "SYNTHETIC NOTICE; not a distributable provider\n")
        write(self.base / "lock.json", {"libraries": libraries})
        profile = read(ROOT / "3rd_party/backend-profiles.json")
        profile.pop("native_targets", None)  # legacy synthetic lifecycle fixture
        profile["providers"] = self.providers
        write(self.base / "backend-profiles.json", profile)
        tool_dir = self.base / "fixture-tools"
        for name in ("cc", "c++", "make", "python3"):
            path = tool_dir / name
            write(path, "synthetic tool, never executed\n")
            path.chmod(0o755)
        self.environment = {"PATH": str(tool_dir), "CC": str(tool_dir / "cc"), "CXX": str(tool_dir / "c++")}
        for name in ("cmake", "ctest"):
            write(self.base / "tools/cmake/cmake/data/bin" / name, "synthetic tool\n")
        write(self.base / "tools/patchelf/bin/patchelf", "synthetic patcher\n")
        self.sonames = {}
        for provider in self.providers:
            for stem in provider["runtime_stems"]:
                self.sonames[stem] = next(value for value in provider["required_sonames"] if value.startswith(stem + "."))
        # These inherited fixture artifacts support the generic relocation path.
        # Their presence must never invent new backend source-build records.
        for name in ("lib/libcurl.so", "lib/libcurl.so.4", "lib/libsqlite3.so", "bin/curl", "bin/openssl",
                     "bin/cmotive-network-probe", "bin/cmotive-backend-probe"):
            write(self.prefix / name, b"\x7fELFsynthetic inherited/probe artifact\n")
        write(self.prefix / "include/sqlite3.h", "synthetic inherited header\n")

    def run(self, label, command, cwd, environment):
        name = next(value for value in backend.NAMES if label.startswith("backend-" + value + "-"))
        phase = label.removeprefix("backend-" + name + "-")
        cwd = Path(cwd)
        record = {"label": label, "command": list(map(str, command)), "cwd": str(cwd),
                  "environment_overrides": environment, "exit_status": 1 if phase == self.fail_phase else 0,
                  "elapsed_seconds": 0.0, "log": str(self.base / "logs" / (label + ".log"))}
        write(self.base / "logs" / (label + ".log"), "SYNTHETIC COMMAND RESULT\n")
        write(self.base / "provenance" / (label + ".json"), record)
        if phase == self.fail_phase:
            raise RuntimeError("Synthetic external command failure")
        if phase == "configure":
            write(cwd / "CMakeCache.txt", "synthetic configured CMake cache\n")
            write(cwd / "config/Makefile.inc", "synthetic ICU configuration\n")
        if phase == "install":
            staging = cwd.parent / "install"
            provider = next(row for row in self.providers if row["name"] == name)
            for value in provider["header_roots"]:
                destination = staging / value
                write(destination if destination.suffix else destination / "fixture.h", "synthetic installed header\n")
            for value in provider["required_files"]:
                write(staging / value, b"\x7fELFsynthetic provider artifact\n" if value.startswith("lib/") else "synthetic header\n")
            for stem in provider["runtime_stems"]:
                write(staging / "lib" / stem, b"\x7fELFsynthetic provider alias\n")
                write(staging / "lib" / self.sonames[stem], b"\x7fELFsynthetic provider soname\n")
            for filename in provider["stage_pkgconfig"]:
                write(staging / "lib/pkgconfig" / filename, "prefix=" + str(staging) + "\nName: fixture\n")

    def build(self):
        for name in backend.NAMES:
            backend.build_provider(self.base, self.prefix, name, self.run, self.environment)

    def audit_command(self, command, environment):
        del environment
        executable = Path(command[0]).name
        if executable == "patchelf":
            return ""
        if executable == "readelf":
            path = Path(command[-1])
            soname = next((value for stem, value in self.sonames.items() if path.name == stem or path.name.startswith(stem + ".")), None)
            result = " 0x1 (NEEDED) Shared library: [libc.so.6]\n"
            if soname:
                result += " 0xe (SONAME) Library soname: [" + soname + "]\n"
            return result
        if executable == "ldd":
            if self.outside_loader:
                return "libxml2.so.16 => /unrelated/system/libxml2.so.16 (0x1234)\n"
            return "libc.so.6 => /lib/libc.so.6 (0x1234)\n"
        if executable == "cmotive-backend-probe":
            return json.dumps(self.features)
        if executable == "cmotive-network-probe":
            return "sqlite_compiled=3.55.0\nsqlite_loaded=3.55.0\nsqlite_threadsafe=1\nsqlite_omit_load_extension=1\n"
        if executable == "openssl":
            return "OpenSSL 3.5.10 SYNTHETIC\n"
        if executable == "curl":
            return "curl 8.24.0 OpenSSL/3.5.10 SYNTHETIC\nProtocols: http https smtp smtps pop3 pop3s imap imaps telnet scp sftp\nFeatures: HTTP3\n"
        raise AssertionError("Unexpected synthetic external command: " + repr(command))

    def probe_and_relocate(self):
        write(self.base / "logs/backend-feature-probe-build.log", "SYNTHETIC PROBE COMPILATION\n")
        write(self.base / "provenance/backend-feature-probe-build.json",
              {"command": ["synthetic-cc", "backend-feature-probe.c"], "exit_status": 0})
        # Synthetic lifecycle fixtures contain no executable ELF headers. The
        # separately executed LoaderMappingTests exercise the real machine check.
        with mock.patch.object(relocate, "BASE", self.base), mock.patch.object(relocate, "run", self.audit_command), \
                mock.patch.object(relocate, "native_profile", return_value=relocate.architecture_profile(
                    "x86_64", 8, {"machine":62, "class":2, "encoding":1, "flags":0})), \
                mock.patch.object(relocate, "check_elf"), \
                mock.patch.object(sys, "argv", ["relocate.py"]), redirect_stdout(io.StringIO()):
            self.assert_relocation_result = relocate.main()

    def publish(self):
        return backend.publish_sdk(self.base, self.prefix)

    def complete(self):
        self.build()
        self.probe_and_relocate()
        return self.publish()


class BackendLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-provider-record-unit-")
        self.addCleanup(self.temporary.cleanup)
        self.fixture = BackendFixture(Path(self.temporary.name))

    def mutate_json(self, path, change):
        value = read(path)
        change(value)
        write(path, value)

    def test_complete_real_metadata_lifecycle_preserves_all_raw_records(self):
        fixture = self.fixture
        state = fixture.complete()
        self.assertEqual(state, backend.verify_sdk(fixture.base, fixture.prefix))
        for name in backend.NAMES:
            summary = fixture.base / backend.completed_build_receipt(name)
            build = read(summary)
            self.assertEqual(len(build["commands"]), 8)
            self.assertFalse(read(fixture.base / ("provenance/backend-" + name + "-source.json"))["source_tree_reused"])
            for row in build["commands"]:
                raw = fixture.base / "provenance" / (row["label"] + ".json")
                self.assertNotEqual(raw, summary)
                self.assertEqual(read(raw), row["record"])
                self.assertEqual(digest(raw), row["receipt_sha256"])
        self.assertEqual(set(state["source_builds"]), set(backend.NAMES))
        self.assertFalse((fixture.base / "provenance/source-build.json").exists())

    def test_each_raw_command_is_required_for_publication(self):
        fixture = self.fixture
        fixture.build()
        fixture.probe_and_relocate()
        for name in backend.NAMES:
            for row in read(fixture.base / backend.completed_build_receipt(name))["commands"]:
                path = fixture.base / "provenance" / (row["label"] + ".json")
                original = path.read_bytes()
                path.unlink()
                with self.subTest(provider=name, phase=row["label"]), self.assertRaises((OSError, RuntimeError)):
                    fixture.publish()
                write(path, original)
        self.assertEqual(read(fixture.prefix / backend.STATE)["status"], "BUILD_INCOMPLETE")

    def test_changed_raw_log_is_rejected_before_ready(self):
        fixture = self.fixture
        fixture.build()
        fixture.probe_and_relocate()
        write(fixture.base / "logs/backend-icu-check.log", "changed\n")
        with self.assertRaises(RuntimeError):
            fixture.publish()
        self.assertEqual(read(fixture.prefix / backend.STATE)["status"], "BUILD_INCOMPLETE")

    def test_missing_probe_compilation_is_rejected(self):
        fixture = self.fixture
        fixture.build()
        fixture.probe_and_relocate()
        (fixture.base / "provenance/backend-feature-probe-build.json").unlink()
        with self.assertRaises((OSError, RuntimeError)):
            fixture.publish()

    def test_probe_failure_and_private_loader_fallback_are_rejected(self):
        fixture = self.fixture
        fixture.build()
        fixture.features["status"] = "FAIL"
        with self.assertRaises(RuntimeError):
            fixture.probe_and_relocate()
        fixture.features = copy.deepcopy(FEATURES)
        fixture.outside_loader = True
        with self.assertRaises(RuntimeError):
            fixture.probe_and_relocate()
        self.assertEqual(read(fixture.prefix / backend.STATE)["status"], "BUILD_INCOMPLETE")

    def test_changed_loader_artifact_binding_is_rejected(self):
        fixture = self.fixture
        fixture.build()
        fixture.probe_and_relocate()
        path = fixture.base / "provenance/loader-audit.json"
        self.mutate_json(path, lambda row: row["original"][0].update(sha256="0" * 64))
        # Select a backend DSO rather than an unrelated inherited probe entry.
        value = read(path)
        next(row for row in value["original"] if row.get("soname") == "libxml2.so.16")["sha256"] = "0" * 64
        write(path, value)
        with self.assertRaises(RuntimeError):
            fixture.publish()

    def test_reused_source_cannot_be_relabeled_as_fresh(self):
        fixture = self.fixture
        fixture.build()
        fixture.probe_and_relocate()
        source = fixture.base / "provenance/backend-icu-source.json"
        self.mutate_json(source, lambda row: row.update(source_tree_reused=True))
        summary = fixture.base / backend.completed_build_receipt("icu")
        self.mutate_json(summary, lambda row: row.update(source_preparation_sha256=digest(source)))
        with self.assertRaises(RuntimeError):
            fixture.publish()

    def test_new_build_invalidates_startup_and_failure_cannot_reuse_ready(self):
        fixture = self.fixture
        fixture.complete()
        fixture.fail_phase = "check"
        with self.assertRaises(RuntimeError):
            backend.build_provider(fixture.base, fixture.prefix, "icu", fixture.run, fixture.environment)
        self.assertEqual(read(fixture.prefix / backend.STATE)["status"], "BUILD_INCOMPLETE")
        with self.assertRaises(RuntimeError):
            backend.verify_sdk(fixture.base, fixture.prefix)

    def test_recipe_change_invalidates_startup_replay(self):
        fixture = self.fixture
        fixture.complete()
        path = fixture.base / "build.py"
        write(path, path.read_bytes() + b"\n# changed synthetic recipe\n")
        with self.assertRaises(RuntimeError):
            backend.verify_sdk(fixture.base, fixture.prefix)

    def test_each_required_ready_field_is_enforced(self):
        fixture = self.fixture
        state = fixture.complete()
        for key in ("status", "inputs", "provider_artifacts_sha256", "source_builds", "observed_features",
                    "observed_loader_entries", "proof_files_sha256"):
            changed = copy.deepcopy(state)
            changed.pop(key)
            write(fixture.prefix / backend.STATE, changed)
            with self.subTest(field=key), self.assertRaises((RuntimeError, KeyError)):
                backend.verify_sdk(fixture.base, fixture.prefix)

    def test_sdk_replay_binds_headers_pkgconfig_data_and_probe(self):
        fixture = self.fixture
        fixture.complete()
        for name in ("include/pcre2.h", "lib/pkgconfig/icu-uc.pc", "lib/libicudata.so.79", "bin/cmotive-backend-probe"):
            path = fixture.prefix / name
            original = path.read_bytes()
            write(path, original + b"changed")
            with self.subTest(artifact=name), self.assertRaises(RuntimeError):
                backend.verify_sdk(fixture.base, fixture.prefix)
            write(path, original)
        backend.verify_sdk(fixture.base, fixture.prefix)

    def test_missing_retained_raw_proof_is_rejected_on_replay(self):
        fixture = self.fixture
        fixture.complete()
        (fixture.prefix / backend.PROOF / "provenance/backend-icu-build.json").unlink()
        with self.assertRaises((OSError, RuntimeError)):
            backend.verify_sdk(fixture.base, fixture.prefix)

    def test_extra_inherited_provider_cannot_acquire_fresh_backend_credit(self):
        fixture = self.fixture
        state = fixture.complete()
        state["source_builds"]["net-snmp"] = copy.deepcopy(state["source_builds"]["icu"])
        write(fixture.prefix / backend.STATE, state)
        with self.assertRaises(RuntimeError):
            backend.verify_sdk(fixture.base, fixture.prefix)

    def test_relocated_ready_sdk_replays_without_original_raw_tree(self):
        fixture = self.fixture
        fixture.complete()
        moved = fixture.base.parent / "moved-sdk"
        shutil.copytree(fixture.prefix, moved)
        shutil.rmtree(fixture.base / "logs")
        shutil.rmtree(fixture.base / "provenance")
        shutil.rmtree(fixture.base / "build")
        backend.verify_sdk(fixture.base, moved)


class CurlFixture:
    def __init__(self, root):
        self.base = root / "3rd_party"
        self.prefix = self.base / "install"
        self.before = "synthetic original curl source\n"
        self.after = "synthetic patched curl source\n"
        for name in ("logs", "provenance", "build", "downloads"):
            (self.base / name).mkdir(parents=True, exist_ok=True)
        for name in curl.RECIPES:
            write(self.base / name, (ROOT / "3rd_party" / name).read_bytes())
        manifest = read(ROOT / "3rd_party/curl-patches.json")
        patch = manifest["patches"][0]
        patch_bytes = "--- a/lib/imap.c\n+++ b/lib/imap.c\n@@ synthetic fixture, never passed to patch @@\n"
        write(self.base / patch["file"], patch_bytes)
        patch["sha256"] = digest(self.base / patch["file"])
        target = patch["targets"][0]
        target.update(preimage_sha256=hashlib.sha256(self.before.encode()).hexdigest(), preimage_bytes=len(self.before),
                      postimage_sha256=hashlib.sha256(self.after.encode()).hexdigest(), postimage_bytes=len(self.after))
        filename = "synthetic-curl.tar"
        archive_path = self.base / "downloads" / filename
        archive(archive_path, {manifest["upstream_archive"]["root"] + "/lib/imap.c": self.before})
        manifest["upstream_archive"].update(filename=filename, sha256=digest(archive_path))
        write(self.base / manifest["license_notice"], "SYNTHETIC NOTICE\n")
        write(self.base / "curl-patches.json", manifest)
        write(self.base / "lock.json", {"libraries": [{"name": "curl", "version": manifest["version"],
            "filename": filename, "sha256": digest(archive_path), "source_modifications": {
                "manifest": "curl-patches.json", "sha256": digest(self.base / "curl-patches.json"),
                "id": manifest["modification_id"]}}]})
        for name in ("bin/curl", "lib/libcurl.so", "lib/libcurl.so.4"):
            write(self.prefix / name, b"\x7fELFsynthetic curl artifact\n")

    def run(self, label, command, cwd, environment):
        if label.startswith("curl-patch-"):
            write(Path(cwd) / "lib/imap.c", self.after)
        write(self.base / "logs" / (label + ".log"), "SYNTHETIC CURL COMMAND\n")
        write(self.base / "provenance" / (label + ".json"), {
            "label": label, "command": list(map(str, command)), "cwd": str(cwd),
            "environment_overrides": environment, "exit_status": 0, "elapsed_seconds": 0.0})

    def build(self):
        curl.invalidate_sdk(self.base, self.prefix)
        self.source, self.application_name = curl.prepare_source(self.base, self.run, {})
        for name in ("curl-configure", "curl-make", "curl-install", "curl-version"):
            self.run(name, ["synthetic-tool", name], self.source, {})
        curl.record_build(self.base, self.source, self.application_name)
        write(self.base / "provenance/loader-audit.json", {"passed": True, "prefix": str(self.prefix.resolve())})

    def complete(self):
        self.build()
        return curl.publish_sdk(self.base, self.prefix)


class CurlLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-curl-record-unit-")
        self.addCleanup(self.temporary.cleanup)
        self.fixture = CurlFixture(Path(self.temporary.name))

    def test_patch_raw_receipt_survives_aggregate_and_ready_replay(self):
        fixture = self.fixture
        state = fixture.complete()
        application = read(fixture.base / "provenance" / fixture.application_name)
        raw = fixture.base / application["steps"][0]["command_receipt"]
        self.assertNotEqual(raw.name, fixture.application_name)
        self.assertEqual(read(raw), application["steps"][0]["command_record"])
        self.assertEqual(digest(raw), application["steps"][0]["command_receipt_sha256"])
        self.assertEqual(state, curl.verify_sdk(fixture.base, fixture.prefix))

    def test_changed_patch_raw_receipt_prevents_publication(self):
        fixture = self.fixture
        fixture.build()
        application = read(fixture.base / "provenance" / fixture.application_name)
        write(fixture.base / application["steps"][0]["command_receipt"], {"exit_status": 0})
        with self.assertRaises(RuntimeError):
            curl.publish_sdk(fixture.base, fixture.prefix)
        self.assertEqual(read(fixture.prefix / curl.STATE)["status"], "BUILD_INCOMPLETE")

    def test_changed_build_log_prevents_publication(self):
        fixture = self.fixture
        fixture.build()
        write(fixture.base / "logs/curl-make.log", "different\n")
        with self.assertRaises(RuntimeError):
            curl.publish_sdk(fixture.base, fixture.prefix)

    def test_consistently_edited_failed_build_record_cannot_publish(self):
        fixture = self.fixture
        fixture.build()
        raw_path = fixture.base / "provenance/curl-make.json"
        raw = read(raw_path)
        raw["exit_status"] = 1
        write(raw_path, raw)
        build_path = fixture.base / "provenance/curl-modified-build.json"
        build = read(build_path)
        build["steps"]["curl-make"].update(receipt=raw, receipt_sha256=digest(raw_path))
        write(build_path, build)
        with self.assertRaises(RuntimeError):
            curl.publish_sdk(fixture.base, fixture.prefix)
        self.assertEqual(read(fixture.prefix / curl.STATE)["status"], "BUILD_INCOMPLETE")

    def test_reused_extraction_cannot_receive_fresh_credit(self):
        fixture = self.fixture
        state = fixture.complete()
        state["modified_provider_build"]["application"]["fresh_extraction"] = False
        write(fixture.prefix / curl.STATE, state)
        with self.assertRaises(RuntimeError):
            curl.verify_sdk(fixture.base, fixture.prefix)

    def test_each_required_ready_field_is_enforced(self):
        fixture = self.fixture
        state = fixture.complete()
        for key in ("status", "inputs", "curl_artifacts_sha256", "modified_provider_build", "loader_audit_sha256"):
            changed = copy.deepcopy(state)
            changed.pop(key)
            write(fixture.prefix / curl.STATE, changed)
            with self.subTest(field=key), self.assertRaises(RuntimeError):
                curl.verify_sdk(fixture.base, fixture.prefix)

    def test_missing_or_failed_native_build_phase_is_rejected_on_replay(self):
        fixture = self.fixture
        state = fixture.complete()
        for name in ("curl-configure", "curl-make", "curl-install", "curl-version"):
            for defect in ("missing", "failed"):
                changed = copy.deepcopy(state)
                if defect == "missing":
                    changed["modified_provider_build"]["steps"].pop(name)
                else:
                    changed["modified_provider_build"]["steps"][name]["receipt"]["exit_status"] = 1
                write(fixture.prefix / curl.STATE, changed)
                with self.subTest(phase=name, defect=defect), self.assertRaises(RuntimeError):
                    curl.verify_sdk(fixture.base, fixture.prefix)

    def test_changed_provider_or_recipe_invalidates_replay(self):
        fixture = self.fixture
        fixture.complete()
        path = fixture.prefix / "lib/libcurl.so.4"
        before = path.read_bytes()
        write(path, before + b"changed")
        with self.assertRaises(RuntimeError):
            curl.verify_sdk(fixture.base, fixture.prefix)
        write(path, before)
        path = fixture.base / "build.py"
        write(path, path.read_bytes() + b"\n# synthetic identity change\n")
        with self.assertRaises(RuntimeError):
            curl.verify_sdk(fixture.base, fixture.prefix)

    def test_new_attempt_invalidates_ready_and_retains_prior_state(self):
        fixture = self.fixture
        fixture.complete()
        prior = (fixture.prefix / curl.STATE).read_bytes()
        curl.invalidate_sdk(fixture.base, fixture.prefix)
        with self.assertRaises(RuntimeError):
            curl.verify_sdk(fixture.base, fixture.prefix)
        retained = fixture.base / "provenance" / ("curl-sdk-prior-" + hashlib.sha256(prior).hexdigest() + ".json")
        self.assertEqual(retained.read_bytes(), prior)

    def test_relocated_ready_sdk_replays_without_original_raw_tree(self):
        fixture = self.fixture
        fixture.complete()
        moved = fixture.base.parent / "moved-curl-sdk"
        shutil.copytree(fixture.prefix, moved)
        shutil.rmtree(fixture.base / "logs")
        shutil.rmtree(fixture.base / "provenance")
        shutil.rmtree(fixture.base / "build")
        curl.verify_sdk(fixture.base, moved)


class LoaderMappingTests(unittest.TestCase):
    def test_complete_paths_and_direct_loader_rows(self):
        text = (
            "\tlinux-vdso.so.1 (0x7fFF)\n"
            "\tlibfixture.so.1 => /tmp/SDK with spaces/bin/../lib/libfixture.so.1 (0x7f3)\n"
            "\tlibsecond.so => /tmp/not found is a directory/libsecond.so (0xAB)\n"
            "\t/lib64/ld-linux-x86-64.so.2 (0x7fc)\n"
        )
        self.assertEqual(list(relocate.loader_mappings(text)), [
            ("libfixture.so.1", "/tmp/SDK with spaces/bin/../lib/libfixture.so.1"),
            ("libsecond.so", "/tmp/not found is a directory/libsecond.so"),
            ("ld-linux-x86-64.so.2", "/lib64/ld-linux-x86-64.so.2"),
        ])

    def test_fail_closed_missing_relative_and_malformed(self):
        for row, error in (
            ("libx.so => not found", "Unresolved"),
            ("/tmp/check: /lib/libc.so.6: version X not found", "Unresolved"),
            ("libx.so => path/relative (0x123)", "not an absolute"),
            ("libx.so => /path/no/address", "Malformed"),
            ("libx.so => /absolute (invalid)", "Malformed"),
            ("/unexpected/direct/library.so (invalid)", "Malformed"),
            ("unknown virtual row (0x123)", "Malformed"),
        ):
            with self.subTest(row=row), self.assertRaisesRegex(RuntimeError, error):
                list(relocate.loader_mappings(row))

    def test_machine_profiles_are_separate_and_arm_float_abi_is_explicit(self):
        for name, machine, width, flags, loader in (
                ("x86_64", 62, 2, 0, "ld-linux-x86-64.so.2"),
                ("i686", 3, 1, 0, "ld-linux.so.2"),
                ("aarch64", 183, 2, 0, "ld-linux-aarch64.so.1"),
                ("armv7l", 40, 1, 0x05000400, "ld-linux-armhf.so.3"),
                ("armv7l", 40, 1, 0x05000200, "ld-linux.so.3")):
            with self.subTest(name=name, flags=flags):
                header = {"machine": machine, "class": width, "encoding": 1, "flags": flags}
                profile = relocate.architecture_profile(name, width * 4, header)
                self.assertEqual(profile["loader"], loader)
                self.assertEqual(relocate.system_libraries(profile) - relocate.SYSTEM_LIBRARIES, {loader})
                with self.assertRaisesRegex(RuntimeError, "pointer width"):
                    relocate.architecture_profile(name, 12, header)
                with self.assertRaisesRegex(RuntimeError, "byte order"):
                    relocate.architecture_profile(name, width * 4, dict(header, encoding=2))
        with self.assertRaisesRegex(RuntimeError, "EABI5"):
            relocate.architecture_profile("arm", 4, {"machine":40, "class":1, "encoding":1, "flags":0x05000000})

    @staticmethod
    def header_fixture(machine, width, flags=0, encoding=1):
        import struct
        size = width * 12 + 40  # 52 (ELF32), 64 (ELF64)
        data = bytearray(size)
        data[:7] = b"\x7fELF" + bytes([width, encoding, 1])
        end = "<" if encoding == 1 else ">"
        struct.pack_into(end + "HHI", data, 16, 3, machine, 1)
        struct.pack_into(end + "I", data, 36 if width == 1 else 48, flags)
        struct.pack_into(end + "H", data, 40 if width == 1 else 52, size)
        return bytes(data)

    def test_wrong_elf_or_arm_abi_rejected_before_tool_execution(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); path = root / "wrong.so"
            x64 = relocate.architecture_profile("x86_64", 8, {"machine":62,"class":2,"encoding":1,"flags":0})
            arm = relocate.architecture_profile("arm", 4, {"machine":40,"class":1,"encoding":1,"flags":0x05000400})
            for payload, profile, message in (
                    (self.header_fixture(183, 2), x64, "machine"),
                    (self.header_fixture(62, 2, encoding=2), x64, "byte order"),
                    (self.header_fixture(3, 1), x64, "width"),
                    (self.header_fixture(40, 1, 0x05000200), arm, "float ABI"),
                    (b"\x7fELFtruncated", x64, "truncated")):
                path.write_bytes(payload)
                with mock.patch.object(relocate, "run") as run, self.assertRaisesRegex(RuntimeError, message):
                    relocate.audit(root, {}, profile)
                run.assert_not_called()

    def test_missing_needed_and_foreign_bare_loader_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); path = root / "object.so"
            path.write_bytes(self.header_fixture(62, 2))
            profile = relocate.architecture_profile("x86_64", 8, {"machine":62,"class":2,"encoding":1,"flags":0})
            for output, error in (
                    ("linux-vdso.so.1 (0x123)", "Missing resolved DT_NEEDED"),
                    ("/lib/ld-linux-aarch64.so.1 (0x123)", "Unexpected system-library fallback")):
                with mock.patch.object(relocate, "run", side_effect=[
                        " (NEEDED) Shared library: [libfixture.so.1]", output]), self.assertRaisesRegex(RuntimeError,error):
                    relocate.audit(root, {}, profile)

    @unittest.skipUnless(sys.platform.startswith("linux") and all(shutil.which(x) for x in ("cc", "ldd", "readelf")),
                         "native Linux C compiler, ldd, readelf required")
    def test_real_private_elf_audit_relocated_sdk_in_spaces_and_outside_failure(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith(("LD_", "DYLD_"))}
        with tempfile.TemporaryDirectory(prefix="CMotive SDK not found in path ") as td:
            root = Path(td)
            original = root / "SDK with spaces"
            (original / "lib").mkdir(parents=True)
            (original / "bin").mkdir()
            src = root / "test.c"
            impl = root / "fixture.c"
            impl.write_text("int cmotive_relocation_fixture(void){return 42;}\n")
            src.write_text("#include <stdio.h>\nextern int cmotive_relocation_fixture(void);\n"
                           "int main(void){int r=cmotive_relocation_fixture();printf(\"%d\\n\",r);return r!=42;}\n")
            lib = original / "lib/libcmotive_relocation_fixture.so.1"
            exe = original / "bin/check"
            subprocess.run(["cc", "-shared", "-fPIC", str(impl), "-Wl,-soname,libcmotive_relocation_fixture.so.1",
                            "-o", str(lib)], env=env, check=True, capture_output=True)
            subprocess.run(["cc", str(src), "-L"+str(lib.parent), "-l:libcmotive_relocation_fixture.so.1",
                            "-Wl,-rpath,$ORIGIN/../lib", "-o", str(exe)], env=env, check=True, capture_output=True)
            def audit_and_run(prefix):
                rows=relocate.audit(prefix,env)
                binary=next(row for row in rows if row["path"]=="bin/check")
                mapping=dict(relocate.loader_mappings(binary["loader"]))
                self.assertEqual(Path(mapping["libcmotive_relocation_fixture.so.1"]).resolve(),
                                 prefix/"lib/libcmotive_relocation_fixture.so.1")
                self.assertEqual(subprocess.check_output([prefix/"bin/check"],env=env,text=True).strip(),"42")
            audit_and_run(original)
            moved=root / "Relocated SDK with spaces"
            original.rename(moved)
            self.assertFalse(original.exists())
            audit_and_run(moved)
            # A private dependency loaded from a similarly prefixed sibling is
            # still outside the SDK. Spaces must not weaken this rejection.
            outside=root / "Relocated SDK with spaces outside"
            outside.mkdir()
            outside_lib=outside/lib.name
            shutil.copyfile(moved/"lib"/lib.name,outside_lib)
            subprocess.run(["cc", str(src), "-L"+str(outside), "-l:"+lib.name,
                            "-Wl,-rpath,"+str(outside), "-o", str(moved/"bin/outside")],
                           env=env,check=True,capture_output=True)
            with self.assertRaisesRegex(RuntimeError,"Unexpected system-library fallback"):
                relocate.audit(moved,env)


class FreshSourceBuildClaimTests(unittest.TestCase):
    @staticmethod
    def setup_base(root):
        for name in ("sources","install","tools","logs","build","provenance"):
            (root/name).mkdir()
        return {"libraries":[{"filename":"source.tar.gz"}],"build_tools":[],"build_tool_sources":[]}

    def test_fetch_only_metadata_and_standalone_tool_receipts_do_not_block_fresh_claim(self):
        import build
        with tempfile.TemporaryDirectory() as td, mock.patch.object(build,"BASE",Path(td)):
            root=Path(td);lock=self.setup_base(root)
            (root/"provenance/source.tar.gz.json").write_text("{}")
            (root/"build/native-compiler-preflight-prior").mkdir()
            (root/"build/native-host-tools-prior").mkdir()
            owner=build.claim_fresh_source_build(lock)
            path=root/owner["path"]
            self.assertEqual(build.sha256(path),owner["sha256"])
            self.assertEqual(json.loads(path.read_text())["claim"],"FRESH_SOURCE_BUILD_CLAIMED")
            original=path.read_bytes()
            with self.assertRaisesRegex(RuntimeError,"fresh checkout"):
                build.claim_fresh_source_build(lock)
            self.assertEqual(path.read_bytes(),original)

    def test_stale_generated_outputs_refused_without_removal(self):
        import build
        for stale in ("sources/old","install/old","tools/old","logs/old","build/provider-old","provenance/source-build.json"):
            with self.subTest(stale=stale), tempfile.TemporaryDirectory() as td, mock.patch.object(build,"BASE",Path(td)):
                root=Path(td);lock=self.setup_base(root);path=root/stale
                path.write_bytes(b"old evidence")
                with self.assertRaisesRegex(RuntimeError,"fresh checkout"):
                    build.claim_fresh_source_build(lock)
                self.assertEqual(path.read_bytes(),b"old evidence")
                self.assertFalse((root/"provenance/source-build-owner.json").exists())

    def test_failed_or_missing_terminal_source_result_never_reusable(self):
        import build
        for code in (0,47):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as td, mock.patch.object(build,"BASE",Path(td)), \
                    mock.patch.object(build,"execute_source_build",return_value=code):
                root=Path(td);lock=self.setup_base(root)
                if code:
                    self.assertEqual(build.run_claimed_source_build(lock,None),code)
                else:
                    with self.assertRaisesRegex(RuntimeError,"without a complete bound receipt"):
                        build.run_claimed_source_build(lock,None)
                receipt=root/"provenance/source-build.json"
                row=json.loads(receipt.read_text());self.assertEqual(row["status"],"FAIL")
                self.assertFalse(row["fresh_source_build_commands_executed"])
                original=receipt.read_bytes()
                with self.assertRaisesRegex(RuntimeError,"fresh checkout"):
                    build.run_claimed_source_build(lock,None)
                self.assertEqual(receipt.read_bytes(),original)

class NativeCompilerPreflightTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux") and all(shutil.which(x) for x in ("cc", "c++")),
                         "actual native Linux C/C++ compiler required")
    def test_actual_compiler_preflight_and_binding_rejection(self):
        import build
        with tempfile.TemporaryDirectory() as td, mock.patch.object(build, "BASE", Path(td)), \
                mock.patch.dict(os.environ, {"CC": "cc", "CXX": "c++"}):
            receipt, row = build.preflight_native_compilers()
            self.assertEqual(row["status"], "PASS")
            self.assertEqual(len(row["commands"]), 6)
            self.assertEqual(json.loads(receipt.read_text()), row)
            for role in ("CC", "CXX"):
                self.assertTrue(row["compilers"][role]["probe_output"].endswith(
                    f" {row['profile']['class'] * 4} 8"))
                os.environ[role] = __import__("shlex").join(row["compilers"][role]["argv"])
            build.verify_compiler_binding(row)
            os.environ["CC"] = "cc -m32"
            with self.assertRaisesRegex(RuntimeError,"binding changed"):
                build.verify_compiler_binding(row)

    @unittest.skipUnless(sys.platform.startswith("linux") and Path("/bin/false").is_file(),
                         "actual Linux failure executable required")
    def test_failing_compiler_creates_terminal_receipt_without_provider_build(self):
        import build
        with tempfile.TemporaryDirectory() as td, mock.patch.object(build,"BASE",Path(td)), \
                mock.patch.dict(os.environ, {"CC": "/bin/false"}):
            with self.assertRaisesRegex(RuntimeError,"preflight command failed"):
                build.preflight_native_compilers()
            receipts = list(Path(td).glob("build/native-compiler-preflight-*/compiler-preflight.json"))
            self.assertEqual(len(receipts),1)
            row = json.loads(receipts[0].read_text())
            self.assertEqual(row["status"],"FAIL")
            self.assertNotEqual(row["commands"][0]["exit"],0)
            self.assertFalse((Path(td)/"install").exists())

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("cc"), "native Linux compiler path")
    def test_compiler_invocation_alias_kept(self):
        import build
        with tempfile.TemporaryDirectory() as td:
            alias = Path(td)/"compiler alias"
            alias.symlink_to(Path(shutil.which("cc")).resolve())
            self.assertEqual(build.compiler_argv(__import__("shlex").quote(str(alias)),"CC"),[str(alias)])
            with self.assertRaisesRegex(RuntimeError,"Empty"):
                build.compiler_argv("", "CC")


class NativeHostToolReceiptTests(unittest.TestCase):
    def test_default_locked_tool_resolution(self):
        import build
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ,{},clear=True):
            base=Path(td)
            cmake=base/"tools/cmake/cmake/data/bin/cmake"
            cmake.parent.mkdir(parents=True);cmake.write_bytes(b"wheel fixture")
            patcher=base/"tools/patchelf/bin/patchelf";patcher.parent.mkdir(parents=True);patcher.write_bytes(b"wheel fixture")
            self.assertEqual(build.selected_tool(base,"cmake"),cmake)
            self.assertEqual(build.selected_tool(base,"patchelf"),patcher)
            other=base/"tools/patchelf/extra/patchelf";other.parent.mkdir();other.write_bytes(b"ambiguous")
            with self.assertRaisesRegex(RuntimeError,"unavailable"):
                build.selected_tool(base,"patchelf")

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux native ELF receipt selector")
    def test_native_tool_machine_receipt_digests_and_escape_checks(self):
        import build
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);run=base/"build/native-host-tools-fixture";run.mkdir(parents=True)
            # Actual native executable bytes, synthetic receipt only. No
            # source-tool or product build is claimed by this selector test.
            tool=run/"patchelf";shutil.copy2(Path(sys.executable).resolve(),tool)
            receipt=run/"host-tools.json"
            digest=build.sha256(tool)
            row={"status":"PASS","machine":list(build.native_tool_machine()),
                 "tools":{"patchelf":{"path":str(tool),"sha256":digest}}}
            receipt.write_text(json.dumps(row))
            with mock.patch.dict(os.environ,{build.NATIVE_TOOLS_ENV:str(receipt)}):
                self.assertEqual(build.selected_tool(base,"patchelf"),tool)
                row["status"]="RUNNING";receipt.write_text(json.dumps(row))
                with self.assertRaisesRegex(RuntimeError,"incomplete"):
                    build.selected_tool(base,"patchelf")
                row["status"]="PASS";row["machine"]=[0,0];receipt.write_text(json.dumps(row))
                with self.assertRaisesRegex(RuntimeError,"wrong-machine"):
                    build.selected_tool(base,"patchelf")
                row["machine"]=list(build.native_tool_machine());receipt.write_text(json.dumps(row))
                tool.write_bytes(b"tampered")
                with self.assertRaisesRegex(RuntimeError,"identity changed"):
                    build.selected_tool(base,"patchelf")
                outside=base/"outside";shutil.copy2(Path(sys.executable).resolve(),outside)
                row["tools"]["patchelf"]={"path":str(outside),"sha256":build.sha256(outside)}
                receipt.write_text(json.dumps(row))
                with self.assertRaisesRegex(RuntimeError,"escaped"):
                    build.selected_tool(base,"patchelf")
                row["tools"]["patchelf"]={"path":str(tool),"sha256":build.sha256(tool)}
                receipt.write_text(json.dumps(row))
                with self.assertRaisesRegex(RuntimeError,"native ELF"):
                    build.selected_tool(base,"patchelf")
            with mock.patch.dict(os.environ,{build.NATIVE_TOOLS_ENV:str(base/"host-tools.json")}):
                (base/"host-tools.json").write_text(json.dumps(row))
                with self.assertRaisesRegex(RuntimeError,"outside"):
                    build.selected_tool(base,"patchelf")


if __name__ == "__main__":
    unittest.main(verbosity=2)
