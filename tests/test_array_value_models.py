"""Independent value-array state models and observable ownership traces.

The Python model stores ordinary lists of integers. It does not inspect PIR or
runtime array representation. Expected results are compared with real compiler
and Parrot executions, including separately compiled class libraries.
"""
from pathlib import Path
import os
import random
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get("CMOTIVE_BCC", ROOT / "bin/CMotiveBCC"))
VM = Path(os.environ.get("CMOTIVE_VM", ROOT / "bin/CMotive"))


class ArrayValueModels(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-array-model-")
        self.root = Path(self.temporary.name)
        self.sequence = 0

    def tearDown(self):
        self.temporary.cleanup()

    def build(self, body, *, library=False, links=()):
        self.sequence += 1
        source = self.root / ("unit" + str(self.sequence) + ".CMOT")
        output = source.with_suffix(".exz")
        source.write_text("#####CMotive\n" + body + "\n#####CMotive-End\n", encoding="utf-8")
        command = [str(BCC), str(source), "-o", str(output)]
        if library:
            command += ["--library"]
        for link in links:
            command += ["--link", str(link)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(output.is_file(), "compiler returned without an archive")
        return output

    def execute(self, body, expected="", *, links=(), exit_code=0):
        output = self.build(body, links=links)
        result = subprocess.run([str(VM), str(output)], capture_output=True,
                                text=True, timeout=120)
        self.assertEqual(result.returncode, exit_code, result.stderr)
        self.assertEqual(result.stdout, expected, result.stderr)

    def test_randomized_value_copy_assignment_and_retained_element_references(self):
        declarations = """
Class Cell{Public{value:I32;I32 Read(){Return value;}}};
Class Bank{Public{values:Cell[5];}};
Bank CopyBank source:Bank(){Return source;}
"""
        for separate_library in (False, True):
            with self.subTest(separate_library=separate_library):
                prefix = "Model::" if separate_library else ""
                links = [self.build("Package Model;" + declarations, library=True)] if separate_library else []
                model = [[0] * 5 for _ in range(3)]
                names = ("a", "b", "c")
                body = [f"{name}:{prefix}Bank;" for name in names]
                body += [f"alias{i}:{prefix}Cell*=&{name}.values[2];" for i, name in enumerate(names)]
                expected = []
                rng = random.Random(0xC016A22)
                for step in range(80):
                    action = rng.randrange(6)
                    destination, source = rng.randrange(3), rng.randrange(3)
                    index, other = rng.randrange(5), rng.randrange(5)
                    value = rng.randrange(-100000, 100001)
                    dst, src = names[destination], names[source]
                    if action == 0:
                        body.append(f"{dst}.values[{index}].value={value};")
                        model[destination][index] = value
                    elif action == 1:
                        body.append(f"{dst}.values[{index}]={src}.values[{other}];")
                        model[destination][index] = model[source][other]
                    elif action == 2:
                        body.append(f"{dst}={src};")
                        model[destination] = model[source].copy()
                    elif action == 3:
                        snapshot = model[source].copy()
                        body.append(f"{{snapshot:{prefix}Bank={src};{src}.values[{index}].value={value};{dst}=snapshot;}}")
                        model[source][index] = value
                        model[destination] = snapshot
                    elif action == 4:
                        body.append(f"alias{destination}.value={value};")
                        model[destination][2] = value
                    else:
                        body.append(f"{dst}={prefix}CopyBank({src});")
                        model[destination] = model[source].copy()
                    if step % 4 == 3:
                        for bank, name in enumerate(names):
                            for element in range(5):
                                body.append(f"Println({name}.values[{element}].Read());")
                                expected.append(str(model[bank][element]))
                            body.append(f"Println(alias{bank}.Read());")
                            expected.append(str(model[bank][2]))
                source_text = ("" if separate_library else declarations) + "I32 main(){" + "".join(body) + "Return 0;}"
                self.execute(source_text, "\n".join(expected) + "\n", links=links)

    def test_constructor_failure_and_containing_object_destruction_order(self):
        leaf = """Next:I32=0;FailAt:I32=0;
Class Leaf{Public{id:I32;Leaf(){id=++Next;If(id==FailAt){Throw 7;}}~Leaf(){Println(id);}}};
"""
        cases = [
            ("I32 main(){FailAt=3;Try{items:Leaf[5];}Catch n:I32{Println(100+n);}Return 0;}", "2\n1\n107\n"),
            ("Class Box{Public{first:Leaf;items:Leaf[3];last:Leaf;Box(){Println(90);}~Box(){Println(91);}}};I32 main(){FailAt=3;Try{box:Box;}Catch n:I32{Println(100+n);}Return 0;}", "2\n1\n107\n"),
            ("Class Box{Public{first:Leaf;items:Leaf[3];last:Leaf;Box(){Println(90);}~Box(){Println(91);}}};I32 main(){{box:Box;Println(80);}Return 0;}", "90\n80\n91\n5\n4\n3\n2\n1\n"),
            ("I32 main(){p:Leaf*=New Leaf[4];Println(80);Delete p;Return 0;}", "80\n4\n3\n2\n1\n"),
        ]
        for case, (body, expected) in enumerate(cases):
            with self.subTest(case=case):
                self.execute(leaf + body, expected)

    def test_task_local_array_owners_are_distinct_and_drained(self):
        self.execute("""
Created:I32=0;Alive:I32=0;
Class Track{Public{id:I32;Track(){id=++Created;Alive++;}~Track(){Alive--;}}};
store:Tstore Track[4];
Void* Worker data:Void*(){
 first:Track*=&store[0];last:Track*=&store[3];
 If(last.id-first.id!=3){Throw 71;}
 cmotive_sys_thread_yield();
 If(last.id-first.id!=3){Throw 72;}
 Return Null;
}
I32 main(){
 h1:Void*=cmotive_sys_thread_start((Void*)Worker,Null);
 h2:Void*=cmotive_sys_thread_start((Void*)Worker,Null);
 cmotive_sys_thread_join(h1);cmotive_sys_thread_join(h2);
 Println(Created);Println(Alive);Return 0;
}
""", "8\n0\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
