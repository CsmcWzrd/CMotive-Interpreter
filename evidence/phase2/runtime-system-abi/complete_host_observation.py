#!/usr/bin/env python3
"""Continue a retained ELF observation after unavailable package metadata.

The 75 successful shipped-object readelf commands are reused by hash; only the
missing host runtime metadata is collected. The failed first report is immutable.
No shipped executable is run and no compatibility qualification is claimed.
"""
import copy
import datetime
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
import time
import traceback

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
SPEC = importlib.util.spec_from_file_location("retained_abi_collector", OUT / "collect_abi.py")
BASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BASE)
require, sha = BASE.require, BASE.sha
REPORT_NAME = "runtime-system-abi-completed.json"


def main():
    require(not (OUT / REPORT_NAME).exists(), "Never overwrite an existing continuation")
    previous_path = OUT / "runtime-system-abi.json"
    previous_sha = sha(previous_path)
    previous = json.loads(previous_path.read_text())
    require(previous["status"] == "METADATA_INVENTORY_FAILED" and
            previous["error"] == "Metadata command failed: host-package-versions",
            "This continuation applies only to the observed host package-query failure")
    require(sha(OUT / "collect_abi.py") == previous["collector"]["sha256"], "Original helper changed")
    require(len(previous["objects"]) == previous["selection"]["unique_contents"], "Incomplete shipped metadata")
    commands_by_name = {row["name"]: row for row in previous["commands"]}
    require(len(commands_by_name) == len(previous["commands"]), "Duplicate original command names")
    for row in previous["commands"]:
        for stream in ("stdout", "stderr"):
            path = OUT / row[stream]
            require(sha(path) == row[stream + "_sha256"] and path.stat().st_size == row[stream + "_bytes"],
                    "A retained raw command output changed")
        if row["name"] == "host-package-versions":
            require(row["exit_status"] != 0, "Expected retained package-query failure")
        else:
            require(row["status"] == "COMPLETED" and row["exit_status"] == 0 and row["stderr_bytes"] == 0,
                    "Unexpected original command failure")
    for obj in previous["objects"]:
        row = commands_by_name[obj["metadata_command"]]
        require(row["input_sha256_before"] == obj["sha256"] == row["input_sha256_after"],
                "Shipped readelf command identity mismatch")
        parsed = BASE.parse_version_info((OUT / row["stdout"]).read_text())
        require(all(obj[key] == value for key, value in parsed.items()), "Retained metadata reparse mismatch")

    aliases_path = OUT / "shipped-elf-alias-map.json"
    aliases_sha = sha(aliases_path)
    aliases = json.loads(aliases_path.read_text())["files"]
    require(len(aliases) == previous["selection"]["elf_paths"], "Alias inventory incomplete")
    report = copy.deepcopy(previous)
    retained_failure = {key: report.pop(key) for key in ("error", "error_type", "traceback")}
    report.update(format=2, status="HOST_METADATA_CONTINUATION_RUNNING",
                  continuation={"path": str(Path(__file__).resolve()), "sha256": sha(__file__),
                                "controller_argv": sys.argv, "controller_cwd": str(Path.cwd()),
                                "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat()},
                  prior_observation={"path": str(previous_path), "sha256": previous_sha,
                                     "status": previous["status"], "failure": retained_failure,
                                     "elapsed_seconds": previous["elapsed_seconds"],
                                     "commands_reused_without_reexecution": len(previous["commands"]),
                                     "raw_command_outputs_hash_verified": len(previous["commands"]) * 2,
                                     "shipped_metadata_records_reparsed": len(previous["objects"])},
                  package_metadata={"available": False, "command": "host-package-versions",
                                    "limitation": "dpkg-query reported no matching packages. Package-manager version metadata is unavailable; observed compiler banners, libc configuration, runtime paths and ELF definitions are retained instead. The failed command was not retried."})
    started = time.monotonic()
    BASE.save(REPORT_NAME, report)

    def run(label, argv, input_path=None):
        argv = list(map(str, argv))
        stdout, stderr = [OUT / "logs" / (label + "." + stream) for stream in ("stdout", "stderr")]
        row = {"name": label, "argv": argv, "cwd": str(ROOT), "environment": BASE.ENV,
               "timeout_seconds": 15, "status": "RUNNING", "tool_sha256": sha(Path(argv[0]).resolve()),
               "stdout": str(stdout.relative_to(OUT)), "stderr": str(stderr.relative_to(OUT)),
               "observation": "host-metadata-continuation"}
        if input_path is not None:
            row.update(input_path=str(input_path), input_sha256_before=sha(input_path))
        report["commands"].append(row)
        BASE.save(REPORT_NAME, report)
        begin = time.monotonic()
        try:
            with stdout.open("xb") as out, stderr.open("xb") as err:
                result = subprocess.run(argv, cwd=ROOT, env=BASE.ENV, stdout=out, stderr=err, timeout=15)
            row.update(exit_status=result.returncode, status="COMPLETED" if result.returncode == 0 else "FAILED")
        except BaseException as error:
            row.update(status="FAILED", error_type=type(error).__name__, error=str(error))
            raise
        finally:
            row.update(elapsed_seconds=time.monotonic() - begin,
                       stdout_sha256=sha(stdout), stderr_sha256=sha(stderr),
                       stdout_bytes=stdout.stat().st_size, stderr_bytes=stderr.stat().st_size)
            if input_path is not None:
                row["input_sha256_after"] = sha(input_path)
            BASE.save(REPORT_NAME, report)
        require(result.returncode == 0 and not stderr.read_bytes(), "Continuation metadata command failed: " + label)
        if input_path is not None:
            require(row["input_sha256_before"] == row["input_sha256_after"], "Inspected host runtime changed")
        require(sha(Path(argv[0]).resolve()) == row["tool_sha256"], "Metadata tool changed")
        return stdout.read_text()

    try:
        readelf = Path(previous["readelf"]["path"])
        require(sha(readelf) == previous["readelf"]["sha256"], "readelf changed since initial observation")
        cc = Path(commands_by_name["host-cc-version"]["argv"][0])
        cxx = Path(commands_by_name["host-cxx-version"]["argv"][0])
        for name, tool in (("host-cc-version", cc), ("host-cxx-version", cxx)):
            require(sha(tool) == commands_by_name[name]["tool_sha256"], "Compiler changed")
        retained_stdout = lambda name: (OUT / commands_by_name[name]["stdout"]).read_text().strip()
        host = {"system": platform.system(), "machine": platform.machine(), "release": platform.release(),
                "compiler_paths": {"c": str(cc), "cxx": str(cxx)},
                "cc_version": retained_stdout("host-cc-version"),
                "cxx_version": retained_stdout("host-cxx-version"),
                "gnu_libc_version": retained_stdout("host-libc-version"),
                "package_manager_versions_available": False}
        stdcxx = Path(run("continuation-cxx-runtime-path", [cxx, "-print-file-name=libstdc++.so.6"]).strip())
        gcc = Path(run("continuation-gcc-runtime-path", [cc, "-print-file-name=libgcc_s.so.1"]).strip())
        for name, requested in (("libc.so.6", Path("/usr/lib/x86_64-linux-gnu/libc.so.6")),
                                ("libstdc++.so.6", stdcxx), ("libgcc_s.so.1", gcc)):
            require(requested.is_absolute(), "Compiler did not resolve the named runtime")
            resolved = requested.resolve(strict=True)
            label = "continuation-host-runtime-" + name.replace(".", "-").replace("+", "x")
            text = run(label, [readelf, "--wide", "--version-info", "--dynamic", resolved], resolved)
            report["host_runtimes"][name] = {"requested_path": str(requested), "resolved_path": str(resolved),
                                             "sha256": sha(resolved), "bytes": resolved.stat().st_size,
                                             "metadata_command": label, **BASE.parse_version_info(text)}
        os_release = Path("/etc/os-release").resolve(strict=True)
        shutil.copy2(os_release, OUT / "host-os-release.txt")
        require(sha(os_release) == sha(OUT / "host-os-release.txt"), "Host OS metadata changed during copy")
        host["os_release"] = {"source_path": str(os_release), "retained_path": "host-os-release.txt",
                              "sha256": sha(OUT / "host-os-release.txt")}
        report["host"] = host
        report["objects_requiring_compiler_runtimes"] = [
            {"id": obj["id"], "aliases": obj["aliases"],
             "needed": [name for name in obj["needed_libraries"] if name in ("libstdc++.so.6", "libgcc_s.so.1")],
             "version_requirements": [row for row in obj["requirements"] if row["library"] in ("libstdc++.so.6", "libgcc_s.so.1")]}
            for obj in report["objects"] if any(name in obj["needed_libraries"] for name in ("libstdc++.so.6", "libgcc_s.so.1"))]
        closed = []
        for row in aliases:
            path = ROOT / row["path"]
            digest = sha(path)
            require(digest == row["observed_sha256"] == row["archive_sha256"] and
                    path.stat().st_size == row["bytes"] and stat.S_IMODE(path.stat().st_mode) == row["mode"],
                    "An inspected canonical file changed")
            closed.append({"path": row["path"], "sha256": digest, "bytes": path.stat().st_size,
                           "mode": stat.S_IMODE(path.stat().st_mode), "metadata_object_id": row["metadata_object_id"]})
        BASE.save("shipped-elf-identity-closure.json", {"format": 1, "files": closed,
                  "archive": previous["archive"], "no_subject_execution": True})
        report["identity_closure"] = {"path": "shipped-elf-identity-closure.json",
                                       "sha256": sha(OUT / "shipped-elf-identity-closure.json"), "files": len(closed)}
        require(sha(previous_path) == previous_sha and sha(aliases_path) == aliases_sha,
                "Prior observation or alias map changed")
        require(sha(readelf) == previous["readelf"]["sha256"] and
                sha(OUT / "collect_abi.py") == previous["collector"]["sha256"] and
                sha(__file__) == report["continuation"]["sha256"], "Inspection helper changed")
        report.update(status="METADATA_INVENTORY_COMPLETE_PACKAGE_METADATA_UNAVAILABLE_NO_COMPATIBILITY_QUALIFICATION",
                      object_identities_unchanged=True, previous_observation_unchanged=True,
                      no_shipped_elf_executed=True,
                      interpretation="Numeric version-need maxima are observed ABI lower bounds for the exact saved runtime files. They are not minimum compiler versions, arbitrary distribution compatibility guarantees or replacements for loader/runtime qualification. Exported host symbol maxima describe only the measured host runtime files. The unavailable dpkg package metadata remains recorded as a limitation.")
    except BaseException as error:
        report.update(status="HOST_METADATA_CONTINUATION_FAILED", error_type=type(error).__name__,
                      error=str(error), traceback=traceback.format_exc())
        print(report["traceback"], file=sys.stderr, flush=True)
    finally:
        report["continuation_elapsed_seconds"] = time.monotonic() - started
        BASE.save(REPORT_NAME, report)
    print(json.dumps({"status": report["status"], "selection": report["selection"],
                      "maximum_required_versions": report["maximum_required_versions"],
                      "host_runtimes": {name: {"resolved_path": row["resolved_path"],
                                                "maximum_defined_versions": row["maximum_defined_versions"]}
                                        for name, row in report["host_runtimes"].items()},
                      "continuation_elapsed_seconds": report["continuation_elapsed_seconds"]}, indent=2))
    return 0 if report["status"].startswith("METADATA_INVENTORY_COMPLETE_") else 1


if __name__ == "__main__":
    raise SystemExit(main())
