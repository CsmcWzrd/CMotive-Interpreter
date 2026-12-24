"""Local TLS/QUIC native and interpreted class integration qualification."""
from __future__ import annotations

import json
import os
from pathlib import Path
import selectors
import re
import shlex
import subprocess
import tempfile
import unittest

from native_tools import command_path

ROOT = Path(__file__).resolve().parents[1]
PREFIX = Path(os.environ.get("CMOTIVE_NETWORK_PREFIX", ROOT / "3rd_party/install")).resolve()


class TLSQUIC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (PREFIX / "include/openssl/ssl.h").is_file():
            raise RuntimeError("Build the pinned network SDK first, or set CMOTIVE_NETWORK_PREFIX")
        generated = ROOT / "tests/generated"
        generated.mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix="tls-quic-", dir=generated)
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        cls.env = os.environ.copy()
        cls.env["LD_LIBRARY_PATH"] = str(PREFIX / "lib")
        cls.env["OPENSSL_CONF"] = str(cls.directory / "empty.cnf")
        (cls.directory / "empty.cnf").write_text("")
        openssl = str(PREFIX / "bin/openssl")
        version = cls.run_command([openssl, "version"])
        if "OpenSSL 3.5.10 " not in version.stdout:
            raise RuntimeError("TLS/QUIC qualification requires the pinned OpenSSL3.5.10 SDK")
        cls.receipts = [{"openssl_version": version.stdout.strip(), "prefix": str(PREFIX)}]
        for stem, common_name in (("ca", "CMotive local test CA"), ("wrong-ca", "CMotive unrelated test CA")):
            cls.run_command([openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                             "-noenc", "-days", "2", "-subj", "/CN=" + common_name,
                             "-addext", "basicConstraints=critical,CA:TRUE", "-keyout", str(cls.directory / (stem + ".key")),
                             "-out", str(cls.directory / (stem + ".pem"))])
        cls.run_command([openssl, "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                         "-noenc", "-subj", "/CN=localhost", "-keyout", str(cls.directory / "server.key"),
                         "-out", str(cls.directory / "server.csr")])
        (cls.directory / "extensions.cnf").write_text(
            "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1\n"
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n")
        cls.run_command([openssl, "x509", "-req", "-in", str(cls.directory / "server.csr"),
                         "-CA", str(cls.directory / "ca.pem"), "-CAkey", str(cls.directory / "ca.key"),
                         "-CAcreateserial", "-days", "2", "-extfile", str(cls.directory / "extensions.cnf"),
                         "-out", str(cls.directory / "server.pem")])
        for key in cls.directory.glob("*.key"):
            key.chmod(0o600)
        cls.fixture = cls.build_fixture("native", sanitizer=False)
        cls.addClassCleanup(cls.save_receipts)

    @classmethod
    def run_command(cls, command, *, timeout=120, environment=None):
        result = subprocess.run(command, capture_output=True, text=True, env=environment or cls.env,
                                timeout=timeout, cwd=ROOT)
        if result.returncode:
            if hasattr(cls, "receipts"):
                cls.receipts.append({"failed_command": command, "exit": result.returncode,
                                     "stdout": result.stdout, "stderr": result.stderr})
            raise AssertionError(f"Command failed ({result.returncode}): {command!r}\n{result.stdout}\n{result.stderr}")
        return result

    @classmethod
    def save_receipts(cls):
        output = os.environ.get("CMOTIVE_TLS_QUIC_EVIDENCE")
        if output:
            destination = Path(output)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(cls.receipts, indent=2) + "\n")

    @classmethod
    def build_fixture(cls, name, sanitizer):
        binary = cls.directory / ("test-tls-quic-" + name)
        if binary.exists():
            return binary
        command = shlex.split(os.environ.get("CC", "cc")) + [
            "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
            "-ffunction-sections", "-fdata-sections", "-DCMOTIVE_HAVE_NETWORK=1",
            "-I" + str(ROOT / "src"), "-I" + str(PREFIX / "include"),
            str(ROOT / "tests/test_tls_quic.c"), str(ROOT / "src/host_tls.c"), str(ROOT / "src/host_quic.c"),
            str(ROOT / "src/host_services.c"), str(ROOT / "src/host_extended.c"), str(ROOT / "src/extended80.c"), str(ROOT / "src/extended80_parse.c"), str(ROOT / "src/extended80_decimal.c"), str(ROOT / "src/extended80_hex.c"), str(ROOT / "src/platform.c"),
            "-L" + str(PREFIX / "lib"), "-Wl,--gc-sections", "-Wl,-rpath," + str(PREFIX / "lib"),
            "-lssl", "-lcrypto", "-lm", "-pthread", "-o", str(binary)]
        if sanitizer:
            command += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-fno-sanitize-recover=all"]
        cls.run_command(command)
        loaded = cls.run_command(["ldd", str(binary)])
        for library in ("libssl.so.3", "libcrypto.so.3"):
            matching = [line for line in loaded.stdout.splitlines() if library in line]
            if not matching or not all(str(PREFIX / "lib") in line for line in matching):
                raise AssertionError("Fixture resolved a system TLS library: " + loaded.stdout)
        cls.receipts.append({"fixture": name, "build_command": command, "loader": loaded.stdout})
        return binary

    def test_native_binary_streams_lifetimes_and_rejections(self):
        result = self.run_command([str(self.fixture), str(self.directory)])
        report = re.search(r"native checks passed: (\d+); descriptors before=(-?\d+) after=(-?\d+)", result.stdout)
        self.assertIsNotNone(report, result.stdout)
        self.assertGreaterEqual(int(report[1]), 250)
        self.assertEqual(report[2], report[3])
        self.receipts.append({"test": "native", "exit": 0, "stdout": result.stdout})

    def test_native_address_and_undefined_sanitizers(self):
        binary = self.build_fixture("sanitized", sanitizer=True)
        environment = self.env.copy()
        environment["ASAN_OPTIONS"] = "detect_leaks=0:halt_on_error=1"
        environment["UBSAN_OPTIONS"] = "halt_on_error=1:print_stacktrace=1"
        result = self.run_command([str(binary), str(self.directory)], environment=environment)
        self.assertRegex(result.stdout, r"native checks passed: [0-9]+")
        self.receipts.append({"test": "address-undefined-sanitized", "exit": 0, "leak_detection": False,
                              "stdout": result.stdout, "stderr": result.stderr,
                              "qualification_limit": "This pass is not a LeakSanitizer qualification"})

    @unittest.skipUnless(os.environ.get("CMOTIVE_RUN_STRICT_LSAN") == "1", "strict LSan is a separate explicit gate; this environment previously rejected its ptrace-based detector")
    def test_native_strict_leak_sanitizer(self):
        binary = self.build_fixture("sanitized", sanitizer=True)
        environment = self.env.copy()
        environment["ASAN_OPTIONS"] = "detect_leaks=1:halt_on_error=1"
        environment["UBSAN_OPTIONS"] = "halt_on_error=1:print_stacktrace=1"
        result = self.run_command([str(binary), str(self.directory)], environment=environment)
        self.receipts.append({"test": "strict-leak-sanitized", "exit": 0, "leak_detection": True,
                              "stdout": result.stdout, "stderr": result.stderr})

    def interpreted_client(self, quic):
        mode = "quic" if quic else "tls"
        process = subprocess.Popen([str(self.fixture), str(self.directory), "--serve-" + mode],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env, cwd=ROOT)
        self.addCleanup(lambda: process.kill() if process.poll() is None else None)
        selector = selectors.DefaultSelector()
        self.addCleanup(selector.close)
        selector.register(process.stdout, selectors.EVENT_READ)
        self.assertTrue(selector.select(10), "native server did not announce its loopback port")
        line = process.stdout.readline()
        self.assertRegex(line, r"^PORT [0-9]+\n$")
        port = int(line.split()[1])
        name = "QUIC" if quic else "TLS"
        ca = json.dumps(str(self.directory / "ca.pem"))
        body = f'''Plugin Sys::{name};
Int32 main () {{
    connection : {name}Connection;
    If (!connection.Connect("127.0.0.1", {port}, "localhost", {ca}, "cmotive-test", 10000)) {{ Return 1; }}
    data : Uchar[5] = {{67, 0, 77, 255, 10}};
    received : Uchar[5];
'''
        if quic:
            body += '''    stream : QUICStream* = connection.OpenStream(0, 10000);
    If (stream == Null || !stream.IsOpen()) { Return 2; }
    If (stream.Write((Char*)data, 5, 10000) != 5 || stream.Finish() != 1) { Return 3; }
    If (stream.Read((Char*)received, 5, 10000) != 5) { Return 4; }
    tail : Char[1]; If (stream.Read(tail, 1, 10000) != 0) { Return 5; }
    stream.Close(); Delete stream;
'''
        else:
            body += '''    If (connection.Write((Char*)data, 5, 10000) != 5) { Return 3; }
    If (connection.Read((Char*)received, 5, 10000) != 5) { Return 4; }
'''
        body += '''    index : Int = 0;
    While (index < 5) { If (received[index] != data[index]) { Return 6; } index++; }
    connection.Shutdown(3000); connection.Close();
    If (connection.IsOpen()) { Return 7; }
    Return 0;
}
'''
        source, archive = self.directory / (mode + ".CMOT"), self.directory / (mode + ".exz")
        source.write_text("#####CMotive\n" + body + "#####CMotive-End\n")
        self.run_command([str(command_path("compiler")), str(source), "-I", str(ROOT / "stdlib/include"), "-o", str(archive)])
        result = self.run_command([str(command_path("vm")), str(archive)], timeout=30)
        stdout, stderr = process.communicate(timeout=15)
        self.assertEqual(process.returncode, 0, stdout + stderr)
        self.assertIn("SERVER_OK", stdout)
        self.receipts.append({"test": "interpreted-" + mode, "exit": result.returncode,
                              "stdout": result.stdout, "server_stdout": stdout})

    def test_interpreted_tls_classes(self):
        self.interpreted_client(False)

    def test_interpreted_quic_classes(self):
        self.interpreted_client(True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
