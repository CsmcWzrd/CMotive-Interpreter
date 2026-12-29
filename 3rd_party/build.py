#!/usr/bin/env python3
"""Fetch pinned upstream archives explicitly, then build the network SDK offline.

No runtime component performs downloads. Ordinary HTTPS, certificate checks and
the caller's existing network policy are preserved. The existing x86-64
recipe also has an opt-in, not-yet-qualified native Linux AArch64 route.
AArch64 must use native build tools, never the locked x86-64 wheels.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import tarfile
import tempfile
import shlex
import subprocess
import sys
import time
import zipfile
import curl_patch
import backend_providers

BASE = Path(__file__).resolve().parent


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact(item, online):
    target = BASE / "downloads" / item["filename"]
    if target.is_file():
        if sha256(target) != item["sha256"]:
            raise SystemExit("Cached artifact SHA256 mismatch: " + str(target))
        return target
    if not online:
        raise SystemExit("Offline source archive missing: " + str(target) + "; run build.py --fetch while network access is available")
    partial = target.with_name(target.name + ".partial")
    headers = BASE / "provenance" / (target.name + ".headers")
    stderr = BASE / "provenance" / (target.name + ".download.log")
    command = ["curl", "--fail-with-body", "--location", "--connect-timeout", "15", "--max-time", "240",
               "--proto", "=https", "--proto-redir", "=https", "--dump-header", str(headers),
               "--output", str(partial), item["url"]]
    with stderr.open("wb") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    measured = sha256(partial) if partial.exists() else None
    receipt = {"command": command, "url": item["url"], "expected_sha256": item["sha256"],
               "sha256": measured, "exit_status": result.returncode,
               "digest_verified": measured == item["sha256"]}
    (BASE / "provenance" / (target.name + ".fetch.json")).write_text(json.dumps(receipt, indent=2) + "\n")
    if result.returncode or measured != item["sha256"]:
        raise SystemExit("Upstream fetch or SHA256 verification failed; retained receipt: " + str(stderr))
    partial.replace(target)
    return target


def prepare_tools(lock, online):
    for item in lock["build_tools"]:
        archive = artifact(item, online)
        name = "cmake" if archive.name.startswith("cmake-") else "patchelf"
        destination = BASE / "tools" / name
        destination.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as package:
            for member in package.namelist():
                if member.startswith("/") or ".." in Path(member).parts:
                    raise SystemExit("Unsafe path in verified build-tool wheel")
            package.extractall(destination)
        if name == "cmake":
            for executable in (destination / "cmake/data/bin").iterdir():
                executable.chmod(0o755)
        else:
            matches = [path for path in destination.rglob("patchelf") if path.is_file()]
            if len(matches) != 1:
                raise SystemExit("Unexpected patchelf wheel layout")
            matches[0].chmod(0o755)



NATIVE_TOOLS_ENV = "CMOTIVE_NATIVE_BUILD_TOOL_RECEIPT"
ELF_MACHINES = {"i386": (3, 1), "i486": (3, 1), "i586": (3, 1), "i686": (3, 1),
                "x86": (3, 1), "x86_64": (62, 2), "amd64": (62, 2),
                "armv6l": (40, 1), "armv7l": (40, 1), "armv8l": (40, 1),
                "arm": (40, 1), "arm32": (40, 1), "armhf": (40, 1), "armel": (40, 1), "armv7hl": (40, 1),
                "aarch64": (183, 2), "arm64": (183, 2)}


def native_tool_machine():
    machine = ELF_MACHINES.get(platform.machine().lower())
    if platform.system() != "Linux" or not machine or struct.calcsize("P") != machine[1] * 4:
        raise RuntimeError("Native build-tool preparation needs a supported native Linux x86/ARM shell.")
    return machine


def check_native_elf(path):
    with Path(path).open("rb") as f:
        h = f.read(20)
    if (len(h) < 20 or h[:4] != b"\x7fELF" or h[4] not in (1, 2) or h[5] not in (1, 2)
        or (int.from_bytes(h[18:20], "little" if h[5] == 1 else "big"), h[4]) != native_tool_machine()):
        raise RuntimeError("Build tool is not a matching native ELF binary: " + str(path))


def selected_tool(base, name):
    """Resolve only a locked wheel or a receipt-bound explicit native tool."""
    base = Path(base).resolve()
    if name not in ("cmake", "ctest", "patchelf"):
        raise ValueError("Unknown build tool")
    receipt = os.environ.get(NATIVE_TOOLS_ENV)
    if receipt:
        path = Path(receipt).resolve(strict=True)
        if not path.is_relative_to(base / "build") or path.name != "host-tools.json":
            raise RuntimeError("Native build-tool receipt is outside the private build tree")
        record = json.loads(path.read_text())
        if record.get("status") != "PASS" or record.get("machine") != list(native_tool_machine()):
            raise RuntimeError("Native build-tool receipt is incomplete or wrong-machine")
        tool = record.get("tools", {}).get(name)
        if not isinstance(tool, dict):
            raise RuntimeError("Native build-tool receipt is missing " + name)
        binary = Path(tool["path"])
        if not binary.is_absolute() or not binary.is_file() or sha256(binary) != tool["sha256"]:
            raise RuntimeError("Native build-tool identity changed: " + name)
        if name == "patchelf" and not binary.resolve().is_relative_to(path.parent):
            raise RuntimeError("Source-built patchelf escaped its private build directory")
        check_native_elf(binary)
        return binary
    if name in ("cmake", "ctest"):
        return base / "tools/cmake/cmake/data/bin" / name
    rows = [p for p in (base / "tools/patchelf").rglob("patchelf") if p.is_file()]
    if len(rows) != 1:
        raise RuntimeError("Verified patchelf build tool is unavailable")
    return rows[0]


def compiler_argv(value, role):
    argv = shlex.split(value)
    if not argv:
        raise RuntimeError("Empty native compiler invocation: " + role)
    binary = shutil.which(argv[0])
    if not binary:
        raise RuntimeError("Cannot find native compiler: " + role + ": " + argv[0])
    # Preserve the invocation basename (e.g. clang++ vs clang); it can
    # select driver behavior even when both names resolve to the same ELF.
    argv[0] = str(Path(binary).absolute())
    return argv


def preflight_native_compilers():
    """Measure actual C/C++ outputs before source builds, never infer target
    architecture from the compiler executable name or a successful configure.
    """
    from relocate import native_profile, check_elf
    profile = native_profile()
    (BASE / "build").mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="native-compiler-preflight-", dir=BASE / "build"))
    receipt = run / "compiler-preflight.json"
    data = {"format": 1, "status": "RUNNING", "production_ready": False,
            "scope": "Native C and C++ compiler/ELF execution preflight only",
            "profile": profile, "compilers": {}, "commands": []}
    def save():
        temporary = receipt.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2) + "\n")
        temporary.replace(receipt)
    save()
    print("Native compiler preflight receipt: " + str(receipt), flush=True)
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LD_", "DYLD_"))}
    env.update(LANG="C", LC_ALL="C")
    def command(argv):
        argv = list(map(str, argv)); log = run / f"{len(data['commands']):02d}.log"
        row = {"argv": argv, "log": str(log), "exit": None}
        data["commands"].append(row); save()
        with log.open("wb") as output:
            result = subprocess.run(argv, cwd=run, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=120)
        row.update(exit=result.returncode, log_sha256=sha256(log)); save()
        if result.returncode:
            raise RuntimeError("Native compiler preflight command failed: " + str(log))
        return log.read_text(errors="replace").strip()
    sources = {
        "CC": ("cc", "c", "c11", '#include <stdio.h>\n#include <limits.h>\n'
               'int main(void){printf("CMOTIVE_NATIVE_C %zu %d\\n",sizeof(void *),CHAR_BIT);return 0;}\n',
               "CMOTIVE_NATIVE_C"),
        "CXX": ("c++", "cc", "c++17", '#include <iostream>\n#include <string>\n#include <climits>\n'
                'int main(){std::string s="CMOTIVE_NATIVE_CXX";std::cout<<s<<" "<<sizeof(void*)<<" "<<CHAR_BIT<<"\\n";}\n',
                "CMOTIVE_NATIVE_CXX"),
    }
    try:
        for role, (fallback, extension, standard, source_text, label) in sources.items():
            argv = compiler_argv(env.get(role, fallback), role)
            compiler_target = str(Path(argv[0]).resolve(strict=True))
            compiler_hash = sha256(Path(argv[0]))
            version = command([*argv, "--version"])
            source = run / (role.lower() + "." + extension)
            source.write_text(source_text)
            executable = run / (role.lower() + "-probe")
            command([*argv, "-std=" + standard, source, "-o", executable])
            object_header = check_elf(executable, profile)
            output = command([executable])
            expected = f"{label} {profile['class'] * 4} 8"
            if output != expected:
                raise RuntimeError("Native compiler preflight execution result differs: " + role)
            if str(Path(argv[0]).resolve(strict=True)) != compiler_target or sha256(Path(argv[0])) != compiler_hash:
                raise RuntimeError("Native compiler changed during preflight: " + role)
            data["compilers"][role] = {"argv": argv, "resolved_executable": compiler_target, "executable_sha256": compiler_hash,
                "version": version.splitlines()[0], "source_sha256": sha256(source),
                "probe_sha256": sha256(executable), "probe_elf_header": object_header, "probe_output": output}
            save()
        data["status"] = "PASS"; save()
        return receipt, data
    except BaseException as error:
        data.update(status="FAIL", error=str(error)); save()
        raise


def verify_compiler_binding(record):
    for role in ("CC", "CXX"):
        bound = record["compilers"][role]
        argv = bound["argv"]
        if (shlex.split(os.environ.get(role, "")) != argv or
                str(Path(argv[0]).resolve(strict=True)) != bound["resolved_executable"] or
                sha256(Path(argv[0])) != bound["executable_sha256"]):
            raise RuntimeError("Native compiler binding changed after preflight: " + role)


def prepare_native_tools(lock, online, cmake_executable=None):
    """Opt-in native build tools; provider and release qualification stay separate."""
    machine = native_tool_machine()
    run = Path(tempfile.mkdtemp(prefix="native-host-tools-", dir=BASE / "build"))
    receipt = run / "host-tools.json"
    data = {"format": 1, "status": "RUNNING", "production_ready": False,
            "scope": "Native host build tools only, not the full provider SDK",
            "machine": list(machine), "tools": {}, "commands": []}
    def save():
        temp = receipt.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2) + "\n")
        temp.replace(receipt)
    save()
    print("Native host-tools receipt: " + str(receipt), flush=True)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("LD_", "DYLD_"))}
    env.update(LANG="C", LC_ALL="C")
    def command(argv, cwd=run):
        argv=list(map(str,argv)); log=run / f"{len(data['commands']):02d}.log"
        row={"argv":argv, "cwd":str(cwd), "log":str(log), "exit":None}
        data["commands"].append(row); save()
        with log.open("wb") as out:
            p=subprocess.run(argv,cwd=cwd,env=env,stdout=out,stderr=subprocess.STDOUT)
        row.update(exit=p.returncode,log_sha256=sha256(log));save()
        if p.returncode:
            raise RuntimeError("Native build-tool command failed; see " + str(log))
        return log.read_text(errors="replace").strip()
    def locate(name):
        resolved=shutil.which(str(name))
        if not resolved:
            raise RuntimeError("Cannot find native build tool: " + str(name))
        path=Path(resolved).resolve(strict=True)
        check_native_elf(path)
        return path
    try:
        cmake=locate(cmake_executable or "cmake");ctest=locate(cmake.with_name("ctest"))
        versions=[]
        for name, binary in (("cmake",cmake),("ctest",ctest)):
            output=command([binary,"--version"])
            parsed=re.fullmatch(name+r" version (\d+)\.(\d+)\.(\d+)(?:[-+].*)?",output.splitlines()[0])
            if not parsed or tuple(map(int,parsed.groups()))<(3,21,0):
                raise RuntimeError("Native CMake/CTest 3.21+ is required")
            versions.append(parsed.groups())
            data["tools"][name]={"path":str(binary),"sha256":sha256(binary),"version":output.splitlines()[0]}
        if versions[0]!=versions[1]:
            raise RuntimeError("CMake and CTest versions differ")
        sources=[x for x in lock.get("build_tool_sources",[]) if x.get("filename")=="patchelf-0.19.3.0.tar.gz"]
        if len(sources)!=1:
            raise RuntimeError("Missing locked patchelf source archive")
        archive=artifact(sources[0],online)
        src=run/"source";src.mkdir()
        with tarfile.open(archive,"r:*") as t:
            t.extractall(src,filter="data")
        upstream=src/"patchelf-0.19.3.0/src/patchelf-upstream"
        if (upstream/"version").read_text().strip()!="0.19.3":
            raise RuntimeError("Unexpected upstream patchelf version")
        data["source"]={"archive":str(archive),"sha256":sha256(archive),"upstream_version":"0.19.3"}
        cxx=shlex.split(env.get("CXX","c++"));cc=shlex.split(env.get("CC","cc"))
        if not cxx or not cc:
            raise RuntimeError("Empty native compiler invocation")
        cxx[0]=str(locate(cxx[0]));cc[0]=str(locate(cc[0]))
        for role, argv in (("cxx",cxx),("cc",cc)):
            data[role]={"invocation":argv,"sha256":sha256(Path(argv[0])),"version":command([*argv,"--version"]).splitlines()[0]}
        patcher=run/"patchelf"
        # Same large-file and C++17 flags as upstream Makefile.am. Do not
        # force a 4-KiB default page size on ARM64 or other ELF machines.
        command([*cxx,"-std=c++17","-O2","-D_FILE_OFFSET_BITS=64",'-DPACKAGE_STRING="patchelf 0.19.3"',
                 upstream/"src/patchelf.cc","-o",patcher])
        check_native_elf(patcher)
        if command([patcher,"--version"])!="patchelf 0.19.3":
            raise RuntimeError("Source-built patchelf version did not match")
        data["tools"]["patchelf"]={"path":str(patcher),"sha256":sha256(patcher),"version":"patchelf 0.19.3"}
        original=run/"original SDK";(original/"lib").mkdir(parents=True);(original/"bin").mkdir()
        lib_source=run/"fixture.c";exe_source=run/"main.c"
        lib_source.write_text("int cmotive_fixture(void) { return 42; }\n")
        exe_source.write_text("#include <stdio.h>\nextern int cmotive_fixture(void);\n"
                              'int main(void){int n=cmotive_fixture();printf("%d\\n",n);return n!=42;}\n')
        lib=original/"lib/libcmotive_host_tools_fixture.so.1";exe=original/"bin/check"
        command([*cc,"-shared","-fPIC",lib_source,"-Wl,-soname,"+lib.name,"-o",lib])
        command([*cc,exe_source,"-L"+str(lib.parent),"-l:"+lib.name,"-Wl,-rpath,"+str(lib.parent),"-o",exe])
        check_native_elf(exe);check_native_elf(lib)
        if command([exe])!="42":
            raise RuntimeError("Original native fixture did not execute")
        command([patcher,"--set-rpath","$ORIGIN/../lib",exe])
        command([patcher,"--set-rpath","$ORIGIN",lib])
        if command([patcher,"--print-rpath",exe])!="$ORIGIN/../lib" or command([patcher,"--print-rpath",lib])!="$ORIGIN":
            raise RuntimeError("Native source-built patcher produced incorrect RUNPATH")
        moved=run/"relocated SDK with spaces";original.rename(moved)
        if command([moved/"bin/check"])!="42":
            raise RuntimeError("Relocated native fixture did not execute")
        data.update(status="PASS",relocated_fixture=True)
        save()
        return receipt
    except BaseException as error:
        data.update(status="FAIL",error=str(error));save()
        raise

def atomic_receipt(path, record):
    fd, temporary = tempfile.mkstemp(prefix=".source-build-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as output:
            json.dump(record, output, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def claim_fresh_source_build(lock):
    """One source build per checkout. Retain interrupted/failed state, never
    erase or silently reuse generated provider inputs, outputs, or receipts.
    A caller who needs another build uses a new isolated source directory.
    """
    for name in ("sources", "install", "tools", "logs", "test-state"):
        path = BASE / name
        if path.is_symlink() or (path.exists() and (not path.is_dir() or any(path.iterdir()))):
            raise RuntimeError("Source build requires a fresh checkout; existing generated path: " + str(path))
    build = BASE / "build"
    if build.is_symlink() or not build.is_dir():
        raise RuntimeError("Source build directory is not a real directory")
    for path in build.iterdir():
        if path.is_symlink() or not path.is_dir() or not path.name.startswith(
                ("native-host-tools-", "native-compiler-preflight-")):
            raise RuntimeError("Source build requires a fresh checkout; existing build output: " + str(path))
    provenance = BASE / "provenance"
    if provenance.is_symlink() or not provenance.is_dir():
        raise RuntimeError("Source build provenance is not a real directory")
    # Offline-fetch receipts are input acquisition only. No generated product
    # or historical provider command receipts are accepted as a fresh start.
    names = {row["filename"] for key in ("libraries", "build_tools", "build_tool_sources") for row in lock.get(key, [])}
    permitted = {name + suffix for name in names for suffix in (".json", ".headers", ".download.log", ".fetch.json")}
    for path in provenance.iterdir():
        if path.name not in permitted or path.is_symlink() or not path.is_file():
            raise RuntimeError("Source build requires a fresh checkout; existing provenance: " + str(path))
    owner = provenance / "source-build-owner.json"
    record = {"format": 1, "claim": "FRESH_SOURCE_BUILD_CLAIMED", "pid": os.getpid(),
              "started_unix": time.time(), "private_source_root": str(BASE.resolve())}
    # The claim is never removed, even after failure or interruption. Two
    # invocations racing the inventory check cannot both acquire ownership.
    try:
        fd = os.open(owner, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise RuntimeError("Source build already claimed; use a fresh checkout: " + str(owner)) from None
    with os.fdopen(fd, "w") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    return {"path": "provenance/source-build-owner.json", "sha256": sha256(owner)}


def fetch_locked_sources(lock, online):
    for item in lock["libraries"]:
        archive = artifact(item, online)
        # The native recipe consumes the successful fetch receipt for ng*.
        receipt = {**item, "name": item["filename"], "bytes": archive.stat().st_size,
                   "exit_status": 0, "digest_verified": True, "cache_sha256_verified": True}
        atomic_receipt(BASE / "provenance" / (item["filename"] + ".json"), receipt)
    for item in lock.get("build_tool_sources", []):
        artifact(item, online)


def run_claimed_source_build(lock, args):
    owner = claim_fresh_source_build(lock)
    path = BASE / "provenance/source-build.json"
    record = {"format": 1, "mode": "source-build", "status": "RUNNING",
              "fresh_owner": owner, "fresh_source_build_commands_executed": False,
              "production_ready": False, "started_unix": time.time(),
              "private_source_root": str(BASE.resolve())}
    atomic_receipt(path, record)
    try:
        code = execute_source_build(lock, args, owner)
        if code == 0:
            completed = json.loads(path.read_text())
            if completed.get("status") != "PASS" or completed.get("fresh_owner") != owner:
                raise RuntimeError("Source build returned success without a complete bound receipt")
            return 0
        record.update(status="FAIL", exit_status=code, error="Source build command failed; see retained logs",
                      partial_commands_may_have_executed=True)
        atomic_receipt(path, record)
        return code
    except BaseException as error:
        record.update(status="FAIL", exit_status=1, error=str(error), partial_commands_may_have_executed=True)
        atomic_receipt(path, record)
        raise


def check_provider_target(lock, profile, args):
    target, observed = backend_providers.native_target(lock, profile)
    if target == 'linux-aarch64' and not (args.native_build_tools or args.fetch_only or args.audit_sdk):
        raise RuntimeError('Native Linux AArch64 provider source builds require --native-build-tools (never x64 wheels)')
    return target, observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="allow exact pinned HTTPS source/build-tool downloads")
    parser.add_argument("--fetch-only", action="store_true", help="retrieve and verify artifacts without compiling")
    parser.add_argument("--audit-sdk", type=Path, help="audit a supplied SDK, recording prebuilt-SDK mode without claiming a fresh build")
    parser.add_argument("--native-build-tools", action="store_true", help="experimental: explicit native CMake/CTest and source-built patchelf instead of x64 wheels")
    parser.add_argument("--prepare-native-tools-only", action="store_true", help="prepare and test native host tools; do not build providers")
    parser.add_argument("--cmake-executable", type=Path, help="native CMake executable, with adjacent matching CTest")
    parser.add_argument("--check-native-compilers-only", action="store_true", help="compile and execute native C/C++ ELF probes without obtaining or building providers")
    parser.add_argument("--cc", help="explicit C compiler executable; otherwise use CC or cc")
    parser.add_argument("--cxx", help="explicit C++ compiler executable; otherwise use CXX or c++")
    args = parser.parse_args()
    if args.cc:
        os.environ["CC"] = shlex.quote(args.cc)
    if args.cxx:
        os.environ["CXX"] = shlex.quote(args.cxx)
    if args.check_native_compilers_only:
        if args.fetch or args.fetch_only or args.audit_sdk or args.native_build_tools or args.prepare_native_tools_only or args.cmake_executable:
            parser.error("Native compiler preflight-only mode cannot be combined with fetch, audit or native-tools modes")
        preflight_native_compilers()
        return 0
    os.environ.pop(NATIVE_TOOLS_ENV, None)
    if (args.native_build_tools and args.prepare_native_tools_only) or (args.cmake_executable and not (args.native_build_tools or args.prepare_native_tools_only)) or (args.fetch_only and (args.native_build_tools or args.prepare_native_tools_only)) or (args.audit_sdk and (args.native_build_tools or args.prepare_native_tools_only)):
        parser.error("Native tool preparation is separate from fetch-only or SDK audit; choose an explicit native tool mode")
    lock = json.loads((BASE / "lock.json").read_text())
    if not args.prepare_native_tools_only:
        profile, _ = backend_providers.contract(BASE)
        target, observed = check_provider_target(lock, profile, args)
        if target == 'linux-aarch64':
            print('EXPERIMENTAL NATIVE AARCH64 PROVIDER SDK: source build and qualification required; no x64 wheel execution.', flush=True)
    for name in ("downloads", "sources", "build", "install", "licenses", "provenance", "logs"):
        (BASE / name).mkdir(exist_ok=True)
    if args.prepare_native_tools_only:
        prepare_native_tools(lock,args.fetch,args.cmake_executable)
        return 0
    if args.audit_sdk:
        curl_patch.verify_sdk(BASE, args.audit_sdk)
        backend_providers.verify_sdk(BASE, args.audit_sdk)
        report = {"mode": "prebuilt-sdk", "sdk": str(args.audit_sdk.resolve()),
                  "fresh_source_build_performed": False, "qualification_limit": "Audit confirms this SDK's observed loader and capability state only"}
        (BASE / "provenance/prebuilt-sdk-mode.json").write_text(json.dumps(report, indent=2) + "\n")
        return subprocess.run([sys.executable, str(BASE / "relocate.py"), "--prefix", str(args.audit_sdk), "--audit-only"]).returncode
    if args.fetch_only:
        if (BASE / "provenance/source-build-owner.json").exists():
            raise RuntimeError("Source build already claimed; fetch in a fresh checkout")
        # Fetch-only never expands tools into generated output directories.
        fetch_locked_sources(lock, True)
        if target == 'linux-x86_64':
            for item in lock["build_tools"]:
                artifact(item, True)
        print("Locked native-target source/build-tool inputs are present and SHA256-verified")
        return 0
    return run_claimed_source_build(lock, args)


def execute_source_build(lock, args, owner):
    started = time.time()
    compiler_receipt, compiler_record = preflight_native_compilers()
    profile, _ = backend_providers.contract(BASE)
    target, native = check_provider_target(lock, profile, args)
    if compiler_record['profile'] != native:
        raise RuntimeError('Compiler preflight does not match provider native target')
    for role in ("CC", "CXX"):
        os.environ[role] = shlex.join(compiler_record["compilers"][role]["argv"])
    online = args.fetch
    fetch_locked_sources(lock, online)
    native_receipt = None
    if args.native_build_tools:
        native_receipt = prepare_native_tools(lock, online, args.cmake_executable)
        os.environ[NATIVE_TOOLS_ENV] = str(native_receipt)
    else:
        prepare_tools(lock, online)
    curl_patch.invalidate_sdk(BASE, BASE / "install")
    backend_providers.invalidate_sdk(BASE, BASE / "install")
    for name in lock["build_order"]:
        verify_compiler_binding(compiler_record)
        result = subprocess.run([sys.executable, str(BASE / "build_native.py"), name])
        if result.returncode:
            return result.returncode
    verify_compiler_binding(compiler_record)
    probe_command = shlex.split(os.environ["CC"]) + ["-std=c11", "-D_DEFAULT_SOURCE", "-Wall", "-Wextra", "-Werror",
                     "-I"+str(BASE / "install/include"), str(BASE / "runtime-feature-probe.c"),
                     "-L"+str(BASE / "install/lib"),
                     "-Wl,-rpath-link,"+str(BASE / "install/lib"),
                     "-lnetsnmp", "-lssh", "-lngtcp2", "-lnghttp3",
                     "-lnghttp2", "-lcurl", "-lssl", "-lcrypto", "-lz", "-lsqlite3", "-lm", "-pthread",
                     "-o", str(BASE / "install/bin/cmotive-network-probe")]
    with (BASE / "logs/runtime-feature-probe-build.log").open("wb") as log:
        probe_result = subprocess.run(probe_command, stdout=log, stderr=subprocess.STDOUT)
    (BASE / "provenance/runtime-feature-probe-build.json").write_text(
        json.dumps({"command": probe_command, "exit_status": probe_result.returncode}, indent=2) + "\n")
    if probe_result.returncode:
        return probe_result.returncode
    backend_probe_command = shlex.split(os.environ.get("CC", "cc")) + [
        "-std=c11", "-O2", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
        "-I" + str(BASE / "install/include"), "-I" + str(BASE / "install/include/libxml2"),
        str(BASE / "backend-feature-probe.c"), "-L" + str(BASE / "install/lib"),
        "-Wl,-rpath,$ORIGIN/../lib", "-lxml2", "-lpcre2-8", "-licuuc", "-licudata",
        "-lm", "-pthread", "-o", str(BASE / "install/bin/cmotive-backend-probe")]
    probe_env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    probe_env.update(LANG="C", LC_ALL="C")
    with (BASE / "logs/backend-feature-probe-build.log").open("wb") as log:
        backend_probe_result = subprocess.run(backend_probe_command, env=probe_env,
                                              stdout=log, stderr=subprocess.STDOUT)
    (BASE / "provenance/backend-feature-probe-build.json").write_text(json.dumps({
        "command": backend_probe_command, "exit_status": backend_probe_result.returncode,
        "environment_policy": "PATH/HOME plus LANG=C and LC_ALL=C; no loader overrides"}, indent=2) + "\n")
    if backend_probe_result.returncode:
        return backend_probe_result.returncode
    result = subprocess.run([sys.executable, str(BASE / "relocate.py")])
    if result.returncode:
        return result.returncode
    verify_compiler_binding(compiler_record)
    completed_backend = backend_providers.publish_sdk(BASE, BASE / "install")
    modified_curl = curl_patch.publish_sdk(BASE, BASE / "install")
    receipt = {"format": 1, "mode": "source-build", "status": "PASS",
               "fresh_owner": owner, "fresh_source_build_commands_executed": True,
               "production_ready": False, "private_source_root": str(BASE.resolve()),
               "target": platform.platform(), "provider_native_target": target, "build_tool_mode": "explicit-native-source-patchelf" if native_receipt else "locked-x64-wheels",
               "native_tool_preparation": {"path":str(native_receipt),"sha256":sha256(native_receipt)} if native_receipt else None,
               "native_compiler_preflight": {"path": str(compiler_receipt), "sha256": sha256(compiler_receipt),
                                             "profile": compiler_record["profile"], "unchanged_at_completion": True},
               "elapsed_seconds": round(time.time() - started, 2),
               "recipe_sha256": sha256(BASE / "build_native.py"), "lock_sha256": sha256(BASE / "lock.json"),
               "exit_status": result.returncode, "libraries": lock["libraries"],
               "curl_modification_state_sha256": sha256(BASE / "install" / curl_patch.STATE),
               "curl_modification_inputs": modified_curl["inputs"],
               "backend_provider_state_sha256": sha256(BASE / "install" / backend_providers.STATE),
               "backend_provider_inputs": completed_backend["inputs"],
               "backend_observed_features": completed_backend["observed_features"],
               "qualification_limit": "A native dependency build does not by itself qualify CMotive or another OS/architecture"}
    if sha256(BASE / owner["path"]) != owner["sha256"]:
        raise RuntimeError("Fresh source-build owner changed")
    atomic_receipt(BASE / "provenance/source-build.json", receipt)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
