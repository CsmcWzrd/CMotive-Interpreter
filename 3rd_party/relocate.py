#!/usr/bin/env python3
"""Set relative DSO search paths and audit a moved native SDK without loader overrides."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import platform
import struct
import shutil
import subprocess
import sys
import curl_patch
import backend_providers

BASE = Path(__file__).resolve().parent
SYSTEM_LIBRARIES = frozenset({"libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1",
                              "libresolv.so.2", "libgcc_s.so.1", "libstdc++.so.6"})
# Linux glibc only. Do not treat a foreign loader or another libc ABI as
# harmless merely because its filename starts with ld-linux.
ARCHITECTURES = {
    "x86_64": (62, 2, "ld-linux-x86-64.so.2"),
    "x86": (3, 1, "ld-linux.so.2"),
    "aarch64": (183, 2, "ld-linux-aarch64.so.1"),
    "arm": (40, 1, None),
}
ALIASES = {"amd64": "x86_64", "x64": "x86_64", "i386": "x86", "i486": "x86",
           "i586": "x86", "i686": "x86", "arm64": "aarch64",
           "arm32": "arm", "armv6l": "arm", "armv7l": "arm", "armv8l": "arm",
           "armhf": "arm", "armel": "arm", "armv7hl": "arm"}


def elf_header(path):
    with Path(path).open("rb") as source:
        data = source.read(64)
    if len(data) < 52 or data[:4] != b"\x7fELF" or data[4] not in (1, 2) or data[5] not in (1, 2) or data[6] != 1:
        raise RuntimeError("Invalid or truncated ELF header: " + str(path))
    elf_class, encoding = data[4:6]
    size = 52 if elf_class == 1 else 64
    if len(data) < size:
        raise RuntimeError("Truncated ELF header: " + str(path))
    endian = "<" if encoding == 1 else ">"
    kind, machine, version = struct.unpack_from(endian + "HHI", data, 16)
    flags = struct.unpack_from(endian + "I", data, 36 if elf_class == 1 else 48)[0]
    header_size = struct.unpack_from(endian + "H", data, 40 if elf_class == 1 else 52)[0]
    if version != 1 or header_size != size or kind not in (2, 3):
        raise RuntimeError("Unsupported ELF object header (expected executable/shared object): " + str(path))
    return {"machine": machine, "class": elf_class, "encoding": encoding, "flags": flags}


def architecture_profile(machine, pointer_bytes, header):
    architecture = ALIASES.get(machine.lower(), machine.lower())
    expected = ARCHITECTURES.get(architecture)
    if expected is None:
        raise RuntimeError("Unsupported native Linux ELF architecture: " + machine)
    elf_machine, elf_class, loader = expected
    if (header["machine"], header["class"], header["encoding"]) != (elf_machine, elf_class, 1) or pointer_bytes != 4 * elf_class:
        raise RuntimeError("Host process ELF machine, pointer width or byte order differs from native Linux architecture")
    float_abi = None
    if architecture == "arm":
        flags = header["flags"]
        if flags & 0xff000000 != 0x05000000 or flags & 0x600 not in (0x200, 0x400):
            raise RuntimeError("ARM32 host requires an explicit EABI5 soft/hard-float ABI")
        float_abi = flags & 0x600
        loader = "ld-linux-armhf.so.3" if float_abi == 0x400 else "ld-linux.so.3"
    return {"architecture": architecture, "machine": elf_machine, "class": elf_class,
            "encoding": 1, "arm_float_abi": float_abi, "loader": loader}


def native_profile():
    if platform.system() != "Linux":
        raise RuntimeError("The provider ELF relocation audit requires native Linux")
    return architecture_profile(platform.machine(), struct.calcsize("P"), elf_header(sys.executable))


def check_elf(path, profile):
    header = elf_header(path)
    if any(header[key] != profile[key] for key in ("machine", "class", "encoding")):
        raise RuntimeError("SDK ELF machine, width or byte order differs from native host: " + str(path))
    if profile["architecture"] == "arm":
        flags = header["flags"]
        if flags & 0xff000000 != 0x05000000 or flags & 0x600 != profile["arm_float_abi"]:
            raise RuntimeError("SDK ARM32 EABI/float ABI differs from native host: " + str(path))
    return header


def system_libraries(profile):
    return SYSTEM_LIBRARIES | {profile["loader"]}


def run(command, env):
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    if result.returncode:
        raise RuntimeError(f"Command failed: {command!r}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def elf_files(prefix):
    for path in sorted(prefix.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as source:
            if source.read(4) == b"\x7fELF":
                yield path


def loader_mappings(output):
    """Parse full ldd mappings, including the bare system interpreter path."""
    for line in output.splitlines():
        if not line.strip():
            continue
        address = r" \(0x[0-9a-fA-F]+\)\s*"
        if "=>" not in line:
            if "not found" in line:
                raise RuntimeError("Unresolved native dependency: " + line)
            if re.fullmatch(r"\s*(?:linux-vdso\.so\.1|linux-gate\.so\.1)" + address, line):
                continue
            direct = re.fullmatch(r"\s*(/.+)" + address, line)
            if direct:
                destination = direct.group(1)
                yield Path(destination).name, destination
                continue
            raise RuntimeError("Malformed native dependency mapping: " + line)
        if re.fullmatch(r"\s*\S+\s+=>\s+not found\s*", line):
            raise RuntimeError("Unresolved native dependency: " + line)
        match = re.fullmatch(r"\s*(\S+)\s+=>\s+(.+)" + address, line)
        if not match:
            raise RuntimeError("Malformed native dependency mapping: " + line)
        name, destination = match.groups()
        if not Path(destination).is_absolute():
            raise RuntimeError("Native dependency mapping is not an absolute path: " + line)
        yield name, destination


def audit(prefix, env, profile=None):
    profile = native_profile() if profile is None else profile
    allowed = system_libraries(profile)
    env = dict(env, LANG="C", LC_ALL="C")
    entries = []
    paths = list(elf_files(prefix))
    # Reject a mixed/cross-target tree before running any external ELF tools.
    for path in paths:
        check_elf(path, profile)
    for path in paths:
        dynamic = run(["readelf", "-d", str(path)], env)
        # The real ICU data DSO can have no DT_NEEDED entries. Retain its
        # observed SONAME/hash without trying to run ldd on a static data image.
        needed = re.findall(r"\(NEEDED\).*?\[(.*?)\]", dynamic)
        loaded = run(["ldd", str(path)], env) if needed else ""
        resolved = set()
        for name, destination in loader_mappings(loaded):
            if name in resolved:
                raise RuntimeError("Duplicate native dependency mapping: " + name)
            target = Path(destination).resolve()
            if name not in allowed and not target.is_relative_to(prefix.resolve()):
                raise RuntimeError("Unexpected system-library fallback for " + str(path) + ": " + name + " => " + destination)
            check_elf(target, profile)
            resolved.add(name)
        if set(needed) - resolved:
            raise RuntimeError("Missing resolved DT_NEEDED entries for " + str(path) + ": " + repr(sorted(set(needed) - resolved)))
        entries.append({"path": str(path.relative_to(prefix)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "needed": needed,
                        "soname": next(iter(re.findall(r"\(SONAME\).*?\[(.*?)\]", dynamic)), None),
                        "runpath": re.findall(r"\((?:RUNPATH|RPATH)\).*?\[(.*?)\]", dynamic), "loader": loaded})
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=BASE / "install")
    parser.add_argument("--audit-only", action="store_true")
    args = parser.parse_args()
    prefix = args.prefix.resolve()
    if args.audit_only:
        curl_patch.verify_sdk(BASE, prefix)
        backend_providers.verify_sdk(BASE, prefix)
    for required in ("lib/libcurl.so", "lib/libsqlite3.so", "include/sqlite3.h", "bin/cmotive-network-probe",
                     "lib/libxml2.so.16", "lib/libpcre2-8.so.0", "lib/libicuuc.so.79",
                     "lib/libicudata.so.79", "bin/cmotive-backend-probe"):
        if not (prefix / required).is_file():
            raise SystemExit("SDK missing required artifact: " + str(prefix / required))
    profile = native_profile()
    for path in elf_files(prefix):
        check_elf(path, profile)
    env = os.environ.copy()
    for variable in list(env):
        if variable.startswith(("LD_", "DYLD_")) or variable in {
                "OPENSSL_CONF", "OPENSSL_CONF_INCLUDE", "OPENSSL_MODULES", "ICU_DATA"}:
            env.pop(variable, None)
    commands = []
    materialized = []
    removed_libtool_metadata = []
    if not args.audit_only:
        from build import selected_tool
        patcher = selected_tool(BASE,"patchelf")
        for path in elf_files(prefix):
            relative = os.path.relpath(prefix / "lib", path.parent)
            runpath = "$ORIGIN" if relative == "." else "$ORIGIN/" + relative
            command = [str(patcher), "--set-rpath", runpath, str(path)]
            run(command, env)
            commands.append(command)
        # pkg-config expands pcfiledir at lookup time, so development headers
        # and link flags relocate with the SDK as well as its native DSOs.
        for path in (prefix / "lib/pkgconfig").glob("*.pc"):
            content = path.read_text().replace(str(prefix), "${prefix}")
            content = re.sub(r"^prefix=.*$", "prefix=${pcfiledir}/../..", content, flags=re.M)
            path.write_text(content)
        # Source and runtime packages accept ordinary files, so retain every
        # SONAME alias as a dereferenced file rather than silently omitting it.
        for path in sorted(prefix.rglob("*")):
            if not path.is_symlink():
                continue
            target_path = path.resolve(strict=True)
            if not target_path.is_file() or not target_path.is_relative_to(prefix):
                raise RuntimeError("Unexpected SDK symlink outside its file tree: " + str(path))
            temporary = path.with_name(path.name + ".materialized")
            shutil.copy2(target_path, temporary)
            path.unlink()
            temporary.replace(path)
            materialized.append(str(path.relative_to(prefix)))
        # .pc files provide the portable development metadata. Libtool .la
        # files encode absolute build paths and are unnecessary at runtime.
        for path in (prefix / "lib").rglob("*.la"):
            removed_libtool_metadata.append(str(path.relative_to(prefix)))
            path.unlink()
    original = audit(prefix, env, profile)
    backend_original = backend_providers.validate_probe(json.loads(run([str(prefix / "bin/cmotive-backend-probe")], env)))
    target = BASE / "build/relocated-sdk"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(prefix, target, symlinks=True)
    moved = audit(target, env, profile)
    backend_moved = backend_providers.validate_probe(json.loads(run([str(target / "bin/cmotive-backend-probe")], env)))
    if backend_moved != backend_original:
        raise RuntimeError("Backend provider feature/data result changed after SDK relocation")
    capabilities = run([str(target / "bin/curl"), "--version"], env)
    openssl = run([str(target / "bin/openssl"), "version", "-a"], env)
    feature_probe = run([str(target / "bin/cmotive-network-probe")], env)
    for expected in ("sqlite_compiled=3.55.0", "sqlite_loaded=3.55.0", "sqlite_threadsafe=1", "sqlite_omit_load_extension=1"):
        if expected not in feature_probe.splitlines():
            raise RuntimeError("Relocated SDK feature probe missing: " + expected)
    if "curl 8.24.0" not in capabilities or "HTTP3" not in capabilities or "OpenSSL/3.5.10" not in capabilities:
        raise RuntimeError("Relocated curl does not report the pinned HTTP/3/TLS feature set")
    for protocol in ("http", "https", "smtp", "smtps", "pop3", "pop3s", "imap", "imaps", "telnet", "scp", "sftp"):
        line = next((line for line in capabilities.splitlines() if line.startswith("Protocols:")), "")
        if protocol not in line.split():
            raise RuntimeError("Missing curl protocol: " + protocol)
    report = {"prefix": str(prefix), "relocated_prefix": str(target), "commands": commands,
              "original": original, "relocated": moved, "curl_version": capabilities,
              "backend_feature_probe_original": backend_original, "backend_feature_probe": backend_moved,
              "openssl_version": openssl, "feature_probe": feature_probe, "loader_overrides_removed": True,
              "materialized_soname_aliases": materialized, "removed_libtool_metadata": removed_libtool_metadata,
              "native_elf_profile": profile, "system_runtime_allowlist": sorted(system_libraries(profile)), "passed": True}
    (BASE / "provenance/loader-audit.json").write_text(json.dumps(report, indent=2) + "\n")
    print(capabilities)
    print("Private shared-library resolution passed before and after relocation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
