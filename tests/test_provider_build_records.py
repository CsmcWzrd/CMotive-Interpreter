#!/usr/bin/env python3
"""Synthetic lifecycle tests: no native builds, loader checks or product credit.

Real archive extraction, source identity, staging, receipt publication and SDK
replay code run against temporary fixture trees. External build and loader
commands are simulated explicitly; their results are never release evidence.
"""
from __future__ import annotations

from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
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
        with mock.patch.object(relocate, "BASE", self.base), mock.patch.object(relocate, "run", self.audit_command), \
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
