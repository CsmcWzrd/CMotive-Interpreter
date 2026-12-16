#!/usr/bin/env python3
"""Bounded loopback-only comparison of the exact HTTP/2 peer and a drain copy."""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
ROOT = Path("/workspace/scratch/59e80f5ccddf/cmotive-interpreter")
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "3rd_party/test-tools"))
sys.path.insert(0, str(ROOT / "tests"))
import network_fixtures as fixtures
import h2.connection
import h2.config
import h2.events

SOURCE = """#####CMotive
Plugin Sys::Network;
I32 main argc : I32 argv : Char** () {
    If (argc != 3) { Return 90; }
    client : HTTPClient;
    client.CAFile(argv[2]); client.HTTPVersion(2);
    rc : Int = client.Get(argv[1]);
    Println("result"); Println(rc);
    Println("error_code"); Println(client.ErrorCode());
    Println("error_text"); Println(client.ErrorText());
    Println("negotiated_http"); Println(client.NegotiatedHTTP());
    Println("status"); Println(client.Status());
    Println("body_size"); Println(client.BodySize());
    answer : Int = 0;
    If (rc != 0) { answer = 1; }
    Else If (client.NegotiatedHTTP() != 2) { answer = 2; }
    Else If (client.Status() != 200) { answer = 3; }
    Else If (client.BodySize() != 7) { answer = 41; }
    Else {
        buffer : Char[9]; buffer[7] = 77;
        count : Int = client.ReadBody(buffer,0,7);
        Println("body_count"); Println(count);
        Println("body_bytes");
        For (i : Int = 0; i < 7; i++) { Println(buffer[i]); }
        If (count != 7 || buffer[0] != 104 || buffer[1] != 50 || buffer[2] != 45 ||
            buffer[3] != 98 || buffer[4] != 111 || buffer[5] != 100 ||
            buffer[6] != 121 || buffer[7] != 77) { answer = 42; }
    }
    Println("answer"); Println(answer);
    client.Close();
    Return answer;
}
#####CMotive-End
"""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2) + "\n")


def drain_handler(conn, peer):
    """Recovery-only change: retain HTTP/2 session until the client closes."""
    protocol = h2.connection.H2Connection(
        config=h2.config.H2Configuration(client_side=False, header_encoding="utf-8"))
    protocol.initiate_connection()
    conn.sendall(protocol.data_to_send())
    deadline, total, responded = time.monotonic() + 8, 0, False
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError("HTTP/2 diagnostic drain deadline")
        conn.settimeout(remaining)
        data = conn.recv(65536)
        if not data:
            if not responded:
                raise AssertionError("HTTP/2 client closed before a complete request")
            return
        total += len(data)
        if total > 65536:
            raise AssertionError("HTTP/2 diagnostic control/input limit")
        for event in protocol.receive_data(data):
            if isinstance(event, h2.events.RequestReceived):
                peer.transcript.append(event.headers)
            if isinstance(event, h2.events.StreamEnded):
                if responded:
                    raise AssertionError("HTTP/2 diagnostic expected exactly one request")
                protocol.send_headers(event.stream_id, [(":status", "200"), ("content-length", "7")])
                protocol.send_data(event.stream_id, b"h2-body", end_stream=True)
                responded = True
            if isinstance(event, h2.events.ConnectionTerminated):
                if not responded or event.error_code:
                    raise AssertionError("HTTP/2 connection terminated before a successful response")
                return
        pending = protocol.data_to_send()
        if pending:
            conn.sendall(pending)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-limit", type=int, default=12)
    parser.add_argument("--drain-count", type=int, default=6)
    args = parser.parse_args()
    if not 1 <= args.baseline_limit <= 20 or not 1 <= args.drain_count <= 12:
        raise ValueError("Bounded diagnostic repetition limits exceeded")
    names = ("src/host_transfer.c", "tests/network_fixtures.py", "tests/test_network_transfer.py",
             "stdlib/include/Sys/Network.HMOT", "bin/CMotive", "bin/CMotiveBCC",
             "lib/libparrot.so.8.2.0", "libexec/CMotive.exz", "libexec/CMotiveBCC.exz",
             "3rd_party/install/lib/libcurl.so.4", "3rd_party/install/lib/libssl.so.3",
             "3rd_party/install/lib/libcrypto.so.3", "3rd_party/install/lib/libnghttp2.so.14")
    before = {name: sha(ROOT / name) for name in names}
    (OUT / "baseline").mkdir(exist_ok=True)
    for name in ("network_fixtures.py", "test_network_transfer.py"):
        shutil.copy2(ROOT / "tests" / name, OUT / "baseline" / name)
    source, archive = OUT / "client.CMOT", OUT / "client.exz"
    source.write_text(SOURCE)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
    for key in list(env):
        if key.startswith("CMOTIVE_") or key.startswith("LD_"):
            env.pop(key)
    compiler = [str(ROOT / "bin/CMotiveBCC"), str(source), "-I", str(ROOT / "stdlib/include"), "-o", str(archive)]
    built = subprocess.run(compiler, capture_output=True, cwd=ROOT, env=env, timeout=120)
    (OUT / "compile.stdout.log").write_bytes(built.stdout)
    (OUT / "compile.stderr.log").write_bytes(built.stderr)
    if built.returncode:
        raise RuntimeError("Diagnostic EXZ compilation failed")
    report = {"scope": "isolated loopback diagnostic; not qualification or retries to promote a failure",
              "frozen_input_sha256": before, "compiler_command": compiler,
              "client_source_sha256": sha(source), "client_archive_sha256": sha(archive),
              "harness_sha256": sha(__file__), "h2_version": __import__("h2").__version__,
              "h2_module": h2.connection.__file__, "rows": [],
              "fixture_private_keys_retained": False}
    original_protocol = h2.connection.H2Connection

    def once(mode, index, material):
        events, start = [], time.monotonic_ns()

        def record(kind, **fields):
            events.append({"offset_ns": time.monotonic_ns() - start, "kind": kind, **fields})

        class RecordedProtocol(original_protocol):
            def receive_data(self, data):
                result = super().receive_data(data)
                for event in result:
                    record("h2_event", event_type=type(event).__name__, representation=str(event))
                return result

            def send_headers(self, stream_id, headers, *positional, **keywords):
                record("send_headers", stream_id=stream_id, headers=headers, options=keywords)
                return super().send_headers(stream_id, headers, *positional, **keywords)

            def send_data(self, stream_id, data, *positional, **keywords):
                record("send_data", stream_id=stream_id, bytes=len(data), hex=data.hex(), options=keywords)
                return super().send_data(stream_id, data, *positional, **keywords)

        class SocketTrace:
            def __init__(self, connection):
                self.connection = connection

            def __getattr__(self, name):
                return getattr(self.connection, name)

            def recv(self, count):
                try:
                    data = self.connection.recv(count)
                except Exception as error:
                    record("recv_error", error_type=type(error).__name__, error=str(error))
                    raise
                record("recv", bytes=len(data), hex=data.hex())
                return data

            def sendall(self, data):
                record("sendall", bytes=len(data), hex=data.hex())
                return self.connection.sendall(data)

        def handler(connection, peer):
            record("tls_ready", alpn=connection.selected_alpn_protocol(), tls_version=connection.version())
            try:
                (fixtures.http2_handler if mode == "baseline" else drain_handler)(SocketTrace(connection), peer)
            finally:
                record("handler_return", decrypted_pending=connection.pending())

        label = f"{mode}-{index:02d}"
        result, fixture_error = None, None
        h2.connection.H2Connection = RecordedProtocol
        peer = fixtures.Peer(handler, tls=fixtures.tls_context(material, alpn=["h2"]))
        try:
            with peer:
                command = [str(ROOT / "bin/CMotive"), str(archive), "--",
                           f"https://127.0.0.1:{peer.port}/h2", str(material["ca"])]
                record("vm_start")
                result = subprocess.run(command, capture_output=True, cwd=ROOT, env=env, timeout=20)
                record("vm_exit", exit=result.returncode)
        except Exception as error:
            fixture_error = {"type": type(error).__name__, "message": str(error)}
        finally:
            h2.connection.H2Connection = original_protocol
        if result is not None:
            (OUT / (label + ".stdout.log")).write_bytes(result.stdout)
            (OUT / (label + ".stderr.log")).write_bytes(result.stderr)
        save(label + ".server-events.json", events)
        fields = {}
        if result is not None:
            lines = result.stdout.decode("utf-8", "replace").splitlines()
            for key in ("result", "error_code", "error_text", "negotiated_http", "status",
                        "body_size", "body_count", "answer"):
                if key in lines and lines.index(key) + 1 < len(lines):
                    fields[key] = lines[lines.index(key) + 1]
        row = {"label": label, "mode": mode, "command": command,
               "exit": result.returncode if result is not None else None,
               "client": fields, "fixture_error": fixture_error,
               "server_events": label + ".server-events.json", "request_headers": peer.transcript,
               "stdout_log": label + ".stdout.log", "stderr_log": label + ".stderr.log",
               "server_event_types": [e["event_type"] for e in events if e["kind"] == "h2_event"],
               "server_alpn": next((e["alpn"] for e in events if e["kind"] == "tls_ready"), None)}
        report["rows"].append(row)
        save("report.json", report)
        print(json.dumps(row), flush=True)
        return row

    with tempfile.TemporaryDirectory(prefix="cmotive-http2-local-cert-") as temporary:
        material = fixtures.certificates(temporary)
        for index in range(1, args.baseline_limit + 1):
            row = once("baseline", index, material)
            if row["exit"] != 0 or row["fixture_error"]:
                break
        for index in range(1, args.drain_count + 1):
            once("drain", index, material)
    report["inputs_unchanged"] = before == {name: sha(ROOT / name) for name in names}
    report["summary"] = {mode: {"executions": sum(row["mode"] == mode for row in report["rows"]),
                       "client_failures": sum(row["mode"] == mode and row["exit"] != 0 for row in report["rows"]),
                       "fixture_failures": sum(row["mode"] == mode and bool(row["fixture_error"]) for row in report["rows"])}
                       for mode in ("baseline", "drain")}
    save("report.json", report)
    print(json.dumps({"summary": report["summary"], "inputs_unchanged": report["inputs_unchanged"]}, indent=2))


if __name__ == "__main__":
    main()
