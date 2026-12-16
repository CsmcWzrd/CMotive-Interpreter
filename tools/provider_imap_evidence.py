#!/usr/bin/env python3
"""Validate retained, bounded public-libcurl capability evidence without rerunning it.

Only this checkout's hash-pinned fixture/verifier code is imported. Subject
snapshots supply data and artifacts, never executable validation modules.
This proves the declared local fixture scope, not full IMAP4rev2 conformance.
"""
from __future__ import annotations

import datetime
import functools
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path, PurePosixPath
import stat
import types

TRUSTED = Path(__file__).resolve().parents[1]
RUNNER = "tests/provider_imap/tests/run_capability_cases.py"
PROBE = "tests/provider_imap/tests/imap_capability_probe.c"
RUNNER_SHA256 = "fcfd941a83b7cacff46daf8e8ffe385a1ce9a8992f9d6153139e638c13810ee3"
PROBE_SHA256 = "f43cb9ae5870ca31f1f72ca42e9f415a458bfbb42c03f2fd97f16ccd6ec2a7ec"
HELPER_SHA256 = "a65110f0dfb2ede48df13a13b79be4831003429e42d1892eb9bbafdf6ecd195f"
CASE_COUNT = 29


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path):
    path = Path(path)
    require(stat.S_ISREG(path.lstat().st_mode), "Expected a regular evidence/input file: " + str(path))
    return path


def sha(path):
    path = regular(path)
    before = path.stat()
    digest = hashlib.sha256()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        after = os.fstat(stream.fileno())
    key = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
    require(key(before) == key(after) == key(path.lstat()), "Evidence file changed while hashing")
    return digest.hexdigest()


def safe_path(root, name):
    require(isinstance(name, str) and name and "\\" not in name and ":" not in name,
            "Invalid evidence path")
    relative = PurePosixPath(name)
    require(not relative.is_absolute() and all(part not in ("", ".", "..") for part in name.split("/")),
            "Evidence path escapes its project")
    current = Path(root)
    for part in relative.parts[:-1]:
        current /= part
        require(stat.S_ISDIR(current.lstat().st_mode), "Linked or missing evidence directory")
    return regular(Path(root) / relative)


def _pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "Duplicate JSON evidence field: " + key)
        result[key] = value
    return result


def read_json(path, maximum=4 * 1024 * 1024):
    path = regular(path)
    require(path.stat().st_size <= maximum, "Evidence JSON exceeds its bound")
    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_pairs,
                       parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON number")))
    require(isinstance(value, dict), "Expected an evidence object")
    return value


@functools.lru_cache(maxsize=None)
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    require(spec is not None and spec.loader is not None, "Cannot load trusted validation code")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture_contract():
    require(sha(TRUSTED / RUNNER) == RUNNER_SHA256 and sha(TRUSTED / PROBE) == PROBE_SHA256,
            "Trusted capability fixture identity changed; review and update its evidence contract")
    fixture = _load("cmotive_provider_imap_fixture", str(TRUSTED / RUNNER))
    require(len(fixture.CASES) == CASE_COUNT and
            len({case["name"] for case in fixture.CASES}) == CASE_COUNT,
            "Trusted capability case inventory differs")
    return fixture


def _verify_sdk(root):
    helper_path = TRUSTED / "3rd_party/curl_patch.py"
    require(sha(helper_path) == HELPER_SHA256, "Trusted modified-curl verifier identity changed")
    helper = _load("cmotive_provider_imap_sdk_verifier", str(helper_path))
    return helper.verify_sdk(Path(root) / "3rd_party", Path(root) / "3rd_party/install")


def _stamp(value):
    require(isinstance(value, str), "Missing evidence timestamp")
    result = datetime.datetime.fromisoformat(value)
    require(result.tzinfo is not None, "Evidence timestamp lacks timezone")
    return result


def _process(directory, command, root, timeout):
    require(stat.S_ISDIR(directory.lstat().st_mode), "Linked or missing native fixture directory")
    process = read_json(directory / "process.json")
    require(process.get("status") == "EXITED" and type(process.get("exit")) is int and process["exit"] == 0,
            "Native provider fixture did not exit successfully")
    require(process.get("command") == command and process.get("cwd") == str(root) and
            type(process.get("timeout_seconds")) is int and process["timeout_seconds"] == timeout,
            "Native provider fixture invocation/deadline differs")
    require(type(process.get("pid")) is int and process["pid"] > 0 and
            process.get("deferred_launch_signals") == [], "Native provider fixture launch was interrupted")
    require(type(process.get("seconds")) in (int, float) and math.isfinite(process["seconds"]) and
            process["seconds"] >= 0, "Invalid native fixture elapsed time")
    require(_stamp(process.get("finished_utc")) >= _stamp(process.get("started_utc")),
            "Native provider fixture time order differs")
    started = read_json(directory / "started.json")
    keys = {"command", "cwd", "started_utc", "timeout_seconds", "pid", "deferred_launch_signals"}
    require(set(started) == keys and started == {key: process[key] for key in keys},
            "Native provider fixture launch record differs")
    require(not (directory / "interrupted.json").exists(), "Interrupted native fixture evidence is present")
    for label in ("stdout", "stderr"):
        require(sha(directory / (label + ".log")) == process.get(label + "_sha256"),
                "Native fixture output digest differs: " + label)
    return process


def validate_result(root, result_path, *, compiler="/usr/bin/cc"):
    """Return a measured summary or raise; no provider/process is executed."""
    root = Path(root).resolve(strict=True)
    result_path = Path(result_path).absolute()
    require(result_path.is_relative_to(root), "Provider evidence is outside its project")
    result_path = safe_path(root, result_path.relative_to(root).as_posix())
    require(result_path.name == "result.json", "Unexpected provider result filename")
    directory = result_path.parent
    report = read_json(result_path)
    fixture = fixture_contract()
    require(type(report.get("format")) is int and report["format"] == 1 and report.get("status") == "PASS",
            "Provider capability qualification is absent, partial or failed")
    require(report.get("scope") == "Local public-libcurl conformance only", "Provider qualification scope differs")
    require(type(report.get("expected_cases")) is int and report["expected_cases"] == CASE_COUNT and
            report.get("input_identity_unchanged") is True and report.get("retry_performed") is False and
            report.get("production_ready") is False, "Provider result completion/scope flags differ")
    require(_stamp(report.get("finished_utc")) >= _stamp(report.get("started_utc")),
            "Provider result time order differs")
    require("error" not in report, "Successful provider result contains an error")
    sdk = root / "3rd_party/install"
    state = _verify_sdk(root)
    require(report.get("sdk_state") == state, "Provider result references a different current SDK state")
    compiler = Path(compiler)
    require(compiler.is_absolute() and compiler.is_file(), "Invalid explicit native compiler")
    source_inputs = [root / RUNNER, root / PROBE, root / "3rd_party/curl_patch.py",
                     root / "3rd_party/curl-patches.json", root / "3rd_party/lock.json",
                     root / "tests/network_fixtures.py", compiler.resolve(strict=True),
                     sdk / "share/cmotive/curl-modification.json", sdk / "lib/libcurl.so.4"]
    identities = {str(path): sha(path) for path in source_inputs}
    require(report.get("input_sha256") == identities, "Provider/compiler/source input binding differs")
    require(identities[str(root / RUNNER)] == RUNNER_SHA256 and identities[str(root / PROBE)] == PROBE_SHA256 and
            identities[str(root / "3rd_party/curl_patch.py")] == HELPER_SHA256,
            "Subject fixture or verifier is not the reviewed candidate")
    binary = regular(directory / "imap-capability-probe")
    require(binary.stat().st_size <= 8 * 1024 * 1024, "Native fixture binary exceeds its bound")
    with binary.open("rb") as stream:
        magic = stream.read(4)
    require(sha(binary) == report.get("probe_sha256") and magic == b"\x7fELF",
            "Native fixture binary identity differs")
    command = [str(compiler), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
               "-I" + str(sdk / "include"), str(root / PROBE), "-L" + str(sdk / "lib"),
               "-Wl,-rpath," + str(sdk / "lib"), "-lcurl", "-ldl", "-o", str(binary)]
    compilation = _process(directory / "compile", command, root, 60)
    require(report.get("compilation") == compilation, "Aggregate native compilation record differs")
    cases = report.get("cases")
    require(isinstance(cases, list) and len(cases) == CASE_COUNT, "Incomplete or duplicate provider case inventory")
    provider_sha = identities[str(sdk / "lib/libcurl.so.4")]
    ca_path = None
    for expected, actual in zip(fixture.CASES, cases):
        require(isinstance(actual, dict) and actual.get("status") == "PASS" and actual.get("definition") == expected,
                "Provider case status/order/definition differs: " + expected["name"])
        case_directory = directory / expected["name"]
        require(stat.S_ISDIR(case_directory.lstat().st_mode), "Linked or missing provider case directory")
        require(read_json(case_directory / "definition.json") == expected, "Retained provider case definition differs")
        process = read_json(case_directory / "process.json")
        argv = process.get("command")
        require(isinstance(argv, list) and len(argv) == 6 and all(isinstance(value, str) for value in argv),
                "Malformed native provider case invocation")
        require(argv[1].isdigit() and 1 <= int(argv[1]) <= 65535 and
                Path(argv[2]).is_absolute() and Path(argv[2]).name == "ca.pem" and ".." not in Path(argv[2]).parts,
                "Provider case does not use the bounded loopback-port/local-CA contract")
        ca_path = argv[2] if ca_path is None else ca_path
        require(argv[2] == ca_path, "Provider cases use different local CA arguments")
        expected_argv = [str(binary), argv[1], ca_path, expected["policy"],
                         str(int(expected["caller_ir"])), str(int(expected["implicit_tls"]))]
        process = _process(case_directory, expected_argv, root, 8)
        peer = read_json(case_directory / "peer.json", maximum=131072)
        events = peer.get("events")
        require(peer.get("errors") == [] and isinstance(events, list) and 0 < len(events) <= 128 and
                all(isinstance(event, dict) and isinstance(event.get("event"), str) for event in events),
                "Missing, failed or oversized provider peer evidence")
        raw = regular(case_directory / "stdout.log")
        require(raw.stat().st_size <= 131072, "Native provider stdout exceeds its bound")
        for line in raw.read_bytes().splitlines():
            native_row = json.loads(line, object_pairs_hook=_pairs,
                                    parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite native result")))
            require(isinstance(native_row, dict), "Malformed native provider output row")
        observed = fixture.validate_case(expected, process, case_directory,
                                         types.SimpleNamespace(events=events), sdk, provider_sha)
        require(actual == observed, "Aggregate case differs from its independently checked raw proof")
        result = observed["result"]
        integer_fields = ("setup_code", "curl_code", "verify_query", "ssl_verify_result", "connection_query",
                          "connection_id", "overflow", "header_bytes", "transfer_ms", "cleanup_ms", "total_ms")
        require(all(type(result.get(key)) is int for key in integer_fields), "Invalid native result field type")
        require(0 <= result["header_bytes"] <= 32768 and result["transfer_ms"] >= 0 and result["cleanup_ms"] >= 0 and
                result["total_ms"] == result["transfer_ms"] + result["cleanup_ms"] <= 8000,
                "Native fixture output/timing bounds differ")
        plain = [event for event in events if event["event"] == "plain-form"]
        expected_plain = [{"event": "plain-form", "initial_response": expected["ir"]}] if expected["auth"] == "PLAIN" else []
        require(plain == expected_plain, "Retained SASL initial-response form differs")
        current = [event for event in events if event["event"] == "current-capabilities-sent"]
        if expected["expected_phase"] == "refresh":
            require(len(current) == 1 and type(current[0].get("coalesced")) is bool and
                    current[0]["coalesced"] == expected["coalesce"], "Retained capability send mode differs")
        bodies = [event for event in events if event["event"] == "body-sent"]
        expected_bodies = [{"event": "body-sent", "size": len(fixture.BODY),
                            "sha256": hashlib.sha256(fixture.BODY).hexdigest()}] if expected["result"] == 0 else []
        require(bodies == expected_bodies, "Retained independent body oracle differs")
        for event in events:
            if event["event"] == "command":
                require(all(type(event.get(key)) is bool for key in ("secure", "authenticated", "selected")),
                        "Invalid peer command-state fields")
                if event.get("command") in {"AUTHENTICATE", "LOGIN", "SELECT", "UID"}:
                    require(event["secure"] is True, "Authentication/operation preceded TLS")
                if event.get("command") in {"SELECT", "UID"}:
                    require(event["authenticated"] is True, "Mailbox operation preceded authentication")
                if event.get("command") == "UID":
                    require(event["selected"] is True, "UID operation preceded mailbox selection")
    for certificate in ("local-ca.pem", "local-server.pem", "local-wrong.pem"):
        require(regular(directory / certificate).stat().st_size > 0, "Retained public fixture certificate is empty")
    proof_files = {}
    for path in sorted(directory.rglob("*")):
        require(not path.is_symlink(), "Provider proof contains a symlink")
        if path.is_file():
            proof_files[path.relative_to(root).as_posix()] = sha(path)
    require(len(proof_files) < 512, "Provider proof inventory exceeds its bound")
    require(identities == {str(path): sha(path) for path in source_inputs}, "Provider inputs changed during validation")
    return {"status": "PASS", "cases": CASE_COUNT, "result_sha256": sha(result_path),
            "provider_sha256": provider_sha, "evidence_sha256": proof_files}


def receipt_errors(root, row):
    """Validate a qualify_network provider_imap row; suitable for release gates."""
    try:
        root = Path(root).resolve(strict=True)
        require(isinstance(row, dict) and row.get("name") == "imap-capability-provider" and
                row.get("status") == "PASS" and type(row.get("exit")) is int and row["exit"] == 0 and
                type(row.get("cases")) is int and row["cases"] == CASE_COUNT,
                "Missing or failed standalone provider proof")
        result = safe_path(root, row.get("result"))
        command = row.get("command")
        require(isinstance(command, list) and len(command) == 9 and all(isinstance(value, str) for value in command) and
                Path(command[0]).name.startswith("python") and command[1:8] ==
                ["-B", RUNNER, "--project", str(root), "--output", str(result.parent), "--cc"],
                "Standalone provider runner invocation differs")
        summary = validate_result(root, result, compiler=command[8])
        require(row.get("result_sha256") == summary["result_sha256"] and
                row.get("evidence_sha256") == summary["evidence_sha256"], "Standalone provider proof file inventory differs")
        log = safe_path(root, row.get("log"))
        require(sha(log) == row.get("log_sha256") and
                log.read_text(encoding="utf-8") == "PASS: " + str(result) + "\n",
                "Standalone provider runner terminal result/log differs")
        return []
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AssertionError, json.JSONDecodeError) as error:
        return ["IMAP provider evidence: " + str(error)]
