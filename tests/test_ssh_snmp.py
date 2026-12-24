#!/usr/bin/env python3
"""Real SSHv2 and SNMPv1/v2c/v3 tests on isolated loopback fixtures.

Requires the source-built network dependency profile. This suite performs no
downloads and never contacts a non-loopback endpoint. NativeProtocolTests
exercises the typed C host boundary; InterpretedProtocolTests compiles CMotive
sources into EXZ archives and runs the actual Parrot-backed interpreter.
"""
import contextlib
import json
import os
from pathlib import Path
import select
import shlex
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest

import test_sys_stdlib as system_tests
from fixtures.snmp_loopback_values import SnmpValues

ROOT = system_tests.ROOT
PREFIX = Path(os.environ.get("CMOTIVE_NETWORK_PREFIX", str(ROOT / "3rd_party/install"))).resolve()
SUITE = None


class LocalFixtures:
    def __init__(self):
        self.cleanup = contextlib.ExitStack()
        self.directory = Path(self.cleanup.enter_context(tempfile.TemporaryDirectory(prefix="cmotive-ssh-snmp-")))
        self.environment = dict(os.environ)
        self.environment["LD_LIBRARY_PATH"] = str(PREFIX / "lib") + os.pathsep + self.environment.get("LD_LIBRARY_PATH", "")
        self.environment["MIBS"] = ""
        self.environment["MIBDIRS"] = ""
        self.environment["SNMP_PERSISTENT_DIR"] = str(self.directory / "persistent")
        (self.directory / "persistent").mkdir()
        self.native = self.directory / "test_ssh_snmp"
        self.disabled = self.directory / "test_ssh_snmp_disabled"
        self.server = self.directory / "ssh_loopback_server"

    def checked(self, command, timeout=90):
        result = subprocess.run(list(map(str, command)), cwd=ROOT, env=self.environment,
                                capture_output=True, text=True, timeout=timeout)
        if result.returncode:
            raise RuntimeError(f"command failed ({result.returncode}): {command!r}\n{result.stdout}{result.stderr}")
        return result

    def compile(self):
        required = [PREFIX / "include/libssh/libssh.h", PREFIX / "include/net-snmp/net-snmp-config.h",
                    PREFIX / "sbin/snmpd", PREFIX / "bin/snmpget", PREFIX / "bin/snmpset"]
        missing = [str(path) for path in required if not path.is_file()]
        if missing:
            raise RuntimeError("Build the network dependency profile before this required suite: " + ", ".join(missing))
        compiler = shlex.split(os.environ.get("CC", "cc"))
        flags = ["-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror"]
        extra = shlex.split(os.environ.get("CMOTIVE_TEST_CFLAGS", ""))
        common = [*compiler, *flags, *extra, "-Isrc", "-I" + str(PREFIX / "include")]
        linker = ["-L" + str(PREFIX / "lib"), "-Wl,-rpath," + str(PREFIX / "lib")]
        self.checked([*common, "tests/fixtures/ssh_loopback_server.c", *linker, "-lssh", "-o", self.server])
        # Compile unrelated host modules in their dependency-free profile.
        # This still uses the production descriptor registry and dispatcher.
        objects = {}
        # The registry references binary80 even in the default native profile.
        # Keep the complete arithmetic/parse/format closure in both fixtures.
        sources = [
            "host_services", "host_extended", "extended80", "extended80_parse",
            "extended80_decimal", "extended80_hex",
            "host_web", "host_transfer", "host_tls", "host_quic", "host_backend",
            "host_ssh", "host_snmp", "host_database", "host_xml", "host_regex",
            "host_unicode",
        ]
        for source in sources:
            output = self.directory / (source + ".o")
            network = source in ("host_ssh", "host_snmp")
            features = ["-DCMOTIVE_HAVE_NETWORK=1"] if network else []
            self.checked([*common, *features, "-c",
                          "src/" + source + ".c", "-o", output])
            objects[source] = output
        self.checked([*common, "tests/test_ssh_snmp.c", *objects.values(), *linker,
                      "-lssh", "-lnetsnmp", "-lssl", "-lcrypto", "-lm", "-pthread", "-o", self.native])
        # Identify the two enabled providers explicitly. Appending a new host
        # module must not retain an enabled SSH object in the disabled build.
        disabled_objects = [output for source, output in objects.items()
                            if source not in ("host_ssh", "host_snmp")]
        for source in ("host_ssh", "host_snmp"):
            output = self.directory / (source + "-disabled.o")
            self.checked([*common, "-c", "src/" + source + ".c", "-o", output])
            disabled_objects.append(output)
        self.checked([*common, "tests/test_ssh_snmp.c", *disabled_objects,
                      "-lm", "-pthread", "-o", self.disabled])

    def process(self, command, name, stdout=subprocess.PIPE):
        log = self.cleanup.enter_context(open(self.directory / (name + ".log"), "w+"))
        process = subprocess.Popen(list(map(str, command)), cwd=ROOT, env=self.environment,
                                   stdout=stdout, stderr=log, text=True, start_new_session=True)

        def stop():
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=3)
            else:
                # A terminated listener may have live, short-lived children.
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            if process.stdout:
                process.stdout.close()

        self.cleanup.callback(stop)
        return process, log

    def start(self):
        self.compile()
        self.ssh, self.ssh_log = self.process([self.server, self.directory], "ssh")
        ready, _, _ = select.select([self.ssh.stdout], [], [], 10)
        if not ready:
            raise RuntimeError("local SSH fixture did not publish its port")
        line = self.ssh.stdout.readline()
        if not line.strip().isdigit():
            self.ssh_log.seek(0)
            raise RuntimeError("local SSH fixture failed: " + self.ssh_log.read())
        self.ssh_port = int(line)
        self.known_hosts = self.directory / "known_hosts"
        self.wrong_hosts = self.directory / "wrong_hosts"
        self.client_key = self.directory / "client_key"

        # Accept and retain a local connection without sending an SSH banner.
        self.silent_tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.silent_tcp.bind(("127.0.0.1", 0))
        self.silent_tcp.listen(4)
        self.silent_tcp.settimeout(0.05)
        self.silent_tcp_port = self.silent_tcp.getsockname()[1]
        self.silent_clients = []
        self.silent_stop = threading.Event()

        def accept_silent():
            while not self.silent_stop.is_set():
                try:
                    connection, _ = self.silent_tcp.accept()
                    self.silent_clients.append(connection)
                except socket.timeout:
                    continue
                except OSError:
                    return

        self.silent_thread = threading.Thread(target=accept_silent, daemon=True)
        self.silent_thread.start()

        def stop_silent():
            self.silent_stop.set()
            self.silent_tcp.close()
            self.silent_thread.join(timeout=1)
            for connection in self.silent_clients:
                connection.close()

        self.cleanup.callback(stop_silent)
        self.silent_udp = self.cleanup.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.silent_udp.bind(("127.0.0.1", 0))
        self.silent_udp_port = self.silent_udp.getsockname()[1]
        self.values = SnmpValues()
        self.cleanup.callback(self.values.close)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            self.snmp_port = reservation.getsockname()[1]
        config = self.directory / "snmpd.conf"
        config.write_text(f"""agentaddress udp:127.0.0.1:{self.snmp_port}
rwcommunity fixture-write 127.0.0.1
createUser fixture SHA-256 fixture-authentication AES fixture-privacy
rwuser fixture priv
sysServices 72
sysName cmotive-loopback
""")
        self.snmp, self.snmp_log = self.process([PREFIX / "sbin/snmpd", "-f", "-Lo", "-C", "-c", config,
                                               "-p", self.directory / "snmpd.pid"], "snmp", stdout=subprocess.DEVNULL)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            ready = subprocess.run([str(PREFIX / "bin/snmpget"), "-v2c", "-c", "fixture-write", "-On",
                                    "-r", "0", "-t", "0.1", f"127.0.0.1:{self.snmp_port}", "1.3.6.1.2.1.1.1.0"],
                                   env=self.environment, capture_output=True, text=True, timeout=2)
            if ready.returncode == 0:
                return
            if self.snmp.poll() is not None:
                break
            time.sleep(0.03)
        self.snmp_log.seek(0)
        raise RuntimeError("isolated loopback SNMP agent failed readiness: " + self.snmp_log.read())

    def reset_mutable_state(self):
        self.values.reset()
        self.checked([PREFIX / "bin/snmpset", "-v2c", "-c", "fixture-write", "-On", "-r", "0", "-t", "0.2",
                      f"127.0.0.1:{self.snmp_port}", "1.3.6.1.2.1.1.4.0", "s", "CMotive fixture"], timeout=3)


def setUpModule():
    global SUITE
    SUITE = LocalFixtures()
    try:
        SUITE.start()
    except BaseException:
        SUITE.cleanup.close()
        raise


def tearDownModule():
    if SUITE is not None:
        SUITE.cleanup.close()


class NativeProtocolTests(unittest.TestCase):
    def setUp(self):
        SUITE.reset_mutable_state()

    def test_disabled_profile_empty_owner_cleanup(self):
        result = SUITE.checked([SUITE.disabled, "disabled"], timeout=5)
        self.assertRegex(result.stdout, r"[1-9][0-9]+ SSH/SNMP checks passed")
        print(result.stdout.strip(), flush=True)

    def test_ssh_transport_credentials_buffers_and_lifetime(self):
        result = SUITE.checked([SUITE.native, "ssh", SUITE.ssh_port, SUITE.silent_tcp_port,
                                SUITE.known_hosts, SUITE.wrong_hosts, SUITE.client_key], timeout=45)
        self.assertRegex(result.stdout, r"[1-9][0-9]+ SSH/SNMP checks passed")
        self.assertNotIn("pass phrase:", result.stderr.lower())
        print(result.stdout.strip(), flush=True)

    def test_snmp_versions_usm_isolation_values_and_lifetime(self):
        result = SUITE.checked([SUITE.native, "snmp", SUITE.snmp_port, SUITE.silent_udp_port], timeout=45)
        self.assertRegex(result.stdout, r"[1-9][0-9]+ SSH/SNMP checks passed")
        print(result.stdout.strip(), flush=True)

    def test_snmp_exact_scalar_boundaries_and_typed_set_encoding(self):
        try:
            result = SUITE.checked([SUITE.native, "snmp_values", SUITE.values.port], timeout=30)
        except RuntimeError as error:
            raise AssertionError(f"{error}\nFixture errors: {SUITE.values.errors}; alive: {SUITE.values.thread.is_alive()}") from error
        self.assertRegex(result.stdout, r"[1-9][0-9]+ SSH/SNMP checks passed")
        self.assertEqual(SUITE.values.errors, [])
        self.assertEqual(SUITE.values.set_types, {2, 4, 6, 65, 66, 67})
        print(result.stdout.strip(), flush=True)


class InterpretedProtocolTests(unittest.TestCase):
    run_cmotive = system_tests.SysExecution.run_cmotive

    def setUp(self):
        system_tests.SysExecution.setUp(self)
        SUITE.reset_mutable_state()

    def test_ssh_classes_binary_streams_and_close(self):
        self.run_cmotive(f'''Plugin Sys::SSH;
Int32 main () {{
  session : Session; channel : Channel;
  If (!Available() || Version() == Null) {{ Return 1; }}
  If (!session.Connect("127.0.0.1",{SUITE.ssh_port},"fixture",{json.dumps(str(SUITE.known_hosts))},1000)) {{ Return 2; }}
  If (session.AuthPassword("fixture-password") != 0 || !channel.Open(&session,1000)) {{ Return 3; }}
  If (channel.Exec("fixture",1000) != 0) {{ Return 4; }}
  output : Uchar[16]; errors : Char[16]; count : Int = 0; used : Int = 0;
  While ((count = channel.Read(output+used,16-used,False,1000)) > 0) {{ used += count; }}
  If (count != 0 || used != 4 || output[0] != 65 || output[1] != 0 || output[2] != 66 || output[3] != 255) {{ Return 5; }}
  If (channel.Read(errors,16,True,1000) != 4 || errors[0] != 'e' || channel.ExitStatus() != 7 || !channel.EOF()) {{ Return 6; }}
  If (session.Close() != 0 || channel.Close() != 0 || channel.Close() != 0 || session.Close() != 0) {{ Return 7; }}
  Return 0;
}}''')

    def test_ssh_parent_close_invalidates_channel(self):
        self.run_cmotive(f'''Plugin Sys::SSH;
Int32 main () {{
  session : Session; channel : Channel;
  If (!session.Connect("127.0.0.1",{SUITE.ssh_port},"fixture",{json.dumps(str(SUITE.known_hosts))},1000) ||
      session.AuthPassword("fixture-password") != 0 || !channel.Open(&session,1000)) {{ Return 1; }}
  session.Close(); channel.EOF(); Return 0;
}}''', runtime_ok=False, diagnostic="parent session is closed")

    def test_snmp_classes_v2c_and_response_lifetime(self):
        self.run_cmotive(f'''Plugin Sys::SNMP;
Int32 main () {{
  client : Client; response : Response;
  If (!Available() || Version() == Null) {{ Return 1; }}
  If (!client.OpenCommunity("127.0.0.1",{SUITE.snmp_port},2,"fixture-write",200,0)) {{ Return 2; }}
  If (!response.Get(&client,"1.3.6.1.2.1.1.7.0") || response.Status() != 0 || response.Count() != 1 ||
      response.Type(0) != IntegerType() || response.Integer(0) != 72) {{ Return 3; }}
  If (!response.GetBulk(&client,"1.3.6.1.2.1.1.1.0",4) || response.Count() != 4) {{ Return 4; }}
  If (client.Close() != 0 || response.Count() != 4 || response.Close() != 0 || response.Close() != 0) {{ Return 5; }}
  Return 0;
}}''')

    def test_snmp_classes_v3_authpriv(self):
        self.run_cmotive(f'''Plugin Sys::SNMP;
Int32 main () {{
  client : Client; response : Response;
  If (!client.OpenUSM("127.0.0.1",{SUITE.snmp_port},"fixture","fixture-authentication","fixture-privacy",200,0)) {{ Return 1; }}
  If (!response.Get(&client,"1.3.6.1.2.1.1.1.0") || response.Status() != 0 ||
      response.Type(0) != OctetStringType() || response.Size(0) == 0 || response.Text(0) == Null) {{ Return 2; }}
  Return 0;
}}''')

    def test_snmp_invalid_oid_halts_before_request(self):
        self.run_cmotive(f'''Plugin Sys::SNMP;
Int32 main () {{
  client : Client; response : Response;
  If (!client.OpenCommunity("127.0.0.1",{SUITE.snmp_port},2,"fixture-write",200,0)) {{ Return 1; }}
  response.Get(&client,"1.3.6."); Return 0;
}}''', runtime_ok=False, diagnostic="bounded numeric dotted OID")


if __name__ == "__main__":
    unittest.main(verbosity=2)
