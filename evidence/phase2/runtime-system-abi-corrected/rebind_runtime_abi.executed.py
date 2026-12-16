#!/usr/bin/env python3
"""Bind ELF version metadata to the corrected, validated development archive.

Core and changed shipped ELF contents receive fresh readelf inspection. Only
byte-identical private-provider/Apache contents reuse pinned prior raw metadata.
No shipped object is executed by this collector and no compatibility gate passes.
"""
import argparse
import copy
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import struct
import subprocess
import sys
import time
import traceback

sys.dont_write_bytecode = True
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}
PREFIXES = ("bin/", "lib/", "3rd_party/install/", "3rd_party/apache/install/")
REUSABLE_PREFIXES = ("3rd_party/install/", "3rd_party/apache/install/", "apache/")


def need(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--prior", type=Path, required=True)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root, validation_path, prior_path, out = (path.resolve() for path in
                                             (args.root, args.validation, args.prior, args.output))
    need(not out.exists(), "Preserve prior ABI observations; select a new directory")
    out.mkdir(parents=True)
    (out / "logs").mkdir()
    prior_dir = prior_path.parent
    parser_path = prior_dir / "collect_abi.py"
    need(sha(parser_path) == "8e609041d0f9ff05e5afc9727a4651360e3d2b51679c37149d8d3e08b886c8fc",
         "Reviewed version-needs parser changed")
    spec = importlib.util.spec_from_file_location("retained_version_parser", parser_path)
    parser_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parser_module)
    shutil.copy2(parser_path, out / "version_parser.executed.py")
    shutil.copy2(__file__, out / "rebind_runtime_abi.executed.py")
    report = {"format": 1, "status": "RUNNING", "scope": "Corrected runtime ELF symbol-version inventory",
              "qualification_credit": False, "production_ready": False,
              "arbitrary_distro_compatibility_proven": False, "no_shipped_elf_execution": True,
              "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "controller_argv": sys.argv, "controller_cwd": str(Path.cwd()),
              "collector_sha256": sha(__file__), "parser_sha256": sha(parser_path),
              "commands": [], "objects": [], "host_runtimes": {}}

    def save():
        path = out / "runtime-system-abi.json"
        stage = path.with_suffix(".stage")
        stage.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        stage.replace(path)

    def run(label, argv, input_path=None):
        argv = list(map(str, argv))
        stdout, stderr = [out / "logs" / (label + "." + stream) for stream in ("stdout", "stderr")]
        row = {"name": label, "argv": argv, "cwd": str(root), "environment": ENV, "timeout_seconds": 15,
               "tool_sha256": sha(Path(argv[0]).resolve()), "status": "RUNNING",
               "stdout": str(stdout.relative_to(out)), "stderr": str(stderr.relative_to(out))}
        if input_path is not None:
            row.update(input_path=str(input_path), input_sha256_before=sha(input_path))
        report["commands"].append(row)
        save()
        begin = time.monotonic()
        try:
            with stdout.open("xb") as capture, stderr.open("xb") as errors:
                result = subprocess.run(argv, cwd=root, env=ENV, stdout=capture, stderr=errors, timeout=15)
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
            save()
        need(result.returncode == 0 and not stderr.read_bytes(), "read-only metadata command failed: " + label)
        if input_path is not None:
            need(row["input_sha256_before"] == row["input_sha256_after"], "Metadata input changed")
        need(sha(Path(argv[0]).resolve()) == row["tool_sha256"], "Metadata tool changed")
        return stdout.read_text()

    started = time.monotonic()
    save()
    try:
        validation = json.loads(validation_path.read_text())
        need(validation["status"] == "DEVELOPMENT_RUNTIME_VALIDATION_PASS_NOT_PRODUCTION", "Fresh runtime validation must pass")
        archive = Path(validation["archive"]["path"])
        need(validation["archive"]["sha256"] == args.archive_sha256 == sha(archive), "New archive identity differs")
        extracted = Path(validation["extraction"]["root"])
        manifest_path = extracted / "DEVELOPMENT-CHECKPOINT.json"
        need(sha(manifest_path) == validation["archive"]["manifest_sha256"], "New manifest identity differs")
        manifest = json.loads(manifest_path.read_text())
        need(manifest["profile"] == "runtime" and manifest["payload_completeness"]["complete_for_profile"], "Incomplete runtime profile")
        report["archive"] = copy.deepcopy(validation["archive"])
        report["validation"] = {"path": str(validation_path), "sha256": sha(validation_path)}
        report["extracted_root"] = str(extracted)
        shutil.copy2(manifest_path, out / "DEVELOPMENT-CHECKPOINT.observed.json")
        prior_sha = sha(prior_path)
        need(prior_sha == "2d8dd2fd99b0a971d1602a05653f0583b52b66a76831a8f730d74e86dbec06fd", "Pinned prior completed ABI report changed")
        prior = json.loads(prior_path.read_text())
        need(prior["object_identities_unchanged"] and prior["no_shipped_elf_executed"], "Prior observation identity closure missing")
        prior_objects = {obj["sha256"]: obj for obj in prior["objects"]}
        prior_commands = {row["name"]: row for row in prior["commands"]}
        need(len(prior_objects) == len(prior["objects"]), "Prior content map is not unique")
        shutil.copy2(prior_path, out / "prior-runtime-system-abi-completed.json")
        report["prior_observation"] = {"path": str(prior_path), "sha256": prior_sha,
                                       "archive_sha256": prior["archive"]["sha256"],
                                       "status": prior["status"],
                                       "reuse_scope": "Only hash-identical private-provider/Apache ELF contents. Prior archive-wide identities are not applied to the corrected archive. Core and changed contents are inspected freshly."}
        aliases, groups = [], {}
        for name, item in sorted(manifest["files"].items()):
            if item["kind"] != "file" or not (name.startswith(PREFIXES) or name == "apache/mod_cmotive.so"):
                continue
            actual = extracted / name
            with actual.open("rb") as stream:
                header = stream.read(20)
            if header[:4] != b"\x7fELF":
                continue
            need(header[4:6] == b"\x02\x01" and struct.unpack_from("<H", header, 18)[0] == 62,
                 "Expected ELF64 little-endian x86_64 runtime")
            extracted_sha, canonical_sha = sha(actual), sha(root / name)
            need(item["sha256"] == extracted_sha == canonical_sha, "Archive/extracted/canonical ELF bytes differ: " + name)
            need(actual.stat().st_size == (root / name).stat().st_size == item["bytes"] and
                 stat.S_IMODE(actual.stat().st_mode) == stat.S_IMODE((root / name).stat().st_mode) == item["mode"],
                 "Archive/extracted/canonical ELF sizes/modes differ")
            row = {"path": name, "archive_sha256": item["sha256"], "extracted_sha256": extracted_sha,
                   "canonical_sha256": canonical_sha, "bytes": item["bytes"], "mode": item["mode"]}
            aliases.append(row)
            groups.setdefault(extracted_sha, []).append(row)
        need(aliases, "No shipped ELF selected")
        readelf = Path(shutil.which("readelf")).resolve()
        report["readelf"] = {"path": str(readelf), "sha256": sha(readelf)}
        report["readelf"]["version"] = run("readelf-version", [readelf, "--version"]).strip()
        fresh, reused = [], []
        for number, (digest, rows) in enumerate(sorted(groups.items(), key=lambda pair: pair[1][0]["path"]), 1):
            identifier = "object-" + str(number).zfill(3)
            names = [row["path"] for row in rows]
            old = prior_objects.get(digest)
            reusable = old is not None and all(name.startswith(REUSABLE_PREFIXES) for name in names)
            base = {"id": identifier, "sha256": digest, "bytes": rows[0]["bytes"], "representative": names[0], "aliases": names}
            if reusable:
                command = prior_commands[old["metadata_command"]]
                need(command["status"] == "COMPLETED" and command["exit_status"] == 0 and
                     command["input_sha256_before"] == command["input_sha256_after"] == digest,
                     "Prior readelf command is not a successful content-bound observation")
                retained = {}
                for stream in ("stdout", "stderr"):
                    path = prior_dir / command[stream]
                    need(sha(path) == command[stream + "_sha256"] and path.stat().st_size == command[stream + "_bytes"],
                         "Prior raw metadata changed")
                    dest = out / "logs" / ("reused-" + old["id"] + "." + stream)
                    shutil.copy2(path, dest)
                    retained[stream] = str(dest.relative_to(out))
                parsed = parser_module.parse_version_info((prior_dir / command["stdout"]).read_text())
                need(all(old[key] == value for key, value in parsed.items()), "Prior parsed metadata differs from its raw record")
                base.update(origin="REUSED_BYTE_IDENTICAL_PROVIDER_OR_APACHE_METADATA", prior_object_id=old["id"],
                            prior_aliases=old["aliases"], prior_metadata_command=copy.deepcopy(command),
                            retained_prior_raw_outputs=retained, **parsed)
                reused.append(identifier)
            else:
                subject = extracted / names[0]
                parsed = parser_module.parse_version_info(run(identifier, [readelf, "--wide", "--version-info", "--dynamic", subject], subject))
                base.update(origin="FRESH_READELF", metadata_command=identifier,
                            content_existed_in_prior_observation=old is not None, **parsed)
                fresh.append(identifier)
            report["objects"].append(base)
            for row in rows:
                row.update(metadata_object_id=identifier, metadata_origin=base["origin"])
            save()
        report["selection"] = {"prefixes": list(PREFIXES), "additional_paths": ["apache/mod_cmotive.so"],
                               "elf_paths": len(aliases), "unique_contents": len(groups),
                               "fresh_metadata_objects": fresh, "reused_metadata_objects": reused,
                               "policy": "Independently hash every current archive/extracted/canonical alias before content deduplication; only identical provider/Apache bytes may reference prior observations."}
        (out / "shipped-elf-alias-map.json").write_text(json.dumps({"format": 1, "archive_sha256": args.archive_sha256, "files": aliases}, indent=2, sort_keys=True) + "\n")
        requirements = [row for obj in report["objects"] for row in obj["requirements"]]
        report["maximum_required_versions"] = parser_module.maxima(row["version"] for row in requirements)
        report["maximum_nonweak_required_versions"] = parser_module.maxima(row["version"] for row in requirements if row["flags"].lower() != "weak")
        report["nonnumeric_system_requirements"] = sorted({name for obj in report["objects"] for name in obj["nonnumeric_system_requirements"]})
        report["maximum_requirement_objects"] = {
            family: [{"id": obj["id"], "aliases": obj["aliases"]} for obj in report["objects"]
                     if maximum and any(row["version"] == maximum for row in obj["requirements"])]
            for family, maximum in report["maximum_required_versions"].items()}
        report["objects_requiring_compiler_runtimes"] = [{"id": obj["id"], "aliases": obj["aliases"],
            "needed": [name for name in obj["needed_libraries"] if name in ("libstdc++.so.6", "libgcc_s.so.1")]}
            for obj in report["objects"] if any(name in obj["needed_libraries"] for name in ("libstdc++.so.6", "libgcc_s.so.1"))]
        cc, cxx, getconf = (Path(shutil.which(name)).resolve() for name in ("cc", "c++", "getconf"))
        report["host"] = {"system": platform.system(), "machine": platform.machine(), "release": platform.release(),
                          "cc_version": run("host-cc-version", [cc, "--version"]).strip(),
                          "cxx_version": run("host-cxx-version", [cxx, "--version"]).strip(),
                          "gnu_libc_version": run("host-libc-version", [getconf, "GNU_LIBC_VERSION"]).strip(),
                          "package_query": "Not repeated; prior dpkg-query metadata failure is preserved in the prior observation and is not used to infer current package versions."}
        for name in ("libc.so.6", "libstdc++.so.6", "libgcc_s.so.1"):
            path = (Path("/usr/lib/x86_64-linux-gnu") / name).resolve(strict=True)
            label = "host-runtime-" + name.replace(".", "-").replace("+", "x")
            parsed = parser_module.parse_version_info(run(label, [readelf, "--wide", "--version-info", "--dynamic", path], path))
            report["host_runtimes"][name] = {"resolved_path": str(path), "sha256": sha(path), "bytes": path.stat().st_size,
                                             "metadata_command": label, **parsed}
        shutil.copy2(Path("/etc/os-release").resolve(), out / "host-os-release.txt")
        report["host"]["os_release_sha256"] = sha(out / "host-os-release.txt")
        for row in aliases:
            need(sha(extracted / row["path"]) == sha(root / row["path"]) == row["archive_sha256"], "A bound ELF changed during metadata inspection")
        need(sha(archive) == args.archive_sha256 and sha(manifest_path) == report["archive"]["manifest_sha256"], "New archive/manifest changed")
        need(sha(prior_path) == prior_sha and sha(validation_path) == report["validation"]["sha256"], "Prior or new validation evidence changed")
        need(sha(__file__) == report["collector_sha256"] and sha(parser_path) == report["parser_sha256"] and
             sha(readelf) == report["readelf"]["sha256"], "Inspection helper/tool changed")
        report.update(status="ABI_INVENTORY_BOUND_TO_CORRECTED_RUNTIME_NO_COMPATIBILITY_QUALIFICATION",
                      archive_extracted_canonical_identities_unchanged=True, prior_observation_unchanged=True,
                      interpretation="Version-need maxima are observed ABI lower bounds for the exact corrected archive. They are not arbitrary distribution compatibility, minimum compiler versions, production qualification or a claim that all v0 archive hashes apply.")
    except BaseException as error:
        report.update(status="CORRECTED_RUNTIME_ABI_OBSERVATION_FAILED", error_type=type(error).__name__,
                      error=str(error), traceback=traceback.format_exc())
        print(report["traceback"], file=sys.stderr, flush=True)
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        save()
    print(json.dumps({"status": report["status"], "selection": report.get("selection"),
                      "maximum_required_versions": report.get("maximum_required_versions"),
                      "elapsed_seconds": report["elapsed_seconds"]}, indent=2), flush=True)
    return 0 if report["status"] == "ABI_INVENTORY_BOUND_TO_CORRECTED_RUNTIME_NO_COMPATIBILITY_QUALIFICATION" else 1


if __name__ == "__main__":
    raise SystemExit(main())
