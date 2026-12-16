#!/usr/bin/env python3
"""Retain current CMotive Linux qualification without changing qualified inputs.

The ZIP is published only after the unmodified release gate establishes fresh
evidence and a current race receipt, and after a second validation proves that
the complete selected inventory remained unchanged. This script does not run
qualification or rewrite readiness/receipts. Boost Software License 1.0.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import time
import zipfile

sys.dont_write_bytecode = True

STAMP = (1980, 1, 1, 0, 0, 0)
BLOCK = 1024 * 1024
RESERVED = frozenset((
    "RETAIN-QUALIFICATION-EVIDENCE.py",
    "QUALIFICATION-EVIDENCE-README.md",
    "QUALIFICATION-EVIDENCE-MANIFEST.json",
))
CANONICAL_TREES = (
    "src", "stdlib", "tests", "tools", "docs", "examples", "licenses",
    "bin", "lib", "libexec", "evidence",
)
CURRENT_RECEIPTS = (
    "native-Linux-x86_64.json", "native-components.json",
    "sanitized-commands.json", "clean-build-reproducibility.json",
    "race-qualification.json", "integration-report.json",
    "stdlib-replay-report.json", "stdlib-models-report.json",
    "tool-bytecode-images.json", "original-conformance.json",
    "original-preprocessor-replay.json", "original-language-replay.json",
    "original-examples-inventory.json",
    "network-qualification.json",
)
ACTIVE_TOOLS = frozenset((
    "qualify_linux.py", "qualify_native.py", "qualify_native_components.py",
    "qualify_sanitized_commands.py", "qualify_race.py",
    "check_clean_build.py", "qualification_preflight.py",
    "package_release.py", "check_distribution.py", "release_gate.py",
    "bootstrap.sh", "build_parrot.sh", "build_examples.sh",
    "make", "gmake", "ninja", "cmake",
    "qualify_network.py", "build_native.py",
))
IGNORED_DIRS = frozenset((".git", "__pycache__", ".pytest_cache"))
CANONICAL_SDK = "vendor/parrot-master"
CANONICAL_RUNTIME = "lib/libparrot.so.8.2.0"
SDK_RUNTIME = CANONICAL_SDK + "/blib/lib/libparrot.so.8.2.0"


class RetentionError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise RetentionError(message)


def member_name(value):
    """Require a canonical, portable relative archive path."""
    require(isinstance(value, str) and value, "empty or non-text member path")
    require(not any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value),
            "control character in member path")
    require("\\" not in value and ":" not in value, "unsafe member path: " + repr(value))
    require(all(part not in ("", ".", "..") for part in value.split("/")),
            "noncanonical member path: " + repr(value))
    path = PurePosixPath(value)
    require(not path.is_absolute() and path.as_posix() == value,
            "absolute or noncanonical member path: " + repr(value))
    return value


def relative_receipt_path(root, value, *, build=False):
    require(isinstance(value, str) and value, "missing receipt path")
    require("\\" not in value and not any(ord(c) < 32 or ord(c) == 127 for c in value),
            "unsafe receipt path: " + repr(value))
    path = Path(value)
    require(".." not in path.parts, "parent traversal in receipt path: " + value)
    if path.is_absolute():
        try:
            value = path.relative_to(root).as_posix()
        except ValueError as error:
            raise RetentionError("receipt path escapes the original project root: " + str(path)) from error
    value = member_name(value)
    if build:
        require(value.startswith("build/") and len(PurePosixPath(value).parts) >= 2,
                "retained tree must be a specific directory under build/: " + value)
    return value


def stat_identity(value):
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns,
            value.st_ctime_ns, value.st_mode)


def plain_directory(root, path):
    """Reject directory symlinks instead of following an escaped subtree."""
    try:
        parts = path.relative_to(root).parts
    except ValueError as error:
        raise RetentionError("directory escapes the project: " + str(path)) from error
    current = root
    for part in parts:
        require(part not in ("", ".", ".."), "unsafe directory component")
        current /= part
        require(stat.S_ISDIR(current.lstat().st_mode),
                "missing directory or directory symlink: " + str(current))


@dataclass(frozen=True)
class Source:
    physical: Path
    identity: tuple
    mode: int
    # Each tuple binds a materialized file link to its original target text.
    links: tuple = ()
    root: Path | None = None


def file_link_target(root, link, target):
    """Resolve file-alias text without escaping or crossing directory links.

    Autotools creates confined aliases such as .libs/libcurl.la ->
    ../libcurl.la. Parent components are permitted only in this resolver;
    archive member names and receipt paths remain canonical. Visit every
    intermediate directory before processing a later parent component, rather
    than normalizing away a directory symlink or a nonexistent directory.
    """
    if Path(target).is_absolute():
        return root / relative_receipt_path(root, target)
    parts = target.split("/")
    current = link.parent
    for index, part in enumerate(parts):
        if part == "..":
            plain_directory(root, current)
            require(current != root, "file symlink target escapes the project: " + str(link))
            current = current.parent
        else:
            member_name(part)
            current /= part
            if index < len(parts) - 1:
                plain_directory(root, current)
    member_name(current.relative_to(root).as_posix())
    return current


def file_source(root, name):
    """Materialize only regular files or confined checked file symlinks."""
    path = root / member_name(name)
    links = []
    seen = set()
    for _ in range(40):
        plain_directory(root, path.parent)
        before = path.lstat()
        if stat.S_ISREG(before.st_mode):
            return Source(path, stat_identity(before), stat.S_IMODE(before.st_mode), tuple(links), root)
        require(stat.S_ISLNK(before.st_mode), "non-regular input cannot be archived: " + str(path))
        require(path not in seen, "symlink cycle: " + str(path))
        seen.add(path)
        target = os.readlink(path)
        links.append((path, target, stat_identity(before)))
        path = file_link_target(root, path, target)
    raise RetentionError("file symlink chain is too deep: " + name)


def external_script_source(path):
    require(not path.is_symlink(), "the retention script must be a regular file")
    state = path.lstat()
    require(stat.S_ISREG(state.st_mode), "the retention script is not regular")
    return Source(path, stat_identity(state), stat.S_IMODE(state.st_mode))


def ensure_unchanged(source):
    if source.root is not None:
        plain_directory(source.root, source.physical.parent)
    require(stat_identity(source.physical.lstat()) == source.identity,
            "input changed: " + str(source.physical))
    for path, target, identity in source.links:
        if source.root is not None:
            plain_directory(source.root, path.parent)
            file_link_target(source.root, path, target)
        require(stat_identity(path.lstat()) == identity and os.readlink(path) == target,
                "file symlink changed: " + str(path))


def read_chunks(source):
    ensure_unchanged(source)
    descriptor = os.open(source.physical, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                         | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(descriptor, "rb") as stream:
        state = os.fstat(stream.fileno())
        require(stat.S_ISREG(state.st_mode) and stat_identity(state) == source.identity,
                "input changed while opening: " + str(source.physical))
        total = 0
        while True:
            chunk = stream.read(BLOCK)
            if not chunk:
                break
            total += len(chunk)
            yield chunk
        require(total == state.st_size and stat_identity(os.fstat(stream.fileno())) == source.identity,
                "input changed while reading: " + str(source.physical))
    ensure_unchanged(source)


def digest_source(source):
    digest = hashlib.sha256()
    for chunk in read_chunks(source):
        digest.update(chunk)
    return digest.hexdigest()


def canonical_sdk_identity(root, expected_runtime):
    """Bind the recoverable ordinary SDK to the exact measured runtime."""
    plain_directory(root, root / CANONICAL_SDK)
    canonical = digest_source(file_source(root, CANONICAL_RUNTIME))
    rebuilt = digest_source(file_source(root, SDK_RUNTIME))
    require(canonical == expected_runtime,
            "canonical runtime changed from the current gate identity")
    require(rebuilt == canonical,
            "canonical configured SDK runtime differs from the measured deployed runtime")
    files = {name: digest_source(file_source(root, CANONICAL_SDK + "/" + name))
             for name in ("include/parrot/config.h", "Makefile", "parrot")}
    files["blib/lib/libparrot.so.8.2.0"] = rebuilt
    return {"directory": CANONICAL_SDK,
            "reason": "Exact configured ordinary SDK for recovery of the measured deployed runtime; no clean-build substitution",
            "files_sha256": files, "canonical_runtime": CANONICAL_RUNTIME,
            "canonical_runtime_sha256": canonical, "sdk_runtime_matches_canonical": True,
            "complete_tree_retained": True}


def reject_active_qualification(root):
    """Receipts and identity checks are authoritative; also refuse live runners."""
    proc = Path("/proc")
    require(sys.platform.startswith("linux") and proc.is_dir(),
            "retention requires the Linux host and /proc to check for active qualification")
    active = []
    for entry in proc.iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            arguments = [os.fsdecode(value) for value in (entry / "cmdline").read_bytes().split(b"\0") if value]
            if not arguments:
                continue
            names = {Path(value).name for value in arguments}
            suspect = names & ACTIVE_TOOLS
            suspect |= {name for name in names if name.startswith("test_") and name.endswith(".py")}
            suspect |= {name for name in names if name.startswith("tests.test_")}
            if not suspect:
                continue
            cwd = (entry / "cwd").resolve(strict=True)
            in_project = cwd == root or cwd.is_relative_to(root)
            if not in_project:
                in_project = any(Path(arg).is_absolute() and Path(arg).is_relative_to(root)
                                 for arg in arguments)
            if in_project:
                active.append({"pid": int(entry.name), "tools": sorted(suspect)})
        except (OSError, ValueError):
            # Processes may disappear between directory and command reads.
            continue
    require(not active, "qualification/build activity is still running: " + json.dumps(active))


class GateReads:
    """Observe the gate's read closure without replacing any validation logic."""
    def __init__(self, root):
        self.root = root
        self.active = False
        self.paths = set()
        sys.addaudithook(self.observe)

    def observe(self, event, args):
        if not self.active or event != "open" or not args or not isinstance(args[0], (str, bytes)):
            return
        path = Path(os.path.abspath(os.fsdecode(args[0])))
        if path.is_relative_to(self.root):
            self.paths.add(path.relative_to(self.root).as_posix())


def load_gate(root):
    path = root / "tools/release_gate.py"
    require(path.is_file(), "missing unchanged project release gate")
    spec = importlib.util.spec_from_file_location("cmotive_retention_release_gate", path)
    require(spec is not None and spec.loader is not None, "cannot import the project release gate")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    require(module.ROOT.resolve() == root, "release gate root does not match requested root")
    return module


def validate_current(root, gate, reads):
    reject_active_qualification(root)
    reads.paths.clear()
    reads.active = True
    try:
        errors = gate.evidence_freshness_errors()
        require(not errors, "fresh executed evidence is required: " + "; ".join(errors))
        source_id = gate.source_fingerprint()
        test_id = gate.test_fingerprint()
        binaries = gate.current_binary_hashes()
        errors = gate.race_receipt_errors(gate.read("race-qualification.json"),
                                         source_id, test_id, binaries)
        require(not errors, "a valid current race receipt is required: " + "; ".join(errors))
        report = gate.evaluate()
        require(report.get("evidence_fresh") is True and report.get("race_qualification_current") is True,
                "the unchanged release gate did not establish fresh evidence and current race qualification")
        stored = json.loads((root / "PRODUCTION-READINESS.json").read_text())
        require(stored == report,
                "stored PRODUCTION-READINESS.json is not the current unmodified gate result; refresh it before retaining evidence")
        receipts = {name: gate.read(name) for name in CURRENT_RECEIPTS}
        # Native installation qualification is optional for a platform. Keep
        # present receipts and their read closure without manufacturing an
        # absent-platform requirement for a valid Linux Make qualification.
        for target in sorted(set(gate.NATIVE_TARGETS.values())):
            name = "native-" + target + "-installation.json"
            value = gate.read(name)
            if value:
                receipts[name] = value
    finally:
        reads.active = False
    reject_active_qualification(root)
    return report, receipts, frozenset(reads.paths)


def retained_trees(root, receipts):
    selected = {}

    def add(value, reason, *, build=True):
        name = relative_receipt_path(root, value, build=build)
        plain_directory(root, root / name)
        selected.setdefault(name, []).append(reason)

    add(CANONICAL_SDK, "canonical ordinary configured SDK: recover the exact measured SDK/runtime pair", build=False)
    native = receipts["native-components.json"]
    add(native.get("work_directory"), "native-components: component binaries and fixtures")
    add(native.get("instrumented_runtime_tree"), "native-components: instrumented SDK")
    sanitized = receipts["sanitized-commands.json"]
    add(sanitized.get("snapshot_directory"), "sanitized-commands: copied inputs and tested artifacts")
    add(sanitized.get("runtime_source"), "sanitized-commands: recorded instrumented SDK")
    clean = receipts["clean-build-reproducibility.json"]
    for build in clean.get("builds", []):
        add(build.get("directory"), "clean-build: " + str(build.get("name")))
    race = receipts["race-qualification.json"]
    add(race.get("work_directory"), "race: probes, component binaries and command snapshot")
    add(race.get("snapshot_directory"), "race: copied inputs and tested artifacts")
    add(race.get("instrumented_runtime_tree"), "race: current or reused instrumented SDK")
    network = receipts["network-qualification.json"]
    add(network.get("work_directory"), "network/backend: retained registered native contract executables")
    for name, receipt in sorted(receipts.items()):
        if not name.startswith("native-") or not name.endswith("-installation.json"):
            continue
        value = receipt.get("work_directory")
        if not value:
            continue
        directory = relative_receipt_path(root, value, build=True)
        path = root / directory
        # An unqualified optional receipt may name a missing work tree. The
        # unchanged gate records that limitation; do not invent its contents.
        if path.exists() or path.is_symlink():
            add(directory, "native installation: " + name + " and its gate-read closure")
    # A reused SDK selects only its exact subtree, not the old run's unrelated
    # work/project directories. Its original receipt and logs live in evidence/.
    return {name: sorted(set(reasons)) for name, reasons in sorted(selected.items())}


def canonical_input_keys(receipts):
    keys = set()
    for report in receipts.values():
        for field in ("input_sha256", "snapshot_input_sha256", "network_sdk_sha256", "peer_tool_sha256"):
            values = report.get(field)
            if values is None:
                continue
            require(isinstance(values, dict), "invalid canonical input manifest: " + field)
            for name, expected in values.items():
                member_name(name)
                require(isinstance(expected, str) and re.fullmatch("[0-9a-f]{64}", expected),
                        "invalid input digest for " + name)
                keys.add(name)
    return keys


def inventory(root, selected, required_reads, extra_inputs, script):
    sources = {}

    def add(name):
        name = member_name(name)
        require(name not in RESERVED, "qualified input collides with retention metadata: " + name)
        sources[name] = file_source(root, name)

    def walk(name):
        base = root / name
        plain_directory(root, base)
        for current, directories, files in os.walk(base, followlinks=False):
            directories[:] = sorted(value for value in directories if value not in IGNORED_DIRS)
            for directory in directories:
                plain_directory(root, Path(current) / directory)
            for filename in sorted(files):
                if filename.endswith((".pyc", ".pyo")):
                    continue
                add((Path(current) / filename).relative_to(root).as_posix())

    for path in sorted(root.iterdir()):
        if path.name in RESERVED or path.name.startswith(".") or path.is_dir():
            continue
        add(path.name)
    for name in CANONICAL_TREES:
        walk(name)
    for path in sorted((root/'3rd_party').iterdir()):
        if path.is_file():
            add(path.relative_to(root).as_posix())
    for name in ('downloads', 'licenses', 'install', 'provenance', 'logs', 'test-tools', 'test-downloads'):
        walk('3rd_party/' + name)
    # Pinned vendor inputs are canonical; unrelated extracted/generated SDKs
    # are not included unless the gate actually reads them.
    for path in sorted((root / "vendor").iterdir()):
        if not path.is_dir():
            add(path.relative_to(root).as_posix())
    minimal = []
    for name in sorted(selected, key=lambda value: (len(PurePosixPath(value).parts), value)):
        if not any(name == parent or name.startswith(parent + "/") for parent in minimal):
            minimal.append(name)
            walk(name)
    absent = []
    for name in sorted(set(required_reads) | extra_inputs):
        member_name(name)
        path = root / name
        if not path.exists() and not path.is_symlink():
            require(name not in extra_inputs, "canonical snapshot input is missing: " + name)
            absent.append(name)
            continue
        if name.startswith("build/"):
            require(any(name.startswith(parent + "/") for parent in selected),
                    "gate reads an unselected retained build; update the explicit closure: " + name)
        add(name)
    sources["RETAIN-QUALIFICATION-EVIDENCE.py"] = external_script_source(script)
    return dict(sorted(sources.items())), sorted(absent)


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def readme(root, report, selected):
    trees = "\n".join("- " + name for name in sorted(selected))
    return f"""# CMotive qualification evidence retention

This archive preserves an executed qualification snapshot and the files needed
by its unchanged validators. It is not a production certification. The recorded
readiness status is {report['status']}; any remaining blockers are retained in
PRODUCTION-READINESS.json. Historical evidence is included for provenance;
only the current receipts accepted by the release gate qualify this snapshot.

## Restore at the original absolute root

Original project root: {root}
Archive project prefix: {root.name}/
Extract into an empty destination under: {root.parent}

Recorded SDK paths, loader-resolution paths and other receipt references can
contain absolute original-root paths. They have not been rewritten. Restore
this exact root path to revalidate the original receipts. Do not overlay the
archive onto a checkout with unrelated files. Restoring elsewhere requires
rerunning qualification there; rewriting receipt paths or hashes is not a
substitute. This Linux evidence does not establish another native host.

Restore the regular file permission bits from ZIP external attributes before
executing retained binaries. Some generic ZIP extractors omit Unix modes.
Each member's original mode is also recorded in the retention manifest.
Only confined checked file symlinks are materialized as regular bytes. Generated
Autotools aliases may contain parent components while remaining inside this
project. Each intermediate directory is checked; directory links, escaping
links, cycles and special filesystem objects are rejected. Original link text
and identity are checked before and after copying. Member and receipt paths
themselves never contain parent components.
No operating-system toolchain or system-library installation is bundled.

## Read-only revalidation

From the restored original project root, run Python with bytecode writes
disabled, place tools on its import path, and call the original functions:

Use the native host and Python version recorded in PRODUCTION-READINESS.json
when comparing the complete stored readiness object with a new evaluation.

    import sys
    sys.dont_write_bytecode = True
    sys.path.insert(0, "tools")
    import release_gate as gate
    errors = gate.evidence_freshness_errors()
    errors += gate.race_receipt_errors(
        gate.read("race-qualification.json"),
        gate.source_fingerprint(), gate.test_fingerprint(),
        gate.current_binary_hashes())
    if errors:
        raise SystemExit("\\n".join(errors))
    result = gate.evaluate()
    print(result["status"], result["evidence_fresh"],
          result["race_qualification_current"])

Check every file against QUALIFICATION-EVIDENCE-MANIFEST.json first. Its members
table covers all payload files, including this README and the retained bundler;
the manifest itself is excluded from its own hash table. ZIP timestamps are
fixed and member order is canonical; source bytes and regular-file modes are
preserved. The bundler revalidates gates, the complete inventory and all ZIP
member hashes before atomically publishing the result.

## Retained build selection

These directories are selected from current native-component, sanitized-command,
clean-build, race and network receipts, and present optional native-installation
receipts whose retained work trees are needed by the gate's read closure. The
exact canonical ordinary configured Parrot SDK is retained as well:

{trees}

A reused runtime contributes its exact SDK subtree, not an old run's unrelated
builds. Both fresh dependency builds retain their complete generated sources,
build trees, installed shared libraries, original archives, logs and receipts.
The complete canonical `vendor/parrot-master` tree preserves the ordinary SDK
that produced the measured deployed Parrot library. Its library bytes must
match both `lib/libparrot.so.8.2.0` and the current release gate's runtime hash.
SDK configuration, Makefile and executable hashes are also recorded. Restoring
an SDK from a different clean build is not a substitute for this exact pair.
Optional native-platform receipts do not become mandatory qualification gates;
missing optional work trees remain absent, as recorded by the unchanged gate.
Canonical input-manifest keys and the gate's actual file-read closure
are included even when outside the usual source directories, such as
tests_generated. Failed/aborted unrelated build directories are not selected.
RETAIN-QUALIFICATION-EVIDENCE.py is preserved at the project root, outside the
qualified source/test/tool paths. No recorded receipt or validator was changed.
""".encode("utf-8")


def zip_info(name, mode, size):
    info = zipfile.ZipInfo(name, STAMP)
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    info._compresslevel = 9
    info.file_size = size
    return info


def validate_output(root, output, sources):
    target = output.resolve(strict=False)
    require(not target.is_relative_to(root), "write the ZIP outside the qualified project")
    require(not output.is_symlink(), "output path must not be a symlink")
    existing = output.stat() if output.exists() else None
    if existing is not None:
        require(stat.S_ISREG(existing.st_mode), "existing output is not a regular file")
    for source in sources.values():
        require(target != source.physical,
                "output would overwrite a selected input: " + str(source.physical))
        if existing is not None:
            require((existing.st_dev, existing.st_ino) != source.identity[:2],
                    "output aliases a selected input: " + str(source.physical))


def create_archive(root, output, gate, reads, report, receipts, required_reads,
                   selected, extra_inputs, sources, absent, script, sdk_identity):
    validate_output(root, output, sources)
    prefix = member_name(root.name)
    require("/" not in prefix, "archive prefix must be one component")
    output.parent.mkdir(parents=True, exist_ok=True)
    output_parent = output.parent.resolve(strict=True)
    parent_state = output_parent.stat()
    parent_identity = (parent_state.st_dev, parent_state.st_ino)
    descriptor, temporary_name = tempfile.mkstemp(prefix=output.name + ".tmp-", dir=output.parent)
    os.close(descriptor)
    temporary = Path(temporary_name)
    members = {}
    generated = {"QUALIFICATION-EVIDENCE-README.md": readme(root, report, selected)}
    next_progress = time.monotonic() + 15
    processed = 0
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=9, allowZip64=True) as archive:
            for name in sorted(set(sources) | set(generated)):
                digest = hashlib.sha256()
                if name in generated:
                    data = generated[name]
                    mode, size = 0o644, len(data)
                    archive.writestr(zip_info(prefix + "/" + name, mode, size), data, compresslevel=9)
                    digest.update(data)
                else:
                    source = sources[name]
                    mode, size = source.mode, source.identity[2]
                    info = zip_info(prefix + "/" + name, mode, size)
                    with archive.open(info, "w", force_zip64=size >= 2**31) as destination:
                        for chunk in read_chunks(source):
                            destination.write(chunk)
                            digest.update(chunk)
                members[name] = {"sha256": digest.hexdigest(), "size_bytes": size,
                                 "mode": format(mode, "04o")}
                if name in sources and sources[name].links:
                    members[name]["materialized_file_symlink"] = [
                        {"path": path.relative_to(root).as_posix(), "target": target}
                        for path, target, _ in sources[name].links]
                processed += size
                if time.monotonic() >= next_progress:
                    print(f"Staged {len(members)} members, {processed} uncompressed bytes", file=sys.stderr, flush=True)
                    next_progress = time.monotonic() + 15
            manifest = {
                "format": 1, "scope": "current Linux qualification evidence retention",
                "original_project_root": str(root), "archive_prefix": prefix,
                "readiness_status": report["status"],
                "production_ready": report.get("production_ready", False),
                "source_fingerprint": report["source_fingerprint"],
                "test_fingerprint": report["test_fingerprint"],
                "binary_sha256": report["binary_sha256"],
                "fresh_evidence_and_current_race_required": True,
                "retained_build_directories": selected,
                "canonical_configured_sdk": sdk_identity,
                "canonical_input_manifest_keys": sorted(extra_inputs),
                "gate_read_files": sorted(name for name in required_reads if name not in absent),
                "gate_reads_of_absent_optional_files": absent,
                "current_receipt_sha256": {
                    "evidence/" + name: members["evidence/" + name]["sha256"] for name in receipts},
                "members": members,
                "manifest_self_hash": "excluded; the delivered ZIP has its own external SHA-256",
                "restoration": "Restore unchanged at original_project_root, or rerun qualification after relocation. No paths or hashes were rewritten.",
            }
            payload = json_bytes(manifest)
            name = prefix + "/QUALIFICATION-EVIDENCE-MANIFEST.json"
            archive.writestr(zip_info(name, 0o644, len(payload)), payload, compresslevel=9)
        # Verify every archived byte, not just CRCs or live-checkout identities.
        with zipfile.ZipFile(temporary) as archive:
            expected = {prefix + "/" + name for name in members}
            expected.add(prefix + "/QUALIFICATION-EVIDENCE-MANIFEST.json")
            require(len(archive.namelist()) == len(expected) and set(archive.namelist()) == expected,
                    "archive inventory differs from the manifest")
            require(archive.read(prefix + "/QUALIFICATION-EVIDENCE-MANIFEST.json") == payload,
                    "archive manifest bytes differ")
            for name, row in members.items():
                info = archive.getinfo(prefix + "/" + name)
                digest = hashlib.sha256()
                with archive.open(info) as stream:
                    for chunk in iter(lambda: stream.read(BLOCK), b""):
                        digest.update(chunk)
                require(digest.hexdigest() == row["sha256"] and info.file_size == row["size_bytes"]
                        and info.create_system == 3 and stat.S_ISREG(info.external_attr >> 16)
                        and stat.S_IMODE(info.external_attr >> 16) == int(row["mode"], 8),
                        "archive member verification failed: " + name)
        final_report, final_receipts, final_reads = validate_current(root, gate, reads)
        require(final_report == report and final_receipts == receipts and final_reads == required_reads,
                "qualification changed while the ZIP was staged")
        require(canonical_sdk_identity(root, final_report["binary_sha256"][CANONICAL_RUNTIME]) == sdk_identity,
                "canonical configured SDK/runtime identity changed while staging")
        final_sources, final_absent = inventory(root, selected, final_reads, extra_inputs, script)
        require(final_sources == sources and final_absent == absent,
                "selected files, modes, links or inventory changed while staging")
        for source in sources.values():
            ensure_unchanged(source)
        digest = digest_source(external_script_source(temporary))
        os.chmod(temporary, 0o644)
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        reject_active_qualification(root)
        validate_output(root, output, sources)
        parent_state = output.parent.stat()
        require(output.parent.resolve(strict=True) == output_parent and
                (parent_state.st_dev, parent_state.st_ino) == parent_identity,
                "output parent changed while the ZIP was staged")
        os.replace(temporary, output)
        directory = os.open(output_parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        print(json.dumps({"file": str(output), "sha256": digest,
                          "size_bytes": output.stat().st_size, "payload_members": len(members),
                          "uncompressed_bytes": processed, "readiness_status": report["status"],
                          "original_project_root": str(root)}, sort_keys=True))
    finally:
        if temporary.exists():
            temporary.unlink()


def main(argv=None):
    script = Path(__file__).resolve(strict=True)
    script_at_start = external_script_source(script)
    default = script.parent if (script.parent / "src/compiler.c").is_file() else script.parent / "cmotive-interpreter"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true", help="validate and list the retained scope without creating a ZIP")
    arguments = parser.parse_args(argv)
    root = arguments.root.resolve(strict=True)
    require(root.is_dir(), "project root is not a directory")
    reject_active_qualification(root)
    gate = load_gate(root)
    reads = GateReads(root)
    report, receipts, required_reads = validate_current(root, gate, reads)
    sdk_identity = canonical_sdk_identity(root, report["binary_sha256"][CANONICAL_RUNTIME])
    selected = retained_trees(root, receipts)
    extra_inputs = canonical_input_keys(receipts)
    sources, absent = inventory(root, selected, required_reads, extra_inputs, script)
    require(sources["RETAIN-QUALIFICATION-EVIDENCE.py"] == script_at_start,
            "retention script changed during preflight")
    if arguments.check:
        print(json.dumps({"eligible": True, "original_project_root": str(root),
                          "readiness_status": report["status"], "selected_files": len(sources),
                          "uncompressed_bytes": sum(item.identity[2] for item in sources.values()),
                          "retained_build_directories": selected,
                          "canonical_configured_sdk": sdk_identity,
                          "canonical_input_manifest_keys": len(extra_inputs)}, indent=2, sort_keys=True))
        return 0
    version = report.get("version", "")
    require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]*", version) is not None, "unsafe version label")
    output = arguments.output or root.parent / "deliverables" / f"CMotive-Interpreter-{version}-qualification-evidence.zip"
    output = output.absolute()
    require(not output.parent.resolve().is_relative_to(root),
            "output directory must be outside the qualified project")
    create_archive(root, output, gate, reads, report, receipts, required_reads,
                   selected, extra_inputs, sources, absent, script, sdk_identity)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RetentionError, OSError, ValueError, KeyError) as error:
        print("Evidence retention refused: " + str(error), file=sys.stderr)
        raise SystemExit(2)
