#!/usr/bin/env python3
"""Adversarial receipt-validation tests; synthetic fixtures are never execution proof."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "tools"))
import provider_imap_evidence as evidence


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


class ProviderEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-provider-evidence-unit-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "evidence/provider"
        self.output.mkdir(parents=True)
        self.fixture = evidence.fixture_contract()
        self.compiler = self.root / "unit-compiler"
        self.compiler.write_bytes(b"synthetic compiler identity; never executed")
        self.sdk = self.root / "3rd_party/install"
        for relative in (evidence.RUNNER, evidence.PROBE, "3rd_party/curl_patch.py",
                         "3rd_party/curl-patches.json", "3rd_party/lock.json"):
            destination = self.root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PROJECT / relative, destination)
        (self.root / "tests/network_fixtures.py").write_text("# Synthetic unit input only\n")
        (self.sdk / "lib").mkdir(parents=True)
        (self.sdk / "lib/libcurl.so.4").write_bytes(b"synthetic provider identity; never loaded")
        self.state = {"status": "READY", "synthetic_unit_fixture": True}
        save(self.sdk / "share/cmotive/curl-modification.json", self.state)
        self.verification = mock.patch.object(evidence, "_verify_sdk", return_value=self.state)
        self.verification.start()
        self.addCleanup(self.verification.stop)
        self.binary = self.output / "imap-capability-probe"
        self.binary.write_bytes(b"\x7fELFsynthetic unit probe; never executed")
        for name in ("local-ca.pem", "local-server.pem", "local-wrong.pem"):
            (self.output / name).write_text("synthetic public certificate fixture\n")
        command = [str(self.compiler), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                   "-I" + str(self.sdk / "include"), str(self.root / evidence.PROBE),
                   "-L" + str(self.sdk / "lib"), "-Wl,-rpath," + str(self.sdk / "lib"),
                   "-lcurl", "-ldl", "-o", str(self.binary)]
        compilation = self.process(self.output / "compile", command, b"", 60, 1000)
        provider_sha = evidence.sha(self.sdk / "lib/libcurl.so.4")
        outcomes = []
        for index, definition in enumerate(self.fixture.CASES):
            directory = self.output / definition["name"]
            directory.mkdir()
            save(directory / "definition.json", definition)
            events = self.events(definition)
            save(directory / "peer.json", {"events": events, "errors": []})
            result = {"event": "result", "setup_code": 0, "curl_code": definition["result"],
                      "verify_query": 0, "ssl_verify_result": 0 if definition["result"] == 0 else -1,
                      "connection_query": 0, "connection_id": 0, "overflow": 0,
                      "header_bytes": 0, "body_hex": self.fixture.BODY.hex() if definition["result"] == 0 else "",
                      "transfer_ms": 1, "cleanup_ms": 0, "total_ms": 1}
            rows = [{"event": "provider", "version": "synthetic", "path": str(self.sdk / "lib/libcurl.so.4")}, result]
            raw = b"".join((json.dumps(row) + "\n").encode() for row in rows)
            command = [str(self.binary), str(40000 + index), "/tmp/unit-provider-ca/ca.pem",
                       definition["policy"], str(int(definition["caller_ir"])), str(int(definition["implicit_tls"]))]
            self.process(directory, command, raw, 8, 1001 + index)
            outcomes.append({"status": "PASS", "definition": copy.deepcopy(definition), "result": result,
                             "loaded_provider": {"path": str(self.sdk / "lib/libcurl.so.4"), "sha256": provider_sha},
                             "event_count": len(events)})
        paths = [self.root / evidence.RUNNER, self.root / evidence.PROBE, self.root / "3rd_party/curl_patch.py",
                 self.root / "3rd_party/curl-patches.json", self.root / "3rd_party/lock.json",
                 self.root / "tests/network_fixtures.py", self.compiler,
                 self.sdk / "share/cmotive/curl-modification.json", self.sdk / "lib/libcurl.so.4"]
        self.report = {"format": 1, "status": "PASS", "scope": "Local public-libcurl conformance only",
                       "started_utc": "2026-12-15T00:00:00+00:00", "finished_utc": "2026-12-15T00:01:00+00:00",
                       "expected_cases": 29, "cases": outcomes, "retry_performed": False, "production_ready": False,
                       "input_identity_unchanged": True, "input_sha256": {str(path): evidence.sha(path) for path in paths},
                       "sdk_state": self.state, "compilation": compilation, "probe_sha256": evidence.sha(self.binary)}
        self.result = self.output / "result.json"
        save(self.result, self.report)

    def process(self, directory, command, stdout, timeout, pid):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "stdout.log").write_bytes(stdout)
        (directory / "stderr.log").write_bytes(b"")
        started = {"command": command, "cwd": str(self.root), "started_utc": "2026-12-15T00:00:00+00:00",
                   "timeout_seconds": timeout, "pid": pid, "deferred_launch_signals": []}
        save(directory / "started.json", started)
        result = dict(started, exit=0, status="EXITED", seconds=1.0,
                      finished_utc="2026-12-15T00:00:01+00:00",
                      stdout_sha256=evidence.sha(directory / "stdout.log"), stderr_sha256=evidence.sha(directory / "stderr.log"))
        save(directory / "process.json", result)
        return result

    def events(self, definition):
        events = [{"event": "accepted"}]
        def command(name, secure=False, authenticated=False, selected=False):
            events.append({"event": "command", "command": name, "secure": secure,
                           "authenticated": authenticated, "selected": selected})
        def tls():
            events.extend([{"event": "tls-upgrade-attempt", "certificate": definition["certificate"]},
                           {"event": "tls-ready", "version": "TLSv1.3"}])
        phase = definition["expected_phase"]
        if definition["implicit_tls"]:
            tls()
            command("CAPABILITY", secure=True)
        else:
            command("CAPABILITY")
            events.append({"event": "initial-capabilities-sent"})
            if phase == "initial-capability":
                return events
            command("STARTTLS")
            if phase == "starttls-declined":
                events.append({"event": "starttls-declined"})
                return events
            if phase == "certificate":
                events.append({"event": "tls-upgrade-attempt", "certificate": "wrong"})
                events.append({"event": "tls-client-rejected"})
                return events
            tls()
            command("CAPABILITY", secure=True)
        events.append({"event": "current-capabilities-sent", "report_count": len(definition["reports"]),
                       "completion": definition["completion"], "coalesced": definition["coalesce"]})
        if definition["result"] == 0:
            command("AUTHENTICATE" if definition["auth"] == "PLAIN" else "LOGIN", secure=True)
            if definition["auth"] == "PLAIN":
                events.append({"event": "plain-form", "initial_response": definition["ir"]})
            events.append({"event": "authenticated", "mechanism": definition["auth"]})
            command("SELECT", secure=True, authenticated=True)
            command("UID", secure=True, authenticated=True, selected=True)
            events.append({"event": "body-sent", "size": len(self.fixture.BODY),
                           "sha256": hashlib.sha256(self.fixture.BODY).hexdigest()})
        return events

    def validate(self):
        return evidence.validate_result(self.root, self.result, compiler=self.compiler)

    def reject(self):
        with self.assertRaises((ValueError, AssertionError, OSError)):
            self.validate()

    def change_report(self, callback):
        report = evidence.read_json(self.result)
        callback(report)
        save(self.result, report)

    def case_path(self, index=0):
        return self.output / self.fixture.CASES[index]["name"]

    def change_process(self, callback, index=0, update_started=False):
        directory = self.case_path(index)
        process = evidence.read_json(directory / "process.json")
        callback(process)
        save(directory / "process.json", process)
        if update_started:
            keys = {"command", "cwd", "started_utc", "timeout_seconds", "pid", "deferred_launch_signals"}
            save(directory / "started.json", {key: process[key] for key in keys})

    def change_peer(self, callback, index=0):
        path = self.case_path(index) / "peer.json"
        peer = evidence.read_json(path)
        callback(peer)
        save(path, peer)
        self.change_report(lambda value: value["cases"][index].update(event_count=len(peer["events"])))

    def change_native_result(self, callback, index=0):
        directory = self.case_path(index)
        rows = [json.loads(line) for line in (directory / "stdout.log").read_bytes().splitlines()]
        callback(rows[-1])
        (directory / "stdout.log").write_bytes(b"".join((json.dumps(row) + "\n").encode() for row in rows))
        self.change_process(lambda value: value.update(stdout_sha256=evidence.sha(directory / "stdout.log")), index)
        self.change_report(lambda value: value["cases"][index].update(result=rows[-1]))

    def envelope(self):
        summary = self.validate()
        log = self.root / "evidence/provider.log"
        log.write_text("PASS: " + str(self.result) + "\n")
        return {"name": "imap-capability-provider", "status": "PASS", "exit": 0, "cases": 29,
                "command": [sys.executable, "-B", evidence.RUNNER, "--project", str(self.root),
                            "--output", str(self.output), "--cc", str(self.compiler)],
                "result": self.result.relative_to(self.root).as_posix(), "result_sha256": summary["result_sha256"],
                "evidence_sha256": summary["evidence_sha256"], "log": "evidence/provider.log", "log_sha256": evidence.sha(log)}

    def test_complete_schema_control_and_wrapper(self):
        self.assertEqual(self.validate()["cases"], 29)
        self.assertEqual(evidence.receipt_errors(self.root, self.envelope()), [])

    def test_partial_result_is_rejected(self):
        self.change_report(lambda value: value["cases"].pop())
        self.reject()

    def test_duplicate_case_is_rejected(self):
        self.change_report(lambda value: value["cases"].__setitem__(1, copy.deepcopy(value["cases"][0])))
        self.reject()

    def test_case_reordering_is_rejected(self):
        self.change_report(lambda value: value["cases"].reverse())
        self.reject()

    def test_failed_aggregate_is_rejected(self):
        self.change_report(lambda value: value.update(status="UNEXPECTED_STOPPED"))
        self.reject()

    def test_failed_case_is_rejected(self):
        self.change_report(lambda value: value["cases"][0].update(status="UNEXPECTED_STOPPED"))
        self.reject()

    def test_nonzero_native_exit_is_rejected(self):
        self.change_process(lambda value: value.update(exit=1))
        self.reject()

    def test_timeout_is_rejected(self):
        self.change_process(lambda value: value.update(status="TIMEOUT", exit=-9))
        self.reject()

    def test_deadline_increase_is_rejected(self):
        self.change_process(lambda value: value.update(timeout_seconds=30), update_started=True)
        self.reject()

    def test_missing_process_record_is_rejected(self):
        (self.case_path() / "process.json").unlink()
        self.reject()

    def test_changed_provider_bytes_are_rejected(self):
        (self.sdk / "lib/libcurl.so.4").write_bytes(b"different provider")
        self.reject()

    def test_changed_source_input_is_rejected(self):
        (self.root / "tests/network_fixtures.py").write_text("# different input\n")
        self.reject()

    def test_missing_input_binding_is_rejected(self):
        self.change_report(lambda value: value["input_sha256"].pop(str(self.compiler)))
        self.reject()

    def test_different_sdk_state_is_rejected(self):
        self.change_report(lambda value: value.update(sdk_state={"status": "READY", "different": True}))
        self.reject()

    def test_missing_tls_phase_is_rejected(self):
        self.change_peer(lambda value: value.update(events=[event for event in value["events"] if event["event"] != "tls-ready"]))
        self.reject()

    def test_authentication_without_tls_is_rejected(self):
        self.change_peer(lambda value: next(event for event in value["events"] if event.get("command") == "AUTHENTICATE").update(secure=False))
        self.reject()

    def test_wrong_sasl_form_is_rejected(self):
        self.change_peer(lambda value: next(event for event in value["events"] if event["event"] == "plain-form").update(initial_response=True))
        self.reject()

    def test_wrong_capability_phase_is_rejected(self):
        self.change_peer(lambda value: next(event for event in value["events"] if event["event"] == "current-capabilities-sent").update(report_count=0))
        self.reject()

    def test_wrong_body_rejected_after_consistent_receipt_edits(self):
        self.change_native_result(lambda value: value.update(body_hex="00"))
        self.reject()

    def test_wrong_independent_body_event_is_rejected(self):
        self.change_peer(lambda value: next(event for event in value["events"] if event["event"] == "body-sent").update(size=100))
        self.reject()

    def test_wrong_negative_result_is_rejected(self):
        self.change_native_result(lambda value: value.update(curl_code=67), index=20)
        self.reject()

    def test_negative_prerequisite_cannot_authenticate(self):
        self.change_peer(lambda value: value["events"].append({"event": "authenticated", "mechanism": "PLAIN"}), index=20)
        self.reject()

    def test_overlong_native_cleanup_is_rejected(self):
        self.change_native_result(lambda value: value.update(cleanup_ms=9000, total_ms=9001))
        self.reject()

    def test_wrong_native_policy_is_rejected(self):
        self.change_process(lambda value: value["command"].__setitem__(3, "plain"), update_started=True)
        self.reject()

    def test_duplicate_native_json_field_is_rejected(self):
        directory = self.case_path()
        raw = (directory / "stdout.log").read_text().replace('"curl_code": 0', '"curl_code": 99, "curl_code": 0')
        (directory / "stdout.log").write_text(raw)
        self.change_process(lambda value: value.update(stdout_sha256=evidence.sha(directory / "stdout.log")))
        self.reject()

    def test_symlink_case_directory_is_rejected(self):
        directory = self.case_path()
        relocated = self.root / "moved-case"
        directory.rename(relocated)
        directory.symlink_to(relocated, target_is_directory=True)
        self.reject()

    def test_unknown_proof_addition_invalidates_envelope(self):
        row = self.envelope()
        (self.output / "unrecorded-proof.txt").write_text("added after publication")
        self.assertTrue(evidence.receipt_errors(self.root, row))

    def test_forged_outer_success_cannot_hide_failure(self):
        row = self.envelope()
        row["exit"] = 1
        self.assertTrue(evidence.receipt_errors(self.root, row))

    def test_outer_log_error_cannot_be_hidden_by_updated_hash(self):
        row = self.envelope()
        log = self.root / row["log"]
        log.write_text("ERROR: interrupted\n" + log.read_text())
        row["log_sha256"] = evidence.sha(log)
        self.assertTrue(evidence.receipt_errors(self.root, row))

    def test_result_path_escape_is_rejected(self):
        row = self.envelope()
        row["result"] = "../result.json"
        self.assertTrue(evidence.receipt_errors(self.root, row))


if __name__ == "__main__":
    unittest.main(verbosity=2)
