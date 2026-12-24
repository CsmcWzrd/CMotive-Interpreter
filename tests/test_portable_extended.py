#!/usr/bin/env python3
"""Opt-in portable binary80 VM test; pass candidate compiler/VM through environment."""
import os, subprocess, unittest
import test_sys_stdlib as system_tests

@unittest.skipUnless(os.environ.get("CMOTIVE_TEST_EXPERIMENTAL_PORTABLE_LDOUBLE")=="1", "explicit portable mode test only")
class PortableExtended(unittest.TestCase):
    setUp=system_tests.SysExecution.setUp
    run_cmotive=system_tests.SysExecution.run_cmotive
    def test_exact_literals_arithmetic_storage_conversions(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Class Cell { Public { value : Ldouble; Block } };
Fptr Ldouble Transform value : Ldouble ();
Ldouble Advance value : Ldouble () { Return value + 1.0L; }
Int32 main () {
  exact : Ldouble = 9007199254740993.0L; cell : Cell; cell.value = exact;
  storage : Ldouble[3] = {exact, 0x1p-16445L, 0x1p16383L};
  callback : Transform = Advance;
  If (callback(cell.value) != 9007199254740994.0L || (Int)storage[0] != 9007199254740993) { Return 1; }
  If (!isfinitel(storage[2]) || storage[2] <= 1e4000L || fpclassifyl(storage[1]) != 3) { Return 2; }
  If (exact*2.0L != 18014398509481986.0L || exact/2.0L != 4503599627370496.5L || -exact != -9007199254740993.0L) { Return 3; }
  If (1.0000000000000000001L <= 1.0L || pil() == (Ldouble)(Double)pil() || el() == (Ldouble)(Double)el()) { Return 4; }
  If (maxl() <= storage[2] || minl() <= storage[1] || epsilonl() != 0x1p-63L) { Return 5; }
  If (signbitl(-0.0L) != True || (Boolean)(-0.0L)) { Return 6; }
  Return 0;
}''')
    def test_explicit_unsupported_services_and_recovery(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  caught : Boolean = False; Try { value : Ldouble = sinl(1.0L); } Catchall { caught = True; }
  If (!caught) { Return 1; }
  caught = False; Try { value : Ldouble = 1.0L / -0.0L; } Catchall { caught = True; }
  If (!caught || (Int)(9007199254740993.0L + 1.0L) != 9007199254740994) { Return 2; }
  Return 0;
}''')
    def test_compiler_rejects_out_of_binary80_range(self):
        for literal in ("0x1p16384L", "0x1p-16447L", "1e9000L"):
            with self.subTest(literal=literal):
                path=self.directory/"bad.CMOT"; out=self.directory/"bad.exz"
                path.write_text("#####CMotive\nInt32 main () { x : Ldouble = "+literal+"; Return 0; }\n#####CMotive-End\n")
                result=subprocess.run([str(system_tests.COMPILER),str(path),"-I",str(system_tests.INCLUDE),"-o",str(out)],capture_output=True,text=True)
                self.assertNotEqual(result.returncode,0)
                self.assertIn("invalid Ldouble literal",result.stdout+result.stderr)
                self.assertFalse(out.exists())
if __name__=="__main__":unittest.main(verbosity=2)
