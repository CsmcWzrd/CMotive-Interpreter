#!/usr/bin/env python3
"""Real compiler/VM diagnostics, file/console logging and binary stdio.

The command resolver honors native qualification manifests and relocated builds.
Adapter instrumentation is separate from any instrumented Parrot qualification.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from native_tools import command_path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import network_build
from native_evidence import clean_loader_environment


class RuntimeDiagnostics(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-diagnostics-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.serial = 0

    def compile(self, body, *, library=False):
        self.serial += 1
        source = self.directory / f"diagnostics-{self.serial}.CMOT"
        output = source.with_suffix(".exz")
        body = re.sub(r"(Plugin\s+[^;\n]+;)\s*", r"\1\n", body)
        source.write_text("#####CMotive\n" + body + "\n#####CMotive-End\n", encoding="utf-8")
        command = [str(command_path("compiler")), str(source), "-o", str(output)]
        if library:
            command += ["--link", str(library)]
        else:
            command += ["-I", str(ROOT / "stdlib/include")]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=90,
                                env=clean_loader_environment())
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode("utf-8", "replace"))
        self.assertTrue(output.is_file())
        return output

    def execute(self, archive, arguments=(), data=b"", expected=0):
        result = subprocess.run([str(command_path("vm")), str(archive), "--", *map(str, arguments)],
                                cwd=ROOT, input=data, capture_output=True, timeout=30,
                                env=clean_loader_environment())
        if expected == 0:
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode("utf-8", "replace"))
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def assert_stack(self, result, message):
        text = result.stderr.decode("utf-8", "replace")
        self.assertIn(message, text)
        self.assertIn("Call stack:", text)
        stack = text.split("Call stack:", 1)[1]
        positions = [stack.find(name) for name in ("DiagnosticLeaf", "DiagnosticMiddle", "cmotive_entry")]
        self.assertTrue(all(at >= 0 for at in positions), text)
        self.assertEqual(positions, sorted(positions), text)

    def test_nested_runtime_failure_call_stack(self):
        archive = self.compile('''I32 DiagnosticLeaf denominator:I32 () { Return 12 / denominator; }
I32 DiagnosticMiddle () { Return DiagnosticLeaf(0); }
I32 main () { Return DiagnosticMiddle(); }''')
        self.assert_stack(self.execute(archive, expected=1), "division")

    def test_nested_user_exception_and_caught_exception(self):
        body = '''Plugin Sys::Exception;
Void DiagnosticLeaf () { Sys::Exception::throwCode("diagnostic-sentinel", 17); }
Void DiagnosticMiddle () { DiagnosticLeaf(); }
'''
        archive = self.compile(body + "I32 main () { DiagnosticMiddle(); Return 0; }")
        self.assert_stack(self.execute(archive, expected=1), "diagnostic-sentinel")
        archive = self.compile(body + '''I32 main () { caught:Boolean=False;
Try { DiagnosticMiddle(); } Catch (message:Char*) { caught=True; Println(message); Println(Sys::Exception::lastCode()); }
If (!caught) { Return 1; } Println("caught"); Return 0; }''')
        result = self.execute(archive)
        self.assertEqual(result.stdout, b"diagnostic-sentinel\n17\ncaught\n")
        self.assertEqual(result.stderr, b"")

    def test_repeated_forwarding_preserves_stack_payload_and_cleanup_order(self):
        archive = self.compile('''Plugin Sys::Exception;
Class TraceGuard { Public { marker:I32; ~TraceGuard () { Println(marker); } } };
Void DiagnosticLeaf () { guard:TraceGuard; guard.marker=1;
Sys::Exception::throwCode("diagnostic-sentinel",17); }
Void DiagnosticMiddle () { guard:TraceGuard; guard.marker=2;
Try { DiagnosticLeaf(); } Catch (message:Char*) {
    If (Sys::Exception::lastCode()!=17) { Throw 99; }
    Try { Throw; } Catch (same:Char*) { Println(same); Throw; }
} }
I32 main () { guard:TraceGuard; guard.marker=3; DiagnosticMiddle(); Return 0; }''')
        result = self.execute(archive, expected=1)
        self.assert_stack(result, "diagnostic-sentinel")
        self.assertEqual(result.stdout, b"1\ndiagnostic-sentinel\n2\n3\n")
        self.assertEqual(result.stderr.count(b"DiagnosticLeaf"), 1)
        self.assertEqual(result.stderr.count(b"DiagnosticMiddle"), 1)

    def test_utf8_message_and_caught_null_text_payload(self):
        message = "caf\u00e9 \u03bb \U0001f642"
        archive = self.compile('''Plugin Sys::Exception;
I32 main () { Sys::Exception::throwText("''' + message + '''"); Return 0; }''')
        result = self.execute(archive, expected=1)
        self.assertIn(message.encode("utf-8"), result.stderr)
        archive = self.compile('''I32 main () { text:Char*=Null; caught:Boolean=False;
Try { Throw text; } Catch (same:Char*) { If (same!=Null) { Return 1; } caught=True; }
Return caught?0:2; }''')
        result = self.execute(archive)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def test_nonzero_normal_exit_has_no_failure_trace(self):
        result = self.execute(self.compile("I32 main () { Return 7; }"), expected=1)
        self.assertEqual(result.returncode, 7)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def test_deep_trace_is_bounded_and_marks_truncation(self):
        # Parrot compresses repetitions of one recursive frame. Distinct real
        # frames exercise the adapter's byte cap rather than that compression.
        functions = ["Void DiagnosticDepth80 () { Throw 37; }"]
        functions += [f"Void DiagnosticDepth{i} () {{ DiagnosticDepth{i+1}(); }}" for i in range(79, -1, -1)]
        archive = self.compile("\n".join(functions) + "\nI32 main () { DiagnosticDepth0(); Return 0; }")
        result = self.execute(archive, expected=1)
        self.assertIn(b"Call stack:", result.stderr)
        self.assertIn(b"DiagnosticDepth", result.stderr)
        self.assertIn(b"[call stack truncated]", result.stderr)
        self.assertLessEqual(len(result.stderr), 4160)

    def test_file_append_truncate_failed_open_and_console_destinations(self):
        archive = self.compile('''Plugin Sys::Logging;
I32 main argc:I32 argv:Char** () { log:Logger;
If (argc!=3 || log.SetFile(argv[1],False)!=0) { Return 1; }
log.setLevel(2); If (log.debug("hidden")!=0 || log.info("first")<=0) { Return 2; }
If (log.SetFile(argv[2],False)!=-1 || log.LastError()==0) { Return 3; }
If (log.error("after-failed-open")<=0 || log.Flush()!=0) { Return 4; }
If (log.SetConsole(1)!=0 || log.info("console-one")<=0) { Return 5; }
If (log.SetFile(argv[1],True)!=0 || log.warn("appended")<=0) { Return 6; }
If (log.SetConsole(2)!=0 || log.fatal("console-two")<=0) { Return 7; }
Return 0; }''')
        path = self.directory / "application.log"
        result = self.execute(archive, [path, self.directory / "absent" / "log"])
        self.assertEqual(path.read_bytes(), b"[info] first\n[error] after-failed-open\n[warn] appended\n")
        self.assertEqual(result.stdout, b"[info] console-one\n")
        self.assertEqual(result.stderr, b"[fatal] console-two\n")
        archive = self.compile('''Plugin Sys::Logging;
I32 main argc:I32 argv:Char** () { log:Logger;
If (log.SetFile(argv[1],False)!=0 || log.info("replaced")<=0) { Return 1; } Return 0; }''')
        self.execute(archive, [path])
        self.assertEqual(path.read_bytes(), b"[info] replaced\n")

    def test_write_failure_is_reported_to_application(self):
        if not Path("/dev/full").exists():
            self.skipTest("Linux /dev/full failure fixture is unavailable")
        archive = self.compile('''Plugin Sys::Logging;
I32 main () { log:Logger;
If (log.SetFile("/dev/full",False)!=0 || log.info("expected-write-failure")!=-1 || log.LastError()==0) { Return 1; }
If (log.SetConsole(2)!=0 || log.info("recovered")<=0) { Return 2; } Return 0; }''')
        result = self.execute(archive)
        self.assertEqual(result.stderr, b"[info] recovered\n")

    def test_binary_stdio_and_eof(self):
        archive = self.compile('''Plugin Sys::IO;
I32 main () { input:IStream; output:OStream; data:Uchar[97]; count:Int;
If (input.ReadBytes(data,0)!=0 || output.WriteBytes(data,0)!=0) { Return 1; }
While ((count=input.ReadBytes(data,97))>0) { If (output.WriteBytes(data,count)!=count) { Return 2; } }
If (count!=0 || input.ReadBytes(data,97)!=0) { Return 3; } Return 0; }''')
        payload = bytes(range(256)) * 17 + b"\0\xff\r\n binary \0"
        result = self.execute(archive, data=payload)
        self.assertEqual(result.stdout, payload)
        self.assertEqual(result.stderr, b"")

    def test_binary_stdio_rejects_out_of_bounds_count(self):
        for operation, count in (("ReadBytes", 5), ("WriteBytes", -1)):
            stream = "IStream" if operation == "ReadBytes" else "OStream"
            with self.subTest(operation=operation):
                archive = self.compile(f'''Plugin Sys::IO;
I32 main () {{ stream:{stream}; data:Uchar[4]; stream.{operation}(data,{count}); Return 0; }}''')
                result = self.execute(archive, expected=1)
                self.assertIn(b"buffer", result.stderr)
                self.assertEqual(result.stdout, b"")

    def test_precompiled_stdlib_exports_new_methods(self):
        # Build with the selected compiler, so native/relocated qualification
        # never silently links a canonical library from a different build.
        library = self.directory / "Sys.exz"
        built = subprocess.run([str(command_path("compiler")), str(ROOT / "stdlib/Sys.CMOT"),
                                "-I", str(ROOT / "stdlib/include"), "--library", "--module", "Sys",
                                "-o", str(library)], cwd=ROOT, capture_output=True, timeout=90,
                               env=clean_loader_environment())
        self.assertEqual(built.returncode, 0, (built.stdout + built.stderr).decode("utf-8", "replace"))
        archive = self.compile('''I32 main () { input:Sys::IO::IStream; output:Sys::IO::OStream;
log:Sys::Logging::Logger; data:Uchar[4];
If (input.ReadBytes(data,4)!=4 || output.WriteBytes(data,4)!=4) { Return 1; }
If (log.SetConsole(2)!=0 || log.info("linked")<=0 || log.Flush()!=0) { Return 2; }
Return 0; }''', library=library)
        result = self.execute(archive, data=b"\0\xff\nX")
        self.assertEqual(result.stdout, b"\0\xff\nX")
        self.assertEqual(result.stderr, b"[info] linked\n")

    def native(self, instrumented):
        binary = self.directory / ("native-diagnostics-asan" if instrumented else "native-diagnostics")
        command = ["cc", "-std=c11", "-O1", "-g", "-Isrc", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]
        if instrumented:
            command += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
        command += ["tests/test_runtime_diagnostics.c", "src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c", "src/platform.c",
                    *network_build.extension_sources(ROOT), "-lm", "-pthread", "-o", str(binary)]
        environment = clean_loader_environment()
        built = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, timeout=180)
        self.assertEqual(built.returncode, 0, (built.stdout + built.stderr).decode("utf-8", "replace"))
        environment.update(ASAN_OPTIONS="detect_leaks=0:halt_on_error=1", UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
        result = subprocess.run([str(binary), str(self.directory)], cwd=ROOT, env=environment,
                                capture_output=True, timeout=30)
        output = (result.stdout + result.stderr).decode("utf-8", "replace")
        self.assertEqual(result.returncode, 0, output)
        self.assertRegex(output, r"^PASS: [1-9][0-9]* runtime logging and binary I/O checks\n$")
        print(output.strip(), flush=True)

    def test_native_context_contracts(self):
        self.native(False)

    def test_native_context_asan_ubsan(self):
        self.native(True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
