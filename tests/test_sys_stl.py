#!/usr/bin/env python3
"""Execute supplied STL API families using real managed template specializations."""
import random
import subprocess
import unittest
import test_sys_stdlib as system_tests

ROOT = system_tests.ROOT
COMPILER = system_tests.COMPILER
INCLUDE = system_tests.INCLUDE


class ManagedStl(unittest.TestCase):
    setUp = system_tests.SysExecution.setUp
    run_cmotive = system_tests.SysExecution.run_cmotive

    def test_numeric_and_string_vector_specializations(self):
        types = ["I8", "I16", "I32", "I64", "U8", "U16", "U32", "U64", "Char", "Uchar", "Char16", "Char32", "Float", "Double"]
        lines = ["Plugin Sys::STL;", "Int32 main () {"]
        for index, kind in enumerate(types):
            values = ["3.75", "1.25", "2.5"] if kind in ("Float", "Double") else ["3", "1", "2"]
            lines += [f"{{ values : Vector<{kind}>; values.PushBack(({kind}){values[0]}); values.PushBack(({kind}){values[1]}); values.PushBack(({kind}){values[2]});",
                      "values.Sort();",
                      f"If (values.Front() != ({kind}){values[1]} || values.Back() != ({kind}){values[0]} || values.BinarySearch(({kind}){values[2]}) != 1) {{ Return {index+1}; }}",
                      "values.StableSort(); If (values.Size() != 3 || values.Capacity() < 3) { Return 40; } }"]
        lines += ['strings : Vector<Char*>; strings.PushBack("z"); strings.PushBack("a"); strings.PushBack("m"); strings.StableSort(); If (strings.At(0)[0] != 97 || strings.BinarySearch("m") != 1) { Return 41; }',
                  'unsigneds : Vector<U64>; unsigneds.PushBack(18446744073709551615); unsigneds.PushBack(0); unsigneds.PushBack(9223372036854775808); unsigneds.Sort(); If (unsigneds.At(0) != 0 || unsigneds.At(2) != 18446744073709551615) { Return 42; }',
                  'Return 0; }']
        self.run_cmotive("\n".join(lines))

    def test_sequence_api_and_managed_iteration(self):
        self.run_cmotive('''Plugin Sys::STL;
Int32 main () {
  values : Vector<Int>; If (!values.Empty() || values.Size() != 0 || values.Front() != 0 || values.PopBack() != 0) { Return 1; }
  values.Reserve(10); If (values.Capacity() < 10 || values.MaxSize() != 1048576) { Return 2; }
  values.Assign(3,7); values.Set(1,4); values.Insert(99,8); values.Emplace(1,3); values.EmplaceBack(9);
  If (values.Size() != 6 || values.At(1) != 3 || values.Get(2) != 4 || values.Back() != 9 || values.At(99) != 0) { Return 3; }
  values.Erase(99); values.Erase(0); If (values.PopBack() != 9 || values.Size() != 4) { Return 4; }
  values.Resize(6); If (values.At(4) != 0 || values.At(5) != 0) { Return 5; }
  values.ResizeFill(8,12); If (values.At(7) != 12) { Return 6; }
  values.ResizeFill(2,99); values.ShrinkToFit(); If (values.Capacity() != 2 || values.At(0) != 3 || values.At(1) != 4) { Return 7; }
  pointer : Int* = (Int*)values.Data(); If (values.Begin() != (Void*)pointer || values.End() != (Void*)(pointer+2) || values.CBegin() != values.Begin() || values.CEnd() != values.End()) { Return 8; }
  reverse : Void* = values.RBegin(); If (*((Int*)reverse) != 4) { Return 9; } reverse = values.RNext(reverse); If (*((Int*)reverse) != 3 || values.RNext(reverse) != values.REnd()) { Return 10; }
  other : Vector<Int>; values.Swap(&other); If (!values.Empty() || other.Size() != 2 || !other.Contains(4) || other.LinearSearch(4) != 1) { Return 11; }
  other.Clear(); If (!other.Empty()) { Return 12; }
  list : List<Int>; dlist : Dlist<Double>; list.PushBack(8); dlist.PushBack(1.25); If (list.Get(0) != 8 || dlist.Get(0) != 1.25) { Return 13; }
  Return 0;
}''')

    def test_typed_map_key_ownership_values_and_bounds(self):
        self.run_cmotive('''Plugin Sys::STL;
Int32 main () {
  values : Map<Char*,Double>; key : Char[16] = "key"; values.Put(key,1.25); key[0] = 'x';
  If (values.At("key") != 1.25 || values.Contains(key)) { Return 1; }
  values.Insert("abc",2.5); values.InsertOrAssign("key",3.75); values.Emplace("xyz",5.0);
  If (values.Size() != 3 || values.Count("key") != 1 || values.Get("missing",9.0) != 9.0) { Return 2; }
  If (values.KeyAt(0)[0] != 97 || values.ValueAt(0) != 2.5 || *((Double*)values.Find("key")) != 3.75) { Return 3; }
  If (*((Double*)values.LowerBound("b")) != 3.75 || *((Double*)values.UpperBound("key")) != 5.0 || values.EqualRange("key") != values.Find("key")) { Return 4; }
  copy : Map<Char*,Double>; copy.Reserve(32); values.Swap(&copy); If (!values.Empty() || copy.Size() != 3) { Return 5; }
  copy.Erase("key"); If (copy.Contains("key") || copy.Size() != 2) { Return 6; }
  numbers : Map<U64,Float>; numbers.Put(18446744073709551615,(Float)1.25); numbers.Put(0,(Float)2.5); If (numbers.KeyAt(0) != 0 || numbers.At(18446744073709551615) != 1.25) { Return 7; }
  signedKeys : Map<Int,Int32>; signedKeys.Put(-9223372036854775808,17); signedKeys.Put(9223372036854775807,19); If (signedKeys.At(-9223372036854775808) != 17 || signedKeys.ValueAt(1) != 19) { Return 8; }
  Return 0;
}''')

    def test_map_family_duplicate_policy(self):
        lines = ["Plugin Sys::STL;", "Int32 main () {"]
        for family in ["Map", "Dict", "HashDict", "MultiDict", "MultiHashDict"]:
            multiple = family.startswith("Multi")
            lines += [f"{{ values : {family}<Char*,Int>; values.Put(\"a\",10); values.Put(\"a\",20);",
                      f"If (values.Count(\"a\") != {2 if multiple else 1} || values.At(\"a\") != {10 if multiple else 20}) {{ Return 1; }}",
                      'values.Erase("a");',
                      f"If (values.Size() != {1 if multiple else 0}) {{ Return 2; }}",
                      'values.Clear(); If (!values.Empty()) { Return 3; } }']
        lines += ["Return 0; }"]
        self.run_cmotive("\n".join(lines))

    def test_unordered_keys_rejected_before_container_mutation(self):
        self.run_cmotive('''Plugin Sys::STL;
Plugin Sys::Math;
Int32 main () {
  nan : Double = sqrt(-1.0); map : Map<Double,Int>; caught : Boolean = False;
  Try { map.Put(nan,1); } Catchall { caught = True; }
  If (!caught || !map.Empty() || map.Capacity() != 0) { Return 1; }
  map.Put(2.5,7); caught = False;
  Try { map.Put(nan,2); } Catchall { caught = True; }
  If (!caught || map.Size() != 1 || map.At(2.5) != 7) { Return 2; }
  tree : BTree<Float>; caught = False;
  Try { tree.Insert((Float)nan); } Catchall { caught = True; }
  If (!caught || !tree.Empty()) { Return 3; }
  tree.Insert((Float)1.25); caught = False;
  Try { tree.Insert((Float)nan); } Catchall { caught = True; }
  If (!caught || tree.Size() != 1 || tree.Min() != 1.25) { Return 4; }
  Return 0;
}''')

    def test_tree_facade_sorted_unique_invariants(self):
        lines = ["Plugin Sys::STL;", "Int32 main () {"]
        for family in ["BinaryTree", "BinarySearchTree", "BTree", "BPlusTree"]:
            lines += [f"{{ tree : {family}<Int>; index : Int = 0; While (index < 150) {{ tree.Insert((index*17)%37); index++; }}",
                      'If (tree.Size() != 37 || tree.Height() != 6 || tree.Min() != 0 || tree.Max() != 36) { Return 1; }',
                      'pointer : Int* = (Int*)tree.InOrderBegin(); index = 0; While (index < 37) { If (pointer[index] != index || !tree.Contains(index) || !tree.Find(index)) { Return 2; } index++; }',
                      'If (tree.InOrderEnd() != (Void*)(pointer+37)) { Return 3; }',
                      'index = 0; While (index < 37) { tree.Erase(index); index += 2; }',
                      'If (tree.Size() != 18 || tree.Height() != 5 || tree.Min() != 1 || tree.Max() != 35 || tree.Contains(2)) { Return 4; }',
                      'tree.Clear(); If (!tree.Empty() || tree.Height() != 0 || tree.Min() != 0 || tree.Max() != 0) { Return 5; } }']
        lines += ['fractions : BinarySearchTree<Double>; fractions.Insert(1.25); fractions.Insert(-2.5); fractions.Insert(1.25); If (fractions.Size() != 2 || fractions.Min() != -2.5) { Return 6; }', "Return 0; }"]
        self.run_cmotive("\n".join(lines))

    def test_vector_mutation_trace_against_list_oracle(self):
        rng = random.Random(0x5A11)
        model = []
        operations, indexes, values, sizes, expected, pops = [], [], [], [], [], []
        for _ in range(500):
            operation = rng.randrange(8)
            index = rng.randrange(24)
            value = rng.randrange(-1000, 1001)
            popped = 0
            if operation == 0:
                model.append(value)
            elif operation == 1:
                model.insert(min(index, len(model)), value)
            elif operation == 2:
                if index < len(model):
                    model.pop(index)
            elif operation == 3:
                if model:
                    popped = model.pop()
            elif operation == 4:
                model = model[:index] + [value] * max(0, index-len(model))
            elif operation == 5:
                if index < len(model):
                    model[index] = value
            elif operation == 6:
                model.sort()
            else:
                model.clear()
            operations.append(operation); indexes.append(index); values.append(value)
            sizes.append(len(model)); expected.extend(model); pops.append(popped)
        lines = ["Plugin Sys::STL;", "Int32 main () { vector : Vector<Int>; position : Uint = 0; iteration : Uint = 0;"]
        for name, data in [("operations", operations), ("indexes", indexes), ("values", values), ("sizes", sizes), ("expected", expected), ("pops", pops)]:
            lines += [f"{name} : Int[{len(data)}] = {{" + ",".join(map(str, data)) + "};"]
        lines += ['While (iteration < 500) { operation : Int = operations[iteration]; index : Uint = (Uint)indexes[iteration]; value : Int = values[iteration];',
                  'If (operation == 0) { vector.PushBack(value); }', 'Elif (operation == 1) { vector.Insert(index,value); }',
                  'Elif (operation == 2) { vector.Erase(index); }', 'Elif (operation == 3) { If (vector.PopBack() != pops[iteration]) { Return 1; } }',
                  'Elif (operation == 4) { vector.ResizeFill(index,value); }', 'Elif (operation == 5) { vector.Set(index,value); }',
                  'Elif (operation == 6) { vector.StableSort(); }', 'Else { vector.Clear(); }',
                  'If (vector.Size() != (Uint)sizes[iteration] || vector.Capacity() < vector.Size()) { Return 2; }',
                  'offset : Uint = 0; While (offset < vector.Size()) { If (vector.At(offset) != expected[position+offset]) { Println(iteration); Return 3; } offset++; }',
                  'position += vector.Size(); iteration++; } Return 0; }']
        self.run_cmotive("\n".join(lines))

    def test_map_mutation_trace_against_dictionary_oracle(self):
        rng = random.Random(0xD1C7)
        model = {}
        operations, keys, values, sizes, expected = [], [], [], [], []
        for _ in range(240):
            operation = rng.randrange(10)
            key = rng.randrange(-15, 16)
            value = rng.randrange(0, 10000)
            if operation < 6:
                model[key] = value
            elif operation < 9:
                model.pop(key, None)
            else:
                model.clear()
            operations.append(operation); keys.append(key); values.append(value)
            sizes.append(len(model)); expected.extend(model.get(k, -1) for k in range(-15,16))
        lines = ["Plugin Sys::STL;", "Int32 main () { map : Map<Int,Int>; iteration : Uint = 0;"]
        for name, data in [("operations", operations), ("keys", keys), ("values", values), ("sizes", sizes), ("expected", expected)]:
            lines += [f"{name} : Int[{len(data)}] = {{" + ",".join(map(str, data)) + "};"]
        lines += ['While (iteration < 240) { If (operations[iteration] < 6) { map.Put(keys[iteration],values[iteration]); } Elif (operations[iteration] < 9) { map.Erase(keys[iteration]); } Else { map.Clear(); }',
                  'If (map.Size() != (Uint)sizes[iteration] || map.Capacity() < map.Size()) { Return 1; }',
                  'key : Int = -15; While (key <= 15) { value : Int = expected[iteration*31+(Uint)(key+15)]; If (map.Get(key,-1) != value || map.Contains(key) != (value != -1) || map.Count(key) != (value != -1)) { Println(iteration); Return 2; } key++; }',
                  'position : Uint = 1; While (position < map.Size()) { If (map.KeyAt(position-1) >= map.KeyAt(position)) { Return 3; } position++; }',
                  'iteration++; } Return 0; }']
        self.run_cmotive("\n".join(lines))

    def test_iterator_lifetimes_and_capacity_failure(self):
        cases = [
            ('vector : Vector<Int>* = New Vector<Int>(); vector.PushBack(7); data : Int* = (Int*)vector.Data(); Delete vector; Return data[0];', "Delete"),
            ('vector : Vector<Int>; vector.PushBack(7); data : Int* = (Int*)vector.Data(); vector.Reserve(32); Return data[0];', "Delete"),
            ('map : Map<Char*,Int>; map.Put("owned",1); key : Char* = map.KeyAt(0); map.Erase("owned"); Return key[0];', "Delete"),
        ]
        for body, diagnostic in cases:
            with self.subTest(body=body):
                self.run_cmotive("Plugin Sys::STL;\nInt32 main () {" + body + "}", runtime_ok=False, diagnostic=diagnostic)
        self.run_cmotive('''Plugin Sys::STL;
Int32 main () { vector : Vector<Int>; vector.PushBack(7); caught : Boolean = False;
Try { vector.Reserve(1048577); } Catchall { caught = True; }
If (!caught || vector.Size() != 1 || vector.At(0) != 7) { Return 1; } Return 0; }''')

    def test_header_free_template_library_import(self):
        library = self.directory / "SysSTL.exz"
        result = subprocess.run([str(COMPILER), str(ROOT / "stdlib/SysSTL.CMOT"),
                                 "--library", "--module", "SysSTL", "-I", str(INCLUDE), "-o", str(library)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertTrue(library.is_file())
        self.run_cmotive('''Package Consumer;
Int32 main () { vector : Vector<Double>; vector.PushBack(2.5); vector.PushBack(1.25); vector.Sort();
map : Dict<Char*,Int>; map.Put("answer",42); tree : BPlusTree<Int>; tree.Insert(3); tree.Insert(1);
If (vector.Front() != 1.25 || map.At("answer") != 42 || tree.Min() != 1) { Return 1; } Return 0; }''', libraries=(library,))


if __name__ == "__main__":
    unittest.main(verbosity=2)
