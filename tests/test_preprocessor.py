#!/usr/bin/env python3
"""Boundary/semantic tests for the native interpreter preprocessor."""
import ctypes as C
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from native_tools import load_fixture

ROOT=Path(__file__).resolve().parents[1]
api=load_fixture("fixture_preprocessor")
if api is None:
    if os.name == "nt" or os.uname().sysname != "Linux":
        raise RuntimeError("Use the configured native CMake preprocessor fixture on this host.")
    BUILD=tempfile.TemporaryDirectory(prefix="cmotive-pp-tests-")
    LIB=Path(BUILD.name)/"source.so"
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-Wall","-Wextra","-Wpedantic","-Werror",
                    "-shared","-fPIC",str(ROOT/"src/source.c"),str(ROOT/"src/preprocess.c"),
                    str(ROOT/"src/platform.c"),"-o",str(LIB)],check=True)
    api=C.CDLL(str(LIB))
class Source(C.Structure):
    _fields_=[("text",C.c_void_p),("dependencies",C.POINTER(C.c_char_p)),("dependency_count",C.c_size_t)]
api.cm_source_read.argtypes=[C.c_char_p,C.POINTER(C.c_char_p),C.c_size_t,C.POINTER(Source),C.c_char_p,C.c_size_t]
api.cm_source_free.argtypes=[C.POINTER(Source)]

class PreprocessorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="cmotive-preprocess-")
        self.root=Path(self.temp.name);self.path=self.root/"main.CMOT"
    def tearDown(self):self.temp.cleanup()
    def source(self,text,path=None):
        path=path or self.path;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text("#####CMotive\n"+text+"\n#####CMotive-End\n");return path
    def preprocess(self,text=None,dirs=()):
        if text is not None:self.source(text)
        result=Source();error=C.create_string_buffer(4096)
        inc=(C.c_char_p*len(dirs))(*[os.fsencode(d) for d in dirs])
        rc=api.cm_source_read(os.fsencode(self.path),inc,len(dirs),C.byref(result),error,len(error))
        if rc:raise ValueError(error.value.decode())
        try:return C.string_at(result.text).decode()
        finally:api.cm_source_free(C.byref(result))
    def expect(self,text,needle):self.assertIn(needle,self.preprocess(text))
    def reject(self,text):
        with self.assertRaises(ValueError):self.preprocess(text)

    def test_replace_define_and_recursive_expansion(self):
        self.expect("Replace X 12;\n#define Y (X + 30)\nI32 main () { Return Y; }","Return (12 + 30);")
        self.expect("#define A B\n#define B 7\n#undef B\nReplace B 42;\nReturn A;","Return 42;")
        self.expect("#define GUARD\n#if defined(GUARD) && !defined(MISSING)\nReturn 42;\n#else\nwrong\n#endif","Return 42;")
        self.expect("#define A 1\n#define A 2\nReturn A;","Return 2;")

    def test_function_macros_nested_and_quoted_arguments(self):
        self.expect("Replace SUM(x,y) ((x)+(y));\nReturn SUM(20,22);","Return ((20)+(22));")
        self.expect("#define INC(x) ((x)+1)\nReturn INC(INC(40));","Return ((((40)+1))+1);")
        self.expect("#define GET() 42\nReturn GET();","Return 42;")
        self.expect('#define PICK(a,b) b\nPrint(PICK("a,b", "value"));','Print( "value");')
        self.expect('#define TEXT(x) "x"\nPrint(TEXT(42));','Print("x");')
        self.expect("#define FN(x) x\nFN;","FN;")

    def test_identifiers_strings_and_comments(self):
        text=self.preprocess('#define X 42\n// X must not become source\nPrint("X // /*"); /* X */\nXray : I32 = X;\n/*\n#define X 99\n#include "missing.HMOT"\n*/\nReturn X;')
        self.assertIn('Print("X // /*");',text)
        self.assertIn("Xray : I32 = 42;",text);self.assertIn("Return 42;",text)
        self.assertNotIn("99",text)
        self.expect("#define X 42\n1X;","1X;")

    def test_if_precedence_defined_short_circuit_and_ternary(self):
        cases={
            "1 + 2 * 3 == 7":True,"(1 + 2) * 3 == 9":True,
            "(8 >> 2) == 2 && (1 << 3) == 8":True,
            "(7 & 3) == 3 && (4 | 1) == 5 && (7 ^ 2) == 5":True,
            "0 && 1 / 0":False,"1 || 1 / 0":True,
            "1 ? 42 : 1 / 0":True,"0 ? 1 / 0 : 42":True,
            "!True || False":False,"-5 / 2 == -2 && -5 % 2 == -1":True,
            "'a' == 97 && '\\n' == 10":True,"UNDEFINED_MACRO":False,
            "~0 == -1":True,"(0x20 + 010) == 40":True,
            "defined(__CMOTIVE_INTERPRETER__) && __CMOTIVE_EXZ_VERSION__ == 2":True,
        }
        for expression,expected in cases.items():
            with self.subTest(expression=expression):
                text=self.preprocess(f"#if {expression}\nYES\n#else\nNO\n#endif")
                self.assertEqual(text.strip(),"YES" if expected else "NO")

    def test_nested_conditional_selection(self):
        text=self.preprocess("#define X 12\n#if 0\n#if 1 / 0\nBAD1\n#endif\n#elif X == 12\n#ifndef MISSING\nGOOD\n#else\nBAD2\n#endif\n#else\nBAD3\n#endif")
        self.assertEqual(text.strip(),"GOOD")
        text=self.preprocess("Replace X 12;\nPlugswitch\nPlugcase DEFINED: (X >= 10) && (X <= 100)\nGOOD\nPlugswitch\nPlugcase DEFINED: 0\nBAD\nPlugdefault\nNESTED\nPlugend\nPlugcase Defined: 1\nBAD2\nPlugdefault\nBAD3\nPlugend")
        self.assertEqual(text.split(),["GOOD","NESTED"])

    def test_platform_plugcase_selection(self):
        text=self.preprocess("Plugswitch\nPlugcase OS: WIN32, WIN64\nWINDOWS\nPlugcase OS: LINUX, MACOS, UNIX\nUNIX\nPlugdefault\nOTHER\nPlugend\nPlugswitch\nPlugcase ENDIAN: LITTLE\nLE\nPlugcase ENDIAN: BIG\nBE\nPlugend\nPlugswitch\nPlugcase PROCESSOR: X64, X86, ARM64, ARM32\nCPU\nPlugdefault\nOTHERCPU\nPlugend")
        self.assertIn("WINDOWS" if os.name=="nt" else "UNIX",text)
        self.assertEqual(sum(word in text.split() for word in ("LE","BE")),1)
        self.assertIn("CPU",text)

    def test_guarded_and_inactive_includes(self):
        self.source("#ifndef A_GUARD\n#define A_GUARD\n#include \"b.HMOT\"\nReplace VALUE 42;\n#endif",self.root/"a.HMOT")
        self.source("#ifndef B_GUARD\n#define B_GUARD\n#include \"a.HMOT\"\n#endif",self.root/"b.HMOT")
        text=self.preprocess('#if 0\n#include "missing.HMOT"\n#endif\n#define HEADER "a.HMOT"\n#include HEADER\nReturn VALUE;')
        self.assertIn("Return 42;",text)
        self.source('#pragma once\n#include "once.HMOT"\n#define ONCE 7',self.root/"once.HMOT")
        self.expect('#include "once.HMOT"\nReturn ONCE;',"Return 7;")
        self.source('#include "cycle.HMOT"',self.root/"cycle.HMOT")
        self.reject('#include "cycle.HMOT"')
        self.source('#ifndef EARLY_GUARD\n#define EARLY_GUARD\n#endif\n#include "early.HMOT"',self.root/"early.HMOT")
        self.reject('#include "early.HMOT"')

    def test_include_fallback_to_existing_regular_file(self):
        first=self.root/"empty search";first.mkdir()
        second=self.root/"library headers ü";second.mkdir()
        self.source("Replace SELECTED 42;",second/"nested/Choice.HMOT")
        self.assertIn("Return 42;",self.preprocess(
            '#include "nested/Choice.HMOT"\nReturn SELECTED;', (first,second)))
        # A directory with a header-shaped name is not a readable header.
        (self.root/"nested/Choice.HMOT").mkdir(parents=True)
        self.assertIn("Return 42;",self.preprocess(
            '#include "nested/Choice.HMOT"\nReturn SELECTED;', (first,second)))

    def test_local_regular_header_precedes_include_root(self):
        inc=self.root/"external";inc.mkdir()
        self.source("Replace SELECTED 9;",inc/"Choice.HMOT")
        self.source("Replace SELECTED 42;",self.root/"Choice.HMOT")
        self.assertIn("Return 42;",self.preprocess(
            '#include "Choice.HMOT"\nReturn SELECTED;', (inc,)))

    def test_plugin_fallback_to_second_extension_and_directory(self):
        inc=self.root/"lib";inc.mkdir()
        self.source("Replace SELECTED 42;",inc/"Package/Tool.HMTV")
        self.assertIn("Return 42;",self.preprocess(
            "Plugin Package::Tool;\nReturn SELECTED;", (inc,)))

    def test_include_rejects_directory_argument_that_is_file(self):
        regular=self.source("Return 1;",self.root/"not-directory.HMOT")
        with self.assertRaises(ValueError):
            self.preprocess("Return 0;", (regular,))

    def test_include_rejects_symlink_escape(self):
        with tempfile.TemporaryDirectory(prefix="cmotive-outside-") as outside:
            external=self.source("Return 9;",Path(outside)/"External.HMOT")
            try:
                (self.root/"Escape.HMOT").symlink_to(external)
            except (OSError,NotImplementedError):
                self.skipTest("host cannot create file symlinks")
            self.reject('#include "Escape.HMOT"')

    def test_plugin_resolution_requires_marked_sources(self):
        self.source("Replace VALUE 42;",self.root/"example/Tools.HMTV")
        self.expect("Plugin example::Tools;\nReturn VALUE;","Return 42;")
        self.reject("Plugin Sys::DoesNotExist;\nReturn 0;")
        (self.root/"example/Tools.HMTV").write_text("Replace VALUE 9;\n")
        self.reject("Plugin example::Tools;\nReturn VALUE;")

    def test_logical_line_continuation(self):
        self.expect("#define ADD(x,y) \\\n ((x) + \\\n (y))\nReturn ADD(20,22);","Return ((20) +  (22));")
        self.reject("#define X \\")

    def test_contains_raw_literals(self):
        text=self.preprocess('#define X 42\nPrintln(Contains { X /{escaped/} {nested} //// "quotes" \\path\n#include "missing.HMOT"\nReplace X 9;\n/* literal comment */\nहैलो 世界 });\nReturn X;')
        self.assertIn('Println(" X {escaped} {nested} // \\"quotes\\" \\\\path\\n#include \\"missing.HMOT\\"\\nReplace X 9;\\n/* literal comment */\\nहैलो 世界 ");',text)
        self.assertIn("Return 42;",text)
        self.expect('Print(Contains\n  {text});','Print("text");')
        self.expect('Print(Cont\\\nains {literal});','Print("literal");')
        self.expect('Print("Contains {unchanged}");','Print("Contains {unchanged}");')
        self.expect('flag : I32 = value.Contains(42);','value.Contains(42)')
        self.expect('/* Contains {not a literal */\nReturn 42;','Return 42;')
        self.expect('// Contains {not a literal\nReturn 42;','Return 42;')
        self.expect('Print(Contains {backslash\\\nline});','Print("backslash\\\\\\nline");')
        self.reject('Print(Contains {unclosed);')
        self.reject('Print(Contains {'+'{'*256+'}'*257+');')
        self.reject('Print(Contains {'+'x'*(1024*1024)+'});')

    @unittest.skipUnless((ROOT/'bin/CMotiveBCC').exists() and (ROOT/'bin/CMotive').exists(),"native tool binaries not built")
    def test_native_contains_execution(self):
        # Exact bytes, including embedded newlines and directive-like text,
        # demonstrate that the actual compiler and VM receive one string token.
        self.source('#define X 42\nI32 main () {\nPrintln(Contains { X /{escaped/} {nested} //// "quotes" \\path\n#include "missing.HMOT"\nReplace X 9;\n/* literal comment */\nहैलो 世界 });\nPrintln(X);\nReturn 0;\n}')
        out=self.root/'raw.exz'
        compile=subprocess.run([str(ROOT/'bin/CMotiveBCC'),str(self.path),'-o',str(out)],capture_output=True,text=True,timeout=20)
        self.assertEqual(compile.returncode,0,compile.stderr)
        run=subprocess.run([str(ROOT/'bin/CMotive'),str(out)],capture_output=True,text=True,timeout=10)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(run.stdout,' X {escaped} {nested} // "quotes" \\path\n#include "missing.HMOT"\nReplace X 9;\n/* literal comment */\nहैलो 世界 \n42\n')

    def test_malformed_conditionals_and_macro_rejection(self):
        cases=["#else","#endif","#elif 1","#if 1\nX","#if 1\n#else\n#else\n#endif",
               "#if 0\n#else\n#elif 1\n#endif","Plugswitch\nPlugcase DEFINED: 1\nX",
               "Plugcase DEFINED: 1","Plugswitch\nPlugdefault\nPlugcase OS: LINUX\nPlugend",
               "Plugswitch\n#if 1\nPlugend\n#endif","#pragma once extra","#unknown X",
               "#define 7BAD 1","Replace X 1","#define F(x,x) x","#define F(...) 1",
               "#define F(x) #x","#define JOIN(x,y) x ## y","#undef X extra",
               "#define A B\n#define B A\nReturn A;","#define F(x) F(x)\nReturn F(1);",
               "#define F(x,y) x+y\nReturn F(1);","#define F(x) x\nReturn F(1,2);",
               "#if 1 / 0\nX\n#endif","#if 1 << 64\nX\n#endif",
               "#if 9223372036854775807 + 1\nX\n#endif","#if -1 << 2\nX\n#endif",
               "#if 3037000500 * 3037000500\nX\n#endif","#if defined()\nX\n#endif",
               "#if 'x\nX\n#endif","Plugswitch\nPlugcase OS: LINUX,\nX\nPlugend",
               "Plugswitch\nPlugcase BAD: X\nX\nPlugend","#if 1 unexpected\nX\n#endif"]
        for text in cases:
            with self.subTest(text=text):self.reject(text)

    def test_expression_and_conditional_resource_limits(self):
        self.reject("#if "+"("*200+"1"+")"*200+"\nX\n#endif")
        self.reject("#if "+"1 ? 1 : "*200+"0\nX\n#endif")
        self.reject("#if 1\n"*129+"X\n"+"#endif\n"*129)
        definitions="\n".join(f"#define M{i} M{i+1}" for i in range(80))
        self.reject(definitions+"\n#define M80 1\nReturn M0;")

if __name__=="__main__":unittest.main(verbosity=2)
