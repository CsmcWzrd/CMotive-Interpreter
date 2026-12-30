#!/usr/bin/env python3
"""Rebuild the offline Linux source twice and compare every shipped EXZ byte.

Each fresh directory starts with source/build inputs, pinned original Parrot
and external-library archives, and verified build-tool wheels. Neither generated SDK files nor native/bytecode binaries are
copied. Native debug binaries are identified, not claimed byte-reproducible;
the equality contract covers both command images, all three aggregate standard
libraries and all source examples. Boost Software License 1.0.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import time

from release_gate import current_binary_hashes, source_fingerprint, test_fingerprint
from native_evidence import PRIVATE_LIBRARY_STEMS
from network_build import verify_fresh_source_claim

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
SOURCE_SUFFIXES = {".CMOT", ".CMTV", ".HMOT", ".HMTV"}
BUILD_FILES = ("Makefile", "tools/bootstrap.sh", "tools/build_parrot.sh",
               "tools/build_examples.sh", "tools/apply_parrot_patches.pl",
               "vendor/parrot-runtime-patches.json")
QUALIFICATION_FILES = ("tools/check_clean_build.py", "tools/release_gate.py")
FIXED_EXZ = ("libexec/CMotive.exz", "libexec/CMotiveBCC.exz",
             "stdlib/CMotiveAndObjective.exz", "stdlib/Sys.exz", "stdlib/SysSTL.exz")
NATIVE_OUTPUTS = ("bin/CMotive", "bin/CMotiveBCC", "bin/build-tool-images",
                  "lib/libparrot.so.8.2.0")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_source_version(header):
    """Read one literal version from the captured, simple C version header."""
    try:
        text = header.decode("ascii")
    except UnicodeDecodeError as error:
        raise RuntimeError("src/version.h is not ASCII") from error
    require("\\" not in text, "src/version.h contains an escaped or continued definition")
    # Ignore C comments while preserving quoted strings and line boundaries.
    text = re.sub(r'"[^"\r\n]*"|/\*.*?\*/|//[^\r\n]*',
                  lambda match: match[0] if match[0].startswith('"') else
                  re.sub(r"[^\r\n]", " ", match[0]), text, flags=re.DOTALL)
    require("/*" not in text and "*/" not in text,
            "src/version.h contains a malformed comment")
    definitions = re.findall(r"^[ \t]*#[ \t]*define[ \t]+CMOTIVE_VERSION\b[^\r\n]*",
                             text, re.MULTILINE)
    require(len(definitions) == 1, "src/version.h must define CMOTIVE_VERSION exactly once")
    require(not re.search(r"^[ \t]*#[ \t]*undef[ \t]+CMOTIVE_VERSION\b", text, re.MULTILINE),
            "src/version.h must not undefine CMOTIVE_VERSION")
    match = re.fullmatch(
        r'[ \t]*#[ \t]*define[ \t]+CMOTIVE_VERSION[ \t]+"'
        r'([0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9]+(?:[.+-][A-Za-z0-9]+)*)?)"[ \t]*',
        definitions[0])
    require(match is not None, "src/version.h must provide one literal dotted version")
    return match[1]


def require_command_version(output, name, expected_version):
    """Accept one complete command/version/runtime line, never a prefix match."""
    require(name in ("CMotive", "CMotiveBCC"), "unsupported version command: " + name)
    pattern = (re.escape(name + " " + expected_version) +
               r"; Parrot [0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?"
               r" / PBC [0-9]+\.[0-9]+ \(Artistic License 2\.0\); EXZ format 2; module ABI [1-9][0-9]*\n")
    require(re.fullmatch(pattern, output) is not None,
            name + ": unexpected command/runtime version; expected " + expected_version)


def save_receipt(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".cmotive-clean-build-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def snapshot_paths():
    """Explicit build-only inventory, independent of existing output files."""
    paths = [ROOT / name for name in BUILD_FILES]
    paths += [path for path in (ROOT / "src").rglob("*")
              if path.is_file() and path.suffix in {".c", ".h", ".def", ".inc"}]
    paths += [path for path in (ROOT / "3rd_party").glob("*")
              if path.is_file() and path.name in {"build.py", "build_native.py", "relocate.py", "lock.json", "runtime-feature-probe.c", "sqlite-feature-test.c", "README.md", "curl_patch.py", "curl-patches.json", "curl-8.24.0-imap-capability-v2.patch", "backend_providers.py", "backend-profiles.json", "backend-feature-probe.c"}]
    paths += [path for path in (ROOT / "3rd_party/downloads").rglob("*") if path.is_file()]
    paths += [path for path in (ROOT / "3rd_party/licenses").rglob("*") if path.is_file()]
    paths += [path for path in (ROOT / "3rd_party/source-verification").rglob("*") if path.is_file()]
    for directory in ("stdlib", "examples"):
        paths += [path for path in (ROOT / directory).rglob("*")
                  if path.is_file() and path.suffix.upper() in SOURCE_SUFFIXES]
    # The numbered corpus is executed separately, not published as canonical EXZs.
    numbered = ROOT / "examples/numbered"
    if numbered.is_dir():
        paths += [ROOT / "tests/run_numbered_examples.py"]
        paths += [path for path in numbered.rglob("*") if path.is_file()]
    manifest = json.loads((ROOT / "vendor/parrot-runtime-patches.json").read_text())
    for name in [manifest["base_archive"], *(patch["file"] for patch in manifest["patches"])]:
        require(isinstance(name, str) and PurePosixPath(name).name == name and "\\" not in name,
                "invalid vendor input name in patch manifest")
        paths.append(ROOT / "vendor" / name)
    unique = sorted(set(paths))
    for path in unique:
        require(path.is_file() and not path.is_symlink(), "missing or symlinked build input: " + str(path))
        require(path.resolve().is_relative_to(ROOT.resolve()), "build input resolves outside the project: " + str(path))
    return unique


def expected_archives(paths):
    source_examples = [path for path in paths if path.relative_to(ROOT).parts[0] == "examples"
                       and path.relative_to(ROOT).parts[:2] != ("examples", "numbered")]
    examples = {str(path.relative_to(ROOT).with_suffix(".exz")) for path in source_examples}
    require(examples, "the source snapshot contains no examples")
    require(len(examples) == len(source_examples), "source examples collide on an output archive name")
    return sorted(set(FIXED_EXZ) | examples)


def archived_outputs(directory):
    return sorted(str(path.relative_to(directory))
                  for name in ("libexec", "stdlib", "examples")
                  for path in (directory / name).rglob("*.exz") if path.is_file())


def clean_environment(jobs):
    # Keep the host's tools and ordinary locale/home settings, but never reuse
    # an injected project SDK, compiler flag, search path or make override.
    env = os.environ.copy()
    removed = {"LD_LIBRARY_PATH", "LD_PRELOAD", "LD_AUDIT", "LD_DEBUG", "LD_DEBUG_OUTPUT",
               "LD_TRACE_LOADED_OBJECTS", "LIBRARY_PATH", "CPATH", "C_INCLUDE_PATH",
               "CPLUS_INCLUDE_PATH", "COMPILER_PATH", "GCC_EXEC_PREFIX", "CC", "CFLAGS", "CXX", "CXXFLAGS",
               "CPPFLAGS", "LDFLAGS", "LDLIBS", "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES",
               "MAKEFILES", "PARROT_SRC", "PARROT_LIB", "PARROT_SOURCE_DIR", "PARROT_LIBRARY",
               "PARROT_RUNTIME", "PARROT_LIBRARY_PATH", "PARROT_INCLUDE_PATH", "PARROT_DYNEXT",
               "LZMA_LIB", "PERL5LIB", "PERL5OPT", "PERLLIB", "UNZIP", "UNZIPOPT",
               "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS", "BASH_ENV", "ENV",
               "ICU_DATA", "ICU_DATA_FILTER_FILE", "ICU_DATA_BUILDTOOL_OPTS", "TZDATA", "CONFIG_SITE"}
    for name in list(env):
        if name in removed or name.startswith("DYLD_") or name.startswith("CMOTIVE_"):
            env.pop(name, None)
    env.update(CMOTIVE_BUILD_JOBS=str(jobs), LC_ALL="C", TZ="UTC", PYTHONUNBUFFERED="1")
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=EVIDENCE / "clean-build-reproducibility.json")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=3600, help="Seconds allowed for each build command")
    args = parser.parse_args()
    EVIDENCE.mkdir(exist_ok=True)
    report = {"format": 1, "status": "RUNNING", "scope": "two fresh offline Linux builds; byte-identical interpreted EXZ outputs",
              "host": {"system": platform.system(), "machine": platform.machine(),
                       "release": platform.release(), "libc": list(platform.libc_ver())},
              "commands": [], "builds": [], "comparisons": [], "logs": [],
              "build_identity_unchanged": False, "test_identity_unchanged": False,
              "input_identity_unchanged": False, "snapshot_identity_unchanged": False,
              "offline_scope": "Local pinned archives and system build tools; the reviewed bootstrap has no fetch/package-manager step. No network-isolation claim.",
              "limitations": ["Native ELF/debug files are recorded but not asserted byte-identical across build directories.",
                              "This receipt covers the executing Linux x86_64 host only.",
                              "A source, test, canonical binary or compared EXZ change invalidates this result."]}
    save_receipt(args.output, report)
    started = time.monotonic()
    env = clean_environment(args.jobs)

    def log_row(path):
        return {"log": str(path.relative_to(ROOT)), "log_sha256": digest(path), "bytes": path.stat().st_size}

    def command(label, argv, directory, timeout=None):
        log = EVIDENCE / ("clean-build-" + label + ".log")
        begin = time.monotonic()
        values = [str(value) for value in argv]
        code = 125
        with log.open("wb") as output:
            process = subprocess.Popen(values, cwd=directory, env=env, stdout=output,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            try:
                code = process.wait(timeout=timeout or args.timeout)
            except subprocess.TimeoutExpired:
                output.write(b"\nCLEAN BUILD TIMEOUT; terminating the build process group\n")
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                code = 124
            except BaseException:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                raise
        row = {"name": label, "command": values, "cwd": str(directory.relative_to(ROOT)),
               "exit": code, "status": "PASS" if code == 0 else "FAIL",
               "seconds": round(time.monotonic() - begin, 3), **log_row(log)}
        report["commands"].append(row)
        require(code == 0, label + " failed; see " + row["log"])
        return row, log.read_text(encoding="utf-8", errors="replace")

    def retain_runtime_logs(label, directory):
        for name in ("parrot-configure.log", "parrot-build.log", "parrot-version.txt"):
            source = directory / "evidence" / name
            if source.is_file():
                target = EVIDENCE / ("clean-build-" + label + "-" + name)
                shutil.copyfile(source, target)
                report["logs"].append(log_row(target))

    try:
        require((platform.system(), platform.machine()) == ("Linux", "x86_64"),
                "The offline Makefile/bootstrap workflow qualifies Linux x86_64 only.")
        require(1 <= args.jobs <= 16 and args.timeout > 0, "jobs must be 1..16 and timeout must be positive")
        for tool in ("sh", "cc", "perl", "make", "unzip", "sha256sum", "ldd"):
            require(shutil.which(tool, path=env.get("PATH")), "missing build tool: " + tool)
        paths = snapshot_paths()
        copied = {str(path.relative_to(ROOT)): path.read_bytes() for path in paths}
        expected_version = expected_source_version(copied["src/version.h"])
        snapshot_hashes = {name: hashlib.sha256(data).hexdigest() for name, data in copied.items()}
        inputs = {**snapshot_hashes, **{name: digest(ROOT / name) for name in QUALIFICATION_FILES}}
        report.update(source_fingerprint=source_fingerprint(), test_fingerprint=test_fingerprint(),
                      binary_sha256=current_binary_hashes(), snapshot_input_sha256=snapshot_hashes,
                      input_sha256=inputs, snapshot_file_count=len(copied),
                      expected_command_version=expected_version,
                      snapshot_excludes=["existing SDK/configuration", "native binaries", "generated EXZ/PBC", "prior test evidence"],
                      build_jobs=args.jobs)
        require(all(value is not None for value in report["binary_sha256"].values()),
                "build the canonical commands, runtime, images and libraries before qualification")
        expected = expected_archives(paths)
        require(archived_outputs(ROOT) == expected,
                "canonical EXZ inventory differs from two images, three aggregate libraries and all source examples; run tools/build_examples.sh first")
        canonical = {name: (ROOT / name).read_bytes() for name in expected}
        report["canonical_exz_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in canonical.items()}
        report["expected_exz_paths"] = expected
        report["expected_exz_count"] = len(expected)
        require(all(digest(ROOT / name) == expected_hash for name, expected_hash in inputs.items()),
                "inputs changed while the source snapshot was captured")
        (ROOT / "build").mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="clean-build-", dir=ROOT / "build"))
        report["work_directory"] = str(work.relative_to(ROOT))
        report["build_environment"] = {name: env[name] for name in ("PATH", "LC_ALL", "TZ", "CMOTIVE_BUILD_JOBS") if name in env}
        for label, argv in (("compiler-version", ["cc", "--version"]),
                            ("perl-version", ["perl", "-e", "print qq($^V\\n)"]),
                            ("make-version", ["make", "--version"]),
                            ("loader-version", ["ldd", "--version"])):
            command(label, argv, ROOT, timeout=30)
        outputs = []
        snapshots = []
        for label in ("first", "second"):
            directory = work / label
            directory.mkdir()
            snapshots.append(directory)
            for name, data in copied.items():
                target = directory / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            absent = ("bin", "lib", "libexec", "vendor/parrot-master", "vendor/parrot-install", "3rd_party/install", "3rd_party/sources", "3rd_party/build", "3rd_party/tools")
            require(not any((directory / name).exists() for name in absent) and not archived_outputs(directory),
                    label + ": generated output or SDK unexpectedly present before bootstrap")
            build = {"name": label, "directory": str(directory.relative_to(ROOT)), "status": "RUNNING",
                     "clean_start": True, "loader_resolution": [], "source_inputs_unchanged": False}
            report["builds"].append(build)
            save_receipt(args.output, report)
            print(label + ": building Parrot, native commands, bytecode images and libraries from source", flush=True)
            try:
                command(label + "-bootstrap", ["sh", "tools/bootstrap.sh"], directory)
            finally:
                retain_runtime_logs(label, directory)
            sdk = directory / "vendor/parrot-master"
            command(label + "-verify-patches", ["perl", "tools/apply_parrot_patches.pl", "--verify", sdk], directory)
            deployed_library = directory / "lib/libparrot.so.8.2.0"
            sdk_library = sdk / "blib/lib/libparrot.so.8.2.0"
            require(deployed_library.is_file() and sdk_library.is_file() and
                    digest(deployed_library) == digest(sdk_library), label + ": deployed VM differs from its rebuilt SDK")
            require(not os.path.samefile(deployed_library, ROOT / "lib/libparrot.so.8.2.0"),
                    label + ": copied canonical runtime instead of independent rebuild")
            external_receipt = directory / "3rd_party/provenance/source-build.json"
            external = json.loads(external_receipt.read_text())
            locked = json.loads((directory / "3rd_party/lock.json").read_text())
            verify_fresh_source_claim(directory, external)
            require(external.get("private_source_root") == str((directory / "3rd_party").resolve()),
                    label + ": fresh provider ownership root differs from the actual build")
            require(external.get("mode") == "source-build" and external.get("fresh_source_build_commands_executed") is True and
                    external.get("exit_status") == 0 and external.get("libraries") == locked["libraries"] and
                    external.get("recipe_sha256") == digest(directory / "3rd_party/build_native.py") and
                    external.get("lock_sha256") == digest(directory / "3rd_party/lock.json"),
                    label + ": private SDK was not rebuilt from the locked sources")
            helper_spec = importlib.util.spec_from_file_location("cmotive_clean_curl_patch", directory / "3rd_party/curl_patch.py")
            helper = importlib.util.module_from_spec(helper_spec)
            helper_spec.loader.exec_module(helper)
            modified = helper.verify_sdk(directory / "3rd_party", directory / "3rd_party/install")
            require(external.get("curl_modification_state_sha256") == digest(directory / "3rd_party/install" / helper.STATE) and
                    external.get("curl_modification_inputs") == modified["inputs"],
                    label + ": modified provider SDK provenance differs from the completed source build")
            backend_spec = importlib.util.spec_from_file_location("cmotive_clean_backends", ROOT / "3rd_party/backend_providers.py")
            backend_helper = importlib.util.module_from_spec(backend_spec)
            backend_spec.loader.exec_module(backend_helper)
            backend = backend_helper.verify_sdk(directory / "3rd_party", directory / "3rd_party/install")
            require(external.get("backend_provider_state_sha256") == digest(directory / "3rd_party/install" / backend_helper.STATE) and
                    external.get("backend_provider_inputs") == backend["inputs"] and
                    external.get("backend_observed_features") == backend["observed_features"],
                    label + ": XML/regex/Unicode completed source-build provenance differs")
            build["third_party_source_build"] = str(external_receipt.relative_to(ROOT))
            build["third_party_source_build_sha256"] = digest(external_receipt)
            build["third_party_sdk_sha256"] = {str(path.relative_to(directory)): digest(path)
                for path in (directory / "3rd_party/install").rglob("*") if path.is_file()}
            for relative, expected_library in [*((name, deployed_library) for name in NATIVE_OUTPUTS[:3]),
                                               ("vendor/parrot-master/parrot", sdk_library)]:
                row, text = command(label + "-loader-" + Path(relative).name,
                                    ["ldd", directory / relative], directory, timeout=30)
                matches = re.findall(r"^\s*libparrot\.so\.8\.2\.0\s*=>\s*(.*?)\s+\(0x[0-9a-fA-F]+\)\s*$", text, re.MULTILINE)
                require(len(matches) == 1 and Path(matches[0]).resolve(strict=True) == expected_library.resolve(strict=True),
                        label + ": " + relative + " does not resolve its own freshly rebuilt Parrot library")
                require("not found" not in text, label + ": unresolved dynamic dependency in " + relative)
                private_network = {}
                private_sonames = {}
                if relative.startswith("bin/"):
                    stems = {stem for row in locked['libraries'] for stem in PRIVATE_LIBRARY_STEMS[row['name']]}
                    for soname, resolved in re.findall(r"^\s*(\S+)\s*=>\s*(.*?)\s+\(0x[0-9a-fA-F]+\)\s*$", text, re.MULTILINE):
                        if not any(soname == stem or soname.startswith(stem + '.') for stem in stems):
                            continue
                        require(soname not in private_sonames, label + ": duplicate private loader SONAME")
                        path = Path(resolved).resolve(strict=True)
                        require(path.is_relative_to((directory / "3rd_party/install/lib").resolve()),
                                label + ": external dependency fell back outside the rebuilt private SDK: " + soname)
                        private_network[str(path.relative_to(ROOT))] = digest(path)
                        private_sonames[soname] = str(path.relative_to(ROOT))
                    require(all(any(name == stem or name.startswith(stem + '.') for name in private_sonames) for stem in stems),
                            label + ": command did not load every expected private dependency family")
                build["loader_resolution"].append({"binary": relative, "resolved_library": str(expected_library.relative_to(ROOT)),
                                                    "runtime_sha256": digest(expected_library),
                                                    "private_network_sha256": private_network,
                                                    "private_network_sonames": private_sonames,
                                                    "own_rebuilt_runtime": True, "log": row["log"], "log_sha256": row["log_sha256"]})
            for name in ("CMotive", "CMotiveBCC"):
                _, version = command(label + "-version-" + name, [directory / "bin" / name, "--version"], directory, timeout=30)
                require_command_version(version, name, expected_version)
            print(label + ": compiling and executing every source example", flush=True)
            command(label + "-examples", ["sh", "tools/build_examples.sh"], directory)
            require(archived_outputs(directory) == expected, label + ": generated EXZ inventory differs from required artifacts")
            artifacts = {name: (directory / name).read_bytes() for name in expected}
            outputs.append(artifacts)
            build["native_sha256"] = {name: digest(directory / name) for name in NATIVE_OUTPUTS}
            build["exz_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in artifacts.items()}
            build["sdk_config_sha256"] = digest(sdk / "include/parrot/config.h")
            build["source_inputs_unchanged"] = all(digest(directory / name) == value for name, value in snapshot_hashes.items())
            require(build["source_inputs_unchanged"], label + ": a copied source/build input was modified")
            build["status"] = "PASS"
            save_receipt(args.output, report)
        for name in expected:
            first, second, reference = outputs[0][name], outputs[1][name], canonical[name]
            report["comparisons"].append({"path": name, "bytes": len(reference),
                                          "canonical_sha256": hashlib.sha256(reference).hexdigest(),
                                          "first_sha256": hashlib.sha256(first).hexdigest(),
                                          "second_sha256": hashlib.sha256(second).hexdigest(),
                                          "builds_byte_identical": first == second,
                                          "first_matches_canonical": first == reference,
                                          "second_matches_canonical": second == reference})
        report["byte_identical_exz_count"] = sum(row["builds_byte_identical"] and row["first_matches_canonical"] and
                                                row["second_matches_canonical"] for row in report["comparisons"])
        report["all_exz_byte_identical"] = report["byte_identical_exz_count"] == len(expected)
        report["snapshot_identity_unchanged"] = all(all(digest(directory / name) == value for name, value in snapshot_hashes.items())
                                                     for directory in snapshots)
        report["input_identity_unchanged"] = (snapshot_paths() == paths and
                                               all((ROOT / name).is_file() and digest(ROOT / name) == value for name, value in inputs.items()))
        report["build_identity_unchanged"] = (report["source_fingerprint"] == source_fingerprint() and
                                               report["binary_sha256"] == current_binary_hashes() and
                                               archived_outputs(ROOT) == expected and
                                               all((ROOT / name).read_bytes() == data for name, data in canonical.items()))
        report["test_identity_unchanged"] = report["test_fingerprint"] == test_fingerprint()
        require(report["snapshot_identity_unchanged"] and report["input_identity_unchanged"] and
                report["build_identity_unchanged"] and report["test_identity_unchanged"],
                "canonical or snapshot inputs/artifacts changed during clean-build qualification")
        require(report["all_exz_byte_identical"], "rebuilt interpreted archives differ; inspect per-artifact comparisons")
        report["status"] = "PASS"
    except Exception as error:
        report["status"] = "FAIL"
        report["error"] = str(error)
    finally:
        if report["status"] == "RUNNING":
            report["status"] = "FAIL"
            report["error"] = "qualification interrupted before all required clean-build results"
        for build in report["builds"]:
            if build["status"] == "RUNNING":
                build["status"] = "FAIL"
        report["seconds"] = round(time.monotonic() - started, 3)
        save_receipt(args.output, report)
    print("Clean source reproducibility: " + report["status"] + " (" + str(args.output) + ")", flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
