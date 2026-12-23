#!/usr/bin/env python3
"""Register a target SDK, or attempt a native VS 2022/2026 Release SDK source build.

No implicit downloads or cross-architecture substitution. Structural SDK
validation is not a guarantee of CRT compatibility, native qualification,
or production readiness. Boost Software License 1.0.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile

import windows_vs2022 as w


def manifest_path(args):
    return (args.manifest or w.ROOT / "windows/sdk" / args.platform /
            (args.configuration + ".json")).resolve()


def sdk_data(args, parrot, library, runtime, lzma_include, lzma_library, lzma_runtime):
    paths = {"parrot_source": parrot, "parrot_library": library,
             "parrot_runtime": runtime, "lzma_include": lzma_include,
             "lzma_library": lzma_library, "lzma_runtime": lzma_runtime}
    return {"format": 1, "platform": args.platform, "configuration": args.configuration,
            "lzma_static": lzma_runtime is None,
            **{k: str(v.resolve(strict=True)) if v is not None else None
               for k, v in paths.items()}}


def publish_manifest(destination, data, mode):
    """Validate before publishing; never overwrite a different local SDK."""
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        w.require(json.loads(destination.read_text(encoding="utf-8-sig")) == data,
                  f"Different manifest already exists; move it aside first: {destination}")
        w.read_sdk(destination, data["platform"], data["configuration"], mode)
        return
    fd, temporary = tempfile.mkstemp(prefix=".sdk-", suffix=".json", dir=destination.parent)
    os.close(fd)
    candidate = Path(temporary)
    try:
        w.save_json(candidate, data)
        w.read_sdk(candidate, data["platform"], data["configuration"], mode)
        # Atomic no-clobber publication on Windows NTFS (and other supporting
        # filesystems). A racing publisher cannot silently replace a manifest.
        os.link(candidate, destination)
    finally:
        candidate.unlink(missing_ok=True)


def register(args):
    data = sdk_data(args, args.parrot_source, args.parrot_library,
                    args.parrot_runtime, args.lzma_include, args.lzma_library,
                    args.lzma_runtime)
    publish_manifest(manifest_path(args), data, args.mode)
    print(f"Validated SDK manifest: {manifest_path(args)}")
    print("PE/COFF and header checks passed; native build and CRT compatibility are not established.")


def safe_member(root, name):
    # Reject Windows alternate data streams, reserved names, traversal, and
    # unsafe names even when inspecting archives on another OS.
    parts = name.rstrip("/").split("/")
    w.require(parts and all(p not in ("", ".", "..") and
              not p.endswith((".", " ")) and not re.search(r'[\\:<>|?*"\x00-\x1f]', p)
              and p.split(".")[0].upper() not in
              {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
               *(f"LPT{i}" for i in range(1, 10))}
              for p in parts), f"Unsafe archive path: {name}")
    return root.joinpath(*parts)


def extract_archive(archive, root):
    """Extract regular files/directories only, into a new private directory."""
    root.mkdir()
    def copy_file(target, source):
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            shutil.copyfileobj(source, out)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                target = safe_member(root, item.filename)
                mode = stat.S_IFMT(item.external_attr >> 16)
                w.require(mode in (0, stat.S_IFREG, stat.S_IFDIR), f"Unsupported ZIP member: {item.filename}")
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    with z.open(item) as source:
                        copy_file(target, source)
    else:
        with tarfile.open(archive, "r:*") as t:
            for item in t:
                target = safe_member(root, item.name)
                w.require(item.isdir() or item.isfile(), f"Unsupported tar member: {item.name}")
                if item.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    with t.extractfile(item) as source:
                        copy_file(target, source)
    entries = list(root.iterdir())
    w.require(len(entries) == 1 and entries[0].is_dir(), "Source archive must have one top-level directory")
    return entries[0]


def unique_file(directory, names):
    matches = [directory / name for name in names if (directory / name).is_file()]
    w.require(len(matches) == 1, f"Expected exactly one of {names} in {directory}; found {matches}")
    return matches[0]


def build_source(args):
    """Source-build candidate: native Release only; preserve logs on failure."""
    w.require(os.name == "nt", "SDK source build requires Windows; register can run on any host")
    w.require(args.configuration == "Release",
              "Automated source recipe is Release only; register separately prepared SDKs for other configurations")
    target = w.MACHINES[args.platform]
    w.require(w.native_machine() == target,
              "Parrot configure executes target programs; prepare on a matching native Windows host")
    import windows_sdk_bootstrap as bootstrap
    cmake, _, env = bootstrap.cmake_tools(args.platform, target, True, toolset=args.toolset)
    selected = bootstrap.selected_toolchain(env, args.platform, args.toolset)
    w.require(selected["toolset"] in ("v143", "v145"), "SDK source preparation needs MSVC")
    programs = {name: shutil.which(name, path=env.get("PATH", "")) for name in ("cl.exe", "nmake.exe", "perl.exe")}
    programs["cmake.exe"] = cmake
    w.require(all(programs.values()), f"Missing required tool(s): {[k for k,v in programs.items() if not v]}")
    # Avoid legacy Parrot makefile/short-name failures and protect the existing
    # project and SDK. User chooses a new, writable path without spaces.
    workspace = args.sdk_root.resolve()
    w.require(not any(c.isspace() or c in '&|<>^%!;()' for c in str(workspace)),
              "Use a fresh SDK root without spaces or command-shell metacharacters, e.g. C:\\CMotiveSDK\\ARM64-Release")
    w.require(not workspace.exists(), f"SDK root already exists; choose a fresh path: {workspace}")
    w.require(not manifest_path(args).exists(), "Manifest already exists; move it aside before source preparation")
    xz_archive = args.xz_archive.resolve(strict=True)
    w.require(re.fullmatch(r"[0-9a-fA-F]{64}", args.xz_sha256) is not None
              and w.sha(xz_archive) == args.xz_sha256.lower(),
              "XZ source SHA-256 mismatch; use an independently verified source archive")
    patch_manifest = json.loads((w.ROOT / "vendor/parrot-runtime-patches.json").read_text(encoding="utf-8"))
    parrot_archive = w.ROOT / "vendor" / patch_manifest["base_archive"]
    w.require(w.sha(parrot_archive) == patch_manifest["base_sha256"], "Bundled Parrot source archive SHA-256 mismatch")
    workspace.mkdir(parents=True)
    receipt = {"format": 1, "status": "RUNNING", "platform": args.platform,
               "configuration": args.configuration, "toolset": selected["toolset"], "toolchain": selected, "started_utc": w.utc(),
               "qualification": False, "commands": [],
               "inputs": {"parrot_sha256": w.sha(parrot_archive), "xz_sha256": w.sha(xz_archive)}}
    def save():
        w.save_json(workspace / "sdk-preparation-receipt.json", receipt)
    def run(cmd, cwd):
        cmd = list(map(str, cmd))
        log = workspace / f"{len(receipt['commands']):02d}.log"
        row = {"argv": cmd, "cwd": str(cwd), "log": str(log), "exit": None}
        receipt["commands"].append(row)
        save()
        print(">", subprocess.list2cmdline(cmd), flush=True)
        with log.open("wb") as out:
            result = subprocess.run(cmd, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT)
        row.update(exit=result.returncode, sha256=w.sha(log))
        save()
        w.require(result.returncode == 0, f"Command failed ({result.returncode}); see {log}")
    save()
    try:
        probe = workspace / "probe.c"
        probe.write_text("int main(void) { return 0; }\n", encoding="ascii")
        run([programs["cl.exe"], "/nologo", "/MD", probe, "/Fe:probe.exe"], workspace)
        w.require(w.pe_machine(workspace / "probe.exe", False) == target,
                  "Compiler target is not the requested architecture; select the matching developer prompt")
        run([workspace / "probe.exe"], workspace)
        parrot = extract_archive(parrot_archive, workspace / "parrot-source")
        xz = extract_archive(xz_archive, workspace / "xz-source")
        w.require((xz / "CMakeLists.txt").is_file() and (xz / "src/liblzma/api/lzma.h").is_file(),
                  "XZ archive lacks expected source layout")
        run([programs["perl.exe"], w.ROOT / "tools/apply_parrot_patches.pl", parrot], workspace)
        # Explicit MSVC flags avoid accidentally inheriting MinGW flags from
        # the Perl distribution. Parrot 8.2 predates ARM64: this is an
        # unqualified build recipe, not proof that upstream compiles.
        run([programs["perl.exe"], "Configure.pl", "--nomanicheck",
             "--cc=cl", "--cxx=cl", "--link=link", "--ld=link", "--make=nmake",
             "--ccflags=-nologo -GF -W4 -MD -DWIN32 -D_CONSOLE -DNO_STRICT",
             "--ldflags=-nologo", "--linkflags=-nologo", "--disable-static",
             "--intval=long long", "--floatval=double",
             "--without-gmp", "--without-libffi", "--without-icu", "--without-gettext",
             "--without-opengl", "--without-readline", "--without-pcre", "--without-zlib"], parrot)
        run([programs["nmake.exe"], "/nologo"], parrot)
        # Verify the generated configuration agrees with the executed compiler
        # and the actual PE output. An emulated Perl host must not determine it.
        config = (parrot / "include/parrot/config.h").read_text(encoding="utf-8")
        cpu = {"Win32": "i386", "x64": "amd64", "ARM": "arm", "ARM64": "aarch64"}[args.platform]
        width = 8 if args.platform in ("x64", "ARM64") else 4
        w.require(re.search(r'^#define\s+PARROT_CPU_ARCH\s+"' + cpu + r'"\s*$', config, re.M) is not None
                  and re.search(r'^#define\s+PTR_SIZE\s+' + str(width) + r'\s*$', config, re.M) is not None,
                  "Generated Parrot compiler architecture or pointer width differs from target")
        w.require(w.pe_machine(parrot / "parrot.exe", False) == target, "Parrot output machine is not the requested architecture")
        run([parrot / "parrot.exe", "--version"], parrot)
        lzma_build, lzma_install = workspace / "xz-build", workspace / "xz-install"
        cmake_args = [programs["cmake.exe"], "-S", xz, "-B", lzma_build,
                      *bootstrap.generator_args(selected), "-A", args.platform,
                      "-DCMAKE_CONFIGURATION_TYPES:STRING=Release",
                      "-DCMAKE_TRY_COMPILE_CONFIGURATION:STRING=Release",
                      "-DCMAKE_MSVC_RUNTIME_LIBRARY:STRING=MultiThreadedDLL",
                      "-DBUILD_SHARED_LIBS:BOOL=OFF", "-DBUILD_TESTING:BOOL=OFF",
                      f"-DCMAKE_INSTALL_PREFIX:PATH={lzma_install}"]
        run(cmake_args, workspace)
        run([programs["cmake.exe"], "--build", lzma_build, "--config", "Release", "--parallel", str(args.jobs)], workspace)
        run([programs["cmake.exe"], "--install", lzma_build, "--config", "Release"], workspace)
        data = sdk_data(args, parrot, parrot / "libparrot.lib", parrot / "libparrot.dll",
                        lzma_install / "include",
                        unique_file(lzma_install / "lib", ("liblzma.lib", "lzma.lib")), None)
        publish_manifest(manifest_path(args), data, "native")
        receipt.update(status="SDK_STRUCTURAL_CHECKS_COMPLETED_NOT_QUALIFIED", manifest=str(manifest_path(args)))
        print(f"SDK manifest: {manifest_path(args)}")
    except BaseException as exc:
        receipt.update(status="FAIL_OR_INTERRUPTED", error=str(exc))
        raise
    finally:
        receipt["finished_utc"] = w.utc()
        save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    def common(name):
        p = sub.add_parser(name)
        p.add_argument("--platform", choices=w.MACHINES, required=True)
        p.add_argument("--configuration", choices=w.CONFIGS, default="Release")
        p.add_argument("--manifest", type=Path)
        return p
    p = common("register")
    for name in ("parrot-source", "parrot-library", "parrot-runtime", "lzma-include", "lzma-library"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--lzma-runtime", type=Path, help="Omit for a static liblzma")
    p.add_argument("--mode", choices=("native", "runnable", "compile-only"), default="native")
    p = common("check")
    p.add_argument("--mode", choices=("native", "runnable", "compile-only"), default="native")
    p = common("build")
    p.add_argument("--sdk-root", type=Path, required=True)
    p.add_argument("--xz-archive", type=Path, required=True)
    p.add_argument("--xz-sha256", required=True, help="Independently verified trusted source archive SHA-256")
    p.add_argument("--toolset", choices=("auto", "v143", "v145"), default="auto")
    p.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    try:
        if args.action == "register":
            register(args)
        elif args.action == "check":
            w.read_sdk(manifest_path(args), args.platform, args.configuration, args.mode)
            print(f"SDK structural checks completed: {manifest_path(args)} (not a native build)")
        else:
            w.require(1 <= args.jobs <= 64, "--jobs must be 1..64")
            build_source(args)
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print(f"CMotive SDK preparation: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
