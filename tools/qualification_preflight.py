#!/usr/bin/env python3
"""Record native tool availability and independent LeakSanitizer oracles.

This preflight never builds or qualifies CMotive/Parrot, installs tools, changes
host restrictions, or turns a blocked detector into a pass. Exit codes: 0 means
the requested local capabilities are available; 2 means a capability is blocked
or absent; 1 means an unexpected probe failure. Boost Software License 1.0.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
TOOL_NAMES = (
    "cc", "gcc", "clang", "clang++", "cmake", "ctest", "ninja", "make",
    "perl", "pkg-config", "ld", "ld.lld", "llvm-symbolizer", "gdb",
    "valgrind", "cl", "clang-cl", "xcrun", "otool",
    "x86_64-w64-mingw32-gcc", "aarch64-linux-gnu-gcc",
)
SEARCH_NAMES = set(TOOL_NAMES) | {"cmake.exe", "ctest.exe", "ninja.exe", "cl.exe"}
BLOCKED_DIAGNOSTICS = (
    "Could not attach to thread", "Could not attach to main thread",
    "LeakSanitizer has encountered a fatal error",
    "LeakSanitizer does not work under ptrace",
    "Failed suspending threads",
)
PROBE_SOURCE = r"""#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static volatile unsigned int observed;
static void allocation(int leak)
{
    unsigned char *memory = (unsigned char *)malloc(123);
    if (!memory) exit(2);
    memset(memory, 0x5a, 123);
    observed = memory[0] + memory[122];
    if (!leak) free(memory);
    memory = NULL;
    (void)memory;
}
int main(int argc, char **argv)
{
    int leak;
    if (argc != 2 || (strcmp(argv[1], "clean") && strcmp(argv[1], "leak")))
        return 64;
    leak = !strcmp(argv[1], "leak");
    allocation(leak);
    if (observed != 180) return 3;
    printf("probe executed: %s, 123 bytes\n", leak ? "intentional leak" : "released");
    fflush(stdout);
    return 0;
}
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".preflight-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def label(path):
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def host_context():
    result = {}
    status = Path("/proc/self/status")
    if status.is_file():
        for line in status.read_text().splitlines():
            name, _, value = line.partition(":")
            if name in {"TracerPid", "NoNewPrivs", "Seccomp", "Seccomp_filters"}:
                result[name] = value.strip()
    scope = Path("/proc/sys/kernel/yama/ptrace_scope")
    if scope.is_file():
        result["yama_ptrace_scope"] = scope.read_text().strip()
    return result


def inventory(search_roots):
    found = {name: {"on_path": shutil.which(name), "additional_paths": []}
             for name in TOOL_NAMES}
    errors = []

    def problem(error):
        errors.append(str(error))

    for root in search_roots:
        if not root.is_dir():
            continue
        for directory, subdirectories, filenames in os.walk(root, onerror=problem):
            subdirectories[:] = [name for name in subdirectories
                                 if not name.startswith(".") and name != "__pycache__"]
            for name in SEARCH_NAMES.intersection(filenames):
                path = Path(directory) / name
                if not path.is_file() or not os.access(path, os.X_OK):
                    continue
                canonical_name = name[:-4] if name.endswith(".exe") else name
                if canonical_name in found and str(path) != found[canonical_name]["on_path"]:
                    found[canonical_name]["additional_paths"].append(str(path))
    for item in found.values():
        item["additional_paths"] = sorted(set(item["additional_paths"]))
    return {"tools": found, "searched_roots": [str(path) for path in search_roots],
            "search_errors": errors,
            "scope": "PATH plus ordinary installed files under the listed roots; no remote discovery"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path,
                        default=ROOT / "build/qualification-preflight")
    parser.add_argument("--output", type=Path,
                        default=ROOT / "evidence/qualification-preflight.json")
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--search-root", action="append", type=Path,
                        help="Additional installed-tool directory to inspect read-only")
    args = parser.parse_args()
    output = args.output.resolve()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run-", dir=args.work_dir.resolve()))
    report = {
        "format": 1, "status": "RUNNING",
        "scope": "Independent detector and installed-tool preflight; no product qualification",
        "host": {"system": platform.system(), "machine": platform.machine(),
                 "release": platform.release(), "python": platform.python_version()},
        "work_directory": label(work), "commands": [], "leak_sanitizer": {},
        "script_sha256": digest(Path(__file__)), "qualified_product_targets": [],
        "limitations": [
            "Tool discovery and independent C probes do not establish CMotive or Parrot correctness.",
            "A blocked leak checker contributes zero successful leak-detection checks.",
            "No host restriction, detector suppression, privilege, or remote resource is changed.",
            "Cross compilers and configuration files do not establish native platform qualification.",
        ],
    }
    save(output, report)  # Invalidate any previous completed receipt before work.
    started = time.monotonic()
    environment = os.environ.copy()
    cleared_environment = {
        "LD_PRELOAD", "LD_LIBRARY_PATH", "ASAN_OPTIONS", "LSAN_OPTIONS",
        "UBSAN_OPTIONS", "TSAN_OPTIONS", "DYLD_INSERT_LIBRARIES",
    }
    cleared_environment.update(name for name in environment if name.startswith("CMOTIVE_"))
    for name in cleared_environment:
        environment.pop(name, None)
    report["cleared_environment_keys"] = sorted(cleared_environment)

    def run(name, command, extra_environment=None):
        command = [str(part) for part in command]
        execution_environment = dict(environment)
        execution_environment.update(extra_environment or {})
        log = output.parent / (output.stem + "-" + work.name + "-" + name + ".log")
        began = time.monotonic()
        with log.open("wb") as stream:
            try:
                result = subprocess.run(command, cwd=work, env=execution_environment,
                                        stdout=stream, stderr=subprocess.STDOUT, timeout=30)
                code = result.returncode
            except subprocess.TimeoutExpired:
                stream.write(b"\nPREFLIGHT TIMEOUT\n")
                code = 124
        row = {"name": name, "command": command, "cwd": label(work),
               "environment_overrides": extra_environment or {},
               "exit": code, "seconds": round(time.monotonic() - began, 3),
               "log": label(log), "log_sha256": digest(log)}
        report["commands"].append(row)
        save(output, report)
        return row, log.read_text(encoding="utf-8", errors="replace")

    try:
        report["host_context"] = host_context()
        search_roots = [Path("/usr/local"), Path("/usr/lib"), Path("/opt")]
        search_roots += args.search_root or []
        report["inventory"] = inventory(search_roots)
        compiler = shutil.which(args.cc)
        if compiler is None:
            report["status"] = "BLOCKED"
            report["error"] = "The requested native C compiler is not installed: " + args.cc
            return 2
        report["compiler"] = {"path": compiler, "sha256": digest(Path(compiler))}
        version, text = run("compiler-version", [compiler, "--version"])
        if version["exit"] != 0:
            raise RuntimeError("Compiler version probe failed")
        report["compiler"]["version"] = text.splitlines()[0]
        source = work / "leak_probe.c"
        source.write_text(PROBE_SOURCE, encoding="utf-8")
        report["probe_source"] = {"path": label(source), "sha256": digest(source)}
        probe_environment = {
            "ASAN_OPTIONS": "detect_leaks=1:detect_stack_use_after_return=0",
            "LSAN_OPTIONS": "exitcode=23:verbosity=1:log_threads=1",
            "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1",
        }
        modes = (
            ("ordinary", []),
            ("standalone", ["-fsanitize=leak"]),
            ("address-undefined", ["-fsanitize=address,undefined",
                                   "-fno-sanitize-recover=all"]),
        )
        for mode, flags in modes:
            binary = work / ("leak_probe_" + mode)
            build, _ = run(mode + "-build", [compiler, "-std=c11", "-O0", "-g",
                "-Wall", "-Wextra", "-Werror", *flags, source, "-o", binary])
            if build["exit"] != 0:
                report["leak_sanitizer"][mode] = {
                    "status": "UNAVAILABLE", "reason": "Probe compilation failed",
                    "build_log": build["log"], "claimed_leak_checks": 0}
                continue
            rows = []
            for case in ("clean", "leak"):
                row, text = run(mode + "-" + case, [binary, case],
                                probe_environment if flags else None)
                rows.append((row, text))
            blocked = [[line for line in text.splitlines()
                        if any(word in line for word in BLOCKED_DIAGNOSTICS)]
                       for _, text in rows]
            observable = all("probe executed: " in text for _, text in rows)
            if not flags:
                status = "PASS" if observable and all(row["exit"] == 0 for row, _ in rows) else "FAIL"
                reason = "Uninstrumented allocation/release and leak controls executed"
            elif all(blocked) and all(row["exit"] != 0 for row, _ in rows):
                status = "BLOCKED"
                reason = "Both clean and intentional-leak probes fail detector thread suspension"
            elif observable and rows[0][0]["exit"] == 0 and rows[1][0]["exit"] == 23 and re.search(
                    r"SUMMARY: .*123 byte\(s\) leaked in 1 allocation\(s\)", rows[1][1]):
                status = "AVAILABLE"
                reason = "Clean control succeeds and the exact 123-byte leak is detected"
            else:
                status = "FAIL"
                reason = "The independent detector oracles are inconsistent or incomplete"
            report["leak_sanitizer"][mode] = {
                "status": status, "reason": reason, "binary_sha256": digest(binary),
                "checks": [row for row, _ in rows], "diagnostics": blocked,
                "claimed_leak_checks": 2 if status == "AVAILABLE" else 0,
            }
            print(mode + ": " + status + " - " + reason, flush=True)
            save(output, report)
        tools = report["inventory"]["tools"]
        cmake = all(tools[name]["on_path"] or tools[name]["additional_paths"]
                    for name in ("cmake", "ctest"))
        report["native_cmake"] = {
            "status": "DISCOVERED_NOT_EXECUTED" if cmake else "BLOCKED",
            "reason": "CMake and CTest require a separate actual native build" if cmake
                      else "CMake and/or CTest were absent from PATH and inspected installed locations",
            "qualified_targets": [],
        }
        states = [row["status"] for row in report["leak_sanitizer"].values()]
        report["status"] = "FAIL" if "FAIL" in states else (
            "AVAILABLE" if cmake and states.count("AVAILABLE") == 2 else "BLOCKED")
        report["next_steps"] = [
            "Run this same preflight on an authorized native host where both leak oracles complete.",
            "Use the existing native CMake build and installation qualification only after actual tools and SDKs are available.",
            "Keep unavailable leak and foreign-platform checks blocked in release evidence.",
        ]
        reproducer = work / "REPRODUCE.txt"
        lines = ["Run these exact retained commands from " + str(work) + "."]
        for row in report["commands"]:
            assignment = [key + "=" + value for key, value in row["environment_overrides"].items()]
            unset = [part for name in sorted(cleared_environment) for part in ("-u", name)]
            lines.append(shlex.join(["env", *unset, *assignment, *row["command"]]))
        reproducer.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
        report["reproducer"] = {"path": label(reproducer), "sha256": digest(reproducer)}
    except (OSError, RuntimeError, ValueError) as error:
        report["status"] = "FAIL"
        report["error"] = str(error)
    finally:
        report["seconds"] = round(time.monotonic() - started, 3)
        report["script_identity_unchanged"] = report["script_sha256"] == digest(Path(__file__))
        save(output, report)
    return {"AVAILABLE": 0, "BLOCKED": 2}.get(report["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
