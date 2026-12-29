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
    def test_exact_elementary_math(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (sqrtl(4.0L) != 2.0L || fmal(2.0L, 3.0L, 1.0L) != 7.0L || ldexpl(1.0L, 3) != 8.0L) { Return 1; }
  If (fmodl(1.5L, 1.0L) != 0.5L || remainderl(1.5L, 1.0L) != -0.5L) { Return 2; }
  If (ceill(0.5L) != 1.0L || floorl(-0.5L) != -1.0L || truncl(-0.5L) != 0.0L) { Return 3; }
  If (roundl(0.5L) != 1.0L || rintl(0.5L) != 0.0L || nearbyintl(0.5L) != 0.0L) { Return 4; }
  If (!signbitl(fminl(0.0L, -0.0L)) || signbitl(fmaxl(-0.0L, 0.0L))) { Return 5; }
  If (logbl(0x1p-16445L) != -16445.0L || nextafterl(0.0L, 1.0L) != 0x1p-16445L) { Return 6; }
  If (!isnanl(sqrtl(-1.0L)) || fabsl(-1.0L) != 1.0L || copysignl(1.0L, -0.0L) != -1.0L) { Return 7; }
  Return 0;
}''')
    def test_exact_cube_root_and_restricted_transcendental_domains(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (cbrtl(27.0L) != 3.0L || cbrtl(-8.0L) != -2.0L || !signbitl(cbrtl(-0.0L))) { Return 1; }
  If (exp2l(-16445.0L) != 0x1p-16445L || exp2l(63.0L) != 0x1p63L || log2l(0x1p-16445L) != -16445.0L) { Return 2; }
  If (!isinfl(exp2l(16384.0L)) || !isnanl(log2l(-1.0L))) { Return 3; }
  If (exp2l(0.5L) != 0xb504f333f9de6484p-63L || exp2l(-0.5L) != 0xb504f333f9de6484p-64L) { Return 4; }
  If (log2l(3.0L) != 0xcae00d1cfdeb43d0p-63L || exp2l(8.0L) != 256.0L) { Return 5; }
  Return 0;
}''')
    def test_certified_exp2_fractional_and_final_range(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (exp2l(0x8000000000000001p-63L) != 0x8000000000000001p-62L) { Return 1; }
  If (exp2l(0x1p-65L) != 1.0L || exp2l(-0x1p-65L) != 1.0L) { Return 2; }
  If (exp2l(-0x807bffffffffffffp-49L) != 0x1p-16445L) { Return 3; }
  If (exp2l(-0x807c000000000001p-49L) != 0.0L) { Return 4; }
  If (exp2l(0xffffffffffffffffp-50L) != 0xffffffffffffd3a3p16320L) { Return 5; }
  Return 0;
}''')
    def test_certified_log2_near_one_subnormal_and_extreme(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (log2l(0x8000000000000001p-63L) != 0xb8aa3b295c17f0bbp-126L) { Return 1; }
  If (log2l(0xffffffffffffffffp-64L) != -0xb8aa3b295c17f0bcp-127L) { Return 2; }
  If (log2l(0x3p-16445L) != -0x8076d47fcb8c0853p-49L) { Return 3; }
  If (log2l(maxl()) != 16384.0L || log2l(1.0L) != 0.0L || signbitl(log2l(1.0L))) { Return 4; }
  Return 0;
}''')
    def test_exact_hypot_without_intermediate_overflow_or_underflow(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (hypotl(3.0L, -4.0L) != 5.0L || signbitl(hypotl(-0.0L,-0.0L))) { Return 1; }
  If (hypotl(1.0L,1.0L) != 0xb.504f333f9de6484p-3L) { Return 2; }
  If (hypotl(0x1p16383L, 0x1p-16445L) != 0x1p16383L) { Return 3; }
  If (hypotl(0x1p-16445L,0x1p-16445L) != 0x1p-16445L) { Return 4; }
  If (!isinfl(hypotl(maxl(),maxl())) || !isinfl(hypotl(sqrtl(-1.0L),exp2l(16384.0L)))) { Return 5; }
  Return 0;
}''')
    def test_certified_sine_cosine_tangent_full_range(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (sinl(1.0L) != 0xd76aa47848677021p-64L || cosl(1.0L) != 0x8a51407da8345c92p-64L) { Return 1; }
  If (sinl(maxl()) != 0xfdfd9d4b6d0e5f7cp-64L || cosl(maxl()) != -0x800bbd0061d4f543p-66L) { Return 2; }
  If (tanl(1.0L) != 0xc75922e5f71d2dc5p-63L || tanl(maxl()) != -0xfde654994ce86fdbp-61L) { Return 5; }
  If (!signbitl(sinl(-0.0L)) || cosl(-0.0L) != 1.0L || sinl(0x1p-16445L) != 0x1p-16445L) { Return 3; }
  If (!isnanl(sinl(exp2l(16384.0L))) || !isnanl(cosl(exp2l(16384.0L)))) { Return 4; }
  Return 0;
}''')
    def test_certified_portable_pow(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (powl(9.0L, 0.5L) != 3.0L || powl(81.0L, 0.25L) != 3.0L || powl(-3.0L, 3.0L) != -27.0L) { Return 1; }
  If (powl(2.0L, 0.5L) != 0xb504f333f9de6484p-63L) { Return 2; }
  If (powl(2.0L, -16445.0L) != 0x1p-16445L || powl(2.0L, -16446.0L) != 0.0L) { Return 3; }
  If (!isinfl(powl(2.0L, 16384.0L)) || !isnanl(powl(-3.0L, 0.5L))) { Return 4; }
  If (!signbitl(powl(-0.0L, 3.0L)) || powl(1.0L, sqrtl(-1.0L)) != 1.0L) { Return 5; }
  Return 0;
}''')
    def test_certified_portable_erf(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (erfl(1.0L) != 0xd7bb3d3a08445637p-64L) { Return 1; }
  If (erfl(-1.0L) != -0xd7bb3d3a08445637p-64L || !signbitl(erfl(-0.0L))) { Return 2; }
  If (erfl(7.0L) != 1.0L || erfl(-7.0L) != -1.0L) { Return 3; }
  If (erfl(0x1p-16445L) != 0x1p-16445L) { Return 4; }
  If (erfl(exp2l(16384.0L)) != 1.0L || !isnanl(erfl(sqrtl(-1.0L)))) { Return 5; }
  Return 0;
}''')
    def test_certified_portable_erfc(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  If (erfcl(1.0L) != 0xa1130b17deeea726p-66L) { Return 1; }
  If (erfcl(8.0L) != 0xe3a7e2090befdbb6p-160L) { Return 2; }
  If (erfcl(-7.0L) != 2.0L || erfcl(-0.0L) != 1.0L) { Return 3; }
  If (erfcl(128.0L) != 0.0L || erfcl(0x1p-16445L) != 1.0L) { Return 4; }
  If (erfcl(exp2l(16384.0L)) != 0.0L || !isnanl(erfcl(sqrtl(-1.0L)))) { Return 5; }
  Return 0;
}''')
    def test_explicit_unsupported_services_and_recovery(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  caught : Boolean = False; Try { value : Ldouble = tgammal(1.0L); } Catchall { caught = True; }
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
