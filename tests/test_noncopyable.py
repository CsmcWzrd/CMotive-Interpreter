#!/usr/bin/env python3
"""Compile/run ownership policy; reject copies before replacing EXZ output."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from native_tools import command_path

ROOT = Path(__file__).resolve().parents[1]
OWNER = """
Class Owner NonCopyable {
    Public { value : I32 = 7; }
};
"""


class NonCopyable(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-noncopyable-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.sequence = 0

    def build(self, source, *, library=False, links=(), sentinel=False):
        self.sequence += 1
        path = self.directory / ("case_" + str(self.sequence) + ".CMOT")
        output = path.with_suffix(".exz")
        path.write_text("#####CMotive\n" + source + "\n#####CMotive-End\n")
        if sentinel:
            output.write_bytes(b"CMotive existing output sentinel\x00\xff")
        command = [str(command_path("compiler")), str(path), "-I", str(ROOT / "stdlib/include"), "-o", str(output)]
        if library:
            command.append("--library")
        for link in links:
            command += ["--link", str(link)]
        result = subprocess.run(command, capture_output=True, text=True, cwd=ROOT, timeout=120)
        return result, output

    def run_source(self, source, *, links=(), stdout=""):
        built, output = self.build(source, links=links)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = subprocess.run([str(command_path("vm")), str(output)], capture_output=True, text=True,
                                cwd=ROOT, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, stdout)

    def rejected(self, source, *, links=(), sentinel=False, diagnostic="NonCopyable"):
        result, output = self.build(source, links=links, sentinel=sentinel)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(diagnostic, result.stderr)
        if sentinel:
            self.assertEqual(output.read_bytes(), b"CMotive existing output sentinel\x00\xff")
        else:
            self.assertFalse(output.exists(), "Rejected ownership operation produced an EXZ archive")

    def test_fresh_construction_arrays_factories_and_pointer_lifetimes(self):
        self.run_source("""
Live : I32 = 0; Destroyed : I32 = 0;
Class Owner NonCopyable {
    Public {
        value : I32;
        Owner initial : I32 = 5 () { value = initial; Live++; }
        ~Owner () { Live--; Destroyed++; }
    }
};
Owner Factory () { Return New Owner(9); }
I32 Inspect value : Owner* () { Return value.value; }
I32 main () {
    {
        automatic : Owner;
        direct : Owner = New Owner(7);
        factory : Owner = Factory();
        allocated : Owner* = New Owner(11);
        alias : Owner* = allocated;
        elements : Owner[2] = {New Owner(3), New Owner(4)};
        If (Live != 6 || Inspect(&automatic) != 5 || direct.value != 7 || factory.value != 9) { Return 1; }
        If (alias != allocated || alias.value != 11 || elements[1].value != 4) { Return 2; }
        Delete allocated;
        If (Live != 5) { Return 3; }
    }
    Return Live == 0 && Destroyed == 6 ? 0 : 4;
}
""")

    def test_fresh_value_argument_transfers_one_owner(self):
        self.run_source("""
Destroyed : I32 = 0;
Class Owner NonCopyable {
    Public { value : I32 = 17; ~Owner () { Destroyed++; } }
};
Owner Create () { Return New Owner(); }
I32 Consume value : Owner () { Return value.value; }
I32 main () { result : I32 = Consume(Create()); Return result == 17 && Destroyed == 1 ? 0 : 1; }
""")

    def test_scalar_copy_assignment_self_assignment_and_casts_rejected(self):
        cases = {
            "copy initialization": "a : Owner; b : Owner = a;",
            "assignment": "a : Owner; b : Owner; b = a;",
            "self assignment": "a : Owner; a = a;",
            "explicit value cast": "a : Owner; b : Owner = (Owner)a;",
            "dereferenced pointer": "a : Owner; p : Owner* = &a; b : Owner = *p;",
            "opaque pointer cast": "a : Owner; p : Void* = (Void*)&a; b : Owner = (Owner)p;",
        }
        for label, body in cases.items():
            with self.subTest(case=label):
                self.rejected(OWNER + "I32 main () { " + body + " Return 0; }")

    def test_existing_value_arguments_and_return_copy_rejected(self):
        cases = [
            "Void Take item : Owner () {} I32 main () { item : Owner; Take(item); Return 0; }",
            "Class Receiver { Public { Void Take item : Owner () {} } }; I32 main () { item : Owner; r : Receiver; r.Take(item); Return 0; }",
            "Owner Copy item : Owner* () { Return *item; } I32 main () { item : Owner; Return 0; }",
            "Owner Copy () { item : Owner; Return item; } I32 main () { Return 0; }",
            "Fptr Void Callback item : Owner (); Void Take item : Owner () {} I32 main () { item : Owner; callback : Callback = Take; callback(item); Return 0; }",
            "Class Receiver { Public { Receiver item : Owner () {} } }; I32 main () { item : Owner; r : Receiver = New Receiver(item); Return 0; }",
            "global : Owner; Void Take item : Owner = global () {} I32 main () { Take(); Return 0; }",
        ]
        for index, body in enumerate(cases):
            with self.subTest(case=index):
                self.rejected(OWNER + body)

    def test_class_array_copy_assignment_elements_and_value_parameters_rejected(self):
        cases = [
            "I32 main () { a : Owner[2]; b : Owner[2] = a; Return 0; }",
            "I32 main () { a : Owner[2]; b : Owner[2]; b = a; Return 0; }",
            "I32 main () { a : Owner[2]; a = a; Return 0; }",
            "I32 main () { a : Owner[2]; b : Owner = a[0]; Return 0; }",
            "I32 main () { a : Owner; values : Owner[2] = {a}; Return 0; }",
            "Void Take values : Owner[2] () {} I32 main () { values : Owner[2]; Take(values); Return 0; }",
        ]
        for index, body in enumerate(cases):
            with self.subTest(case=index):
                self.rejected(OWNER + body)

    def test_inheritance_composition_nested_arrays_and_dynamic_fields_propagate(self):
        declarations = [
            ("Class Child Inherits Owner {};", "Child"),
            ("Class Child Inherits Owner {}; Class Grandchild Inherits Child {};", "Grandchild"),
            ("Class Box { Private { value : Owner; Block } };", "Box"),
            ("Class Box { Public { value : Owner[2]; } };", "Box"),
            ("Class Box { Public { value : Owner[2]; } }; Class Outer { Public { boxes : Box[2]; } };", "Outer"),
            ("Dynamic Struct DynamicOwner { value : Owner; };", "DynamicOwner"),
        ]
        for declaration, typename in declarations:
            with self.subTest(type=typename, declaration=declaration):
                self.rejected(OWNER + declaration + f"I32 main () {{ a : {typename}; b : {typename} = a; Return 0; }}")

    def test_public_snapshot_and_setters_cannot_copy_owned_fields(self):
        prefix = OWNER + "Class Box { Public { value : Owner; values : Owner[2]; } };"
        for body in ("a.Getall();", "a.Setall(a.value, a.values);", "a.Set@value(b);", "copy : Owner = a.Get@value();"):
            with self.subTest(body=body):
                self.rejected(prefix + "I32 main () { a : Box; b : Owner; " + body + " Return 0; }")

    def test_pointer_fields_remain_copyable_borrowed_references(self):
        self.run_source(OWNER + """
Class Borrower { Public { reference : Owner* = Null; } };
I32 main () {
    owner : Owner; first : Borrower; first.reference = &owner;
    second : Borrower = first; second.reference.value = 23;
    opaque : Void* = (Void*)&owner; typed : Owner* = (Owner*)opaque;
    Return owner.value == 23 && typed.value == 23 && first.reference == second.reference ? 0 : 1;
}
""")

    def test_default_construction_of_containing_and_derived_values_allowed(self):
        self.run_source(OWNER + """
Class Derived Inherits Owner { Public { other : I32 = 3; } };
Class Box { Public { value : Owner; values : Owner[2]; } };
I32 main () { derived : Derived; box : Box; Return derived.value == 7 && derived.other == 3 && box.value.value == 7 && box.values[1].value == 7 ? 0 : 1; }
""")

    def test_template_value_containers_and_noncopyable_templates(self):
        prefix = OWNER + "Template T : Type Class Box { Public { value : T; } };"
        self.rejected(prefix + "I32 main () { a : Box<Owner>; b : Box<Owner> = a; Return 0; }")
        self.run_source(prefix + "I32 main () { owner : Owner; a : Box<Owner*>; a.value = &owner; b : Box<Owner*> = a; Return b.value.value == 7 ? 0 : 1; }")
        self.rejected("Template T : Type Class Unique NonCopyable { Public { value : T; } }; I32 main () { a : Unique<I32>; b : Unique<I32> = a; Return 0; }")

    def test_ordinary_value_copy_and_const_copy_initialization_unchanged(self):
        self.run_source("""
Class Value { Public { x : I32 = 4; bytes : I32[2] = {1, 2}; } };
Class Fixed { Public { identity : Const I32 = 12; mutable : I32 = 5; } };
I32 main () {
    first : Value; second : Value = first; second.x = 9; second.bytes[0] = 8;
    If (first.x != 4 || first.bytes[0] != 1) { Return 1; }
    first = second; first = first;
    If (first.x != 9 || first.bytes[0] != 8) { Return 2; }
    fixed : Fixed; copied : Fixed = fixed; copied.mutable = 7;
    Return fixed.identity == 12 && copied.identity == 12 && fixed.mutable == 5 ? 0 : 3;
}
""")

    def test_header_free_export_import_preserves_explicit_and_effective_flags(self):
        library_source = """
Package Ownership {
    Class Owner NonCopyable { Public { value : I32 = 19; } };
    Class Derived Inherits Owner {};
    Class Box { Public { value : Owner; } };
    Template T : Type Class Generic { Public { value : T; } };
}
"""
        built, library = self.build(library_source, library=True)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.run_source("I32 main () { value : Ownership::Owner; pointer : Ownership::Owner* = &value; Return pointer.value == 19 ? 0 : 1; }", links=[library])
        for typename in ("Owner", "Derived", "Box"):
            with self.subTest(type=typename):
                self.rejected(f"I32 main () {{ first : Ownership::{typename}; second : Ownership::{typename} = first; Return 0; }}", links=[library])
        self.rejected("I32 main () { first : Ownership::Generic<Ownership::Owner>; second : Ownership::Generic<Ownership::Owner> = first; Return 0; }", links=[library])

    def test_actual_http_owner_copy_rejected_without_overwriting_output(self):
        self.rejected("""
Plugin Sys::Network;
I32 main () { first : HTTPClient; second : HTTPClient = first; first.Close(); second.Close(); Return 0; }
""", sentinel=True)

    def test_header_free_sys_http_owner_copy_rejected(self):
        self.rejected("""
I32 main () { first : Sys::Network::HTTPClient; second : Sys::Network::HTTPClient = first; Return 0; }
""", links=[ROOT / "stdlib/Sys.exz"], sentinel=True)

    def test_actual_stl_owning_containers_reject_value_copy(self):
        for typename in ("Vector<I32>", "List<I32>", "Dlist<I32>", "Map<I32,I32>", "Dict<Char*,I32>", "BinaryTree<I32>", "BPlusTree<I32>"):
            with self.subTest(type=typename):
                self.rejected("Plugin Sys::STL;\nI32 main () { first : " + typename + "; second : " + typename + " = first; Return 0; }")
        self.rejected("I32 main () { first : Sys::STL::Vector<I32>; second : Sys::STL::Vector<I32> = first; Return 0; }",
                      links=[ROOT / "stdlib/SysSTL.exz"])

    def test_actual_stl_explicit_swap_retains_single_owners(self):
        self.run_source("""
Plugin Sys::STL;
I32 main () {
    first : Vector<I32>; second : Vector<I32>;
    first.PushBack(17); first.Swap(&second);
    If (!first.Empty() || second.Size() != 1 || second.At(0) != 17) { Return 1; }
    left : Map<I32,I32>; right : Map<I32,I32>;
    left.Put(3, 19); left.Swap(&right);
    Return left.Empty() && right.Size() == 1 && right.At(3) == 19 ? 0 : 2;
}
""")


if __name__ == "__main__":
    unittest.main(verbosity=2)
