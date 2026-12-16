#!/usr/bin/env python3
"""Execute class-value array ownership, copy and lifetime contracts in Parrot.

These tests compile real marked sources and inspect observable values, aliases,
constructor/destructor traces and errors. They do not inspect generated PIR.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get('CMOTIVE_BCC', ROOT/'bin/CMotiveBCC'))
VM = Path(os.environ.get('CMOTIVE_VM', ROOT/'bin/CMotive'))


class ClassValueArrays(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='cmotive-class-array-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.build_count = 0

    def build(self, body, *, name='program', library=False, links=()):
        self.build_count += 1
        name += '_'+str(self.build_count)
        source = self.directory/(name+'.CMOT')
        output = source.with_suffix('.exz')
        source.write_text('#####CMotive\n'+body+'\n#####CMotive-End\n')
        command = [str(BCC), str(source), '-o', str(output)]
        if library:
            command.append('--library')
        for link in links:
            command.extend(['--link', str(link)])
        result = subprocess.run(command, text=True, capture_output=True, timeout=60)
        return result, output

    def run_source(self, body, *, stdout='', code=0, error=None):
        built, output = self.build(body)
        self.assertEqual(built.returncode, 0, built.stderr)
        result = subprocess.run([str(VM), str(output)], text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stdout+result.stderr)
        self.assertEqual(result.stdout, stdout)
        if error:
            self.assertIn(error, result.stderr)
        return result

    def rejected(self, body, diagnostic):
        result, output = self.build(body)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(diagnostic, result.stderr)
        self.assertFalse(output.exists())

    def test_zeroed_pod_elements_and_logical_sizeof(self):
        self.run_source('''Class Pod{Public{x:I32;y:I64;}};
I32 main(){a:Pod[3];For(i:I32=0;i<3;i++){If(a[i].x!=0||a[i].y!=0){Return 1;}}
a[0].x=7;a[2].y=42;Return a[1].x==0&&a[0].y==0&&Sizeof(Pod)==16&&Sizeof(a)==48?0:2;}''')

    def test_construction_and_reverse_scope_destruction(self):
        self.run_source('''Next:I32=0;Trace:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Trace=Trace*10+id;}}};
I32 main(){{a:Cell[3];If(a[0].id!=1||a[2].id!=3){Return 1;}}Return Trace==321?0:2;}''')

    def test_aggregate_initializers_copy_values_and_default_the_rest(self):
        self.run_source('''Class Cell{Public{id:I32;Cell n:I32=0(){id=n;}~Cell(){Println(id);}}};
I32 main(){a:Cell[3]={New Cell(7)};If(a[0].id!=7||a[1].id!=0||a[2].id!=0){Return 1;}Return 0;}''',
                        stdout='0\n0\n7\n')
        self.run_source('''Class Cell{Public{x:I32;}};I32 main(){source:Cell;source.x=3;
a:Cell[2]={source,source};a[0].x=9;Return source.x==3&&a[1].x==3?0:1;}''')

    def test_fully_initialized_array_needs_no_default_constructor(self):
        self.run_source('''Class Cell{Public{x:I32;Cell n:I32(){x=n;}}};
I32 main(){a:Cell[2]={New Cell(4),New Cell(5)};Return a[0].x==4&&a[1].x==5?0:1;}''')
        self.rejected('Class Cell{Public{Cell n:I32(){}}};I32 main(){a:Cell[2]={New Cell(4)};Return 0;}',
                      'no default constructor')

    def test_independent_array_copy_and_identity_preserving_assignment(self):
        self.run_source('''Class Cell{Public{x:I32;bytes:I32[2]={1,2};}};
I32 main(){a:Cell[2];b:Cell[2]=a;alias:Cell*=&a[1];field:I32*=&a[1].x;bytes:I32*=a[1].bytes;
b[1].x=9;b[1].bytes[0]=8;If(a[1].x!=0||a[1].bytes[0]!=1){Return 1;}
a=b;If(alias!=&a[1]||alias.x!=9||*field!=9||bytes[0]!=8){Return 2;}
a[1].x=11;Return b[1].x==9?0:3;}''')

    def test_nested_class_field_arrays_copy_without_aliasing(self):
        self.run_source('''Class Cell{Public{x:I32;}};Class Bank{Public{cells:Cell[2];}};
Class Group{Public{banks:Bank[2];}};
I32 main(){a:Group;a.banks[1].cells[0].x=5;b:Group=a;
p:Cell*=&a.banks[1].cells[0];b.banks[1].cells[0].x=42;
If(a.banks[1].cells[0].x!=5){Return 1;}a=b;
Return p.x==42&&p==&a.banks[1].cells[0]?0:2;}''')

    def test_zero_bypasses_array_element_constructors_and_initializers(self):
        self.run_source('''Calls:I32=0;Destroyed:I32=0;
Class Cell{Public{x:I32=9;Cell(){Calls++;x=7;}~Cell(){Destroyed++;}}};
Class Bank{Public{cells:Cell[2];}};
I32 main(){{a:Cell[2]=Zero;b:Bank=Zero;If(Calls!=0||a[0].x!=0||b.cells[1].x!=0){Return 1;}}
Return Destroyed==4?0:2;}''')

    def test_getters_setters_and_public_snapshot_use_value_copies(self):
        self.run_source('''Calls:I32=0;Class Cell{Public{x:I32;Cell(){Calls++;}}};
Class Bank{Public{cells:Cell[2];}};
I32 main(){a:Bank;a.cells[0].x=7;p:Cell*=&a.cells[0];
snapshot:StartPackage__Bank__PublicData=a.Getall();If(Calls!=2){Return 1;}
snapshot.cells[0].x=42;If(a.cells[0].x!=7){Return 2;}a.Setall(snapshot);
If(p.x!=42||p!=&a.cells[0]){Return 3;}other:Cell[2]=Zero;other[0].x=9;
a.Set@cells(other);copy:Cell[2]=a.Get@cells();copy[0].x=11;
Return p.x==9&&a.cells[0].x==9?0:4;}''')

    def test_constructor_failure_cleans_only_completed_elements(self):
        self.run_source('''Next:I32=0;Trace:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;If(id==3){Throw 7;}}~Cell(){Trace=Trace*10+id;}}};
I32 main(){Try{a:Cell[5];}Catch n:I32{If(n!=7){Return 1;}}Return Next==3&&Trace==21?0:2;}''')

    def test_failing_element_constructor_cleans_its_members_then_prior_elements(self):
        self.run_source('''Next:I32=0;Calls:I32=0;
Class Leaf{Public{id:I32;Leaf(){id=++Next;}~Leaf(){Println(id);}}};
Class Cell{Public{leaf:Leaf;Cell(){Calls++;If(Calls==3){Throw 7;}}~Cell(){Println(100+leaf.id);}}};
I32 main(){Try{a:Cell[5];}Catch n:I32{Return n==7?0:1;}Return 2;}''',
                        stdout='3\n102\n2\n101\n1\n')

    def test_containing_constructor_failure_cleans_complete_field_array(self):
        self.run_source('''Next:I32=0;Trace:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Trace=Trace*10+id;}}};
Class Bank{Public{cells:Cell[3];Bank(){Throw 7;}~Bank(){Trace=999;}}};
I32 main(){Try{bank:Bank;}Catch n:I32{If(n!=7){Return 1;}}Return Trace==321?0:2;}''')

    def test_destructor_exception_still_destroys_remaining_elements(self):
        self.run_source('''Next:I32=0;Trace:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Trace=Trace*10+id;If(id==2){Throw 9;}}}};
I32 main(){Try{a:Cell[3];}Catch n:I32{If(n!=9){Return 1;}}Return Trace==321?0:2;}''')

    def test_second_destructor_exception_is_terminal(self):
        self.run_source('''Next:I32=0;Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){If(id>=2){Throw id;}}}};
I32 main(){Try{a:Cell[3];}Catchall{Return 8;}Return 0;}''',code=70,
                        error='destructor threw during exception unwinding')
        self.run_source('''Class Cell{Public{~Cell(){Throw 9;}}};
I32 main(){Try{a:Cell[2];Throw 7;}Catchall{Return 8;}Return 0;}''',code=70,
                        error='destructor threw during exception unwinding')

    def test_terminal_worker_array_cleanup_prevents_main_continuation(self):
        self.run_source('''Next:I32=0;Destroyed:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Destroyed++;Println(id);Throw id;}}};
Void* Work data:Void*(){items:Cell[2];Return Null;}
I32 main(){Try{task:Void*=cmotive_sys_thread_start((Void*)Work,Null);
While(Destroyed<2){cmotive_sys_thread_yield();}
Println("continued after terminal destructor failure");cmotive_sys_thread_join(task);
}Catchall{Println("caught terminal exit");Return 8;}Return 0;}''',
                        stdout='2\n1\n',code=70,error='destructor threw during exception unwinding')

    def test_terminal_task_local_cleanup_prevents_main_continuation(self):
        self.run_source('''Next:I32=0;Destroyed:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Destroyed++;Println(id);Throw id;}}};
items:ThreadStore Cell[2];Void* Work data:Void*(){If(items[0].id!=1){Throw 99;}Return Null;}
I32 main(){Try{task:Void*=cmotive_sys_thread_start((Void*)Work,Null);
While(Destroyed<2){cmotive_sys_thread_yield();}
Println("continued after terminal destructor failure");cmotive_sys_thread_join(task);
}Catchall{Println("caught terminal exit");Return 8;}Return 0;}''',
                        stdout='2\n1\n',code=70,error='destructor threw during exception unwinding')

    def test_ordinary_task_cleanup_errors_remain_join_exceptions(self):
        for task_local in (False, True):
            with self.subTest(task_local=task_local):
                declarations = 'items:ThreadStore Cell[2];' if task_local else ''
                body = 'If(items[0].id!=1){Throw 99;}' if task_local else 'items:Cell[2];'
                self.run_source('''Next:I32=0;Destroyed:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;}
~Cell(){Destroyed++;Println(id);If(id==2){Throw 9;}}}};
'''+declarations+'Void* Work data:Void*(){'+body+'''Return Null;}
I32 main(){task:Void*=cmotive_sys_thread_start((Void*)Work,Null);
While(Destroyed<2){cmotive_sys_thread_yield();}
Println("continued after ordinary task error");Try{cmotive_sys_thread_join(task);}
Catch n:I32{If(n!=9){Return 1;}Println(n);Return 0;}Return 2;}''',
                                stdout='2\n1\ncontinued after ordinary task error\n9\n')

    def test_global_and_local_arrays_destroy_in_reverse_lifetime_order(self):
        self.run_source('''Next:I32=0;Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Println(id);}}};
first:Cell[2];second:Cell[3];I32 main(){local:Cell[1];Return 0;}''',
                        stdout='6\n5\n4\n3\n2\n1\n')

    def test_global_array_partial_initialization_failure(self):
        self.run_source('''Next:I32=0;Class Cell{Public{id:I32;Cell(){id=++Next;If(id==3){Throw 7;}}~Cell(){Println(id);}}};
global:Cell[5];I32 main(){Println(999);Return 0;}''',stdout='2\n1\n',code=1)

    def test_uncaught_main_exception_cleans_local_task_local_and_global_owners(self):
        self.run_source('''Class Cell{Public{id:I32;~Cell(){Println(id);}}};
global:Cell[2];task_local:ThreadStore Cell[2];
I32 main(){global[0].id=1;global[1].id=2;task_local[0].id=3;task_local[1].id=4;
local:Cell[2];local[0].id=5;local[1].id=6;Throw 9;}''',
                        stdout='6\n5\n4\n3\n2\n1\n',code=1,error='CMotive user exception')

    def test_uncaught_main_exception_drains_tasks_and_preserves_original_error(self):
        self.run_source('''Released:I32=0;FirstRan:I32=0;
Class Cell{Public{id:I32;~Cell(){Println(id);}}};
Class ReleaseGate{Public{~ReleaseGate(){Released=1;}}};
global:Cell[1];task_local:ThreadStore Cell[1];
Void* Bad data:Void*(){While(!Released){cmotive_sys_thread_yield();}
Println(10);FirstRan=1;zero:I32=0;ignored:I32=1/zero;Return Null;}
Void* Good data:Void*(){While(!Released||!FirstRan){cmotive_sys_thread_yield();}Println(20);Return Null;}
I32 main(){global[0].id=1;task_local[0].id=3;gate:ReleaseGate;local:Cell[1];local[0].id=2;
cmotive_sys_thread_start((Void*)Bad,Null);cmotive_sys_thread_start((Void*)Good,Null);Throw 9;}''',
                        stdout='2\n10\n20\n3\n1\n',code=1,error='CMotive user exception')

    def test_main_exception_cleanup_failure_is_terminal(self):
        for task_local in (False, True):
            with self.subTest(task_local=task_local):
                storage = 'ThreadStore ' if task_local else ''
                self.run_source('''Class Other{Public{~Other(){Println(99);}}};
Class Cell{Public{x:I32;~Cell(){Println(1);Throw 7;}}};other:Other;
items:'''+storage+'''Cell[1];I32 main(){items[0].x=1;Throw 9;}''',
                                stdout='1\n',code=70,error='destructor threw during exception unwinding')

    def test_normal_tls_failure_finishes_globals_without_duplicate_cleanup(self):
        self.run_source('''Class GlobalGuard{Public{~GlobalGuard(){Println(99);}}};global:GlobalGuard;
Class Cell{Public{id:I32;~Cell(){Println(id);If(id==2){Throw 9;}}}};
items:ThreadStore Cell[2];I32 main(){items[0].id=1;items[1].id=2;Return 0;}''',
                        stdout='2\n1\n99\n',code=1,error='CMotive user exception')

    def test_normal_global_failure_does_not_repeat_finished_tls_cleanup(self):
        self.run_source('''Class Local{Public{x:I32;~Local(){Println(3);}}};local:ThreadStore Local;
Class Cell{Public{id:I32;~Cell(){Println(id);If(id==2){Throw 9;}}}};items:Cell[2];
I32 main(){local.x=1;items[0].id=1;items[1].id=2;Return 0;}''',
                        stdout='3\n2\n1\n',code=1,error='CMotive user exception')

    def test_main_cleanup_rejects_new_tasks_before_lifetime_teardown(self):
        for exceptional in (False, True):
            with self.subTest(exceptional=exceptional):
                self.run_source('''Void* Unexpected data:Void*(){Println(999);Return Null;}
Class GlobalGuard{Public{~GlobalGuard(){Println(5);}}};global:GlobalGuard;
Class LocalGuard{Public{~LocalGuard(){Try{cmotive_sys_thread_start((Void*)Unexpected,Null);}
Catchall{Println(4);}}}};I32 main(){local:LocalGuard;'''+('Throw 9;' if exceptional else 'Return 0;')+'}',
                                stdout='4\n5\n',code=1 if exceptional else 0,
                                error='CMotive user exception' if exceptional else None)

    def test_caught_main_return_cleanup_error_restores_task_start_capability(self):
        self.run_source('''Class Guard{Public{id:I32;~Guard(){Println(id);}}};
global:Guard;task_local:ThreadStore Guard;Class Item{Public{~Item(){Throw 9;}}};
Void* Work data:Void*(){Println("work ran");Return Null;}
I32 main(){global.id=3;task_local.id=4;Try{item:Item;Return 0;}
Catch code:I32{If(code!=9){Return 1;}}
If(global.id!=3||task_local.id!=4){Return 2;}Println("recovered");
task:Void*=cmotive_sys_thread_start((Void*)Work,Null);cmotive_sys_thread_join(task);Return 0;}''',
                        stdout='recovered\nwork ran\n4\n3\n')

    def test_normal_shutdown_drains_children_in_reused_registry_slots(self):
        self.run_source('''Void* Child data:Void*(){Println(99);Return Null;}
Void* First data:Void*(){Return Null;}
Void* Second data:Void*(){cmotive_sys_thread_yield();cmotive_sys_thread_start((Void*)Child,Null);Return Null;}
I32 main(){cmotive_sys_thread_start((Void*)First,Null);
cmotive_sys_thread_start((Void*)Second,Null);Return 0;}''',stdout='99\n')

    def test_terminal_task_exit_bypasses_main_and_global_teardown(self):
        self.run_source('''Destroyed:I32=0;Next:I32=0;
Class Guard{Public{id:I32=99;~Guard(){Println(id);}}};global:Guard;
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Destroyed++;Println(id);Throw id;}}};
Void* Work data:Void*(){items:Cell[2];Return Null;}
I32 main(){local:Guard;local.id=88;cmotive_sys_thread_start((Void*)Work,Null);
While(Destroyed<2){cmotive_sys_thread_yield();}Return 0;}''',
                        stdout='2\n1\n',code=70,error='destructor threw during exception unwinding')

    def test_terminal_exit_stops_outer_function_and_field_cleanup(self):
        prefix = '''Next:I32=0;Class Earlier{Public{~Earlier(){Println(99);}}};
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Println(id);Throw id;}}};'''
        bodies = (
            'Void Fail(){earlier:Earlier;bad:Cell[2];}I32 main(){caller:Earlier;Fail();Return 0;}',
            'Class Box{Public{earlier:Earlier;bad:Cell[2];}};I32 main(){box:Box;Return 0;}',
            'earlier:Earlier;bad:Cell[2];I32 main(){Return 0;}',
            'earlier:ThreadStore Earlier;bad:ThreadStore Cell[2];'
            'I32 main(){p:Earlier*=&earlier;n:I32=bad[0].id;Throw 9;}',
        )
        for body in bodies:
            with self.subTest(body=body):
                result = self.run_source(prefix+body,stdout='2\n1\n',code=70,
                                         error='destructor threw during exception unwinding')
                self.assertEqual(result.stderr.count('destructor threw during exception unwinding'),1)

    def test_terminal_exit_bypasses_constructor_and_initializer_abort_guards(self):
        prefix = '''Next:I32=0;Class Earlier{Public{x:I32;~Earlier(){Println(99);}}};
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Println(id);Throw id;}}};
I32 Stop(){bad:Cell[2];Return 0;}I32 Fail(){Throw 9;}'''
        boxes = (
            'Class Box{Public{earlier:Earlier;value:I32;Box(){Stop();}}};',
            'Class Box{Public{earlier:Earlier;value:I32=Stop();}};',
            'Class Box{Public{earlier:Earlier;bad:Cell[2];value:I32;Box(){Throw 9;}}};',
            'Class Box{Public{earlier:Earlier;bad:Cell[2];value:I32=Fail();}};',
        )
        for box in boxes:
            for storage in ('local', 'global', 'task_local'):
                with self.subTest(box=box, storage=storage):
                    if storage == 'local':
                        body = 'I32 main(){earlier:Earlier;box:Box;Return 0;}'
                    elif storage == 'global':
                        body = 'earlier:Earlier;box:Box;I32 main(){Println(999);Return 0;}'
                    else:
                        body = ('earlier:ThreadStore Earlier;box:ThreadStore Box;'
                                'I32 main(){first:I32=earlier.x;second:I32=box.value;Return 0;}')
                    result = self.run_source(prefix+box+body,stdout='2\n1\n',code=70,
                                             error='destructor threw during exception unwinding')
                    self.assertEqual(result.stderr.count('destructor threw during exception unwinding'),1)

    def test_terminal_clone_abort_skips_completed_array_prefix_and_outer_owners(self):
        result = self.run_source('''Class Earlier{Public{~Earlier(){Println(99);}}};
Class Cell{Public{id:I32;~Cell(){Println(id);If(id<3){Throw id;}}}};
Class Child{Public{x:I32;}};Class Bundle{Public{earlier:Earlier;bad:Cell[2];child:Child;}};
I32 main(){source:Bundle[2];source[0].bad[0].id=10;source[0].bad[1].id=11;
source[1].bad[0].id=1;source[1].bad[1].id=2;Delete source[1].child;
copy:Bundle[2]=source;Return 0;}''',stdout='2\n1\n',code=70,
                                 error='destructor threw during exception unwinding')
        self.assertEqual(result.stderr.count('destructor threw during exception unwinding'),1)

    def test_shutdown_reentry_does_not_repeat_owner_destruction(self):
        self.run_source('''Class Guard{Public{~Guard(){Println(1);Try{main();}Catchall{Println(2);}}}};
global:Guard;I32 main(){Return 0;}''',stdout='1\n2\n')

    def test_task_arrays_are_independent_and_destroyed_at_task_end(self):
        self.run_source('''Destroyed:I32=0;Class Cell{Public{x:I32;~Cell(){Destroyed++;}}};items:Tstore Cell[2];
Void* Work data:Void*(){p:I32*=(I32*)data;p[0]=items[0].x++;items[1].x=7;Return Null;}
I32 main(){a:I32[1];b:I32[1];one:Void*=cmotive_sys_thread_start((Void*)Work,a);
two:Void*=cmotive_sys_thread_start((Void*)Work,b);cmotive_sys_thread_join(one);cmotive_sys_thread_join(two);
Return a[0]==0&&b[0]==0&&Destroyed==4?0:1;}''')

    def test_task_array_initialization_failure_can_retry(self):
        self.run_source('''Next:I32=0;Class Cell{Public{id:I32;Cell(){id=++Next;If(id==2){Throw 7;}}~Cell(){Println(id);}}};
items:ThreadStore Cell[2];I32 main(){Try{p:Cell*=&items[0];}Catch n:I32{If(n!=7){Return 1;}}
Return items[0].id==3&&items[1].id==4&&Next==4?0:2;}''',stdout='1\n4\n3\n')

    def test_dynamic_arrays_decay_index_offset_and_delete(self):
        self.run_source('''Next:I32=0;Trace:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;}~Cell(){Trace=Trace*10+id;}I32 Read(){Return id;}}};
Void Set cells:Cell*(){cells[1].id=8;}
I32 main(){count:I32=3;p:Cell*=New Cell[count];q:Cell*=p+1;
If((*p).Read()!=1||q.Read()!=2||p[2].id!=3||q!=&p[1]){Return 1;}
Set(p);If(q.id!=8){Return 2;}Delete p;Return Trace==381?0:3;}''')

    def test_unsigned_offsets_cannot_wrap_to_negative_managed_offsets(self):
        for class_elements in (False, True):
            declaration = ('Class Cell{Public{x:I32;}};I32 main(){a:Cell[2];a[0].x=42;a[1].x=43;'
                           if class_elements else 'I32 main(){a:I32[2]={42,43};')
            kind = 'Cell' if class_elements else 'I32'
            member = '.x' if class_elements else ''
            for value in ('(U64)-1', '(U64)9223372036854775808'):
                for operation in ('index', 'plus', 'minus', 'address', 'store'):
                    with self.subTest(classes=class_elements, value=value, operation=operation):
                        prefix = declaration+'p:'+kind+'*=&a['+('0' if operation=='minus' else '1')+'];'
                        if operation == 'index':
                            body = 'Println(p['+value+']'+member+');'
                        elif operation == 'address':
                            body = 'q:'+kind+'*=&p['+value+'];'
                        elif operation == 'store':
                            body = 'p['+value+']'+member+'=7;'
                        else:
                            body = 'q:'+kind+'*=p'+('+' if operation=='plus' else '-')+value+';'
                        self.run_source(prefix+body+'Return 0;}', code=1,
                                        error='unsigned offset outside managed allocation')

    def test_signed_negative_and_small_unsigned_offsets_remain_valid(self):
        self.run_source('''Class Cell{Public{x:I32;}};I32 main(){
cells:Cell[3];cells[0].x=11;cells[1].x=22;cells[2].x=33;
p:Cell*=&cells[1];before:Cell*=p+(-1);after:Cell*=p-(-1);small:U64=1;
If(p[-1].x!=11||before.x!=11||after.x!=33||p[small].x!=33){Return 1;}
If((p+small).x!=33||(p-small).x!=11){Return 2;}
values:I32[3]={11,22,33};q:I32*=&values[1];
If(q[-1]!=11||*(q+(-1))!=11||*(q-(-1))!=33||q[small]!=33){Return 3;}
Return *(q+small)==33&&*(q-small)==11?0:4;}''')

    def test_dynamic_constructor_failure_destroys_completed_elements(self):
        self.run_source('''Next:I32=0;Trace:I32=0;
Class Cell{Public{id:I32;Cell(){id=++Next;If(id==3){Throw 7;}}~Cell(){Trace=Trace*10+id;}}};
I32 main(){Try{p:Cell*=New Cell[5];}Catch n:I32{If(n!=7){Return 1;}}Return Trace==21?0:2;}''')

    def test_element_self_references_and_derived_array_views(self):
        self.run_source('''Count:I32=0;
Class Base{Public{x:I32;Overridable I32 Read(){Return 1;}~Base(){Count++;}}};
Class Cell Inherits Base Public{Public{Cell* Self(){Return &This;}Overridable I32 Read(){Return 7;}~Cell(){Count+=10;}}};
I32 main(){p:Cell*=New Cell[2];raw:Cell*=p[1].Self();view:Base*=p;
If(raw!=&p[1]||(raw-1)!=p||view[1].Read()!=7){Return 1;}
Delete view;Return Count==22?0:2;}''')

    def test_array_lifetimes_on_return_break_and_continue(self):
        self.run_source('''Count:I32=0;Class Cell{Public{~Cell(){Count++;}}};
Void Early(){a:Cell[3];Return;}
I32 main(){Early();For(i:I32=0;i<4;i++){a:Cell[2];If(i==0){Continue;}If(i==2){Break;}}
Return Count==9?0:1;}''')

    def test_local_task_array_persists_between_calls(self):
        self.run_source('''Constructed:I32=0;Destroyed:I32=0;
Class Cell{Public{x:I32;Cell(){Constructed++;}~Cell(){Destroyed++;}}};
I32 Next(){cells:ThreadStore Cell[2];Return ++cells[0].x;}
Void* Work data:Void*(){out:I32*=(I32*)data;out[0]=Next();out[1]=Next();Return Null;}
I32 main(){a:I32[2];b:I32[2];one:Void*=cmotive_sys_thread_start((Void*)Work,a);
two:Void*=cmotive_sys_thread_start((Void*)Work,b);cmotive_sys_thread_join(one);cmotive_sys_thread_join(two);
Return a[0]==1&&a[1]==2&&b[0]==1&&b[1]==2&&Constructed==4&&Destroyed==4?0:1;}''')

    def test_copy_failure_cleans_completed_clones_and_failed_clone_members(self):
        self.run_source('''Count:I32=0;
Class Leaf{Public{~Leaf(){Count++;}}};Class Cell{Public{leaf:Leaf;~Cell(){Count+=10;}}};
I32 main(){source:Cell[3];Delete source[1].leaf;If(Count!=1){Return 1;}
Try{copy:Cell[3]=source;}Catchall{Return Count==13?0:2;}Return 3;}''')

    def test_default_array_loop_bounds_register_and_temporary_growth(self):
        self.run_source('''Count:I32=0;Class Cell{Public{x:I32;Cell(){x=1;}~Cell(){Count++;}}};
I32 main(){{a:Cell[4096];sum:I32=0;For(i:I32=0;i<4096;i++){sum+=a[i].x;}If(sum!=4096){Return 1;}}
Return Count==4096?0:2;}''')

    def test_owned_base_delete_through_void_reference(self):
        self.run_source('''Destroyed:I32=0;Class Cell{Public{~Cell(){Destroyed++;}}};
I32 main(){p:Cell*=New Cell[3];opaque:Void*=p;Delete opaque;Return Destroyed==3?0:1;}''')

    def test_delete_accepts_equivalent_first_element_reference_aliases(self):
        for type_name in ('Cell*', 'Void*'):
            with self.subTest(type_name=type_name):
                self.run_source('''Count:I32=0;Class Cell{Public{Cell* Self(){Return &This;}~Cell(){Count++;}}};
I32 main(){p:Cell*=New Cell[2];alias:'''+type_name+'''=p[0].Self();Delete alias;Return Count==2?0:1;}''')

    def test_delete_rejects_borrowed_and_interior_arrays(self):
        for statement in ('Delete fixed;', 'Delete &fixed[0];', 'Delete p[0];', 'Delete (p+1);'):
            with self.subTest(statement=statement):
                self.run_source('''Class Cell{Public{x:I32;}};
I32 main(){fixed:Cell[2];p:Cell*=New Cell[2];caught:I32=0;Try{'''+statement+'''}Catchall{caught=1;}
p[0].x=7;Delete p;Return caught==1?0:1;}''')

    def test_deleted_or_expired_element_references_raise_errors(self):
        prefix='Class Cell{Public{x:I32;bytes:I32[2]={1,2};I32 Read(){Return x;}}};'
        for body in ('p:Cell*=New Cell[2];q:Cell*=&p[1];Delete p;Return q.Read();',
                     'p:Cell*;{a:Cell[2];p=&a[1];}Return p.x;',
                     'p:I32*;{a:Cell[2];p=&a[1].x;}Return *p;',
                     'p:I32*;{a:Cell[2];p=a[1].bytes;}Return p[0];'):
            with self.subTest(body=body):
                self.run_source(prefix+'I32 main(){'+body+'}',code=1,error='use after Delete')

    def test_class_array_bounds_and_one_past_references(self):
        self.run_source('''Class Cell{Public{x:I32;}};
I32 main(){a:Cell[2];end:Cell*=&a[2];Return end==a+2&&&a[0]==a?0:1;}''')
        for body in ('a:Cell[2];Return a[2].x;', 'a:Cell[2];Return a[-1].x;',
                     'p:Cell*=New Cell[0];Return 0;', 'p:Cell*=New Cell[1048577];Return 0;'):
            with self.subTest(body=body):
                self.run_source('Class Cell{Public{x:I32;}};I32 main(){'+body+'}',code=1)

    def test_const_fields_and_elements_are_recursive(self):
        prefixes = [
            ('Class Cell{Public{x:I32;}};', 'a:Const Cell[2];a[0].x=1;'),
            ('Class Cell{Public{x:I32;}};', 'a:Const Cell[2];p:Cell*=a;'),
            ('Class Cell{Public{x:Const I32=7;}};', 'a:Cell[2];b:Cell[2];a=b;'),
            ('Class Cell{Public{x:Const I32=7;}};Class Bank{Public{a:Cell[2];}};', 'a:Bank;b:Bank;a=b;'),
            ('Class Cell{Public{x:I32;}};Class Bank{Public{a:Cell[2];}};', 'a:Const Bank;a.a[0].x=1;'),
        ]
        for prefix, body in prefixes:
            with self.subTest(body=body):
                self.rejected(prefix+'I32 main(){'+body+'Return 0;}', 'Const')
        self.run_source('Class Cell{Public{x:Const I32=7;}};I32 main(){a:Const Cell[2];b:Cell[2]=a;Return b[1].x==7?0:1;}')

    def test_layout_cycles_include_array_elements_but_not_references(self):
        self.rejected('Class A{Public{a:A[2];}};I32 main(){Return 0;}', 'cyclic inheritance or by-value')
        self.rejected('Class A{Public{b:B[2];}};Class B{Public{a:A[2];}};I32 main(){Return 0;}',
                      'cyclic inheritance or by-value')
        self.run_source('Class A{Public{next:A*[2];}};I32 main(){a:A[2];Return a[0].next[1]==Null?0:1;}')

    def test_mismatched_array_copy_and_whole_array_member_access_reject(self):
        self.rejected('Class A{Public{x:I32;}};I32 main(){a:A[2];b:A[3]=a;Return 0;}', 'same element type and extent')
        self.rejected('Class A{Public{x:I32;}};Class B{Public{x:I32;}};I32 main(){a:A[2];b:B[2]=a;Return 0;}',
                      'same element type and extent')
        self.rejected('Class A{Public{x:I32;}};I32 main(){a:A[2];Return a.x;}', 'one class object or reference')
        self.rejected('Class A{Public{x:I32;}};I32 main(){a:A[2];one:A;one=a;Return 0;}', 'incompatible class value assignment')
        self.rejected('Class A{Public{x:I32;}};I32 main(){a:A[2];p:A*=&a;Return 0;}', 'array decay')
        self.rejected('Class A{Public{x:I32;}};I32 main(){a:A[2];Throw a;Return 0;}', 'class arrays by reference')

    def test_class_array_values_and_references_cross_archive(self):
        built, library = self.build('''Package Lib;Class Cell{Public{x:I32;I32 Read(){Return x;}}};
cells:Cell[2];Cell[2] Snapshot(){Return cells;}
Void Mutate values:Cell[2](){values[0].x=99;}
Void Touch values:Cell*(){values[1].x=42;}
I32 Original(){Return cells[0].x;}''',name='library',library=True)
        self.assertEqual(built.returncode,0,built.stderr)
        built, program = self.build('''I32 main(){a:Lib::Cell[2]=Lib::Snapshot();a[0].x=7;
Lib::Mutate(a);If(a[0].x!=7||Lib::Original()!=0){Return 1;}
Lib::Touch(a);p:Lib::Cell*=&a[1];Return p.Read()==42?0:2;}''',links=[library])
        self.assertEqual(built.returncode,0,built.stderr)
        run = subprocess.run([str(VM),str(program)],text=True,capture_output=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)

    def test_uncaught_main_exception_finishes_cross_archive_owners_once(self):
        built, library = self.build('''Package Lib;
Class Cell{Public{id:I32;~Cell(){Println(id);}}};
global:Cell[2];task_local:ThreadStore Cell[2];
Void Initialize(){global[0].id=1;global[1].id=2;task_local[0].id=4;task_local[1].id=5;}''',
                                    name='lifetimes',library=True)
        self.assertEqual(built.returncode,0,built.stderr)
        built, program = self.build('''global:Lib::Cell[1];task_local:ThreadStore Lib::Cell[1];
I32 main(){Lib::Initialize();global[0].id=3;task_local[0].id=6;
local:Lib::Cell[2];local[0].id=7;local[1].id=8;Throw 9;}''',links=[library])
        self.assertEqual(built.returncode,0,built.stderr)
        run = subprocess.run([str(VM),str(program)],text=True,capture_output=True,timeout=30)
        self.assertEqual(run.returncode,1,run.stdout+run.stderr)
        self.assertEqual(run.stdout,'8\n7\n6\n5\n4\n3\n2\n1\n')
        self.assertIn('CMotive user exception',run.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
