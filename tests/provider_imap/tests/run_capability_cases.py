#!/usr/bin/env python3
"""Single traversal of local public-libcurl capability conformance cases.

This is an unexecuted candidate until a completed, pinned modified provider is
supplied. It does not build curl, change any product file or contact the Internet.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
BODY = b"refresh-body\r\n"
PASSWORD = b"local-test-password"  # Local fixture only; never included in events.
HELPER_SHA256 = "a65110f0dfb2ede48df13a13b79be4831003429e42d1892eb9bbafdf6ecd195f"
PATCH_SHA256 = "512f30dc18ae8a67ad57f2fd65ece0446f91a06b1040a2845de0858f931da41d"
PATCHED_SOURCE_SHA256 = "d39aef5c4c09043aa5ba281ad31e4c66e6fcc51be732b5b7f92759f48543abd0"
INITIAL = "IMAP4rev1 STARTTLS LOGINDISABLED"


def case(name, reports, *, result=0, auth="PLAIN", ir=False, **options):
    row = dict(name=name, reports=reports, result=result, auth=auth, ir=ir,
               initial=INITIAL, completion="OK", policy="default", caller_ir=False,
               implicit_tls=False, coalesce=False, certificate="server",
               starttls_status="OK", completion_text="capabilities complete",
               expected_phase="refresh")
    row.update(options)
    return row


CASES = [
    case("plain-continuation-after-upgrade", ["IMAP4rev1 AUTH=PLAIN"]),
    case("plain-with-current-login-disabled", ["IMAP4rev1 AUTH=PLAIN LOGINDISABLED"]),
    case("login-fallback-current-list", ["IMAP4rev1"], auth="LOGIN"),
    case("login-current-denial", ["IMAP4rev1 LOGINDISABLED"], result=67, auth=None),
    case("login-new-current-denial", ["IMAP4rev1 LOGINDISABLED"], result=67,
         auth=None, initial="IMAP4rev1 STARTTLS"),
    case("explicit-plain-policy-no-mechanism", ["IMAP4rev1"], result=67,
         auth=None, policy="plain"),
    case("sasl-ir-retained", ["IMAP4rev1 AUTH=PLAIN SASL-IR"], ir=True,
         initial=INITIAL + " SASL-IR"),
    case("sasl-ir-newly-advertised", ["IMAP4rev1 AUTH=PLAIN SASL-IR"], ir=True),
    case("sasl-ir-withdrawn", ["IMAP4rev1 AUTH=PLAIN"],
         initial=INITIAL + " SASL-IR"),
    case("explicit-sasl-ir-option", ["IMAP4rev1 AUTH=PLAIN"], ir=True,
         caller_ir=True),
    case("two-identical-report-writes", ["IMAP4rev1 AUTH=PLAIN"] * 2),
    case("two-identical-coalesced-reports", ["IMAP4rev1 AUTH=PLAIN"] * 2,
         coalesce=True),
    case("latest-report-withdraws-login-denial", [
        "IMAP4rev1 LOGINDISABLED AUTH=PLAIN SASL-IR", "IMAP4rev1"], auth="LOGIN"),
    case("latest-report-adds-login-denial", [
        "IMAP4rev1", "IMAP4rev1 LOGINDISABLED"], result=67, auth=None),
    case("latest-report-withdraws-ir", [
        "IMAP4rev1 AUTH=PLAIN SASL-IR", "IMAP4rev1 AUTH=PLAIN"]),
    case("latest-report-adds-ir", [
        "IMAP4rev1 AUTH=PLAIN", "IMAP4rev1 AUTH=PLAIN SASL-IR"], ir=True),
    case("latest-report-withdraws-plain-mechanism", [
        "IMAP4rev1 AUTH=PLAIN", "IMAP4rev1"], policy="plain", result=67, auth=None),
    case("latest-report-adds-plain-mechanism", [
        "IMAP4rev1 LOGINDISABLED", "IMAP4rev1 LOGINDISABLED AUTH=PLAIN"], policy="plain"),
    case("case-insensitive-and-extension-atoms", [
        "iMaP4rEv1 aUtH=pLaIn X-CMOTIVE-EXTENSION"], completion="oK"),
    case("human-completion-text-is-opaque", ["IMAP4rev1 AUTH=PLAIN"],
         completion_text="LOGINDISABLED SASL-IR AUTH=LOGIN {123}"),
    case("refresh-no-without-report", [], completion="NO", result=8, auth=None),
    case("refresh-bad-without-report", [], completion="BAD", result=8, auth=None),
    case("refresh-no-after-report", ["IMAP4rev1 AUTH=PLAIN"],
         completion="NO", result=8, auth=None),
    case("refresh-bad-after-report", ["IMAP4rev1 AUTH=PLAIN"],
         completion="BAD", result=8, auth=None),
    case("refresh-no-without-old-denial", [], completion="NO", result=8,
         auth=None, initial="IMAP4rev1 STARTTLS"),
    case("required-starttls-not-offered", [], initial="IMAP4rev1",
         result=64, auth=None, expected_phase="initial-capability"),
    case("required-starttls-declined", [], starttls_status="NO",
         result=64, auth=None, expected_phase="starttls-declined"),
    case("verified-implicit-tls-baseline", ["IMAP4rev1 AUTH=PLAIN"],
         implicit_tls=True),
    case("hostname-verification-rejection", [], certificate="wrong",
         result=60, auth=None, expected_phase="certificate"),
]


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def load_pinned_helper(path):
    require(sha(path) == HELPER_SHA256, "Reviewed curl SDK verifier identity differs")
    spec = importlib.util.spec_from_file_location("cmotive_reviewed_curl_patch", path)
    require(spec is not None and spec.loader is not None, "Cannot load pinned verifier")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Fixture:
    """One bounded local connection; events contain no credential material."""
    def __init__(self, definition, context):
        self.definition, self.context = definition, context
        self.events, self.errors = [], []
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.connection = None
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(8)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.deadline = None

    def event(self, name, **values):
        with self.lock:
            require(len(self.events) < 128, "Fixture event bound")
            self.events.append(dict(event=name, **values))

    def line(self, connection):
        value = bytearray()
        while len(value) < 4096:
            left = self.deadline - time.monotonic()
            require(left > 0, "Fixture conversation deadline")
            connection.settimeout(left)
            chunk = connection.recv(1)
            if not chunk:
                require(not value, "Partial command before EOF")
                return b""
            value += chunk
            if value.endswith(b"\r\n"):
                return bytes(value)
        raise AssertionError("Fixture command exceeds bound")

    def send(self, connection, value):
        require(len(value) <= 32768, "Fixture response bound")
        connection.sendall(value)

    def upgrade(self, connection):
        self.event("tls-upgrade-attempt", certificate=self.definition["certificate"])
        try:
            upgraded = self.context.wrap_socket(connection, server_side=True)
        except ssl.SSLError:
            if self.definition["certificate"] == "wrong":
                self.event("tls-client-rejected")
                return None
            raise
        with self.lock:
            self.connection = upgraded
        self.event("tls-ready", version=upgraded.version())
        return upgraded

    def run(self):
        connection = None
        try:
            connection, address = self.listener.accept()
            require(address[0] == "127.0.0.1", "Non-loopback connection")
            self.deadline = time.monotonic() + 8
            connection.settimeout(8)
            with self.lock:
                self.connection = connection
            self.event("accepted")
            self.conversation(connection)
        except (ssl.SSLError, ConnectionResetError, BrokenPipeError):
            if self.definition["certificate"] == "wrong":
                self.event("tls-client-rejected")
            elif self.definition["result"] != 0:
                self.event("client-closed-after-rejection")
            elif not self.stop.is_set():
                self.errors.append(traceback.format_exc())
        except Exception:
            if not self.stop.is_set():
                self.errors.append(traceback.format_exc())
        finally:
            with self.lock:
                last = self.connection
            if last:
                with contextlib.suppress(OSError):
                    last.close()
            if connection and connection is not last:
                with contextlib.suppress(OSError):
                    connection.close()

    def conversation(self, connection):
        c = self.definition
        secure = authenticated = selected = refresh_complete = False
        capability_count = 0
        if c["implicit_tls"]:
            connection = self.upgrade(connection)
            if connection is None:
                return
            secure = True
        self.send(connection, b"* OK CMotive local capability fixture\r\n")
        while True:
            raw = self.line(connection)
            if not raw:
                self.event("client-eof")
                return
            # Do not retain raw command lines: LOGIN and SASL contain credentials.
            words = shlex.split(raw[:-2].decode("ascii"), posix=True)
            require(len(words) >= 2, "Missing command/tag")
            tag, command = words[0].encode("ascii"), words[1].upper()
            arguments = words[2:]
            self.event("command", command=command, secure=secure,
                       authenticated=authenticated, selected=selected)
            if command == "CAPABILITY":
                require(not arguments and not authenticated, "Unexpected CAPABILITY phase")
                capability_count += 1
                if not secure:
                    require(capability_count == 1, "Repeated initial capability command")
                    self.send(connection, b"* CAPABILITY " + c["initial"].encode() +
                              b"\r\n" + tag + b" OK initial capabilities\r\n")
                    self.event("initial-capabilities-sent")
                else:
                    require(capability_count == (1 if c["implicit_tls"] else 2),
                            "Repeated/missing refreshed capability command")
                    reports = [b"* CAPABILITY " + value.encode("ascii") + b"\r\n"
                               for value in c["reports"]]
                    completed = tag + b" " + c["completion"].encode("ascii") + b" " + \
                        c["completion_text"].encode("ascii") + b"\r\n"
                    if c["coalesce"]:
                        self.send(connection, b"".join(reports) + completed)
                    else:
                        for report in reports:
                            self.send(connection, report)
                        self.send(connection, completed)
                    refresh_complete = True
                    self.event("current-capabilities-sent", report_count=len(reports),
                               completion=c["completion"], coalesced=c["coalesce"])
            elif command == "STARTTLS":
                require(not arguments and not secure and not authenticated,
                        "Unexpected STARTTLS state")
                require("STARTTLS" in c["initial"].split(), "Unadvertised STARTTLS")
                self.send(connection, tag + b" " + c["starttls_status"].encode() +
                          b" TLS response\r\n")
                if c["starttls_status"] != "OK":
                    self.event("starttls-declined")
                    continue
                connection = self.upgrade(connection)
                if connection is None:
                    return
                secure = True
            elif command == "AUTHENTICATE":
                require(c["auth"] == "PLAIN" and secure and refresh_complete
                        and not authenticated, "Unexpected authentication transition")
                require(len(arguments) in (1, 2) and arguments[0].upper() == "PLAIN",
                        "Expected SASL PLAIN only")
                inline = len(arguments) == 2
                require(inline == c["ir"], "SASL initial-response policy differs")
                self.event("plain-form", initial_response=inline)
                if inline:
                    token = arguments[1].encode("ascii")
                else:
                    self.send(connection, b"+ \r\n")
                    token = self.line(connection).rstrip(b"\r\n")
                decoded = base64.b64decode(token, validate=True)
                require(decoded == b"\0fixture\0" + PASSWORD,
                        "Dummy PLAIN credential mismatch")
                self.send(connection, tag + b" OK authenticated\r\n")
                authenticated = True
                self.event("authenticated", mechanism="PLAIN")
            elif command == "LOGIN":
                require(c["auth"] == "LOGIN" and secure and refresh_complete
                        and not authenticated, "Unexpected LOGIN transition")
                require(arguments == ["fixture", PASSWORD.decode("ascii")],
                        "Dummy LOGIN credential mismatch")
                self.send(connection, tag + b" OK authenticated\r\n")
                authenticated = True
                self.event("authenticated", mechanism="LOGIN")
            elif command == "SELECT":
                require(secure and authenticated and arguments == ["INBOX"] and not selected,
                        "Unexpected SELECT transition")
                self.send(connection, b"* 1 EXISTS\r\n* FLAGS (\\Seen)\r\n"
                          b"* OK [UIDVALIDITY 42] valid\r\n" + tag +
                          b" OK [READ-WRITE] selected\r\n")
                selected = True
            elif command == "UID":
                require(secure and authenticated and selected and
                        len(arguments) == 3 and arguments[0].upper() == "FETCH" and
                        arguments[1] == "7" and arguments[2].upper() == "BODY[]",
                        "Unexpected UID operation")
                self.send(connection, b"* 1 FETCH (UID 7 BODY[] {" +
                          str(len(BODY)).encode() + b"}\r\n" + BODY + b")\r\n" +
                          tag + b" OK fetched\r\n")
                self.event("body-sent", size=len(BODY), sha256=hashlib.sha256(BODY).hexdigest())
            elif command == "LOGOUT":
                require(not arguments, "Unexpected LOGOUT arguments")
                self.send(connection, b"* BYE local fixture\r\n" + tag + b" OK logged out\r\n")
                self.event("logout")
                return
            else:
                raise AssertionError("Unexpected command kind: " + command)

    def finish(self):
        # Called after the child exited/was killed. No delay to make a case pass.
        alive = False
        try:
            if self.thread.ident is not None:
                self.thread.join(1)
            alive = self.thread.is_alive()
        finally:
            self.stop.set()
            with self.lock:
                connection = self.connection
            if connection:
                with contextlib.suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)
            self.listener.close()
            if self.thread.ident is not None:
                self.thread.join(1)
        require(not alive and not self.thread.is_alive(), "Fixture did not finish after child")
        require(not self.errors, "Fixture error: " + "\n".join(self.errors))


def run_process(command, cwd, environment, directory, timeout):
    started = time.monotonic()
    record = dict(command=[str(x) for x in command], cwd=str(cwd), started_utc=utc(),
                  timeout_seconds=timeout)
    process = None
    previous_handlers = {}
    deferred_signals = []
    def defer_interruption(number, frame):
        del frame
        deferred_signals.append(number)
    def restore_handlers():
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
    with (directory / "stdout.log").open("xb") as stdout, \
         (directory / "stderr.log").open("xb") as stderr:
        try:
            # A signal must not raise between successful spawn and owning the
            # returned Popen/PID. Defer Python handlers briefly; do not block OS
            # signals in the child or use preexec_fn with the active peer thread.
            for number in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[number] = signal.getsignal(number)
                signal.signal(number, defer_interruption)
            process = subprocess.Popen(record["command"], cwd=cwd, env=environment,
                                       stdout=stdout, stderr=stderr, start_new_session=True)
            record["pid"] = process.pid
            restore_handlers()
            record["deferred_launch_signals"] = deferred_signals.copy()
            if deferred_signals:
                raise KeyboardInterrupt("Catchable interruption during child launch")
            save(directory / "started.json", record)
            code = process.wait(timeout=timeout)
            record.update(exit=code, status="EXITED")
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            code = process.wait()
            record.update(exit=code, status="TIMEOUT")
        except BaseException:
            if process is not None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                code = process.wait()
                record.update(exit=code, status="INTERRUPTED")
            else:
                record.update(exit=None, status="NOT_STARTED")
            record["deferred_launch_signals"] = deferred_signals.copy()
            save(directory / "interrupted.json", record)
            raise
        finally:
            restore_handlers()
    record.update(seconds=time.monotonic()-started, finished_utc=utc(),
                  stdout_sha256=sha(directory/"stdout.log"),
                  stderr_sha256=sha(directory/"stderr.log"))
    save(directory / "process.json", record)
    return record


def validate_case(definition, process, directory, peer, sdk, provider_sha256):
    require(process["status"] == "EXITED" and process["exit"] == 0,
            "Fixture probe failed or exceeded its parent deadline")
    raw = (directory / "stdout.log").read_bytes()
    require(len(raw) <= 131072 and (directory / "stderr.log").stat().st_size == 0,
            "Unexpected probe output size/stderr")
    rows = [json.loads(line) for line in raw.splitlines()]
    providers = [x for x in rows if x.get("event") == "provider"]
    results = [x for x in rows if x.get("event") == "result"]
    require(len(providers) == len(results) == 1 and rows[-1] == results[0],
            "Missing/duplicate provider or final result")
    require(all(x.get("event") in {"provider", "loaded_object", "result"} for x in rows),
            "Unexpected probe record")
    provider = Path(providers[0]["path"]).resolve(strict=True)
    require(provider.parent == (sdk/"lib").resolve() and
            provider.name.startswith("libcurl.so") and sha(provider) == provider_sha256,
            "Probe did not load the expected private modified curl bytes")
    result = results[0]
    require(result["setup_code"] == 0 and result["curl_code"] == definition["result"]
            and result["overflow"] == 0, "Unexpected transfer/setup/overflow result")
    events = peer.events
    commands = [x for x in events if x["event"] == "command"]
    auth = [x for x in events if x["event"] == "authenticated"]
    def count(name):
        return sum(x["event"] == name for x in events)
    def position(name):
        matches = [i for i, x in enumerate(events) if x["event"] == name]
        require(len(matches) == 1, "Missing/duplicate prerequisite event: " + name)
        return matches[0]
    require(count("accepted") == 1, "Connection count differs")
    phase = definition["expected_phase"]
    if phase == "refresh":
        require(count("tls-upgrade-attempt") == count("tls-ready") ==
                count("current-capabilities-sent") == 1,
                "Did not reach the intended server-TLS/capability phase")
        require(position("tls-upgrade-attempt") < position("tls-ready") <
                position("current-capabilities-sent"), "Capability phase order differs")
        current = next(x for x in events if x["event"] == "current-capabilities-sent")
        require(current["report_count"] == len(definition["reports"]) and
                current["completion"] == definition["completion"],
                "Intended current response was not sent")
        if not definition["implicit_tls"]:
            require(position("initial-capabilities-sent") < position("tls-upgrade-attempt"),
                    "Missing initial capability phase before upgrade")
    elif phase == "initial-capability":
        require(count("initial-capabilities-sent") == 1 and
                count("tls-upgrade-attempt") == count("tls-ready") ==
                count("current-capabilities-sent") == 0 and
                not any(x["command"] == "STARTTLS" for x in commands),
                "Required-TLS-unavailable case did not stop at the intended phase")
    elif phase == "starttls-declined":
        require(position("initial-capabilities-sent") < position("starttls-declined") and
                count("tls-upgrade-attempt") == count("tls-ready") ==
                count("current-capabilities-sent") == 0,
                "Required-TLS-declined case did not stop at the intended phase")
    elif phase == "certificate":
        require(definition["certificate"] == "wrong" and
                position("initial-capabilities-sent") < position("tls-upgrade-attempt") and
                count("current-capabilities-sent") == 0,
                "Wrong-hostname case did not reach its intended TLS verification attempt")
        # A server can finish its side of the handshake before the client rejects
        # the hostname. The exact client verification error is checked above;
        # a server-side alert is not required or claimed.
    else:
        raise AssertionError("Unknown intended fixture phase")
    if definition["result"] == 0:
        require(result["body_hex"] == BODY.hex(), "Independent body oracle mismatch")
        require(result["verify_query"] == 0 and result["ssl_verify_result"] == 0,
                "Successful transfer did not report successful TLS verification")
        require(result["connection_query"] == 0 and result["connection_id"] >= 0,
                "Successful transfer has no connection identity")
        require(len(auth) == 1 and auth[0]["mechanism"] == definition["auth"],
                "Authentication count/mechanism differs")
        require(sum(x["event"] == "body-sent" for x in events) == 1,
                "No unique peer operation")
        require(sum(x["event"] == "tls-ready" for x in events) == 1,
                "No unique completed TLS handshake")
        ordered = [x["event"] for x in events]
        require(ordered.index("tls-ready") < ordered.index("current-capabilities-sent") <
                ordered.index("authenticated") < ordered.index("body-sent"),
                "TLS/capability/authentication/operation order differs")
    else:
        require(result["body_hex"] == "" and not auth, "Failed prerequisite produced data/auth")
        require(not any(x["command"] in {"AUTHENTICATE", "LOGIN", "SELECT", "UID"}
                        for x in commands), "Authentication or operation followed rejected prerequisites")
    return dict(status="PASS", definition=definition, result=result,
                loaded_provider=dict(path=str(provider), sha256=provider_sha256),
                event_count=len(events))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cc", default="/usr/bin/cc", type=Path)
    args = parser.parse_args()
    project, output = args.project.resolve(strict=True), args.output.absolute()
    base, sdk = project/"3rd_party", project/"3rd_party/install"
    require(not output.exists(), "Output already exists; this runner never retries in place")
    require(args.cc.is_absolute() and args.cc.is_file(), "Use an explicit native compiler")
    helper = load_pinned_helper(base/"curl_patch.py")
    state = helper.verify_sdk(base, sdk)
    manifest = json.loads((base/"curl-patches.json").read_text())
    require(manifest["modification_id"] == "cmotive-imap-capability-v2" and
            len(manifest["patches"]) == 1 and
            manifest["patches"][0]["sha256"] == PATCH_SHA256 and
            manifest["patches"][0]["targets"][0]["postimage_sha256"] == PATCHED_SOURCE_SHA256,
            "SDK is not the selected guarded v2 provider")
    provider_sha256 = sha(sdk/"lib/libcurl.so.4")
    identities = {str(p):sha(p) for p in [Path(__file__), HERE/"imap_capability_probe.c",
        base/"curl_patch.py", base/"curl-patches.json", base/"lock.json",
        project/"tests/network_fixtures.py", args.cc.resolve(),
        sdk/"share/cmotive/curl-modification.json", sdk/"lib/libcurl.so.4"]}
    output.mkdir(parents=True, exist_ok=False)
    report = dict(format=1, status="RUNNING", scope="Local public-libcurl conformance only",
                  started_utc=utc(), expected_cases=len(CASES), cases=[], retry_performed=False,
                  production_ready=False, input_sha256=identities, sdk_state=state,
                  limitations=["No internal parser-span/unit-state coverage is implied.",
                    "Socket send boundaries do not establish receive-buffer boundaries.",
                    "No full IMAP4rev2 or CMotive API qualification is implied.",
                    "Ordinary providers, no provider sanitizer/leak qualification.",
                    "Parent supervision bounds this fixture; universal cleanup timing is unproved."])
    save(output/"result.json", report)
    environment = {key:os.environ[key] for key in ("PATH","HOME","TMPDIR","TZ") if key in os.environ}
    environment.update(LANG="C.UTF-8", LC_ALL="C.UTF-8", PYTHONDONTWRITEBYTECODE="1")
    previous_sigterm = signal.getsignal(signal.SIGTERM)
    def terminate_supervisor(number, frame):
        del frame
        raise KeyboardInterrupt("Supervisor received signal " + str(number))
    signal.signal(signal.SIGTERM, terminate_supervisor)
    try:
        compiled = output/"compile"
        compiled.mkdir()
        binary = output/"imap-capability-probe"
        command = [args.cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                   "-I"+str(sdk/"include"), HERE/"imap_capability_probe.c",
                   "-L"+str(sdk/"lib"), "-Wl,-rpath,"+str(sdk/"lib"),
                   "-lcurl", "-ldl", "-o", binary]
        compilation = run_process(command, project, environment, compiled, 60)
        report["compilation"] = compilation
        require(compilation["status"] == "EXITED" and compilation["exit"] == 0,
                "Native fixture compilation failed")
        report["probe_sha256"] = sha(binary)
        # These are the existing retained certificate helpers; input bytes are pinned above.
        sys.path.insert(0, str(base/"test-tools"))
        sys.path.insert(0, str(project/"tests"))
        from network_fixtures import certificates, tls_context
        with tempfile.TemporaryDirectory(prefix="cmotive-imap-capability-ca-") as temporary:
            certs = certificates(temporary)
            (output/"local-ca.pem").write_bytes(certs["ca"].read_bytes())
            for label in ("server", "wrong"):
                (output/("local-"+label+".pem")).write_bytes(certs[label][0].read_bytes())
            for definition in CASES:
                directory = output/definition["name"]
                directory.mkdir()
                save(directory/"definition.json", definition)
                peer = Fixture(definition, tls_context(certs, definition["certificate"]))
                failure = None
                interrupted = None
                try:
                    peer.thread.start()
                    command = [binary, str(peer.port), certs["ca"], definition["policy"],
                               str(int(definition["caller_ir"])), str(int(definition["implicit_tls"]))]
                    process = run_process(command, project, environment, directory, 8)
                except BaseException as error:
                    failure = traceback.format_exc()
                    if isinstance(error, (KeyboardInterrupt, SystemExit)):
                        interrupted = error
                finally:
                    try:
                        peer.finish()
                    except BaseException as error:
                        failure = (failure or "") + "\nPeer cleanup:\n" + traceback.format_exc()
                        if isinstance(error, (KeyboardInterrupt, SystemExit)):
                            interrupted = error
                    save(directory/"peer.json", dict(events=peer.events, errors=peer.errors))
                if not failure:
                    try:
                        outcome = validate_case(definition, process, directory, peer, sdk, provider_sha256)
                    except Exception:
                        failure = traceback.format_exc()
                if failure:
                    outcome = dict(status="INTERRUPTED" if interrupted else "UNEXPECTED_STOPPED",
                                   definition=definition, error=failure)
                report["cases"].append(outcome)
                save(output/"result.json", report)
                if interrupted:
                    raise interrupted
                if failure:
                    raise AssertionError("Case failed: "+definition["name"])
        require({name:sha(name) for name in identities} == identities,
                "Fixture/provider/compiler inputs changed")
        require(helper.verify_sdk(base, sdk) == state, "Private SDK identity changed")
        require(len(report["cases"]) == len(CASES), "Incomplete traversal")
        report["status"] = "PASS"
        report["input_identity_unchanged"] = True
    except BaseException as error:
        report["status"] = "INTERRUPTED" if isinstance(error, KeyboardInterrupt) else "UNEXPECTED_STOPPED"
        report["error"] = traceback.format_exc()
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        report["finished_utc"] = utc()
        save(output/"result.json", report)
    print(report["status"]+": "+str(output/"result.json"))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
