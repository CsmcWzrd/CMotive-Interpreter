#!/usr/bin/env python3
"""Execute typed multi-value formatting through the actual compiler and VM.

Assertions use complete stdout, destination bytes, return counts and language
side effects. No generated PIR or implementation-derived output is an oracle.
Native artifact manifests and command overrides use the common test resolver.
"""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from native_tools import command_path


ROOT = Path(__file__).resolve().parents[1]
BCC = command_path("compiler")
VM = command_path("vm")
INCLUDE = ROOT / "stdlib/include"


class FormattedOutput(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="cmotive-format-values-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.serial = 0

    def compile(self, body, *, library=False, links=()):
        self.serial += 1
        source = self.directory / ("case_" + str(self.serial) + ".CMOT")
        output = source.with_suffix(".exz")
        body = re.sub(r"(Plugin\s+[^;\n]+;)\s*", r"\1\n", body)
        source.write_text("#####CMotive\n" + body + "\n#####CMotive-End\n", encoding="utf-8")
        command = [str(BCC), str(source), "-I", str(INCLUDE), "-o", str(output)]
        if library:
            command.append("--library")
        for link in links:
            command += ["--link", str(link)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=60)
        return result, output

    def execute(self, body, expected="", *, links=()):
        compiled, output = self.compile(body, links=links)
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        self.assertTrue(output.is_file())
        ran = subprocess.run([str(VM), str(output)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertEqual(ran.stdout, expected)
        self.assertEqual(ran.stderr, "")
        return ran

    def rejected(self, body, diagnostic):
        compiled, output = self.compile(body)
        self.assertGreater(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        self.assertIn(diagnostic, compiled.stderr)
        self.assertFalse(output.exists())

    def caught_without_output(self, operation, *, setup="", after="", prefix=""):
        self.execute(prefix + "I32 main(){" + setup + """
            caught:I32=0;
            Try { """ + operation + """ }
            Catchall { caught=1; }
            If(caught!=1){Return 91;}
            """ + after + """
            Println("recovered");Return 0;
        }""", "recovered\n")

    def test_historical_bare_console_multiple_typed_values(self):
        self.execute('''I32 main(){
            single:Float=1.5F; exact:Ldouble=9007199254740993.0L;
            cout.expect("n=%d u=%u hex=%#x f=%.2f d=%.3f ld=%.21Lg s=%s c=%c %%\\n")
                .write(-7,18446744073709551615ULL,(Uint)255,single,2.125,exact,"héllo",(Int)65);
            Return 0;
        }''', "n=-7 u=18446744073709551615 hex=0xff f=1.50 d=2.125 ld=9007199254740993 s=héllo c=A %\n")

    def test_multiline_uppercase_chain_and_zero_value_literal(self):
        self.execute('''I32 main(){
            cout
              .Expect(
                "[%d:%s]\\n"
              )
              .Write(
                7,
                "two"
              ).Flush();
            cout.expect("zero %% café\\n").write();
            Return 0;
        }''', "[7:two]\nzero % café\n")

    def test_argument_and_format_expressions_evaluate_once_in_order(self):
        self.execute('''Trace:I32=0;
        Char* Format(){Trace=Trace*10+1;Return "%d|%d\\n";}
        I32 Value mark:I32 result:I32(){Trace=Trace*10+mark;Return result;}
        I32 main(){
            cout.expect(Format()).write(Value(2,7),Value(3,9));
            If(Trace!=123){Return 1;}Println(Trace);Return 0;
        }''', "7|9\n123\n")

    def test_direct_intrinsic_returns_utf8_byte_count(self):
        expected = "[雪|-42|18446744073709551615]\n"
        self.execute('''I32 main(){
            n:Int=cmotive_sys_io_format_values("[%s|%d|%u]\\n","雪",-42,18446744073709551615ULL);
            Return n==''' + str(len(expected.encode("utf-8"))) + '''?0:1;
        }''', expected)

    def test_positional_values_reorder_reuse_and_evaluate_once(self):
        self.execute('''Trace:I32=0;
        Char* Format(){Trace=Trace*10+1;Return "%2$d/%1$d/%2$d\\n";}
        I32 Value mark:I32 result:I32(){Trace=Trace*10+mark;Return result;}
        I32 main(){
            cout.expect(Format()).write(Value(2,7),Value(3,9));
            If(Trace!=123){Return 1;}Println(Trace);Return 0;
        }''', "9/7/9\n123\n")

    def test_positional_width_precision_and_shared_operand(self):
        self.execute('''I32 main(){
            cmotive_sys_io_format_values("[%3$*1$.*2$f]|%3$.*2$f\\n",8,2,1.25);
            cmotive_sys_io_format_values("[%3$0*1$.*2$f]\\n",-10,-1,1.25);
            cmotive_sys_io_format_values("[%1$*1$d]|%1$.*1$d\\n",5);
            Return 0;
        }''', "[    1.25]|1.25\n[1.250000  ]\n[    5]|00005\n")

    def test_positional_typed_boundaries_and_embedded_zero(self):
        self.execute('''I32 main(){
            buffer:Char[8];
            If(cmotive_sys_io_sprintf_values(buffer,"%1$c:%1$c",0)!=3){Return 1;}
            If(buffer[0]!=0||buffer[1]!=':'||buffer[2]!=0||buffer[3]!=0){Return 2;}
            cmotive_sys_io_format_values("%2$.0Lf|%1$#x|%2$.0Lf\\n",18446744073709551615ULL,9007199254740993.0L);
            cmotive_sys_io_format_values("%%[%01$d]%%\\n",7);
            cmotive_sys_io_format_values("%1$d:%1$c|%2$c:%2$u\\n",65,(Uint)66);
            Return 0;
        }''', "9007199254740993|0xffffffffffffffff|9007199254740993\n%[7]%\n65:A|B:66\n")

    def test_positional_syntax_validation_rejects_incompatible_reused_kinds(self):
        for form in ("%1$d/%1$s", "%1$d/%1$u", "%1$*1$f", "%1$.*1$s"):
            with self.subTest(format=form):
                self.caught_without_output('cmotive_sys_io_validate_values_format("' + form + '");')

    def test_positional_invalid_selectors_and_mixed_modes_write_nothing(self):
        formats = ("%0$d", "%33$d", "%999999999999999999999999$d", "%$d",
                   "%1$d %d", "%d %1$d", "%1$*d", "%*1$d", "%1$.*d", "%.*1$d",
                   "%1$*0$d", "%1$.*33$d", "%2$d", "%1$d %3$d", "%1$%")
        for form in formats:
            with self.subTest(format=form):
                self.caught_without_output('cmotive_sys_io_format_values("prefix:' + form + '",1,2,3);')

    def test_positional_type_count_and_capacity_failures_are_transactional(self):
        operations = (
            'cmotive_sys_io_sprintf_values(buffer,"%1$d:%1$u",7);',
            'cmotive_sys_io_sprintf_values(buffer,"%1$s:%1$d","valid");',
            'cmotive_sys_io_sprintf_values(buffer,"%1$*1$f",7);',
            'cmotive_sys_io_sprintf_values(buffer,"%2$d/%1$d",7);',
            'cmotive_sys_io_sprintf_values(buffer,"%1$d",7,8);',
            'cmotive_sys_io_sprintf_values(buffer,"%2$*1$s",(Uint)8,"valid");',
            'cmotive_sys_io_sprintf_values(buffer,"%2$.*1$s",1048577,"valid");',
            'cmotive_sys_io_sprintf_values(buffer,"%1$s/%1$s","too large");',
        )
        for operation in operations:
            with self.subTest(operation=operation):
                self.caught_without_output(operation, setup='buffer:Char[8]="stable";buffer[7]=\'Z\';',
                    after="If(buffer[0]!='s'||buffer[1]!='t'||buffer[2]!='a'||buffer[3]!='b'||buffer[4]!='l'||buffer[5]!='e'||buffer[6]!=0||buffer[7]!='Z'){Return 92;}")

    def test_positional_aliases_are_snapshotted_before_destination_write(self):
        self.execute('''I32 main(){
            buffer:Char[64]="saved";
            If(cmotive_sys_io_sprintf_values(buffer,"%1$s/%1$s",buffer)!=11){Return 1;}
            Println(buffer);
            format:Char[64]="%2$s:%1$d:%2$s";
            If(cmotive_sys_io_sprintf_values(format,format,7,"text")!=11){Return 2;}
            Println(format);Return 0;
        }''', "saved/saved\ntext:7:text\n")

    def test_positional_maximum_slots_and_conversion_budget(self):
        form = ",".join("%" + str(i) + "$d" for i in range(32, 0, -1))
        values = ",".join(str(i) for i in range(32))
        expected = ",".join(str(i) for i in range(31, -1, -1))
        self.execute('I32 main(){cmotive_sys_io_format_values("' + form + '\\n",' + values + ');Return 0;}', expected + "\n")
        self.execute('I32 main(){cmotive_sys_io_format_values("' + "%1$d" * 32 + '",7);Return 0;}', "7" * 32)
        self.caught_without_output('cmotive_sys_io_format_values("' + "%1$d" * 33 + '",7);')

    def test_positional_format_does_not_change_the_legacy_single_value_route(self):
        self.caught_without_output('cout.expect("%1$d").write(7);')

    def test_zero_tail_direct_literal_and_empty_format(self):
        self.execute('''I32 main(){
            If(cmotive_sys_io_format_values("")!=0){Return 1;}
            If(cmotive_sys_io_format_values("100%%\\n")!=5){Return 2;}
            buffer:Char[8];If(cmotive_sys_io_sprintf_values(buffer,"")!=0||buffer[0]!=0){Return 3;}
            Return 0;
        }''', "100%\n")

    def test_single_value_console_compatibility_is_preserved(self):
        self.execute('''I32 main(){
            cout.expect("literal %% ").write(777);
            cout.write((Int)42);
            cout.expect("[%s]").write("a").write("b");
            Return 0;
        }''', "literal % 42[a][b]")

    def test_default_console_format_does_not_guess_multiple_types(self):
        self.caught_without_output('cout.write(1,2);')

    def test_dynamic_width_precision_and_left_alignment(self):
        self.execute('''I32 main(){
            cout.expect("|%*.*f|%*s|%.*s|\\n").write(8,2,1.25,-5,"x",3,"abcdef");
            cmotive_sys_io_format_values("|%0*d|%.*f|%.*s|\\n",-4,7,-1,1.25,-1,"abc");
            Return 0;
        }''', "|    1.25|x    |abc|\n|7   |1.250000|abc|\n")

    def test_dynamic_zero_precision_and_integer_flags(self):
        self.execute('''I32 main(){
            cmotive_sys_io_format_values("|%.*s|%.*d|%#08x|%+06d|%#o|\\n",0,"hidden",0,0,(Uint)255,17,(Uint)9);
            Return 0;
        }''', "|||0x0000ff|+00017|011|\n")

    def test_exact_extended_and_binary32_values_remain_distinct(self):
        self.execute('''I32 main(){
            f:Float=16777217.0F;d:Double=16777217.0;l:Ldouble=9007199254740993.0L;
            cmotive_sys_io_format_values("%.0f %.0f %.0Lf\\n",f,d,l);Return 0;
        }''', "16777216 16777217 9007199254740993\n")

    def test_signed_unsigned_and_character_boundaries(self):
        self.execute('''I32 main(){
            minimum:Int=-9223372036854775808;maximum:Int=9223372036854775807;
            cmotive_sys_io_format_values("%d %d %u %x %c %c\\n",minimum,maximum,
                18446744073709551615ULL,18446744073709551615ULL,(Int)65,(Uint)90);
            Return 0;
        }''', "-9223372036854775808 9223372036854775807 18446744073709551615 ffffffffffffffff A Z\n")

    def test_character_zero_is_counted_and_copied_with_final_terminator(self):
        self.execute('''I32 main(){
            buffer:Char[8];n:Int=cmotive_sys_io_sprintf_values(buffer,"A%cB",0);
            Return n==3&&buffer[0]=='A'&&buffer[1]==0&&buffer[2]=='B'&&buffer[3]==0?0:1;
        }''')

    def test_string_slices_and_utf8(self):
        self.execute('''I32 main(){
            buffer:Char[16]="prefix-tail";
            cmotive_sys_io_format_values("%s|%.4s|%s\\n",buffer+7,"abcdef","नमस्ते");Return 0;
        }''', "tail|abcd|नमस्ते\n")

    def test_sprintf_count_capacity_and_unmodified_suffix(self):
        self.execute('''I32 main(){
            buffer:Char[12];For(i:I32=0;i<12;i++){buffer[i]='Z';}
            If(cmotive_sys_io_sprintf_values(buffer,"%s:%d","ok",7)!=4){Return 1;}
            If(buffer[0]!='o'||buffer[1]!='k'||buffer[2]!=':'||buffer[3]!='7'||buffer[4]!=0){Return 2;}
            For(i:I32=5;i<12;i++){If(buffer[i]!='Z'){Return 3;}}Return 0;
        }''')

    def test_sprintf_exact_fit_and_destination_subview(self):
        self.execute('''I32 main(){
            buffer:Char[7]="XX----";
            If(cmotive_sys_io_sprintf_values(buffer+2,"%s:%d","ok",7)!=4){Return 1;}
            Return buffer[0]=='X'&&buffer[1]=='X'&&buffer[2]=='o'&&buffer[5]=='7'&&buffer[6]==0?0:2;
        }''')

    def test_sprintf_snapshots_format_and_source_aliases(self):
        self.execute('''I32 main(){
            buffer:Char[32]="start";
            If(cmotive_sys_io_sprintf_values(buffer,"[%s:%d]",buffer,7)!=9){Return 1;}
            Println(buffer);
            format:Char[32]="value=%d";
            If(cmotive_sys_io_sprintf_values(format,format,42)!=8){Return 2;}
            Println(format);Return 0;
        }''', "[start:7]\nvalue=42\n")

    def test_later_type_failure_writes_no_prefix(self):
        self.caught_without_output('cmotive_sys_io_format_values("prefix:%s %d","valid","wrong");')

    def test_argument_count_failures_write_nothing(self):
        for operation in (
            'cmotive_sys_io_format_values("prefix:%d");',
            'cmotive_sys_io_format_values("prefix",1);',
            'cmotive_sys_io_format_values("prefix:%d",1,2);',
            'cout.expect("prefix:%d %s").write();',
            'cout.expect("prefix:%d").write(1,2);',
        ):
            with self.subTest(operation=operation):
                self.caught_without_output(operation)

    def test_type_mismatches_write_nothing(self):
        for operation in (
            'cmotive_sys_io_format_values("prefix:%u",-1);',
            'cmotive_sys_io_format_values("prefix:%d",(Uint)1);',
            'cmotive_sys_io_format_values("prefix:%s",1);',
            'cmotive_sys_io_format_values("prefix:%f",1);',
            'cmotive_sys_io_format_values("prefix:%d",1.0);',
            'cmotive_sys_io_format_values("prefix:%*d",(Uint)4,7);',
            'cmotive_sys_io_format_values("prefix:%.*f",1.0,2.0);',
        ):
            with self.subTest(operation=operation):
                self.caught_without_output(operation)

    def test_malformed_and_excluded_formats_write_nothing(self):
        formats = ("prefix%", "prefix%n", "prefix%p", "prefix%2$d", "prefix%ls",
                   "prefix%q", "prefix%+s", "prefix%.2c", "prefix%Ld")
        for form in formats:
            with self.subTest(format=form):
                self.caught_without_output('cmotive_sys_io_format_values("' + form + '",1);')

    def test_dynamic_field_limits_and_invalid_characters(self):
        for operation in (
            'cmotive_sys_io_format_values("prefix:%*d",(Int)-9223372036854775808,7);',
            'cmotive_sys_io_format_values("prefix:%*d",1048577,7);',
            'cmotive_sys_io_format_values("prefix:%.*f",1048577,1.0);',
            'cmotive_sys_io_format_values("prefix:%c",-1);',
            'cmotive_sys_io_format_values("prefix:%c",256);',
        ):
            with self.subTest(operation=operation):
                self.caught_without_output(operation)

    def test_mutated_format_is_revalidated_at_write(self):
        self.execute('''format:Char[8]="%d:%d";
        I32 Mutate(){format[1]='n';Return 2;}
        I32 main(){caught:I32=0;Try{cout.expect(format).write(1,Mutate());}Catchall{caught=1;}
        If(caught!=1){Return 1;}Println("recovered");Return 0;}''', "recovered\n")

    def test_sprintf_failures_preserve_every_destination_byte(self):
        operations = (
            'cmotive_sys_io_sprintf_values(buffer,"%s","destination does not fit");',
            'cmotive_sys_io_sprintf_values(buffer,"prefix:%s %d","ok","bad");',
            'cmotive_sys_io_sprintf_values(buffer,"prefix:%d");',
            'cmotive_sys_io_sprintf_values(buffer,"prefix%n",1);',
        )
        for operation in operations:
            with self.subTest(operation=operation):
                self.caught_without_output(operation, setup='''
                    buffer:Char[12];before:Char[12];
                    For(i:I32=0;i<12;i++){buffer[i]='Z';before[i]='Z';}
                    buffer[0]='k';buffer[1]=0;before[0]='k';before[1]=0;
                ''', after='For(i:I32=0;i<12;i++){If(buffer[i]!=before[i]){Return 2;}}')

    def test_unterminated_later_string_is_rejected_before_output(self):
        self.caught_without_output('cmotive_sys_io_format_values("prefix:%d %s",7,bad);',
                                   setup="bad:Char[3]={'a','b','c'};")

    def test_deleted_string_and_deleted_destination_are_rejected(self):
        self.caught_without_output('cmotive_sys_io_format_values("prefix:%d %s",7,text);',
                                   setup="text:Char*=New Char[4];text[0]='x';text[1]=0;Delete text;")
        self.caught_without_output('cmotive_sys_io_sprintf_values(text,"%s:%d","x",7);',
                                   setup="text:Char*=New Char[8];Delete text;")

    def test_maximum_typed_tail_for_output_and_destination(self):
        form = ",".join(["%d"] * 32)
        values = ",".join(str(i) for i in range(32))
        expected = ",".join(str(i) for i in range(32))
        self.execute('I32 main(){buffer:Char[128];'
                     'If(cmotive_sys_io_sprintf_values(buffer,"' + form + '",' + values + ')!=' + str(len(expected)) + '){Return 1;}'
                     'Println(buffer);cout.expect("' + form + '\\n").write(' + values + ');Return 0;}',
                     expected + "\n" + expected + "\n")

    def test_too_many_typed_values_are_compile_errors(self):
        values = ",".join("1" for _ in range(33))
        for operation in ('cout.expect("%d").write(' + values + ');',
                          'cmotive_sys_io_format_values("%d",' + values + ');',
                          'cmotive_sys_io_sprintf_values(buffer,"%d",' + values + ');'):
            with self.subTest(operation=operation):
                self.rejected('I32 main(){buffer:Char[64];' + operation + 'Return 0;}', "at most 32")

    def test_non_string_pointers_objects_and_callbacks_are_compile_errors(self):
        cases = (
            ('value:I32=7;', '&value'),
            ('value:Void*=Null;', 'value'),
            ('value:Box;', 'value'),
            ('value:Box;', '&value'),
            ('', 'Function'),
        )
        for setup, value in cases:
            with self.subTest(value=value, setup=setup):
                self.rejected('Class Box{Public{x:I32;}};I32 Function(){Return 1;}'
                              'I32 main(){' + setup + 'cmotive_sys_io_format_values("%s",' + value + ');Return 0;}',
                              "scalar or managed Char string")

    def test_const_destination_and_wrong_prefix_types_are_compile_errors(self):
        self.rejected('I32 main(){dst:Const Char*="x";cmotive_sys_io_sprintf_values(dst,"%s","y");Return 0;}',
                      "cannot write through Const")
        self.rejected('I32 main(){cmotive_sys_io_format_values(7,8);Return 0;}',
                      "incompatible managed pointer type")
        self.rejected('I32 main(){cmotive_sys_io_sprintf_values();Return 0;}', "requires 2 fixed arguments")

    def test_explicit_cout_declaration_still_controls_overload_resolution(self):
        self.execute('''Class LocalStream{Public{
            I32 write a:I32 b:I32(){Return a+b;}
        }};
        I32 main(){cout:LocalStream;Return cout.write(17,25)==42?0:1;}''')

    def test_header_free_library_calls_keep_typed_format_helpers(self):
        built, library = self.compile('''Package Message {
            Int Emit value:Int label:Char*(){
                Return cmotive_sys_io_format_values("%s=%d\\n",label,value);
            }
            Void Chain(){cout.expect("%d/%u\\n").write(-7,(Uint)9);}
        }''', library=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        self.execute('''I32 main(){If(Message::Emit(42,"answer")!=10){Return 1;}
            Message::Chain();Return 0;}''', "answer=42\n-7/9\n", links=[library])

    def test_ordinary_single_value_streams_remain_independent(self):
        self.execute('''Plugin Sys::IO;
        I32 main(){a:OStream;b:OStream;a.expect("[%d]");b.expect("{%s}");
            a.write((Int)7);b.write("x");a.write((Int)9);Return 0;}''', "[7]{x}[9]")

    def test_new_format_length_boundary(self):
        literal = "x" * 4096
        self.execute('I32 main(){Return cmotive_sys_io_format_values("' + literal + '")==4096?0:1;}', literal)
        self.caught_without_output('cmotive_sys_io_format_values("' + literal + 'x");')

    def test_output_limit_is_checked_before_any_write(self):
        self.caught_without_output('cmotive_sys_io_format_values("%1048576s","");')

    def test_collection_pointer_type_is_exact_and_not_inferred_by_name(self):
        cases = (
            ('values:Sys::IO::FormatArguments;', 'values'),
            ('values:Sys::IO::FormatArguments[1];', 'values'),
            ('values:Void*=Null;', 'values'),
            ('values:Other::FormatArguments;', '&values'),
            ('values:Derived;', '&values'),
        )
        prefix = '''Plugin Sys::IO;
            Package Other{Class FormatArguments{Public{x:I32;}};}
            Class Derived Inherits Sys::IO::FormatArguments Public{};
        '''
        for setup, value in cases:
            with self.subTest(setup=setup, value=value):
                self.rejected(prefix + 'I32 main(){' + setup +
                              'cmotive_sys_io_format_arguments("",' + value + ');Return 0;}',
                              "requires Sys::IO::FormatArguments*")

    def test_const_collection_pointer_is_read_only_input(self):
        self.execute('''Plugin Sys::IO;
        I32 main(){values:FormatArguments;values.Add((Int)7);
            readonly:Const FormatArguments*=&values;buffer:Char[8];
            If(cmotive_sys_io_sprintf_arguments(buffer,"[%d]",readonly)!=3){Return 1;}
            Println(buffer);Return cmotive_sys_io_format_arguments("%d\\n",readonly)==2?0:2;
        }''', "[7]\n7\n")

    def test_collection_class_array_element_pointer_is_normalized(self):
        self.execute('''Plugin Sys::IO;
        I32 main(){values:FormatArguments[2];values[1].Add((Int)42);
            selected:FormatArguments*=&values[0];selected=selected+1;
            Return cmotive_sys_io_format_arguments("%d\\n",selected)==3?0:1;
        }''', "42\n")

    def test_deleted_collection_is_rejected_by_direct_intrinsic(self):
        self.caught_without_output('cmotive_sys_io_format_arguments("prefix:%d",values);',
                                   prefix='Plugin Sys::IO;\n', setup='''
            values:FormatArguments*=New FormatArguments();values.Add((Int)7);Delete values;
        ''')

    def test_null_collection_is_a_checked_runtime_failure(self):
        self.caught_without_output('cmotive_sys_io_format_arguments("prefix",values);',
                                   prefix='Plugin Sys::IO;\n', setup='values:FormatArguments*=Null;')

    def test_collection_captured_deleted_string_is_rejected_before_gateway(self):
        self.caught_without_output('cmotive_sys_io_format_arguments("prefix:%d %s",&values);',
                                   prefix='Plugin Sys::IO;\n', setup='''
            values:FormatArguments;values.Add((Int)7);
            text:Char*=New Char[4];text[0]='x';text[1]=0;values.Add(text);Delete text;
        ''')

    def test_collection_captured_field_string_checks_destroyed_owner(self):
        self.caught_without_output('cmotive_sys_io_format_arguments("prefix:%s",&values);',
                                   prefix='''Plugin Sys::IO;
            Class Text{Public{bytes:Char[8]="live";}};
        ''', setup='''
            values:FormatArguments;owner:Text*=New Text();values.Add(owner.bytes);Delete owner;
        ''')

    def test_formatted_output_and_vm_println_preserve_source_order(self):
        self.execute('''I32 main(){
            Println("before");
            cmotive_sys_io_format_values("%s:%d\\n","middle",7);
            Println("after");
            cmotive_sys_io_format_values("%s\\n","last");Return 0;
        }''', "before\nmiddle:7\nafter\nlast\n")

    def test_formatted_output_and_vm_print_preserve_order_without_newlines(self):
        self.execute('''I32 main(){
            Print("a");cmotive_sys_io_format_values("%s%d","b",1);
            Print("c");cmotive_sys_io_format_values("%s","d");
            Print(2);Println("e");Return 0;
        }''', "ab1cd2e\n")

    def test_legacy_scalar_literal_extended_and_new_output_share_source_order(self):
        self.execute('''I32 main(){
            Print("A");cout.expect("<%d>").write((Int)7);
            Print("B");cmotive_sys_io_printf("C%%");
            Print("D");cmotive_sys_io_print("E");
            Print("F");cmotive_sys_io_print_int(-8);
            Print("G");cmotive_sys_io_print_uint((Uint)9);
            Print("H");cmotive_sys_io_print_double(1.25);
            Print("I");cmotive_sys_ldouble_print(9007199254740993.0L,0);
            Print("J");cmotive_sys_io_format_values("%d/%u",10,(Uint)11);
            Println("K");cmotive_sys_io_println("L");Println("M");Return 0;
        }''', "A<7>BC%DEF-8G9H1.25I9007199254740993J10/11K\nL\nM\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
