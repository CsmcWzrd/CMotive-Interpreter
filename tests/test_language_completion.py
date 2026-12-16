"""Executed language completion regressions; all outputs use the real Parrot VM."""
from pathlib import Path
from decimal import Decimal, localcontext
from fractions import Fraction
import json
import math
import os
import random
import re
import struct
import subprocess
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get('CMOTIVE_BCC', ROOT / 'bin/CMotiveBCC'))
VM = Path(os.environ.get('CMOTIVE_VM', ROOT / 'bin/CMotive'))


class LanguageCompletion(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cmotive-language-')
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def build(self, text, name='main', library=False, links=(), includes=()):
        name = name + str(len(list(self.root.glob('*.CMOT'))))
        source, output = self.root / (name + '.CMOT'), self.root / (name + '.exz')
        source.write_text('#####CMotive\n' + text + '\n#####CMotive-End\n')
        command = [str(BCC), str(source), '-o', str(output)]
        if library:
            command += ['--library']
        for link in links:
            command += ['--link', str(link)]
        for include in includes:
            command += ['-I', str(include)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        return result, output

    def run_source(self, text, stdout='', code=0):
        result, output = self.build(text)
        self.assertEqual(result.returncode, 0, result.stderr)
        run = subprocess.run([str(VM), str(output)], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, code, run.stderr)
        self.assertEqual(run.stdout, stdout)

    def rejected(self, text, diagnostic):
        result, output = self.build(text)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(diagnostic, result.stderr)
        self.assertFalse(output.exists())

    def test_numeric_overloads_and_aliases(self):
        self.run_source('''
I32 Pick x:I32 () {Return 1;}
I32 Pick x:Double () {Return 2;}
I32 Pick x:I64 () {Return 3;}
I32 Pick x:Float () {Return 4;}
I32 main(){
 If(Pick((Int32)7)!=1 || Pick(7.0)!=2 || Pick((Int)7)!=3 || Pick((Float)7)!=4){Return 1;}
 Return Pick((Char)7)==1 ? 0:2;
}''')
        self.rejected('I32 F x:I32(){Return 1;} I32 F x:Int32(){Return 2;} I32 main(){Return 0;}', 'duplicate definition')

    def test_cross_argument_ambiguity(self):
        self.rejected('''I32 F a:I32 b:Double(){Return 1;} I32 F a:Double b:I32(){Return 2;}
I32 main(){Return F(1,2);}''', 'ambiguous overload')

    def test_method_and_constructor_overloads(self):
        self.run_source('''
Class Base{Public{I32 V x:I32(){Return 9;}}};
Class Item Inherits Base Public{Public{
 n:I32; Item x:I32(){n=1;} Item x:Double(){n=2;}
 I32 V x:Double(){Return 8;}
 I32 Kind(){Return n;}
}};
I32 main(){a:Item*=New Item(1);b:Item*=New Item(1.0);
 result:I32=a.Kind()==1 && b.Kind()==2 && a.V(7)==9 && a.V(7.0)==8 ? 0:1;
 Delete a;Delete b;Return result;}''')

    def test_pointer_overload_and_static_type(self):
        self.run_source('''
Class B{}; Class D Inherits B Public{};
I32 Pick x:B*(){Return 1;} I32 Pick x:D*(){Return 2;}
I32 main(){d:D; b:B*=&d; Return Pick(b)==1 && Pick(&d)==2 ? 0:1;}''')
        self.rejected('I32 F x:I32*(){Return 1;} I32 F x:Double*(){Return 2;} I32 main(){Return F(Null);}', 'ambiguous overload')

    def test_default_arguments_and_callee_scope(self):
        self.run_source('''
Scale:I32=5;
I32 F a:I32 b:I32=Scale(){Return a*b;}
Class Item{Public{n:I32; Item x:I32=7(){n=x;} I32 Get(){Return n;}}};
I32 main(){Scale:I32=99; item:Item; Return F(3)==15 && F(3,4)==12 && item.Get()==7 ? 0:1;}''')
        self.rejected('I32 F a:I32=3 b:I32(){Return a+b;} I32 main(){Return 0;}', 'required parameter follows default')

    def test_overloads_and_defaults_across_archive(self):
        result, lib = self.build('''Package Lib;
I32 F x:I32 y:I32=6(){Return x*y;}
I32 F x:Double(){Return 17;}''', name='library', library=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        result, app = self.build('I32 main(){Return Lib::F(7)==42 && Lib::F(2.0)==17 ? 0:1;}', links=[lib])
        self.assertEqual(result.returncode, 0, result.stderr)
        run = subprocess.run([str(VM), str(app)], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_float32_conversion_oracle(self):
        rng = random.Random(0x464C4F4154)
        values = [16777217.0,16777219.0,-16777217.0,2.0**-150,3*2.0**-150,2.0**-149,
                  2.0**-126,2.0**-126-2.0**-150,math.nextafter(2.0**-126,0),0.1,-0.1,
                  3.4028234663852886e38]
        for _ in range(80):
            values.append(math.ldexp(rng.uniform(-2,2),rng.randrange(-155,126)))
        checks=[]
        for i,value in enumerate(values):
            oracle=struct.unpack('>f',struct.pack('>f',value))[0]
            checks.append(f'x{i}:Float={value!r}; If((Double)x{i}!={oracle!r}){{Return {i+1};}}')
        self.run_source('I32 main(){'+''.join(checks)+'Return 0;}')

    def test_float32_integer_conversion_no_double_rounding(self):
        cases=[]
        for shift in range(30,41):
            midpoint=(1<<63)+(1<<shift)
            for delta in [-1,0,1]:
                value=midpoint+delta
                # Independent integer rounding: retain 24 significant bits.
                removed=value.bit_length()-24
                high,low=divmod(value,1<<removed)
                half=1<<(removed-1)
                rounded=(high+(low>half or (low==half and high&1)))<<removed
                cases.append((value,rounded))
        checks=[]
        for i,(value,expected) in enumerate(cases):
            checks.append(f'x{i}:Float=(U64){value}; If((Double)x{i}!={float(expected)!r}){{Return {i+1};}}')
        self.run_source('I32 main(){'+''.join(checks)+'Return 0;}')

    def test_float32_arithmetic_and_function_boundary(self):
        self.run_source('''
Float Add a:Float b:Float(){Return a+b;}
I32 main(){a:Float=16777216.0; b:Float=1.0; c:Float=3.0;
 Return a+b==16777216.0 && a+c==16777220.0 && Add(a,b)==16777216.0 && a+1.0==16777217.0 ? 0:1;}''')

    def test_const_values_and_qualified_pointers(self):
        self.run_source('''I32 Read p:Const I32*(){Return *p;}
I32 main(){a:Const I32=42;p:Const I32*=&a;b:I32=Read(p);Return b==42?0:1;}''')
        self.rejected('I32 main(){a:Const I32=1;a=2;Return 0;}', 'Const-qualified')
        self.rejected('I32 main(){a:Const I32=1;p:I32*=&a;Return 0;}', 'discards Const')
        self.rejected('I32 main(){a:I32=1;p:Const I32*=&a;*p=2;Return 0;}', 'Const-qualified')
        self.rejected('I32 main(){a:I32=1;p:I32* Const=&a;p=Null;Return 0;}', 'Const-qualified')

    def test_virtual_dispatch_and_dynamic_destruction(self):
        self.run_source("""
Destroyed:I32=0;
Class Base{Public{Base(){} Overridable I32 Value(){Return 1;} ~Base(){Destroyed+=1;}}};
Class Mid Inherits Base Public{Public{I32 Value(){Return 7;}}};
Class Derived Inherits Mid Public{Public{I32 Value(){Return 9;} ~Derived(){Destroyed+=10;}}};
I32 Read b:Base*(){Return b.Value();}
I32 main(){b:Base*=New Derived();n:I32=Read(b);Delete b;Return n==9 && Destroyed==11?0:1;}
""")

    def test_abstract_class_and_pure_overrides(self):
        self.run_source("""
Class Abstract{Public{Overridable I32 Value()=0;}};
Class Concrete Inherits Abstract Public{Public{I32 Value(){Return 42;}}};
I32 main(){a:Abstract*=New Concrete();n:I32=a.Value();Delete a;Return n==42?0:1;}
""")
        self.rejected('Class A{Public{Overridable I32 V()=0;}};I32 main(){a:A;Return 0;}', 'abstract class')
        self.rejected('Class A{Public{Overridable I32 V(){Return 1;}}};Class B Inherits A Public{Public{Double V(){Return 2.0;}}};I32 main(){Return 0;}', 'overriding return type')

    def test_virtual_calls_during_construction_and_destruction(self):
        self.run_source("""
Order:I32=0;
Class B{Public{B(){Order=Order*10+V();}~B(){Order=Order*10+V();}Overridable I32 V(){Return 1;}}};
Class D Inherits B Public{Public{D(){Order=Order*10+V();}~D(){Order=Order*10+V();}I32 V(){Return 2;}}};
I32 main(){p:B*=New D();Delete p;Return Order==1221?0:1;}
""")

    def test_virtual_cross_archive(self):
        result, lib=self.build('Package Types; Class Base{Public{Overridable I32 Value()=0;}}; I32 Read p:Base*(){Return p.Value();}', name='abstract',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('Class D Inherits Types::Base Public{Public{I32 Value(){Return 42;}}};I32 main(){d:D;Return Types::Read(&d)==42?0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_enum_constants_switch_fallthrough_and_default(self):
        self.run_source("""
Enum Mode{First=-2,Second,Third=1<<3,Fourth=Third+1};
I32 Pick m:Mode(){Return 1;} I32 Pick m:I32(){Return 2;}
I32 Select m:Mode(){n:I32=0;Switch(m){Case First:n=3;Case Second:n+=4;Break;Case Third:Return 8;Default:n=9;}Return n;}
I32 main(){m:Mode=Mode::First;a:I32[Third+1];Return Select(m)==7 && Select(Second)==4 && Select(Third)==8 && Select(Fourth)==9 && Pick(m)==1 && Pick(m+1)==2?0:1;}
""")

    def test_switch_continue_and_destructor_cleanup(self):
        self.run_source("""
Destroyed:I32=0; Class G{Public{~G(){Destroyed++;}}};
I32 main(){sum:I32=0;For(i:I32=0;i<5;i++){Switch(i){Case 1:{g:G;Continue;}Case 3:{g:G;Break;}Default:sum+=i;}}Return sum==6 && Destroyed==2?0:1;}
""")
        self.rejected('I32 main(){Switch(1){Case 1:Break;Case 1:Break;}Return 0;}', 'duplicate Case')
        self.rejected('I32 main(){Switch(1){Default:Break;Default:Break;}Return 0;}', 'duplicate Default')
        self.rejected('I32 main(){n:I32=1;Switch(n){Case n:Break;}Return 0;}', 'not an integer constant')

    def test_enum_interface_and_const_extent(self):
        result,lib=self.build('Package E;Enum Mode{Small=2,Large=Small*4};I32 Size m:Mode(){Return m;}',name='enum',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('N:Const I32=3;I32 main(){a:I32[N+1];a[3]=7;Return E::Size(E::Mode::Large)==8 && a[3]==7?0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_dynamic_scalar_arrays_and_all_aliases(self):
        self.run_source("""
I32 main(){n:I32=5;p:I32*=New I32[n];p[4]=42;q:I32*=p+4;v:I32=*q;
Delete p;f:Float*=New Float(16777217.0);ok:I32=*f==16777216.0;Delete f;
Return v==42 && ok?0:1;}
""")
        self.run_source('I32 main(){p:I32*=New I32[2];q:I32*=p+1;Delete p;Return *q;}',code=1)
        self.run_source('I32 main(){p:I32*=New I32[2];Delete (p+1);Return 0;}',code=1)
        self.run_source('I32 main(){p:I32*=New I32[2];Delete p;Delete p;Return 0;}',code=1)
        self.run_source('I32 main(){n:I32=-1;p:I32*=New I32[n];Return 0;}',code=1)
        self.run_source('I32 main(){p:I32[2];Delete p;Return 0;}',code=1)

    def test_fptr_overload_reference_indirect_and_return(self):
        self.run_source("""
Fptr I32 Callback x:I32();Fptr I32 EquivalentAlias x:Int32();
I32 F x:I32(){Return x+1;}I32 F x:Double(){Return 99;}
I32 G x:I32(){Return x+2;}
I32 Invoke cb:Callback x:I32(){Return cb(x);}
Callback Get(){Return F;}
I32 main(){cb:Callback=&F;other:EquivalentAlias=cb;
Return cb(41)==42 && Invoke(F,4)==5 && Get()(6)==7 && cb!=G && other==cb?0:1;}
""")

    def test_fptr_null_signature_and_opaque_round_trip(self):
        self.run_source('Fptr I32 Callback x:I32();I32 main(){cb:Callback=Null;Return cb(1);}',code=1)
        self.rejected('Fptr I32 Callback x:I32();Double F x:Double(){Return x;}I32 main(){cb:Callback=F;Return 0;}', 'no function matches Fptr')
        self.run_source('Fptr I32 Callback x:I32();I32 F x:I32(){Return x+1;}I32 main(){p:Void*=(Void*)F;cb:Callback=(Callback)p;Return cb(41)==42?0:1;}')
        self.run_source('Fptr I32 Callback x:I32();Double F x:Double(){Return x;}I32 main(){p:Void*=(Void*)F;cb:Callback=(Callback)p;Return 0;}',code=1)

    def test_fptr_reference_across_archive_and_array(self):
        result,lib=self.build('Package Lib;Fptr I32 Callback x:I32();I32 Next x:I32(){Return x+1;}Callback Get(){Return Next;}',name='callbacks',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('I32 main(){cb:Lib::Callback=Lib::Next;items:Lib::Callback[2]={cb,Lib::Get()};Return items[0](40)==41 && items[1](41)==42 ? 0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_automatic_accessors_public_snapshot_and_block(self):
        self.run_source("""
Class AutoData{Public{value:I32=0;other:Int=0;hidden:I32=9;Block AutoData(){}}};
I32 main(){a:AutoData;a.Set@value(41);a.Set@other((Int)1);
data:StartPackage__AutoData__PublicData=a.Getall();a.Setall(2,3);
If(data.value!=41 || a.Get@value()!=2){Return 1;}a.Setall(data);
Return a.Get@value()==41 && a.Get@other()==1?0:2;}
""")
        self.rejected('Class A{Public{x:I32;Block}};I32 main(){a:A;Return a.Get@x();}', 'accessor is unavailable')
        self.rejected('Class A{Private{x:I32;}};I32 main(){a:A;Return a.Get@x();}', 'accessor is unavailable')

    def test_accessor_and_qualified_metadata_across_archive(self):
        result,lib=self.build('Package Lib;Class A{Public{x:I32=9;hidden:I32;Block}};',name='accessors',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('I32 main(){a:Lib::A;a.Set@x(42);data:Lib::Lib__A__PublicData=a.Getall();Return data.x==42?0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_float32_inf_nan_signed_zero_and_underflow(self):
        self.run_source("""
I32 main(){inf:Float=3.4028236e38;nan:Float=inf-inf;zero:Float=-0.0;under:Float=-7.006492321624085e-46;
Return inf>3.4028234663852886e38 && nan!=nan && (Boolean)nan &&
cmotive_sys_math_copysign(1.0,(Double)zero)<0.0 && cmotive_sys_math_copysign(1.0,(Double)under)<0.0?0:1;}
""")
        self.run_source('I32 main(){x:Float=3.4028236e38;Return (I32)x;}',code=1)

    def test_multilevel_const_and_default_function_call(self):
        self.rejected('I32 main(){p:I32*=Null;pp:I32**=&p;bad:Const I32**=pp;Return 0;}', 'multilevel Const')
        self.run_source('I32 Default(){Return 7;}I32 F x:I32=Default() (){Return x;}I32 main(){Return F()==7?0:1;}')

    def test_managed_tasks_interleave_and_legacy_callback(self):
        self.run_source("""
Fptr Void* Callback data:Void*();
Void* Worker data:Void*(){p:I32*=(I32*)data;For(i:I32=0;i<3;i++){p[0]+=1;cmotive_sys_thread_yield();}Return Null;}
I32 main(){a:I32[1]={0};cb:Callback=Worker;first:Void*=cmotive_sys_thread_start(cb,a);
second:Void*=cmotive_sys_thread_start((Void*)Worker,a);cmotive_sys_thread_join(first);cmotive_sys_thread_join(second);Return a[0]==6?0:1;}
""")

    def test_managed_tasks_reject_bad_callbacks_and_join_states(self):
        self.run_source('I32 main(){cmotive_sys_thread_start(Null,Null);Return 0;}',code=1)
        self.run_source('I32 Wrong(){Return 0;}I32 main(){cmotive_sys_thread_start((Void*)Wrong,Null);Return 0;}',code=1)
        prefix='Void* Worker data:Void*(){Return Null;} '
        self.run_source(prefix+'I32 main(){h:Void*=cmotive_sys_thread_start((Void*)Worker,Null);cmotive_sys_thread_join(h);cmotive_sys_thread_join(h);Return 0;}',code=1)
        self.run_source(prefix+'I32 main(){h:Void*=cmotive_sys_thread_start((Void*)Worker,Null);cmotive_sys_thread_detach(h);cmotive_sys_thread_join(h);Return 0;}',code=1)
        self.run_source('Void* Worker data:Void*(){cmotive_sys_thread_join(cmotive_sys_thread_current());Return Null;}I32 main(){h:Void*=cmotive_sys_thread_start((Void*)Worker,Null);cmotive_sys_thread_join(h);Return 0;}',code=1)

    def test_managed_task_exception_propagation_and_shutdown_drain(self):
        prefix='Void* Bad data:Void*(){p:I32[1];Return (Void*)p[3];}'
        # The callback itself compiles; its checked array access fails when run.
        self.run_source('Void* Bad data:Void*(){p:I32[1];v:I32=p[3];Return Null;}I32 main(){h:Void*=cmotive_sys_thread_start((Void*)Bad,Null);cmotive_sys_thread_join(h);Return 0;}',code=1)
        self.run_source('Void* Bad data:Void*(){p:I32[1];v:I32=p[3];Return Null;}I32 main(){h:Void*=cmotive_sys_thread_start((Void*)Bad,Null);cmotive_sys_thread_detach(h);Return 0;}',code=1)
        self.run_source('Void* Done data:Void*(){cmotive_sys_thread_yield();Println(42);Return Null;}I32 main(){h:Void*=cmotive_sys_thread_start((Void*)Done,Null);cmotive_sys_thread_detach(h);Return 0;}',stdout='42\n')


    def test_constructor_failure_cleans_completed_subobjects(self):
        leaf = """Trace:I64=0; Class Leaf{Public{id:I32;Leaf x:I32=1(){id=x;}~Leaf(){Trace=Trace*10+id;}}};"""
        self.run_source(leaf+"""
Class B{Public{first:Leaf=New Leaf(1);~B(){Trace=Trace*10+5;}}};
Class D Inherits B Public{Public{second:Leaf=New Leaf(3);D(){Throw 7;}~D(){Trace=Trace*10+9;}}};
I32 main(){Try{d:D;}Catch n:I32{If(n!=7){Return 1;}}Return Trace==351?0:2;}
""")
        self.run_source(leaf+"""
Class B{Public{first:Leaf=New Leaf(1);B(){Throw 8;}~B(){Trace=Trace*10+5;}}};
Class D Inherits B Public{Public{second:Leaf=New Leaf(3);~D(){Trace=Trace*10+9;}}};
I32 main(){Try{d:D;}Catch n:I32{If(n!=8){Return 1;}}Return Trace==1?0:2;}
""")
        self.run_source(leaf+"""
Class Bad{Public{inside:Leaf=New Leaf(4);Bad(){Throw 9;}~Bad(){Trace=Trace*10+8;}}};
Class B{Public{first:Leaf=New Leaf(1);~B(){Trace=Trace*10+5;}}};
Class D Inherits B Public{Public{second:Leaf=New Leaf(3);failed:Bad;~D(){Trace=Trace*10+9;}}};
I32 main(){Try{d:D;}Catch n:I32{If(n!=9){Return 1;}}Return Trace==4351?0:2;}
""")

    def test_exception_rethrow_and_cross_archive_constructor_failure(self):
        result,lib=self.build("""Package Lib;Trace:I32=0;
Class Field{Public{~Field(){Trace++;}}};Class Failing{Public{field:Field;Failing(){Throw 42;}~Failing(){Trace+=100;}}};
I32 Count(){Return Trace;}Void Run(){value:Failing;}""",library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build("""I32 main(){Try{Try{Lib::Run();}Catch n:I32{If(n!=42){Return 1;}Throw;}}
Catch n:I32{If(n!=42){Return 2;}}Return Lib::Count()==1?0:3;}""",links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_destructor_throw_during_unwind_is_terminal(self):
        result,output=self.build("""Class Bad{Public{~Bad(){Throw 2;}}};
I32 main(){Try{bad:Bad;Throw 1;}Catchall{Return 9;}Return 0;}""")
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(output)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,70,run.stderr)
        self.assertIn('destructor threw during exception unwinding',run.stderr)

    def test_template_classes_functions_nested_and_archive_metadata(self):
        generic="""Package Types{Template T:Type Class Box{Public{value:T;Void Set v:T(){value=v;}T Get(){Return value;}}};
Template T:Type T Identity value:T(){Return value;}}
"""
        self.run_source(generic+"""I32 main(){a:Types::Box<I32>;b:Types::Box<Double>;a.Set(42);b.Set(0.5);
Return a.Get()==42 && b.Get()==0.5 && Types::Identity<I32>(7)==7?0:1;}""")
        result,lib=self.build(generic,library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('I32 main(){a:Types::Box<I64>;a.Set(1234567890123);Return a.Get()==1234567890123?0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_operation_and_independent_class_value_storage(self):
        self.run_source("""Class Number{Public{value:I32;values:I32[2]={4,5};
I32 Operation + rhs:Number(){Return value+rhs.value;}}};
Void Mutate copy:Number(){copy.value=99;copy.values[0]=99;}
I32 main(){a:Number;a.value=7;b:Number=a;b.value=8;b.values[0]=6;
p:Number*=&a;Mutate(a);If(a.value!=7 || a.values[0]!=4 || a+b!=15){Return 1;}
a=b;Return p.value==8 && a.values[0]==6?0:2;}""")

    def test_scoped_packages_accessors_and_rotation(self):
        self.run_source("""Package App;Global value:I32=7;
Package Support{I32 value(){Return 99;}Class Data{Public{values:I32[2]={1,2};}}}
I32 Read(){Return value;}
I32 main(){data:Support::Data;snapshot:Support__Data__PublicData=data.Getall();snapshot.values[0]=9;
If(data.values[0]!=1 || App::Read()!=7 || Support::value()!=99){Return 1;}
a:U64=2;a>>>=2;Return a==9223372036854775808 && (a<<<2)==2?0:2;}""")

    def test_large_literal_array_compilation_uses_bounded_registers(self):
        values=[(index*997)%65521 for index in range(10000)]
        source='I32 main(){table:I32[10000]={'+','.join(map(str,values))+'};sum:I64=0;For(i:I32=0;i<10000;i++){sum+=table[i];}Return sum=='+str(sum(values))+'?0:1;}'
        started=time.monotonic()
        result,output=self.build(source)
        duration=time.monotonic()-started
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertLess(duration,30.0,'10,000-literal compilation exceeded the regression budget')
        run=subprocess.run([str(VM),str(output)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)


    def test_target_hit_direct_sender_object_and_virtual_dispatch(self):
        self.run_source("""Value:I32=0;
Hit :90000 Void Add x:I32 y:I32(){Value+=x+y;}
Hit Sender:7000 Void Set x:I32(){Value=x;}
Class Base{Public{Hit :1234 Overridable Void Add x:I32 y:I32(){Value+=x+y;}}};
Class Derived Inherits Base Public{Public{Void Add x:I32 y:I32(){Value+=x*y;}}};
I32 main(){Target ::1,2:90000;If(Value!=3){Return 1;}Target Sender::8:7000;
d:Derived;p:Base*=&d;Target :p:3,4:1234;Return Value==20?0:2;}""")
        self.rejected('I32 main(){Target ::1:9;Return 0;}','no compatible Hit')
        self.rejected('Hit :9 Void A x:I32(){}Hit :9 Void B x:I32(){}I32 main(){Target ::1:9;Return 0;}','ambiguous Hit')
        self.rejected('Class A{Private{Hit :9 Void F x:I32(){}}};I32 main(){a:A;Target :a:1:9;Return 0;}','not accessible')

    def test_hit_metadata_across_archive(self):
        result,lib=self.build('Package Lib;Value:I32=0;Hit Tag:9 Void Add x:I32(){Value+=x;}I32 Get(){Return Value;}',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('I32 main(){Target Tag::42:9;Return Lib::Get()==42?0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_dynamic_expand_layout_and_archive_boundary(self):
        self.run_source("""Dynamic Struct Item{Int16 first;Int32 second;};
I32 main(){before:Item;Item Expand{Uint16 third;Double fourth;};
before.first=1;before.second=2;before.third=3;before.fourth=4.0;
Return before.first+before.second+before.third==6 && before.fourth==4.0?0:1;}""")
        self.rejected('Dynamic Struct A{I32 x;};I32 main(){A Expand{I32 x;};Return 0;}','duplicate Dynamic field')
        self.rejected('Class A{};I32 main(){A Expand{I32 x;};Return 0;}','declared Dynamic Struct')
        result,lib=self.build('Package Lib;Dynamic Struct A{I32 value;};',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('I32 main(){a:Lib::A;a.value=42;Return a.value==42?0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_global_declarations_in_functions_are_single_global_storage(self):
        self.run_source('Global g:I32=1;Void Bump(){Global inside:I32=3;methodStyle:Global I32=4;inside++;methodStyle++;}I32 main(){Bump();Bump();Return g==1 && inside==5 && methodStyle==6?0:1;}')
        self.rejected('Void F(){Global x:I32=1;}Void G(){Global x:I32=2;}I32 main(){Return 0;}','duplicate global')
        self.rejected('Void F(){local:I32=1;Global x:I32=local;}I32 main(){Return 0;}','requires a call')

    def test_tstore_isolates_tasks_and_persists_per_task_local(self):
        self.run_source("""counter:Tstore I32=10;
I32 Next(){local:ThreadStore I32=5;local++;Return local;}
Void* Work data:Void*(){p:I32*=(I32*)data;p[0]=counter++;cmotive_sys_thread_yield();p[1]=counter;p[2]=Next();p[3]=Next();Return Null;}
I32 main(){counter=99;a:I32[4];b:I32[4];h1:Void*=cmotive_sys_thread_start((Void*)Work,a);h2:Void*=cmotive_sys_thread_start((Void*)Work,b);cmotive_sys_thread_join(h1);cmotive_sys_thread_join(h2);
Return counter==99 && a[0]==10 && b[0]==10 && a[1]==11 && b[1]==11 && a[2]==6 && b[2]==6 && a[3]==7 && b[3]==7 && Next()==6?0:1;}""")

    def test_tstore_initialization_retry_and_task_destructors(self):
        self.run_source('tries:I32=0;I32 Init(){tries++;If(tries==1){Throw 7;}Return 42;}value:Tstore I32=Init();I32 main(){Try{x:I32=value;}Catch n:I32{If(n!=7){Return 1;}}Return value==42 && tries==2?0:2;}')
        self.run_source("""count:I32=0;Class Item{Public{~Item(){count++;}}};value:Tstore Item;
Void* Work data:Void*(){p:Item*=&value;Return Null;}
I32 main(){h:Void*=cmotive_sys_thread_start((Void*)Work,Null);cmotive_sys_thread_join(h);Return count==1?0:1;}""")
        self.run_source('Class Item{Public{~Item(){Println(1);}}};value:Tstore Item;Class Local{Public{~Local(){p:Item*=&value;Println(2);}}};I32 main(){local:Local;p:Item*=&value;Return 0;}',stdout='2\n1\n')
        self.run_source('I32 Init(){Return value;}value:Tstore I32=Init();I32 main(){Return value;}',code=1)

    def test_tstore_metadata_across_archive(self):
        result,lib=self.build('Package Lib;counter:Tstore I32=10;I32 Next(){counter++;Return counter;}',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,app=self.build('I32 main(){Lib::counter=20;Return Lib::Next()==21?0:1;}',links=[lib])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(app)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_sizeof_value_layout_and_unevaluated_operand(self):
        self.run_source("""Calls:I32=0;I64 F(){Calls++;Return 7;}Class Data{Public{a:Char;b:I32;c:Double;}};
I32 main(){x:I32=1;a:I16[3];buffer:Char[Sizeof(I32)*2];
Return Sizeof(x++)==4 && x==1 && Sizeof(F())==8 && Calls==0 && Sizeof(a)==6 && Sizeof(Data)==16 && Sizeof(buffer)==8 && Sizeof(Void*)==8?0:1;}""")
        self.rejected('I32 main(){Return Sizeof(Void);}','complete value type')


    def test_argument_temporaries_survive_until_call_or_exception_cleanup(self):
        prefix='Count:I32=0;Class Item{Public{Item(){}~Item(){Count++;}I32 Value(){Return 7;}}};Item Make(){item:Item;Return item;}I32 Fail(){Throw 9;Return 0;}Void Take value:Item number:I32(){}'
        self.run_source(prefix+'I32 main(){Try{Take(Make(),Fail());}Catch n:I32{If(n!=9){Return 1;}}Return Count==2?0:2;}')
        self.run_source('Count:I32=0;Class Item{Public{~Item(){Count++;}}};Void Take item:Item narrow:I8(){}I32 main(){a:Item;Try{Take(a,1e100);}Catchall{}Return Count==1?0:1;}')
        self.run_source('Count:I32=0;Class Field{Public{~Field(){Count++;}}};Class Item{Public{field:Field;Item narrow:I8(){}~Item(){Count+=100;}}};I32 main(){Try{p:Item*=New Item(1e100);}Catchall{}Return Count==1?0:1;}')

    def test_full_expression_temporary_cleanup_and_return_transfer(self):
        prefix='Count:I32=0;Class Item{Public{Item(){}~Item(){Count++;}I32 Value(){Return 7;}}};Item Make(){item:Item;Return item;}'
        self.run_source(prefix+'I32 main(){Make();If(Count!=2){Return 1;}value:I32=Make().Value();If(Count!=4 || value!=7){Return 2;}If(Make().Value()){If(Count!=6){Return 3;}}Return Count==6?0:4;}')
        self.run_source(prefix+'Fptr Item Factory();I32 main(){factory:Factory=Make;item:Item=factory();If(Count!=1 || item.Value()!=7){Return 1;}Return 0;}')

    def test_throwing_destructor_still_cleans_fields_and_base(self):
        prefix='Trace:I64=0;Class F{Public{id:I32;F n:I32(){id=n;}~F(){Trace=Trace*10+id;}}};Class B{Public{b:F=New F(1);~B(){Trace=Trace*10+2;}}};'
        self.run_source(prefix+'Class D Inherits B Public{Public{x:F=New F(3);y:F=New F(4);~D(){Throw 7;}}};I32 main(){Try{d:D;}Catch n:I32{If(n!=7){Return 1;}}Return Trace==4321?0:2;}')
        self.run_source('Trace:I64=0;Class F{Public{id:I32;F n:I32(){id=n;}~F(){Trace=Trace*10+id;If(id==3){Throw 7;}}}};Class B{Public{b:F=New F(1);~B(){Trace=Trace*10+2;}}};Class D Inherits B Public{Public{x:F=New F(3);y:F=New F(4);~D(){Trace=Trace*10+5;}}};I32 main(){Try{d:D;}Catch n:I32{If(n!=7){Return 1;}}Return Trace==54321?0:2;}')
        self.run_source('Trace:I32=0;Class A{Public{id:I32;A n:I32(){id=n;}~A(){Trace=Trace*10+id;If(id==2){Throw 9;}}}};I32 main(){Try{a:A=New A(1);b:A=New A(2);}Catch n:I32{}Return Trace==21?0:1;}')

    def test_global_lifetime_and_partial_initialization_failure(self):
        self.run_source('Class G{Public{id:I32;G n:I32(){id=n;}~G(){Println(id);}}};a:G=New G(1);b:G=New G(2);I32 main(){local:G=New G(3);Return 0;}',stdout='3\n2\n1\n')
        self.run_source('Class G{Public{~G(){Println(1);}}};Class Bad{Public{Bad(){Throw 7;}~Bad(){Println(99);}}};first:G;second:Bad;I32 main(){Return 0;}',stdout='1\n',code=1)
        result,output=self.build('Void* Worker data:Void*(){Return Null;}Class Late{Public{~Late(){cmotive_sys_thread_start((Void*)Worker,Null);}}};late:Late;I32 main(){Return 0;}')
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(output)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,1,run.stderr)
        self.assertIn('cannot start a task during lifetime teardown',run.stderr)

    def test_deleted_subobject_and_recursive_destruction_are_guarded(self):
        self.run_source('Class Child{Public{~Child(){Println(1);}}};Class Parent{Public{child:Child;~Parent(){Println(2);}}};I32 main(){parent:Parent;Delete parent.child;Return 0;}',stdout='1\n2\n')
        result,output=self.build('Class Item{Public{~Item(){Delete &This;}}};I32 main(){item:Item;Return 0;}')
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(output)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,1,run.stderr)
        self.assertIn('recursive destruction',run.stderr)

    def test_original_implicit_console_chains_and_explicit_shadowing(self):
        self.run_source('Hit :9 Void Emit x:I32 y:I32(){cout.expect("%d\\n").write(x+y);}I32 main(){Target ::20,22:9;cout.flush();Return 0;}',stdout='42\n')
        self.run_source('Class Stream{Public{Stream* expect x:Char*(){Return &This;}Void write x:I32(){Println(x+1);}}};I32 main(){cout:Stream;cout.expect("ignored").write(41);Return 0;}',stdout='42\n')
        self.run_source('I32 cout(){Return 7;}I32 main(){Return cout()==7?0:1;}')
        result,output=self.build('I32 main(){value:I32=0;cin.expect("%d").read(&value);Return value==42?0:1;}')
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(output)],input='42\n',capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_integer_widening_overload_preference_and_virtual_operation(self):
        self.run_source('I32 Pick x:I64(){Return 1;}I32 Pick x:U64(){Return 2;}I32 Pick x:Double(){Return 3;}I32 Pick x:Ldouble(){Return 4;}I32 main(){Return Pick((I32)1)==1 && Pick((U32)1)==2 && Pick(1.0)==3 && Pick(1.0L)==4?0:1;}')
        self.run_source('Class Base{Public{Overridable I32 Operation + n:I32(){Return 1;}}};Class Derived Inherits Base Public{Public{I32 Operation + n:I32(){Return 9;}}};I32 main(){d:Derived;p:Base*=&d;Return *p+2==9?0:1;}')

    def test_ldouble_literals_numeric_identity_and_single_rounding(self):
        self.run_source('I32 main(){a:Ldouble=(Ldouble)9007199254740993;b:Ldouble=9007199254740993.0L;Return a==b && a-(Ldouble)9007199254740992==1.0L?0:1;}')
        self.run_source('I32 main(){f:Float=(Float)(1.0L+0.000000059604644775390625L+0.0000000000000000001084202172485504434L);Return f>1.0?0:1;}')
        self.rejected('I32 main(){bad:Ldouble=1.0e99999L;Return 0;}','invalid Ldouble literal')


    def test_declared_class_and_callback_types_keep_package_identity(self):
        self.run_source("""Package A{
Class Value{Public{x:I32=11;}};Class Holder{Public{child:Value;}};
Value Make(){value:Value;Return value;}I32 Read value:Value(){Return value.x;}
Fptr I32 Callback x:I32();I32 Id x:I32(){Return x;}I32 Probe(){cb:Callback=Id;Return cb(7);}}
Package B{Class Value{Public{x:I32=22;}};Fptr Double Callback x:Double();
I32 main(){a:A::Value=A::Make();holder:A::Holder;local:Value;raw:Void*=&a;p:A::Value*=(A::Value*)raw;Return a.x==11 && p.x==11 && holder.child.x==11 && local.x==22 && A::Read(a)==11 && A::Probe()==7?0:1;}}
""")
        self.run_source('I32 Declared();I32 main(){Return Sizeof(Declared())==4?0:1;}')

    def test_original_static_function_decorator_compatibility(self):
        self.run_source('Static I32 Helper x:I32(){Return x+1;}Class Item{Public{value:I32=41;Static I32 Read(){Return value;}}};I32 main(){item:Item;Return Helper(item.Read())==42?0:1;}')
        result,library=self.build('Package Legacy;Static I32 Helper x:I32(){Return x+1;}',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,program=self.build('I32 main(){Return Legacy::Helper(41)==42?0:1;}',links=[library])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(program)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)
        self.rejected('Static value:I32=1;I32 main(){Return 0;}','Static compatibility decorator requires an ordinary function or method')
        self.rejected('Class Item{Public{Static Item(){}}};I32 main(){Return 0;}','Static compatibility decorator requires an ordinary function or method')

    def test_other_original_function_decorators(self):
        for decorator in ('Inline','Register','Tstore','ThreadStore','Static Inline Register Tstore'):
            with self.subTest(decorator=decorator):
                self.run_source(decorator+' I32 Helper x:I32(){Return x+1;}Class Item{Public{value:I32=41;'+decorator+' I32 Read(){Return value;}}};I32 main(){item:Item;Return Helper(item.Read())==42?0:1;}')
        result,library=self.build('Package Legacy;ThreadStore I32 Helper x:I32(){Return x+1;}',library=True)
        self.assertEqual(result.returncode,0,result.stderr)
        result,program=self.build('I32 main(){Return Legacy::Helper(41)==42?0:1;}',links=[library])
        self.assertEqual(result.returncode,0,result.stderr)
        run=subprocess.run([str(VM),str(program)],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)
        self.rejected('Inline value:I32=1;I32 main(){Return 0;}','Inline compatibility decorator requires an ordinary function or method')
        self.rejected('Fptr Tstore I32 Callback();I32 main(){Return 0;}','storage qualifier cannot modify a function return type')

    def test_integer_literal_suffix_width_signedness_and_overflow(self):
        self.run_source('''I32 Kind x:I32(){Return 1;}I32 Kind x:U32(){Return 2;}
I32 Kind x:I64(){Return 3;}I32 Kind x:U64(){Return 4;}
Enum Count{First=1U,Second=2LL};
I32 main(){a:I32[2U]={1U,2ULL};
If(Kind(1)!=1 || Kind(1U)!=2 || Kind(1L)!=3 || Kind(1LL)!=3 || Kind(1UL)!=4 || Kind(1LLU)!=4){Return 1;}
If(Kind(1u)!=2 || Kind(1l)!=3 || Kind(1ll)!=3 || Kind(1lu)!=4 || Kind(1ull)!=4){Return 2;}
If(Kind(4294967295U)!=2 || Kind(4294967296U)!=4 || Kind(0xffffffffffffffffLL)!=4){Return 3;}
If(18446744073709551615ULL/3ULL!=6148914691236517205ULL || (4294967295U+1U)!=0U){Return 4;}
If(0x1e+2!=32 || Sizeof(1U)!=4 || Sizeof(1LL)!=8 || Sizeof(1ULL)!=8){Return 5;}
Switch(a[1]){Case 2U:Return Count::Second==2?0:6;Default:Return 7;}}''')
        for literal in ('18446744073709551616ULL','9223372036854775808LL','1UU','1LLL','1uLl','1Q','1f'):
            with self.subTest(literal=literal):
                self.rejected('I32 main(){x:U64='+literal+';Return 0;}','invalid or overflowing integer literal')

    def test_float_suffix_exact_decimal_rounding_oracle(self):
        # Round rational values with integer quotient/remainder arithmetic;
        # this oracle never parses the source through a binary64 float.
        def round_fraction(value):
            negative=value<0
            value=abs(value)
            if not value:
                return -0.0 if negative else 0.0
            exponent=value.numerator.bit_length()-value.denominator.bit_length()
            if value<Fraction(2)**exponent:
                exponent-=1
            quantum=Fraction(2)**max(exponent-23,-149)
            scaled=value/quantum
            high,low=divmod(scaled.numerator,scaled.denominator)
            high+=low*2>scaled.denominator or (low*2==scaled.denominator and high&1)
            result=float(high*quantum)
            return -result if negative else result
        cases=[Fraction(1,2**150),Fraction(3,2**150),Fraction(1,2**149),
               Fraction(1,2**126)-Fraction(1,2**150)]
        for exponent in (-100,-1,0,24,90):
            step=Fraction(2)**(exponent-23)
            midpoint=Fraction(2)**exponent+step/2
            for offset in (-step/2**60,Fraction(0),step/2**60):
                cases.extend((midpoint+offset,-midpoint-offset))
        checks=[]
        for i,value in enumerate(cases):
            with localcontext() as context:
                context.prec=500
                text=format(Decimal(value.numerator)/Decimal(value.denominator),'f')
            if '.' not in text:
                text+='.0'
            expected=round_fraction(value)
            checks.append(f'If((Double){text}F!={expected!r}){{Return {i+1};}}')
        self.run_source('I32 Kind x:Float(){Return 1;}I32 Kind x:Double(){Return 2;}I32 main(){'+''.join(checks)+
                        'If(Kind(1.0F)!=1 || Kind(1.0f)!=1 || Kind(1.0)!=2 || 0x1.8p+1F!=3.0){Return 80;}'
                        'If(!cmotive_sys_math_signbit(-0.0F) || !cmotive_sys_math_signbit(-1e-100F)){Return 81;}Return 0;}')
        for literal in ('1e50F','1.0FF','1.0UL'):
            with self.subTest(literal=literal):
                self.rejected('I32 main(){x:Float='+literal+';Return 0;}','invalid')

    def test_volatile_source_compatibility_preserves_managed_cell_access(self):
        self.run_source('''I32 Read p:Volatile I32*(){Return *p;}
Class Holder{Public{value:Volatile I32=3;}};
I32 main(){value:Volatile I32=1;p:I32* Volatile=&value;first:I32=Read((Volatile I32*)p);
*p=41;second:I32=Read(p);holder:Holder;holder.value=second+1;
Return first==1 && second==41 && holder.value==42 && Sizeof(Const Volatile I32)==4?0:1;}''')
        self.rejected('I32 main(){value:Const Volatile I32=1;value=2;Return 0;}','Const-qualified')

    def test_unchanged_original_literal_qualifier_and_decorator_examples(self):
        with zipfile.ZipFile(ROOT/'vendor/cmotive-frontend-0.3.0-source.zip') as archive:
            for prefix in ('015_','016_','017_','024_','028_','029_','046_','047_','077_','078_','127_'):
                names=[name for name in archive.namelist() if '/examples/'+prefix in name and name.endswith('.CMOT')]
                self.assertEqual(len(names),1,names)
                body=archive.read(names[0]).decode('utf-8')
                with self.subTest(source=names[0]):
                    result,output=self.build(body,includes=[ROOT/'stdlib/include'])
                    self.assertEqual(result.returncode,0,result.stderr)
                    run=subprocess.run([str(VM),str(output)],capture_output=True,text=True,timeout=30)
                    self.assertEqual(run.returncode,0,run.stderr)
                    expected=re.search(r'\.write\("([^"]+)"\)',body)
                    self.assertIsNotNone(expected)
                    self.assertEqual(run.stdout,expected.group(1)+'\n')

if __name__=='__main__':
    unittest.main()
