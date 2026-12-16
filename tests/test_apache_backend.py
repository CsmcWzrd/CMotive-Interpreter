#!/usr/bin/env python3
"""Real local Apache event/worker MPMs and the compiled CMotive handler.

Requires the source-built optional Apache SDK. Every network request is to a
test-owned loopback server. This proves isolated request-process integration,
not concurrent in-process Parrot embedding or production capacity.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from native_tools import command_image, command_path, relocate_commands

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from native_evidence import clean_loader_environment

SDK = ROOT / "3rd_party/apache/install"
STAMP = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
EVIDENCE = ROOT / "evidence/phase2/apache" / ("backend-" + STAMP)
RECORD = {"format": 1, "architecture": "one interpreter process per Apache request",
          "production_ready": False, "started_utc": STAMP, "requests": [],
          "servers": [], "native_checks": [], "concurrency": [],
          "selected_tests": sys.argv[1:]}
RECORD_LOCK = threading.Lock()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def persist():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    with RECORD_LOCK:
        (EVIDENCE / "receipt.json").write_text(json.dumps(RECORD, indent=2, sort_keys=True) + "\n")


def active_worker_arguments(executable, fixture):
    # Keep each matching argv from the same read that established identity.
    # A normally exiting worker can expose an empty cmdline before it is reaped.
    expected = [os.fsencode(executable), os.fsencode(fixture)]
    found = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            arguments = (entry / "cmdline").read_bytes().split(b"\0")
            if arguments[:2] == expected:
                found[int(entry.name)] = arguments
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            pass
    return found


def active_workers(executable, fixture):
    return set(active_worker_arguments(executable, fixture))


class Server:
    serial = 0

    def __init__(self, directory, docroot, *, mpm="event", sdk=SDK, vm=None):
        import grp
        import pwd
        if os.geteuid() == 0:
            raise RuntimeError("Apache qualification must run as an unprivileged account")
        type(self).serial += 1
        self.name = f"server-{self.serial}-{mpm}"
        self.directory = Path(directory) / self.name
        self.directory.mkdir()
        self.sdk = Path(sdk).resolve()
        self.vm = Path(vm or command_path("vm")).resolve()
        self.docroot = Path(docroot).resolve()
        self.mpm = mpm
        self.process = None
        self.port = 0
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            self.port = reservation.getsockname()[1]
        self.configuration = self.directory / "httpd.conf"
        self.error_log = self.directory / "error.log"
        self.configuration.write_text(f'''ServerRoot "{self.directory}"
ServerName 127.0.0.1
Listen 127.0.0.1:{self.port}
PidFile "{self.directory / 'httpd.pid'}"
ErrorLog "{self.error_log}"
LogLevel info
LoadModule mpm_{mpm}_module "{self.sdk / 'modules' / ('mod_mpm_' + mpm + '.so')}"
LoadModule unixd_module "{self.sdk / 'modules/mod_unixd.so'}"
LoadModule authz_core_module "{self.sdk / 'modules/mod_authz_core.so'}"
LoadModule cmotive_module "{self.sdk / 'modules/mod_cmotive.so'}"
User {pwd.getpwuid(os.geteuid()).pw_name}
Group {grp.getgrgid(os.getegid()).gr_name}
StartServers 1
ServerLimit 1
ThreadLimit 16
ThreadsPerChild 8
MinSpareThreads 1
MaxSpareThreads 16
MaxRequestWorkers 8
MaxConnectionsPerChild 0
Timeout 5
KeepAlive Off
DocumentRoot "{self.docroot}"
<Directory "{self.docroot}">
    Require all granted
    AllowOverride None
    Options None
    SetHandler cmotive-handler
</Directory>
CMotiveExecutable "{self.vm}"
CMotiveTimeout 1500
CMotiveMaxRequestBytes 4096
CMotiveMaxResponseBytes 8192
CMotiveMaxDiagnosticBytes 2048
''')
        self.record = {"name": self.name, "mpm": mpm, "sdk": str(self.sdk),
                       "vm": str(self.vm), "port": self.port,
                       "configuration_sha256": digest(self.configuration)}
        RECORD["servers"].append(self.record)

    def start(self):
        command = [str(self.sdk / "bin/httpd"), "-f", str(self.configuration)]
        checked = subprocess.run([*command, "-t", "-D", "DUMP_MODULES"], capture_output=True,
                                 env=clean_loader_environment(), timeout=15)
        self.record["module_check_exit"] = checked.returncode
        self.record["module_check"] = (checked.stdout + checked.stderr).decode("utf-8", "replace")
        if checked.returncode:
            raise AssertionError(self.record["module_check"])
        self.stderr = (self.directory / "launcher.log").open("wb")
        self.process = subprocess.Popen([*command, "-DFOREGROUND"], stdout=self.stderr,
                                        stderr=subprocess.STDOUT, env=clean_loader_environment(),
                                        start_new_session=True)
        self.record["parent_pid"] = self.process.pid
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise AssertionError("httpd stopped during startup: " + self.logs())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=.1):
                    pass
                self.record["mapped_objects"] = sorted({line.split(None, 5)[5]
                    for line in Path(f"/proc/{self.process.pid}/maps").read_text().splitlines()
                    if len(line.split(None, 5)) == 6 and
                    (".so" in line.split(None, 5)[5] or line.endswith("/httpd"))})
                return self
            except OSError:
                time.sleep(.02)
        raise AssertionError("httpd did not listen: " + self.logs())

    def logs(self):
        content = self.error_log.read_text(errors="replace") if self.error_log.exists() else ""
        launcher = self.directory / "launcher.log"
        return content + (launcher.read_text(errors="replace") if launcher.exists() else "")

    def request(self, target, method="GET", data=None, headers=None, *, chunked=False):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        started = time.monotonic()
        try:
            if chunked:
                pieces = [data[:37], data[37:]]
                connection.request(method, target, body=pieces, headers=headers or {}, encode_chunked=True)
            else:
                connection.request(method, target, body=data, headers=headers or {})
            response = connection.getresponse()
            body = response.read()
            returned = (response.status, response.getheaders(), body)
            with RECORD_LOCK:
                RECORD["requests"].append({"server": self.name, "method": method,
                    "target": target, "chunked": chunked, "request_bytes": len(data or b""),
                    "status": response.status, "response_bytes": len(body),
                    "body_sha256": hashlib.sha256(body).hexdigest(),
                    "headers": response.getheaders(), "seconds": time.monotonic() - started})
            return returned
        finally:
            connection.close()

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.send_signal(signal.SIGTERM)
                try:
                    self.process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(self.process.pid, signal.SIGKILL)
                    self.process.wait(timeout=3)
                    self.record["forced_stop"] = True
            self.record["exit_code"] = self.process.returncode
            self.stderr.close()
        target = EVIDENCE / self.name
        target.mkdir(parents=True, exist_ok=True)
        for name in ("httpd.conf", "error.log", "launcher.log"):
            path = self.directory / name
            if path.exists():
                shutil.copy2(path, target / name)
        self.record["logs_sha256"] = {p.name: digest(p) for p in target.iterdir() if p.is_file()}
        persist()


class ApacheProcess(unittest.TestCase):
    def native(self, instrumented):
        with tempfile.TemporaryDirectory(prefix="cmotive-process-test-") as directory:
            binary = Path(directory) / "process-test"
            command = ["cc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-pedantic", "-pthread", "-Iapache"]
            if instrumented:
                command += ["-DCMOTIVE_TEST_ASAN=1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
            command += ["tests/test_apache_process.c", "apache/cmotive_process.c", "-o", str(binary)]
            environment = clean_loader_environment()
            built = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, timeout=60)
            self.assertEqual(built.returncode, 0, (built.stdout + built.stderr).decode("utf-8", "replace"))
            environment.update(ASAN_OPTIONS="detect_leaks=0:halt_on_error=1", UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
            checked = subprocess.run([str(binary)], cwd=ROOT, env=environment, capture_output=True, timeout=30)
            output = (checked.stdout + checked.stderr).decode("utf-8", "replace")
            RECORD["native_checks"].append({"instrumented": instrumented, "command": command,
                "binary_sha256": digest(binary), "exit_code": checked.returncode, "output": output})
            persist()
            self.assertEqual(checked.returncode, 0, output)
            self.assertRegex(output, r"PASS: [1-9][0-9]* isolated request-process checks, eight concurrent invocations")
            print(output.strip(), flush=True)

    def test_process_ownership_and_limits(self):
        self.native(False)

    def test_process_asan_ubsan(self):
        self.native(True)


class ApacheHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if platform.system() != "Linux":
            raise RuntimeError("Apache process backend is currently a Linux/glibc qualification")
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="cmotive-httpd-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.directory = Path(cls.temporary.name)
        cls.docroot = cls.directory / "applications"
        cls.docroot.mkdir()
        for path in (SDK / "bin/httpd", SDK / "modules/mod_cmotive.so", ROOT / "apache/mod_cmotive.so"):
            if not path.is_file():
                raise RuntimeError("Build the optional source SDK and module first: python3 apache/build_server.py; missing " + str(path))
        if digest(SDK / "modules/mod_cmotive.so") != digest(ROOT / "apache/mod_cmotive.so"):
            raise RuntimeError("installed Apache module differs from apache/mod_cmotive.so")
        source_files = [*sorted((ROOT / "apache").glob("*.c")), *sorted((ROOT / "apache").glob("*.h")),
                        ROOT / "apache/build_server.py", ROOT / "apache/dependencies.lock.json",
                        ROOT / "apache/Makefile", ROOT / "tests/test_apache_backend.py", ROOT / "tests/test_apache_process.c"]
        source_files += [p for directory in ("downloads", "licenses")
                         for p in (ROOT / "3rd_party/apache" / directory).rglob("*") if p.is_file()]
        source_files += [p for p in sorted((ROOT / "stdlib/include").rglob("*")) if p.is_file()]
        binaries = [SDK / "bin/httpd", *sorted((SDK / "modules").glob("*.so")),
                    *sorted((SDK / "lib").glob("*.so*")), ROOT / "apache/mod_cmotive.so",
                    command_path("compiler"), command_path("vm"),
                    command_image("compiler"), command_image("vm")]
        from native_evidence import runtime_libraries
        for role in ("compiler", "vm"):
            command = command_path(role)
            installation = command.parent.parent if command.parent.name == "bin" else command.parent
            for library_directory in (installation / "lib", installation / "3rd_party/install/lib"):
                binaries.extend(runtime_libraries(library_directory))
        RECORD["source_manifest"] = {str(p.relative_to(ROOT)): digest(p) for p in source_files}
        RECORD["binary_manifest"] = {str(p): digest(p) for p in binaries if p.is_file()}
        RECORD["host"] = {"system": platform.system(), "machine": platform.machine(), "libc": platform.libc_ver()}
        cls.compile_fixtures()
        cls.server = Server(cls.directory, cls.docroot)
        cls.addClassCleanup(cls.server.close)
        cls.server.start()
        persist()

    @classmethod
    def compile_fixtures(cls):
        echo = '''Plugin Sys::IO;
Plugin Sys::File;
Plugin Sys::Thread;
I32 main argc:I32 argv:Char** () {
If (argc!=2) { Return 1; } SLEEP_STATEMENT
input:IStream; output:OStream; metadata:File; json:Uchar[65536]; count:Int;
If (!metadata.open(argv[1],"rb")) { Return 4; }
count=metadata.read(json,65535); If (count<=0 || metadata.close()!=0) { Return 5; }
Println("Content-Type: application/octet-stream"); Println("");
If (output.WriteBytes(json,count)!=count) { Return 6; } Println("");
data:Uchar[97];
While ((count=input.ReadBytes(data,97))>0) { If (output.WriteBytes(data,count)!=count) { Return 2; } }
If (count<0) { Return 3; } Return 0; }'''
        fixtures = {
            "echo": echo.replace("SLEEP_STATEMENT", ""),
            "concurrent": echo.replace("SLEEP_STATEMENT", "Sys::Thread::SleepMs(350);"),
            "timeout": echo.replace("SLEEP_STATEMENT", "Sys::Thread::SleepMs(5000);"),
            "exception": '''Plugin Sys::Exception;
Void DiagnosticLeaf () { Sys::Exception::throwCode("apache-diagnostic-private",73); }
Void DiagnosticMiddle () { DiagnosticLeaf(); }
I32 main () { DiagnosticMiddle(); Return 0; }''',
            "created": '''I32 main () { Println("Status: 201 Created");
Println("Content-Type: text/plain"); Println("Set-Cookie: first=1"); Println("Set-Cookie: second=2");
Println(""); Println("created"); Return 0; }''',
            "empty": '''I32 main () { Println("Status: 204 No Content"); Println(""); Return 0; }''',
            "no-headers": '''I32 main () { Println("body without a header separator"); Return 0; }''',
            "bad-framing": '''I32 main () { Println("Content-Length: 5"); Println(""); Println("hello"); Return 0; }''',
            "duplicate-status": '''I32 main () { Println("Status: 200 OK"); Println("Status: 201 Created"); Println(""); Return 0; }''',
            "exit": '''I32 main () { Println("Content-Type: text/plain"); Println(""); Println("private-partial-response"); Return 7; }''',
            "stdout-limit": 'I32 main () { Println("' + "A" * 9000 + '"); Return 0; }',
            "stderr-limit": 'Plugin Sys::Logging;\nI32 main () { log:Logger; log.error("' + "D" * 3000 + '"); Return 0; }',
            "logging": '''Plugin Sys::Logging;
I32 main () { log:Logger; log.info("server-log-a\\nserver-log-b");
Println("Content-Type: text/plain"); Println(""); Println("logged"); Return 0; }''',
        }
        RECORD["fixtures"] = {}
        retained_fixtures = EVIDENCE / "fixtures"
        retained_fixtures.mkdir(parents=True, exist_ok=True)
        for name, body in fixtures.items():
            source = cls.docroot / (name + ".CMOT")
            archive = source.with_suffix(".exz")
            source.write_text("#####CMotive\n" + body + "\n#####CMotive-End\n")
            shutil.copy2(source, retained_fixtures / source.name)
            command = [str(command_path("compiler")), str(source), "-I", str(ROOT / "stdlib/include"),
                       "-o", str(archive)]
            record = {"source": str((retained_fixtures / source.name).relative_to(EVIDENCE)),
                      "source_sha256": digest(source), "command": command, "timeout_seconds": 90}
            RECORD["fixtures"][name] = record
            persist()
            started = time.monotonic()
            try:
                result = subprocess.run(command, cwd=ROOT, env=clean_loader_environment(),
                                        capture_output=True, timeout=90)
            except subprocess.TimeoutExpired as error:
                record.update(timed_out=True, seconds=time.monotonic() - started,
                              stdout=(error.stdout or b"").decode("utf-8", "replace"),
                              stderr=(error.stderr or b"").decode("utf-8", "replace"))
                persist()
                raise
            record.update(exit_code=result.returncode, seconds=time.monotonic() - started,
                          stdout=result.stdout.decode("utf-8", "replace"),
                          stderr=result.stderr.decode("utf-8", "replace"))
            if archive.is_file():
                shutil.copy2(archive, retained_fixtures / archive.name)
                record.update(exz=str((retained_fixtures / archive.name).relative_to(EVIDENCE)),
                              exz_sha256=digest(archive))
            persist()
            if result.returncode:
                raise AssertionError("Cannot compile fixture " + name + ": " +
                                     (result.stdout + result.stderr).decode("utf-8", "replace"))
        (cls.docroot / "ordinary.txt").write_text("not an executable")

    def echo(self, server, target, payload, *, chunked=False):
        status, headers, body = server.request(target, "POST", payload,
                                              {"X-Request-Identity": target, "Content-Type": "application/octet-stream",
                                               "Authorization": "Bearer local-metadata-sentinel", "Cookie": "private=metadata-cookie"},
                                              chunked=chunked)
        self.assertEqual(status, 200, server.logs())
        text, separator, echoed = body.partition(b"\n")
        self.assertTrue(separator)
        metadata = json.loads(text)
        self.assertEqual(metadata["method"], "POST")
        self.assertEqual(metadata["uri"], target.split("?", 1)[0])
        self.assertEqual(metadata["query"], target.split("?", 1)[1] if "?" in target else "")
        self.assertEqual(metadata["body_bytes"], len(payload))
        self.assertEqual(metadata["remote_address"], "127.0.0.1")
        self.assertEqual(dict((name.lower(), value) for name, value in metadata["headers"])["x-request-identity"], target)
        self.assertEqual(dict((name.lower(), value) for name, value in metadata["headers"])["authorization"], "Bearer local-metadata-sentinel")
        self.assertEqual(echoed, payload)
        self.assertEqual(int(dict((name.lower(), value) for name, value in headers)["content-length"]), len(body))
        return metadata

    def test_binary_request_metadata_and_chunked_body(self):
        self.echo(self.server, "/echo.exz?identity=one%20two&n=7", bytes(range(256)) * 4 + b"\0\r\n")
        self.echo(self.server, "/echo.exz?chunked=1", bytes(range(256)) * 3, chunked=True)

    def test_valid_utf8_metadata_and_explicit_invalid_octet_policy(self):
        text = "caf\u00e9 \u03bb \U0001f642"
        # http.client encodes HTTP header values as Latin-1. Construct the
        # requested UTF-8 octets explicitly, then inspect normal JSON decoding.
        status, _, body = self.server.request("/echo.exz", headers={"X-Unicode": text.encode("utf-8").decode("latin-1")})
        self.assertEqual(status, 200, self.server.logs())
        metadata = json.loads(body.split(b"\n", 1)[0])
        headers = {name.lower(): value for name, value in metadata["headers"]}
        self.assertEqual(headers["x-unicode"], text)
        self.assertFalse(metadata["invalid_utf8_octets"])
        status, _, body = self.server.request("/echo.exz", headers={"X-Raw-Octet": "byte-\u00ff"})
        self.assertEqual(status, 200, self.server.logs())
        metadata = json.loads(body.split(b"\n", 1)[0])
        self.assertEqual({name.lower(): value for name, value in metadata["headers"]}["x-raw-octet"], "byte-\u00ff")
        self.assertTrue(metadata["invalid_utf8_octets"])

    def test_body_limit_boundary_and_oversized_body(self):
        self.echo(self.server, "/echo.exz?exact=4096", b"B" * 4096)
        for chunked in (False, True):
            with self.subTest(chunked=chunked):
                status, _, body = self.server.request("/echo.exz", "POST", b"B" * 4097, chunked=chunked)
                self.assertEqual(status, 413)
                self.assertNotIn(b'"body_bytes"', body)

    def concurrency(self, server):
        fixture = self.docroot / "concurrent.exz"
        peak = 0
        all_pids = set()
        barrier = threading.Barrier(8)
        def request(index):
            barrier.wait(timeout=5)
            return self.echo(server, f"/concurrent.exz?request={index}", bytes([index, 0, 255]) * (index + 11))
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(request, i) for i in range(8)]
            while not all(future.done() for future in futures):
                current = active_worker_arguments(server.vm, fixture)
                for pid, arguments in current.items():
                    self.assertEqual(arguments[2:4], [b"--", b"/proc/self/fd/3"])
                    self.assertNotIn(b"local-metadata-sentinel", b"\0".join(arguments))
                    self.assertNotIn(b"metadata-cookie", b"\0".join(arguments))
                peak = max(peak, len(current)); all_pids.update(current)
                time.sleep(.01)
            values = [future.result() for future in futures]
        RECORD["concurrency"].append({"mpm": server.mpm, "peak_observed_interpreter_processes": peak,
                                       "observed_worker_pids": sorted(all_pids), "requests": len(values)})
        self.assertGreaterEqual(peak, 2, "requests did not overlap as live interpreter processes")
        self.assertEqual(len(values), 8)
        self.assertFalse(active_workers(server.vm, fixture), "completed request workers were not reaped")
        self.assertIn("mpm_" + server.mpm + "_module", server.record["module_check"])

    def test_event_mpm_concurrent_request_isolation(self):
        self.concurrency(self.server)

    def test_worker_mpm_concurrent_request_isolation(self):
        server = Server(self.directory, self.docroot, mpm="worker")
        try:
            server.start(); self.concurrency(server)
        finally:
            server.close()

    def test_deadline_reaps_worker_and_next_request_succeeds(self):
        status, _, body = self.server.request("/timeout.exz")
        self.assertEqual(status, 504)
        self.assertNotIn(b'"body_bytes"', body)
        self.assertFalse(active_workers(self.server.vm, self.docroot / "timeout.exz"))
        self.echo(self.server, "/echo.exz?after=timeout", b"still responsive")

    def test_unhandled_exception_has_private_stack_in_error_log(self):
        status, _, body = self.server.request("/exception.exz")
        self.assertEqual(status, 502)
        self.assertNotIn(b"apache-diagnostic-private", body)
        log = self.server.logs()
        self.assertIn("apache-diagnostic-private", log)
        self.assertIn("Call stack:", log)
        self.assertIn("DiagnosticLeaf", log)
        self.assertIn("DiagnosticMiddle", log)

    def test_logging_is_separate_from_response_and_escaped(self):
        status, _, body = self.server.request("/logging.exz")
        self.assertEqual((status, body), (200, b"logged\n"))
        log = self.server.logs()
        self.assertIn("server-log-a", log)
        self.assertIn("server-log-b", log)
        self.assertNotIn("\nserver-log-b", log)
        self.assertIn("\\x0a", log)

    def test_response_headers_status_cookies_head_and_no_content(self):
        status, headers, body = self.server.request("/created.exz")
        self.assertEqual((status, body), (201, b"created\n"))
        self.assertEqual([value for name, value in headers if name.lower() == "set-cookie"], ["first=1", "second=2"])
        status, headers, body = self.server.request("/created.exz", "HEAD")
        self.assertEqual((status, body), (201, b""))
        self.assertEqual(dict((name.lower(), value) for name, value in headers)["content-length"], "8")
        status, _, body = self.server.request("/empty.exz")
        self.assertEqual((status, body), (204, b""))

    def test_invalid_response_failure_and_output_limits(self):
        for name in ("no-headers", "bad-framing", "duplicate-status", "exit", "stdout-limit", "stderr-limit"):
            with self.subTest(fixture=name):
                status, _, body = self.server.request("/" + name + ".exz")
                self.assertEqual(status, 502, self.server.logs())
                self.assertNotIn(b"private-partial-response", body)

    def test_missing_file_and_non_exz_are_not_executed(self):
        self.assertEqual(self.server.request("/missing.exz")[0], 404)
        self.assertEqual(self.server.request("/ordinary.txt")[0], 404)

    def test_graceful_restart_retains_ongoing_request(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(self.echo, self.server, "/concurrent.exz?during=restart", b"restart payload")
            deadline = time.monotonic() + 3
            while not active_workers(self.server.vm, self.docroot / "concurrent.exz"):
                if request.done() or time.monotonic() > deadline:
                    self.fail("request was not observed before graceful restart")
                time.sleep(.01)
            self.server.process.send_signal(signal.SIGUSR1)
            request.result(timeout=10)
        self.echo(self.server, "/echo.exz?after=restart", b"new generation")

    def test_relocated_apache_module_and_interpreter(self):
        target = self.directory / "moved distribution"
        apache = target / "apache"
        for directory, pattern in (("bin", "httpd"), ("modules", "*.so"), ("lib", "*.so*")):
            (apache / directory).mkdir(parents=True, exist_ok=True)
            for source in (SDK / directory).glob(pattern):
                if source.is_file():
                    shutil.copy2(source, apache / directory / source.name)
        relocated = relocate_commands(target / "cmotive")
        server = Server(self.directory, self.docroot, sdk=apache, vm=relocated["vm"])
        try:
            server.start()
            self.echo(server, "/echo.exz?relocated=1", b"relocated\0\xff")
            mappings = server.record["mapped_objects"]
            self.assertTrue(any(str(apache) in path and "libapr-1.so" in path for path in mappings), mappings)
            self.assertTrue(any(str(apache) in path and "mod_cmotive.so" in path for path in mappings), mappings)
            self.assertFalse(any(str(SDK) in path for path in mappings), mappings)
            RECORD["relocation"] = {"passed": True, "runtime_library_search_environment": "removed",
                "apache_runtime": {str(p.relative_to(apache)): digest(p) for p in apache.rglob("*") if p.is_file()},
                "cmotive_runtime": {str(p.relative_to(target / "cmotive")): digest(p)
                                     for p in (target / "cmotive").rglob("*") if p.is_file()},
                "cmotive_commands": {name: {"path": str(path), "sha256": digest(path)} for name, path in relocated.items()}}
        finally:
            server.close()


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False).result
    RECORD["status"] = "PASS" if result.wasSuccessful() else "FAIL"
    RECORD["tests_run"] = result.testsRun
    RECORD["failures"] = len(result.failures)
    RECORD["errors"] = len(result.errors)
    RECORD["skipped"] = len(result.skipped)
    persist()
    print("Apache evidence: " + str(EVIDENCE / "receipt.json"), flush=True)
    sys.exit(0 if result.wasSuccessful() else 1)
