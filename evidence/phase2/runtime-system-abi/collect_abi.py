#!/usr/bin/env python3
"""Read-only ELF version inventory for the pinned development runtime archive.

No shipped ELF is executed. Exact GNU readelf output is retained; identical
content is inspected once only after every manifest alias is independently
hashed. This is metadata evidence, not distribution compatibility qualification.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import time
import traceback

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FAMILIES = ("GLIBC", "GLIBCXX", "CXXABI", "GCC")
PREFIXES = ("bin/", "lib/", "3rd_party/install/", "3rd_party/apache/install/")
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    path = Path(path)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode), "Expected regular file: " + str(path))
    key = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    value = hashlib.sha256()
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        require(key(os.fstat(descriptor)) == key(before), "File changed at open")
        for block in iter(lambda: os.read(descriptor, 1024 * 1024), b""):
            value.update(block)
        require(key(os.fstat(descriptor)) == key(before) == key(path.lstat()), "File changed during hashing")
    finally:
        os.close(descriptor)
    return value.hexdigest()


def save(name, value):
    path = OUT / name
    temporary = path.with_name(path.name + ".stage")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def family_version(name):
    match = re.fullmatch(r"(GLIBC|GLIBCXX|CXXABI|GCC)_([0-9]+(?:\.[0-9]+)*)", name)
    return (match[1], tuple(map(int, match[2].split(".")))) if match else None


def maxima(names):
    values = {family: [] for family in FAMILIES}
    for name in set(names):
        parsed = family_version(name)
        if parsed:
            values[parsed[0]].append((parsed[1], name))
    return {family: max(rows)[1] if rows else None for family, rows in values.items()}


def parse_version_info(text):
    section, provider = None, None
    requirements, definitions, providers = [], [], []
    expected_provider_count, expected_definition_count = 0, 0
    for line in text.splitlines():
        if line.startswith("Version needs section "):
            section = "needs"
            expected_provider_count = int(re.search(r"contains (\d+) entr(?:y|ies)", line)[1])
        elif line.startswith("Version definition section "):
            section = "definitions"
            expected_definition_count = int(re.search(r"contains (\d+) entr(?:y|ies)", line)[1])
        elif line.startswith("Version symbols section "):
            section = "symbols"
        elif section == "needs":
            file_match = re.search(r"\bFile: (\S+)\s+Cnt: (\d+)", line)
            name_match = re.search(r"\bName: (\S+)\s+Flags: (\S+)\s+Version: (\d+)", line)
            if file_match:
                provider = {"library": file_match[1], "expected_count": int(file_match[2]), "observed_count": 0}
                providers.append(provider)
            elif name_match:
                require(provider is not None, "Version requirement lacks a provider")
                provider["observed_count"] += 1
                requirements.append({"library": provider["library"], "version": name_match[1],
                                     "flags": name_match[2], "version_index": int(name_match[3])})
        elif section == "definitions":
            match = re.search(r"\bRev: \d+\s+Flags: (\S+)\s+Index: \d+\s+Cnt: \d+\s+Name: (\S+)", line)
            if match:
                definitions.append({"version": match[2], "flags": match[1]})
    require(len(providers) == expected_provider_count and
            all(row["expected_count"] == row["observed_count"] for row in providers),
            "Version-needs parser did not cover every declared record")
    require(len(definitions) == expected_definition_count, "Version-definition parser did not cover every declared record")
    required_names = [row["version"] for row in requirements]
    return {"needed_libraries": re.findall(r"\(NEEDED\).*?\[(.*?)\]", text),
            "soname": next(iter(re.findall(r"\(SONAME\).*?\[(.*?)\]", text)), None),
            "requirements": requirements, "definitions": definitions,
            "maximum_required_versions": maxima(required_names),
            "maximum_nonweak_required_versions": maxima(row["version"] for row in requirements if row["flags"].lower() != "weak"),
            "maximum_defined_versions": maxima(row["version"] for row in definitions),
            "nonnumeric_system_requirements": sorted({name for name in required_names
                if name.startswith(tuple(family + "_" for family in FAMILIES)) and family_version(name) is None}),
            "declared_requirement_provider_count": expected_provider_count,
            "declared_definition_count": expected_definition_count}


def main():
    require(not (OUT / "runtime-system-abi.json").exists(), "Do not overwrite an existing ABI observation")
    (OUT / "logs").mkdir()
    report = {"format": 1, "status": "RUNNING", "scope": "Shipped runtime ELF version metadata; no subject execution",
              "qualification_credit": False, "production_ready": False, "arbitrary_distro_compatibility_proven": False,
              "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "collector": {"path": str(Path(__file__).resolve()), "sha256": sha(__file__)},
              "controller_argv": sys.argv, "controller_cwd": str(Path.cwd()),
              "commands": [], "objects": [], "host_runtimes": {}}
    save("runtime-system-abi.json", report)
    started = time.monotonic()

    def run(label, command, input_path=None):
        stdout = OUT / "logs" / (label + ".stdout")
        stderr = OUT / "logs" / (label + ".stderr")
        argv = [str(part) for part in command]
        row = {"name": label, "argv": argv, "cwd": str(ROOT), "environment": ENV,
               "timeout_seconds": 15, "status": "RUNNING", "tool_sha256": sha(Path(argv[0]).resolve()),
               "stdout": str(stdout.relative_to(OUT)), "stderr": str(stderr.relative_to(OUT))}
        if input_path is not None:
            row.update(input_path=str(input_path), input_sha256_before=sha(input_path))
        report["commands"].append(row)
        save("runtime-system-abi.json", report)
        begin = time.monotonic()
        try:
            with stdout.open("xb") as out, stderr.open("xb") as err:
                result = subprocess.run(argv, cwd=ROOT, env=ENV, stdout=out, stderr=err, timeout=15)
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
            save("runtime-system-abi.json", report)
        require(result.returncode == 0 and not stderr.read_bytes(), "Metadata command failed: " + label)
        if input_path is not None:
            require(row["input_sha256_before"] == row["input_sha256_after"], "Inspected object changed: " + label)
        return stdout.read_text(encoding="utf-8")

    try:
        validation_path = ROOT / "evidence/phase2/runtime-distribution/runtime-validation.json"
        validation = json.loads(validation_path.read_text())
        require(validation["status"] == "DEVELOPMENT_RUNTIME_VALIDATION_PASS_NOT_PRODUCTION", "Pinned runtime validation absent")
        extracted = Path(validation["extraction"]["root"])
        manifest_path = extracted / "DEVELOPMENT-CHECKPOINT.json"
        require(sha(manifest_path) == validation["archive"]["manifest_sha256"], "Pinned runtime manifest changed")
        manifest = json.loads(manifest_path.read_text())
        shutil.copy2(manifest_path, OUT / "DEVELOPMENT-CHECKPOINT.observed.json")
        report["archive"] = dict(validation["archive"])
        report["manifest_source"] = str(manifest_path)
        report["validation_report"] = {"path": str(validation_path), "sha256": sha(validation_path)}
        groups, aliases = {}, []
        for name, row in sorted(manifest["files"].items()):
            if row["kind"] != "file" or not (name.startswith(PREFIXES) or name == "apache/mod_cmotive.so"):
                continue
            with (extracted / name).open("rb") as stream:
                header = stream.read(20)
            if header[:4] != b"\x7fELF":
                continue
            actual = ROOT / name
            measured = sha(actual)
            require(measured == row["sha256"] and actual.stat().st_size == row["bytes"],
                    "Canonical object differs from shipped runtime: " + name)
            require(header[4:6] == b"\x02\x01" and struct.unpack_from("<H", header, 18)[0] == 62,
                    "Expected supplied ELF64 little-endian x86_64 object")
            alias = {"path": name, "canonical_path": str(actual), "archive_sha256": row["sha256"],
                     "observed_sha256": measured, "bytes": row["bytes"], "mode": stat.S_IMODE(actual.stat().st_mode)}
            aliases.append(alias)
            groups.setdefault(measured, []).append(alias)
        require(aliases, "No shipped ELF objects found")
        report["selection"] = {"prefixes": list(PREFIXES), "additional_paths": ["apache/mod_cmotive.so"],
                               "elf_paths": len(aliases), "unique_contents": len(groups),
                               "policy": "Read ELF magic under the pinned runtime manifest; independently hash each canonical alias, then deduplicate by SHA-256 content."}
        readelf = Path(shutil.which("readelf") or "").resolve(strict=True)
        report["readelf"] = {"path": str(readelf), "sha256": sha(readelf)}
        run("readelf-version", [readelf, "--version"])
        for number, (content, rows) in enumerate(sorted(groups.items(), key=lambda item: item[1][0]["path"]), 1):
            label = "object-" + str(number).zfill(3)
            representative = ROOT / rows[0]["path"]
            text = run(label, [readelf, "--wide", "--version-info", "--dynamic", representative], representative)
            record = {"id": label, "sha256": content, "bytes": rows[0]["bytes"],
                      "representative": rows[0]["path"], "aliases": [row["path"] for row in rows],
                      "metadata_command": label, **parse_version_info(text)}
            report["objects"].append(record)
            for alias in rows:
                alias["metadata_object_id"] = label
            save("runtime-system-abi.json", report)
        save("shipped-elf-alias-map.json", {"format": 1, "policy": report["selection"]["policy"], "files": aliases})
        all_requirements = [row for obj in report["objects"] for row in obj["requirements"]]
        report["maximum_required_versions"] = maxima(row["version"] for row in all_requirements)
        report["maximum_nonweak_required_versions"] = maxima(row["version"] for row in all_requirements if row["flags"].lower() != "weak")
        report["nonnumeric_system_requirements"] = sorted({name for obj in report["objects"] for name in obj["nonnumeric_system_requirements"]})
        report["maximum_requirement_objects"] = {
            family: [{"id": obj["id"], "representative": obj["representative"], "aliases": obj["aliases"],
                      "matching_requirements": [row for row in obj["requirements"] if row["version"] == maximum]}
                     for obj in report["objects"] if maximum and any(row["version"] == maximum for row in obj["requirements"])]
            for family, maximum in report["maximum_required_versions"].items()
        }
        report["scope_maxima"] = {}
        for area in (*PREFIXES, "apache/"):
            selected = [obj for obj in report["objects"] if any(name.startswith(area) for name in obj["aliases"])]
            report["scope_maxima"][area] = maxima(row["version"] for obj in selected for row in obj["requirements"])
        cc = Path(shutil.which("cc")).resolve(strict=True)
        cxx = Path(shutil.which("c++")).resolve(strict=True)
        getconf = Path(shutil.which("getconf")).resolve(strict=True)
        dpkg = Path(shutil.which("dpkg-query")).resolve(strict=True)
        host = {"system": platform.system(), "machine": platform.machine(), "release": platform.release(),
                "python_libc_observation": platform.libc_ver(), "compiler_paths": {"c": str(cc), "cxx": str(cxx)}}
        host["cc_version"] = run("host-cc-version", [cc, "--version"]).strip()
        host["cxx_version"] = run("host-cxx-version", [cxx, "--version"]).strip()
        host["gnu_libc_version"] = run("host-libc-version", [getconf, "GNU_LIBC_VERSION"]).strip()
        host["package_versions"] = run("host-package-versions", [dpkg, "-W",
            "--showformat=${binary:Package}\t${Version}\t${Architecture}\n",
            "libc6:amd64", "libstdc++6:amd64", "libgcc-s1:amd64", "gcc-14-base:amd64", "binutils"]).strip()
        stdcxx = Path(run("host-cxx-runtime-path", [cxx, "-print-file-name=libstdc++.so.6"]).strip())
        gcc = Path(run("host-gcc-runtime-path", [cc, "-print-file-name=libgcc_s.so.1"]).strip())
        for name, path in (("libc.so.6", Path("/usr/lib/x86_64-linux-gnu/libc.so.6")),
                           ("libstdc++.so.6", stdcxx), ("libgcc_s.so.1", gcc)):
            resolved = path.resolve(strict=True)
            label = "host-runtime-" + name.replace(".", "-").replace("+", "x")
            text = run(label, [readelf, "--wide", "--version-info", "--dynamic", resolved], resolved)
            report["host_runtimes"][name] = {"requested_path": str(path), "resolved_path": str(resolved),
                                             "sha256": sha(resolved), "bytes": resolved.stat().st_size,
                                             "metadata_command": label, **parse_version_info(text)}
        shutil.copy2("/etc/os-release", OUT / "host-os-release.txt")
        host["os_release"] = {"retained_path": "host-os-release.txt", "sha256": sha(OUT / "host-os-release.txt")}
        report["host"] = host
        report["objects_requiring_compiler_runtimes"] = [
            {"id": obj["id"], "aliases": obj["aliases"],
             "needed": [name for name in obj["needed_libraries"] if name in ("libstdc++.so.6", "libgcc_s.so.1")],
             "version_requirements": [row for row in obj["requirements"] if row["library"] in ("libstdc++.so.6", "libgcc_s.so.1")]}
            for obj in report["objects"] if any(name in obj["needed_libraries"] for name in ("libstdc++.so.6", "libgcc_s.so.1"))]
        require(all(sha(ROOT / row["path"]) == row["observed_sha256"] for row in aliases), "A canonical inspected object changed")
        require(sha(readelf) == report["readelf"]["sha256"] and sha(__file__) == report["collector"]["sha256"], "Inspection tool changed")
        report.update(status="METADATA_INVENTORY_COMPLETE_NO_COMPATIBILITY_QUALIFICATION", object_identities_unchanged=True,
                      interpretation="Numeric maxima are observed version-need lower bounds for these exact shipped files. They are not a minimum compiler version, an arbitrary distribution guarantee, or a replacement for loader/runtime testing; nonnumeric requirements are listed separately.")
    except BaseException as error:
        report.update(status="METADATA_INVENTORY_FAILED", error_type=type(error).__name__, error=str(error), traceback=traceback.format_exc())
        print(report["traceback"], file=sys.stderr, flush=True)
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        save("runtime-system-abi.json", report)
    print(json.dumps({"status": report["status"], "selection": report.get("selection"),
                      "maximum_required_versions": report.get("maximum_required_versions"),
                      "host": report.get("host"), "elapsed_seconds": report["elapsed_seconds"]}, indent=2))
    return 0 if report["status"] == "METADATA_INVENTORY_COMPLETE_NO_COMPATIBILITY_QUALIFICATION" else 1


if __name__ == "__main__":
    raise SystemExit(main())
