#!/usr/bin/env python3
"""Set relative DSO search paths and audit a moved native SDK without loader overrides."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import curl_patch
import backend_providers

BASE = Path(__file__).resolve().parent
SYSTEM_LIBRARIES = {"libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1",
                    "libresolv.so.2", "libgcc_s.so.1", "libstdc++.so.6", "ld-linux-x86-64.so.2"}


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


def audit(prefix, env):
    entries = []
    for path in elf_files(prefix):
        dynamic = run(["readelf", "-d", str(path)], env)
        # The real ICU data DSO can have no DT_NEEDED entries. Retain its
        # observed SONAME/hash without trying to run ldd on a static data image.
        needed = re.findall(r"\(NEEDED\).*?\[(.*?)\]", dynamic)
        loaded = run(["ldd", str(path)], env) if needed else ""
        if "not found" in loaded:
            raise RuntimeError("Unresolved native dependency: " + loaded)
        for name, destination in re.findall(r"^\s*(\S+)\s+=>\s+(\S+)", loaded, re.M):
            if name not in SYSTEM_LIBRARIES and not Path(destination).resolve().is_relative_to(prefix.resolve()):
                raise RuntimeError("Unexpected system-library fallback for " + str(path) + ": " + name + " => " + destination)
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
    env = os.environ.copy()
    for variable in list(env):
        if variable.startswith(("LD_", "DYLD_")) or variable in {
                "OPENSSL_CONF", "OPENSSL_CONF_INCLUDE", "OPENSSL_MODULES", "ICU_DATA"}:
            env.pop(variable, None)
    commands = []
    materialized = []
    removed_libtool_metadata = []
    if not args.audit_only:
        patchers = [path for path in (BASE / "tools/patchelf").rglob("patchelf") if path.is_file()]
        if len(patchers) != 1:
            raise SystemExit("Verified patchelf build tool is unavailable")
        for path in elf_files(prefix):
            relative = os.path.relpath(prefix / "lib", path.parent)
            runpath = "$ORIGIN" if relative == "." else "$ORIGIN/" + relative
            command = [str(patchers[0]), "--set-rpath", runpath, str(path)]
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
    original = audit(prefix, env)
    backend_original = backend_providers.validate_probe(json.loads(run([str(prefix / "bin/cmotive-backend-probe")], env)))
    target = BASE / "build/relocated-sdk"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(prefix, target, symlinks=True)
    moved = audit(target, env)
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
              "system_runtime_allowlist": sorted(SYSTEM_LIBRARIES), "passed": True}
    (BASE / "provenance/loader-audit.json").write_text(json.dumps(report, indent=2) + "\n")
    print(capabilities)
    print("Private shared-library resolution passed before and after relocation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
