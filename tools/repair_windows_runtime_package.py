#!/usr/bin/env python3
"""Retain P2-154 executable bytes while replacing the Windows runtime scripts."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile

PINS = {
    "ARM64": "e494970b7c16d6ac56206fb1fefba5da81c149ef5a533aeaf04297a566c94b7e",
    "x64": "49c21cbef220780f99d3709c653245e48b32b48e92607e1685a6dbdddaf9e011",
}
SCRIPTS = ("initialize-runtime.bat", "run-sample.bat", "test-numbered-examples.bat")
TEMPLATES = Path(__file__).resolve().parents[1] / "windows/runtime"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def repair(original, output, target):
    original, output = Path(original), Path(output)
    if sha(original.read_bytes()) != PINS[target]:
        raise ValueError("Unrecognized original P2-154 binary archive")
    root = "CMotive-Interpreter-P2-154-Windows-" + target + "/"
    manifest_name = "SHA256SUMS.txt"
    with zipfile.ZipFile(original) as z:
        names = z.namelist()
        if len(set(names)) != len(names) or z.testzip() is not None:
            raise ValueError("Duplicate members or invalid CRC")
        if any(not n.startswith(root) or not n[len(root):] or
               any(p in ("", ".", "..") for p in n.split("/")) or
               "\\" in n or ":" in n for n in names):
            raise ValueError("Unexpected package member")
        payload = {n[len(root):]: z.read(n) for n in names}
        manifest = dict((n, h) for h, n in
                        (line.split("  ", 1) for line in payload.pop(manifest_name).decode().splitlines()))
        if manifest != {n: sha(data) for n, data in payload.items()}:
            raise ValueError("Original package manifest mismatch")
    original_execs = {n: sha(data) for n, data in payload.items() if n.startswith("bin/")}
    for script in SCRIPTS:
        payload[script] = (TEMPLATES / script).read_bytes()
    record = {
        "original_archive": original.name, "original_archive_sha256": PINS[target],
        "target": target, "binary_release": "P2-154", "script_revision": "P2-162",
        "status": "SCRIPT_ONLY_HOTFIX_NOT_NEW_RUNTIME",
        "original_binary_hashes": original_execs,
        "runtime_script_hashes": {n: sha(payload[n]) for n in SCRIPTS},
        "native_execution_verified_here": False,
        "known_runtime_limitations": ["017_floating_types: requires portable binary80 or qualified native x87",
                                      "143_native_sockets_safe and 155_object_net_socket: P2-154 Windows backend unavailable"]
    }
    payload["runtime-script-hotfix.json"] = (json.dumps(record, indent=2) + "\n").encode()
    payload["README.md"] += (
        "\n\n## Initialization Hotfix 2 (P2-162 canonical scripts)\n\n"
        "The original P2-154 executable and DLL bytes are unchanged. The initializer now checks exact "
        "smoke output without FINDSTR's newline-related failure. These scripts are identical to the "
        "P2-162 source templates. Run initialize-runtime.bat, then run-sample.bat and "
        "test-numbered-examples.bat. Native execution was not repeated in this environment. "
        "The three reported Windows runtime failures still require a new P2-162 native build; "
        "this package is not a new runtime release or production qualification.\n"
    ).encode()
    payload[manifest_name] = "".join(f"{sha(payload[n])}  {n}\n" for n in sorted(payload)).encode()
    assert original_execs == {n: sha(data) for n, data in payload.items() if n.startswith("bin/")}
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for n in sorted(payload):
            z.writestr(root + n, payload[n])
    with zipfile.ZipFile(output) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {root+n for n in payload}
        assert all(z.read(root+n) == data for n, data in payload.items())
    record.update(archive=output.name, archive_sha256=sha(output.read_bytes()),
                  verified_payloads=len(payload)-1, manifest_sha256=sha(payload[manifest_name]))
    return record

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", choices=PINS, required=True)
    ap.add_argument("original")
    ap.add_argument("output")
    args = ap.parse_args()
    print(json.dumps(repair(args.original, args.output, args.target), indent=2))
