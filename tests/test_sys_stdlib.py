#!/usr/bin/env python3
"""Execute interpreted Sys classes through the real EXZ/Parrot toolchain.

No native CMotive oracle or alternate interpreter executes the programs.
Random algorithm expectations are independently supplied by Python's sorted.
"""
import json
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("CMOTIVE_TEST_COMPILER", str(ROOT / "bin/CMotiveBCC")))
VM = Path(os.environ.get("CMOTIVE_TEST_VM", str(ROOT / "bin/CMotive")))
INCLUDE = ROOT / "stdlib/include"


class SysExecution(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cmotive-sys-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def run_cmotive(self, body, *, stdin="", runtime_ok=True, diagnostic="", libraries=(), timeout=30):
        source = self.directory / "test.CMOT"
        body = re.sub(r"(Plugin\s+[^;\n]+;)\s*", r"\1\n", body)
        source.write_text("#####CMotive\n" + body + "\n#####CMotive-End\n")
        output = self.directory / "test.exz"
        output.unlink(missing_ok=True)
        command = [str(COMPILER), str(source), "-I", str(INCLUDE), "-o", str(output)]
        for library in libraries:
            command += ["--link", str(library)]
        compiled = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        self.assertTrue(output.is_file(), "compiler reported success without creating the EXZ archive")
        self.assertGreater(output.stat().st_size, 0, "compiler created an empty archive")
        ran = subprocess.run([str(VM), str(output)], input=stdin, capture_output=True, text=True, timeout=timeout)
        if runtime_ok:
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        else:
            self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            if diagnostic:
                self.assertIn(diagnostic, ran.stdout + ran.stderr)
        return ran

    def test_io_classes_and_fluent_console(self):
        ran = self.run_cmotive('''Plugin Sys::IO;
Int32 main () {
  out : OStream; out.Expect("%s");
  If (out.Write("hello") != 5) { Return 1; }
  out.WriteInt(-42); out.WriteUint(18446744073709551615); out.WriteDouble(1.25);
  fmt : Formatter; fmt.Println("!");
  buffer : Char[32]; If (fmt.Sprintf(buffer, "100%% done") != 9) { Return 2; }
  cout.expect("%s").write(buffer).write("\\n");
  input : IStream; number : Int = 0; input.Expect("%d");
  If (input.ReadInt(&number) != 1 || number != -123) { Return 3; }
  text : Char[16]; input.Expect("%s"); If (input.ReadString(text) != 1) { Return 4; }
  cout.write(text).write("\\n"); value : Double = 0.0; input.Expect("%lf");
  If (input.ReadDouble(&value) != 1 || value != 2.5) { Return 5; }
  cout.flush(); Return 0;
}''', stdin="-123 token 2.5\n")
        self.assertEqual(ran.stdout, "hello-42184467440737095516151.25!\n100% done\ntoken\n")

    def test_stdio_compatibility_import_preserves_package(self):
        ran = self.run_cmotive('''Package Application;
expected : Int = 42;
Plugin Sys::Stdio;
Int32 main () {
  If (expected != 42) { Return 1; }
  cout.expect("%s").write("CMotive formal main\\n"); Return 0;
}''')
        self.assertEqual(ran.stdout, "CMotive formal main\n")

    def test_typed_stream_formats_and_independent_stream_state(self):
        ran = self.run_cmotive('''Plugin Sys::IO;
Int32 main () {
  numbers : OStream; labels : OStream;
  numbers.expect("value=%+04d\\n"); labels.expect("[%s]");
  labels.write("a"); numbers.write((Int)7); labels.write("b");
  numbers.expect("%#06x\\n").write((Uint)255); numbers.expect("%.2f\\n").write(1.25);
  numbers.expect("%.21Lg\\n").write(9007199254740993.0L);
  integerInput : IStream; stringInput : IStream; doubleInput : IStream;
  integerInput.expect("%d"); stringInput.expect("%s"); doubleInput.expect("%lf");
  integer : Int = 0; text : Char[8]; fraction : Double = 0.0;
  If (integerInput.ReadInt(&integer) != 1 || integer != 17 || stringInput.ReadString(text) != 1 || text[0] != 'w' || doubleInput.ReadDouble(&fraction) != 1 || fraction != 2.5) { Return 1; }
  Return 0;
}''', stdin='17 word 2.5\n')
        self.assertEqual(ran.stdout, '[a]value=+007\n[b]0x00ff\n1.25\n9007199254740993\n')
        cases = [
            'stream : OStream; stream.expect("%n");',
            'stream : OStream; stream.expect("%d%s");',
            'stream : OStream; stream.expect("%s").write((Int)1);',
            'stream : OStream; format : Char[3] = "%d"; stream.expect(format); format[1] = \'n\'; stream.write((Int)1);',
        ]
        for body in cases:
            with self.subTest(body=body):
                rejected = self.run_cmotive('Plugin Sys::IO;\nInt32 main () {' + body + ' Return 0; }', runtime_ok=False, diagnostic='stream')
                self.assertEqual(rejected.stdout, '')

    def test_file_filesystem_classes_and_binary_buffers(self):
        path = json.dumps(str(self.directory / "payload.dat"))
        moved = json.dumps(str(self.directory / "moved.dat"))
        folder = json.dumps(str(self.directory / "folder"))
        self.run_cmotive(f'''Plugin Sys::File;
Plugin Sys::Filesystem;
Int32 main () {{
  file : File; data : Uchar[5] = {{0, 1, 255, 128, 42}}; output : Uchar[5];
  If (!file.open({path}, "w+b") || !file.IsOpen()) {{ Return 1; }}
  If (file.write(data,5) != 5 || file.tell() != 5 || file.flush() != 0) {{ Return 2; }}
  If (file.seek(0,0) != 0 || file.read(output,5) != 5) {{ Return 3; }}
  i : Int = 0; While (i < 5) {{ If (data[i] != output[i]) {{ Return 4; }} i++; }}
  If (file.close() != 0 || file.IsOpen()) {{ Return 5; }}
  path : Path; path.Set({path});
  If (!path.Exists() || !path.IsFile() || path.IsDirectory() || path.Size() != 5) {{ Return 6; }}
  If (path.RenameTo({moved}) != 0 || !path.Exists() || path.Remove() != 0) {{ Return 7; }}
  fs : Filesystem; If (fs.MakeDirectory({folder}) != 0 || !fs.IsDirectory({folder})) {{ Return 8; }}
  If (fs.Remove({folder}) != 0 || fs.CurrentPath() == Null) {{ Return 9; }} Return 0;
}}''')

    def test_string_classes_aliases_parser_and_memory(self):
        self.run_cmotive('''Plugin Sys::String;
Int32 main () {
  text : Char[64] = " Abc,abc "; string : CString; string.Set(text);
  If (string.Length() != 9 || !string.Contains("Abc") || string.CompareN(" Ab",3) != 0) { Return 1; }
  If (string.Find("abc") != text+5 || string.FindChar(65) != text+1 || string.RFindChar(98) != text+6) { Return 2; }
  upper : Char* = string.ToUpper(); trim : Char* = string.Trim(); duplicate : Char* = string.Duplicate();
  If (strcmp(upper," ABC,ABC ") != 0 || strcmp(trim,"Abc,abc") != 0 || strcmp(duplicate,text) != 0) { Return 3; }
  freePtr(upper); freePtr(trim); freePtr(duplicate);
  dst : Char[32] = "ab"; strcat(dst,"cd"); strncat(dst,"efgh",2);
  If (strcmp(dst,"abcdef") != 0 || strspn(dst,"abc") != 3 || strcspn(dst,"de") != 3) { Return 4; }
  If (strpbrk(dst,"xey") != dst+4 || strcasecmp("AbC","aBc") != 0) { Return 5; }
  character : Character; If (!character.IsAlpha(90) || !character.IsDigit(48) || !character.IsSpace(10) || character.ToLower(65) != 97) { Return 6; }
  memory : Memory; memory.Move(dst+1,dst,6); If (strcmp(dst,"aabcdef") != 0) { Return 7; }
  memory.Set(dst,120,2); If (dst[0] != 120 || dst[1] != 120 || memory.Compare(dst,dst,4) != 0) { Return 8; }
  parser : StringParser; parser.Parse("one,two\\\\,joined;three,,", ";", ",", '\\\\');
  If (parser.Rows() != 2 || parser.Cols(0) != 2 || parser.Cols(1) != 3 || strcmp(parser.At(0,1),"two,joined") != 0) { Return 9; }
  parser.Clear(); If (parser.Rows() != 0) { Return 10; }
  string.Set("-123"); If (string.ToInt32() != -123 || string.ToInt() != -123 || string.ToDouble() != -123.0) { Return 11; }
  Return 0;
}''')

    def test_wide_code_unit_classes(self):
        self.run_cmotive('''Plugin Sys::Wide;
Int32 main () {
  a : Char16[16] = {65, 0x20AC, 66, 0}; b : Char16[16];
  w : Wide16String; w.Set(a); If (w.Length() != 3 || w.Find(0x20AC) != a+1 || w.RFind(0) != a+3) { Return 1; }
  w.CopyTo(b); If (w16cmp(a,b) != 0) { Return 2; }
  w16cat(b,a); If (w16len(b) != 6 || w16ncmp(a,b,3) != 0) { Return 3; }
  w16ncpy(b,a,6); If (b[3] != 0 || b[5] != 0) { Return 4; }
  x : Char32[8] = {0x1F600, 65, 0}; y : Char32[8]; wide : Wide32String;
  wide.Set(x); wide.CopyTo(y); If (wide.Length() != 2 || wide.Find(65) != x+1 || w32cmp(x,y) != 0) { Return 5; }
  wide.Set(Null); If (wide.Length() != 0) { Return 6; } Return 0;
}''')

    def test_math_class_functions_and_reference_outputs(self):
        self.run_cmotive('''Plugin Sys::Math;
Int32 main () {
  math : Math; If (math.sqrt(81.0) != 9.0 || math.pow(2.0,10.0) != 1024.0) { Return 1; }
  If (math.sin(0.0) != 0.0 || math.cos(0.0) != 1.0 || math.fabs(-2.5) != 2.5) { Return 2; }
  whole : Double = 0.0; If (math.modf(-3.75,&whole) != -0.75 || whole != -3.0) { Return 3; }
  exponent : Int32 = 0; If (math.frexp(12.0,&exponent) != 0.75 || exponent != 4) { Return 4; }
  If (!math.isnan(math.sqrt(-1.0)) || !math.isinf(math.exp(1000.0))) { Return 5; }
  If (math.fma(2.0,3.0,4.0) != 10.0 || math.sinf((Float)0.0) != 0.0) { Return 6; }
  If (math.pi() < 3.14159 || math.e() < 2.71828 || math.ldexp(0.5,4) != 8.0) { Return 7; }
  Return 0;
}''')

    def test_network_socket_classes(self):
        self.run_cmotive('''Plugin Sys::Net;
Int32 main () {
  server : Socket; client : Socket; accepted : Socket;
  If (server.OpenTcpIPv4() < 0 || client.OpenTcpIPv4() < 0) { Return 1; }
  If (server.BindIPv4("127.0.0.1",0) != 0 || server.Listen(4) != 0) { Return 2; }
  port : Uint16 = (Uint16)server.LocalPort(); If (port == 0) { Return 3; }
  If (client.ConnectIPv4("127.0.0.1",port) != 0) { Return 4; }
  accepted.Attach(server.Accept()); If (!accepted.IsOpen()) { Return 5; }
  data : Uchar[4] = {0,1,255,42}; buffer : Uchar[4];
  If (client.Send(data,4) != 4 || accepted.Recv(buffer,4) != 4) { Return 6; }
  i : Int = 0; While (i < 4) { If (buffer[i] != data[i]) { Return 7; } i++; }
  If (accepted.SetNonblocking(True) != 0 || accepted.Recv(buffer,4) != -1) { Return 8; }
  If (accepted.SetTimeoutMs(100) != 0 || accepted.Close() != 0 || accepted.IsOpen()) { Return 9; }
  Return 0;
}''')

    def test_lock_classes(self):
        self.run_cmotive('''Plugin Sys::Locks;
Int32 main () {
  mutex : Mutex; If (mutex.lock() != 0 || mutex.tryLock() == 0 || mutex.unlock() != 0) { Return 1; }
  recursive : RecursiveMutex; If (recursive.lock() != 0 || recursive.tryLock() != 0 || recursive.unlock() != 0 || recursive.unlock() != 0) { Return 2; }
  rw : RwLock; If (rw.readLock() != 0 || rw.unlock() != 0 || rw.writeLock() != 0 || rw.unlock() != 0) { Return 3; }
  spin : SpinLock; If (spin.lock() != 0 || spin.tryLock() == 0 || spin.unlock() != 0) { Return 4; }
  cond : ConditionVariable; If (cond.signal() != 0 || cond.broadcast() != 0) { Return 5; }
  sem : Semaphore* = New Semaphore(1); If (sem.wait() != 0 || sem.tryWait() == 0 || sem.post() != 0 || sem.tryWait() != 0) { Return 6; } Delete sem;
  Return 0;
}''')

    def test_logging_class(self):
        ran = self.run_cmotive('''Plugin Sys::Logging;
Int32 main () { logger : Logger; logger.setLevel(2); logger.debug("hidden"); logger.info("visible"); Return 0; }''')
        self.assertNotIn("hidden", ran.stderr)
        self.assertIn("[info] visible", ran.stderr)

    def test_thread_interleaving_shared_data_and_join(self):
        ran = self.run_cmotive('''Plugin Sys::Thread;
Void* Worker data : Void* () {
  values : Int* = (Int*)data; count : Int = 0; threading : Threading;
  While (count < 3) { values[0]++; Println(values[0]); threading.Yield(); count++; }
  Return Null;
}
Int32 main () {
  values : Int[1]; first : Thread; second : Thread;
  If (first.Start((Void*)Worker,values) == Null || second.Start((Void*)Worker,values) == Null) { Return 1; }
  If (first.Join() != 0 || second.Join() != 0 || values[0] != 6) { Return 2; }
  threading : Threading; If (threading.Current() == Null) { Return 3; }
  threading.SleepMs(0); threading.MicroSleep(0); threading.NanoSleep(0); Return 0;
}''')
        self.assertEqual(ran.stdout.splitlines(), ["1", "2", "3", "4", "5", "6"])

    def test_detached_thread_drains_on_normal_return(self):
        ran = self.run_cmotive('''Plugin Sys::Thread;
Void* Worker data : Void* () { threading : Threading; threading.Yield(); Println("detached completed"); Return Null; }
Int32 main () { task : Thread; task.Start((Void*)Worker,Null); If (task.Detach() != 0) { Return 1; } Return 0; }''')
        self.assertIn("detached completed", ran.stdout)

    def test_thread_lifecycle_and_callback_failures(self):
        cases = [
            ('Void* Worker data : Void* () { Return Null; } Int32 main () { t : Thread; t.Start((Void*)Worker,Null); t.Join(); t.Join(); Return 0; }', "managed task handle"),
            ('Void* Worker data : Void* () { Return Null; } Int32 main () { t : Thread; t.Start((Void*)Worker,Null); t.Detach(); t.Join(); Return 0; }', "managed task handle"),
            ('Void* Worker data : Void* () { p : Int* = Null; p[0] = 1; Return Null; } Int32 main () { t : Thread; t.Start((Void*)Worker,Null); t.Join(); Return 0; }', "managed allocation"),
            ('Void* Worker data : Void* () { p : Int* = Null; p[0] = 1; Return Null; } Int32 main () { t : Thread; t.Start((Void*)Worker,Null); t.Detach(); Return 0; }', "managed allocation"),
            ('Int32 main () { t : Thread; t.Start(Null,Null); Return 0; }', "callback"),
        ]
        for source, diagnostic in cases:
            with self.subTest(source=source):
                self.run_cmotive("Plugin Sys::Thread;\n" + source, runtime_ok=False, diagnostic=diagnostic)

    def test_locks_coordinate_managed_tasks(self):
        self.run_cmotive('''Plugin Sys::Thread;
Plugin Sys::Locks;
Class Shared { Public { mutex : Mutex; condition : ConditionVariable; sem : Semaphore; value : Int = 0; ready : Boolean = False; Block } };
Void* Producer data : Void* () {
  shared : Shared* = (Shared*)data; thread : Threading;
  shared.mutex.lock(); shared.value = 40; thread.Yield(); shared.value += 2;
  shared.ready = True; shared.condition.signal(); shared.mutex.unlock(); shared.sem.post(); Return Null;
}
Void* Consumer data : Void* () {
  shared : Shared* = (Shared*)data; shared.mutex.lock();
  While (!shared.ready) { shared.condition.wait(shared.mutex.handle); }
  If (shared.value != 42) { cmotive_sys_error_raise("mutex failed to preserve shared state"); }
  shared.mutex.unlock(); shared.sem.wait(); shared.value++; Return Null;
}
Int32 main () {
  shared : Shared; consumer : Thread; producer : Thread;
  consumer.Start((Void*)Consumer,&shared); producer.Start((Void*)Producer,&shared);
  consumer.Join(); producer.Join(); If (shared.value != 43) { Return 1; }
  empty : Semaphore; If (empty.waitFor(1) != 1) { Return 2; }
  m : Mutex; c : ConditionVariable; m.lock(); If (c.waitFor(m.handle,0) != 1) { Return 3; }
  If (m.unlock() != 0 || m.lockFor(0) != 0 || m.unlock() != 0) { Return 4; }
  Return 0;
}''')

    def test_destroy_held_managed_lock_is_rejected(self):
        self.run_cmotive('''Plugin Sys::Locks;
Int32 main () { mutex : Mutex; mutex.lock(); Return 0; }''', runtime_ok=False, diagnostic="still in use")

    def test_borrowed_snapshots_and_owned_allocation_reuse(self):
        # Keep every allocation cycle under whole-VM instrumentation. TSan on a
        # shared host can exceed the ordinary 30-second per-program allowance.
        self.run_cmotive('''Plugin Sys::String;
Int32 main () {
  parser : StringParser; parser.Parse("alpha,beta", ";", ",", '\\\\');
  snapshot : Char* = parser.At(0,1); iteration : Int = 0;
  While (iteration < 5200) {
    current : Char* = parser.At(0,1); If (strcmp(current,"beta") != 0) { Return 1; }
    message : Char* = strerror(2); If (message == Null || strlen(message) == 0) { Return 2; }
    allocation : Char* = strdup("owned"); If (strcmp(allocation,"owned") != 0) { Return 3; }
    freePtr(allocation); iteration++;
  }
  parser.Clear(); If (strcmp(snapshot,"beta") != 0) { Return 4; }
  Return 0;
}''', timeout=180)
        self.run_cmotive('''Plugin Sys::String;
Int32 main () { parser : StringParser; parser.Parse("borrowed", ";", ",", '\\\\'); freePtr(parser.At(0,0)); Return 0; }''', runtime_ok=False, diagnostic="allocation")

    def test_header_free_linked_library_consumer_and_library_rejection(self):
        library = self.directory / "Sys.exz"
        compiled = subprocess.run([str(COMPILER), str(ROOT / "stdlib/Sys.CMOT"),
                                   "--library", "--module", "Sys", "-I", str(INCLUDE),
                                   "-o", str(library)], capture_output=True, text=True, timeout=60)
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        self.assertTrue(library.is_file())
        source = (ROOT / "examples/sys-library-demo.CMOT").read_text().splitlines()
        ran = self.run_cmotive("\n".join(source[1:-1]), libraries=(library,))
        self.assertEqual(ran.stdout, "linked Sys 42\n")
        rejected = subprocess.run([str(VM), str(library)], capture_output=True, text=True, timeout=10)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("librar", rejected.stderr.lower())

    def test_exception_class_and_original_qualified_alias(self):
        ran = self.run_cmotive('''Plugin Sys::Exception;
Plugin Sys::IO;
Int32 main () {
  exception : Exception* = New Exception("example");
  If (exception.what()[0] != 'e' || exception.code != 0) { Return 1; } Delete exception;
  caught : Boolean = False;
  Try { Sys::Exception::throwCode("expected",17); }
  Catch (text : Char*) { If (text[0] == 'e' && Sys::Exception::lastCode() == 17) { caught = True; } }
  If (!caught) { Return 2; }
  Sys::IO::println("qualified alias"); Return 0;
}''')
        self.assertEqual(ran.stdout, "qualified alias\n")

    def test_includes_preserve_caller_package_and_archive_exports(self):
        source = self.directory / "Caller.CMOT"
        source.write_text('''#####CMotive
Package Caller;
base : Int = 40;
Int Before () { Return base; }
Plugin Sys::IO;
Plugin Sys::Math;
Int After () { math : Math; Return Before() + (Int)math.sqrt(4.0); }
Void Output () { Sys::IO::println("scope preserved"); }
#####CMotive-End
''')
        library = self.directory / "Caller.exz"
        compiled = subprocess.run([str(COMPILER), str(source), "--library", "--module", "Caller",
                                   "-I", str(INCLUDE), "-o", str(library)],
                                  capture_output=True, text=True, timeout=60)
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        self.assertTrue(library.is_file())
        ran = self.run_cmotive('''Package Other {
Int Before () { Return -1; }
Int After () { Return -1; }
}
Package Application;
Int32 main () {
  If (Caller::Before() != 40 || Caller::After() != 42 || Other::After() != -1) { Return 1; }
  Caller::Output(); Return 0;
}''', libraries=(library,))
        self.assertEqual(ran.stdout, "scope preserved\n")

    def test_all_sort_algorithms_against_independent_oracle(self):
        methods = ["QuickSort", "HeapSort", "MergeSort", "InsertionSort", "SelectionSort", "BubbleSort", "ShellSort", "CombSort", "GnomeSort", "RadixSort", "CountingSort"]
        rng = random.Random(0xC0A71)
        cases = [[], [1], [2,1], [0]*9, list(range(25)), list(range(25,-1,-1)), [-(1<<63), (1<<63)-1,0,-1,1], [(1<<63)-1]*7]
        cases += [[rng.randrange(-50,51) for _ in range(rng.randrange(2,41))] for _ in range(24)]
        values = [value for case in cases for value in case]
        expected = [value for case in cases for value in sorted(case)]
        lengths = [len(case) for case in cases]
        lines = ["Plugin Sys::Algorithms;", "Int32 main () { alg : Algorithms; a : Int[64];",
                 f"values : Int[{len(values)}] = {{" + ",".join(map(str, values)) + "};",
                 f"expected : Int[{len(expected)}] = {{" + ",".join(map(str, expected)) + "};",
                 f"lengths : Uint[{len(lengths)}] = {{" + ",".join(map(str, lengths)) + "};",
                 "method : Int = 0;",
                 f"While (method < {len(methods)}) {{ offset : Uint = 0; case : Int = 0;",
                 f"While (case < {len(cases)}) {{ n : Uint = lengths[case]; k : Uint = 0;",
                 "While (k < n) { a[k] = values[offset+k]; k++; }"]
        for index, method in enumerate(methods):
            lines += [f"If (method == {index}) {{ alg.{method}(a,n); }}"]
        lines += ['k = 0; While (k < n) { If (a[k] != expected[offset+k]) { Println(method); Println(case); Println(k); Return 1; } k++; }',
                  'offset += n; case++; } method++; }',
                  f'Println("{len(values)*len(methods)} sort assertions"); Return 0; }}']
        ran = self.run_cmotive("\n".join(lines))
        self.assertIn("sort assertions", ran.stdout)

    def test_search_rotation_unique_and_extreme_values(self):
        methods = ["BinarySearch", "LinearSearch", "JumpSearch", "ExponentialSearch", "InterpolationSearch"]
        values = [-(1<<63), -100, -1, 0, 1, 1, 12, 100, (1<<63)-1]
        lines = ["Plugin Sys::Algorithms;", "Int32 main () { alg : Algorithms; a : Int[9] = {" + ",".join(map(str,values)) + "};"]
        for method in methods:
            for value in values:
                lines += [f'{{ found : Int = alg.{method}(a,9,{value}); If (found < 0 || found >= 9 || a[found] != {value}) {{ Println("{method}"); Return 1; }} }}']
            lines += [f"If (alg.{method}(a,9,7) != -1 || alg.{method}(a,0,1) != -1) {{ Return 2; }}"]
        lines += ['If (!alg.IsSorted(a,9) || alg.Unique(a,9) != 8) { Return 3; }', 'b : Int[5] = {1,2,3,4,5}; alg.RotateLeft(b,5,7); If (b[0] != 3 || b[4] != 2) { Return 4; }', 'alg.Reverse(b,5); If (b[0] != 2 || b[4] != 3) { Return 5; }', 'If (alg.Min(-3,2) != -3 || alg.Max(-3,2) != 2 || alg.Compare(-1,0) >= 0) { Return 6; } Return 0; }']
        self.run_cmotive("\n".join(lines))

    def test_managed_boundary_rejections(self):
        cases = [
            ('Plugin Sys::IO; Int32 main () { f : Formatter; b : Char[2]; f.Sprintf(b,"too long"); Return 0; }', "destination buffer"),
            ('Plugin Sys::IO; Int32 main () { f : Formatter; f.Printf("%n"); Return 0; }', "typed argument"),
            ('Plugin Sys::String; Int32 main () { m : Memory; b : Char[2]; m.Set(b,0,3); Return 0; }', "buffer bounds"),
            ('Plugin Sys::String; Int32 main () { s : Char* = strdup("a"); alias : Char* = s; freePtr(s); Return alias[0]; }', "bounds"),
            ('Plugin Sys::String; Int32 main () { b : Char[2]; freePtr(b); Return 0; }', "allocation"),
            ('Plugin Sys::String; Int32 main () { s : Char* = strdup("abc"); freePtr(s+1); Return 0; }', "base managed string pointer"),
        ]
        for code, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                self.run_cmotive(code, runtime_ok=False, diagnostic=diagnostic)


if __name__ == "__main__":
    unittest.main(verbosity=2)
