#!/usr/bin/env python3
"""Synthetic integrity/rejection fixtures; never native product qualification."""
import copy
import hashlib
import importlib.util
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import native_evidence as native
from tools.qualify_native import HOST_PROBE


def object_bytes(system="Linux", architecture="x86_64"):
    pointer = 4 if architecture in {"x86", "arm"} else 8
    data = bytearray(256)
    if system == "Linux":
        data[:7] = b"\x7fELF" + bytes([1 if pointer == 4 else 2, 1, 1])
        struct.pack_into("<H", data, 18, {"x86": 3, "arm": 40, "x86_64": 62, "aarch64": 183}[architecture])
    elif system == "Windows":
        data[:2] = b"MZ"
        struct.pack_into("<I", data, 60, 128)
        data[128:132] = b"PE\0\0"
        struct.pack_into("<H", data, 132, {"x86": 0x14c, "arm": 0x1c4, "x86_64": 0x8664, "aarch64": 0xaa64}[architecture])
        struct.pack_into("<H", data, 152, 0x10b if pointer == 4 else 0x20b)
    else:
        struct.pack_into("<II", data, 0, 0xfeedface if pointer == 4 else 0xfeedfacf,
                         {"x86": 7, "arm": 12, "x86_64": 0x1000007, "aarch64": 0x100000c}[architecture])
    return bytes(data)


def dynamic_object_bytes(*, needed=("libc.so.6",), soname="libfixture.so.1", runpath="$ORIGIN"):
    """Small non-executable ELF metadata fixture; never passed to a loader."""
    data = bytearray(object_bytes()) + bytearray(768)
    struct.pack_into("<HHI", data, 16, 3, 62, 1)
    struct.pack_into("<Q", data, 32, 64)
    struct.pack_into("<HHH", data, 52, 64, 56, 2)
    table, fields = bytearray(b"\0"), []
    for tag, value in [(1, item) for item in needed] + [(14, soname), (29, runpath)]:
        if value is not None:
            fields.append((tag, len(table)))
            table.extend(value.encode() + b"\0")
    fields += [(5, 0x400200), (10, len(table)), (0, 0)]
    struct.pack_into("<IIQQQQQQ", data, 64, 1, 5, 0, 0x400000, 0, len(data), len(data), 4096)
    struct.pack_into("<IIQQQQQQ", data, 120, 2, 6, 256, 0x400100, 0, 16 * len(fields), 16 * len(fields), 8)
    for index, (tag, value) in enumerate(fields):
        struct.pack_into("<qQ", data, 256 + index * 16, tag, value)
    data[512:512 + len(table)] = table
    return bytes(data)


def archive_bytes(executable=True):
    role = 1 if executable else 2
    name = b"synthetic.EXZCMOT" if executable else b"synthetic.LIBCMOT"
    version_header = (ROOT / "src/version.h").read_text(encoding="utf-8")
    module_abi = re.search(r"#define\s+CMOTIVE_MODULE_ABI\s+(\d+)", version_header)
    if module_abi is None:
        raise ValueError("The source module ABI must be declared")
    metadata = ("// CMOTIVE-MODULE " + module_abi[1] + "\n").encode()
    payload = b"\xfePBC\r\n\x1a\nSYNTHETIC-NOT-EXECUTABLE"
    member = bytearray(4096)
    struct.pack_into("<IIQQQQ", member, 0, role, len(name), len(payload), len(metadata), 4096, 4096)
    member[40:72] = hashlib.sha256(payload).digest()
    member[72:104] = hashlib.sha256(metadata).digest()
    member[104:104 + len(name)] = name
    tail = bytes(member) + metadata.ljust(4096, b"\0") + payload.ljust(4096, b"\0")
    header = bytearray(4096)
    header[:8] = b"CMEXZ002"
    struct.pack_into("<IIIIQ", header, 8, 2, role, 1, 4096, 4096 + len(tail))
    header[64:96] = hashlib.sha256(tail).digest()
    compressed = lzma.compress(bytes(header) + tail, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC64)
    return compressed + bytes(-len(compressed) % 4096)


class SyntheticNativeFixture:
    """A clearly synthetic complete schema fixture, never a receipt for release."""
    def __init__(self, root):
        self.root = root
        self.source_id, self.test_id = "a" * 64, "b" * 64
        self.host = {"system": "Linux", "machine": "x86_64", "architecture": "x86_64", "pointer_bytes": 8}
        self.work = root / "build/synthetic-native"
        self.snapshot = self.work / "project"
        self.install = self.work / "installation"
        self.relocated = self.work / "relocated installation μ"
        self.elsewhere = self.work / "different working directory"
        for path in (self.snapshot, self.install, self.relocated, self.elsewhere):
            path.mkdir(parents=True)
        for name in ("Makefile", "CMakeLists.txt", "CMakePresets.json", "LICENSE",
                     "src/source.c", "tools/qualify_native.py", "tools/native_evidence.py",
                     "tests/evidence_helpers.py", "tests/native_tools.py"):
            self.write(root / name, "# synthetic input\n")
        for name, (filename, result) in native.SUITES.items():
            text = "import unittest\nclass Checks(unittest.TestCase):\n    def test_one(self): pass\n" if result is None or name in {"integration", "tool-images"} else "# synthetic script\n"
            if name in native.SUITE_SELECTORS:
                text = "import unittest\nclass TLSQUIC(unittest.TestCase):\n" + "".join(
                    "    def " + selector.split(".")[1] + "(self): pass\n" for selector in native.SUITE_SELECTORS[name])
            self.write(root / filename, text)
        for module in ("CMotiveAndObjective", "Sys", "SysSTL"):
            self.write(root / "stdlib" / (module + ".CMOT"), "#####CMotive\n#####CMotive-End\n")
        self.write(root / "stdlib/include/synthetic.HMOT", "#####CMotive\n#####CMotive-End\n")
        target_data = b"synthetic final patch target\n"
        patch = {"patches": [{"files": [{"path": "src/target.c", "patched_sha256": hashlib.sha256(target_data).hexdigest()}]}]}
        self.write_json(root / "vendor/parrot-runtime-patches.json", patch)
        input_hashes = {}
        for path in native.input_files(root):
            relative = path.relative_to(root)
            self.write(self.snapshot / relative, path.read_bytes())
            input_hashes[relative.as_posix()] = native.sha(path)
        product_paths = {
            "compiler": "bin/CMotiveBCC", "vm": "bin/CMotive", "image_builder": "bin/build-tool-images",
            "parrot_runtime": "lib/libparrot.so.8.2.0",
            "compiler_image": "libexec/CMotiveBCC.exz", "vm_image": "libexec/CMotive.exz",
            "stdlib_core": "stdlib/CMotiveAndObjective.exz", "stdlib_sys": "stdlib/Sys.exz",
            "stdlib_stl": "stdlib/SysSTL.exz",
            "fixture_preprocessor": "native-fixtures/libsource.so",
            "fixture_exz": "native-fixtures/libexz.so",
        }
        self.artifacts, origins = {}, {}
        for role, name in product_paths.items():
            data = object_bytes() if role in native.BINARY_ROLES else archive_bytes(role.endswith("_image"))
            destination = self.snapshot / name
            self.write(destination, data)
            self.artifacts[role] = {"path": name, "sha256": native.sha(destination)}
            if role in {"image_builder", "fixture_preprocessor", "fixture_exz"}:
                origin = self.work / "build-products" / Path(name).name
            else:
                installed_name = name.replace("stdlib/", "share/cmotive/stdlib/") if name.startswith("stdlib/") else name
                origin = self.install / installed_name
                self.write(self.relocated / installed_name, data)
            self.write(origin, data)
            origins[role] = {"path": self.rel(origin), "sha256": native.sha(origin)}
        self.binding = self.snapshot / "native-artifacts.json"
        self.write_json(self.binding, {"format": 1, "scope": "native-test-artifacts", "host": self.host, "artifacts": self.artifacts})
        self.write(self.elsewhere / "program.CMOT", "#####CMotive\nI32 main () { Return 0; }\n#####CMotive-End\n")
        self.write(self.elsewhere / "program.exz", archive_bytes(True))
        self.proof = self.work / "build-proof"
        self.write_json(self.proof / "cmotive-native-config.json", {
            "system": "Linux", "processor": "x86_64", "generator_platform": "",
            "pointer_bytes": 8, "cross_compiling": "FALSE", "cmotive_lzma_abi_shim": "OFF",
            "cmotive_experimental_portable_ldouble": "OFF"})
        self.write(self.proof / "CMakeCache.txt", "CMAKE_HOME_DIRECTORY:INTERNAL=" + str(root) +
                   "\nCMOTIVE_ENABLE_TESTS:BOOL=ON\nCMOTIVE_ALLOW_LZMA_ABI_SHIM:BOOL=OFF\nCMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE:BOOL=OFF\n")
        self.write_json(self.proof / "native-fixtures.json", {
            "format": 1, "fixture_preprocessor": str(self.work / "build-products/libsource.so"),
            "fixture_exz": str(self.work / "build-products/libexz.so")})
        self.write(self.proof / "ctest-results.xml", "<testsuite>" +
                   "".join('<testcase name="' + name + '"/>' for name in sorted(native.REQUIRED_CTEST)) +
                   "</testsuite>")
        sdk = self.work / "sdk-proof"
        self.write(sdk / "include/parrot/config.h", "#define PTR_SIZE 8\n")
        self.write(sdk / "src/target.c", target_data)
        self.probe = self.work / "host-probe-build/bin/native_host_probe"
        self.write(self.probe, object_bytes())
        probe_source = self.work / "host-probe-source/host_probe.c"
        self.write(probe_source, HOST_PROBE)
        self.probe_identity = {key: self.host[key] for key in ("system", "architecture", "pointer_bytes")}
        self.probe_identity.update(native.NUMERIC_PROFILE)
        tools = {}
        for name in ("cmake", "ctest", "python"):
            path = self.work / "host-tools" / name
            self.write(path, object_bytes())
            tools[name] = {"path": self.rel(path), "sha256": native.sha(path), "invocation": "/synthetic-tools/" + name}
        self.report = {
            "format": native.FORMAT, "schema": native.SCHEMA, "status": "PASS", "synthetic_fixture": True,
            "target": "Linux-x86_64", "host": self.host, "source_fingerprint": self.source_id,
            "test_fingerprint": self.test_id, "workspace_at_execution": str(root),
            "work_directory": self.rel(self.work),
            "qualification_exclusions": native.QUALIFICATION_EXCLUSIONS,
            "snapshot": {"directory": self.rel(self.snapshot), "input_sha256": input_hashes,
                         "exclusions": list(native.SNAPSHOT_EXCLUSIONS)},
            "native_artifacts": {"path": self.rel(self.binding), "sha256": native.sha(self.binding)},
            "artifact_origins": origins,
            "installations": {
                "initial": {"directory": self.rel(self.install), "files_sha256": native.tree_manifest(self.install)},
                "relocated": {"directory": self.rel(self.relocated), "files_sha256": native.tree_manifest(self.relocated)},
            },
            "build": {"directory": self.rel(self.proof), "files_sha256": native.tree_manifest(self.proof),
                      "configuration": "Release", "input_build_directory": str(root / "build/configured")},
            "sdk": {"directory": self.rel(sdk), "files_sha256": native.tree_manifest(sdk),
                    "patch_manifest_sha256": native.sha(root / "vendor/parrot-runtime-patches.json")},
            "host_probe": {"binary": self.rel(self.probe), "binary_sha256": native.sha(self.probe),
                           "source": self.rel(probe_source), "source_sha256": native.sha(probe_source),
                           "identity": self.probe_identity},
            "tools": tools, "commands": [], "suites": [],
            "scenarios": {"directory": self.rel(self.elsewhere), "files_sha256": native.tree_manifest(self.elsewhere)},
            "image_rebuilds": [],
        }
        for name in ("first", "second"):
            directory = self.work / ("rebuilt-command-images-" + name)
            for filename in ("CMotive.exz", "CMotiveBCC.exz"):
                self.write(directory / filename, (self.install / "libexec" / filename).read_bytes())
            self.report["image_rebuilds"].append({"directory": self.rel(directory),
                                                  "files_sha256": native.tree_manifest(directory)})
        for flag in ("source_identity_unchanged", "test_identity_unchanged", "snapshot_identity_unchanged",
                     "artifact_identity_unchanged", "installed_identity_unchanged", "build_identity_unchanged"):
            self.report[flag] = True
        for name in sorted(native.BASE_COMMANDS):
            self.command(name)
        for name, (script, result_file) in native.SUITES.items():
            command = self.command("suite-" + name)
            row = {"name": name, "status": "PASS", "command_name": command["name"],
                   "script": script, "script_sha256": native.sha(self.snapshot / script)}
            count = native.suite_test_count(name, self.snapshot / script)
            if count:
                row["unittest"] = {"status": "PASS", "tests": count, "failures": 0, "errors": 0, "skipped": 0}
            if result_file:
                value = self.suite_result(name)
                path = self.snapshot / "evidence" / result_file
                self.write_json(path, value)
                row["result"] = {"path": self.rel(path), "sha256": native.sha(path)}
            self.report["suites"].append(row)

    def rel(self, path):
        return path.relative_to(self.root).as_posix()

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value.encode() if isinstance(value, str) else value)

    @staticmethod
    def write_json(path, value):
        SyntheticNativeFixture.write(path, json.dumps(value, indent=2) + "\n")

    def suite_result(self, name):
        value = {"status": "PASS"}
        if name in native.EVIDENCE_SUITES:
            script = native.SUITES[name][0]
            value.update(evidence_schema=1, source_fingerprint=self.source_id,
                         binary_sha256={item["path"]: item["sha256"] for item in self.artifacts.values()},
                         build_identity_unchanged=True, input_identity_unchanged=True,
                         input_sha256={path: native.sha(self.snapshot / path)
                                       for path in (script, "tests/evidence_helpers.py", "native-artifacts.json")})
        if name == "numeric-edges":
            value.update(cases=1342, passed=1342, failed=0, binary_snapshot_stable=True,
                         compiler_sha256=self.artifacts["compiler"]["sha256"], vm_sha256=self.artifacts["vm"]["sha256"])
        elif name == "original-preprocessor-replay":
            value.update(passing_programs=24, passing_original_assertion_markers=192, failing_programs=0)
        elif name == "original-semantic-probes":
            value["summary"] = {"semantic_probes": 15, "semantic_pass": 15, "semantic_gaps": [], "unsupported_probes": []}
        elif name == "original-language-replay":
            value["summary"] = {"positive_groups": 44, "positive_groups_passed": 44,
                                "original_assertions": 736, "original_assertions_in_passed_groups": 736,
                                "negative_cases": 48, "negative_cases_passed": 48, "gaps": []}
        elif name == "original-examples-inventory":
            value.update(status="COMPLETE", executed_examples=0, claims_runtime_parity=False,
                         identity_unchanged=True, summary={"total_sources": 165},
                         identity_before={"source_fingerprint": self.source_id,
                                          "compiler_sha256": self.artifacts["compiler"]["sha256"]})
        elif name == "stdlib-replay":
            value.update(case_count=1776, passed_batches=74, assertions=169132)
        elif name == "stdlib-models":
            value.update(case_groups=13, assertions=4461)
        return value

    def command(self, name):
        program, tool = None, None
        cwd, output, error, code = self.root, "", "", 0
        argv, inputs = [], {}
        if name.startswith("suite-"):
            suite_name = name[6:]
            script = native.SUITES[suite_name][0]
            tool, cwd = "python", self.snapshot
            argv = [self.report["tools"][tool]["invocation"], script]
            if suite_name in native.SUITE_SELECTORS:
                argv += list(native.SUITE_SELECTORS[suite_name])
            elif suite_name in {"numeric-edges", "original-language-replay", "original-semantic-probes"}:
                argv += ["--compiler", str(self.snapshot / self.artifacts["compiler"]["path"]),
                         "--vm", str(self.snapshot / self.artifacts["vm"]["path"])]
            elif suite_name == "original-examples-inventory":
                argv += ["--compiler", str(self.snapshot / self.artifacts["compiler"]["path"])]
            inputs["1"] = {"path": self.rel(self.snapshot / script), "sha256": native.sha(self.snapshot / script)}
            count = native.suite_test_count(suite_name, self.snapshot / script)
            if count:
                error = "test_one ... ok\n\nRan " + str(count) + " tests in 0.001s\n\nOK\n"
        elif name.endswith("-version") and name.split("-")[0] in {"cmake", "ctest", "python"}:
            tool = name.split("-")[0]
            argv = [self.report["tools"][tool]["invocation"], "--version"]
            output = "synthetic tool version\n"
        elif name in {"native-configure", "native-build", "native-install", "native-ctest", "host-probe-configure", "host-probe-build"}:
            tool = "ctest" if name == "native-ctest" else "cmake"
            build = self.report["build"]["input_build_directory"]
            arguments = {
                "native-configure": ["-S", str(self.root), "-B", build, "-DCMOTIVE_ENABLE_TESTS=ON"],
                "native-build": ["--build", build, "--config", "Release"],
                "native-install": ["--install", build, "--config", "Release", "--prefix", str(self.install)],
                "native-ctest": ["--test-dir", build, "--no-tests=error", "--output-junit", str(self.proof / "ctest-results.xml")],
                "host-probe-configure": ["--synthetic-host-probe-configure"],
                "host-probe-build": ["--synthetic-host-probe-build"],
            }
            argv = [self.report["tools"][tool]["invocation"], *arguments[name]]
        else:
            cwd = self.elsewhere
            if name == "host-probe-run":
                program = self.probe
                output = json.dumps(self.probe_identity) + "\n"
            elif name.startswith("image-rebuild-"):
                program = self.snapshot / self.artifacts["image_builder"]["path"]
            elif name.startswith("stdlib-"):
                program = self.snapshot / self.artifacts["compiler"]["path"]
            elif name.startswith("installed-"):
                role = "compiler" if "compiler" in name else "vm"
                program = self.install / self.artifacts[role]["path"]
            else:
                compiler = name.endswith(("-build", "-compile")) or name.startswith(("boundary-", "missing-image", "damaged-image")) or name == "library-compile" or "compiler-version" in name
                program = self.relocated / self.artifacts["compiler" if compiler else "vm"]["path"]
            argv = [str(program)]
            if name in native.NEGATIVE_COMMANDS:
                code, error = 2, "expected refusal\n"
                if name.startswith("boundary-"):
                    error = "invalid source boundary\n"
                elif name == "library-refuse":
                    error = "warning: cannot run a library\n"
                elif name.startswith("missing-image"):
                    error = "cannot open command image\n"
            if name == "linked-run" or name == "direct-image" or name.startswith("source-") and name.endswith("-run"):
                code, output = 7, "42\n"
            if name.startswith(("installed-", "relocated-")) and name.endswith("-version"):
                argv.append("--version")
                output = "CMotive 0.7.0-dev / Parrot 8.2\n"
            if name == "inspect":
                output = '{"kind":"executable"}\n'
        stdout, stderr = self.work / "logs" / (name + ".stdout.log"), self.work / "logs" / (name + ".stderr.log")
        self.write(stdout, output)
        self.write(stderr, error)
        row = {"name": name, "command": argv, "cwd": "." if cwd == self.root else self.rel(cwd),
               "exit": code, "status": "PASS", "stdout": self.rel(stdout), "stdout_sha256": native.sha(stdout),
               "stderr": self.rel(stderr), "stderr_sha256": native.sha(stderr), "input_files": inputs,
               "environment": {"PATH": ""}}
        if name.startswith("suite-"):
            row["environment"] = {
                "CMOTIVE_NATIVE_ARTIFACT_MANIFEST": str(self.binding),
                "CMOTIVE_BCC": str(self.snapshot / self.artifacts["compiler"]["path"]),
                "CMOTIVE_TEST_BCC": str(self.snapshot / self.artifacts["compiler"]["path"]),
                "CMOTIVE_TEST_COMPILER": str(self.snapshot / self.artifacts["compiler"]["path"]),
                "CMOTIVE_VM": str(self.snapshot / self.artifacts["vm"]["path"]),
                "CMOTIVE_TEST_VM": str(self.snapshot / self.artifacts["vm"]["path"]),
            }
        if tool:
            row["tool"] = tool
        if program:
            row["program"] = {"path": self.rel(program), "sha256": native.sha(program)}
        self.report["commands"].append(row)
        return row


class NativeEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-native-synthetic-")
        self.addCleanup(self.temporary.cleanup)
        self.fixture = SyntheticNativeFixture(Path(self.temporary.name))

    def errors(self, report=None):
        fixture = self.fixture
        return native.native_receipt_errors(report or fixture.report, fixture.root,
                                             fixture.source_id, fixture.test_id,
                                             "Linux-x86_64", allow_synthetic=True)

    def rejected(self, report=None, text=None):
        errors = self.errors(report)
        self.assertTrue(errors, "corrupted synthetic evidence was accepted")
        if text:
            self.assertIn(text, "\n".join(errors))

    def backend_source_bundle(self, name, *, installed=False):
        """Small synthetic source inventory, never extracted or executed."""
        root = self.fixture.work / name
        base = Path("share/cmotive/3rd_party" if installed else "3rd_party")
        licenses = Path("share/cmotive/licenses/third_party" if installed else "3rd_party/licenses")
        rows, providers = [], []
        for provider, version in (("libxml2", "2.15.4"), ("pcre2", "10.49"), ("icu", "79.1")):
            archive = provider + "-" + version + ".tar.xz"
            data = ("SYNTHETIC archive metadata fixture for " + provider + "\n").encode()
            self.fixture.write(root / base / "downloads" / archive, data)
            pin = {"filename": archive, "sha256": hashlib.sha256(data).hexdigest()}
            rows.append({"name": provider, "version": version, "source_build_required": True,
                         "linkage": "shared", **pin})
            notices = [provider + "-LICENSE.txt", provider + "/NOTICE.txt"]
            for notice in notices:
                value = "SYNTHETIC retained notice " + notice + "\n"
                self.fixture.write(root / base / "licenses" / notice, value)
                self.fixture.write(root / licenses / notice, value)
            providers.append({"name": provider, "version": version, "archive": pin,
                              "notice_files": ["licenses/" + value for value in notices]})
        self.fixture.write_json(root / base / "lock.json", {"schema_version": 1, "libraries": rows})
        self.fixture.write_json(root / base / "backend-profiles.json",
                                {"format": 1, "target": "linux-x86_64", "providers": providers})
        for filename in ("build.py", "build_native.py", "relocate.py", "runtime-feature-probe.c",
                         "README.md", "backend_providers.py", "backend-feature-probe.c"):
            # A source inspector must retain this as data, not import it.
            value = "raise AssertionError('source inventory imported a subject recipe')\n" if filename.endswith(".py") else "synthetic retained source\n"
            self.fixture.write(root / base / filename, value)
        self.fixture.write_json(root / base / "source-verification/acquisition.json",
                                {"status": "SYNTHETIC_NO_ACQUISITION"})
        return root, base, licenses

    def test_complete_synthetic_schema_only_is_accepted_with_explicit_test_opt_in(self):
        self.assertEqual(self.errors(), [])
        f = self.fixture
        self.assertTrue(native.native_receipt_errors(f.report, f.root, f.source_id, f.test_id))

    def test_status_only_and_old_receipts_cannot_qualify(self):
        self.rejected({"status": "PASS"})
        altered = copy.deepcopy(self.fixture.report)
        altered["format"] = 1
        self.rejected(altered, "schema")

    def test_source_test_and_stable_identity_are_required(self):
        for key, value in (("source_fingerprint", "0" * 64), ("test_fingerprint", "0" * 64),
                           ("source_identity_unchanged", False), ("artifact_identity_unchanged", False)):
            altered = copy.deepcopy(self.fixture.report)
            altered[key] = value
            self.rejected(altered)

    def test_real_machine_architecture_pointer_and_target_must_agree(self):
        for key, value in (("system", "Windows"), ("machine", "aarch64"), ("pointer_bytes", 4)):
            altered = copy.deepcopy(self.fixture.report)
            altered["host"][key] = value
            self.rejected(altered)

    def test_cross_configuration_rejected_even_with_updated_digest(self):
        f = self.fixture
        path = f.proof / "cmotive-native-config.json"
        value = json.loads(path.read_text())
        value["cross_compiling"] = "TRUE"
        f.write_json(path, value)
        f.report["build"]["files_sha256"][path.name] = native.sha(path)
        self.rejected(text="Cross-compiled")

    def test_diagnostic_shim_effective_state_rejected_even_with_updated_digest(self):
        f = self.fixture
        path = f.proof / "cmotive-native-config.json"
        base = json.loads(path.read_text())
        for value in ("ON", "unknown", None):
            with self.subTest(value=value):
                config = dict(base)
                if value is None:
                    config.pop("cmotive_lzma_abi_shim")
                else:
                    config["cmotive_lzma_abi_shim"] = value
                f.write_json(path, config)
                f.report["build"]["files_sha256"][path.name] = native.sha(path)
                self.rejected(text="effective liblzma ABI shim")

    def test_diagnostic_shim_cache_opt_in_rejected_even_with_updated_digest(self):
        f = self.fixture
        path = f.proof / "CMakeCache.txt"
        base = path.read_text()
        for replacement in ("CMOTIVE_ALLOW_LZMA_ABI_SHIM:BOOL=ON", "", "CMOTIVE_ALLOW_LZMA_ABI_SHIM:BOOL=unknown"):
            with self.subTest(replacement=replacement):
                f.write(path, base.replace("CMOTIVE_ALLOW_LZMA_ABI_SHIM:BOOL=OFF", replacement))
                f.report["build"]["files_sha256"][path.name] = native.sha(path)
                self.rejected(text="CMake liblzma ABI shim option")

    def test_experimental_binary80_cache_and_effective_config_fail_closed(self):
        f = self.fixture
        path = f.proof / "CMakeCache.txt"
        base = path.read_text()
        for replacement in ("CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE:BOOL=ON", "", "CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE:BOOL=unknown"):
            with self.subTest(cache=replacement):
                f.write(path, base.replace("CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE:BOOL=OFF", replacement))
                f.report["build"]["files_sha256"][path.name] = native.sha(path)
                self.rejected(text="CMake experimental portable Ldouble option")
        f.write(path, base)
        f.report["build"]["files_sha256"][path.name] = native.sha(path)
        path = f.proof / "cmotive-native-config.json"
        base = json.loads(path.read_text())
        for value in ("ON", None, "unknown"):
            with self.subTest(effective=value):
                cfg = dict(base)
                if value is None:
                    cfg.pop("cmotive_experimental_portable_ldouble")
                else:
                    cfg["cmotive_experimental_portable_ldouble"] = value
                f.write_json(path, cfg)
                f.report["build"]["files_sha256"][path.name] = native.sha(path)
                self.rejected(text="effective experimental portable Ldouble")

    def test_changed_canonical_and_snapshot_source_are_rejected(self):
        f = self.fixture
        path = f.root / "src/source.c"
        original = path.read_bytes()
        path.write_bytes(original + b"changed")
        self.rejected(text="current inputs")
        path.write_bytes(original)
        (f.snapshot / "src/source.c").write_bytes(original + b"changed")
        self.rejected(text="Native source snapshot")

    def test_native_artifact_modification_and_role_aliases_are_rejected(self):
        f = self.fixture
        (f.snapshot / "bin/CMotive").write_bytes(b"not the retained native binary")
        self.rejected(text="artifact")

    def test_native_header_and_archive_roles_are_checked(self):
        f = self.fixture
        path = f.snapshot / "bin/CMotive"
        path.write_bytes(object_bytes("Windows"))
        value = json.loads(f.binding.read_text())
        value["artifacts"]["vm"]["sha256"] = native.sha(path)
        f.write_json(f.binding, value)
        f.report["native_artifacts"]["sha256"] = native.sha(f.binding)
        self.rejected(text="target differs")

    def test_deleted_or_modified_installation_is_rejected(self):
        f = self.fixture
        (f.relocated / "bin/CMotive").unlink()
        self.rejected(text="installation")

    def test_relocation_requires_distinct_complete_matching_trees(self):
        altered = copy.deepcopy(self.fixture.report)
        altered["installations"]["relocated"] = copy.deepcopy(altered["installations"]["initial"])
        self.rejected(altered, "separate")

    def test_changed_sdk_patch_target_rejected_after_manifest_rehash(self):
        f = self.fixture
        path = f.root / f.report["sdk"]["directory"] / "src/target.c"
        path.write_bytes(b"changed runtime patch target")
        f.report["sdk"]["files_sha256"]["src/target.c"] = native.sha(path)
        self.rejected(text="final patch targets")

    def test_missing_or_duplicate_suite_and_command_are_rejected(self):
        for collection in ("commands", "suites"):
            changed = copy.deepcopy(self.fixture.report)
            changed[collection].pop()
            self.rejected(changed)
            changed = copy.deepcopy(self.fixture.report)
            changed[collection].append(copy.deepcopy(changed[collection][0]))
            self.rejected(changed)

    def test_raw_log_changes_and_log_reuse_are_rejected(self):
        f = self.fixture
        row = next(row for row in f.report["commands"] if row["name"] == "source-0-run")
        (f.root / row["stdout"]).write_text("99\n")
        self.rejected(text="log")

    def test_zero_test_count_and_unittest_skips_are_rejected(self):
        f = self.fixture
        row = next(row for row in f.report["commands"] if row["name"] == "suite-sys-extended")
        path = f.root / row["stderr"]
        path.write_text("Ran 0 tests in 0.000s\n\nOK\n")
        row["stderr_sha256"] = native.sha(path)
        self.rejected(text="completed unittest")
        path.write_text("Ran 1 test in 0.001s\n\nOK (skipped=1)\n")
        row["stderr_sha256"] = native.sha(path)
        self.rejected(text="unittest")

    def test_ctest_skips_failures_and_missing_tests_are_not_passes(self):
        f = self.fixture
        path = f.proof / "ctest-results.xml"
        text = path.read_text().replace('<testcase name="extended_bridge"/>',
                                        '<testcase name="extended_bridge"><skipped/></testcase>')
        path.write_text(text)
        f.report["build"]["files_sha256"][path.name] = native.sha(path)
        self.rejected(text="did not execute")

    def test_binary80_native_storage_is_not_the_vm_wire_width(self):
        baseline = dict(native.NUMERIC_PROFILE, architecture="x86_64")
        self.assertTrue(native.numeric_profile_supported(baseline))
        i386 = dict(baseline, architecture="x86", long_double_bytes=12)
        self.assertTrue(native.numeric_profile_supported(i386))
        self.assertFalse(native.numeric_profile_supported(dict(i386, architecture="x86_64")))
        for invalid in ({"long_double_bytes": 8}, {"long_double_bytes": 10},
                        {"long_double_bytes": 16, "long_double_mant_dig": 113},
                        {"long_double_binary80_layout": False}, {"little_endian": False},
                        {"long_double_binary80_layout": 1}):
            self.assertFalse(native.numeric_profile_supported(dict(i386, **invalid)))
        missing = dict(i386)
        del missing["long_double_binary80_layout"]
        self.assertFalse(native.numeric_profile_supported(missing))

    def test_unsupported_ldouble_profile_is_not_excluded(self):
        f = self.fixture
        f.report["host_probe"]["identity"]["long_double_bytes"] = 8
        row = next(row for row in f.report["commands"] if row["name"] == "host-probe-run")
        path = f.root / row["stdout"]
        f.write_json(path, f.report["host_probe"]["identity"])
        row["stdout_sha256"] = native.sha(path)
        self.rejected(text="Ldouble")

    def test_suite_manifest_binding_and_script_paths_cannot_be_redirected(self):
        changed = copy.deepcopy(self.fixture.report)
        row = next(row for row in changed["commands"] if row["name"] == "suite-sys-extended")
        row["environment"]["CMOTIVE_NATIVE_ARTIFACT_MANIFEST"] = "/different/project/native-artifacts.json"
        self.rejected(changed)
        changed = copy.deepcopy(self.fixture.report)
        row = next(row for row in changed["commands"] if row["name"] == "suite-sys-extended")
        row["command"][1] = "tests/test_sys_stdlib.py"
        self.rejected(changed)

    def test_inventory_does_not_become_execution_parity(self):
        f = self.fixture
        row = next(row for row in f.report["suites"] if row["name"] == "original-examples-inventory")
        path = f.root / row["result"]["path"]
        value = json.loads(path.read_text())
        value["claims_runtime_parity"] = True
        f.write_json(path, value)
        row["result"]["sha256"] = native.sha(path)
        self.rejected(text="check-only")

    def test_original_and_model_coverage_cannot_be_reduced(self):
        f = self.fixture
        row = next(row for row in f.report["suites"] if row["name"] == "stdlib-replay")
        path = f.root / row["result"]["path"]
        value = json.loads(path.read_text())
        value["case_count"] -= 1
        f.write_json(path, value)
        row["result"]["sha256"] = native.sha(path)
        self.rejected(text="vector replay")

    def test_retained_paths_cannot_escape_or_use_host_specific_separators(self):
        for path in ("../outside", "/tmp/outside", "C:/outside", "build\\outside"):
            changed = copy.deepcopy(self.fixture.report)
            changed["native_artifacts"]["path"] = path
            self.rejected(changed)

    def test_binary_header_parsers_cover_native_formats_and_arm_widths(self):
        path = self.fixture.work / "synthetic-object"
        for system in ("Linux", "Windows", "Darwin"):
            for arch in ("x86", "arm", "x86_64", "aarch64"):
                with self.subTest(system=system, architecture=arch):
                    path.write_bytes(object_bytes(system, arch))
                    actual = native.native_binary_identity(path)
                    self.assertEqual(actual["system"], system)
                    self.assertEqual(actual["architecture"], arch)
                    self.assertEqual(actual["pointer_bytes"], 4 if arch in {"arm", "x86"} else 8)
        for raw in (b"", b"#!/bin/sh\nexit 0\n", b"MZshort"):
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                native.native_binary_identity(path)
        self.assertEqual([native.architecture(x) for x in ("armv6l", "armv7l", "armv8l")], ["arm"] * 3)

    def test_windows_os_identity_rejects_emulation_and_unknown_native_machine(self):
        for machine, os_arch, pointer in (
                ("AMD64", "aarch64", 8), ("x86", "x86_64", 4),
                ("ARM", "aarch64", 4), ("ARM64", "", 8)):
            with self.subTest(machine=machine, os_arch=os_arch):
                with mock.patch.object(native.platform, "system", return_value="Windows"),                      mock.patch.object(native.platform, "machine", return_value=machine),                      mock.patch.object(native.struct, "calcsize", return_value=pointer),                      mock.patch.object(native, "windows_os_architecture", return_value=os_arch):
                    host = native.host_identity()
                self.assertTrue(native.host_errors(host))
        for machine, arch, pointer in (
                ("AMD64", "x86_64", 8), ("x86", "x86", 4),
                ("ARM", "arm", 4), ("ARM64", "aarch64", 8)):
            with self.subTest(machine=machine):
                with mock.patch.object(native.platform, "system", return_value="Windows"),                      mock.patch.object(native.platform, "machine", return_value=machine),                      mock.patch.object(native.struct, "calcsize", return_value=pointer),                      mock.patch.object(native, "windows_os_architecture", return_value=arch):
                    host = native.host_identity()
                self.assertEqual(native.host_errors(host), [])
                del host["os_native_architecture"]
                self.assertTrue(native.host_errors(host))

    def test_library_command_archive_kind_and_padding_are_checked(self):
        path = self.fixture.work / "synthetic.exz"
        path.write_bytes(archive_bytes(False))
        self.assertEqual(native.exz_identity(path)["kind"], "library")
        data = bytearray(archive_bytes(True))
        data[-1] = 1
        path.write_bytes(data)
        with self.assertRaises((ValueError, lzma.LZMAError)):
            native.exz_identity(path)

    def test_wrong_retained_native_program_cannot_replace_the_required_command(self):
        f = self.fixture
        changed = copy.deepcopy(f.report)
        row = next(item for item in changed["commands"] if item["name"] == "library-refuse")
        path = f.relocated / "bin/CMotiveBCC"
        row["program"] = {"path": f.rel(path), "sha256": native.sha(path)}
        row["command"][0] = str(path)
        self.rejected(changed, "exact installed/staged")

    def test_build_and_ctest_commands_are_bound_to_retained_configuration(self):
        for name, flag in (("native-build", "--build"), ("native-install", "--install"), ("native-ctest", "--test-dir")):
            changed = copy.deepcopy(self.fixture.report)
            row = next(item for item in changed["commands"] if item["name"] == name)
            row["command"][row["command"].index(flag) + 1] = "/different/build"
            self.rejected(changed)

    def test_probe_source_cannot_be_replaced_by_fabricated_constant_output(self):
        f = self.fixture
        path = f.root / f.report["host_probe"]["source"]
        path.write_text("int main(void) { return 0; }\n")
        f.report["host_probe"]["source_sha256"] = native.sha(path)
        self.rejected(text="probe source")

    def test_rebuilt_images_and_scenario_artifacts_must_remain_unchanged(self):
        f = self.fixture
        row = f.report["image_rebuilds"][0]
        path = f.root / row["directory"] / "CMotive.exz"
        path.write_bytes(archive_bytes(False))
        row["files_sha256"][path.name] = native.sha(path)
        self.rejected(text="rebuilt command images")

    def test_status_only_inner_suite_results_and_partial_workload_arguments_are_rejected(self):
        f = self.fixture
        suite = next(item for item in f.report["suites"] if item["name"] == "integration")
        path = f.root / suite["result"]["path"]
        f.write_json(path, {"status": "PASS"})
        suite["result"]["sha256"] = native.sha(path)
        self.rejected(text="full source/artifact binding")
        changed = copy.deepcopy(f.report)
        row = next(item for item in changed["commands"] if item["name"] == "suite-sys-extended")
        row["command"].append("--help")
        self.rejected(changed, "incomplete workload")

    def test_truncated_command_vectors_return_validation_errors(self):
        changed = copy.deepcopy(self.fixture.report)
        row = next(item for item in changed["commands"] if item["name"] == "native-build")
        row["command"] = [row["command"][0], "--build"]
        self.rejected(changed)

    def test_loader_environment_removes_all_overrides_without_mutating_input(self):
        original = {"PATH": "host-tools", "SAFE": "kept", "LD_LIBRARY_PATH": "wrong", "LD_AUDIT": "wrong",
                    "LD_PRELOAD": "wrong", "DYLD_INSERT_LIBRARIES": "wrong", "OPENSSL_CONF": "wrong",
                    "OPENSSL_CONF_INCLUDE": "wrong", "OPENSSL_MODULES": "wrong", "PARROT_RUNTIME": "wrong"}
        before = original.copy()
        self.assertEqual(native.clean_loader_environment(original), {"PATH": "host-tools", "SAFE": "kept"})
        self.assertEqual(original, before)

    def test_elf_dynamic_metadata_and_malformed_bounds(self):
        path = self.fixture.work / "metadata.so"
        path.write_bytes(dynamic_object_bytes())
        self.assertEqual(native.elf_dynamic(path), {"needed": ["libc.so.6"], "soname": "libfixture.so.1",
                                                   "runpath": ["$ORIGIN"], "rpath": [], "interpreter": None})
        for description, offset, kind, value in (("header count", 56, "H", 5000),
                                                ("header offset", 32, "Q", 2**63),
                                                ("segment extent", 96, "Q", 2**63),
                                                ("string offset", 264, "Q", 10000)):
            with self.subTest(description=description):
                data = bytearray(dynamic_object_bytes())
                struct.pack_into("<" + kind, data, offset, value)
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    native.elf_dynamic(path)
        for dependency in ("/tmp/hidden.so", "../hidden.so", "bad\\name.so", "bad\nname.so"):
            path.write_bytes(dynamic_object_bytes(needed=(dependency,)))
            with self.assertRaises(ValueError):
                native.elf_dynamic(path)

    def test_recursive_runtime_inventory_preserves_modules_and_soname_aliases(self):
        base = self.fixture.work / "runtime"
        expected = ["libcurl.so", "libcurl.so.4", "ossl-modules/legacy.so", "plugins/provider.dylib", "peer.dll"]
        for relative in expected + ["libcurl.so.backup", "notes.so.txt", "module.a"]:
            self.fixture.write(base / relative, b"fixture")
        self.assertEqual([path.relative_to(base).as_posix() for path in native.runtime_libraries(base)], sorted(expected))

    def test_private_source_snapshot_excludes_build_products_and_cache(self):
        root = self.fixture.root
        expected = ["3rd_party/lock.json", "3rd_party/build.py", "3rd_party/downloads/source.tar.xz",
                    "3rd_party/licenses/library-LICENSE.txt", "3rd_party/test-downloads/peer.whl",
                    "3rd_party/curl-local.patch", "3rd_party/source-verification/acquisition.json"]
        excluded = ["3rd_party/provenance/absolute-build-paths.json", "3rd_party/logs/build.log",
                    "3rd_party/install/lib/private.so", "tests/fixtures/__pycache__/peer.pyc"]
        for relative in expected + excluded:
            self.fixture.write(root / relative, b"fixture")
        paths = {path.relative_to(root).as_posix() for path in native.input_files(root)}
        self.assertTrue(set(expected).issubset(paths))
        self.assertFalse(set(excluded) & paths)

    def test_fixture_cache_exclusion_preserves_literal_names_and_binary_inputs(self):
        expected = {"peer.py", "data.bin", "upper.PYC", "upper.PYO", "literal/__pycache__",
                    "__pycache__-data/value.bin", "prefix__pycache__/value.bin",
                    "__PYCACHE__/value.bin", "nested/peer.py", "nested/cache.pyc.bin"}
        excluded = {"peer.pyc", "peer.pyo", "nested/peer.pyc", "nested/peer.pyo",
                    "nested/__pycache__/peer.py", "nested/__pycache__/deep/data.bin",
                    "other/__pycache__/upper.PYC"}
        for location in ("fixture-selection", "ancestor/__pycache__/project"):
            with self.subTest(location=location):
                root = self.fixture.work / location
                fixtures = root / "tests/fixtures"
                for relative in expected | excluded:
                    self.fixture.write(fixtures / relative, b"\x00\xff binary fixture\n")
                before = {path.relative_to(fixtures).as_posix(): native.sha(path)
                          for path in native.input_files(root)}
                self.assertEqual(set(before), expected)
                for relative in excluded:
                    self.fixture.write(fixtures / relative, b"regenerated cache\n")
                after = {path.relative_to(fixtures).as_posix(): native.sha(path)
                         for path in native.input_files(root)}
                self.assertEqual(after, before)
                self.fixture.write(fixtures / "data.bin", b"\x00\x80 changed binary fixture\n")
                changed = {path.relative_to(fixtures).as_posix(): native.sha(path)
                           for path in native.input_files(root)}
                self.assertEqual(set(changed), expected)
                self.assertNotEqual(changed["data.bin"], before["data.bin"])

    def test_explicit_native_tls_selection_cannot_hide_a_missing_case(self):
        changed = copy.deepcopy(self.fixture.report)
        row = next(item for item in changed["commands"] if item["name"] == "suite-tls-quic")
        row["command"].pop()
        self.rejected(changed, "explicit selector")
        script = self.fixture.snapshot / native.SUITES["tls-quic"][0]
        self.assertEqual(native.suite_test_count("tls-quic", script), 4)
        script.write_text("class TLSQUIC:\n    def test_other(self): pass\n")
        with self.assertRaises(ValueError):
            native.suite_test_count("tls-quic", script)

    def test_spec_loaded_verifier_resolves_its_sibling_network_inputs(self):
        path = ROOT / "tools/native_evidence.py"
        spec = importlib.util.spec_from_file_location("native_verifier_explicit_fixture", path)
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        self.assertEqual(verifier.input_files(self.fixture.root), native.input_files(self.fixture.root))

    def test_compiler_selected_sanitizer_pins_require_exact_supported_sonames(self):
        runtime = self.fixture.work / "libasan.so.8.0.0"
        runtime.write_bytes(dynamic_object_bytes(soname="libasan.so.8"))
        expected = {str(runtime.resolve()): native.sha(runtime)}
        with mock.patch.object(native, "host_identity", return_value=self.fixture.host), \
                mock.patch.object(native.subprocess, "run", return_value=SimpleNamespace(
                    returncode=0, stdout=str(runtime.resolve()) + "\n", stderr="")) as command:
            self.assertEqual(native.sanitizer_runtime_pins("cc", ("libasan.so",)), expected)
            self.assertEqual(command.call_args.args[0], ["cc", "-print-file-name=libasan.so"])
            with self.assertRaises(ValueError):
                native.sanitizer_runtime_pins("cc", ("libcrypto.so",))
            with self.assertRaises(ValueError):
                native.sanitizer_runtime_pins("cc", ("libasan.so", "libasan.so"))
            runtime.write_bytes(dynamic_object_bytes(soname="libcrypto.so.3"))
            with self.assertRaisesRegex(ValueError, "unsupported sanitizer runtime ABI"):
                native.sanitizer_runtime_pins("cc", ("libasan.so",))

    def test_diagnostic_loader_allowance_never_relaxes_production_audits(self):
        base = self.fixture.work / "diagnostic relocation"
        binary = base / "bin/program"
        self.fixture.write(binary, dynamic_object_bytes(needed=("libasan.so.8",), soname=None, runpath="$ORIGIN/../lib"))
        runtime = self.fixture.work / "system-runtime/libasan.so.8.0.0"
        self.fixture.write(runtime, dynamic_object_bytes(soname="libasan.so.8"))
        pins = {str(runtime.resolve()): native.sha(runtime)}
        real_dynamic, real_is_file = native.elf_dynamic, Path.is_file
        def metadata(path):
            result = real_dynamic(path)
            if Path(path) == binary:
                result["interpreter"] = "/lib64/ld-linux-x86-64.so.2"
            return result
        def regular_file(path):
            return str(path) == "/lib64/ld-linux-x86-64.so.2" or real_is_file(path)
        loaded = SimpleNamespace(returncode=0, stdout="libasan.so.8 => " + str(runtime) + " (0x1)\n", stderr="")
        with mock.patch.object(native, "host_identity", return_value=self.fixture.host), \
                mock.patch.object(native, "elf_dynamic", side_effect=metadata), \
                mock.patch.object(Path, "is_file", regular_file), \
                mock.patch.object(native.subprocess, "run", return_value=loaded), \
                mock.patch.dict(os.environ, {"CMOTIVE_TEST_SANITIZER_LIBRARIES": json.dumps(pins)}):
            with self.assertRaisesRegex(ValueError, "fell back outside"):
                native.audit_linux_runtime(base, [binary], [])
            report = native.audit_linux_runtime(base, [binary], [], sanitizer_pins=pins)
            self.assertEqual(report["sanitizer_runtime_sha256"], pins)
            self.assertTrue(report["objects"][0]["loaded"][0]["sanitizer"])
            changed = self.fixture.work / "other-runtime/libasan.so.8.0.0"
            self.fixture.write(changed, runtime.read_bytes())
            loaded.stdout = "libasan.so.8 => " + str(changed) + " (0x1)\n"
            with self.assertRaisesRegex(ValueError, "differs from its exact pin"):
                native.audit_linux_runtime(base, [binary], [], sanitizer_pins=pins)
            with self.assertRaisesRegex(ValueError, "hash changed"):
                native.audit_linux_runtime(base, [binary], [], sanitizer_pins={str(runtime): "0" * 64})
            runtime.write_bytes(dynamic_object_bytes(soname="libcrypto.so.3"))
            with self.assertRaisesRegex(ValueError, "supported sanitizer runtime"):
                native.audit_linux_runtime(base, [binary], [], sanitizer_pins={str(runtime): native.sha(runtime)})

    def _audit_external_dependencies(self, needed, *, diagnostic=False):
        base = self.fixture.work / "system ABI relocation"
        binary = base / "bin/program"
        names = list(needed) + (["libasan.so.8"] if diagnostic else [])
        self.fixture.write(binary, dynamic_object_bytes(needed=names, soname=None,
                                                       runpath="$ORIGIN/../lib"))
        external, pins = [], None
        for name in names:
            path = self.fixture.work / "outside installation" / name
            self.fixture.write(path, dynamic_object_bytes(soname=name))
            external.append(name + " => " + str(path) + " (0x1)\n")
            if name == "libasan.so.8":
                pins = {str(path.resolve()): native.sha(path)}
        real_dynamic, real_is_file = native.elf_dynamic, Path.is_file
        def metadata(path):
            result = real_dynamic(path)
            if Path(path) == binary:
                result["interpreter"] = "/lib64/ld-linux-x86-64.so.2"
            return result
        def regular_file(path):
            return str(path) == "/lib64/ld-linux-x86-64.so.2" or real_is_file(path)
        loaded = SimpleNamespace(returncode=0, stdout="".join(external), stderr="")
        with mock.patch.object(native, "host_identity", return_value=self.fixture.host), \
                mock.patch.object(native, "elf_dynamic", side_effect=metadata), \
                mock.patch.object(Path, "is_file", regular_file), \
                mock.patch.object(native.subprocess, "run", return_value=loaded):
            return native.audit_linux_runtime(base, [binary], [], sanitizer_pins=pins)

    def test_exact_system_libcrypt_abi_is_allowed_but_optional(self):
        for diagnostic in (False, True):
            with self.subTest(diagnostic=diagnostic):
                report = self._audit_external_dependencies(("libcrypt.so.1",), diagnostic=diagnostic)
                loaded = next(row for row in report["objects"][0]["loaded"] if row["name"] == "libcrypt.so.1")
                self.assertEqual(loaded, {"name": "libcrypt.so.1", "system": True})
                self.assertIn("libcrypt.so.1", report["system_allowlist"])
        report = self._audit_external_dependencies(())
        self.assertEqual(report["objects"][0]["loaded"], [])
        self.assertNotIn("sanitizer_runtime_sha256", report)

    def test_system_libcrypt_baseline_rejects_other_abis_and_all_private_providers(self):
        providers = ("libssl.so.3", "libcrypto.so.3", "libcurl.so.4", "libssh.so.4",
                     "libnetsnmp.so.45", "libnetsnmpagent.so.45", "libnetsnmphelpers.so.45",
                     "libnetsnmpmibs.so.45", "libnetsnmptrapd.so.45", "libnghttp2.so.14",
                     "libnghttp3.so.9", "libngtcp2.so.16", "libngtcp2_crypto_ossl.so.0",
                     "libz.so.1", "libsqlite3.so.0", "libxml2.so.16", "libpcre2-8.so.0",
                     "libicuuc.so.79", "libicudata.so.79")
        for stems in native.PRIVATE_LIBRARY_STEMS.values():
            for stem in stems:
                self.assertTrue(any(name.startswith(stem + ".") for name in providers), stem)
        for name in ("libcrypt.so", "libcrypt.so.2", *providers):
            for diagnostic in (False, True):
                with self.subTest(name=name, diagnostic=diagnostic), \
                        self.assertRaisesRegex(ValueError, "fell back outside its installation: " + re.escape(name)):
                    self._audit_external_dependencies((name,), diagnostic=diagnostic)


    def test_each_backend_native_suite_requires_one_complete_execution(self):
        self.assertEqual(self.errors(), [])
        for name in ("xml", "regex", "unicode"):
            for defect in ("missing-suite", "duplicate-suite", "missing-command", "selected-method"):
                with self.subTest(suite=name, defect=defect):
                    changed = copy.deepcopy(self.fixture.report)
                    suite = next(row for row in changed["suites"] if row["name"] == name)
                    command = next(row for row in changed["commands"] if row["name"] == "suite-" + name)
                    if defect == "missing-suite": changed["suites"].remove(suite)
                    elif defect == "duplicate-suite": changed["suites"].append(copy.deepcopy(suite))
                    elif defect == "missing-command": changed["commands"].remove(command)
                    else: command["command"].append("Checks.test_one")
                    self.rejected(changed)

    def test_dual_native_provider_contract_in_retained_source(self):
        root, _, _ = self.backend_source_bundle("dual-provider-source")
        base = root / "3rd_party"
        lock = json.loads((base / "lock.json").read_text())
        profile = json.loads((base / "backend-profiles.json").read_text())
        targets = ["linux-x86_64", "linux-aarch64"]
        lock.update(target="linux-x86_64", native_targets=targets)
        profile["native_targets"] = targets
        self.fixture.write_json(base / "lock.json", lock)
        self.fixture.write_json(base / "backend-profiles.json", profile)
        self.assertEqual(native.dependency_sources(root)["libraries"], ["icu", "libxml2", "pcre2"])
        profile["native_targets"] = ["linux-aarch64"]
        self.fixture.write_json(base / "backend-profiles.json", profile)
        with self.assertRaisesRegex(ValueError, "native target contract"):
            native.dependency_sources(root)

    def test_backend_native_suite_raw_failure_overrides_pass_record(self):
        self.assertEqual(self.errors(), [])
        for name in ("xml", "regex", "unicode"):
            with self.subTest(suite=name):
                changed = copy.deepcopy(self.fixture.report)
                command = next(row for row in changed["commands"] if row["name"] == "suite-" + name)
                path = self.fixture.root / command["stderr"]
                saved = path.read_bytes()
                try:
                    path.write_text("Ran 1 test in 0.01s\n\nFAILED (errors=1)\n")
                    command["stderr_sha256"] = native.sha(path)
                    self.rejected(changed)
                finally:
                    path.write_bytes(saved)

    def test_backend_source_bundles_bind_both_layouts_without_recipe_imports(self):
        identities = []
        for installed in (False, True):
            with self.subTest(installed=installed):
                root, base, _ = self.backend_source_bundle("source-layout-" + str(installed), installed=installed)
                result = native.dependency_sources(root)
                self.assertEqual(result["libraries"], ["icu", "libxml2", "pcre2"])
                self.assertIn((base / "backend_providers.py").as_posix(), result["recipes"])
                self.assertIn((base / "source-verification/acquisition.json").as_posix(), result["recipes"])
                self.assertEqual(len(result["archives"]), 3)
                self.assertEqual(len(result["notices"]), 6)
                identities.append(native.dependency_identity(result))
        self.assertEqual(identities[0], identities[1], "Make and CMake retain the same source/notice bytes under different prefixes")

    def test_backend_source_inventory_rejects_partial_changed_or_missing_provenance(self):
        defects = ("partial-providers", "duplicate-profile", "changed-archive", "profile-pin-mismatch",
                   "missing-verification", "empty-notice", "changed-install-notice", "unsafe-notice")
        for defect in defects:
            with self.subTest(defect=defect):
                root, base, licenses = self.backend_source_bundle("source-defect-" + defect, installed=True)
                self.assertEqual(native.dependency_sources(root)["libraries"], ["icu", "libxml2", "pcre2"])
                lock_path, profile_path = root / base / "lock.json", root / base / "backend-profiles.json"
                lock, profile = json.loads(lock_path.read_text()), json.loads(profile_path.read_text())
                if defect == "partial-providers":
                    lock["libraries"].pop()
                    self.fixture.write_json(lock_path, lock)
                elif defect == "duplicate-profile":
                    profile["providers"].append(copy.deepcopy(profile["providers"][0]))
                    self.fixture.write_json(profile_path, profile)
                elif defect == "changed-archive":
                    self.fixture.write(root / base / "downloads" / lock["libraries"][0]["filename"], b"changed source archive")
                elif defect == "profile-pin-mismatch":
                    profile["providers"][0]["archive"]["sha256"] = "0" * 64
                    self.fixture.write_json(profile_path, profile)
                elif defect == "missing-verification":
                    (root / base / "source-verification/acquisition.json").unlink()
                elif defect == "empty-notice":
                    self.fixture.write(root / base / "licenses/libxml2/NOTICE.txt", b"")
                elif defect == "changed-install-notice":
                    self.fixture.write(root / licenses / "libxml2/NOTICE.txt", b"another notice")
                else:
                    profile["providers"][0]["notice_files"] = ["/outside/NOTICE.txt"]
                    self.fixture.write_json(profile_path, profile)
                with self.assertRaises((ValueError, OSError)):
                    native.dependency_sources(root)

    def test_backend_runtime_inventory_requires_icu_data_and_each_provider(self):
        root = self.fixture.work / "backend-runtime-inventory"
        names = ("libxml2.so.16", "libpcre2-8.so.0", "libicuuc.so.79", "libicudata.so.79")
        paths = [root / "lib" / name for name in names]
        for path in paths:
            self.fixture.write(path, dynamic_object_bytes(needed=(), soname=path.name))
        sources = {"libraries": ["libxml2", "pcre2", "icu"]}
        expected = {path.relative_to(root).as_posix(): native.sha(path) for path in paths}
        self.assertEqual(native.private_runtime_inventory(root, sources), expected)
        for path in paths:
            saved = path.read_bytes()
            try:
                with self.subTest(missing=path.name):
                    path.unlink()
                    with self.assertRaisesRegex(ValueError, "no retained runtime DSO"):
                        native.private_runtime_inventory(root, sources)
                    path.write_bytes(dynamic_object_bytes(needed=(), soname="libunrelated.so.1"))
                    with self.assertRaisesRegex(ValueError, "no retained runtime DSO"):
                        native.private_runtime_inventory(root, sources)
            finally:
                path.write_bytes(saved)

    def test_private_runtime_probe_output_binds_backend_versions_and_observed_data(self):
        versions = {name: "1.0" for name in ("libssh", "net-snmp", "openssl", "zlib", "curl", "nghttp2", "nghttp3", "ngtcp2", "sqlite")}
        versions.update(libxml2="2.15.4", pcre2="10.49", icu="79.1")
        sources = {"libraries": sorted(versions), "versions": versions}
        rows = [hashlib.sha256(b"abc").hexdigest(), "1.0/fixture", "1.0", "OpenSSL 1.0 fixture", "1.0",
                "libcurl/1.0 OpenSSL/1.0 libssh/1.0 nghttp2/1.0 nghttp3/1.0 ngtcp2/1.0",
                "1.0", "2.15.4", "10.49", "17.0.0", "79.1", "18.0", "123.4"]
        self.assertTrue(native.verify_private_runtime_output("\n".join(rows) + "\n", sources))
        # The data version is observed, not guessed from the release number.
        for observed in ("0", "0.0", "9", "123.4.5.6"):
            changed = list(rows); changed[12] = observed
            self.assertTrue(native.verify_private_runtime_output("\n".join(changed) + "\n", sources))
        for index,value in ((7,"2.15.3"), (8,"10.48"), (9,"16.0.0"), (10,"78.1"), (11,"17.0"),
                            (12,""), (12,"unknown"), (12,"123.4.5.6.7")):
            with self.subTest(row=index, value=value):
                changed = list(rows); changed[index] = value
                with self.assertRaises(ValueError):
                    native.verify_private_runtime_output("\n".join(changed) + "\n", sources)
        for changed in (rows[:-1], rows + [rows[-1]]):
            with self.assertRaises(ValueError):
                native.verify_private_runtime_output("\n".join(changed) + "\n", sources)


if __name__ == "__main__":
    unittest.main(verbosity=2)
