#!/usr/bin/env python3
"""Build and execute Linux C components in ordinary and full ASan/UBSan modes.

The default instrumented VM is built offline from the original ZIP plus every
pinned patch in a fresh directory. Optional reuse requires exact patched-source
digests and recorded sanitizer build flags. LSan availability is probed with
both clean and intentionally leaking independent programs. BSL-1.0.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

from qualify_native import save_receipt
from release_gate import source_fingerprint, test_fingerprint, NATIVE_COMPONENTS, BACKEND_NATIVE_MARKERS
import network_build

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
SANITIZER_FLAGS = ["-O1", "-g", "-fno-omit-frame-pointer", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
VM_SOURCES = ["src/parrot_bridge.c", "src/platform.c", "src/host_bridge.c", "src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c", *network_build.extension_sources(ROOT)]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_patch_targets(tree, manifest):
    final = {}
    for patch in manifest["patches"]:
        for row in patch["files"]:
            final[row["path"]] = row["patched_sha256"]
    for name, expected in final.items():
        path = tree / name
        require(path.is_file() and digest(path) == expected,
                "SDK source differs from final pinned patch target: " + str(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=EVIDENCE / "native-components.json")
    parser.add_argument("--sanitizer-parrot", type=Path,
                        help="Reuse a previously fully instrumented pinned Parrot source/build tree")
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    EVIDENCE.mkdir(exist_ok=True)
    report = {"status": "RUNNING", "scope": "Linux native components; full Parrot ASan/UBSan",
              "host": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
              "commands": [], "components": [], "blocked_checks": [],
              "limitations": ["Retained-allocation counters do not replace LeakSanitizer.",
                              "This suite does not establish race freedom or native support on other hosts.",
                              "The separate broad upstream suite includes its own skips, TODOs and host blocks."]}
    save_receipt(args.output, report)
    started = time.monotonic()
    work = None

    def command(label, argv, *, env=None, cwd=ROOT, expected=0, timeout=300):
        argv = [str(value) for value in argv]
        log = EVIDENCE / ("native-components-" + label + ".log")
        begin = time.monotonic()
        with log.open("wb") as stream:
            try:
                process = subprocess.run(argv, cwd=cwd, env=env, stdout=stream,
                                         stderr=subprocess.STDOUT, timeout=timeout)
                status = process.returncode
            except subprocess.TimeoutExpired:
                stream.write(b"\nNATIVE COMPONENT TIMEOUT\n")
                status = 124
        row = {"name": label, "command": argv, "exit": status,
               "seconds": round(time.monotonic() - begin, 3),
               "log": str(log.relative_to(ROOT)), "log_sha256": digest(log)}
        report["commands"].append(row)
        if expected is not None:
            require(status == expected, label + " failed; see " + row["log"])
        return row, log.read_text(encoding="utf-8", errors="replace")

    try:
        require((platform.system(), platform.machine()) == ("Linux", "x86_64"),
                "This runner qualifies the actual Linux x86_64 host only; use native CMake qualification elsewhere.")
        for tool in (args.cc, "perl", "make", "nm"):
            require(shutil.which(tool), "missing native tool: " + tool)
        report["source_fingerprint"] = source_fingerprint()
        report["test_fingerprint"] = test_fingerprint()
        report["compiler"] = command("compiler-version", [args.cc, "--version"])[1].splitlines()[0]
        (ROOT / "build").mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="native-components-", dir=ROOT / "build"))
        report["work_directory"] = str(work.relative_to(ROOT))
        manifest = json.loads((ROOT / "vendor/parrot-runtime-patches.json").read_text())
        report["patch_manifest_sha256"] = digest(ROOT / "vendor/parrot-runtime-patches.json")
        normal_tree, normal_library = ROOT / "vendor/parrot-master", ROOT / "lib/libparrot.so.8.2.0"
        verify_patch_targets(normal_tree, manifest)
        require(normal_library.is_file(), "build the canonical native runtime first")
        require(digest(normal_tree / "blib/lib/libparrot.so.8.2.0") == digest(normal_library),
                "canonical runtime differs from its SDK build")
        report["ordinary_runtime_sha256"] = digest(normal_library)

        # Independent probes distinguish an unavailable leak checker from a pass.
        probe_source = work / "sanitizer_probe.c"
        probe_source.write_text("#include <stdlib.h>\n#include <stdio.h>\nint main(int argc,char **argv){void *p=malloc(123);(void)argv;if(!p)return 2;if(argc>1)p=NULL;else free(p);puts(\"probe executed\");return p!=NULL&&argc>1;}\n")
        probe = work / "sanitizer_probe"
        command("lsan-probe-build", [args.cc, "-std=c11", "-O0", "-g", "-fsanitize=address,undefined", probe_source, "-o", probe])
        leak_env = os.environ.copy()
        leak_env.update(ASAN_OPTIONS="detect_leaks=1:detect_stack_use_after_return=0",
                        UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1", LSAN_OPTIONS="verbosity=1:log_threads=1")
        leak_rows = []
        for name, extra in (("clean", []), ("intentional-leak", ["leak"])):
            row, output = command("lsan-" + name, [probe, *extra], env=leak_env, expected=None, timeout=30)
            leak_rows.append((row, output))
        blocked_words = ("Could not attach", "LeakSanitizer has encountered a fatal error", "does not work under ptrace", "Failed suspending threads")
        if all(any(word in output for word in blocked_words) for _, output in leak_rows):
            report["leak_sanitizer"] = {"status": "BLOCKED", "reason": "Independent clean and intentional-leak probes both fail thread suspension/ptrace permissions.", "claimed_leak_checks": 0}
            report["blocked_checks"].append("LeakSanitizer: host thread-suspension restriction")
            detect_leaks = "0"
        else:
            require(leak_rows[0][0]["exit"] == 0 and leak_rows[1][0]["exit"] != 0 and
                    "detected memory leaks" in leak_rows[1][1], "LeakSanitizer availability probe is inconclusive or broken")
            report["leak_sanitizer"] = {"status": "AVAILABLE", "reason": "Clean probe succeeds and intentional leak is detected."}
            detect_leaks = "1"
        san_env = os.environ.copy()
        san_env.pop("LSAN_OPTIONS", None)
        san_env.update(ASAN_OPTIONS="detect_leaks=" + detect_leaks + ":detect_stack_use_after_return=0",
                       UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")

        if args.sanitizer_parrot:
            san_tree = args.sanitizer_parrot.resolve(strict=True)
            verify_patch_targets(san_tree, manifest)
            makefile = (san_tree / "Makefile").read_text()
            require("-fsanitize=address,undefined" in makefile and "-fno-sanitize-recover=all" in makefile,
                    "provided SDK does not record complete ASan/UBSan build flags")
            report["instrumented_runtime_build"] = "reused exact patched SDK; sanitizer flags and dynamic symbols verified"
        else:
            archive = ROOT / "vendor" / manifest["base_archive"]
            require(digest(archive) == manifest["base_sha256"], "original source ZIP digest differs")
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(work / "instrumented")
            san_tree = work / "instrumented/parrot-master"
            command("parrot-patches", ["perl", ROOT / "tools/apply_parrot_patches.pl", san_tree])
            flags = " ".join(SANITIZER_FLAGS)
            configure = ["perl", "Configure.pl", "--nomanicheck", "--without-gmp", "--without-libffi", "--without-icu",
                         "--without-gettext", "--without-opengl", "--without-readline", "--without-pcre", "--without-zlib",
                         "--cc=" + args.cc, "--link=" + args.cc, "--ld=" + args.cc,
                         "--ccflags=" + flags, "--linkflags=" + flags, "--ldflags=" + flags,
                         "--prefix=" + str(work / "instrumented-install")]
            command("parrot-sanitizer-configure", configure, env=san_env, cwd=san_tree, timeout=300)
            command("parrot-sanitizer-build", ["make", "-j4"], env=san_env, cwd=san_tree, timeout=600)
            report["instrumented_runtime_build"] = "fresh original ZIP plus pinned patches; every runtime object built with ASan/UBSan"
        san_library = san_tree / "blib/lib/libparrot.so.8.2.0"
        require(san_library.is_file(), "instrumented Parrot library is absent")
        _, symbols = command("parrot-sanitizer-symbols", ["nm", "-D", san_library])
        require("__asan_" in symbols and "__ubsan_" in symbols, "instrumented library lacks sanitizer runtime references")
        report["instrumented_runtime_sha256"] = digest(san_library)
        report["instrumented_runtime_tree"] = str(san_tree)
        report["instrumented_sdk_config_sha256"] = digest(san_tree / "include/parrot/config.h")
        report["sanitizer_environment"] = {key: san_env[key] for key in ("ASAN_OPTIONS", "UBSAN_OPTIONS")}

        definitions = [
            ("exz", ["tests/test_exz.c", "src/exz.c"], ["-DCM_EXZ_LZMA_ABI_SHIM=1"], ["-l:liblzma.so.5"], False),
            ("platform", ["tests/test_platform.c", "src/platform.c"], [], [], False),
            ("compiler-fuzz", ["tests/test_compiler_fuzz.c", "src/compiler.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c"], [], ["-lm"], False),
            ("preprocessor", ["tests/test_preprocessor_native.c", "src/preprocess.c"], [], [], False),
            ("host-services", ["tests/test_host_services.c", "src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c", *network_build.extension_sources(ROOT)], [], ["-lm", "-pthread"], False),
            # Each contract includes its own adapter for internal fault/limit
            # assertions. Link every other registered dispatcher exactly once.
            *((name, ["tests/test_" + name + ".c", "src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c", "src/platform.c",
                       *[p for p in network_build.extension_sources(ROOT)
                         if Path(p).name != "host_" + name + ".c"]], [], ["-lm", "-pthread"], False)
              for name in ("xml", "regex", "unicode")),
            ("extended-bridge", ["tests/test_extended_bridge.c", *VM_SOURCES], [], ["-lm", "-pthread"], True),
            ("format-bridge", ["tests/test_format_bridge.c", *VM_SOURCES], [], ["-lm", "-pthread"], True),
            ("embedding", ["tests/test_parrot_bridge.c", *VM_SOURCES], [], ["-lm", "-pthread"], True),
            ("embedding-lifetime", ["tests/test_parrot_bridge_stress.c", *VM_SOURCES], [], ["-lm", "-pthread"], True),
            ("lifetime-paths", ["tests/test_parrot_lifetime_paths.c", *VM_SOURCES], [], ["-lm", "-pthread"], True),
            ("master-lifetime", ["tests/test_parrot_lifetime.c"], [], [], True),
            ("callback", ["tests/test_parrot_callback.c", "src/platform.c"], [], [], True),
            ("alarm", ["tests/test_parrot_alarm.c"], [], [], True),
            ("offsets", ["tests/test_parrot_offsets.c"], [], [], True),
            ("random", ["tests/test_parrot_random.c"], [], [], True),
        ]
        for mode, tree, library in (("ordinary", normal_tree, normal_library), ("sanitized", san_tree, san_library)):
            directory = work / mode
            directory.mkdir()
            env = os.environ.copy() if mode == "ordinary" else san_env.copy()
            env["LD_LIBRARY_PATH"] = str(library.parent)
            env.pop("LD_PRELOAD", None)
            callback_dir = directory / "callback fixtures"
            callback_dir.mkdir()
            for number in range(4):
                command(mode + "-callback-fixture-" + str(number), [tree / "parrot", "-o", callback_dir / ("callback-" + str(number) + ".pbc"),
                        ROOT / "tests/fixtures/parrot_callback" / ("callback-" + str(number) + ".pir")], env=env)
            for name, sources, extra_compile, extra_link, uses_vm in definitions:
                label = mode + "-" + name
                binary = directory / name
                compile_args = [args.cc, "-std=c11", "-Isrc", "-Wall", "-Wextra", "-Wpedantic"]
                compile_args += SANITIZER_FLAGS if mode == "sanitized" else ["-O2", "-g"]
                if mode == "sanitized" and "lifetime" in name:
                    compile_args.append("-DCM_SANITIZER_ALLOCATION_COUNTERS=1")
                if "src/host_services.c" in sources:
                    compile_args += network_build.compile_flags(ROOT)
                    extra_link = [*extra_link, *network_build.link_flags(ROOT)]
                if uses_vm:
                    compile_args += ["-I" + str(tree / "include")]
                compile_args += extra_compile + sources
                if "src/host_services.c" in sources:
                    compile_args += network_build.compile_flags(ROOT)
                    extra_link = [*extra_link, *network_build.link_flags(ROOT)]
                if uses_vm:
                    compile_args += [str(library), "-Wl,-rpath," + str(library.parent)]
                compile_args += extra_link + ["-o", str(binary)]
                result = {"name": name, "mode": mode, "status": "RUNNING", "whole_vm_instrumented": mode == "sanitized" and uses_vm}
                report["components"].append(result)
                try:
                    build_row, _ = command(label + "-build", compile_args, env=env)
                    arguments = []
                    if name in {"embedding", "embedding-lifetime", "lifetime-paths", "extended-bridge", "format-bridge"}:
                        fixtures = directory / (name + " fixtures")
                        fixtures.mkdir()
                        arguments = [fixtures]
                    elif name == "master-lifetime":
                        arguments = ["512"]
                    elif name == "callback":
                        arguments = [callback_dir]
                    run_row, output = command(label, [binary, *arguments], env=env)
                    require(output.strip(), label + " produced no observable check result")
                    if name in BACKEND_NATIVE_MARKERS:
                        completed = re.search(BACKEND_NATIVE_MARKERS[name], output, re.MULTILINE)
                        require(completed, label + " produced no final completed-check marker")
                        result["checks"] = int(completed.group(1))
                    result.update(status="PASS", build_log=build_row["log"], run_log=run_row["log"],
                                  run_log_sha256=run_row["log_sha256"], output=output,
                                  binary_sha256=digest(binary))
                    print(label + ": PASS", flush=True)
                    if name == "platform":
                        launch_row, launch_output = command(label + "-process", [sys.executable, ROOT / "tests/test_native_launch.py", "--platform-binary", binary], env=env)
                        result["process_launch"] = {"status": "PASS", "log": launch_row["log"], "log_sha256": launch_row["log_sha256"], "output": launch_output}
                except (OSError, RuntimeError) as error:
                    result.update(status="FAIL", error=str(error))
                    print(label + ": FAIL: " + str(error), flush=True)
            integer_result = {"name": "integer-opcodes", "mode": mode, "status": "RUNNING",
                              "whole_vm_instrumented": mode == "sanitized"}
            report["components"].append(integer_result)
            try:
                row, output = command(mode + "-integer-opcodes", [sys.executable, ROOT / "tests/test_parrot_integer_ops.py",
                                      "--parrot", tree / "parrot"], env=env)
                integer_result.update(status="PASS", run_log=row["log"], run_log_sha256=row["log_sha256"], output=output)
                print(mode + "-integer-opcodes: PASS", flush=True)
            except (OSError, RuntimeError) as error:
                integer_result.update(status="FAIL", error=str(error))
        report["build_identity_unchanged"] = report["source_fingerprint"] == source_fingerprint() and report["ordinary_runtime_sha256"] == digest(normal_library)
        report["test_identity_unchanged"] = report["test_fingerprint"] == test_fingerprint()
        require(report["build_identity_unchanged"] and report["test_identity_unchanged"], "source/test/runtime inputs changed during qualification")
        require(len(report["components"]) == 2 * len(NATIVE_COMPONENTS) and all(row["status"] == "PASS" for row in report["components"]), "one or more required components failed")
        require(report["instrumented_runtime_sha256"] == digest(san_library), "instrumented runtime changed during qualification")
        if detect_leaks == "1":
            report["leak_sanitizer"]["status"] = "PASS"
            report["leak_sanitizer"]["scope"] = "all sanitizer component processes in this receipt"
        report["status"] = "PASS"
    except Exception as error:
        report["status"] = "FAIL"
        report["error"] = str(error)
    finally:
        if report["status"] == "RUNNING":
            report["status"] = "FAIL"
            report["error"] = "qualification interrupted before all required results"
        report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        save_receipt(args.output, report)
    print("Native components: " + report["status"] + " (" + str(args.output) + ")", flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
