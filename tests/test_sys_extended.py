#!/usr/bin/env python3
"""Exercise true extended precision values through interpreted system libraries."""
import subprocess
import unittest
import test_sys_stdlib as system_tests

ROOT = system_tests.ROOT
COMPILER = system_tests.COMPILER
INCLUDE = system_tests.INCLUDE


class ExtendedPrecision(unittest.TestCase):
    setUp = system_tests.SysExecution.setUp
    run_cmotive = system_tests.SysExecution.run_cmotive

    def test_original_extended_math_and_precise_constants(self):
        self.run_cmotive('''Plugin Sys::Math;
Int32 main () {
  math : Math; precise : MathExtended;
  If (sinl(0.0L) != 0.0L || cosl(0.0L) != 1.0L || tanl(0.0L) != 0.0L || sqrtl(81.0L) != 9.0L || powl(2.0L,10.0L) != 1024.0L) { Return 1; }
  If (math.sinl(0.0L) != 0.0L || math.cosl(0.0L) != 1.0L || math.tanl(0.0L) != 0.0L || math.sqrtl(81.0L) != 9.0L || math.powl(2.0L,10.0L) != 1024.0L) { Return 2; }
  If (precise.sqrt(81.0L) != 9.0L || precise.fma(1.25L,2.5L,0.125L) != 3.25L || precise.ldexp(1.25L,3) != 10.0L) { Return 3; }
  If (pil() == (Ldouble)(Double)pil() || el() == (Ldouble)(Double)el() || epsilonl() >= (Ldouble)0.000000000000000001) { Return 4; }
  If (precise.Parse("1.0000000000000000001") <= 1.0L || ParseLdouble("9007199254740993") != 9007199254740993.0L) { Return 5; }
  If (Sizeof(Ldouble) != 16 || !isnormall(1.0L) || !isfinitel(maxl()) || minl() <= 0.0L) { Return 6; }
  Return 0;
}''')

    def test_exact_values_arrays_fields_callbacks_and_arithmetic(self):
        self.run_cmotive('''Fptr Ldouble Transform value : Ldouble ();
Ldouble Advance value : Ldouble () { Return value + 1.0L; }
Class Cell { Public { value : Ldouble = 0.0L; Block } };
Int32 main () {
  exact : Ldouble = 9007199254740993.0L; cell : Cell; cell.value = exact;
  values : Ldouble[3] = {9007199254740992.0L,9007199254740993.0L,1.0000000000000000001L};
  allocated : Ldouble* = New Ldouble[3]; allocated[0] = values[1]; allocated[1] = values[2];
  callback : Transform = Advance;
  If (callback(cell.value) != 9007199254740994.0L || allocated[0]-values[0] != 1.0L || allocated[1] <= 1.0L) { Return 1; }
  If (exact*2.0L != 18014398509481986.0L || exact/2.0L != 4503599627370496.5L || -exact != -9007199254740993.0L) { Return 2; }
  exact += 2.0L; exact--; If (exact != 9007199254740994.0L) { Return 3; }
  selected : Ldouble = exact > 1.0L ? values[2] : 0.0L; If (selected <= 1.0L) { Return 4; }
  Delete allocated; Return 0;
}''')

    def test_default_zero_initialization_and_value_copy_independence(self):
        self.run_cmotive('''globalZero : Ldouble;
Class UninitializedCell { Public { value : Ldouble; Block } };
Ldouble ExactReturn () { value : Ldouble = 1.0000000000000000001L; Return value; }
Ldouble ChangeCopy value : Ldouble () { value += 1.0L; Return value; }
Int32 main () {
  localZero : Ldouble; cell : UninitializedCell;
  fixed : Ldouble[3] = {7.0L}; dynamic : Ldouble* = New Ldouble[3]; scalar : Ldouble* = New Ldouble();
  If (localZero != 0.0L || globalZero != 0.0L || cell.value != 0.0L || *scalar != 0.0L) { Return 1; }
  If (fixed[0] != 7.0L || fixed[1] != 0.0L || fixed[2] != 0.0L || dynamic[0] != 0.0L || dynamic[1] != 0.0L || dynamic[2] != 0.0L) { Return 2; }
  dynamic[0] = 9.0L; fixed[1] = 11.0L; *scalar = 13.0L; cell.value = 15.0L;
  If (dynamic[1] != 0.0L || dynamic[2] != 0.0L || fixed[2] != 0.0L || localZero != 0.0L || globalZero != 0.0L) { Return 3; }
  first : Ldouble = ExactReturn(); second : Ldouble = first; first += 1.0L;
  If (second != ExactReturn() || second <= 1.0L || first != 2.0L) { Return 4; }
  If (ChangeCopy(second) != first || second != ExactReturn()) { Return 5; }
  globalZero = second; cell.value = globalZero; globalZero += 2.0L;
  If (cell.value != second || second != ExactReturn()) { Return 6; }
  Delete scalar; Delete dynamic; Return 0;
}''')

    def test_ieee_comparisons_boolean_classification_and_signed_zero(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  nan : Ldouble = sqrtl(-1.0L); infinity : Ldouble = expl(20000.0L); zero : Ldouble = -0.0L;
  If (nan == nan || !(nan != nan) || nan < 0.0L || nan <= 0.0L || nan > 0.0L || nan >= 0.0L) { Return 1; }
  If (!nan || !infinity || zero || (Boolean)0.0L || !(Boolean)nan) { Return 2; }
  If (!isnanl(nan) || !isinfl(infinity) || isfinitel(infinity) || !signbitl(zero) || signbitl(0.0L)) { Return 3; }
  If (fpclassifyl(nan) != 0 || fpclassifyl(infinity) != 1 || fpclassifyl(zero) != 2 || fpclassifyl(1.0L) != 4) { Return 4; }
  If (!(infinity > maxl()) || zero != 0.0L) { Return 5; } Return 0;
}''')

    def test_integer_bounds_and_direct_float_rounding(self):
        self.run_cmotive('''Plugin Sys::MathExtended;
Int32 main () {
  maximum : Uint = 18446744073709551615; signedMaximum : Int = 9223372036854775807; signedMinimum : Int = -9223372036854775808;
  If ((Ldouble)maximum != 18446744073709551615.0L || (Uint)(Ldouble)maximum != maximum || (Int)(Ldouble)signedMaximum != signedMaximum || (Int)(Ldouble)signedMinimum != signedMinimum) { Return 1; }
  If ((Int)(-123.875L) != -123 || (Uint)(-0.75L) != 0) { Return 2; }
  halfway : Ldouble = 1.0L + 0.000000059604644775390625L + 0.0000000000000000001084202172485504434L;
  rounded : Float = (Float)halfway; If (rounded != (Float)1.00000011920928955078125 || (Float)(Double)halfway != (Float)1.0) { Return 3; }
  caught : Boolean = False; Try { wrong : Int = (Int)9223372036854775808.0L; } Catchall { caught = True; } If (!caught) { Return 4; }
  caught = False; Try { wrong : Uint = (Uint)18446744073709551616.0L; } Catchall { caught = True; } If (!caught) { Return 5; }
  caught = False; Try { wrong : Int = (Int)sqrtl(-1.0L); } Catchall { caught = True; } If (!caught) { Return 6; }
  caught = False; Try { wrong : Ldouble = 1.0L / -0.0L; } Catchall { caught = True; } If (!caught) { Return 7; }
  Return 0;
}''')

    def test_stream_and_intrinsic_print_preserve_precision(self):
        result = self.run_cmotive('''Plugin Sys::IO;
Int32 main () {
  value : Ldouble = 9007199254740993.0L;
  Println(value); cout.write(value).write("\\n"); stream : OStream;
  If (stream.WriteLdouble(value) != 16) { Return 1; } stream.write("\\n");
  Println(1.0000000000000000001L); Return 0;
}''')
        self.assertEqual(result.stdout, '9007199254740993\n9007199254740993\n9007199254740993\n1.00000000000000000011\n')

    def test_extended_generic_storage_and_ordering(self):
        self.run_cmotive('''Plugin Sys::STL;
Plugin Sys::MathExtended;
Int32 main () {
  values : Vector<Ldouble>; values.PushBack(9007199254740993.0L); values.PushBack(9007199254740992.0L); values.PushBack(1.0000000000000000001L); values.Sort();
  If (values.At(0) <= 1.0L || values.At(2)-values.At(1) != 1.0L) { Return 1; } values.StableSort();
  map : Map<Ldouble,Ldouble>; map.Put(9007199254740993.0L,1.0000000000000000001L); map.Put(9007199254740992.0L,2.0L);
  If (map.Size() != 2 || map.At(9007199254740993.0L) <= 1.0L || map.KeyAt(1)-map.KeyAt(0) != 1.0L) { Return 2; }
  tree : BinarySearchTree<Ldouble>; tree.Insert(9007199254740993.0L); tree.Insert(9007199254740992.0L); If (tree.Size() != 2 || tree.Max()-tree.Min() != 1.0L) { Return 3; }
  caught : Boolean = False; Try { map.Put(sqrtl(-1.0L),0.0L); } Catchall { caught = True; }
  If (!caught || map.Size() != 2) { Return 4; } Return 0;
}''')

    def test_header_free_extended_library_import(self):
        source = self.directory / 'Extended.CMOT'
        source.write_text('#####CMotive\nPlugin Sys::MathExtended;\nPackage Extended;\nLdouble Exact () { Return 9007199254740993.0L; }\n#####CMotive-End\n')
        library = self.directory / 'Extended.exz'
        result = subprocess.run([str(COMPILER), str(source), '--library', '--module', 'Extended',
                                 '-I', str(INCLUDE), '-o', str(library)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(library.is_file())
        self.run_cmotive('''Package Consumer;
Int32 main () { math : MathExtended; value : Ldouble = Extended::Exact();
If (value-9007199254740992.0L != 1.0L || Sys::Math::sqrtl(81.0L) != 9.0L || math.Parse("1.0000000000000000001") <= 1.0L) { Return 1; } Return 0; }''', libraries=(library,))


if __name__ == '__main__':
    unittest.main(verbosity=2)
