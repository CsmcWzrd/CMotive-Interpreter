#!/usr/bin/env python3
"""Fetch pinned upstream archives explicitly, then build the network SDK offline.

No runtime component performs downloads. Ordinary HTTPS, certificate checks and
the caller's existing network policy are preserved. This recipe targets the
qualified Linux x86-64 toolchain profile only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="allow exact pinned HTTPS source/build-tool downloads")
    parser.add_argument("--fetch-only", action="store_true", help="retrieve and verify artifacts without compiling")
    parser.add_argument("--audit-sdk", type=Path, help="audit a supplied SDK, recording prebuilt-SDK mode without claiming a fresh build")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine().lower() not in ("x86_64", "amd64"):
        raise SystemExit("This recipe is qualified for Linux x86-64 only; provide a separately built and qualified SDK for another target")
    for name in ("downloads", "sources", "build", "install", "licenses", "provenance", "logs"):
        (BASE / name).mkdir(exist_ok=True)
    lock = json.loads((BASE / "lock.json").read_text())
    if args.audit_sdk:
        curl_patch.verify_sdk(BASE, args.audit_sdk)
        backend_providers.verify_sdk(BASE, args.audit_sdk)
        report = {"mode": "prebuilt-sdk", "sdk": str(args.audit_sdk.resolve()),
                  "fresh_source_build_performed": False, "qualification_limit": "Audit confirms this SDK's observed loader and capability state only"}
        (BASE / "provenance/prebuilt-sdk-mode.json").write_text(json.dumps(report, indent=2) + "\n")
        return subprocess.run([sys.executable, str(BASE / "relocate.py"), "--prefix", str(args.audit_sdk), "--audit-only"]).returncode
    started = time.time()
    online = args.fetch or args.fetch_only
    for item in lock["libraries"]:
        archive = artifact(item, online)
        # The native recipe consumes the successful fetch receipt for ng*.
        receipt = {**item, "name": item["filename"], "bytes": archive.stat().st_size,
                   "exit_status": 0, "digest_verified": True, "cache_sha256_verified": True}
        (BASE / "provenance" / (item["filename"] + ".json")).write_text(json.dumps(receipt, indent=2) + "\n")
    for item in lock.get("build_tool_sources", []):
        artifact(item, online)
    prepare_tools(lock, online)
    if args.fetch_only:
        print("All locked archives and build tools are present and SHA256-verified")
        return 0
    curl_patch.invalidate_sdk(BASE, BASE / "install")
    backend_providers.invalidate_sdk(BASE, BASE / "install")
    for name in lock["build_order"]:
        result = subprocess.run([sys.executable, str(BASE / "build_native.py"), name])
        if result.returncode:
            return result.returncode
    probe_command = ["cc", "-std=c11", "-D_DEFAULT_SOURCE", "-Wall", "-Wextra", "-Werror",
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
    completed_backend = backend_providers.publish_sdk(BASE, BASE / "install")
    modified_curl = curl_patch.publish_sdk(BASE, BASE / "install")
    receipt = {"mode": "source-build", "fresh_source_build_commands_executed": True,
               "target": platform.platform(), "elapsed_seconds": round(time.time() - started, 2),
               "recipe_sha256": sha256(BASE / "build_native.py"), "lock_sha256": sha256(BASE / "lock.json"),
               "exit_status": result.returncode, "libraries": lock["libraries"],
               "curl_modification_state_sha256": sha256(BASE / "install" / curl_patch.STATE),
               "curl_modification_inputs": modified_curl["inputs"],
               "backend_provider_state_sha256": sha256(BASE / "install" / backend_providers.STATE),
               "backend_provider_inputs": completed_backend["inputs"],
               "backend_observed_features": completed_backend["observed_features"],
               "qualification_limit": "A native dependency build does not by itself qualify CMotive or another OS/architecture"}
    (BASE / "provenance/source-build.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
