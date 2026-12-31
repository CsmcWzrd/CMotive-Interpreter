"""Exact marker checks and checked-in source/installed script contract."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'windows/runtime'
EXPECTED = ('Full-width integer and XOR check passed.', 'Interpreted SHA-256 check passed.')

class RuntimeInitializer(unittest.TestCase):
    def test_shared_initializer_preserves_both_exact_gates(self):
        script = (TEMPLATES / 'initialize-runtime.bat').read_bytes()
        self.assertNotIn(b'findstr /l /x', script.lower())
        self.assertEqual(script.count(b'call :assert-smoke-output'), 2)
        for phrase in EXPECTED:
            self.assertIn(phrase.encode(), script)
        self.assertIn(b'[System.IO.File]::ReadAllLines', script)
        self.assertIn(b'[System.StringComparison]::Ordinal', script)
        self.assertIn(b'>> "%LOG%" 2>&1', script)
        self.assertIn(b':failed\r\n', script)
        self.assertIn(b'if exist "runtime-initialized.txt" del "runtime-initialized.txt"', script)

    def test_install_and_native_driver_use_same_source_scripts(self):
        cmake = (ROOT/'CMakeLists.txt').read_text()
        driver = (ROOT/'tools/windows_vs2022.py').read_text()
        for name in ('initialize-runtime.bat','run-sample.bat','test-numbered-examples.bat'):
            self.assertIn('windows/runtime/'+name, cmake)
            self.assertIn(name, driver)
        self.assertIn('install(TARGETS build-tool-images RUNTIME DESTINATION bin)', cmake)
        self.assertIn('run(system_cmd, ["/d", "/c", "initialize-runtime.bat"], cwd=stage)',driver)
        self.assertIn('runtime-initialized.txt',driver)
        self.assertIn('add_test(NAME socket_host COMMAND test_socket_host)',cmake)

    @unittest.skipUnless(os.name == 'nt', 'Windows cmd and PowerShell required for real batch execution')
    def test_native_batch_exact_line_and_line_endings(self):
        original = (TEMPLATES / 'initialize-runtime.bat').read_bytes()
        helper = original.split(b'\r\n:assert-smoke-output\r\n')[1]
        syscmd = Path(os.environ['SystemRoot'])/'System32/cmd.exe'
        with tempfile.TemporaryDirectory(prefix='cmotive initializer ') as tmp:
            p = Path(tmp)
            batch = p/'check.bat'
            batch.write_bytes(b'@echo off\r\nsetlocal EnableExtensions DisableDelayedExpansion\r\n'
                b'set "LOG=check.log"\r\ncall :assert-smoke-output "captured output.txt" "'+
                EXPECTED[0].encode()+b'"\r\nexit /b %ERRORLEVEL%\r\n:assert-smoke-output\r\n'+helper)
            output = p/'captured output.txt'
            line = EXPECTED[0].encode()
            cases = [(line+b'\n',0),(line+b'\r\n',0),(line,0),
                     (b'prefix\n'+line+b'\nother\n',0),(b'\xef\xbb\xbf'+line+b'\r\n',0),
                     (line.lower()+b'\r\n',1),(line+b' trailing\n',1),
                     (b'prefix '+line+b'\n',1),(b'',1)]
            for content, rc in cases:
                with self.subTest(content=content):
                    output.write_bytes(content)
                    completed=subprocess.run([str(syscmd),'/d','/c','check.bat'],cwd=p,
                                             capture_output=True,timeout=30)
                    self.assertEqual(completed.returncode,rc,(p/'check.log').read_bytes())
            output.unlink()
            self.assertEqual(subprocess.run([str(syscmd),'/d','/c','check.bat'],cwd=p,
                                             capture_output=True,timeout=30).returncode,1)
if __name__=='__main__':unittest.main()
