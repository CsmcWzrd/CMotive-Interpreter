"""Semantic regressions for the native CMotive bytecode compiler.

Each test compiles real CMotive source to EXZ and runs it through the embedded
Parrot VM, or verifies that an invalid/unsupported program is rejected. No
source-text pattern is used as an execution oracle.
"""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get("CMOTIVE_BCC", ROOT / "bin/CMotiveBCC"))
VM = Path(os.environ.get("CMOTIVE_VM", ROOT / "bin/CMotive"))


class CompilerSemantics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cmotive-semantics-")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, text, *, name="program", library=False, links=()):
        source = self.root / (name + ".CMOT")
        target = self.root / (name + ".exz")
        source.write_text("#####CMotive\n" + text + "\n#####CMotive-End\n", encoding="utf-8")
        command = [str(BCC), str(source), "-o", str(target)]
        if library:
            command.append("--library")
        for link in links:
            command.extend(["--link", str(link)])
        result = subprocess.run(command, text=True, capture_output=True, timeout=60)
        return result, target

    def run_source(self, text, *, stdout="", code=0):
        built, target = self.build(text)
        self.assertEqual(built.returncode, 0, built.stderr)
        result = subprocess.run([str(VM), str(target)], text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stdout, stdout)
        return result

    def rejected(self, text, fragment):
        target = self.root / "program.exz"
        previous = target.read_bytes() if target.exists() else None
        result, target = self.build(text)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(fragment, result.stderr)
        if previous is None:
            self.assertFalse(target.exists())
        else:
            self.assertEqual(target.read_bytes(), previous,
                             "a rejected source must preserve the prior archive")

    def test_globals_and_scope_destructor(self):
        self.run_source("""
Destroyed:I32=0;
Class G { Public { G(){Destroyed=1;} ~G(){Destroyed=7;} } };
I32 main(){ { g:G; If(Destroyed!=1){Return 1;} } Return Destroyed==7 ? 0:2; }
""")

    def test_original_inheritance_grammar_and_lifecycle(self):
        self.run_source("""
Destroyed:I32=0;
Class B {Public { v:I32=5; B(){v=11;} ~B(){Destroyed+=1;} I32 V(){Return v;} }};
Class D Inherits B Public {Public { x:I32=2; D(){x=31;} ~D(){Destroyed+=10;} I32 X(){Return x;} }};
I32 main(){d:D*=New D(); If(d.V()!=11 || d.X()!=31){Return 1;} Delete d; Return Destroyed==11 ? 0:2;}
""")

    def test_zero_bypasses_field_and_constructor_initialization(self):
        self.run_source("""
Count:I32=0; Class G{Public{x:I32=5; G(){Count++;x=7;} I32 Value(){Return x;}}};
I32 main(){a:G=Zero; b:G; Return a.Value()==0 && b.Value()==7 && Count==1 ? 0:1;}
""")

    def test_unsigned_64_printing(self):
        self.run_source("I32 main(){value:U64=18446744073709551615; Println(value); Println((U64)0); Return 0;}",
                        stdout="18446744073709551615\n0\n")

    def test_native_integer_aliases_are_64_bits(self):
        self.run_source("I32 main(){a:Int=4294967296; b:Uint=9223372036854775808; Return a==4294967296 && (b>>63)==1 ? 0:1;}")

    def test_conditional_uses_common_numeric_type(self):
        self.run_source("I32 main(){flag:I32=0; n:I64=flag?1:10000000000; d:Double=flag?1:2.5; Return n==10000000000 && d==2.5 ? 0:1;}")

    def test_loop_break_continue_and_destructors(self):
        self.run_source("""
Destroyed:I32=0; Class G{Public{~G(){Destroyed++;}}};
I32 main(){For(i:I32=0;i<4;i++){g:G;If(i==1){Continue;} If(i==3){Break;}} Return Destroyed==4?0:1;}
""")

    def test_narrow_unary_integer_promotion(self):
        self.run_source("I32 main(){x:Uchar=1; a:I32=-x; b:I32=~x; Return a==-1 && b==-2 ? 0:1;}")

    def test_c_remainder_and_unsigned_division(self):
        self.run_source("""
I32 main(){u:U64=18446744073709551615;
If(-7%3!=-1 || 7%-3!=1){Return 1;}
Return u/3==6148914691236517205 && u%3==0 ? 0:2;}
""")

    def test_object_address_and_dereference(self):
        self.run_source("Class A{Public{x:I32=4;I32 X(){Return x;}}}; I32 main(){a:A;p:A*=&a;Return (*p).X()==4?0:1;}")

    def test_recursive_calls_and_scalar_references(self):
        self.run_source("""
I64 fact n:I64 (){If(n<2){Return 1;} Return n*fact(n-1);}
Void assign out:I64* (){*out=fact(10);}
I32 main(){value:I64=0;assign(&value);Return value==3628800 ? 0:1;}
""")

    def test_pointer_to_pointer(self):
        self.run_source("I32 main(){v:I32=42; p:I32*=&v; q:I32**=&p; **q=7; Return v==7?0:1;}")

    def test_short_circuit_avoids_side_effects(self):
        self.run_source("I32 main(){x:I32=0; If(False && ++x){Return 1;} If(True || ++x){} Return x;}")

    def test_private_field_is_rejected(self):
        self.rejected("Class G{Private{x:I32=5;} Public{I32 X(){Return x;}}}; I32 main(){g:G;Return g.x;}", "not accessible")

    def test_private_method_is_rejected(self):
        self.rejected("Class G{Private{I32 X(){Return 5;}}}; I32 main(){g:G;Return g.X();}", "not accessible")

    def test_private_access_retained_across_library_interface(self):
        built, library = self.build("Class G{Private{x:I32=5;I32 Secret(){Return x;}} Public{I32 Value(){Return x;}}};", name="objects", library=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        bad, target = self.build("I32 main(){g:G;Return g.Secret();}", links=[library])
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("not accessible", bad.stderr)
        good, target = self.build("I32 main(){g:G;Return g.Value()==5?0:1;}", name="good", links=[library])
        self.assertEqual(good.returncode, 0, good.stderr)
        run = subprocess.run([str(VM), str(target)], capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_linked_library_global_initializes(self):
        built, library = self.build("counter:I32=7; I32 Next(){counter++;Return counter;}", name="counter", library=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        built, app = self.build("I32 main(){Return Next()==8 && Next()==9?0:1;}", links=[library])
        self.assertEqual(built.returncode, 0, built.stderr)
        run = subprocess.run([str(VM), str(app)], capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_interpreted_extern_calls_and_overloads(self):
        self.run_source("""
Extern I32 Helper(n:I32){Return n+2;}
Extern I32 Helper(n:I32,b:I32){Return n+b;}
I32 main(){Return Helper(40)==42 && Helper(3,4)==7?0:1;}
""")

    def test_interpreted_extern_separately_compiled_body(self):
        built, library = self.build("Extern I32 Add(n:I32){Return n+2;}", name="externlib", library=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        built, app = self.build("I32 main(){Return Add(40)==42?0:1;}", links=[library])
        self.assertEqual(built.returncode, 0, built.stderr)
        run = subprocess.run([str(VM), str(app)], capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_interpreted_extern_rejects_native_and_invalid_contexts(self):
        self.rejected("Extern I32 Native(); I32 main(){Return 0;}", "Extern requires an interpreted function body")
        self.rejected("Class A{Public{Extern I32 Method(){Return 1;}}}; I32 main(){Return 0;}",
                      "Extern requires a package-scope interpreted function definition")
        self.rejected("Extern I32 main(){Return 0;}", "Extern requires an ordinary unqualified package function")
        self.rejected("Extern I32 Add(){Return 1;} Extern I32 Add(){Return 2;} I32 main(){Return 0;}",
                      "duplicate definition")

    def test_inheritance_cycle_is_rejected(self):
        self.rejected("Class A Inherits B {Public{}}; Class B Inherits A{Public{}}; I32 main(){a:A;Return 0;}", "cyclic")

    def test_embedded_object_cycle_is_rejected(self):
        self.rejected("Class A{Public{a:A;}}; I32 main(){Return 0;}", "cyclic")

    def test_unrelated_class_pointer_assignment_is_rejected(self):
        self.rejected("Class A{Public{}};Class B{Public{}};I32 main(){a:A*=New A(); b:B*=a;Return 0;}", "incompatible class")

    def test_pointer_element_width_mismatch_is_rejected(self):
        self.rejected("I32 main(){a:Uchar[4]; p:I64*=a; Return 0;}", "pointer element")

    def test_class_value_copy_has_independent_storage(self):
        self.run_source("Class A{Public{x:I32=1;}}; I32 main(){a:A;b:A=a;b.x=2;Return a.x==1 && b.x==2?0:1;}")

    def test_unknown_type_and_call_are_rejected(self):
        self.rejected("I32 main(){x:Unknown;Return 0;}", "unknown type")
        self.rejected("I32 main(){Return unknown();}", "no declaration")

    def test_duplicate_globals_rejected(self):
        self.rejected("x:I32=1;x:I32=2;I32 main(){Return 0;}", "duplicate global")

    def test_void_expression_cannot_be_used_as_value(self):
        self.rejected("Void nothing(){} I32 main(){x:I32=nothing();Return x;}", "Void expression")

    def test_branch_scope_does_not_leak_declarations(self):
        self.rejected("I32 main(){If(False) x:I32=1;Return x;}", "requires a call")

    def test_right_associative_nesting_is_bounded(self):
        self.rejected("I32 main(){x:I32=0;" + "x=" * 2500 + "1;Return x;}", "nesting limit")
        self.rejected("I32 main(){Return " + "False?0:" * 1000 + "1;}", "nesting limit")

    def test_class_arrays_have_independent_values_and_void_arrays_are_rejected(self):
        self.run_source("Class A{Public{x:I32=1;}};I32 main(){a:A[2];a[1].x=42;Return a[0].x==1 && a[1].x==42?0:1;}")
        self.rejected("I32 main(){x:Void[2];Return 0;}", "Void arrays")

    def test_internal_class_metadata_names_are_reserved(self):
        self.rejected("Class A{Public{__deleted:I32=0;}};I32 main(){Return 0;}", "reserved internal namespace")

    def test_mangled_symbol_collisions_are_rejected(self):
        self.rejected("Package A::B;Class C{Public{}};Package A__B;Class C{Public{}};I32 main(){Return 0;}", "mangled symbol collision")
        self.rejected("x:I32=1;I32 x(){Return 2;}I32 main(){Return 0;}", "mangled symbol collision")
        self.rejected("Class A{Public{I32 __new(){Return 1;}}};I32 main(){Return 0;}", "mangled symbol collision")

    def test_diagnostic_intrinsic_cannot_be_silently_shadowed(self):
        self.rejected("I32 Println n:I32 (){Return n;}I32 main(){Return 0;}", "reserved diagnostic intrinsic")

    def test_double_unsigned64_conversions(self):
        self.run_source("""
I32 main(){u:U64=18446744073709551615;
d:Double=(Double)u;
If(d!=18446744073709551616.0){Return 1;}
v:U64=(U64)18446744073709549568.0;
Println(v);
Return v==18446744073709549568?0:2;}
""", stdout="18446744073709549568\n")

    def test_fractional_boolean_and_truncation(self):
        self.run_source("""
I32 main(){b:Boolean=(Boolean)0.5;z:Boolean=(Boolean)Null;
u:U8=(U8)-0.5;s:I32=(I32)-2147483648.75;
Return b && !z && u==0 && s==-2147483648?0:1;}
""")

    def test_narrow_binary_integer_promotion(self):
        self.run_source("""
I32 main(){a:U8=0;b:U8=1;c:I8=-1;
If(a-b!=-1 || !(c<b)){Return 1;}
d:U16=0;e:U16=1;Return d-e==-1?0:2;}
""")

    def test_nonrepresentable_floating_casts_raise_errors(self):
        values = [
            ("U64", "18446744073709551616.0"),
            ("U64", "-1.0"),
            ("I64", "9223372036854775808.0"),
            ("I32", "2147483648.0"),
            ("U8", "256.0"),
            ("I32", "huge"),
            ("I32", "huge/huge"),
        ]
        for index, (target, value) in enumerate(values):
            with self.subTest(target=target, value=value):
                built, app = self.build(
                    f"I32 main(){{huge:Double=1e308*1e308;x:{target}=({target})({value});Return 0;}}",
                    name=f"invalid_numeric_{index}",
                )
                self.assertEqual(built.returncode, 0, built.stderr)
                result = subprocess.run([str(VM), str(app)], text=True, capture_output=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("floating-point value cannot be represented", result.stderr)

    def test_character_arrays_store_utf8_bytes_and_zero_fill(self):
        self.run_source("""
I32 main(){a:Char[5]="é";b:Uchar[5]="é";empty:Char[1]="";
If(a[0]!=-61||a[1]!=-87||b[0]!=195||b[1]!=169){Return 1;}
If(a[2]!=0||a[4]!=0||b[2]!=0||b[4]!=0||empty[0]!=0){Return 2;}
Println(a);Println(b);Return 0;}
""", stdout="é\né\n")

    def test_character_array_escapes_and_embedded_nul(self):
        self.run_source(r'''
I32 main(){a:Char[10]="A\0B\n\xff";p:Char*="\xff";
If(a[0]!=65||a[1]!=0||a[2]!=66||a[3]!=10||a[4]!=-1||a[5]!=0||a[9]!=0){Return 1;}
If(p[0]!=-1){Return 2;}Println(a);Return 0;}
''', stdout="A\n")

    def test_global_and_field_character_array_initializers(self):
        self.run_source("""
Greeting:Char[12]="你好";
Class Message{Public{text:Uchar[12]="世界";}};
I32 main(){m:Message;If(Greeting[6]!=0||Greeting[11]!=0||m.text[6]!=0||m.text[11]!=0){Return 1;}
Println(Greeting);Println(m.text);Return 0;}
""", stdout="你好\n世界\n")

    def test_contains_character_arrays_keep_original_text(self):
        self.run_source('''
I32 main(){
raw:Char[160]=Contains { leading "quoted" {json} /} and /{ braces // slash };
multiline:Char[64]=Contains {first
second};
Println(raw);Println(multiline);Return 0;}
''', stdout=' leading "quoted" {json} } and { braces / slash \nfirst\nsecond\n')

    def test_character_array_capacity_includes_nul(self):
        cases = [('Char', 2, '"é"'), ('Uchar', 3, '"abc"'),
                 ('Char', 3, r'"a\0b"')]
        for type_name, capacity, text in cases:
            with self.subTest(type=type_name, capacity=capacity, text=text):
                self.rejected(f"I32 main(){{a:{type_name}[{capacity}]={text};Return 0;}}",
                              "terminating NUL")
        self.rejected('I32 main(){a:Char16[8]="abc";Return 0;}',
                      "string initializer requires a Char or Uchar array")

    def test_signed_unsigned_reference_aliases_preserve_bits(self):
        self.run_source(r'''
I32 main(){p:Char*="\xff";q:Uchar*=(Uchar*)p;
If(q[0]!=255||p[0]!=-1){Return 1;}q[0]=128;
If(q[0]!=128||p[0]!=-128){Return 2;}
s16:I16=-1;u16:U16*=(U16*)&s16;
If(*u16!=65535){Return 3;}*u16=32768;
If(s16!=-32768){Return 4;}
s32:I32=-1;u32:U32*=(U32*)&s32;
If(*u32!=4294967295){Return 5;}*u32=2147483648;
Return s32==-2147483648?0:6;}
''')


    def test_indexed_access_preserves_relative_offsets_and_pointer_elements(self):
        self.run_source('''Calls:I32=0;
I32 Index(){Calls++;Return 1;}
I32 main(){
values:I32[3]={10,20,30}; end:I32*=&values[3];
If(end!=values+3 || end[-3]!=10 || end[-1]!=30){Return 1;}
end[-3]=40; end[-1]+=2; values[Index()]++;
If(Calls!=1 || values[0]!=40 || values[1]!=21 || values[2]!=32){Return 2;}
refs:I32*[3]={&values[0],Null,&values[2]}; tail:I32**=refs+3;
If(tail[-2]!=Null || *tail[-3]!=40 || *tail[-1]!=32){Return 3;}
tail[-2]=&values[1]; *tail[-2]=57;
If(values[1]!=57){Return 4;}
numbers:Double[2]={1.5,2.25}; last:Double*=numbers+1;
last[-1]+=0.25; If(numbers[0]!=1.75 || *last!=2.25){Return 5;}
Return 0;}''')

    def test_indexed_reads_and_writes_preserve_bounds_and_lifetime_errors(self):
        cases = (
            ('read-one-past', 'a:I32[2];Return a[2];', 'array read out of bounds'),
            ('write-one-past', 'a:I32[2];a[2]=1;', 'array write out of bounds'),
            ('read-before-base', 'a:I32[2];Return a[-1];', 'pointer outside managed allocation'),
            ('write-before-base', 'a:I32[2];a[-1]=1;', 'pointer outside managed allocation'),
            ('read-after-end', 'a:I32[2];Return a[3];', 'pointer outside managed allocation'),
            ('write-after-end', 'a:I32[2];a[3]=1;', 'pointer outside managed allocation'),
            ('read-null', 'p:I32*=Null;Return p[0];', 'pointer outside managed allocation'),
            ('write-null', 'p:I32*=Null;p[0]=1;', 'pointer outside managed allocation'),
            ('negative-extreme', 'a:I32[2];p:I32*=a+1;delta:I64=-9223372036854775808;Return p[delta];', 'pointer outside managed allocation'),
            ('positive-extreme', 'a:I32[2];p:I32*=a+1;p[9223372036854775807]=1;', 'pointer outside managed allocation'),
            ('read-deleted', 'p:I32*=New I32[2];q:I32*=p+1;Delete p;Return q[0];', 'use after Delete'),
            ('write-deleted', 'p:I32*=New I32[2];q:I32*=p+1;Delete p;q[0]=1;', 'use after Delete'),
            ('read-expired-owner', 'p:I32*;{a:Owner;p=a.values+1;}Return p[0];', 'use after Delete'),
            ('write-expired-owner', 'p:I32*;{a:Owner;p=a.values+1;}p[0]=1;', 'use after Delete'),
        )
        for name, body, diagnostic in cases:
            with self.subTest(access=name):
                result = self.run_source(
                    'Class Owner{Public{values:I32[2]={4,5};}};I32 main(){' + body + 'Return 0;}', code=1)
                self.assertIn(diagnostic, result.stderr)

    def test_null_host_arguments_reach_managed_gateway(self):
        cases = (
            ('string', 'cmotive_sys_io_print((Char*)Null);'),
            ('read-buffer', 'cmotive_sys_memory_compare((Char*)Null,"x",1);'),
            ('write-buffer', 'cmotive_sys_memory_set((Char*)Null,0,1);'),
            ('integer-reference', 'cmotive_sys_math_frexp_value(8.0,(I32*)Null);'),
            ('number-reference', 'cmotive_sys_math_modf(1.5,(Double*)Null);'),
            ('typed-variable', 'data:Char*=Null; cmotive_sys_memory_compare(data,"x",1);'),
        )
        for name, operation in cases:
            with self.subTest(argument=name):
                result = self.run_source("I32 main(){" + operation + " Return 0;}", code=1)
                self.assertIn("host service requires a bounded managed array", result.stderr)
                self.assertNotIn("pointer outside managed allocation", result.stderr)

    def test_host_preflight_preserves_nonnull_lifetime_and_pointer_bounds(self):
        cases = (
            ('deleted-buffer', 'data:Char*=New Char[2]; Delete data; cmotive_sys_memory_set(data,0,1);',
             'use after Delete'),
            ('deleted-reference', 'value:I32*=New I32[1]; Delete value; cmotive_sys_math_frexp_value(8.0,value);',
             'use after Delete'),
            ('out-of-range', 'data:Char[1]; cmotive_sys_memory_set(data+2,0,0);',
             'pointer outside managed allocation'),
            ('null-arithmetic', 'data:Char*=Null; delta:Int=0; shifted:Char*=data+delta;',
             'pointer outside managed allocation'),
            ('null-dereference', 'data:Char*=Null; value:Char=data[0];',
             'pointer outside managed allocation'),
        )
        for name, operation, diagnostic in cases:
            with self.subTest(pointer=name):
                result = self.run_source("I32 main(){" + operation + " Return 0;}", code=1)
                self.assertIn(diagnostic, result.stderr)

    def test_valid_host_ranges_references_and_null_free_are_preserved(self):
        self.run_source('''I32 main(){
data:Char[4]={'A','x','y','D'};
If(cmotive_sys_memory_set(data+1,'B',2)!=2){Return 1;}
If(cmotive_sys_memory_compare(data,"ABBD",4)!=0){Return 2;}
If(cmotive_sys_memory_set(data+4,0,0)!=0){Return 3;}
exponent:I32=0; integral:Double=0;
If(cmotive_sys_math_frexp_value(8.0,&exponent)!=0.5 || exponent!=4){Return 4;}
If(cmotive_sys_math_modf(3.5,&integral)!=0.5 || integral!=3.0){Return 5;}
cmotive_sys_string_free((Char*)Null);
cmotive_sys_io_println("valid host ranges"); Return 0;
}''', stdout="valid host ranges\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
