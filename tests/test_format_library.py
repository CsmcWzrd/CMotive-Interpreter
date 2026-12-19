#!/usr/bin/env python3
"""Execute the ordinary Sys::IO typed formatting API through EXZ and Parrot.

Expected bytes, counts, failure behavior and class-copy behavior are specified
independently of the native renderer. A header-free consumer exercises the
actual exported library metadata, including ordinary overloaded Fptr binding.
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

from native_tools import command_path


ROOT = Path(__file__).resolve().parents[1]
COMPILER = command_path("compiler")
VM = command_path("vm")
INCLUDE = ROOT / "stdlib/include"


class FormatLibrary(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-format-library-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.sequence = 0

    def build(self, body, *, library=False, links=(), include=True):
        self.sequence += 1
        source = self.directory / f"program-{self.sequence}.CMOT"
        output = source.with_suffix(".exz")
        source.write_text("#####CMotive\n" + body + "\n#####CMotive-End\n", encoding="utf-8")
        command = [str(COMPILER), str(source), "-o", str(output)]
        if include:
            command += ["-I", str(INCLUDE)]
        if library:
            command += ["--library"]
        for linked in links:
            command += ["--link", str(linked)]
        compiled = subprocess.run(command, capture_output=True, text=True, timeout=90)
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        self.assertTrue(output.is_file(), "successful compiler did not publish its archive")
        return output

    def run_source(self, body, *, expected=b"", code=0, error=None, links=(), include=True):
        output = self.build(body, links=links, include=include)
        ran = subprocess.run([str(VM), str(output)], capture_output=True, timeout=60)
        self.assertEqual(ran.returncode, code, (ran.stdout + ran.stderr).decode("utf-8", "replace"))
        self.assertEqual(ran.stdout, expected)
        if error:
            self.assertIn(error.encode(), ran.stderr)
        return ran

    def test_empty_collection_literals_and_escaped_percent(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; formatter : Formatter;
  If (!values.Empty() || values.Count() != 0 || values.Capacity() != 32) { Return 1; }
  If (formatter.Printf("100%% ready\\n", &values) != 11) { Return 2; }
  buffer : Char[8]; If (formatter.Sprintf(buffer, "%%", &values) != 1) { Return 3; }
  If (buffer[0] != '%' || buffer[1] != 0) { Return 4; }
  If (formatter.Printf("", &values) != 0) { Return 5; }
  Return 0;
}''', expected=b"100% ready\n")

    def test_mixed_scalar_string_values_and_exact_extended_integer(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; formatter : Formatter;
  If (values.Add((Int)-42) != &values) { Return 1; }
  values.Add((Uint)18446744073709551615).Add(1.25).Add(9007199254740993.0L).Add("done");
  If (values.Count() != 5 || values.Empty()) { Return 2; }
  formatter.Printf("%d|%u|%.2f|%.21Lg|%s\\n", &values); Return 0;
}''', expected=b"-42|18446744073709551615|1.25|9007199254740993|done\n")

    def test_small_integer_and_float_overload_resolution(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments;
  values.Add((I8)-3).Add((I16)-4).Add((I32)-5);
  values.Add((U8)6).Add((U16)7).Add((U32)8).Add((Float)1.25);
  Sys::IO::Printf("%d %d %d %u %u %u %.2f\\n", &values); Return 0;
}''', expected=b"-3 -4 -5 6 7 8 1.25\n")

    def test_dynamic_width_precision_and_checked_character(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments;
  values.Add((Int)8).Add((Int)3).Add(1.25).Add((Int)65);
  Printf("[%*.*f] %c\\n", &values); Return 0;
}''', expected=b"[   1.250] A\n")

    def test_numbered_collection_fields_reorder_and_reuse_values(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; formatter : Formatter;
  values.Add((Int)8).Add((Int)2).Add(1.25);
  If (formatter.Printf("[%3$*1$.*2$f]|%3$.*2$f\\n",&values) != 16) { Return 1; }
  text : FormatArguments; text.Add((Int)7).Add("ready");
  buffer : Char[32];
  If (formatter.Sprintf(buffer,"%2$s:%1$d:%1$d",&text) != 9) { Return 2; }
  Println(buffer); Return 0;
}''', expected=b"[    1.25]|1.25\nready:7:7\n")

    def test_numbered_expect_validation_preserves_stream_state(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; values.Add((Int)7).Add("ready");
  stream : OStream; stream.ExpectValues("%2$s/%1$d|"); stream.write(&values);
  caught : Int32 = 0;
  Try { stream.ExpectValues("%2$s"); } Catchall { caught = 1; }
  If (caught != 1) { Return 1; }
  stream.write(&values);
  Try { stream.ExpectValues("%1$d %d"); } Catchall { caught = 2; }
  If (caught != 2) { Return 2; }
  stream.write(&values);
  Try { stream.ExpectValues("%1$*1$f"); } Catchall { caught = 3; }
  If (caught != 3) { Return 3; }
  stream.write(&values);
  Try { stream.ExpectValues("%1$d/%1$s"); } Catchall { caught = 4; }
  If (caught != 4) { Return 4; }
  stream.write(&values); Return 0;
}''', expected=b"ready/7|ready/7|ready/7|ready/7|ready/7|")

    def test_embedded_nul_character_has_exact_byte_count(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; values.Add((Int)0);
  If (Printf("a%cb", &values) != 3) { Return 1; }
  buffer : Char[8];
  If (Sprintf(buffer,"x%cy",&values) != 3 || buffer[0] != 'x' || buffer[1] != 0 || buffer[2] != 'y' || buffer[3] != 0) { Return 2; }
  Return 0;
}''', expected=b"a\x00b")

    def test_all_free_and_class_overloads_are_ordinary_functions(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; formatter : Formatter; values.Add((Int)7);
  If (Printf("%d",&values) != 1 || Sys::IO::printf("%d",&values) != 1 || formatter.Printf("%d",&values) != 1) { Return 1; }
  a : Char[8]; b : Char[8]; c : Char[8];
  If (Sprintf(a,"%d",&values) != 1 || Sys::IO::sprintf(b,"%d",&values) != 1 || formatter.Sprintf(c,"%d",&values) != 1) { Return 2; }
  If (a[0] != '7' || b[0] != '7' || c[0] != '7') { Return 3; }
  Return 0;
}''', expected=b"777")

    def test_stream_collection_state_and_stateless_write_format(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; values.Add((Int)7).Add("x");
  first : OStream; second : OStream;
  first.ExpectValues("A%d:%s"); second.expectValues("B%s");
  text : FormatArguments; text.Add("z");
  first.write(&values); second.write(&text);
  If (first.WriteFormat("C%d:%s",&values) != 4) { Return 1; }
  first.writeFormat("D%d:%s",&values).write(&values);
  second.write(&text); Return 0;
}''', expected=b"A7:xBzC7:xD7:xA7:xBz")

    def test_stdio_qualified_forwarding_overloads(self):
        self.run_source('''Plugin Sys::Stdio;
Int32 main () {
  values : Sys::IO::FormatArguments; values.Add((Int)42).Add("stdio");
  If (Sys::Stdio::printf("%d:%s|",&values) != 9) { Return 1; }
  buffer : Char[32];
  If (Sys::Stdio::sprintf(buffer,"%d:%s",&values) != 8) { Return 2; }
  Sys::Stdio::print(buffer); Return 0;
}''', expected=b"42:stdio|42:stdio")

    def test_failed_expect_values_preserves_previous_stream_format(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  stream : OStream; stream.ExpectValues("[%d]");
  caught : Boolean = False;
  Try { stream.ExpectValues("bad%n"); } Catchall { caught = True; }
  If (!caught) { Return 1; }
  values : FormatArguments; values.Add((Int)9); stream.write(&values); Return 0;
}''', expected=b"[9]")

    def test_copy_initialization_and_assignment_have_independent_records(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  original : FormatArguments; original.Add((Int)1).Add("one");
  copied : FormatArguments = original; assigned : FormatArguments; assigned = original;
  original.Clear(); original.Add((Int)2).Add("two");
  Printf("%d:%s|",&copied); Printf("%d:%s|",&assigned); Printf("%d:%s",&original);
  copied.Clear(); If (assigned.Count() != 2 || original.Count() != 2) { Return 1; }
  Return 0;
}''', expected=b"1:one|1:one|2:two")

    def test_const_collection_uses_read_only_overloads(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  original : FormatArguments; original.Add((Int)42);
  copied : Const FormatArguments = original;
  formatter : Formatter; formatter.Printf("%d\\n",&copied); Return 0;
}''', expected=b"42\n")

    def test_clear_drops_values_and_can_reuse_with_other_types(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; values.Add("old").Add(3.25).Add((Int)7);
  values.Clear(); If (!values.Empty() || values.Count() != 0) { Return 1; }
  values.Add((Uint)255).Add(1.5L); Printf("%#x %.1Lf",&values);
  values.Clear(); values.Clear(); If (!values.Empty()) { Return 2; }
  Return 0;
}''', expected=b"0xff 1.5")

    def test_all_32_values_render_and_overflow_preserves_collection(self):
        format_text = ",".join(["%d"] * 32)
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  values : FormatArguments; index : Int = 0;
  While (index < 32) { values.Add(index); index++; }
  caught : Boolean = False; Try { values.Add((Int)99); } Catchall { caught = True; }
  If (!caught || values.Count() != 32) { Return 1; }
  Printf("''' + format_text + '''",&values); Return 0;
}''', expected=",".join(str(n) for n in range(32)).encode())

    def test_borrowed_string_mutations_are_visible_at_render(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  text : Char[8] = "alpha"; values : FormatArguments; values.Add(text);
  text[0] = 'A'; Printf("%s",&values); Return 0;
}''', expected=b"Alpha")

    def test_deleted_borrowed_string_rejected_before_output(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  text : Char* = New Char[4]; text[0] = 'x'; text[1] = 0;
  values : FormatArguments; values.Add((Int)1).Add(text); Delete text;
  Printf("prefix%d:%s",&values); Return 0;
}''', code=1, error="use after Delete")

    def test_expired_field_owner_rejected_before_output(self):
        self.run_source('''Plugin Sys::IO;
Class Text { Public { buffer : Char[4] = "x"; } };
Int32 main () {
  values : FormatArguments;
  { owner : Text; values.Add(owner.buffer); }
  Printf("prefix%s",&values); Return 0;
}''', code=1, error="use after Delete")

    def test_clear_can_discard_an_expired_borrow(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  text : Char* = New Char[4]; text[0] = 'x'; text[1] = 0;
  values : FormatArguments; values.Add(text); Delete text;
  values.Clear(); values.Add("live"); Printf("%s",&values); Return 0;
}''', expected=b"live")

    def test_destination_aliases_captured_string(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  buffer : Char[16] = "old"; values : FormatArguments; values.Add(buffer).Add((Int)7);
  If (Sprintf(buffer,"%s:%d",&values) != 5) { Return 1; }
  Print(buffer); Return 0;
}''', expected=b"old:7")

    def test_destination_aliases_format(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  buffer : Char[16] = "%s:%d"; values : FormatArguments; values.Add("ok").Add((Int)7);
  If (Sprintf(buffer,buffer,&values) != 4) { Return 1; }
  Print(buffer); Return 0;
}''', expected=b"ok:7")

    def test_capacity_failure_preserves_every_destination_byte(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  buffer : Char[8] = "keep"; before : Char[8] = "keep";
  buffer[7] = 'z'; before[7] = 'z'; values : FormatArguments; values.Add("12345678");
  caught : Boolean = False; Try { Sprintf(buffer,"%s",&values); } Catchall { caught = True; }
  If (!caught || cmotive_sys_memory_compare(buffer,before,8) != 0) { Return 1; }
  Return 0;
}''')

    def test_late_type_failure_preserves_destination_and_emits_nothing(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  buffer : Char[16] = "keep"; before : Char[16] = "keep";
  values : FormatArguments; values.Add((Int)1).Add((Uint)2);
  caught : Boolean = False; Try { Sprintf(buffer,"first%d:last%d",&values); } Catchall { caught = True; }
  If (!caught || cmotive_sys_memory_compare(buffer,before,16) != 0) { Return 1; }
  Try { Printf("first%d:last%d",&values); } Catchall { Return 0; }
  Return 2;
}''')

    def test_exact_count_required_for_collection_output(self):
        cases = (
            ('values.Add((Int)1);', '"%d:%d"'),
            ('values.Add((Int)1).Add((Int)2);', '"%d"'),
            ('values.Add((Int)1);', '"literal%%"'),
            ('values.Add((Int)1);', '""'),
            ('', '"%d"'),
        )
        for setup, fmt in cases:
            with self.subTest(setup=setup, fmt=fmt):
                self.run_source('''Plugin Sys::IO;
Int32 main () { values : FormatArguments; ''' + setup + '''
  Try { Printf(''' + fmt + ''',&values); } Catchall { Return 0; }
  Return 1;
}''')

    def test_mutated_format_is_revalidated_without_partial_output(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  format : Char[8] = "%d:%s"; stream : OStream; stream.ExpectValues(format);
  values : FormatArguments; values.Add((Int)7).Add("x"); format[4] = 'n';
  Try { stream.write(&values); } Catchall { Return 0; } Return 1;
}''')

    def test_null_and_deleted_collections_are_rejected(self):
        cases = (
            'values : FormatArguments* = Null;',
            'values : FormatArguments* = New FormatArguments(); Delete values;',
        )
        for setup in cases:
            with self.subTest(setup=setup):
                self.run_source('''Plugin Sys::IO;
Int32 main () { ''' + setup + '''
  Try { Printf("prefix",values); } Catchall { Return 0; } Return 1;
}''')

    def test_numeric_capture_occurs_when_added(self):
        self.run_source('''Plugin Sys::IO;
Int32 main () {
  integer : Int = 7; number : Double = 1.25; extended : Ldouble = 9007199254740993.0L;
  values : FormatArguments; values.Add(integer).Add(number).Add(extended);
  integer = 99; number = 9.5; extended = 2.0L;
  Printf("%d %.2f %.21Lg",&values); Return 0;
}''', expected=b"7 1.25 9007199254740993")

    def test_header_free_exported_methods_and_callback_overload(self):
        library = self.directory / "Sys.exz"
        built = subprocess.run([str(COMPILER), str(ROOT / "stdlib/Sys.CMOT"),
                                "--library", "--module", "Sys", "-I", str(INCLUDE),
                                "-o", str(library)], capture_output=True, text=True, timeout=120)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertTrue(library.is_file())
        self.run_source('''Package Consumer;
Fptr Int32 Output fmt : Char* values : Const Sys::IO::FormatArguments* ();
Int32 main () {
  values : Sys::IO::FormatArguments; values.Add((Int)42).Add("linked");
  callback : Output = Sys::IO::Printf; callback("%d:%s|",&values);
  formatter : Sys::IO::Formatter; buffer : Char[32];
  formatter.Sprintf(buffer,"%s",&values); Return 3;
}''', expected=b"42:linked|", code=1, error="format", links=(library,), include=False)
        self.run_source('''Package Consumer;
Fptr Int32 Output fmt : Char* values : Const Sys::IO::FormatArguments* ();
Int32 main () {
  values : Sys::IO::FormatArguments; values.Add((Int)42).Add("linked");
  callback : Output = Sys::IO::Printf; callback("%d:%s|",&values);
  formatter : Sys::IO::Formatter; buffer : Char[32];
  If (formatter.Sprintf(buffer,"%d:%s",&values) != 9) { Return 1; }
  Sys::IO::Print(buffer); stream : Sys::IO::OStream;
  stream.expectValues("|%d:%s").write(&values);
  If (Sys::Stdio::sprintf(buffer,"%d:%s",&values) != 9) { Return 2; }
  Sys::Stdio::printf("|%d:%s",&values); Return 0;
}''', expected=b"42:linked|42:linked|42:linked|42:linked", links=(library,), include=False)
        self.run_source('''Package Consumer;
Fptr Int32 Output fmt : Char* values : Const Sys::IO::FormatArguments* ();
Int32 main () {
  values : Sys::IO::FormatArguments; values.Add((Int)42).Add("linked");
  callback : Output = Sys::IO::Printf;
  If (callback("%2$s:%1$d:%2$s|",&values) != 17) { Return 1; }
  formatter : Sys::IO::Formatter; buffer : Char[32];
  If (formatter.Sprintf(buffer,"%2$s:%1$d:%1$d",&values) != 12) { Return 2; }
  Sys::IO::Print(buffer);
  stream : Sys::IO::OStream; stream.ExpectValues("|%2$s/%1$d"); stream.write(&values);
  If (Sys::Stdio::sprintf(buffer,"%1$d/%2$s",&values) != 9) { Return 3; }
  Sys::Stdio::printf("|%2$s:%1$d",&values); Return 0;
}''', expected=b"linked:42:linked|linked:42:42|linked/42|linked:42", links=(library,), include=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
