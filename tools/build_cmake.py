#!/usr/bin/env python3
"""Unified CMake build entry points; native runtime and compile-only results stay distinct.

All builds retain logs and never turn a failed full-profile build into a core pass.
Windows uses the checked VS driver. Unix native dependency preparation is isolated.
Boost Software License 1.0.
"""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile

import windows_vs2022 as w

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = (*w.CONFIGS, "all")
ARCHES = ("x86", "x64", "arm32", "arm64")
PARROT_SHA = "ed78ba952fcb80611c46eb83974ac4a37c7be415818344dd6dac2a43761aaa8f"
WINDOWS_NAMES = dict(zip(ARCHES, w.MACHINES))


def arch_name(value):
    name = value.lower()
    if name in ("i386", "i486", "i586", "i686", "x86", "win32"):
        return "x86"
    if name in ("amd64", "x86_64", "x64"):
        return "x64"
    if name in ("aarch64", "arm64"):
        return "arm64"
    if name in ("arm", "arm32", "armhf", "armel", "armv6", "armv7", "armv8l") or re.fullmatch(r"armv[67][lh]", name):
        return "arm32"
    raise ValueError("Unsupported architecture: " + value)


def windows_targets(value, host):
    if value == "all":
        return list(w.MACHINES)
    if value == "auto":
        return [next(name for name, machine in w.MACHINES.items() if host == machine)]
    return [WINDOWS_NAMES[arch_name(value)]]


def unix_host():
    system = platform.system()
    w.require(os.name == "posix" and system in
              ("Linux", "Darwin", "FreeBSD", "OpenBSD", "NetBSD", "DragonFly", "SunOS", "AIX"),
              "Use build-windows.bat on Windows; this launcher requires a supported Unix-like host.")
    machine = platform.machine()
    if system == "SunOS" and machine == "i86pc":
        machine = "x86_64" if struct.calcsize("P") == 8 else "i386"
    return system, arch_name(machine)


def require_path(path, name, directory=False):
    resolved = path.expanduser().resolve(strict=True)
    w.require(resolved.is_dir() if directory else resolved.is_file(), f"Invalid {name}: {resolved}")
    w.require(not any(c in str(resolved) for c in ";\n\r"), f"Invalid CMake path: {resolved}")
    return resolved


def program(name):
    found = shutil.which(str(name))
    w.require(found, f"Required executable not found: {name}")
    return Path(found).absolute()


class Run:
    def __init__(self, parent, **info):
        parent.mkdir(parents=True, exist_ok=True)
        self.directory = Path(tempfile.mkdtemp(prefix="run-", dir=parent))
        self.path = self.directory / "build-receipt.json"
        self.data = {"format": 1, "status": "RUNNING", "production_ready": False,
                     "native_platform_qualified": False, "started_utc": w.utc(),
                     "commands": [], **info}
        self.save()
        print("Build receipt:", self.path, flush=True)

    def save(self):
        w.save_json(self.path, self.data)

    def run(self, argv, cwd=ROOT, *, allow_failure=False):
        argv = list(map(str, argv))
        log = self.directory / f"{len(self.data['commands']):02d}.log"
        row = {"argv": argv, "cwd": str(cwd), "log": str(log), "exit": None}
        self.data["commands"].append(row)
        self.save()
        print(">", subprocess.list2cmdline(argv), flush=True)
        with log.open("wb") as output:
            completed = subprocess.run(argv, cwd=cwd, stdout=output, stderr=subprocess.STDOUT)
        row.update(exit=completed.returncode, log_sha256=w.sha(log))
        self.save()
        with log.open("rb") as output:
            output.seek(max(0, log.stat().st_size - 12000))
            print(output.read().decode("utf-8", "replace"), flush=True)
        if completed.returncode and not allow_failure:
            raise RuntimeError(f"Command failed ({completed.returncode}): {log}")
        return completed.returncode

    def close(self, status, **info):
        self.data.update(status=status, finished_utc=w.utc(), **info)
        self.save()


def windows_build(args):
    w.require(os.name == "nt", "The Windows batch launcher requires Windows.")
    w.require(args.profile == "core", "Full Windows network/backend portability is not implemented; no core fallback for --profile full.")
    host = w.native_machine()
    targets = windows_targets(args.platform, host)
    configs = w.CONFIGS if args.configuration == "all" else (args.configuration,)
    pairs = [(p, c) for p in targets for c in configs]
    w.require(not args.manifest or len(pairs) == 1, "--manifest requires a single architecture/configuration.")
    # Resolve user-supplied relative paths before any child changes cwd.
    for name in ("manifest", "sdk_root", "xz_archive"):
        value = getattr(args, name)
        if value is not None:
            # str(Path.resolve()) after conversion in subprocess.run.
            setattr(args, name, value.resolve())
    sdk_options = (args.sdk_root, args.xz_archive, args.xz_sha256)
    w.require(args.prepare_sdk == all(x is not None for x in sdk_options) and
              (args.prepare_sdk or not any(sdk_options)),
              "For --prepare-sdk supply --sdk-root, --xz-archive and --xz-sha256 together.")
    if args.prepare_sdk:
        w.require(len(pairs) == 1 and w.MACHINES[targets[0]] == host and
                  configs[0] == "Release" and args.toolset in ("auto", "v143", "v145") and
                  args.mode in ("auto", "native", "runnable") and args.action in ("build", "rebuild", "configure"),
                  "SDK source preparation supports one native Release MSVC target only.")
    # Validate entire matrix before its first build; mismatched native mode is a user error.
    modes = {p: w.resolve_mode(args.mode, host, w.MACHINES[p]) for p in targets}
    print("WINDOWS CORE ONLY: low-level Winsock candidate; private provider and extended-precision limitations remain.", flush=True)
    run = Run(ROOT / "build/unified-windows", system="Windows", host_machine=f"{host:#06x}",
              profile="WINDOWS_CORE_ONLY", requested_mode=args.mode,
              experimental_portable_ldouble_requested=args.experimental_portable_ldouble, results=[])
    try:
        if args.prepare_sdk:
            p, c = pairs[0]
            prep = [sys.executable, ROOT / "tools/prepare_windows_sdk.py", "build", "--platform", p,
                    "--configuration", c, "--sdk-root", args.sdk_root, "--xz-archive", args.xz_archive,
                    "--xz-sha256", args.xz_sha256, "--jobs", args.jobs, "--toolset", args.toolset]
            if args.manifest:
                prep += ["--manifest", args.manifest]
            run.run(prep)
        for p, c in pairs:
            command = [sys.executable, ROOT / "tools/windows_vs2022.py", "--platform", p, "--configuration", c,
                       "--mode", args.mode, "--toolset", args.toolset, "--action", args.action, "--jobs", args.jobs]
            if args.manifest:
                command += ["--manifest", args.manifest]
            if args.no_auto_sdk:
                command += ["--no-auto-sdk"]
            if args.offline:
                command += ["--offline"]
            if args.experimental_portable_ldouble:
                command += ["--experimental-portable-ldouble"]
            code = run.run(command, allow_failure=True)
            run.data["results"].append({"platform": p, "configuration": c, "effective_mode": modes[p],
                "action": args.action, "exit": code, "child_receipt": str(w.ldouble_build_directory(ROOT, p, c, args.mode, args.experimental_portable_ldouble) / "windows-build-receipt.json"),
                "scope": "See child receipt; compile-only never produces a runnable distribution."})
            run.save()
        failed = any(r["exit"] != 0 for r in run.data["results"])
        run.close("MATRIX_FAILED" if failed else "REQUESTED_WINDOWS_ACTIONS_EXITED_ZERO_NOT_QUALIFIED")
        return int(failed)
    except BaseException as error:
        run.close("FAIL", error=str(error))
        raise


def archive_path(root, name):
    p = PurePosixPath(name.rstrip("/"))
    w.require(str(p) == name.rstrip("/") and p.parts and not p.is_absolute() and
              not any(x in (".", "..", "") for x in p.parts) and "\\" not in name and
              not any(c in name for c in "\x00\n\r"), f"Unsafe archive member: {name}")
    return root.joinpath(*p.parts)


def unpack(archive, destination):
    """Verified source archive only: no links, escapes, special files or overwrites."""
    destination.mkdir()
    def put(name, mode, directory, stream):
        target = archive_path(destination, name)
        if directory:
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with stream, target.open("xb") as out:
                shutil.copyfileobj(stream, out)
            target.chmod(0o755 if mode & 0o111 else 0o644)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                mode = item.external_attr >> 16
                w.require(stat.S_IFMT(mode) in (0, stat.S_IFREG, stat.S_IFDIR),
                          f"Unsupported source member: {item.filename}")
                put(item.filename, mode, item.is_dir(), None if item.is_dir() else z.open(item))
    else:
        with tarfile.open(archive, "r:*") as tar:
            for item in tar:
                w.require(item.isdir() or item.isfile(), f"Unsupported source member: {item.name}")
                put(item.name, item.mode, item.isdir(), None if item.isdir() else tar.extractfile(item))
    roots = list(destination.iterdir())
    w.require(len(roots) == 1 and roots[0].is_dir(), "Expected one source archive root.")
    return roots[0]


def binary_arch(path, system):
    """Identify native executable/shared-object architecture, never use filename."""
    with Path(path).open("rb") as f:
        h = f.read(32)
    w.require(len(h) >= 20, f"Truncated binary: {path}")
    if system == "Darwin":
        magic = h[:4]
        endian = {b"\xcf\xfa\xed\xfe": "<", b"\xce\xfa\xed\xfe": "<",
                  b"\xfe\xed\xfa\xcf": ">", b"\xfe\xed\xfa\xce": ">"}.get(magic)
        w.require(endian, f"Expected a thin native Mach-O binary, not a universal/foreign file: {path}")
        machine = struct.unpack_from(endian + "I", h, 4)[0]
        info = {7: ("x86", 32), 0x01000007: ("x64", 64), 12: ("arm32", 32), 0x0100000C: ("arm64", 64)}.get(machine)
        width = 64 if magic in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf") else 32
    else:
        w.require(h[:4] == b"\x7fELF" and h[4] in (1, 2) and h[5] in (1, 2),
                  f"Expected ELF native binary: {path}")
        machine = struct.unpack_from(("<" if h[5] == 1 else ">") + "H", h, 18)[0]
        info = {3: ("x86", 32), 62: ("x64", 64), 40: ("arm32", 32), 183: ("arm64", 64)}.get(machine)
        width = 32 if h[4] == 1 else 64
    w.require(info and info[1] == width, f"Unsupported or mismatched binary machine/width: {path}")
    return info[0]


def native_probe(run, cc, expected):
    source = run.directory / "machine.c"
    exe = run.directory / "machine"
    source.write_text("""
#include <stdio.h>
int main(void) {
#if defined(__aarch64__) || defined(__arm64__)
    const char *arch = sizeof(void *) == 8 ? "arm64" : "wrong-width";
#elif defined(__arm__)
    const char *arch = sizeof(void *) == 4 ? "arm32" : "wrong-width";
#elif defined(__x86_64__) || defined(__amd64__)
    const char *arch = sizeof(void *) == 8 ? "x64" : "wrong-width";
#elif defined(__i386__)
    const char *arch = sizeof(void *) == 4 ? "x86" : "wrong-width";
#else
    const char *arch = "unknown";
#endif
    puts(arch); return 0;
}
""", encoding="utf-8")
    run.run([cc, source, "-o", exe])
    w.require(binary_arch(exe, run.data["system"]) == expected, "Native compiler emitted the wrong executable architecture.")
    run.run([exe])
    result = Path(run.data["commands"][-1]["log"]).read_text().strip()
    w.require(result == expected, f"Native compiler probe selected {result}, expected {expected}. Cross-execution is not supported by this launcher.")
    run.data["compiler_probe"] = result
    run.save()


def parrot_sdk(args, run, system, cc):
    if args.parrot_source or args.parrot_library:
        w.require(args.parrot_source and args.parrot_library, "Supply both --parrot-source and --parrot-library.")
        return (require_path(args.parrot_source, "Parrot source", True),
                require_path(args.parrot_library, "Parrot runtime library"))
    archive = ROOT / "vendor/parrot-source-8.2.0.zip"
    w.require(w.sha(archive) == PARROT_SHA, "Bundled Parrot source archive digest mismatch.")
    source = unpack(archive, run.directory / "parrot-source")
    perl, make = program("perl"), program(args.make)
    run.run([perl, ROOT / "tools/apply_parrot_patches.pl", source])
    run.run([perl, "Configure.pl", "--nomanicheck", "--cc=" + str(cc), "--link=" + str(cc), "--ld=" + str(cc),
             "--make=" + str(make), "--intval=long long", "--floatval=double",
             "--without-gmp", "--without-libffi", "--without-icu", "--without-gettext",
             "--without-opengl", "--without-readline", "--without-pcre", "--without-zlib",
             "--prefix=" + str(run.directory / "parrot-install")], source)
    run.run([make, "-j" + str(args.jobs)], source)
    run.run([source / "parrot", "--version"], source)
    # Prefer Parrot's native SONAME or Darwin build-time dylib (libparrotsrc).
    libdir = source / "blib/lib"
    names = ("libparrotsrc.8.2.0.dylib", "libparrot.8.2.0.dylib", "libparrot.dylib") if system == "Darwin" else ("libparrot.so.8.2.0", "libparrot.so")
    library = next((libdir / n for n in names if (libdir / n).is_file()), None)
    w.require(library, f"No expected native shared Parrot library in {libdir}; supply an independently prepared SDK.")
    return source, library


def lzma_sdk(args, run, system, cmake, cc):
    """Prepare a local static XZ SDK by default, or honor explicit SDK mode."""
    options = []
    supplied = any((args.xz_archive, args.xz_sha256, args.lzma_include,
                    args.lzma_library, args.lzma_runtime, args.lzma_static))
    w.require(not args.system_lzma or (not supplied and not args.allow_linux_lzma_abi_shim
                                      and system != "Darwin"),
              "--system-lzma requires no explicit SDK or ABI shim and is not supported for macOS relocation.")
    w.require(not args.allow_linux_lzma_abi_shim or (system == "Linux" and not supplied),
              "The Linux ABI shim is diagnostic-only and cannot be combined with a supplied liblzma SDK.")
    if args.allow_linux_lzma_abi_shim:
        run.data["lzma"] = {"mode": "diagnostic-linux-abi-shim", "source_built_this_run": False}
        run.save()
        return options
    if args.system_lzma:
        run.data["lzma"] = {"mode": "system-sdk", "source_built_this_run": False}
        run.save()
        return options
    pinned = not supplied
    if pinned:
        # Reuse exactly the same reviewed pin and HTTPS/download policy as
        # Windows. Only the private cache directory differs.
        import windows_sdk_bootstrap as bootstrap
        args.xz_archive = bootstrap.get_xz(ROOT, args.offline, cache_name="unix-sdk-downloads")
        args.xz_sha256 = bootstrap.XZ_SHA256
    if args.xz_archive or args.xz_sha256:
        w.require(args.xz_archive and args.xz_sha256 and not any((args.lzma_include, args.lzma_library, args.lzma_runtime, args.lzma_static)),
                  "Use a verified XZ archive and SHA together, or supply explicit liblzma SDK paths, not both.")
        archive = require_path(args.xz_archive, "XZ source archive")
        w.require(re.fullmatch(r"[0-9a-fA-F]{64}", args.xz_sha256) and w.sha(archive) == args.xz_sha256.lower(),
                  "XZ source archive SHA-256 mismatch.")
        src = unpack(archive, run.directory / "xz-source")
        w.require((src / "CMakeLists.txt").is_file() and (src / "src/liblzma/api/lzma.h").is_file(), "Unexpected XZ source archive.")
        build, install = run.directory / "xz-build", run.directory / "xz-install"
        run.run([cmake, "-S", src, "-B", build, "-DCMAKE_C_COMPILER:FILEPATH=" + str(cc),
                 "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DBUILD_TESTING=OFF",
                 "-DCMAKE_POSITION_INDEPENDENT_CODE=ON",
                 "-DCMAKE_INSTALL_LIBDIR=lib", "-DCMAKE_INSTALL_PREFIX=" + str(install)])
        run.run([cmake, "--build", build, "--config", "Release", "--parallel", args.jobs])
        run.run([cmake, "--install", build, "--config", "Release"])
        args.lzma_include, args.lzma_library, args.lzma_static = install / "include", install / "lib/liblzma.a", True
        # Check that the same native compiler can link and run a program
        # against the installed headers and static archive before building Parrot.
        inc = require_path(args.lzma_include, "built XZ include", True)
        lib = require_path(args.lzma_library, "built static liblzma")
        probe, exe = run.directory / "xz-sdk-probe.c", run.directory / "xz-sdk-probe"
        probe.write_text("#include <lzma.h>\n#include <stdio.h>\n"
                         "int main(void) { unsigned long v = (unsigned long)lzma_version_number(); "
                         "printf(\"%lu\\n\", v); return v == (unsigned long)LZMA_VERSION ? 0 : 1; }\n",
                         encoding="ascii")
        # Static XZ builds can require pthreads on POSIX platforms.
        run.run([cc, "-I" + str(inc), probe, lib, "-pthread", "-o", exe])
        w.require(binary_arch(exe, system) == run.data["architecture"],
                  "Static XZ SDK probe emitted the wrong machine.")
        run.run([exe])
        version = Path(run.data["commands"][-1]["log"]).read_text().strip()
        w.require(version.isascii() and version.isdecimal(), "Unexpected native XZ SDK version output.")
        run.data["lzma"] = {"mode": "pinned-source" if pinned else "explicit-source",
                            "source_built_this_run": True,
                            "archive": str(archive), "archive_sha256": w.sha(archive),
                            "include": str(inc), "static_archive": str(lib),
                            "static_archive_sha256": w.sha(lib), "native_version_number": int(version),
                            "header_library_version_match": True}
    if args.lzma_include or args.lzma_library or args.lzma_static:
        w.require(args.lzma_include and args.lzma_library, "Explicit liblzma requires both header directory and library.")
        inc = require_path(args.lzma_include, "liblzma include", True)
        lib = require_path(args.lzma_library, "liblzma library")
        w.require((inc / "lzma.h").is_file(), "liblzma.h header directory is invalid.")
        w.require(not args.lzma_static or (lib.suffix == ".a" and not args.lzma_runtime), "Static liblzma requires .a and no runtime.")
        w.require(args.lzma_static or lib.suffix != ".a", "Use --lzma-static for a static archive.")
        options += ["-DLIBLZMA_INCLUDE_DIR:PATH=" + str(inc), "-DLIBLZMA_LIBRARY:FILEPATH=" + str(lib),
                    "-DCMOTIVE_LZMA_STATIC:BOOL=" + ("ON" if args.lzma_static else "OFF")]
    if args.lzma_runtime:
        options += ["-DCMOTIVE_LZMA_RUNTIME:FILEPATH=" + str(require_path(args.lzma_runtime, "liblzma runtime"))]
    w.require(system != "Darwin" or args.lzma_static or args.lzma_runtime,
              "macOS needs a verified XZ source archive, explicit static liblzma, or --lzma-runtime pointing to the native dylib.")
    if "lzma" not in run.data:
        run.data["lzma"] = {"mode": "explicit-sdk", "source_built_this_run": False,
                            "cmake_options": options}
    run.save()
    return options


def network_sdk(args, run, system, arch):
    if args.network_prefix:
        return require_path(args.network_prefix, "private network SDK", True)
    # Do not auto-reuse a stale SDK from a different host; CMake verifies the explicit prefix.
    w.require(system == "Linux" and (arch == "x64" or
              (arch == "arm64" and args.native_provider_build_tools)),
              "Full provider source preparation requires Linux x64 or opt-in native ARM64 tools. Other architectures require a matching verified --network-prefix.")
    from network_build import source_inputs
    dest = run.directory / "dependencies"
    for p in source_inputs(ROOT):
        target = dest / p.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
    # Use exactly the C compiler already selected for the native interpreter.
    command = [sys.executable, dest / "3rd_party/build.py", "--cc", program(args.cc)]
    if args.native_provider_build_tools:
        command += ["--native-build-tools", "--cmake-executable", program("cmake")]
    run.run(command)
    return dest / "3rd_party/install"


def unix_build(args):
    system, host = unix_host()
    arch = host if args.arch == "auto" else arch_name(args.arch)
    w.require(arch == host, f"Unix launcher builds native runnable targets only ({host}); use a native target shell/host for {arch}.")
    profile = args.profile
    if profile == "auto":
        profile = "full" if system == "Linux" and (arch == "x64" or args.network_prefix) else "core"
    w.require(not args.network_prefix or profile == "full", "--network-prefix requires the full profile.")
    w.require(profile != "full" or system == "Linux",
              "Full private provider recipes are Linux-specific; no automatic core fallback for --profile full.")
    if profile == "full" and not args.network_prefix:
        w.require(arch == "x64" or (arch == "arm64" and args.native_provider_build_tools),
                  "For full Linux ARM64 opt in to --native-provider-build-tools; other ARM/x86 targets need a matching source-built --network-prefix.")
    w.require(not args.allow_linux_lzma_abi_shim or (system == "Linux" and not any(
        (args.xz_archive, args.xz_sha256, args.lzma_include, args.lzma_library, args.lzma_runtime, args.lzma_static))),
        "The Linux ABI shim is diagnostic-only and cannot be combined with a supplied liblzma SDK.")
    w.require(not args.native_provider_build_tools or (system == "Linux" and arch in ("x64", "arm64") and profile == "full" and not args.network_prefix),
              "--native-provider-build-tools needs a fresh Linux x64 or ARM64 full provider build.")
    w.require(not args.with_apache or (system == "Linux" and arch == "x64" and profile == "full" and not args.network_prefix),
              "--with-apache needs the native Linux x64 full source-build profile (no prebuilt network SDK).")
    if profile == "core":
        print("CORE ONLY: networking/XML/regex/Unicode provider capabilities are disabled; not full product parity.", flush=True)
    if args.experimental_portable_ldouble:
        print("EXPERIMENTAL PORTABLE BINARY80: incomplete extended precision, not production-qualified.", flush=True)
    cmake, ctest, cc = program("cmake"), program("ctest"), program(args.cc)
    parent = ROOT / "build/unified-unix" / system / arch / args.configuration / profile
    if args.experimental_portable_ldouble:
        parent = parent / "portable-binary80"
    run = Run(parent, system=system, architecture=arch, configuration=args.configuration,
              profile=profile, native_execution=True, experimental_portable_ldouble_requested=args.experimental_portable_ldouble,
              linux_lzma_abi_shim_requested=args.allow_linux_lzma_abi_shim, apache_requested=args.with_apache,
              native_provider_build_tools_requested=args.native_provider_build_tools)
    try:
        native_probe(run, cc, arch)
        # Validate supplied dependencies first; no app or dependency output is reused implicitly.
        lzma = lzma_sdk(args, run, system, cmake, cc)
        parrot, library = parrot_sdk(args, run, system, cc)
        w.require(binary_arch(library, system) == arch, "Parrot SDK runtime architecture differs from the target.")
        run.data["parrot"] = {"source": str(parrot), "runtime": str(library), "runtime_sha256": w.sha(library),
                              "source_built_this_run": not bool(args.parrot_source)}
        prefix = network_sdk(args, run, system, arch) if profile == "full" else None
        run.data["network_sdk"] = {"prefix": str(prefix), "source_built_this_run": not bool(args.network_prefix)} if prefix else None
        run.save()
        build, stage = run.directory / "cmake", run.directory / "stage"
        configure = [cmake, "-S", ROOT, "-B", build, "-DCMAKE_C_COMPILER:FILEPATH=" + str(cc),
            "-DCMAKE_BUILD_TYPE:STRING=" + args.configuration, "-DCMOTIVE_ENABLE_TESTS=ON",
            "-DCMOTIVE_ENABLE_NETWORK=" + ("ON" if prefix else "OFF"),
            "-DCMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE:BOOL=" + ("ON" if args.experimental_portable_ldouble else "OFF"),
            "-DPARROT_SOURCE_DIR:PATH=" + str(parrot), "-DPARROT_LIBRARY:FILEPATH=" + str(library),
            "-DPARROT_RUNTIME:FILEPATH=" + str(library), "-DCMOTIVE_WINDOWS_COMPILE_ONLY=OFF",
            "-DCMOTIVE_ALLOW_LZMA_ABI_SHIM=" + ("ON" if args.allow_linux_lzma_abi_shim else "OFF"), *lzma]
        if args.generator:
            configure += ["-G", args.generator]
        if prefix:
            configure += ["-DCMOTIVE_NETWORK_PREFIX:PATH=" + str(prefix)]
        if system == "Darwin":
            configure += ["-DCMAKE_OSX_ARCHITECTURES:STRING=" + ("arm64" if arch == "arm64" else "x86_64")]
        run.run(configure)
        run.data["ldouble"] = w.ldouble_config(build, args.experimental_portable_ldouble)
        run.save()
        run.run([cmake, "--build", build, "--config", args.configuration, "--parallel", args.jobs])
        junit = run.directory / "ctest.xml"
        run.run([ctest, "--test-dir", build, "-C", args.configuration, "--output-on-failure", "--no-tests=error", "--output-junit", junit])
        run.data["ctest"] = w.ctest_results(junit)
        if args.experimental_portable_ldouble:
            w.verify_portable_ctest(junit)
        run.run([cmake, "--install", build, "--config", args.configuration, "--prefix", stage])
        expected = ["bin/CMotive", "bin/CMotiveBCC", "libexec/CMotive.exz", "libexec/CMotiveBCC.exz",
                    *("share/cmotive/stdlib/" + m + ".exz" for m in ("CMotiveAndObjective", "Sys", "SysSTL"))]
        artifacts = {}
        for name in expected:
            path = stage / name
            w.require(path.is_file() and path.stat().st_size, "Missing staged artifact: " + name)
            artifacts[name] = w.sha(path)
        for name in ("CMotive", "CMotiveBCC"):
            w.require(binary_arch(stage / "bin" / name, system) == arch, f"Staged {name} architecture differs from target.")
            run.run([stage / "bin" / name, "--version"])
        # Compile and execute a real installed standard-library consumer from
        # an unrelated directory containing spaces. A version print alone
        # would not establish that the installed compiler/VM images work.
        smoke = run.directory / "smoke working directory"
        smoke.mkdir()
        sample = smoke / "sample.exz"
        run.run([stage / "bin/CMotiveBCC", ROOT / "examples/sample-example.CMOT",
                 "--link", stage / "share/cmotive/stdlib/CMotiveAndObjective.exz", "-o", sample], smoke)
        run.run([stage / "bin/CMotive", sample], smoke)
        output = Path(run.data["commands"][-1]["log"]).read_text(encoding="utf-8").splitlines()
        w.require(output == ["Sorted values from interpreted CMotiveAndObjective:", "10", "20", "30",
                             "Interpreted SHA-256 check passed."], "Installed standard-library smoke output differs.")
        run.data["installed_example"] = {"archive_sha256": w.sha(sample), "expected_output_verified": True}
        if args.experimental_portable_ldouble:
            source = smoke / "portable binary80.CMOT"
            source.write_text(w.portable_smoke_source(), encoding="utf-8")
            image = smoke / "portable binary80.exz"
            run.run([stage / "bin/CMotiveBCC", source, "-I", stage / "share/cmotive/stdlib/include", "-o", image], smoke)
            run.run([stage / "bin/CMotive", image], smoke)
            w.require(image.is_file() and image.stat().st_size, "Installed portable Ldouble smoke image missing")
            run.data["installed_portable_ldouble"] = {"source_sha256": w.sha(source), "image_sha256": w.sha(image), "executed_exit": 0, "scope": "experimental smoke, not qualification"}
        if args.with_apache:
            # The existing Apache pinned-source recipe builds under the same
            # isolated project as the fresh network SDK. Never write the main tree.
            dep_root = run.directory / "dependencies"
            shutil.copytree(ROOT / "apache", dep_root / "apache",
                            ignore=shutil.ignore_patterns("*.so", "*.lo", "*.slo", "*.la", ".libs", "__pycache__"))
            for name in ("downloads", "licenses"):
                shutil.copytree(ROOT / "3rd_party/apache" / name, dep_root / "3rd_party/apache" / name)
            run.run([sys.executable, dep_root / "apache/build_server.py", "--offline", "--jobs", min(args.jobs, 16)], dep_root)
            apache_stage = stage / "apache"
            shutil.copytree(dep_root / "3rd_party/apache/install", apache_stage, symlinks=False)
            module = apache_stage / "modules/mod_cmotive.so"
            w.require(module.is_file(), "Apache module missing from the installed SDK.")
            run.run([apache_stage / "bin/httpd", "-v"])
            run.data["apache"] = {"stage": str(apache_stage), "module_sha256": w.sha(module),
                                  "scope": "Built and version-smoked; not full Apache integration qualification."}
        run.data.update(stage=str(stage), artifacts=artifacts)
        run.close("NATIVE_CMAKE_BUILD_AND_SMOKE_COMPLETED_WITH_SKIPS" if run.data["ctest"]["skipped"]
                  else "NATIVE_CMAKE_BUILD_AND_SMOKE_COMPLETED_NOT_QUALIFIED")
        return 0
    except BaseException as error:
        run.close("FAIL", error=str(error))
        raise


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="host", required=True)
    win = sub.add_parser("windows", help="Windows VS2022/2026 CMake matrix")
    win.add_argument("--platform", default="auto", help="auto, x86/Win32, x64, ARM/ARM32, ARM64, all")
    win.add_argument("--configuration", choices=CONFIGS, default="Release")
    win.add_argument("--profile", choices=("core", "full"), default="core")
    win.add_argument("--mode", choices=w.MODES, default="auto")
    win.add_argument("--action", choices=("build", "rebuild", "configure", "clean", "diagnose"), default="build")
    win.add_argument("--toolset", choices=("auto", "v143", "v145", "ClangCL"), default="auto")
    win.add_argument("--manifest", type=Path)
    win.add_argument("--prepare-sdk", action="store_true")
    win.add_argument("--no-auto-sdk", action="store_true", help="Require a pre-registered SDK")
    win.add_argument("--offline", action="store_true", help="Use local verified SDK sources only")
    win.add_argument("--sdk-root", type=Path)
    unix = sub.add_parser("unix", help="Native Linux/macOS/Unix CMake build, test and stage")
    unix.add_argument("--arch", default="auto", help="auto, x86, x64, arm32, arm64")
    unix.add_argument("--configuration", choices=w.CONFIGS, default="Release")
    unix.add_argument("--profile", choices=("auto", "core", "full"), default="auto")
    unix.add_argument("--cc", default=os.environ.get("CC", "cc"))
    unix.add_argument("--make", default="gmake" if platform.system() in ("FreeBSD", "OpenBSD", "NetBSD", "DragonFly") else "make")
    unix.add_argument("--generator", help="CMake generator; uses host default if omitted")
    unix.add_argument("--parrot-source", type=Path)
    unix.add_argument("--parrot-library", type=Path)
    unix.add_argument("--network-prefix", type=Path)
    unix.add_argument("--lzma-include", type=Path)
    unix.add_argument("--lzma-library", type=Path)
    unix.add_argument("--lzma-runtime", type=Path)
    unix.add_argument("--lzma-static", action="store_true")
    unix.add_argument("--offline", action="store_true", help="Use only local checksum-verified XZ source when automatically preparing liblzma")
    unix.add_argument("--system-lzma", action="store_true", help="Use the host system liblzma development SDK instead of the pinned private source build (not macOS)")
    unix.add_argument("--allow-linux-lzma-abi-shim", action="store_true", help="Explicit Linux diagnostic without SDK headers; never production qualification")
    unix.add_argument("--native-provider-build-tools", action="store_true", help="Experimental native CMake/CTest and source-built patchelf for fresh Linux x64 or ARM64 full provider build")
    unix.add_argument("--with-apache", action="store_true", help="Also build pinned Apache server/module with fresh full Linux x64 dependencies")
    for p in (win, unix):
        p.add_argument("--experimental-portable-ldouble", action="store_true", help="Opt into incomplete portable binary80; not production qualification")
        p.add_argument("--xz-archive", type=Path)
        p.add_argument("--xz-sha256")
        p.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if not 1 <= args.jobs <= 64:
        parser.error("--jobs must be 1..64")
    return args


def main(argv=None):
    args = parse(argv)
    try:
        return windows_build(args) if args.host == "windows" else unix_build(args)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, tarfile.TarError) as error:
        print("CMotive build:", error, file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
