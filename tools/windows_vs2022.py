#!/usr/bin/env python3
"""Build the CMotive Windows core profile with VS 2022/2026 and isolated target SDKs.

This is a build/smoke driver, NOT the production or native qualification gate.
Boost Software License 1.0.
"""
import argparse
import ctypes
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MACHINES = {"Win32": 0x014C, "x64": 0x8664, "ARM": 0x01C4, "ARM64": 0xAA64}
CONFIGS = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
MODES = ("auto", "native", "runnable", "compile-only")
SDK_KEYS = {"format", "platform", "configuration", "parrot_source", "parrot_library",
            "parrot_runtime", "lzma_include", "lzma_library", "lzma_static", "lzma_runtime"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def pe_machine(path, dll):
    """Validate the PE signature, machine, optional-header width and file kind."""
    size = path.stat().st_size
    with path.open("rb") as f:
        dos = f.read(64)
        require(len(dos) == 64 and dos[:2] == b"MZ", f"Not a PE file: {path}")
        offset = struct.unpack_from("<I", dos, 60)[0]
        require(64 <= offset <= size - 26, f"Invalid PE header offset: {path}")
        f.seek(offset)
        header = f.read(26)
        require(header[:4] == b"PE\0\0", f"Invalid PE signature: {path}")
        machine = struct.unpack_from("<H", header, 4)[0]
        optional_size, flags, magic = struct.unpack_from("<HHH", header, 20)
        require(optional_size >= 2 and offset + 24 + optional_size <= size,
                f"Invalid PE optional header: {path}")
        require(machine in MACHINES.values(), f"Unsupported PE machine: {path}: {machine:#06x}")
        require(magic == (0x20B if machine in (MACHINES["x64"], MACHINES["ARM64"]) else 0x10B),
                f"PE width differs from machine: {path}")
        require(bool(flags & 0x2000) == dll and bool(flags & 2),
                f"PE executable/DLL kind differs: {path}")
        return machine


def archive_machines(path):
    """Read absolute COFF machine values, rejecting unknown or mixed members.

    Microsoft .lib files are COFF archives. Linker symbol/name tables do not
    contain objects; ordinary, short-import and bigobj COFF headers do.
    """
    machines = set()
    end = path.stat().st_size
    with path.open("rb") as f:
        require(f.read(8) == b"!<arch>\n", f"Not a COFF .lib archive: {path}")
        while f.tell() < end:
            header = f.read(60)
            require(len(header) == 60 and header[58:60] == b"`\n", f"Malformed .lib member: {path}")
            name = header[:16].rstrip(b" ")
            raw_size = header[48:58].strip()
            require(raw_size.isdigit(), f"Invalid .lib member size: {path}")
            length = int(raw_size)
            start = f.tell()
            require(start + length + (length & 1) <= end, f"Truncated .lib member: {path}")
            if name not in (b"/", b"//", b"/SYM64/"):
                require(length >= 20 and not name.startswith(b"#1/"), f"Unsupported COFF member: {path}")
                head = f.read(min(length, 20))
                machine = (struct.unpack_from("<H", head, 6)[0] if head[:4] == b"\0\0\xff\xff"
                           else struct.unpack_from("<H", head, 0)[0])
                require(machine in MACHINES.values(), f"Unknown COFF object machine {machine:#06x}: {path}")
                machines.add(machine)
            f.seek(start + length + (length & 1))
        require(f.tell() == end and machines, f"Missing COFF objects: {path}")
    return machines


def native_machine():
    # Never infer this from PROCESSOR_ARCHITECTURE or Python's bitness: both can
    # describe an emulated process. IsWow64Process2 reports the host machine.
    require(os.name == "nt", "Visual Studio build requires Windows")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if hasattr(kernel, "IsWow64Process2"):
        process = kernel.GetCurrentProcess
        process.restype = ctypes.c_void_p
        fn = kernel.IsWow64Process2
        fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ushort), ctypes.POINTER(ctypes.c_ushort)]
        fn.restype = ctypes.c_int
        guest, host = ctypes.c_ushort(), ctypes.c_ushort()
        if not fn(process(), ctypes.byref(guest), ctypes.byref(host)):
            raise ctypes.WinError(ctypes.get_last_error())
        require(host.value in MACHINES.values(), f"Unsupported Windows host machine {host.value:#06x}")
        return host.value
    # SYSTEM_INFO begins with a WORD wProcessorArchitecture; a native structure
    # is at most 48 bytes on supported architectures.
    buffer = ctypes.create_string_buffer(64)
    kernel.GetNativeSystemInfo.argtypes = [ctypes.c_void_p]
    kernel.GetNativeSystemInfo.restype = None
    kernel.GetNativeSystemInfo(ctypes.byref(buffer))
    arch = struct.unpack_from("<H", buffer.raw)[0]
    by_arch = {0: MACHINES["Win32"], 5: MACHINES["ARM"], 9: MACHINES["x64"], 12: MACHINES["ARM64"]}
    require(arch in by_arch, f"Unsupported Windows host architecture {arch}")
    return by_arch[arch]


def resolve_mode(requested, host, target):
    if requested == "auto":
        return "native" if host == target else "compile-only"
    require(requested != "native" or host == target,
            "Native mode requires the Windows OS architecture to match the target; use compile-only or explicit runnable mode")
    return requested


def sdk_path(value, parent, kind):
    require(isinstance(value, str) and bool(value.strip()), "SDK path is absent")
    path = Path(value)
    if not path.is_absolute():
        path = parent / path
    path = path.resolve(strict=True)
    require(path.is_dir() if kind == "dir" else path.is_file(), f"Missing SDK {kind}: {path}")
    require(";" not in str(path) and "\n" not in str(path) and "\r" not in str(path),
            f"SDK path cannot contain a CMake list separator or newline: {path}")
    return path


def read_sdk(manifest, platform, config, mode):
    require(manifest.is_file(),
            f"SDK manifest missing: {manifest}. Run tools/prepare_windows_sdk.py register "
            f"--platform {platform} --configuration {config} with a matching SDK, or use its "
            "build command for a native Release source-build attempt. See windows/README.md.")
    manifest = manifest.resolve(strict=True)
    def no_duplicates(pairs):
        data = {}
        for key, value in pairs:
            require(key not in data, f"Duplicate SDK manifest field: {key}")
            data[key] = value
        return data
    data = json.loads(manifest.read_text(encoding="utf-8-sig"), object_pairs_hook=no_duplicates)
    require(isinstance(data, dict) and set(data) == SDK_KEYS and type(data["format"]) is int
            and data["format"] == 1, "SDK manifest fields or format are invalid")
    require(data["platform"] == platform and data["configuration"] == config,
            "SDK manifest platform/configuration do not match selected target")
    require(type(data["lzma_static"]) is bool, "lzma_static must be a JSON boolean")
    sdk = {k: sdk_path(data[k], manifest.parent, "dir" if k in ("parrot_source", "lzma_include") else "file")
           for k in ("parrot_source", "parrot_library", "parrot_runtime", "lzma_include", "lzma_library")}
    sdk["lzma_static"] = data["lzma_static"]
    require((sdk["parrot_source"] / "include/parrot/config.h").is_file()
            and (sdk["parrot_source"] / "include/parrot/api.h").is_file(), "Parrot SDK lacks configured native headers")
    require((sdk["lzma_include"] / "lzma.h").is_file()
            and (sdk["lzma_include"] / "lzma/version.h").is_file(), "liblzma SDK headers absent")
    if sdk["lzma_static"]:
        require(data["lzma_runtime"] is None, "Static liblzma manifest must use null lzma_runtime")
        sdk["lzma_runtime"] = None
    else:
        sdk["lzma_runtime"] = sdk_path(data["lzma_runtime"], manifest.parent, "file")
    target = MACHINES[platform]
    for key in ("parrot_library", "lzma_library"):
        require(sdk[key].suffix.lower() == ".lib", f"{key} must be a COFF .lib")
        require(archive_machines(sdk[key]) == {target}, f"{key} does not contain exclusively {platform} objects")
    for key in ("parrot_runtime", "lzma_runtime"):
        if sdk[key] is not None:
            require(sdk[key].suffix.lower() == ".dll" and pe_machine(sdk[key], True) == target,
                    f"{key} is not a {platform} DLL")
    if sdk["lzma_runtime"] is not None:
        require(sdk["parrot_runtime"].name.casefold() != sdk["lzma_runtime"].name.casefold(),
                "Runtime DLL names collide")
    if mode != "compile-only":
        parrot = sdk["parrot_source"] / "parrot.exe"
        require(parrot.is_file() and pe_machine(parrot, False) == target,
                "Runnable build needs the matching target parrot.exe for test fixtures")
    sdk["manifest"] = manifest
    return sdk


def ldouble_build_directory(root, platform, config, mode, portable=False):
    path = root / "build" / "windows-vs2022" / platform / config / mode
    return path / "portable-binary80" if portable else path


def ldouble_config(build, portable):
    """Bind requested profile to actual CMake-generated configuration."""
    path = build / "cmotive-native-config.json"
    require(path.is_file(), "CMake did not emit native configuration metadata")
    def unique_fields(pairs):
        fields = {}
        for key, value in pairs:
            require(key not in fields, "CMake metadata contains duplicate key: " + key)
            fields[key] = value
        return fields
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    require(isinstance(data, dict) and data.get("cmotive_experimental_portable_ldouble") == ("ON" if portable else "OFF"),
            "CMake portable Ldouble profile differs from the requested profile")
    return {"requested_experimental": portable,
            "effective_profile": "PORTABLE_BINARY80_EXPERIMENTAL" if portable else "PLATFORM_DEFAULT",
            "cmake_config_sha256": sha(path), "cmake_config": str(path),
            "production_qualified": False}


def verify_portable_ctest(path):
    cases = ET.parse(path).getroot().findall(".//testcase")
    names = ("portable_ldouble_host", "portable_ldouble_vm", "extended80_status", "extended80_algebra")
    for name in names:
        found = [c for c in cases if c.get("name") == name]
        require(len(found) == 1 and found[0].get("status") not in ("notrun", "disabled") and
                all(found[0].find(tag) is None for tag in ("failure", "error", "skipped")),
                "Experimental portable Ldouble required CTest missing or not passed: " + name)


def portable_smoke_source():
    return """#####CMotive
Plugin Sys::MathExtended;
Int32 main () {
    If (9007199254740993.0L + 1.0L != 9007199254740994.0L) { Return 1; }
    If (cbrtl(-8.0L) != -2.0L || sqrtl(4.0L) != 2.0L) { Return 2; }
    If (exp2l(-16445.0L) != 0x1p-16445L || log2l(0x1p-16445L) != -16445.0L) { Return 3; }
    Return 0;
}
#####CMotive-End
"""


def config_args(root, build, platform, config, mode, sdk, selection, portable=False):
    # Limit the generated solution to this configuration. Outputs such as EXZ
    # images are configuration-specific, so sharing the tree would be unsafe.
    import windows_sdk_bootstrap as bootstrap
    require(selection["target"] == platform, "Selected toolchain target differs from CMake target")
    generator = bootstrap.generator_args(selection)
    args = ["-S", str(root), "-B", str(build), *generator,
            "-A", platform, "-DCMAKE_CONFIGURATION_TYPES:STRING=" + config,
            "-DCMAKE_BUILD_TYPE:STRING=" + config,
            "-DCMAKE_TRY_COMPILE_CONFIGURATION:STRING=" + config,
            "-DCMOTIVE_ENABLE_NETWORK:BOOL=OFF",
            "-DCMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE:BOOL=" + ("ON" if portable else "OFF"),
            "-DCMOTIVE_ENABLE_TESTS:BOOL=" + ("OFF" if mode == "compile-only" else "ON"),
            "-DCMOTIVE_WINDOWS_COMPILE_ONLY:BOOL=" + ("ON" if mode == "compile-only" else "OFF"),
            "-DCMOTIVE_ENABLE_SANITIZERS:BOOL=OFF", "-DCMOTIVE_ALLOW_LZMA_ABI_SHIM:BOOL=OFF",
            "-DPARROT_SOURCE_DIR:PATH=" + str(sdk["parrot_source"]),
            "-DPARROT_LIBRARY:FILEPATH=" + str(sdk["parrot_library"]),
            "-DPARROT_RUNTIME:FILEPATH=" + str(sdk["parrot_runtime"]),
            "-DLIBLZMA_INCLUDE_DIR:PATH=" + str(sdk["lzma_include"]),
            "-DLIBLZMA_LIBRARY:FILEPATH=" + str(sdk["lzma_library"]),
            "-DCMOTIVE_LZMA_STATIC:BOOL=" + ("ON" if sdk["lzma_static"] else "OFF"),
            "-DCMOTIVE_LZMA_RUNTIME:FILEPATH=" + str(sdk["lzma_runtime"] or "")]
    # Clear stale FindLibLZMA probes even if a prior configure used other files.
    args += ["-U", "LIBLZMA_HAS_*", "-U", "LIBLZMA_LIBRARY_RELEASE", "-U", "LIBLZMA_LIBRARY_DEBUG"]
    return args


def ctest_results(path):
    root = ET.parse(path).getroot()
    cases = root.findall(".//testcase")
    require(cases, "CTest produced no test cases")
    failed, skipped = [], []
    for case in cases:
        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(case.get("name"))
        elif case.find("skipped") is not None or case.get("status") in ("notrun", "disabled"):
            skipped.append(case.get("name"))
    require(not failed, f"CTest failures: {failed}")
    return {"executed_passed": len(cases)-len(skipped), "skipped": skipped, "total": len(cases)}


def windows_host():
    return os.name == "nt"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--platform", choices=MACHINES, required=True)
    p.add_argument("--configuration", choices=CONFIGS, default="Release")
    p.add_argument("--mode", choices=MODES, default="auto")
    p.add_argument("--action", choices=("configure", "build", "rebuild", "clean", "diagnose"), default="build")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--toolset", choices=("auto", "v143", "v145", "ClangCL"), default="auto")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--no-auto-sdk", action="store_true", help="Require an existing SDK manifest; do not provision dependencies")
    p.add_argument("--offline", action="store_true", help="Never download an SDK source archive; use only verified local inputs")
    p.add_argument("--experimental-portable-ldouble", action="store_true", help="Opt into incomplete portable binary80; never qualified by this driver")
    args = p.parse_args()
    require(1 <= args.jobs <= 64, "--jobs must be 1..64")
    if not windows_host():
        print("Visual Studio build requires Windows", file=sys.stderr)
        return 1
    # Stable directory for the IDE's auto mode, with a mode binding to prevent
    # an auto run on a different host silently reusing another mode's tree.
    build = ldouble_build_directory(ROOT, args.platform, args.configuration, args.mode, args.experimental_portable_ldouble)
    build.mkdir(parents=True, exist_ok=True)
    # OS-managed byte-range lock drops automatically if this process exits.
    import msvcrt
    lock = (build / ".build.lock").open("a+b")
    if lock.tell() == 0:
        lock.write(b"\0")
        lock.flush()
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        lock.close()
        print(f"Another build owns {build}", file=sys.stderr)
        return 1
    receipt_path = build / "windows-build-receipt.json"
    # Unique receipt/logs retain history across repeated solution builds.
    run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=build))
    receipt = {"format": 1, "status": "RUNNING", "profile": "WINDOWS_CORE_ONLY",
               "production_ready": False, "native_platform_qualified": False,
               "platform": args.platform, "configuration": args.configuration,
               "requested_mode": args.mode, "action": args.action, "toolset": args.toolset,
               "experimental_portable_ldouble_requested": args.experimental_portable_ldouble,
               "started_utc": utc(), "commands": [], "limitations": [
                   "Low-level Winsock services are included as a scoped core candidate; private network/backend providers remain disabled.",
                   "Experimental portable binary80 is incomplete; platform default MSVC long double ABI does not establish canonical extended precision.",
                   "Build/smoke receipt is never native installation qualification or a release gate."]}
    def save():
        save_json(run_dir / "receipt.json", receipt)
        save_json(receipt_path, receipt)
    save()
    default_env = None
    discovery = []
    def run(program, command, env=None, cwd=ROOT):
        command = [str(program), *map(str, command)]
        log = run_dir / f"{len(receipt['commands']):02d}.log"
        entry = {"argv":command, "cwd":str(cwd), "log":str(log), "started_utc":utc(), "exit":None}
        receipt["commands"].append(entry)
        save()
        print(">", subprocess.list2cmdline(command), flush=True)
        with log.open("wb") as f:
            result = subprocess.run(command, cwd=cwd, env=default_env if env is None else env, stdout=f, stderr=subprocess.STDOUT, check=False)
        print(log.read_text(encoding="utf-8", errors="replace")[-16000:], flush=True)
        entry.update(exit=result.returncode, finished_utc=utc(), sha256=sha(log))
        save()
        require(result.returncode == 0, f"Command failed ({result.returncode}); full log: {log}")
    try:
        host = native_machine()
        target = MACHINES[args.platform]
        mode = resolve_mode(args.mode, host, target)
        receipt.update(host_machine=f"{host:#06x}", target_machine=f"{target:#06x}", effective_mode=mode)
        import windows_sdk_bootstrap as bootstrap
        if args.action == "clean":
            if (build / "CMakeCache.txt").exists():
                cmake, _, default_env = bootstrap.cmake_tools(args.platform, host, False, toolset=args.toolset, diagnostics=discovery, preflight=False)
                run(cmake, ["--build", build, "--config", args.configuration, "--target", "clean"])
            receipt["status"] = "CLEAN_COMPLETED"
            return 0
        manifest = args.manifest or ROOT / "windows" / "sdk" / args.platform / (args.configuration + ".json")
        manifest = manifest.resolve()
        # Resolve the IDE/compiler and CMake before provisioning or configuring
        # anything. Prefer the initialized IDE when valid, otherwise discovery.
        cmake, ctest, default_env = bootstrap.cmake_tools(
            args.platform, host,
            (mode != "compile-only" and args.action != "configure") or
            (not manifest.exists() and not args.no_auto_sdk and bootstrap.eligible(
                args.platform, args.configuration, mode, args.toolset, args.action, host)),
            toolset=args.toolset, diagnostics=discovery)
        selection = bootstrap.selected_toolchain(default_env, args.platform, args.toolset)
        receipt["toolchain"] = selection
        receipt["cmake"] = str(cmake)
        receipt["toolset"] = selection["toolset"]
        receipt["requested_toolset"] = args.toolset
        print(f"Selected {selection['generator']} / {selection['toolset_spec']} / {args.platform}", flush=True)
        save()
        if args.action == "diagnose":
            receipt["status"] = "TOOLCHAIN_DIAGNOSED_NOT_QUALIFIED"
            print("Compiler and Windows SDK compile/link preflight succeeded; CMotive SDK/build not attempted.", flush=True)
            return 0
        # Missing manifest on the supported native Release path is now a
        # request to provision it, not an immediate generic build failure.
        if not manifest.exists() and not args.no_auto_sdk and bootstrap.eligible(
                args.platform, args.configuration, mode, args.toolset, args.action, host):
            receipt["sdk_bootstrap"] = {"status": "RUNNING", "offline": args.offline}
            save()
            prepared_env = bootstrap.prepare(manifest, args.platform, args.jobs, host, args.offline, run,
                                             env=default_env, toolset=selection["toolset"])
            if prepared_env is not None:
                default_env = prepared_env
                receipt["sdk_bootstrap"]["status"] = "STRUCTURAL_CHECKS_COMPLETED_NOT_QUALIFIED"
            else:
                receipt["sdk_bootstrap"]["status"] = "MANIFEST_ALREADY_EXISTS_NO_REPLACEMENT"
            save()
        sdk = read_sdk(manifest, args.platform, args.configuration, mode)
        require(bootstrap.selected_toolchain(default_env, args.platform, args.toolset) == selection,
                "SDK preparation changed the selected Visual Studio toolchain")

        binding = {"platform": args.platform, "configuration": args.configuration, "mode": mode,
                   "toolset": selection["toolset"], "toolchain": selection,
                   "paths":{k:str(v) for k,v in sdk.items()},
                   "hashes":{k:sha(v) for k,v in sdk.items() if isinstance(v, Path) and v.is_file()}}
        # Bind all configured public headers as well as binary and manifest bytes.
        binding["header_hashes"] = {}
        for role, directory in (("parrot", sdk["parrot_source"] / "include"),
                                ("lzma", sdk["lzma_include"])):
            headers = sorted(p for p in directory.rglob("*.h") if p.is_file())
            binding["header_hashes"][role] = {p.relative_to(directory).as_posix(): sha(p) for p in headers}
        binding_file = build / "sdk-binding.json"
        if (build / "CMakeCache.txt").exists():
            require(binding_file.is_file() and json.loads(binding_file.read_text(encoding="utf-8")) == binding,
                    f"SDK, host mode, Visual Studio instance or toolset changed for this configured tree. Move this tree aside and build fresh: {build}")
        receipt["sdk_binding"] = binding
        save_json(binding_file, binding)
        run(cmake, config_args(ROOT, build, args.platform, args.configuration, mode, sdk, selection, args.experimental_portable_ldouble))
        receipt["ldouble"] = ldouble_config(build, args.experimental_portable_ldouble)
        solutions = [build / name for name in ("CMotiveInterpreter.sln", "CMotiveInterpreter.slnx")
                     if (build / name).is_file()]
        require(len(solutions) == 1, "CMake did not generate one unambiguous Visual Studio solution")
        receipt["generated_solution"] = str(solutions[0])
        if args.action == "configure":
            receipt["status"] = "SOLUTION_GENERATED_NOT_BUILT"
            return 0
        if args.action == "rebuild":
            run(cmake, ["--build", build, "--config", args.configuration, "--target", "clean"])
        # Parrot.exe itself is run for callback fixtures in runnable builds.
        # Its dependent DLL may sit in the SDK's non-executable directory.
        build_env = dict(default_env if default_env is not None else os.environ)
        runtime_dirs = [str(sdk[k].parent) for k in ("parrot_runtime", "lzma_runtime") if sdk[k]]
        build_env["PATH"] = os.pathsep.join(runtime_dirs + [build_env.get("PATH", "")])
        run(cmake, ["--build", build, "--config", args.configuration, "--parallel", str(args.jobs)], env=build_env)
        receipt["executables"] = {}
        for name in ("CMotive.exe", "CMotiveBCC.exe", "build-tool-images.exe"):
            exe = build / "bin" / name
            require(exe.is_file() and pe_machine(exe, False) == target, f"Missing or wrong-machine output: {exe}")
            receipt["executables"][name] = {"sha256":sha(exe), "bytes":exe.stat().st_size}
        if mode == "compile-only":
            receipt["status"] = "TARGET_COMPILE_LINK_COMPLETED_NOT_RUNNABLE_DISTRIBUTION"
            return 0
        # Use the tool resolved before runtime DLL directories were prepended.
        require(ctest, "CTest 3.21+ is required for a runnable build")
        result = run_dir / "ctest.xml"
        run(ctest, ["--test-dir", build, "-C", args.configuration, "--output-on-failure",
                    "--no-tests=error", "--output-junit", result], env=build_env)
        receipt["ctest"] = ctest_results(result)
        if args.experimental_portable_ldouble:
            verify_portable_ctest(result)
        for name in ("CMotive.exe", "CMotiveBCC.exe"):
            run(build / "bin" / name, ["--version"])
        # Stage in a new run-specific directory rather than mixing old files.
        stage = run_dir / "stage"
        run(cmake, ["--install", build, "--config", args.configuration, "--prefix", stage])
        for name in ("CMotive.exe", "CMotiveBCC.exe"):
            exe = stage / "bin" / name
            require(sha(exe) == receipt["executables"][name]["sha256"], f"Staged executable differs: {name}")
            run(exe, ["--version"])
        # Exercise the exact installed initializer (including the PowerShell
        # newline-independent checks) on the actual Windows target. Stage
        # identity is recorded after regeneration, never on a false stamp.
        receipt["runtime_scripts"] = {}
        for name in ("initialize-runtime.bat", "run-sample.bat", "test-numbered-examples.bat"):
            installed = stage / name
            require(installed.is_file() and sha(installed) == sha(ROOT / "windows/runtime" / name),
                    "Staged runtime script differs from source: " + name)
            receipt["runtime_scripts"][name] = sha(installed)
        system_cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
        require(system_cmd.is_file(), "Windows cmd.exe is required for target initializer qualification")
        run(system_cmd, ["/d", "/c", "initialize-runtime.bat"], cwd=stage)
        stamp = stage / "runtime-initialized.txt"
        require(stamp.is_file() and "initialization and sample smoke completed." in stamp.read_text(encoding="ascii"),
                "Windows runtime initializer did not publish a successful stamp")
        receipt["runtime_initialization"] = {"stamp_sha256": sha(stamp),
            "log_sha256": sha(stage / "initialization.log"), "scope": "native target initializer smoke, not production qualification"}
        run(system_cmd, ["/d", "/c", "run-sample.bat"], cwd=stage)
        output = Path(receipt["commands"][-1]["log"]).read_text(encoding="utf-8").splitlines()
        require(output[:5] == ["Sorted values from interpreted CMotiveAndObjective:", "10", "20", "30",
                               "Interpreted SHA-256 check passed."], "Installed run-sample.bat smoke output differs")
        # Staged images may have been regenerated by the initializer.
        receipt["staged_images"] = {}
        for name in ("libexec/CMotive.exz", "libexec/CMotiveBCC.exz",
                     "share/cmotive/stdlib/CMotiveAndObjective.exz", "share/cmotive/stdlib/Sys.exz",
                     "share/cmotive/stdlib/SysSTL.exz"):
            image = stage / name
            require(image.is_file() and image.stat().st_size, f"Missing staged image: {name}")
            receipt["staged_images"][name] = sha(image)
        smoke = run_dir / "smoke working directory"
        smoke.mkdir()
        sample = smoke / "installed sample.exz"
        run(stage / "bin/CMotiveBCC.exe", [ROOT / "examples/sample-example.CMOT",
            "--link", stage / "share/cmotive/stdlib/CMotiveAndObjective.exz", "-o", sample], cwd=smoke)
        run(stage / "bin/CMotive.exe", [sample], cwd=smoke)
        output = Path(receipt["commands"][-1]["log"]).read_text(encoding="utf-8").splitlines()
        require(output == ["Sorted values from interpreted CMotiveAndObjective:", "10", "20", "30",
                           "Interpreted SHA-256 check passed."], "Installed standard-library smoke output differs")
        receipt["installed_example_sha256"] = sha(sample)
        if args.experimental_portable_ldouble:
            source = smoke / "portable binary80.CMOT"
            source.write_text(portable_smoke_source(), encoding="utf-8")
            image = smoke / "portable binary80.exz"
            run(stage / "bin/CMotiveBCC.exe", [source, "-I", stage / "share/cmotive/stdlib/include", "-o", image], cwd=smoke)
            run(stage / "bin/CMotive.exe", [image], cwd=smoke)
            require(image.is_file() and image.stat().st_size, "Installed portable Ldouble smoke image missing")
            receipt["installed_portable_ldouble"] = {"source_sha256": sha(source), "image_sha256": sha(image), "executed_exit": 0, "scope": "experimental smoke, not qualification"}
        # These files belong to this build's diagnostic receipts, not the
        # relocatable installation. The stamp is retained: images were created
        # successfully on the matching native target. Future initialization
        # always revalidates actual images and publishes a fresh stamp.
        for path in stage.glob("sample-example-*.exz"):
            path.unlink()
        shutil.copyfile(stage / "initialization.log", run_dir / "staged-initialization.log")
        (stage / "initialization.log").unlink()
        receipt["stage"] = str(stage)
        receipt["status"] = ("CORE_BUILD_AND_SMOKE_COMPLETED_WITH_SKIPS" if receipt["ctest"]["skipped"]
                             else "CORE_BUILD_AND_SMOKE_COMPLETED_NOT_QUALIFIED")
        return 0
    except Exception as exc:
        if receipt.get("sdk_bootstrap", {}).get("status") == "RUNNING":
            receipt["sdk_bootstrap"].update(status="FAIL", error=str(exc))
        receipt.update(status="FAIL", error=str(exc))
        print(f"CMotive Windows build: {exc}\nReceipt: {receipt_path}\nRun logs: {run_dir}", file=sys.stderr)
        return 1
    finally:
        discovery_path = run_dir / "toolchain-discovery.json"
        save_json(discovery_path, {"target": args.platform, "requested_toolset": args.toolset, "attempts": discovery, "native_platform_qualified": False})
        receipt["toolchain_discovery"] = str(discovery_path)
        print(f"Toolchain diagnostics: {discovery_path}", flush=True)
        receipt["finished_utc"] = utc()
        try:
            save()
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            lock.close()


if __name__ == "__main__":
    sys.exit(main())
