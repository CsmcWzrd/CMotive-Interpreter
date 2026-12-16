#!/usr/bin/env python3
"""Execute archived source forms and independently test their managed contracts.

Original example bodies are read unchanged from the pinned frontend archive;
only the interpreter's mandatory source markers are added.  Other cases exercise
behavior the original examples merely declared, including module boundaries and
observable failures rather than check-only parser acceptance.
"""
import lzma
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get('CMOTIVE_BCC', os.environ.get(
    'CMOTIVE_TEST_BCC', ROOT / 'bin/CMotiveBCC')))
VM = Path(os.environ.get('CMOTIVE_VM', os.environ.get(
    'CMOTIVE_TEST_VM', ROOT / 'bin/CMotive')))


def interfaces(path):
    """Read compiler metadata using Python's independent XZ/container reader."""
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    raw = decoder.decompress(path.read_bytes())
    if not decoder.eof or any(decoder.unused_data) or raw[:8] != b'CMEXZ002':
        raise AssertionError('invalid archive envelope')
    count = struct.unpack_from('<I', raw, 16)[0]
    offset, result = 4096, []
    for _ in range(count):
        _, _, _, length, bytecode_padding, metadata_padding = struct.unpack_from(
            '<IIQQQQ', raw, offset)
        offset += 4096
        result.append(raw[offset:offset + length].decode('utf-8'))
        offset += metadata_padding + bytecode_padding
    if offset != len(raw):
        raise AssertionError('invalid archive dimensions')
    return '\n'.join(result)


class LegacyCompatibility(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cmotive-legacy-')
        self.root = Path(self.temp.name)
        self.serial = 0

    def tearDown(self):
        self.temp.cleanup()

    def build(self, body, *, library=False, links=(), include=False):
        self.serial += 1
        name = 'legacy' + str(self.serial)
        source, output = self.root / (name + '.CMOT'), self.root / (name + '.exz')
        if isinstance(body, str):
            body = body.encode('utf-8')
        source.write_bytes(b'#####CMotive\n' + body + b'\n#####CMotive-End\n')
        command = [str(BCC), str(source), '--module', name, '-o', str(output)]
        if library:
            command.append('--library')
        if include:
            command += ['-I', str(ROOT / 'stdlib/include')]
        for link in links:
            command += ['--link', str(link)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=90)
        return result, output

    def execute(self, body, *, expected='', library=False, links=(), include=False):
        result, output = self.build(body, library=library, links=links, include=include)
        self.assertEqual(result.returncode, 0, result.stderr)
        if library:
            return output
        run = subprocess.run([str(VM), str(output)], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, expected)
        return output

    def rejected(self, body, diagnostic, *, links=()):
        result, output = self.build(body, links=links)
        self.assertGreater(result.returncode, 0, result.stderr)
        self.assertIn(diagnostic, result.stderr)
        self.assertFalse(output.exists())

    def runtime_rejected(self, body, diagnostic):
        result, output = self.build(body)
        self.assertEqual(result.returncode, 0, result.stderr)
        run = subprocess.run([str(VM), str(output)], capture_output=True, text=True, timeout=30)
        self.assertGreater(run.returncode, 0, run.stderr)
        self.assertIn(diagnostic, run.stderr)

    def test_unchanged_archived_examples(self):
        examples = {
            '025_dynamic_type.CMOT': 'CMOTIVE_EX025_DYNAMIC_TYPE\n',
            '026_struct_keyword_type.CMOT': 'CMOTIVE_EX026_STRUCT_KEYWORD_TYPE\n',
            '092_nested_class.CMOT': 'CMOTIVE_EX092_NESTED_CLASS\n',
            '094_new_delete_generic.CMOT': 'CMOTIVE_EX094_NEW_DELETE_GENERIC\n',
            '097_out_of_class_method.CMOT': 'CMOTIVE_EX097_OUT_OF_CLASS_METHOD\n',
        }
        with zipfile.ZipFile(ROOT / 'vendor/cmotive-frontend-0.3.0-source.zip') as archive:
            for name, stdout in examples.items():
                with self.subTest(example=name):
                    body = archive.read('cmotive-0.3.0-selfhost/examples/' + name)
                    self.execute(body, expected=stdout, include=True)

    def test_opaque_aliases_preserve_references_in_all_declaration_positions(self):
        self.execute('''
stored : Dynamic = Null;
Type Echo value:Dynamic () { Return value; }
Class Box { Public { value:Type; Void Store input:Dynamic(){value=input;} } };
Fptr Dynamic Callback argument:Type ();
I32 main(){
 n:Int=41; p:Dynamic=&n; q:Type=Echo(p); r:Void*=q;
 If(!p || q!=r || Sizeof(Dynamic)!=Sizeof(Void*) || Sizeof(Type)!=Sizeof(Void*)){Return 1;}
 holder:Box; holder.Store(q); stored=holder.value;
 callback:Callback=Echo;
 slots:Type[3]={Null,p,callback(stored)};
 address:Dynamic*=&q;
 If(slots[0]!=Null || slots[1]!=p || *address!=p){Return 2;}
 *((Int*)slots[2])=42;
 Return n==42 && (Dynamic)r==(Type)p ? 0:3;
}''')

    def test_opaque_aliases_have_one_overload_and_template_identity(self):
        self.execute('''
Template T:Type Class Box { Public { value:T; T Get(){Return value;} } };
I32 Pick value:Dynamic(){Return value==Null?7:9;}
I32 main(){a:Box<Dynamic>;b:Box<Type>;c:Box<Void*>;
 a.value=Null;b=a;c=b;Return Pick(c.Get())==7?0:1;}''')
        for alias in ['Dynamic', 'Type']:
            with self.subTest(alias=alias):
                self.rejected(f'I32 F p:{alias}(){{Return 1;}} '
                              'I32 F p:Void*(){Return 2;} I32 main(){Return 0;}',
                              'duplicate definition')

    def test_opaque_aliases_reject_native_addresses_and_const_discard(self):
        for alias in ['Dynamic', 'Type']:
            with self.subTest(alias=alias):
                self.rejected(f'I32 main(){{p:{alias}=({alias})1234;Return 0;}}',
                              'integer-to-pointer conversion is forbidden')
                self.rejected(f'I32 main(){{p:{alias}=Null;n:Int=(Int)p;Return 0;}}',
                              'pointer-to-number conversion is forbidden')
                self.rejected(f'I32 main(){{n:Const Int=9;p:Const {alias}=&n;'
                              f'q:{alias}=p;Return 0;}}', 'discards Const qualification')
        self.execute('''I32 main(){n:Const Int=42;p:Const Dynamic=&n;
 q:Const Type=p;Return *((Const Int*)q)==42?0:1;}''')

    def test_opaque_aliases_and_dynamic_struct_coexist(self):
        self.execute('''Dynamic Struct Record { I32 value; };
Dynamic Opaque value:Type(){Return value;}
I32 main(){r:Record;r.value=19;Record Expand { I32 extra; };
 r.extra=23;p:Dynamic=&r;q:Record*=(Record*)Opaque(p);
 Return q.value+q.extra==42?0:1;}''')

    def test_nested_classes_are_flat_independent_types_with_lifetimes(self):
        self.execute('''Package Flat;
trace:Int=0;
Class Outer { Private {
 Class Inner { Public {
  Class Leaf { Public { value:Int=5; Block } };
  value:Int=7; Block
  Inner(){trace=trace*10+1;} ~Inner(){trace=trace*10+3;}
  Int Read(){Return value;}
 }};
} Public {
 value:Int=11; Block
 Outer(){trace=trace*10+2;} ~Outer(){trace=trace*10+4;}
}};
I32 main(){
 {a:Inner;b:Outer;c:Leaf;
  If(a.Read()!=7 || b.value!=11 || c.value!=5 || trace!=12){Return 1;}
 }
 Return trace==1243?0:2;
}''')

    def test_nested_classes_share_package_names_without_lexical_privileges(self):
        self.execute('''Package First { Class Outer { Class Inner { Public { Int Value(){Return 1;} } }; }; }
Package Second { Class Outer { Class Inner { Public { Int Value(){Return 2;} } }; }; }
I32 main(){a:First::Inner;b:Second::Inner;Return a.Value()+b.Value()==3?0:1;}''')
        self.rejected('Class A { Class Item {}; }; Class B { Class Item {}; }; '
                      'I32 main(){Return 0;}', "duplicate class 'Item'")
        self.rejected('Class A { Class Item {}; }; Class Item {}; I32 main(){Return 0;}',
                      "duplicate class 'Item'")
        self.rejected('Class Outer { Class Inner {}; }; I32 main(){x:Outer::Inner;Return 0;}',
                      'unknown type')
        self.rejected('''Class Outer { Private { secret:Int=42; Block }
 Public { Class Inner { Public { Int Read x:Outer*(){Return x.secret;} } }; }
};I32 main(){Return 0;}''', "member 'Outer.secret' is not accessible")

    def test_untyped_new_is_zeroed_one_byte_managed_storage(self):
        self.execute('''Type Allocate(){Return New();}
I32 main(){
 For(i:Int=0;i<128;i++){
  storage:Dynamic=Allocate();alias:Void*=storage;byte:Uchar*=(Uchar*)alias;
  If(byte[0]!=0 || !storage){Return 1;}
  byte[0]=(Uchar)(i+128);If(byte[0]!=i+128){Return 2;}
  Delete storage;
 }
 empty:Type=Null;Delete empty;Delete Null;Return 0;
}''')

    def test_untyped_new_rejects_arguments(self):
        for arguments in ['1', '1,2', 'Null', 'New()']:
            with self.subTest(arguments=arguments):
                self.rejected(f'I32 main(){{p:Void*=New({arguments});Return 0;}}',
                              'untyped New() takes no arguments')

    def test_untyped_new_enforces_bounds_ownership_and_alias_lifetime(self):
        cases = [
            ('p:Void*=New();b:Char*=(Char*)p;Return b[1];', 'array read out of bounds'),
            ('p:Void*=New();b:Char*=(Char*)p;b[1]=1;Return 0;', 'array write out of bounds'),
            ('p:Void*=New();b:Char*=(Char*)p;Return b[-1];', 'pointer outside managed allocation'),
            ('p:Void*=New();q:Type=p;Delete p;Delete q;Return 0;', 'use after Delete'),
            ('p:Void*=New();q:Char*=(Char*)p;Delete p;Return q[0];', 'use after Delete'),
            ('p:Void*=New();q:Char*=(Char*)p;Delete(q+1);Return 0;', 'Delete requires the base'),
            ('data:Char[1]={0};p:Dynamic=data;Delete p;Return 0;', 'Delete requires the base'),
        ]
        for body, diagnostic in cases:
            with self.subTest(body=body):
                self.runtime_rejected('I32 main(){' + body + '}', diagnostic)

    def test_out_of_class_methods_use_instance_state_and_typed_overloads(self):
        self.execute('''Package Methods;
Class Item { Private { value:Int=0; Block } };
$Item Int Store input:Int(){value=input;Return value;}
$Item Int Store input:Double(){value=(Int)input+1;Return value;}
$Item Int Read(){Return value;}
$Item Item* Self(){Return &This;}
I32 main(){a:Item;b:Item;
 If(a.Store((Int)41)!=41 || b.Store(7.0)!=8){Return 1;}
 If(a.Self()!=&a || a.Read()!=41 || b.Read()!=8){Return 2;}
 Return 0;
}''')

    def test_out_of_class_definitions_preserve_declared_visibility_and_defaults(self):
        declaration = '''Package Methods;
defaultValue:Int=42;
Class Item { Private { Int Hidden(); }
 Public { Int Read x:Int=defaultValue(); Int PublicRead(); }
};
$Item Int Hidden(){Return 7;}
$Item Int Read renamed:Int(){Return renamed;}
$Item Int PublicRead(){Return Hidden();}
'''
        self.execute(declaration + '''I32 main(){a:Item;defaultValue:Int=1;
 Return a.Read()==42 && a.Read(9)==9 && a.PublicRead()==7?0:1;}''')
        self.rejected(declaration + 'I32 main(){a:Item;Return a.Hidden();}',
                      "member 'Item.Hidden' is not accessible")

    def test_out_of_class_definitions_preserve_virtual_dispatch(self):
        self.execute('''Class Base { Public { Overridable Int Value(); } };
Class Child Inherits Base Public { Public { Overridable Int Value(); } };
$Base Int Value(){Return 1;}
$Child Int Value(){Return 42;}
I32 main(){d:Child;b:Base*=&d;Return b.Value()==42?0:1;}''')

    def test_qualified_owner_restores_caller_package(self):
        self.execute('''Package Model { Class Item { Public { value:Int=41; Block } }; }
Package Caller;
Static Inline Register $Model::Item Int Increment(){value++;Return value;}
Int Local(){Return 7;}
I32 main(){x:Model::Item;Return x.Increment()==42 && Caller::Local()==7?0:1;}''')

    def test_out_of_class_definition_errors_are_explicit(self):
        cases = [
            ('$Missing Int Read(){Return 1;} I32 main(){Return 0;}', 'unknown out-of-class method owner'),
            ('Class A{};$A Int Read();I32 main(){Return 0;}', 'out-of-class method requires a definition'),
            ('Class A{};$A Int Read(){Return 1;}$A Int Read(){Return 2;}I32 main(){Return 0;}', 'duplicate definition'),
            ('Class A{Public{Int Read();}};$A Double Read(){Return 2.0;}I32 main(){Return 0;}', 'conflicting declaration'),
            ('Class A{Public{Int Read x:Int=1();}};$A Int Read x:Int=2(){Return x;}I32 main(){Return 0;}', 'repeats default arguments'),
            ('Class A{Public{Overridable Int Read()=0;}};$A Int Read(){Return 1;}I32 main(){Return 0;}', 'pure Overridable method'),
            ('Class A{Public{$A Int Read(){Return 1;}}};I32 main(){Return 0;}', 'must be declared at package scope'),
            ('Class A{};$A Int Other::Read(){Return 1;}I32 main(){Return 0;}', 'method name must be unqualified'),
        ]
        for body, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                self.rejected(body, diagnostic)

    def test_legacy_forms_export_canonical_metadata_and_execute_without_headers(self):
        library = self.execute('''Package Legacy;
Class Outer { Private { Class Inner { Public { value:Int=41; Block } }; } };
$Inner Int Next(){value++;Return value;}
Type Allocate(){Return New();}
Dynamic Echo value:Type(){Return value;}
Void Release value:Dynamic(){Delete value;}
Template T:Type Class Holder { Public { value:T; T Get(){Return value;} } };
''', library=True)
        metadata = interfaces(library)
        self.assertIn('Class Outer', metadata)
        self.assertIn('Class Inner', metadata)
        self.assertNotIn('Outer::Inner', metadata)
        self.assertNotIn('$Inner', metadata)
        self.assertNotIn('Dynamic', metadata)
        self.assertRegex(metadata, r'Void\s*\*\s+Allocate')
        self.assertRegex(metadata, r'Void\s*\*\s+Echo')
        self.execute('''I32 main(){x:Legacy::Inner;
 p:Type=Legacy::Allocate();h:Legacy::Holder<Dynamic>;h.value=Legacy::Echo(p);
 bytes:Uchar*=(Uchar*)h.Get();bytes[0]=255;
 If(bytes[0]!=255 || x.Next()!=42){Return 1;}
 Legacy::Release(p);Return 0;}''', links=[library])

    def test_imported_class_cannot_be_redefined_by_dollar_syntax(self):
        library = self.execute('Package Lib;Class Item{Public{Int Value(){Return 42;}}};',
                               library=True)
        before = library.read_bytes()
        self.rejected('$Lib::Item Int Other(){Return 7;}I32 main(){Return 0;}',
                      'cannot define methods of an imported class', links=[library])
        self.assertEqual(library.read_bytes(), before)
        self.execute('I32 main(){x:Lib::Item;Return x.Value()==42?0:1;}', links=[library])

    def test_out_of_class_virtual_defaults_and_access_survive_import(self):
        library = self.execute('''Package Library;
seed:Int=40;
Class Base { Protected { Int Compute original:Int=seed(); }
 Public { Overridable Int Value(); }
};
Class Child Inherits Base Public { Public { Overridable Int Value(); } };
$Base Int Compute renamed:Int(){Return renamed+2;}
$Base Int Value(){Return Compute();}
$Child Int Value(){Return Compute()+1;}
''', library=True)
        self.execute('''I32 main(){value:Library::Child;base:Library::Base*=&value;
 Return base.Value()==43?0:1;}''', links=[library])
        self.rejected('I32 main(){value:Library::Child;Return value.Compute();}',
                      'is not accessible', links=[library])


if __name__ == '__main__':
    unittest.main()
