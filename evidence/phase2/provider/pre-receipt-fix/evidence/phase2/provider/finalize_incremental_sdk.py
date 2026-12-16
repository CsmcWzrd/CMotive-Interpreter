#!/usr/bin/env python3
"""Execute the existing probe/publication contract for a bounded SDK update.

The four changed providers are freshly compiled before invoking this script.
The eight other providers are inherited from the verified development
checkpoint. This is not the full clean-source provider-build qualification.
"""
from pathlib import Path
import datetime
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "3rd_party"
PREFIX = BASE / "install"
HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(BASE))
import backend_providers
import curl_patch


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def execute(label, command, timeout):
    env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    env.update(LANG="C", LC_ALL="C")
    log = BASE / "logs" / (label + ".log")
    started = time.monotonic()
    with log.open("wb") as stream:
        result = subprocess.run(
            ["timeout", "--signal=TERM", "--kill-after=10s", str(timeout) + "s", *command],
            cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
        )
    record = {
        "command": command, "exit_status": result.returncode,
        "timeout_seconds": timeout, "elapsed_seconds": time.monotonic() - started,
        "environment_policy": "PATH/HOME plus LANG=C and LC_ALL=C; no loader overrides",
        "log": str(log), "log_sha256": digest(log),
    }
    (BASE / "provenance" / (label + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    if result.returncode:
        raise RuntimeError(label + " failed with exit " + str(result.returncode))
    return record


def main():
    for name in backend_providers.NAMES:
        record = json.loads((BASE / "provenance" / ("backend-" + name + "-build.json")).read_text())
        if record.get("status") != "PROVIDER_SOURCE_BUILD_COMPLETED":
            raise RuntimeError("Incomplete provider build: " + name)
    include = "-I" + str(PREFIX / "include")
    library = "-L" + str(PREFIX / "lib")
    compiler = shlex.split(os.environ.get("CC", "cc"))
    network = compiler + [
        "-std=c11", "-D_DEFAULT_SOURCE", "-Wall", "-Wextra", "-Werror", include,
        str(BASE / "runtime-feature-probe.c"), library,
        "-Wl,-rpath-link," + str(PREFIX / "lib"), "-lnetsnmp", "-lssh",
        "-lngtcp2", "-lnghttp3", "-lnghttp2", "-lcurl", "-lssl", "-lcrypto",
        "-lz", "-lsqlite3", "-lm", "-pthread", "-o", str(PREFIX / "bin/cmotive-network-probe"),
    ]
    execute("runtime-feature-probe-build", network, 120)
    backend = compiler + [
        "-std=c11", "-O2", "-Wall", "-Wextra", "-Wpedantic", "-Werror", include,
        "-I" + str(PREFIX / "include/libxml2"), str(BASE / "backend-feature-probe.c"),
        library, "-Wl,-rpath,$ORIGIN/../lib", "-lxml2", "-lpcre2-8", "-licuuc",
        "-licudata", "-lm", "-pthread", "-o", str(PREFIX / "bin/cmotive-backend-probe"),
    ]
    execute("backend-feature-probe-build", backend, 120)
    execute("phase2-sdk-relocation", [sys.executable, str(BASE / "relocate.py")], 300)
    backend_state = backend_providers.publish_sdk(BASE, PREFIX)
    curl_state = curl_patch.publish_sdk(BASE, PREFIX)
    backend_providers.verify_sdk(BASE, PREFIX)
    curl_patch.verify_sdk(BASE, PREFIX)
    lock = json.loads((BASE / "lock.json").read_text())
    changed = {"curl", "libxml2", "pcre2", "icu"}
    record = {
        "status": "INCREMENTAL_PRIVATE_SDK_READY", "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "freshly_compiled_providers": sorted(changed),
        "inherited_providers": [row["name"] for row in lock["libraries"] if row["name"] not in changed],
        "scope": "Four selected source builds, configured new-provider upstream checks, feature probes and original/relocated private-loader audit. Not a fresh build of all dependencies or CMotive production qualification.",
        "backend_state_sha256": digest(PREFIX / backend_providers.STATE),
        "curl_state_sha256": digest(PREFIX / curl_patch.STATE),
        "backend_observed_features": backend_state["observed_features"],
        "curl_modification_id": curl_state["inputs"]["modification_id"],
        "loader_audit_sha256": digest(BASE / "provenance/loader-audit.json"),
    }
    (HERE / "incremental-sdk-result.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    try:
        main()
    except BaseException as error:
        (HERE / "finalize-failure.json").write_text(json.dumps({
            "status": "FAILED", "error_type": type(error).__name__,
            "message": str(error), "traceback": traceback.format_exc(),
        }, indent=2) + "\n")
        raise
