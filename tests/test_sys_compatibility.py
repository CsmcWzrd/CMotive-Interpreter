#!/usr/bin/env python3
"""Execute original package-level compatibility APIs through managed EXZ libraries.

The four historical conformance bodies are read unchanged from the vendored
frontend ZIP. Only the mandatory interpreter source envelope is added.
"""
import subprocess
import unittest
import zipfile
import test_sys_stdlib as system_tests

ROOT = system_tests.ROOT
COMPILER = system_tests.COMPILER
INCLUDE = system_tests.INCLUDE
VENDOR = ROOT / 'vendor/cmotive-frontend-0.3.0-source.zip'


class OriginalFunctionalApi(unittest.TestCase):
    setUp = system_tests.SysExecution.setUp
    run_cmotive = system_tests.SysExecution.run_cmotive

    def run_original(self, name):
        with zipfile.ZipFile(VENDOR) as archive:
            body = archive.read('cmotive-0.3.0-selfhost/tests/conformance/' + name).decode('utf-8')
        return self.run_cmotive(body)

    def test_original_algorithms(self):
        self.run_original('cmotive_algorithms.CMOT')

    def test_original_network(self):
        self.run_original('cmotive_net_native_sockets.CMOT')

    def test_original_stl_handles(self):
        self.run_original('cmotive_stl_containers.CMOT')

    def test_original_thread(self):
        self.run_original('cmotive_thread_native.CMOT')

    def test_original_target_and_global_stream_output(self):
        cases = [
            ('cmotive_target_hit_direct.CMOT', '3\n'),
            ('cmotive_target_hit_object.CMOT', '7\n11\n'),
            ('cmotive_target_hit_sender.CMOT', '8\n'),
            ('cmotive_global_anywhere.CMOT', '18\n'),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(self.run_original(source).stdout, expected)

    def test_handle_return_values_nulls_and_key_ownership(self):
        self.run_cmotive('''Plugin Sys::STL;
Int32 main () {
  If (Sys::STL::VectorPushI64(Null,7) != -1 || Sys::STL::VectorGetI64(Null,0) != 0) { Return 1; }
  Sys::STL::VectorSortI64(Null); Sys::STL::VectorDestroy(Null); Sys::STL::DictDestroy(Null); Sys::STL::BinarySearchTreeDestroy(Null);
  vector : Void* = Sys::STL::VectorCreate();
  If (Sys::STL::VectorPushI64(vector,-9223372036854775808) != 0 || Sys::STL::VectorPushI64(vector,9223372036854775807) != 0 || Sys::STL::VectorPushI64(vector,0) != 0) { Return 2; }
  Sys::STL::VectorSortI64(vector);
  If (Sys::STL::VectorGetI64(vector,0) != -9223372036854775808 || Sys::STL::VectorGetI64(vector,2) != 9223372036854775807 || Sys::STL::VectorGetI64(vector,99) != 0) { Return 3; }
  dictionary : Void* = Sys::STL::DictCreate(); key : Char[8] = "answer";
  If (Sys::STL::DictPutI64(Null,key,1) != -1 || Sys::STL::DictPutI64(dictionary,Null,1) != -1 || Sys::STL::DictGetI64(Null,key,17) != 17 || Sys::STL::DictGetI64(dictionary,Null,19) != 19) { Return 4; }
  If (Sys::STL::DictPutI64(dictionary,key,7) != 0) { Return 5; } key[0] = 'x';
  If (Sys::STL::DictGetI64(dictionary,"answer",0) != 7 || Sys::STL::DictGetI64(dictionary,key,11) != 11) { Return 6; }
  Sys::STL::DictPutI64(dictionary,"answer",42); If (Sys::STL::DictGetI64(dictionary,"answer",0) != 42) { Return 7; }
  tree : Void* = Sys::STL::BinarySearchTreeCreate();
  If (Sys::STL::BinarySearchTreeInsertI64(Null,7) != -1 || Sys::STL::BinarySearchTreeContainsI64(Null,7) != 0) { Return 8; }
  If (Sys::STL::BinarySearchTreeInsertI64(tree,7) != 0 || Sys::STL::BinarySearchTreeInsertI64(tree,7) != 1 || Sys::STL::BinarySearchTreeContainsI64(tree,7) != 1 || Sys::STL::BinarySearchTreeContainsI64(tree,3) != 0) { Return 9; }
  Sys::STL::VectorDestroy(vector); Sys::STL::DictDestroy(dictionary); Sys::STL::BinarySearchTreeDestroy(tree); Return 0;
}''')

    def test_handle_kind_and_lifetime_rejections(self):
        bodies = [
            'value : Void* = Sys::STL::VectorCreate(); Sys::STL::DictPutI64(value,"wrong kind",1);',
            'value : Void* = Sys::STL::VectorCreate(); Sys::STL::VectorDestroy(value); Sys::STL::VectorPushI64(value,1);',
            'value : Void* = Sys::STL::DictCreate(); Sys::STL::DictDestroy(value); Sys::STL::DictDestroy(value);',
        ]
        for body in bodies:
            with self.subTest(body=body):
                result = self.run_cmotive('Plugin Sys::STL;\nInt32 main () {' + body + ' Return 0; }', runtime_ok=False)
                self.assertTrue(result.stderr.strip(), 'managed handle misuse must produce a diagnostic')

    def test_original_stdio_logging_and_thread_aliases(self):
        result = self.run_cmotive('''Plugin Sys::Stdio;
Plugin Sys::Logging;
Plugin Sys::Thread;
Plugin Sys::Algorithms;
Int32 main () {
  buffer : Char[16]; If (Sys::Stdio::sprintf(buffer,"100%%") != 4) { Return 1; }
  Sys::Stdio::print(buffer); Sys::Stdio::printf(" ready"); Sys::Stdio::println("");
  Sys::Logging::set_level(0); Sys::Logging::SetLevel(0);
  Sys::Logging::Trace("trace"); Sys::Logging::Debug("debug"); Sys::Logging::Info("info");
  Sys::Logging::Warn("warn"); Sys::Logging::Error("error"); Sys::Logging::Fatal("fatal");
  If (Sys::Thread::Current() == Null || Sys::Thread::Yield() != 0) { Return 2; }
  Sys::Thread::SleepMs(0); Sys::Thread::MicroSleep(0); Sys::Thread::NanoSleep(0);
  If (Sys::Algorithms::MinI64(-9223372036854775808,9223372036854775807) != -9223372036854775808 || Sys::Algorithms::MaxI64(-9223372036854775808,9223372036854775807) != 9223372036854775807 || Sys::Algorithms::CompareI32(-2147483648,2147483647) != -1) { Return 3; }
  Return 0;
}''')
        self.assertEqual(result.stdout, '100% ready\n')
        for name in ('trace', 'debug', 'info', 'warn', 'error', 'fatal'):
            self.assertIn(name, result.stderr.lower())

    def test_header_free_functional_exports(self):
        libraries = []
        for module in ('Sys', 'SysSTL'):
            output = self.directory / (module + '.exz')
            result = subprocess.run([str(COMPILER), str(ROOT / 'stdlib' / (module + '.CMOT')),
                                     '--library', '--module', module, '-I', str(INCLUDE), '-o', str(output)],
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(output.is_file())
            libraries.append(output)
        result = self.run_cmotive('''Package Consumer;
Int32 main () {
  vector : Void* = Sys::STL::VectorCreate(); Sys::STL::VectorPushI64(vector,42); Sys::STL::VectorSortI64(vector);
  value : Int = Sys::STL::VectorGetI64(vector,0); Sys::STL::VectorDestroy(vector);
  dictionary : Void* = Sys::STL::DictCreate(); Sys::STL::DictPutI64(dictionary,"answer",value);
  If (Sys::STL::DictGetI64(dictionary,"answer",0) != 42) { Return 1; } Sys::STL::DictDestroy(dictionary);
  tree : Void* = Sys::STL::BinarySearchTreeCreate(); Sys::STL::BinarySearchTreeInsertI64(tree,value);
  If (Sys::STL::BinarySearchTreeContainsI64(tree,42) != 1) { Return 2; } Sys::STL::BinarySearchTreeDestroy(tree);
  If (Sys::Thread::Current() == Null || Sys::Algorithms::MaxI64(1,value) != 42) { Return 3; }
  Sys::Stdio::println("functional imports 42"); Return 0;
}''', libraries=libraries)
        self.assertEqual(result.stdout, 'functional imports 42\n')


if __name__ == '__main__':
    unittest.main(verbosity=2)
