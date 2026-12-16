#!/usr/bin/env python3
"""Bounded helper controls only; no clean-build or product-qualification credit."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time


STAGE = Path(__file__).resolve().parent
ROOT = STAGE.parents[1] / "cmotive-phase2"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    started = time.monotonic()
    staged = STAGE / "check_clean_build.py"
    source = staged.read_text()
    tree = ast.parse(source, filename=str(staged))
    compile(tree, str(staged), "exec")
    names = {"require", "expected_source_version", "require_command_version"}
    functions = [item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name in names]
    assert {item.name for item in functions} == names
    scope = {"re": re}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(staged), "exec"), scope)
    parse = scope["expected_source_version"]
    verify = scope["require_command_version"]
    header = (ROOT / "src/version.h").read_bytes()
    expected = parse(header)
    rows = []

    def control(name, function, *, rejects=False):
        try:
            function()
        except RuntimeError as error:
            if not rejects:
                raise
            rows.append({"name": name, "status": "PASS", "observed": "REJECTED", "message": str(error)})
        else:
            assert not rejects, "negative input unexpectedly accepted: " + name
            rows.append({"name": name, "status": "PASS", "observed": "ACCEPTED"})

    control("captured-current-header", lambda: parse(header))
    assert expected == "0.9.0-dev"
    control("commented-out-decoy-ignored", lambda: parse(b'/*\n#define CMOTIVE_VERSION "4.5.6"\n*/\n' + header))
    assert parse(b'/*\n#define CMOTIVE_VERSION "4.5.6"\n*/\n' + header) == expected
    malformed_headers = {
        "missing-definition": b"#define OTHER_VERSION 1\n",
        "duplicate-same-definition": header + b'#define CMOTIVE_VERSION "0.9.0-dev"\n',
        "duplicate-other-definition": header + b'# define CMOTIVE_VERSION "4.5.6"\n',
        "duplicate-malformed-definition": header + b"#define CMOTIVE_VERSION(value) value\n",
        "nonliteral-definition": b"#define CMOTIVE_VERSION PROJECT_VERSION\n",
        "definition-trailing-tokens": b'#define CMOTIVE_VERSION "0.9.0-dev" extra\n',
        "definition-unclosed-quote": b'#define CMOTIVE_VERSION "0.9.0-dev\n',
        "definition-continued": b'#define CMOTIVE_VERSION \\\n"0.9.0-dev"\n',
        "definition-comment-only": b'/*\n#define CMOTIVE_VERSION "0.9.0-dev"\n*/\n',
        "definition-unclosed-comment": b'/*\n#define CMOTIVE_VERSION "0.9.0-dev"\n',
        "definition-undefined-afterward": header + b"#undef CMOTIVE_VERSION\n",
        "non-ascii-header": header + b"\xff\n",
    }
    for name, data in malformed_headers.items():
        control(name, lambda data=data: parse(data), rejects=True)

    observed = []
    env = {key: value for key, value in os.environ.items()
           if key not in {"LD_LIBRARY_PATH", "LD_PRELOAD", "LD_AUDIT"} and not key.startswith("CMOTIVE_")}
    for name in ("CMotive", "CMotiveBCC"):
        binary = ROOT / "bin" / name
        result = subprocess.run([str(binary), "--version"], cwd=ROOT, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        assert result.returncode == 0 and result.stderr == b""
        output = result.stdout.decode("ascii")
        observed.append({"command": [str(binary), "--version"], "binary_sha256": sha(binary),
                         "exit_status": result.returncode, "stdout": output,
                         "stderr": result.stderr.decode("ascii")})
        control(name + "-actual-version-output", lambda: verify(output, name, expected))
        mutations = {
            "old-version": output.replace(expected, "0.8.0", 1),
            "extended-version-prefix": output.replace(expected, expected + "-extra", 1),
            "wrong-command": output.replace(name, "CMotiveBCC" if name == "CMotive" else "CMotive", 1),
            "extended-command-prefix": output.replace(name, name + "Extra", 1),
            "wrong-runtime-name": output.replace("; Parrot ", "; OtherRuntime ", 1),
            "missing-runtime-version": output.replace("Parrot 8.2.0-devel", "Parrot", 1),
            "trailing-content": output + "unrelated output\n",
            "duplicate-version-line": output + output,
            "missing-line-terminator": output.removesuffix("\n"),
        }
        for suffix, value in mutations.items():
            control(name + "-" + suffix, lambda value=value: verify(value, name, expected), rejects=True)

    original = json.loads((STAGE / "original.json").read_text())
    assert sha(ROOT / "tools/check_clean_build.py") == original["original_sha256"]
    report = {"format": 1, "status": "PASS", "scope": "staged version helpers only",
              "product_qualification_credit": False, "full_builds_executed": False,
              "canonical_unchanged": True, "expected_command_version": expected,
              "original_sha256": original["original_sha256"], "staged_sha256": sha(staged),
              "controls_sha256": sha(Path(__file__)), "header_sha256": sha(ROOT / "src/version.h"),
              "observed_commands": observed, "controls": rows,
              "accepted_controls": sum(row["observed"] == "ACCEPTED" for row in rows),
              "rejected_controls": sum(row["observed"] == "REJECTED" for row in rows),
              "seconds": round(time.monotonic() - started, 4)}
    (STAGE / "controls-result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "accepted_controls", "rejected_controls", "seconds", "canonical_unchanged")}))


if __name__ == "__main__":
    main()
