#!/usr/bin/env python3
"""Retain an actual native CMake build, installation, relocation and full suites.

The input build must already be configured for this host. All product artifacts,
source/test inputs, raw logs and SDK proof remain available to the verifier.
Missing tools, skipped tests, cross builds and unsupported numeric profiles never
produce a native PASS. Boost Software License 1.0.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

try:
    from . import native_evidence as native
    from . import network_build
except ImportError:
    import native_evidence as native
    import network_build

ROOT = Path(__file__).resolve().parents[1]
# Other qualification tools import this stable atomic-writer API.
save_receipt = native.save_json
arch = native.architecture

HOST_PROBE = r'''#include <parrot/api.h>
#include <float.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#if defined(_WIN32)
#define HOST_SYSTEM "Windows"
#elif defined(__APPLE__)
#define HOST_SYSTEM "Darwin"
#elif defined(__linux__)
#define HOST_SYSTEM "Linux"
#else
#define HOST_SYSTEM "unsupported"
#endif
#if defined(__x86_64__) || defined(_M_X64)
#define HOST_ARCH "x86_64"
#elif defined(__aarch64__) || defined(_M_ARM64)
#define HOST_ARCH "aarch64"
#elif defined(__arm__) || defined(_M_ARM)
#define HOST_ARCH "arm"
#elif defined(__i386__) || defined(_M_IX86)
#define HOST_ARCH "x86"
#else
#define HOST_ARCH "unsupported"
#endif
int main(void) {
    const uint16_t word = 1;
    const unsigned char *bytes = (const unsigned char *)&word;
    const long double one = 1.0L, negative_zero = -0.0L;
    static const unsigned char one80[10] = {0,0,0,0,0,0,0,0x80,0xff,0x3f};
    static const unsigned char negative_zero80[10] = {0,0,0,0,0,0,0,0,0,0x80};
    int binary80_layout = 0;
    if (CHAR_BIT == 8 && (sizeof(long double) == 12 || sizeof(long double) == 16) &&
        LDBL_MANT_DIG == 64 && LDBL_MAX_EXP == 16384 && LDBL_MIN_EXP == -16381 &&
        bytes[0] == 1) {
        binary80_layout = !memcmp(&one, one80, sizeof(one80)) &&
                          !memcmp(&negative_zero, negative_zero80, sizeof(negative_zero80));
    }
    printf("{\"system\":\"%s\",\"architecture\":\"%s\",\"pointer_bytes\":%u,"
           "\"char_bit\":%u,\"parrot_int_bytes\":%u,\"parrot_float_bytes\":%u,"
           "\"long_double_bytes\":%u,\"long_double_mant_dig\":%u,"
           "\"long_double_max_exp\":%d,\"long_double_min_exp\":%d,"
           "\"little_endian\":%s,\"long_double_binary80_layout\":%s}\n",
           HOST_SYSTEM, HOST_ARCH, (unsigned)sizeof(void *), (unsigned)CHAR_BIT,
           (unsigned)sizeof(Parrot_Int), (unsigned)sizeof(Parrot_Float),
           (unsigned)sizeof(long double), (unsigned)LDBL_MANT_DIG,
           LDBL_MAX_EXP, LDBL_MIN_EXP, bytes[0] == 1 ? "true" : "false",
           binary80_layout ? "true" : "false");
    return 0;
}
'''


class Blocked(RuntimeError):
    pass


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def cache_values(path):
    values = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith(("//", "#")) and "=" in line and ":" in line.split("=", 1)[0]:
            key, value = line.split("=", 1)
            values[key.split(":", 1)[0]] = value
    return values


def relative(path):
    return Path(path).resolve().relative_to(ROOT.resolve()).as_posix()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--configuration", default="Release",
                        choices=("Debug", "Release", "RelWithDebInfo", "MinSizeRel"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    build, host = args.build_dir.resolve(), native.host_identity()
    target = native.target_id(host)
    output = (args.output or ROOT / "evidence" / ("native-" + target + "-installation.json")).resolve()
    (ROOT / "build").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="native-" + target + "-", dir=ROOT / "build"))
    logs = work / "logs"
    logs.mkdir()
    report = {
        "format": native.FORMAT, "schema": native.SCHEMA, "status": "RUNNING",
        "scope": "Native installed interpreter profile; retained execution evidence",
        "target": target, "host": host, "host_release": platform.release(),
        "workspace_at_execution": ROOT.as_posix(), "work_directory": relative(work),
        "commands": [], "suites": [], "qualification_exclusions": native.QUALIFICATION_EXCLUSIONS,
        "source_identity_unchanged": False, "test_identity_unchanged": False,
        "snapshot_identity_unchanged": False, "artifact_identity_unchanged": False,
        "installed_identity_unchanged": False, "build_identity_unchanged": False,
        "limitations": [
            "This is retained execution evidence, not remote hardware attestation.",
            "No other host, cross target, sanitizer or race result is implied.",
            "Canonical true Ldouble semantics are required; no weaker numeric alias qualifies.",
            "Any skipped applicable test remains a native qualification blocker.",
        ],
    }
    save_receipt(output, report)
    started = time.monotonic()
    environment = native.clean_loader_environment()
    cleared = [key for key in os.environ if key not in environment]
    for key in list(environment):
        if key.startswith("CMOTIVE_") or key in {
            "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS", "TSAN_OPTIONS",
        }:
            cleared.append(key)
            environment.pop(key, None)
    environment.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    report["cleared_environment_keys"] = sorted(cleared)

    def run(name, command, *, cwd=ROOT, expected=0, env=None, tool=None,
            program=None, inputs=None, timeout=600):
        command = [str(part) for part in command]
        stdout, stderr = logs / (name + ".stdout.log"), logs / (name + ".stderr.log")
        begin = time.monotonic()
        with stdout.open("wb") as out, stderr.open("wb") as err:
            try:
                completed = subprocess.run(command, cwd=cwd, env=env or environment,
                                           stdout=out, stderr=err, timeout=timeout)
                code = completed.returncode
            except subprocess.TimeoutExpired:
                err.write(b"\nNATIVE QUALIFICATION TIMEOUT\n")
                code = 124
        good = 0 < code < 124 if expected == "nonzero" else code == expected
        row = {
            "name": name, "command": command, "cwd": relative(cwd) if Path(cwd).resolve() != ROOT else ".",
            "exit": code, "status": "PASS" if good else "FAIL",
            "seconds": round(time.monotonic() - begin, 3),
            "stdout": relative(stdout), "stdout_sha256": native.sha(stdout),
            "stderr": relative(stderr), "stderr_sha256": native.sha(stderr),
            "environment": {key: value for key, value in (env or environment).items()
                            if key.startswith("CMOTIVE_") or key in {"PATH", "PYTHONUTF8"}},
            "input_files": {str(index): {"path": relative(path), "sha256": native.sha(path)}
                            for index, path in (inputs or {}).items()},
        }
        if tool:
            row["tool"] = tool
        if program:
            row["program"] = {"path": relative(program), "sha256": native.sha(program)}
        report["commands"].append(row)
        save_receipt(output, report)
        need(good, name + " failed; see " + row["stderr"])
        text = stdout.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        diagnostic = stderr.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        return row, text, diagnostic

    try:
        host_issues = native.host_errors(host)
        if host_issues:
            raise Blocked("; ".join(host_issues))
        config_path, cache_path = build / "cmotive-native-config.json", build / "CMakeCache.txt"
        if not config_path.is_file() or not cache_path.is_file() or not shutil.which("cmake") or not shutil.which("ctest"):
            raise Blocked("A configured native CMake build and actual CMake/CTest tools are required.")
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))

        def check_config(value):
            need(str(value.get("cross_compiling")).lower() in {"false", "off", "0"},
                 "Cross builds cannot establish native qualification")
            need(value.get("system") == host["system"] and
                 arch(value.get("generator_platform") or value.get("processor")) == host["architecture"] and
                 value.get("pointer_bytes") == host["pointer_bytes"],
                 "Configured CMake target differs from the executing native host")

        check_config(config)
        cache = cache_values(cache_path)
        experimental_errors = native.experimental_binary80_configuration_errors(
            json.loads(config_path.read_text(encoding="utf-8-sig")), cache)
        if experimental_errors:
            raise Blocked("; ".join(experimental_errors))
        lzma_errors = native.native_lzma_configuration_errors(
            json.loads(config_path.read_text(encoding="utf-8-sig")), cache)
        if lzma_errors:
            raise Blocked("; ".join(lzma_errors) +
                          ". Configure a real liblzma SDK with CMOTIVE_ALLOW_LZMA_ABI_SHIM=OFF.")
        need(Path(cache.get("CMAKE_HOME_DIRECTORY", "")).resolve() == ROOT,
             "The supplied native build belongs to a different source checkout")
        try:
            from .release_gate import source_fingerprint, test_fingerprint
        except ImportError:
            from release_gate import source_fingerprint, test_fingerprint
        before_source, before_tests = source_fingerprint(), test_fingerprint()
        report.update(source_fingerprint=before_source, test_fingerprint=before_tests)
        external_sources = None
        if (ROOT / "3rd_party/lock.json").is_file():
            if host["system"] != "Linux":
                raise Blocked("The locked private networking SDK currently requires native Linux loader qualification.")
            external_sources = native.dependency_sources(ROOT)
            before_sdk = network_build.sdk_manifest(ROOT)
            before_peers = native.test_peer_manifest(ROOT)
            need(before_sdk and before_peers, "The complete source-built SDK and pinned loopback peers are required")
            report["external_sdk_identity_unchanged"] = False
        snapshot = work / "project"
        snapshot.mkdir()
        inputs = {}
        for path in native.input_files(ROOT):
            name = path.relative_to(ROOT).as_posix()
            destination = snapshot / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            inputs[name] = native.sha(destination)
        need(all((ROOT / name).is_file() and native.sha(ROOT / name) == value for name, value in inputs.items()),
             "Source/test inputs changed while the native snapshot was created")
        need(all((snapshot / filename).is_file() for filename, _ in native.SUITES.values()),
             "Required native suite source files have not all been implemented")
        report["snapshot"] = {"directory": relative(snapshot), "input_sha256": inputs,
                              "exclusions": list(native.SNAPSHOT_EXCLUSIONS)}
        if external_sources is not None:
            staged_sdk = network_build.stage_sdk(ROOT, snapshot, test_tools=True)
            need(staged_sdk == before_sdk, "Private SDK changed while the native snapshot was created")
            peers = native.test_peer_manifest(snapshot)
            need(peers == before_peers, "Loopback test peers changed while the native snapshot was created")
            report["external_sdk"] = {
                "directory": relative(snapshot), "files_sha256": staged_sdk,
                "sources": external_sources, "test_peer_directory": relative(snapshot / "3rd_party/test-tools"),
                "test_peer_sha256": peers,
            }
        for directory in ("bin", "lib", "libexec", "evidence", "native-fixtures"):
            (snapshot / directory).mkdir(exist_ok=True)
        tools_dir = work / "host-tools"
        tools_dir.mkdir()
        tools = {}
        for name, path in (("cmake", shutil.which("cmake")), ("ctest", shutil.which("ctest")), ("python", sys.executable)):
            path = Path(path).resolve(strict=True)
            retained = tools_dir / (name + path.suffix)
            shutil.copy2(path, retained)
            tools[name] = {"path": relative(retained), "sha256": native.sha(retained), "invocation": str(path)}
        report["tools"] = tools
        for name in tools:
            run(name + "-version", [tools[name]["invocation"], "--version"], tool=name)
        cmake, ctest = tools["cmake"]["invocation"], tools["ctest"]["invocation"]
        configure = [cmake, "-S", ROOT, "-B", build,
                     "-DCMOTIVE_ENABLE_TESTS=ON", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
                     "-DCMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE=OFF"]
        if external_sources is not None:
            configure += ["-DCMOTIVE_ENABLE_NETWORK=ON", "-DCMOTIVE_NETWORK_PREFIX=" + str(network_build.sdk(ROOT))]
        run("native-configure", configure, tool="cmake")
        check_config(json.loads(config_path.read_text(encoding="utf-8-sig")))
        cache = cache_values(cache_path)
        experimental_errors = native.experimental_binary80_configuration_errors(
            json.loads(config_path.read_text(encoding="utf-8-sig")), cache)
        if experimental_errors:
            raise Blocked("; ".join(experimental_errors))
        lzma_errors = native.native_lzma_configuration_errors(
            json.loads(config_path.read_text(encoding="utf-8-sig")), cache)
        if lzma_errors:
            raise Blocked("; ".join(lzma_errors) +
                          ". Configure a real liblzma SDK with CMOTIVE_ALLOW_LZMA_ABI_SHIM=OFF.")
        sdk = Path(cache["PARROT_SOURCE_DIR"]).resolve(strict=True)
        patches = json.loads((snapshot / "vendor/parrot-runtime-patches.json").read_text())
        sdk_proof = work / "sdk-proof"
        sdk_proof.mkdir()
        targets = {row["path"]: row["patched_sha256"] for patch in patches["patches"] for row in patch["files"]}
        for name, expected in targets.items():
            need((sdk / name).is_file() and native.sha(sdk / name) == expected, "Native SDK lacks pinned patch target: " + name)
        for name in sorted(set(targets) | {"include/parrot/config.h"}):
            destination = sdk_proof / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sdk / name, destination)
        report["sdk"] = {"directory": relative(sdk_proof), "files_sha256": native.tree_manifest(sdk_proof),
                         "patch_manifest_sha256": native.sha(snapshot / "vendor/parrot-runtime-patches.json")}
        run("native-build", [cmake, "--build", build, "--config", args.configuration, "--parallel", "4"], tool="cmake")
        proof = work / "build-proof"
        proof.mkdir()
        result_xml = proof / "ctest-results.xml"
        run("native-ctest", [ctest, "--test-dir", build, "-C", args.configuration,
                            "--output-on-failure", "--no-tests=error", "--output-junit", result_xml],
            tool="ctest", timeout=2400)
        problems = native.ctest_errors(result_xml)
        if problems:
            raise Blocked("; ".join(problems))
        for path in (config_path, cache_path, build / "native-fixtures.json"):
            if not path.is_file():
                raise Blocked("Native CMake must generate its actual fixture manifest: " + str(path))
            shutil.copy2(path, proof / path.name)
        compile_commands = build / "compile_commands.json"
        if compile_commands.is_file():
            shutil.copy2(compile_commands, proof / compile_commands.name)
        report["build"] = {"directory": relative(proof), "files_sha256": native.tree_manifest(proof),
                           "configuration": args.configuration, "input_build_directory": str(build)}

        probe_source_dir, probe_build = work / "host-probe-source", work / "host-probe-build"
        probe_source_dir.mkdir()
        source = probe_source_dir / "host_probe.c"
        source.write_text(HOST_PROBE, encoding="utf-8")
        probe_output = probe_build / "bin"
        quote = lambda path: json.dumps(Path(path).as_posix(), ensure_ascii=False)
        cmake_text = ["cmake_minimum_required(VERSION 3.21)", "project(CMotiveNativeHostProof LANGUAGES C)",
                      "set(CMAKE_C_STANDARD 11)", "set(CMAKE_C_STANDARD_REQUIRED ON)",
                      "set(CMAKE_RUNTIME_OUTPUT_DIRECTORY " + quote(probe_output) + ")"]
        for mode in ("DEBUG", "RELEASE", "RELWITHDEBINFO", "MINSIZEREL"):
            cmake_text.append("set(CMAKE_RUNTIME_OUTPUT_DIRECTORY_" + mode + " " + quote(probe_output) + ")")
        cmake_text += ["add_executable(native_host_probe host_probe.c)",
                      "target_include_directories(native_host_probe PRIVATE " + quote(sdk / "include") + ")"]
        (probe_source_dir / "CMakeLists.txt").write_text("\n".join(cmake_text) + "\n", encoding="utf-8")
        probe_configure = [cmake, "-S", probe_source_dir, "-B", probe_build,
                           "-G", cache["CMAKE_GENERATOR"], "-DCMAKE_C_COMPILER=" + cache["CMAKE_C_COMPILER"]]
        if cache.get("CMAKE_GENERATOR_PLATFORM"):
            probe_configure += ["-A", cache["CMAKE_GENERATOR_PLATFORM"]]
        if cache.get("CMAKE_GENERATOR_TOOLSET"):
            probe_configure += ["-T", cache["CMAKE_GENERATOR_TOOLSET"]]
        run("host-probe-configure", probe_configure, tool="cmake")
        run("host-probe-build", [cmake, "--build", probe_build, "--config", args.configuration], tool="cmake")
        suffix = ".exe" if host["system"] == "Windows" else ""
        probe = probe_output / ("native_host_probe" + suffix)
        _, probe_text, probe_error = run("host-probe-run", [probe], program=probe)
        identity = json.loads(probe_text)
        need(not probe_error and all(identity.get(key) == host[key] for key in ("system", "architecture", "pointer_bytes")),
             "Compiled native host probe identifies another host")
        report["host_probe"] = {"binary": relative(probe), "binary_sha256": native.sha(probe),
                               "source": relative(source), "source_sha256": native.sha(source), "identity": identity}
        if not native.numeric_profile_supported(identity):
            raise Blocked("Canonical Ldouble requires true little-endian x87 binary80 in 12- or 16-byte native storage with the checked wire layout; this native host/compiler does not provide that profile.")

        install, relocated = work / "installation", work / "relocated installation café 漢字"
        elsewhere = work / "different working directory"
        elsewhere.mkdir()
        run("native-install", [cmake, "--install", build, "--config", args.configuration, "--prefix", install], tool="cmake")
        initial_files = native.tree_manifest(install)
        shutil.copytree(install, relocated)
        need(native.tree_manifest(relocated) == initial_files, "Relocated native installation differs")
        report["installations"] = {
            "initial": {"directory": relative(install), "files_sha256": initial_files},
            "relocated": {"directory": relative(relocated), "files_sha256": native.tree_manifest(relocated)},
        }
        if external_sources is not None:
            report["runtime_resolution"] = {}
            for name, directory in (("initial", install), ("relocated", relocated)):
                retained_sources = native.dependency_sources(directory)
                need(native.dependency_identity(retained_sources) == native.dependency_identity(external_sources),
                     "Installed private dependency sources/notices differ from the pinned build inputs")
                native.private_runtime_inventory(directory, retained_sources)
                report["runtime_resolution"][name] = native.audit_linux_runtime(
                    directory, [directory / "bin" / (filename + suffix) for filename in ("CMotiveBCC", "CMotive")])
            need(report["runtime_resolution"]["initial"] == report["runtime_resolution"]["relocated"],
                 "Private runtime resolution changed after relocation")
        isolated = dict(environment, PATH="")
        for name, directory in (("installed", install), ("relocated", relocated)):
            for role, filename in (("vm", "CMotive"), ("compiler", "CMotiveBCC")):
                program = directory / "bin" / (filename + suffix)
                _, text, diagnostic = run(name + "-" + role + "-version", [program, "--version"],
                                           cwd=elsewhere, program=program, env=isolated)
                need("CMotive" in text and "Parrot" in text and not diagnostic,
                     "Installed native command did not execute its bytecode frontend")
        vm, bcc = relocated / "bin" / ("CMotive" + suffix), relocated / "bin" / ("CMotiveBCC" + suffix)
        if external_sources is not None:
            private_source, private_archive = elsewhere / "private-runtime.CMOT", elsewhere / "private-runtime.exz"
            private_source.write_text(native.private_runtime_probe(external_sources["libraries"]), encoding="utf-8")
            run("private-runtime-compile", [bcc, private_source, "-o", private_archive],
                cwd=elsewhere, env=isolated, program=bcc, inputs={1: private_source})
            _, text, diagnostic = run("private-runtime-run", [vm, private_archive],
                                      cwd=elsewhere, env=isolated, program=vm, inputs={1: private_archive})
            need(not diagnostic, "Relocated interpreted private-runtime probe produced diagnostics")
            native.verify_private_runtime_output(text, external_sources)
        body = "#####CMotive\nI32 main () { Println(42); Return 7; }\n#####CMotive-End\n"
        for number, extension in enumerate(("CMOT", "CMTV", "HMOT", "HMTV", "cmot", "cmtv", "hmot", "hmtv")):
            archive = elsewhere / ("program-" + str(number) + ".exz")
            source_path = elsewhere / ("program-" + str(number) + "." + extension)
            source_path.write_text(body, encoding="utf-8")
            run("source-" + str(number) + "-build", [bcc, source_path, "-o", archive],
                cwd=elsewhere, env=isolated, program=bcc, inputs={1: source_path})
            need(native.exz_identity(archive)["kind"] == "executable", "Native compiler did not produce executable EXZ")
            _, text, diagnostic = run("source-" + str(number) + "-run", [vm, archive],
                                      cwd=elsewhere, env=isolated, program=vm, expected=7)
            need(text == "42\n" and not diagnostic, "Interpreted native output differs")
        for name, broken in (("boundary-start", body.replace("#####CMotive\n", "")),
                              ("boundary-end", body.replace("#####CMotive-End", "#####cmotive-End"))):
            source_path = elsewhere / (name + ".CMOT")
            source_path.write_text(broken, encoding="utf-8")
            before = archive.read_bytes()
            _, _, diagnostic = run(name, [bcc, source_path, "--link", elsewhere / "absent.exz", "-o", archive],
                                    cwd=elsewhere, env=isolated, program=bcc, expected="nonzero", inputs={1: source_path})
            need("boundary" in diagnostic.lower() and archive.read_bytes() == before,
                 "Native marker rejection changed output or accessed later work")
        library_source, library = elsewhere / "helper.HMTV", elsewhere / "helper.exz"
        library_source.write_text("#####CMotive\nI32 answer () { Return 42; }\n#####CMotive-End\n", encoding="utf-8")
        run("library-compile", [bcc, library_source, "--library", "-o", library],
            cwd=elsewhere, env=isolated, program=bcc, inputs={1: library_source})
        need(native.exz_identity(library)["kind"] == "library", "Native library has an executable entry point")
        _, text, diagnostic = run("library-refuse", [vm, library], cwd=elsewhere, env=isolated,
                                  program=vm, expected="nonzero")
        need(not text and "warning" in diagnostic.lower(), "Native runtime did not warn and refuse a library")
        source_path = elsewhere / "linked.CMOT"
        archive = elsewhere / "linked.exz"
        source_path.write_text("#####CMotive\nI32 main () { Println(answer()); Return 7; }\n#####CMotive-End\n", encoding="utf-8")
        run("linked-compile", [bcc, source_path, "--link", library, "-o", archive],
            cwd=elsewhere, env=isolated, program=bcc, inputs={1: source_path})
        _, text, diagnostic = run("linked-run", [vm, archive], cwd=elsewhere, env=isolated, program=vm, expected=7)
        need(text == "42\n" and not diagnostic, "Native linked output differs")
        _, inspected, _ = run("inspect", [vm, "--inspect", archive], cwd=elsewhere, env=isolated, program=vm)
        need(json.loads(inspected)["kind"] == "executable", "Native inspect metadata differs")
        run("verify", [vm, "--verify", archive], cwd=elsewhere, env=isolated, program=vm)
        _, text, diagnostic = run("direct-image", [vm, relocated / "libexec/CMotive.exz", "--", archive],
                                  cwd=elsewhere, env=isolated, program=vm, expected=7)
        need(text == "42\n" and not diagnostic, "Direct native command image output differs")
        image, absent_output = relocated / "libexec/CMotiveBCC.exz", elsewhere / "must-not-exist.exz"
        original = image.read_bytes()
        try:
            image.unlink()
            for name, arguments in (("missing-image-version", ["--version"]),
                                    ("missing-image-compile", [source_path, "-o", absent_output])):
                _, text, _ = run(name, [bcc, *arguments], cwd=elsewhere, env=isolated,
                                  program=bcc, expected="nonzero")
                need(not text and not absent_output.exists(), "Missing image fell back to a native command parser")
            damaged = bytearray(original)
            damaged[-1] = 1
            image.write_bytes(damaged)
            _, text, _ = run("damaged-image", [bcc, source_path, "-o", absent_output],
                              cwd=elsewhere, env=isolated, program=bcc, expected="nonzero")
            need(not text and not absent_output.exists(), "Damaged image executed a request")
        finally:
            image.write_bytes(original)

        for directory in ("bin", "lib", "libexec"):
            if (install / directory).is_dir():
                shutil.copytree(install / directory, snapshot / directory, dirs_exist_ok=True)
        build_products = work / "build-products"
        build_products.mkdir()
        origins, artifacts = {}, {}

        def artifact(role, destination, origin):
            need(destination.is_file() and origin.is_file() and native.sha(destination) == native.sha(origin),
                 "Native artifact differs from origin: " + role)
            artifacts[role] = {"path": destination.relative_to(snapshot).as_posix(), "sha256": native.sha(destination)}
            origins[role] = {"path": relative(origin), "sha256": native.sha(origin)}

        for role, filename in (("compiler", "CMotiveBCC"), ("vm", "CMotive")):
            artifact(role, snapshot / "bin" / (filename + suffix), install / "bin" / (filename + suffix))
        for role, filename in (("compiler_image", "CMotiveBCC.exz"), ("vm_image", "CMotive.exz")):
            artifact(role, snapshot / "libexec" / filename, install / "libexec" / filename)
        candidates = [path for path in native.runtime_libraries(install) if "parrot" in path.name.lower()]
        need(len(candidates) == 1, "Native installation must identify one actual Parrot runtime file")
        runtime = candidates[0]
        artifact("parrot_runtime", snapshot / runtime.relative_to(install), runtime)
        dependency_number = 0
        for path in native.runtime_libraries(install):
            if path != runtime:
                artifact("runtime_dependency_" + str(dependency_number), snapshot / path.relative_to(install), path)
                dependency_number += 1
        builder = build / "bin" / ("build-tool-images" + suffix)
        retained_builder = build_products / builder.name
        shutil.copy2(builder, retained_builder)
        shutil.copy2(builder, snapshot / "bin" / builder.name)
        artifact("image_builder", snapshot / "bin" / builder.name, retained_builder)
        fixture_file = build / "native-fixtures.json"
        if not fixture_file.is_file():
            raise Blocked("Native CMake must produce actual EXZ/preprocessor fixtures and native-fixtures.json")
        fixture_names = json.loads(fixture_file.read_text(encoding="utf-8-sig"))
        for role in ("fixture_preprocessor", "fixture_exz"):
            path = Path(fixture_names[role])
            if not path.is_absolute():
                path = build / path
            path = path.resolve(strict=True)
            retained = build_products / path.name
            shutil.copy2(path, retained)
            shutil.copy2(path, snapshot / "native-fixtures" / path.name)
            artifact(role, snapshot / "native-fixtures" / path.name, retained)
        native_builder = snapshot / artifacts["image_builder"]["path"]
        report["image_rebuilds"] = []
        for label in ("first", "second"):
            directory = work / ("rebuilt-command-images-" + label)
            directory.mkdir()
            run("image-rebuild-" + label, [native_builder, directory], program=native_builder)
            for filename in ("CMotive.exz", "CMotiveBCC.exz"):
                need((directory / filename).read_bytes() == (install / "libexec" / filename).read_bytes(),
                     "Native command images did not rebuild reproducibly")
            report["image_rebuilds"].append({"directory": relative(directory), "files_sha256": native.tree_manifest(directory)})
        for role, module in (("stdlib_core", "CMotiveAndObjective"), ("stdlib_sys", "Sys"), ("stdlib_stl", "SysSTL")):
            installed = install / "share/cmotive/stdlib" / (module + ".exz")
            compiler = snapshot / artifacts["compiler"]["path"]
            destination, source_path = snapshot / "stdlib" / (module + ".exz"), snapshot / "stdlib" / (module + ".CMOT")
            run("stdlib-" + module, [compiler, source_path, "-I", snapshot / "stdlib/include",
                                     "--library", "--module", module, "-o", destination],
                program=compiler, inputs={1: source_path})
            need(destination.read_bytes() == installed.read_bytes(),
                 "Native installed standard library differs from a fresh native compilation: " + module)
            artifact(role, destination, installed)
        manifest_path = snapshot / "native-artifacts.json"
        save_receipt(manifest_path, {"format": 1, "scope": "native-test-artifacts", "host": host, "artifacts": artifacts})
        native.load_artifact_manifest(snapshot, manifest_path, require_host=True)
        report["native_artifacts"] = {"path": relative(manifest_path), "sha256": native.sha(manifest_path)}
        report["artifact_origins"] = origins
        report["scenarios"] = {"directory": relative(elsewhere), "files_sha256": native.tree_manifest(elsewhere)}
        suite_env = dict(environment, CMOTIVE_NATIVE_ARTIFACT_MANIFEST=str(manifest_path))
        compiler, runtime = snapshot / artifacts["compiler"]["path"], snapshot / artifacts["vm"]["path"]
        for name in ("CMOTIVE_BCC", "CMOTIVE_TEST_BCC", "CMOTIVE_TEST_COMPILER"):
            suite_env[name] = str(compiler)
        for name in ("CMOTIVE_VM", "CMOTIVE_TEST_VM"):
            suite_env[name] = str(runtime)
        for name, (script, structured_result) in native.SUITES.items():
            command = [tools["python"]["invocation"], script]
            if name in native.SUITE_SELECTORS:
                command += list(native.SUITE_SELECTORS[name])
            elif name in {"numeric-edges", "original-language-replay", "original-semantic-probes"}:
                command += ["--compiler", compiler, "--vm", runtime]
            elif name == "original-examples-inventory":
                command += ["--compiler", compiler]
            row, text, diagnostic = run("suite-" + name, command, cwd=snapshot, env=suite_env,
                                        tool="python", inputs={1: snapshot / script}, timeout=2400)
            result = {"name": name, "status": "PASS", "script": script,
                      "script_sha256": native.sha(snapshot / script), "command_name": row["name"]}
            count = native.suite_test_count(name, snapshot / script)
            if count:
                result["unittest"] = native.unittest_result(text + diagnostic)
                need(result["unittest"]["tests"] == count, "Native suite did not execute every declared test: " + name)
            elif structured_result is None:
                raise Blocked("Native suite has no explicit completed-test oracle: " + name)
            if structured_result:
                path = snapshot / "evidence" / structured_result
                result["result"] = {"path": relative(path), "sha256": native.sha(path)}
            report["suites"].append(result)
            save_receipt(output, report)
        report["source_identity_unchanged"] = before_source == source_fingerprint()
        report["test_identity_unchanged"] = before_tests == test_fingerprint()
        report["snapshot_identity_unchanged"] = all(native.sha(snapshot / name) == value for name, value in inputs.items())
        report["artifact_identity_unchanged"] = (
            native.sha(manifest_path) == report["native_artifacts"]["sha256"] and
            all(native.sha(snapshot / row["path"]) == row["sha256"] for row in artifacts.values()))
        report["installed_identity_unchanged"] = native.tree_manifest(install) == initial_files == native.tree_manifest(relocated)
        report["build_identity_unchanged"] = (
            native.tree_manifest(proof) == report["build"]["files_sha256"] and
            native.tree_manifest(sdk_proof) == report["sdk"]["files_sha256"])
        if external_sources is not None:
            report["external_sdk_identity_unchanged"] = (
                network_build.sdk_manifest(ROOT) == before_sdk == network_build.sdk_manifest(snapshot) and
                native.test_peer_manifest(ROOT) == before_peers == native.test_peer_manifest(snapshot))
        report["status"] = "PASS"
        report["validation_errors"] = native.native_receipt_errors(report, ROOT, before_source, before_tests, target)
        need(not report["validation_errors"], "; ".join(report["validation_errors"]))
    except Blocked as error:
        report["status"], report["error"] = "BLOCKED", str(error)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        report["status"], report["error"] = "FAIL", str(error)
    finally:
        if report["status"] == "RUNNING":
            report["status"] = "FAIL"
            report["error"] = "Native qualification ended before completing all required work"
        report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        save_receipt(output, report)
    print(report["status"] + ": " + str(output), flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
