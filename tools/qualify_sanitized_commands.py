#!/usr/bin/env python3
"""Instrument and execute the complete command/image/stdlib path in isolation.

Requires an already fully ASan/UBSan-built pinned Parrot SDK. The native
component runner can produce one offline. Canonical commands and libraries are
never replaced by this diagnostic/qualification build. BSL-1.0.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

from qualify_native import save_receipt
from qualify_native_components import SANITIZER_FLAGS, verify_patch_targets
from release_gate import source_fingerprint, test_fingerprint, current_binary_hashes
from native_evidence import windows_layout_inputs, sanitizer_runtime_pins
import network_build

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parrot-source", type=Path)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--output", type=Path, default=EVIDENCE / "sanitized-commands.json")
    args = parser.parse_args()
    EVIDENCE.mkdir(exist_ok=True)
    report = {"status": "RUNNING", "scope": "isolated full-command, bytecode-image and Sys/STL ASan/UBSan execution",
              "commands": [], "suites": [], "host": {"system": platform.system(), "machine": platform.machine()},
              "build_identity_unchanged": False, "source_identity_unchanged": False,
              "test_identity_unchanged": False, "binary_identity_unchanged": False,
              "canonical_inputs_match_snapshot": False, "snapshot_identity_unchanged": False,
              "artifact_identity_unchanged": False,
              "limitations": ["LeakSanitizer availability is reported by native-components.json; disabled here when the host probe is blocked.",
                              "An isolated snapshot PASS does not qualify later canonical source changes.",
                              "No other host or race-detector result is implied."]}
    save_receipt(args.output, report)
    started = time.monotonic()
    env = os.environ.copy()
    env.pop("LD_LIBRARY_PATH", None)
    env.pop("LD_PRELOAD", None)
    env.pop("LSAN_OPTIONS", None)
    for name in list(env):
        if name.startswith("CMOTIVE_"):
            env.pop(name, None)
    env.update(ASAN_OPTIONS="detect_leaks=0:detect_stack_use_after_return=0",
               UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
    report["sanitizer_runtime_sha256"] = sanitizer_runtime_pins(args.cc)
    env["CMOTIVE_TEST_SANITIZER_LIBRARIES"] = json.dumps(report["sanitizer_runtime_sha256"], sort_keys=True)

    def run(label, command, cwd, expected=0, timeout=600):
        log = EVIDENCE / ("sanitized-commands-" + label + ".log")
        begin = time.monotonic()
        with log.open("wb") as stream:
            try:
                result = subprocess.run([str(x) for x in command], cwd=cwd, env=env,
                                        stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
                code = result.returncode
            except subprocess.TimeoutExpired:
                stream.write(b"\nSANITIZED COMMAND QUALIFICATION TIMEOUT\n")
                code = 124
        row = {"name": label, "command": [str(x) for x in command], "exit": code,
               "status": "PASS" if code == 0 else "FAIL", "seconds": round(time.monotonic() - begin, 3),
               "log": str(log.relative_to(ROOT)), "log_sha256": digest(log)}
        if expected is not None:
            require(code == expected, label + " failed; see " + row["log"])
        return row

    try:
        require((platform.system(), platform.machine()) == ("Linux", "x86_64"), "This execution runner is Linux x86_64 only.")
        report.update(source_fingerprint=source_fingerprint(), test_fingerprint=test_fingerprint(),
                      binary_sha256=current_binary_hashes())
        require(all(value is not None for value in report["binary_sha256"].values()),
                "canonical commands, runtime, command images and libraries must exist before qualification")
        if args.parrot_source is None:
            components = json.loads((EVIDENCE / "native-components.json").read_text())
            args.parrot_source = Path(components["instrumented_runtime_tree"])
        sdk = args.parrot_source.resolve(strict=True)
        manifest = json.loads((ROOT / "vendor/parrot-runtime-patches.json").read_text())
        verify_patch_targets(sdk, manifest)
        require("-fsanitize=address,undefined" in (sdk / "Makefile").read_text(), "Parrot SDK was not built with ASan/UBSan")
        library = sdk / "blib/lib/libparrot.so.8.2.0"
        report["runtime_sha256"] = digest(library)
        report["runtime_source"] = str(sdk)
        components_path = EVIDENCE / "native-components.json"
        if components_path.is_file():
            leak = json.loads(components_path.read_text()).get("leak_sanitizer", {})
            report["leak_sanitizer"] = leak
            if leak.get("status") in {"PASS", "AVAILABLE"}:
                env["ASAN_OPTIONS"] = "detect_leaks=1:detect_stack_use_after_return=0"
        report["sanitizer_environment"] = {key: env[key] for key in ("ASAN_OPTIONS", "UBSAN_OPTIONS")}
        (ROOT / "build").mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="sanitized-commands-", dir=ROOT / "build"))
        snapshot = work / "project"
        snapshot.mkdir()
        report["snapshot_directory"] = str(snapshot.relative_to(ROOT))
        paths = []
        for directory in ("src", "stdlib", "tools", "examples"):
            paths += [p for p in (ROOT / directory).rglob("*") if p.is_file() and p.suffix not in {".exz", ".pyc"} and "__pycache__" not in p.parts]
        paths += [p for p in (ROOT / "tests").glob("*") if p.is_file() and p.suffix in {".py", ".c"}]
        paths += [p for p in (ROOT / "tests/fixtures").rglob("*")
                  if p.is_file() and p.suffix not in {".pyc", ".pyo"}
                  and "__pycache__" not in p.relative_to(ROOT / "tests/fixtures").parts[:-1]]
        paths += [p for p in (ROOT / "vendor").glob("*") if p.is_file() and p.suffix in {".zip", ".patch", ".json"}]
        paths += [ROOT / name for name in ("Makefile", "CMakeLists.txt", "CMakePresets.json", "LICENSE")]
        paths += windows_layout_inputs(ROOT)
        hashes = {}
        for path in sorted(set(paths)):
            relative = path.relative_to(ROOT)
            destination = snapshot / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            data = path.read_bytes()
            destination.write_bytes(data)
            hashes[str(relative)] = hashlib.sha256(data).hexdigest()
        require(all((ROOT / name).is_file() and digest(ROOT / name) == value for name, value in hashes.items()),
                "inputs changed while the isolated snapshot was being copied; rerun after source freeze")
        report["snapshot_input_sha256"] = hashes
        for name in ("bin", "lib", "libexec", "evidence"):
            (snapshot / name).mkdir(exist_ok=True)
        shutil.copy2(library, snapshot / "lib/libparrot.so.8.2.0")
        report["network_sdk_sha256"] = network_build.stage_sdk(ROOT, snapshot, test_tools=True)
        hashes.update(report["network_sdk_sha256"])
        hashes.update({p.relative_to(ROOT).as_posix():digest(p) for p in network_build.source_inputs(ROOT)})
        report["peer_tool_sha256"] = {p.relative_to(ROOT).as_posix():digest(p) for p in (ROOT/"3rd_party/test-tools").rglob("*")
                                     if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}
        hashes.update(report["peer_tool_sha256"])
        objects = work / "objects"
        objects.mkdir()
        sources = sorted(p for p in (snapshot / "src").glob("*.c") if p.name != "driver.c")
        base = [args.cc, "-std=c11", *SANITIZER_FLAGS, "-Wall", "-Wextra", "-Wpedantic",
                "-DCM_EXZ_LZMA_ABI_SHIM=1", "-I" + str(snapshot / "src"), "-I" + str(sdk / "include"), *network_build.compile_flags(snapshot)]

        def compile_source(source):
            target = objects / (source.stem + ".o")
            return target, run("build-" + source.stem, [*base, "-c", source, "-o", target], snapshot)

        with ThreadPoolExecutor(max_workers=4) as workers:
            compiled = list(workers.map(compile_source, sources))
        report["commands"].extend(row for _, row in compiled)
        object_files = [target for target, _ in compiled]
        for name, defines in (("CMotive", []), ("CMotiveBCC", ["-DCMOTIVE_BCC=1"]),
                              ("build-tool-images", ["-DCMOTIVE_IMAGE_BUILDER=1"])):
            command = [*base, *defines, snapshot / "src/driver.c", *object_files,
                       "-L" + str(snapshot / "lib"), "-l:libparrot.so.8.2.0", "-l:liblzma.so.5", "-lm", "-pthread",
                       "-Wl,-rpath,$ORIGIN/../lib", *network_build.link_flags(snapshot, relative=True), "-o", snapshot / "bin" / name]
            report["commands"].append(run("link-" + name, command, snapshot))
        report["commands"].append(run("tool-images", [snapshot / "bin/build-tool-images", snapshot / "libexec"], snapshot))
        for module in ("CMotiveAndObjective", "Sys", "SysSTL"):
            command = [snapshot / "bin/CMotiveBCC", snapshot / "stdlib" / (module + ".CMOT"),
                       "-I", snapshot / "stdlib/include", "--library", "--module", module,
                       "-o", snapshot / "stdlib" / (module + ".exz")]
            report["commands"].append(run("library-" + module, command, snapshot))
        report["artifact_sha256"] = {str(path.relative_to(snapshot)): digest(path)
                                     for directory in ("bin", "lib", "libexec", "stdlib")
                                     for path in (snapshot / directory).glob("*")
                                     if path.is_file() and (directory != "stdlib" or path.suffix == ".exz")}
        print("Isolated fully instrumented commands, images and libraries built", flush=True)
        suites = ["test_tool_images.py", "test_integration.py", "test_compiler_semantics.py",
                  "test_language_completion.py", "test_main_arguments.py", "test_driver_hardening.py",
                  "test_class_value_arrays.py", "test_legacy_compatibility.py", "test_array_value_models.py",
                  "test_formatted_output.py", "test_format_library.py", "test_runtime_diagnostics.py"]
        suites += sorted(path.name for path in (snapshot / "tests").glob("test_sys*.py"))
        suites += ["test_web_backend.py", "test_backend_services.py", "test_network_transfer.py", "test_ssh_snmp.py", "test_tls_quic.py", "test_database.py", "test_noncopyable.py",
                   "test_xml.py", "test_regex.py", "test_unicode.py"]
        for filename in suites:
            row = run(filename.removesuffix(".py"), [sys.executable, snapshot / "tests" / filename], snapshot,
                      expected=None, timeout=1200)
            report["suites"].append(row)
            print(filename + ": " + row["status"], flush=True)
        report["snapshot_identity_unchanged"] = all(digest(snapshot / name) == value for name, value in hashes.items())
        report["canonical_inputs_match_snapshot"] = all((ROOT / name).is_file() and digest(ROOT / name) == value for name, value in hashes.items())
        report["source_identity_unchanged"] = report["source_fingerprint"] == source_fingerprint()
        report["test_identity_unchanged"] = report["test_fingerprint"] == test_fingerprint()
        report["binary_identity_unchanged"] = report["binary_sha256"] == current_binary_hashes()
        report["build_identity_unchanged"] = report["source_identity_unchanged"] and report["binary_identity_unchanged"]
        report["artifact_identity_unchanged"] = all((snapshot / name).is_file() and digest(snapshot / name) == value
                                                  for name, value in report["artifact_sha256"].items())
        require(report["snapshot_identity_unchanged"], "snapshot source/test inputs changed during execution")
        require(report["artifact_identity_unchanged"], "instrumented snapshot binaries/images/libraries changed during execution")
        require(report["canonical_inputs_match_snapshot"] and report["build_identity_unchanged"] and
                report["test_identity_unchanged"], "canonical source, test or binary inputs changed during qualification")
        require(all(row["status"] == "PASS" for row in report["suites"]), "one or more end-to-end sanitizer suites failed")
        report["status"] = "PASS"
    except Exception as error:
        report["status"] = "FAIL"
        report["error"] = str(error)
    finally:
        if report["status"] == "RUNNING":
            report["status"] = "FAIL"
            report["error"] = "qualification interrupted before completion"
        report["seconds"] = round(time.monotonic() - started, 3)
        save_receipt(args.output, report)
    print("Sanitized command snapshot: " + report["status"] + " (" + str(args.output) + ")", flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
