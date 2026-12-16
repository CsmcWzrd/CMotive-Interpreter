#!/usr/bin/env python3
"""Validate a DEVELOPMENT runtime snapshot without promoting a release.

Only the explicitly supplied archive is extracted/executed. The product source,
SDK, tests, gates and original receipts are read-only. The new output directory
retains the extracted tree, copied header-free inputs, generated images, binary
fixtures, raw command logs, loader observations and result JSON even on failure.
This helper consumes DEVELOPMENT-CHECKPOINT.json, not release SHA256SUMS.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
import zipfile

sys.dont_write_bytecode = True
MANIFEST = "DEVELOPMENT-CHECKPOINT.json"
VERSION = "0.9.0-dev"
ABI = 7
LIMITS = {
    "archive_bytes": 2 * 1024**3,
    "expanded_bytes": 4 * 1024**3,
    "member_bytes": 512 * 1024**2,
    "manifest_bytes": 16 * 1024**2,
    "members": 50000,
    "link_target_bytes": 4096,
    "command_output_bytes": 16 * 1024**2,
    "compile_seconds": 60,
    "vm_seconds": 30,
    "version_seconds": 10,
    "loader_seconds": 30,
    "loader_commands": 256,
}
BACKEND_OUTPUT = b"message\nregex matched\nNFC UTF-8 bytes\n2\n"
BACKEND_LOG = b"[info] backend example started\n[info] backend example completed\n"
ECHO_HEADER = b"Content-Type: application/octet-stream\n\n"
REQUIRED = (
    "bin/CMotive", "bin/CMotiveBCC", "lib/libparrot.so.8.2.0",
    "libexec/CMotive.exz", "libexec/CMotiveBCC.exz", "stdlib/Sys.exz",
    "examples/phase2-backend-demo.CMOT", "examples/phase2-backend-demo.exz",
    "examples/apache-echo.CMOT", "examples/apache-echo.exz",
    "apache/mod_cmotive.so", "3rd_party/apache/install/bin/httpd",
    "3rd_party/apache/install/modules/mod_cmotive.so",
)


def need(value, message):
    if not value:
        raise ValueError(message)


def stable(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def digest(path):
    path = Path(path)
    before = path.lstat()
    need(stat.S_ISREG(before.st_mode), "Expected a regular file: " + str(path))
    result = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        need(stable(os.fstat(fd)) == stable(before), "Input changed while opening: " + str(path))
        for block in iter(lambda: os.read(fd, 1024 * 1024), b""):
            result.update(block)
        need(stable(os.fstat(fd)) == stable(before) == stable(path.lstat()),
             "Input changed while hashing: " + str(path))
    finally:
        os.close(fd)
    return result.hexdigest()


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def relative(value):
    need(isinstance(value, str) and value and len(value.encode("utf-8")) <= 4096,
         "Invalid archive-relative path")
    need(not value.startswith("/") and "\\" not in value and ":" not in value and
         all(part not in ("", ".", "..") for part in value.split("/")) and
         not any(ord(char) < 32 or ord(char) == 127 for char in value),
         "Noncanonical archive-relative path: " + repr(value))
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, "Duplicate JSON key: " + key)
        result[key] = value
    return result


def read_json(data):
    def invalid_constant(value):
        raise ValueError("Non-finite JSON constant: " + value)
    return json.loads(data, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def save(path, value):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".validation-report-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, sort_keys=True, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class Archive:
    """Read the two formats emitted by package_phase2.py, never extractall."""
    def __init__(self, path):
        self.kind = "zip" if zipfile.is_zipfile(path) else "tar.gz"
        self.container = (zipfile.ZipFile(path) if self.kind == "zip"
                          else tarfile.open(path, "r:gz"))
        self.members = {}
        total = 0
        try:
            iterable = self.container.infolist() if self.kind == "zip" else self.container
            for member in iterable:
                name = relative(member.filename if self.kind == "zip" else member.name)
                need(name not in self.members, "Duplicate archive member: " + name)
                need(len(self.members) < LIMITS["members"], "Archive member bound exceeded")
                if self.kind == "zip":
                    need(member.create_system == 3 and not member.flag_bits & 1,
                         "ZIP member lacks Unix metadata or is encrypted")
                    mode = member.external_attr >> 16
                    kind = "symlink" if stat.S_ISLNK(mode) else "file" if stat.S_ISREG(mode) else None
                    need(kind is not None and not member.is_dir(), "Unsupported ZIP member type: " + name)
                    need(member.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                         "Unsupported ZIP compression")
                    size, permissions = member.file_size, stat.S_IMODE(mode)
                else:
                    need(not member.sparse, "Sparse TAR members are not accepted")
                    kind = "symlink" if member.issym() else "file" if member.isfile() else None
                    need(kind is not None, "Unsupported TAR member type: " + name)
                    if kind == "symlink":
                        need(member.size == 0, "Unexpected TAR symlink data extent")
                    size = len(os.fsencode(member.linkname)) if kind == "symlink" else member.size
                    permissions = member.mode
                need(type(size) is int and 0 <= size <= LIMITS["member_bytes"], "Archive member size bound exceeded")
                need(type(permissions) is int and 0 <= permissions <= 0o777, "Special archive permissions are not accepted")
                total += size
                need(total <= LIMITS["expanded_bytes"], "Expanded archive size bound exceeded")
                self.members[name] = {"member": member, "kind": kind,
                                      "mode": permissions, "bytes": size}
            need(self.members, "Empty runtime archive")
        except BaseException:
            self.container.close()
            raise

    def close(self):
        self.container.close()

    def stream(self, entry):
        need(entry["kind"] == "file", "Expected regular archive payload")
        return (self.container.open(entry["member"], "r") if self.kind == "zip"
                else self.container.extractfile(entry["member"]))

    def link_data(self, entry):
        if self.kind == "zip":
            need(entry["bytes"] <= LIMITS["link_target_bytes"], "Link target bound exceeded")
            return self.container.read(entry["member"])
        return os.fsencode(entry["member"].linkname)


def validate_link_graph(rows, directories):
    """Keep every traversed directory, including components erased by '..'."""
    targets = {}
    for name, row in rows.items():
        if row["kind"] != "symlink":
            continue
        target = row.get("target")
        need(isinstance(target, str) and target and not target.startswith("/") and
             "\\" not in target and ":" not in target and
             not any(ord(char) < 32 or ord(char) == 127 for char in target),
             "Invalid relative symlink target: " + name)
        data = os.fsencode(target)
        need(len(data) <= LIMITS["link_target_bytes"] and len(data) == row["bytes"] and
             hashlib.sha256(data).hexdigest() == row["sha256"], "Symlink target bytes differ: " + name)
        components = list(PurePosixPath(name).parent.parts)
        parts = target.split("/")
        for index, component in enumerate(parts):
            need(component != "", "Empty symlink target component: " + name)
            if component == "..":
                need(components, "Symlink target escapes extraction root: " + name)
                components.pop()
            elif component != ".":
                components.append(component)
            intermediate = "/".join(components)
            if index < len(parts) - 1:
                need(not intermediate or intermediate in directories,
                     "Symlink traverses a file/link or omitted directory: " + name)
        normalized = "/".join(components)
        need(normalized and (normalized in rows or normalized in directories),
             "Symlink target is absent from archive: " + name)
        targets[name] = normalized
    for start in targets:
        visited, current = set(), start
        while current in targets:
            need(current not in visited and len(visited) < 64, "Symlink cycle or excessive chain: " + start)
            visited.add(current)
            current = targets[current]
        need(current in directories or rows.get(current, {}).get("kind") == "file",
             "Symlink chain does not end at a retained object: " + start)


def load_manifest(archive):
    names = [name for name in archive.members
             if len(PurePosixPath(name).parts) == 2 and PurePosixPath(name).name == MANIFEST]
    need(len(names) == 1, "Exactly one top-level development manifest is required")
    name = names[0]
    entry = archive.members[name]
    need(entry["kind"] == "file" and entry["mode"] == 0o644 and
         entry["bytes"] <= LIMITS["manifest_bytes"], "Manifest type/mode/size differs")
    with archive.stream(entry) as stream:
        data = stream.read(LIMITS["manifest_bytes"] + 1)
    need(len(data) == entry["bytes"], "Manifest extent differs")
    manifest = read_json(data)
    need(isinstance(manifest, dict) and manifest.get("format") == 2 and
         manifest.get("status") == "DEVELOPMENT_CHECKPOINT_NOT_PRODUCTION" and
         manifest.get("production_ready") is False and manifest.get("profile") == "runtime" and
         manifest.get("version") == VERSION and manifest.get("module_abi") == ABI,
         "Expected the current development runtime profile")
    complete = manifest.get("payload_completeness", {})
    need(isinstance(complete, dict) and complete.get("complete_for_profile") is True and
         complete.get("required_missing") == [] and complete.get("qualification_implied") is False,
         "A partial development runtime cannot receive a complete distribution validation")
    prefix = PurePosixPath(name).parts[0]
    need(prefix == "CMotive-Interpreter-" + VERSION, "Unexpected runtime archive prefix")
    rows = manifest.get("files")
    need(isinstance(rows, dict) and rows and len(rows) < LIMITS["members"], "Invalid manifest file inventory")
    directories = set()
    for member, row in rows.items():
        relative(member)
        need(member != MANIFEST and isinstance(row, dict), "Invalid manifest member")
        need(row.get("kind") in ("file", "symlink") and type(row.get("mode")) is int and
             0 <= row["mode"] <= 0o777 and type(row.get("bytes")) is int and
             0 <= row["bytes"] <= LIMITS["member_bytes"] and valid_digest(row.get("sha256")),
             "Invalid member hash/type/mode/size: " + member)
        expected_keys = {"kind", "mode", "bytes", "sha256"} | ({"target"} if row["kind"] == "symlink" else set())
        need(set(row) == expected_keys, "Unexpected manifest row fields: " + member)
        for parent in PurePosixPath(member).parents:
            if parent.as_posix() != ".":
                directories.add(parent.as_posix())
    need(not directories.intersection(rows), "An archive member is also a parent directory")
    expected = {prefix + "/" + member for member in rows} | {name}
    need(set(archive.members) == expected, "Archive and manifest inventories differ")
    for member, row in rows.items():
        actual = archive.members[prefix + "/" + member]
        need(all(actual[field] == row[field] for field in ("kind", "mode", "bytes")),
             "Archive metadata differs: " + member)
    for member in REQUIRED:
        need(rows.get(member, {}).get("kind") == "file", "Required runtime payload absent: " + member)
    for member in ("bin/CMotive", "bin/CMotiveBCC"):
        need(rows[member]["mode"] & 0o111, "Runtime command is not executable: " + member)
    validate_link_graph(rows, directories)
    return prefix, manifest, data, directories


def extract_verified(archive, destination, prefix, manifest, manifest_bytes, directories):
    destination.mkdir(mode=0o700)
    for name in sorted(directories, key=lambda value: (len(PurePosixPath(value).parts), value)):
        (destination / name).mkdir(mode=0o700)
    rows = manifest["files"]
    verified = {}
    for name, row in sorted(rows.items()):
        if row["kind"] == "symlink":
            continue
        path = destination / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        measured, size = hashlib.sha256(), 0
        with os.fdopen(fd, "wb") as target, archive.stream(archive.members[prefix + "/" + name]) as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                size += len(block)
                need(size <= row["bytes"], "Payload exceeds manifest extent: " + name)
                measured.update(block)
                target.write(block)
            need(size == row["bytes"] and measured.hexdigest() == row["sha256"], "Payload digest differs: " + name)
            target.flush()
            os.fchmod(target.fileno(), row["mode"])
        verified[name] = {key: row[key] for key in ("kind", "mode", "bytes", "sha256")}
    for name, row in sorted(rows.items()):
        if row["kind"] != "symlink":
            continue
        data = archive.link_data(archive.members[prefix + "/" + name])
        need(data == os.fsencode(row["target"]) and hashlib.sha256(data).hexdigest() == row["sha256"],
             "Symlink archive payload differs: " + name)
        (destination / name).symlink_to(row["target"])
        verified[name] = dict(row)
    path = destination / MANIFEST
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(manifest_bytes)
        stream.flush()
        os.fchmod(stream.fileno(), 0o644)
    for name in directories:
        (destination / name).chmod(0o755)
    destination.chmod(0o755)
    verify_extracted(destination, manifest, manifest_bytes)
    return verified


def verify_extracted(root, manifest, manifest_bytes):
    observed = set()
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in list(dirs):
            path = Path(directory) / name
            if path.is_symlink():
                files.append(name)
                dirs.remove(name)
        observed.update((Path(directory) / name).relative_to(root).as_posix() for name in files)
    need(observed == set(manifest["files"]) | {MANIFEST}, "Extracted inventory differs")
    for name, row in manifest["files"].items():
        path = root / name
        info = path.lstat()
        need(stat.S_IMODE(info.st_mode) == row["mode"], "Extracted mode differs: " + name)
        if row["kind"] == "file":
            need(stat.S_ISREG(info.st_mode) and info.st_size == row["bytes"] and digest(path) == row["sha256"],
                 "Extracted regular-file identity differs: " + name)
        else:
            need(stat.S_ISLNK(info.st_mode) and os.readlink(path) == row["target"] and
                 path.resolve(strict=True).is_relative_to(root.resolve()), "Extracted symlink differs: " + name)
    info = (root / MANIFEST).lstat()
    need(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o644 and
         (root / MANIFEST).read_bytes() == manifest_bytes, "Extracted manifest identity differs")


class Recorder:
    def __init__(self, output, report, environment):
        self.output, self.report, self.environment = output, report, environment
        self.logs = output / "command logs"
        self.logs.mkdir()
        self.report_path = output / "runtime-validation.json"

    def save(self):
        save(self.report_path, self.report)

    def check(self, name, condition, detail):
        self.report["checks"].append({"name": name, "status": "PASS" if condition else "FAIL", "detail": detail})
        self.save()
        need(condition, name + ": " + detail)

    def run(self, name, command, *, cwd, timeout, stdin=None, environment=None, inputs=()):
        need(re.fullmatch(r"[a-z0-9-]+", name) is not None and
             all(row["name"] != name for row in self.report["commands"]), "Duplicate/invalid command label")
        argv = [str(value) for value in command]
        need(argv and Path(argv[0]).is_absolute(), "Execution requires an absolute program path")
        env = dict(self.environment if environment is None else environment)
        need(env.get("PATH") == "" and not any(key.startswith(("LD_", "DYLD_", "CMOTIVE_")) or
             key in {"PARROT_RUNTIME", "ICU_DATA", "OPENSSL_CONF", "OPENSSL_CONF_INCLUDE", "OPENSSL_MODULES"}
             for key in env), "Execution environment contains a loader/application override")
        stdout_path, stderr_path = self.logs / (name + ".stdout"), self.logs / (name + ".stderr")
        row = {"name": name, "argv": argv, "cwd": str(cwd), "environment": env,
               "timeout_seconds": timeout, "status": "RUNNING",
               "program_sha256_before": digest(Path(argv[0]).resolve(strict=True)),
               "inputs": {str(path): {"sha256": digest(path), "bytes": Path(path).stat().st_size} for path in inputs},
               "stdin": {"path": str(stdin), "sha256": digest(stdin), "bytes": Path(stdin).stat().st_size} if stdin else None,
               "stdout": str(stdout_path.relative_to(self.output)), "stderr": str(stderr_path.relative_to(self.output))}
        self.report["commands"].append(row)
        self.save()
        begin, process = time.monotonic(), None
        with contextlib.ExitStack() as stack:
            source = stack.enter_context(Path(stdin).open("rb")) if stdin else subprocess.DEVNULL
            out = stack.enter_context(stdout_path.open("xb"))
            err = stack.enter_context(stderr_path.open("xb"))
            try:
                process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=source, stdout=out,
                                           stderr=err, start_new_session=True)
                while True:
                    if sum(os.fstat(stream.fileno()).st_size for stream in (out, err)) > LIMITS["command_output_bytes"]:
                        raise RuntimeError("Command output bound exceeded: " + name)
                    remaining = timeout - (time.monotonic() - begin)
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(argv, timeout)
                    try:
                        code = process.wait(timeout=min(0.05, remaining))
                        break
                    except subprocess.TimeoutExpired:
                        continue
                row.update(exit_status=code, status="COMPLETED" if code == 0 else "FAILED")
            except BaseException as error:
                row.update(status="FAILED", error_type=type(error).__name__, error=str(error))
                if process is not None and process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=2)
                row["exit_status"] = process.returncode if process is not None else None
                raise
            finally:
                out.flush(); err.flush()
                row.update(elapsed_seconds=time.monotonic() - begin,
                           stdout_sha256=digest(stdout_path), stderr_sha256=digest(stderr_path),
                           stdout_bytes=stdout_path.stat().st_size, stderr_bytes=stderr_path.stat().st_size,
                           program_sha256_after=digest(Path(argv[0]).resolve(strict=True)))
                self.save()
        need(row["stdout_bytes"] + row["stderr_bytes"] <= LIMITS["command_output_bytes"], "Command output bound exceeded")
        need(row["program_sha256_before"] == row["program_sha256_after"], "Executed program changed")
        need(all(digest(path) == value["sha256"] for path, value in row["inputs"].items()), "Command input changed")
        return subprocess.CompletedProcess(argv, code, stdout_path.read_bytes(), stderr_path.read_bytes())


@contextlib.contextmanager
def scoped_environment(environment):
    before = dict(os.environ)
    os.environ.clear(); os.environ.update(environment)
    try:
        yield
    finally:
        os.environ.clear(); os.environ.update(before)


def audit_loader(native, recorder, root, vm, compiler):
    """Keep the trusted utility's checks/argv/deadlines while retaining raw logs."""
    original = native.subprocess
    count = 0

    class CapturedSubprocess:
        def __getattr__(self, name):
            return getattr(original, name)

        def run(self, command, **kwargs):
            nonlocal count
            need(set(kwargs) == {"env", "cwd", "capture_output", "text", "timeout"} and
                 kwargs["capture_output"] is True and kwargs["text"] is True and
                 kwargs["timeout"] == LIMITS["loader_seconds"], "Trusted loader invocation contract changed")
            count += 1
            need(count <= LIMITS["loader_commands"], "Loader command bound exceeded")
            result = recorder.run("loader-" + str(count), command, cwd=kwargs["cwd"],
                                  timeout=kwargs["timeout"], environment=kwargs["env"], inputs=(Path(command[-1]),))
            return subprocess.CompletedProcess(result.args, result.returncode,
                                               result.stdout.decode("utf-8"), result.stderr.decode("utf-8"))

    native.subprocess = CapturedSubprocess()
    try:
        with scoped_environment(recorder.environment):
            result = native.audit_linux_runtime(root, [vm, compiler])
    finally:
        native.subprocess = original
    save(recorder.output / "private-loader-resolution.json", result)
    return {"report": "private-loader-resolution.json", "sha256": digest(recorder.output / "private-loader-resolution.json"),
            "objects": len(result["objects"]), "recorded_loader_commands": count,
            "scope": "Relocated interpreter commands and private runtime libraries; no Apache server/MPM claim"}


def exercise(native, recorder, root):
    work = recorder.output / "isolated working directory"
    copied = recorder.output / "header free inputs"
    images = recorder.output / "freshly compiled images"
    fixtures = recorder.output / "binary fixtures"
    for directory in (work, copied, images, fixtures):
        directory.mkdir()
    vm, compiler = root / "bin/CMotive", root / "bin/CMotiveBCC"
    for label, program in (("vm", vm), ("compiler", compiler)):
        result = recorder.run("relocated-" + label + "-version", [program, "--version"],
                              cwd=work, timeout=LIMITS["version_seconds"])
        text = result.stdout.decode("utf-8")
        recorder.check(label + "-version", result.returncode == 0 and not result.stderr and
                       VERSION in text and "Parrot" in text and "EXZ format 2" in text and
                       re.findall(r"\bmodule ABI (\d+)\b", text) == [str(ABI)],
                       "Actual relocated command reports the development version, container and module ABI")
    sources = native.dependency_sources(root)
    inventory = native.private_runtime_inventory(root, sources)
    save(recorder.output / "private-source-inventory.json", sources)
    save(recorder.output / "private-runtime-inventory.json", inventory)
    recorder.report["private_runtime"] = audit_loader(native, recorder, root, vm, compiler)
    recorder.save()
    sys_library = copied / "Sys.exz"
    shutil.copy2(root / "stdlib/Sys.exz", sys_library)
    recorder.check("copied-sys-library", digest(sys_library) == digest(root / "stdlib/Sys.exz") and
                   native.exz_identity(sys_library)["kind"] == "library", "Copied linked Sys image has exact packaged bytes and library kind")
    empty = fixtures / "empty body.bin"
    body = fixtures / "all byte values across chunk boundary.bin"
    empty.write_bytes(b"")
    payload = bytes(range(256)) * 33 + b"\x00\xffCMotive\r\n\x80end\x00"
    body.write_bytes(payload)

    def backend(label, image):
        recorder.check(label + "-image-kind", native.exz_identity(image)["kind"] == "executable",
                       "Backend demo is an executable EXZ container")
        for sink in ("console", "file"):
            arguments = [vm, image]
            log = work / (label + " application.log")
            if sink == "file":
                need(not log.exists(), "Application log unexpectedly exists")
                arguments += ["--", log]
            result = recorder.run(label + "-" + sink, arguments, cwd=work,
                                  timeout=LIMITS["vm_seconds"], inputs=(image,))
            expected_error = BACKEND_LOG if sink == "console" else b""
            recorder.check(label + "-" + sink + "-output",
                           result.returncode == 0 and result.stdout == BACKEND_OUTPUT and result.stderr == expected_error,
                           "Exact XML/regex/NFC output and selected log stream")
            if sink == "file":
                recorder.check(label + "-file-log", log.is_file() and log.read_bytes() == BACKEND_LOG,
                               "Exact two application log records in the requested file")

    def echo(label, image):
        recorder.check(label + "-image-kind", native.exz_identity(image)["kind"] == "executable",
                       "Echo handler is an executable EXZ container")
        for name, source, expected in (("empty", empty, b""), ("binary", body, payload)):
            result = recorder.run(label + "-" + name, [vm, image], cwd=work,
                                  timeout=LIMITS["vm_seconds"], stdin=source, inputs=(image, source))
            recorder.check(label + "-" + name + "-response", result.returncode == 0 and
                           result.stdout == ECHO_HEADER + expected and not result.stderr,
                           "Exact header plus counted binary stdin bytes; no request-server claim")

    backend("prebuilt-backend", root / "examples/phase2-backend-demo.exz")
    echo("prebuilt-apache-echo", root / "examples/apache-echo.exz")
    for name, invoke in (("phase2-backend-demo", backend), ("apache-echo", echo)):
        source = copied / (name + ".CMOT")
        shutil.copy2(root / "examples" / source.name, source)
        text = source.read_text(encoding="utf-8")
        need(not re.search(r"(?im)^\s*#?\s*include\b", text), "Example is not header-free")
        output = images / (name + ".exz")
        result = recorder.run("compile-" + name, [compiler, source, "--link", sys_library, "-o", output],
                              cwd=work, timeout=LIMITS["compile_seconds"], inputs=(source, sys_library))
        recorder.check("compile-" + name, result.returncode == 0 and not result.stderr and output.is_file(),
                       "Actual relocated compiler created an EXZ using the copied Sys library and no include flags")
        invoke("fresh-" + name, output)
    recorder.report["generated_files"] = {
        str(path.relative_to(recorder.output)): {"sha256": digest(path), "bytes": path.stat().st_size,
                                               "mode": stat.S_IMODE(path.stat().st_mode)}
        for directory in (work, copied, images, fixtures) for path in sorted(directory.rglob("*")) if path.is_file()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--archive-sha256", required=True, help="Expected identity reported by the development packager")
    parser.add_argument("--output-dir", type=Path, required=True, help="New retained directory outside the product tree")
    parser.add_argument("--native-helper", type=Path, required=True, help="Trusted canonical tools/native_evidence.py, never a subject-archive helper")
    parser.add_argument("--native-helper-sha256", required=True)
    args = parser.parse_args()
    archive_path, helper = args.archive.absolute(), args.native_helper.absolute()
    output = args.output_dir.absolute()
    product = helper.resolve(strict=True).parents[1]
    need(not output.resolve().is_relative_to(product), "Validation output must be outside the canonical product tree")
    need(not output.exists(), "Output directory already exists; preserve it and select a new path")
    output.mkdir(mode=0o700, parents=True)
    report = {"format": 1, "schema": "cmotive-development-runtime-validation", "status": "RUNNING",
              "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "production_ready": False, "release_gate_promoted": False, "qualification_credit": False,
              "scope": "Bounded DEVELOPMENT runtime archive integrity, relocation and example execution",
              "limitations": ["No formal release SHA256SUMS or release-gate promotion",
                              "No fresh provider build, sanitizer, race or whole-product qualification",
                              "Apache echo means interpreter handler stdin/stdout behavior, not an Apache server/MPM run"],
              "limits": LIMITS, "commands": [], "checks": [], "archive": {"path": str(archive_path)},
              "helper": {"path": str(helper)}, "validator": {"path": str(Path(__file__).resolve())}}
    path = output / "runtime-validation.json"
    save(path, report)
    started, archive = time.monotonic(), None
    try:
        need(valid_digest(args.archive_sha256) and valid_digest(args.native_helper_sha256), "Expected hashes must be lowercase SHA-256")
        need(archive_path.stat().st_size <= LIMITS["archive_bytes"], "Archive input size bound exceeded")
        archive_identity = stable(archive_path.lstat())
        measured_archive, measured_helper = digest(archive_path), digest(helper)
        need(measured_archive == args.archive_sha256, "Archive identity differs from requested package")
        need(measured_helper == args.native_helper_sha256, "Trusted native helper identity differs")
        self_path = Path(__file__).resolve()
        report["archive"].update(sha256=measured_archive, bytes=archive_path.stat().st_size)
        report["helper"]["sha256"] = measured_helper
        report["validator"]["sha256"] = digest(self_path)
        shutil.copy2(helper, output / "native_evidence.reviewed.py")
        shutil.copy2(self_path, output / "validate_phase2_runtime.executed.py")
        spec = importlib.util.spec_from_file_location("cmotive_development_runtime_native_helper", helper)
        native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(native)
        report["host"] = native.host_identity()
        need(report["host"]["system"] == "Linux" and report["host"]["architecture"] == "x86_64",
             "This bounded development runtime validation targets the supplied Linux x86_64 profile")
        archive = Archive(archive_path)
        prefix, manifest, raw, directories = load_manifest(archive)
        relocated_parent = output / "relocated runtime with spaces café"
        relocated_parent.mkdir()
        extracted = relocated_parent / prefix
        need(str(extracted.resolve()) != manifest.get("original_project_root"), "Runtime must actually be relocated")
        report["archive"].update(format=archive.kind, members=len(archive.members), manifest_sha256=hashlib.sha256(raw).hexdigest())
        report["extraction"] = {"root": str(extracted), "directory_mode_policy": "Implicit directories created as 0755; file/link modes must equal manifest", "status": "RUNNING"}
        save(path, report)
        verified = extract_verified(archive, extracted, prefix, manifest, raw, directories)
        archive.close(); archive = None
        need(stable(archive_path.lstat()) == archive_identity and digest(archive_path) == measured_archive,
             "Archive changed during verification/extraction")
        save(output / "verified-runtime-members.json", verified)
        report["extraction"].update(status="PASS", verified_members=len(verified) + 1)
        env = native.clean_loader_environment({"PATH": "", "LANG": "C", "LC_ALL": "C", "TZ": "UTC",
                                               "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        recorder = Recorder(output, report, env)
        recorder.save()
        exercise(native, recorder, extracted)
        verify_extracted(extracted, manifest, raw)
        recorder.check("packaged-files-unchanged", True, "Every extracted member still matches original bytes, type, mode and target")
        need(digest(helper) == measured_helper and digest(self_path) == report["validator"]["sha256"], "Validation helper changed during execution")
        need(stable(archive_path.lstat()) == archive_identity and digest(archive_path) == measured_archive,
             "Archive changed during runtime execution")
        report.update(status="DEVELOPMENT_RUNTIME_VALIDATION_PASS_NOT_PRODUCTION",
                      archive_identity_unchanged=True, helper_identity_unchanged=True, extracted_identity_unchanged=True)
    except BaseException as error:
        report.update(status="DEVELOPMENT_RUNTIME_VALIDATION_FAILED", error_type=type(error).__name__,
                      error=str(error), traceback=traceback.format_exc())
        (output / "failure.traceback.txt").write_text(report["traceback"], encoding="utf-8")
        print(report["traceback"], file=sys.stderr, flush=True)
    finally:
        if archive is not None:
            archive.close()
        report["elapsed_seconds"] = time.monotonic() - started
        save(path, report)
    print(json.dumps({"status": report["status"], "report": str(path), "production_ready": False}, indent=2), flush=True)
    return 0 if report["status"] == "DEVELOPMENT_RUNTIME_VALIDATION_PASS_NOT_PRODUCTION" else 1


if __name__ == "__main__":
    raise SystemExit(main())
