#!/usr/bin/env python3
"""Native compiler/VM integration with independent arithmetic oracles."""
from pathlib import Path
import json
import os
import random
import tempfile
import unittest
from evidence_helpers import EvidenceRun, run_command
from native_tools import command_path, verify_native_binary

ROOT = Path(__file__).resolve().parents[1]
BCC = command_path('compiler', 'CMotiveBCC')
VM = command_path('vm', 'CMotive')


def envelope(body):
    return '#####CMotive\n' + body + '\n#####CMotive-End\n'


class NativeIntegration(unittest.TestCase):
    arithmetic_cases = 0

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='cmotive-integration-')
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def command(self, *args, expected=0):
        result = run_command([str(a) for a in args], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def compile(self, body, name='main.CMOT', extra=()):
        src = self.dir / name
        src.write_text(envelope(body))
        output = src.with_suffix('.exz')
        self.command(BCC, src, '-o', output, *extra)
        return output

    def test_native_tools(self):
        for tool in [BCC, VM]:
            verify_native_binary(tool)
            result = self.command(tool, '--version')
            self.assertIn('Parrot 8.2', result.stdout)

    def test_parameters_recursion_and_loop(self):
        app = self.compile('''
I32 Fact n : I32 () { If (n <= 1) { Return 1; } Return n * Fact(n-1); }
I32 Add a : I32 b : I32 () { Return a+b; }
I32 main () {
    sum : I32 = 0; i : I32 = 0;
    While (i < 10) { sum += i; i++; }
    If (sum != 45 || Fact(6) != 720 || Add(20,22) != 42) { Return 1; }
    Return 0;
}''')
        self.command(VM, app)

    def test_short_circuit_and_ternary(self):
        app = self.compile('''
I32 main () {
    x : I32 = 0;
    If (False && (1 / x)) { Return 1; }
    If (!(True || (1 / x))) { Return 2; }
    y : I32 = True ? 42 : (1 / x);
    Return y == 42 ? 0 : 3;
}''')
        self.command(VM, app)

    def test_class_fields_arrays_references(self):
        app = self.compile('''
Class Counter { Public {
    count : I32 = 1; Block
    I32 Add n : I32 () { This.count += n; Return This.count; }
} };
Void Store p : I64* value : I64 () { *p = value; }
I32 main () {
    c : Counter;
    a : I64[4] = {10,20,30,40};
    value : I64 = 0; Store(&value, 77);
    Store(&a[2], 99);
    If (c.Add(41) != 42 || value != 77 || a[2] != 99) { Return 1; }
    Return 0;
}''')
        self.command(VM, app)

    def test_linked_function_and_library_rejection(self):
        lib = self.compile('I32 Sum a : I32 b : I32 () { Return a+b; }', 'math.HMTV', ('--library',))
        app = self.compile('I32 main () { Return Sum(20,22); }', extra=('--link', lib))
        self.command(VM, app, expected=42)
        denied = self.command(VM, lib, expected=1)
        self.assertIn('WARNING', denied.stderr)
        detail = json.loads(self.command(VM, '--inspect', app).stdout)
        self.assertEqual(len(detail['entries']), 2)
        self.assertEqual(sum(e['name'].endswith('.EXZCMOT') for e in detail['entries']), 1)

    def test_linked_class_interface(self):
        lib = self.compile('''Package Numbers;
Class Accumulator { Public {
 value : I64 = 7; Block
 I64 Add x : I64 () { This.value += x; Return This.value; }
} };''', 'object.HMOT', ('--library',))
        app = self.compile('I32 main () { a : Accumulator; Return a.Add(35) == 42 ? 0 : 1; }',
                           extra=('--link', lib))
        self.command(VM, app)

    def test_repeated_build_identical(self):
        src = self.dir / 'deterministic.CMOT'
        src.write_text(envelope('I32 main () { Return 0; }'))
        one, two = self.dir / 'one.exz', self.dir / 'two.exz'
        self.command(BCC, src, '-o', one)
        self.command(BCC, src, '-o', two)
        self.assertEqual(one.read_bytes(), two.read_bytes())

    def test_for_break_continue_and_do(self):
        app = self.compile('''I32 main () {
 x : I32 = 0;
 For (i : I32 = 0; i < 20; i++) {
   If (i == 3) { Continue; }
   If (i == 10) { Break; }
   x += i;
 }
 Do { x++; } While (x < 43);
 Return x == 43 ? 0 : 1;
}''')
        self.command(VM, app)

    def test_print_utf8(self):
        app = self.compile('I32 main () { Println("CMotive: नमस्ते é 😀"); Return 0; }')
        self.assertEqual(self.command(VM, app).stdout, 'CMotive: नमस्ते é 😀\n')

    def test_bounds_and_divide_errors(self):
        for body in ['x : I32 = 0; Return 1/x;', 'a : I32[2]; Return a[2];']:
            app = self.compile('I32 main () { ' + body + ' }')
            result = self.command(VM, app, expected=1)
            self.assertTrue(result.stderr.strip())

    def test_independent_integer_oracles(self):
        rng = random.Random(432899)
        cases = []
        ops = ['+', '-', '*', '/', '%', '&', '|', '^', '<', '<=', '>', '>=', '==', '!=', '<<', '>>']
        for index in range(1024):
            a, b = rng.randrange(-20000, 20001), rng.randrange(-20000, 20001)
            op = ops[index % len(ops)]
            if op in ['/', '%'] and b == 0:
                b = 1
            if op in ['<<', '>>']:
                a, b = rng.randrange(0, 16384), rng.randrange(0, 12)
            if op == '/':
                expected = (abs(a)//abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
            elif op == '%':
                q = (abs(a)//abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
                expected = a-q*b
            else:
                expected = int(eval(f'{a} {op} {b}', {'__builtins__': {}}, {}))
            cases.append((a, op, b, expected))
        for batch in range(0, len(cases), 64):
            checks = []
            for i, (a, op, b, expected) in enumerate(cases[batch:batch+64]):
                checks.append(f'If (({a} {op} {b}) != ({expected})) {{ Return {i+1}; }}')
            app = self.compile('I32 main () {\n'+'\n'.join(checks)+'\nReturn 0; }', f'oracle_{batch}.CMOT')
            self.command(VM, app)
        type(self).arithmetic_cases = len(cases)


if __name__ == '__main__':
    report = {'suite': 'native-integration', 'test_groups': 0,
              'independent_arithmetic_cases': 0, 'failures': 0, 'errors': 0,
              'status': 'RUNNING'}
    with EvidenceRun(ROOT/'evidence/integration-report.json', report, script=__file__):
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(NativeIntegration)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        report.update(test_groups=result.testsRun,
                      independent_arithmetic_cases=NativeIntegration.arithmetic_cases,
                      failures=len(result.failures), errors=len(result.errors),
                      failure_details=[{'test': str(case), 'error': message} for case, message in result.failures],
                      error_details=[{'test': str(case), 'error': message} for case, message in result.errors],
                      status='PASS' if result.wasSuccessful() else 'FAIL')
    raise SystemExit(report['status'] != 'PASS')
