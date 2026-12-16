#!/usr/bin/env python3
"""Independent CLI, include-boundary, and package-interface regressions.

These tests exercise actual native tools and execute only compiler-generated
programs. Rehashed malformed archives are used for verification/link rejection,
never as untrusted execution inputs. Python is test tooling only.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import unittest
import lzma
from native_tools import command_path, module_abi, verify_native_binary

ROOT=Path(__file__).resolve().parents[1]
BCC=command_path('compiler')
VM=command_path('vm')
BEGIN=b"#####CMotive\n"
END=b"#####CMotive-End\n"
BODY=b"I32 main () { Return 42; }\n"
SOURCE=BEGIN+BODY+END
MODULE_HEADER=f'// CMOTIVE-MODULE {module_abi()}'

def pad(data): return data+bytes(-len(data)%4096)

def change_interfaces(blob, change):
    """Rebuild checksums correctly so validation reaches compiler metadata."""
    decoder=lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    raw=decoder.decompress(blob)
    assert decoder.eof and raw[:8]==b"CMEXZ002"
    count=struct.unpack_from("<I",raw,16)[0]
    result=bytearray(raw[:4096]); pos=4096
    for i in range(count):
        h=bytearray(raw[pos:pos+4096]); pos+=4096
        _,n,ds,ms,dp,mp=struct.unpack_from("<IIQQQQ",h)
        name=bytes(h[104:104+n]).decode()
        interface=raw[pos:pos+ms].decode(); pos+=mp
        payload=raw[pos:pos+ds]; pos+=dp
        interface=change(name,interface).encode()
        struct.pack_into("<Q",h,16,len(interface))
        struct.pack_into("<Q",h,32,len(pad(interface)))
        h[72:104]=hashlib.sha256(interface).digest()
        result+=h+pad(interface)+pad(payload)
    assert pos==len(raw)
    struct.pack_into("<Q",result,24,len(result))
    result[64:96]=hashlib.sha256(result[4096:]).digest()
    return pad(lzma.compress(result,format=lzma.FORMAT_XZ,check=lzma.CHECK_CRC64))

class DriverHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BCC.is_file() or not VM.is_file():
            raise RuntimeError("Build the native CMotive and CMotiveBCC commands before running this suite")
        for command in (BCC,VM): verify_native_binary(command)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="cmotive-driver-tests-")
        self.root=Path(self.tmp.name)
        self.source=self.root/"main.CMOT"; self.source.write_bytes(SOURCE)
        self.output=self.root/"main.exz"

    def tearDown(self): self.tmp.cleanup()

    def run_tool(self,tool,*args,expected=None,timeout=15,env=None):
        result=subprocess.run([str(tool),*map(str,args)],capture_output=True,text=True,encoding='utf-8',
                              timeout=timeout,cwd=self.root,env=env)
        if expected is not None:
            self.assertEqual(result.returncode,expected,f"{args}\n{result.stdout}\n{result.stderr}")
        self.assertNotIn("AddressSanitizer",result.stderr)
        self.assertNotIn("runtime error:",result.stderr)
        self.assertGreaterEqual(result.returncode,0,"tool crashed from a signal")
        if os.name=='nt':
            self.assertLess(result.returncode,0x80000000,"native Windows process exception or loader failure")
        return result

    def compile(self,*extra,expected=0):
        return self.run_tool(BCC,self.source,"-o",self.output,*extra,expected=expected)

    def assert_rejected_preserving(self,*extra,source=None):
        sentinel=b"previous output must remain unchanged\x00"
        self.output.write_bytes(sentinel)
        if source is not None: self.source.write_bytes(source)
        r=self.run_tool(BCC,self.source,"-o",self.output,*extra)
        self.assertNotEqual(r.returncode,0,r.stdout)
        self.assertEqual(self.output.read_bytes(),sentinel)
        self.assertFalse(list(self.root.glob("*.tmp-*")))
        return r

    def compile_library(self,name="answer",body="I32 answer () { Return 42; }",links=()):
        src=self.root/(name+".HMOT"); src.write_text("#####CMotive\n"+body+"\n#####CMotive-End\n")
        out=self.root/(name+".exz")
        arguments=[]
        for library in links: arguments.extend(("--link",library))
        self.run_tool(BCC,src,"--library","-o",out,*arguments,expected=0)
        return out

    def test_source_extensions_and_case_sensitive_envelopes(self):
        for ext in ("CMOT","CMTV","HMOT","HMTV","cmot","cmtv","hmot","hmtv","CmOt"):
            for ending in (b"\n",b"\r\n"):
                with self.subTest(extension=ext,ending=ending):
                    self.source=self.root/("main."+ext)
                    self.source.write_bytes(SOURCE.replace(b"\n",ending))
                    self.compile(); self.run_tool(VM,self.output,expected=42)

    def test_invalid_marker_and_encoding_matrix(self):
        bad=[BODY,BEGIN+BODY, BODY+END, b"\n"+SOURCE, b" "+SOURCE,
             SOURCE.replace(b"#####CMotive\n",b"#####cmotive\n",1),
             SOURCE.replace(b"#####CMotive-End",b"#####CMotive-end"),
             SOURCE.replace(b"#####CMotive\n",b"#####CMotive \n",1),
             SOURCE.replace(b"#####CMotive-End",b" #####CMotive-End"),
             SOURCE+b"\n",SOURCE+b"// comment",b"\xef\xbb\xbf"+SOURCE,
             BEGIN+b"\xff"+BODY+END,BEGIN+b"\xc0\x80"+BODY+END,
             BEGIN+b"\xed\xa0\x80"+BODY+END,BEGIN+b"\xf4\x90\x80\x80"+BODY+END,
             BEGIN+b"\x00"+BODY+END,BEGIN+BODY+b"\r"+END,
             BEGIN+b"#####CMotive-End\n"+BODY+END]
        for n,source in enumerate(bad):
            with self.subTest(case=n): self.assert_rejected_preserving(source=source)
        self.source.write_bytes(SOURCE[:-1]); self.compile(); self.run_tool(VM,self.output,expected=42)

    def test_markers_precede_link_processing(self):
        r=self.assert_rejected_preserving("--link",self.root/"missing.exz",source=BODY)
        self.assertIn("boundary",r.stderr.lower())
        self.assertNotIn("cannot open",r.stderr.lower())

    def test_combined_link_interface_limit_counts_newlines_and_terminator(self):
        library = self.compile_library()
        header = MODULE_HEADER+'\n// CMENGINE parrot-8.2-pbc-13.1\n// CMSOURCE '+('0'*64)+'\n// '
        # Each metadata block is individually valid. The aggregate needs an
        # extra newline per member and a final NUL, exceeding64MiB by one byte.
        # These rehashed structural fixtures are linked with --check, never run.
        metadata = header + 'x'*((1024*1024-1)-len(header))
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
        template = decoder.decompress(change_interfaces(library.read_bytes(),lambda _name,_text: metadata))
        self.assertTrue(decoder.eof)
        self.assertFalse(any(decoder.unused_data))
        links=[]
        for index in range(64):
            raw=bytearray(template)
            name=f'boundary{index:02}.LIBCMOT'.encode()
            struct.pack_into('<I',raw,4096+4,len(name))
            raw[4096+104:8192]=bytes(4096-104)
            raw[4096+104:4096+104+len(name)]=name
            raw[64:96]=hashlib.sha256(raw[4096:]).digest()
            path=self.root/f'boundary{index:02}.exz'
            path.write_bytes(pad(lzma.compress(raw,format=lzma.FORMAT_XZ,check=lzma.CHECK_CRC64)))
            links += ['--link',path]
        sentinel=b'old output remains intact'
        self.output.write_bytes(sentinel)
        result=self.run_tool(BCC,self.source,'--check','-o',self.output,*links,expected=1,timeout=60)
        self.assertIn('combined interface limit exceeded',result.stderr)
        self.assertEqual(self.output.read_bytes(),sentinel)

    def test_invalid_included_source_and_valid_mixed_extensions(self):
        for ext in ("CMOT","CMTV","HMOT","HMTV"):
            with self.subTest(extension=ext):
                header=self.root/("helper."+ext)
                body=f'#include "{header.name}"\nI32 main () {{ Return answer(); }}\n'.encode()
                self.source.write_bytes(BEGIN+body+END)
                header.write_bytes(b"I32 answer () { Return 42; }\n")
                self.assert_rejected_preserving()
                header.write_bytes(BEGIN+b"I32 answer () { Return 42; }\n"+END)
                self.compile(); self.run_tool(VM,self.output,expected=42)

    def test_include_cycles_escape_and_deduplication(self):
        h=self.root/"loop.HMOT"
        self.source.write_bytes(BEGIN+b'#include "loop.HMOT"\n'+BODY+END)
        h.write_bytes(BEGIN+b'#include "main.CMOT"\n'+END)
        r=self.assert_rejected_preserving(); self.assertIn("cyclic",r.stderr)
        other=self.root/"outside"; other.mkdir(); allowed=self.root/"allowed"; allowed.mkdir()
        self.source=allowed/"main.CMOT"
        outside=other/"helper.HMOT"; outside.write_bytes(BEGIN+b"I32 answer () { Return 42; }\n"+END)
        for include in ("../outside/helper.HMOT",str(outside)):
            self.source.write_text(f'#####CMotive\n#include "{include}"\nI32 main () {{ Return answer(); }}\n#####CMotive-End\n')
            self.assert_rejected_preserving()
        if hasattr(os,"symlink"):
            (allowed/"alias.HMOT").symlink_to(outside)
            self.source.write_bytes(BEGIN+b'#include "alias.HMOT"\nI32 main () { Return answer(); }\n'+END)
            self.assert_rejected_preserving()
        self.source.write_bytes(BEGIN+b'#include "helper.HMOT"\n#include "helper.HMOT"\nI32 main () { Return answer(); }\n'+END)
        self.compile("-I",other); self.run_tool(VM,self.output,expected=42)

    def test_comment_directives_do_not_read_files(self):
        self.source.write_bytes(BEGIN+b'/*\n#include "missing.HMOT"\n*/\n// #include "missing.HMOT"\n'+BODY+END)
        self.compile(); self.run_tool(VM,self.output,expected=42)

    def test_native_extensions_and_options_rejected(self):
        for extra in ("-c","--emit-c","-lstdc++","-L/usr/lib"):
            with self.subTest(option=extra): self.assert_rejected_preserving(extra)
        for ext in ("o","class","a","dll","so","c","pir","pbc","exz"):
            file=self.root/("input."+ext); file.write_bytes(SOURCE)
            r=self.run_tool(BCC,file,"-o",self.output)
            self.assertNotEqual(r.returncode,0)
        self.compile()
        for ext in ("o","pbc","EXZ"):
            renamed=self.root/("renamed."+ext); renamed.write_bytes(self.output.read_bytes())
            self.assertNotEqual(self.run_tool(VM,renamed).returncode,0)

    def test_diagnostic_pir_refuses_existing_aliases(self):
        original=self.source.read_bytes()
        targets=[self.source,self.root/"diagnostic.pir"]
        targets[1].write_bytes(b"existing diagnostic")
        if hasattr(os,"symlink"):
            alias=self.root/"source-alias.pir"; alias.symlink_to(self.source); targets.append(alias)
        if hasattr(os,"link"):
            alias=self.root/"hard-alias.pir"; os.link(self.source,alias); targets.append(alias)
        for target in targets:
            with self.subTest(target=target.name):
                before=target.read_bytes(); self.assert_rejected_preserving("--emit-pir",target)
                self.assertEqual(target.read_bytes(),before); self.assertEqual(self.source.read_bytes(),original)

    def test_repeated_compilation_is_reproducible_across_allocator_patterns(self):
        # Multiple functions grow the runtime's debug-line storage. On glibc,
        # allocator fill patterns expose unwritten bytes that can leak into PBC.
        # Other allocators/sanitizers may ignore MALLOC_PERTURB_; identical
        # complete archives and real execution remain required on those hosts.
        declarations=[]; expected=0
        for index in range(4):
            increments=range(1,index+2)
            expected+=sum(increments)
            declarations.append(
                f'I32 Step{index} value : I32 () {{ result : I32 = value; '+
                ''.join(f'result += {value};' for value in increments)+
                ' Return result; }')
        declarations.append(
            'I32 main () { total : I32 = 0; '+
            ''.join(f'total=Step{index}(total);' for index in range(4))+
            ' Println(total); Return 0; }')
        self.source.write_bytes(BEGIN+'\n'.join(declarations).encode()+b'\n'+END)
        pirs=[]; archives=[]
        for pattern in (17,85,170,239):
            with self.subTest(allocator_pattern=pattern):
                environment=os.environ.copy()
                environment['MALLOC_PERTURB_']=str(pattern)
                pir=self.root/f'allocator-{pattern}.pir'
                archive=self.root/f'allocator-{pattern}.exz'
                compiled=self.run_tool(
                    BCC,self.source,'--module','DebugGrowth','--emit-pir',pir,
                    '-o',archive,expected=0,timeout=30,env=environment)
                self.assertEqual(compiled.stdout,'')
                self.assertEqual(compiled.stderr,'')
                executed=self.run_tool(VM,archive,expected=0,timeout=30)
                self.assertEqual(executed.stdout,f'{expected}\n')
                self.assertEqual(executed.stderr,'')
                pirs.append((pattern,pir.read_bytes()))
                archives.append((pattern,archive.read_bytes()))
        self.assertEqual(len(pirs),4)
        self.assertEqual(len({data for _,data in pirs}),1,
                         'PIR changed across allocator patterns: '+repr(
                             [(pattern,hashlib.sha256(data).hexdigest()) for pattern,data in pirs]))
        self.assertEqual(len({data for _,data in archives}),1,
                         'EXZ changed despite identical source, module name and PIR: '+repr(
                             [(pattern,hashlib.sha256(data).hexdigest()) for pattern,data in archives]))

    def test_library_run_link_kind_and_metadata_collisions(self):
        lib=self.compile_library()
        r=self.run_tool(VM,lib); self.assertNotEqual(r.returncode,0); self.assertIn("WARNING",r.stderr)
        self.source.write_bytes(BEGIN+b"I32 main () { Return answer(); }\n"+END)
        self.compile("--link",lib); self.run_tool(VM,self.output,expected=42)
        inspect=json.loads(self.run_tool(VM,"--inspect",self.output,expected=0).stdout)
        self.assertEqual(inspect["kind"],"executable"); self.assertEqual(len(inspect["entries"]),2)
        appbytes=self.output.read_bytes(); executable=self.root/"executable.exz"; executable.write_bytes(appbytes)
        self.assert_rejected_preserving("--link",executable)
        duplicate=self.compile_library("second","I32 answer () { Return 43; }")
        self.assert_rejected_preserving("--link",lib,"--link",duplicate)

    def test_dependencies_initialize_before_users(self):
        # Filename sorting intentionally disagrees with the dependency order.
        library_z=self.compile_library("Z","value : I32 = 7; I32 readvalue () { Return value; }")
        source_a=self.root/"A.HMOT"
        source_a.write_bytes(BEGIN+b"valueA : I32 = readvalue(); I32 result () { Return valueA; }\n"+END)
        library_a=self.root/"A.exz"
        self.run_tool(BCC,source_a,"--library","--link",library_z,"-o",library_a,expected=0)
        self.source.write_bytes(BEGIN+b"I32 main () { Return result(); }\n"+END)
        self.compile("--link",library_a)
        self.run_tool(VM,self.output,expected=7)

    def test_library_rejection_precedes_observable_initialization(self):
        library=self.compile_library("observable",'''
I32 InitializeLibrary () { Println("library initializer ran"); Return 42; }
LibraryValue : I32 = InitializeLibrary();
I32 ReadLibraryValue () { Return LibraryValue; }
''')
        before=library.read_bytes()
        rejected=self.run_tool(VM,library)
        self.assertNotEqual(rejected.returncode,0)
        self.assertIn("WARNING",rejected.stderr)
        self.assertIn("librar",rejected.stderr.lower())
        self.assertEqual(rejected.stdout,"","a rejected library ran its initializer")
        self.assertNotIn("library initializer ran",rejected.stderr)
        self.assertEqual(library.read_bytes(),before)

        # A positive control proves that the compiled initializer has a real
        # observable side effect, rather than accepting an inert test fixture.
        self.source.write_bytes(BEGIN+b'I32 main () { Println("application main"); Return ReadLibraryValue(); }\n'+END)
        self.compile("--link",library)
        executed=self.run_tool(VM,self.output,expected=42)
        self.assertEqual(executed.stdout,"library initializer ran\napplication main\n")
        self.assertEqual(executed.stderr,"")

    def test_duplicate_and_diamond_dependencies_initialize_once(self):
        common=self.compile_library("ZCommon",'''
CommonInitializations : I32 = 0;
I32 InitializeCommon () {
    CommonInitializations++; Println("common initializer"); Return CommonInitializations;
}
CommonValue : I32 = InitializeCommon();
I32 ReadCommonValue () { Return CommonValue; }
I32 ReadCommonInitializations () { Return CommonInitializations; }
''')
        left=self.compile_library("ALeft",'''
I32 InitializeLeft () {
    Println("left initializer"); Return ReadCommonValue()*10;
}
LeftValue : I32 = InitializeLeft();
I32 ReadLeftValue () { Return LeftValue; }
''',links=(common,))
        right=self.compile_library("BRight",'''
I32 InitializeRight () {
    Println("right initializer"); Return ReadCommonValue()*20;
}
RightValue : I32 = InitializeRight();
I32 ReadRightValue () { Return RightValue; }
''',links=(common,))
        cases=[
            ("duplicate",(common,common),False),
            ("diamond",(left,right),True),
            ("diamond with repeated inputs",(right,left,common,left,right),True),
        ]
        for name,libraries,diamond in cases:
            with self.subTest(case=name):
                checks='If (ReadCommonInitializations()!=1 || ReadCommonValue()!=1) { Return 1; }'
                if diamond: checks+=' If (ReadLeftValue()!=10 || ReadRightValue()!=20) { Return 2; }'
                self.source.write_bytes(BEGIN+('I32 main () { '+checks+' Println("application main"); Return 0; }\n').encode()+END)
                arguments=[]
                for library in libraries: arguments.extend(("--link",library))
                self.compile(*arguments)
                inspected=json.loads(self.run_tool(VM,"--inspect",self.output,expected=0).stdout)
                expected_members={"main.EXZCMOT","ZCommon.LIBCMOT"}
                if diamond: expected_members.update(("ALeft.LIBCMOT","BRight.LIBCMOT"))
                actual_members=[entry["name"] for entry in inspected["entries"]]
                self.assertEqual(len(actual_members),len(expected_members))
                self.assertEqual(set(actual_members),expected_members)
                executed=self.run_tool(VM,self.output,expected=0)
                lines=executed.stdout.splitlines()
                expected_initializers=["common initializer"]
                if diamond: expected_initializers.extend(("left initializer","right initializer"))
                self.assertEqual(lines[0],"common initializer")
                self.assertEqual(lines[-1],"application main")
                self.assertCountEqual(lines[:-1],expected_initializers)
                self.assertEqual(executed.stderr,"")

    def test_module_dependency_cycles_rejected_before_execution(self):
        a=self.compile_library("cycle_a","I32 b (); I32 a () { Return b(); }")
        b=self.compile_library("cycle_b","I32 a (); I32 b () { Return a(); }")
        self.source.write_bytes(BEGIN+b"I32 main () { Return a(); }\n"+END)
        result=self.run_tool(BCC,self.source,"--link",a,"--link",b,"-o",self.output)
        if result.returncode==0:
            result=self.run_tool(VM,self.output,timeout=3)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("cycl",result.stderr.lower())

    def test_rehashed_metadata_invalid_symbols_and_function_bodies(self):
        lib=self.compile_library(); original=lib.read_bytes()
        self.source.write_bytes(BEGIN+b"I32 main () { Return answer(); }\n"+END)
        transformations=[
            lambda s:s.replace(MODULE_HEADER,"// CMOTIVE-MODULE 999"),
            lambda s:s+"\n"+MODULE_HEADER+"\n",
            lambda s:re.sub(r"^// CMENGINE .*\n","",s,flags=re.M),
            lambda s:re.sub(r"^// CMENGINE .*\n","// CMENGINE other-engine\n",s,flags=re.M),
            lambda s:s+"\n"+next(line for line in s.splitlines() if line.startswith("// CMENGINE "))+"\n",
            lambda s:re.sub(r"^// CMSOURCE .*\n","// CMSOURCE "+"z"*64+"\n",s,flags=re.M),
            lambda s:s+"\n// CMEXPORT invalid-symbol\n",
            lambda s:s+"\n// CMEXPORT cmotive_entry\n",
            lambda s:s+"\n"+next(line for line in s.splitlines() if line.startswith("// CMEXPORT "))+"\n",
            lambda s:s+"\nI32 injected () { Return 7; }\n",
            lambda s:s+"\nmalformed_global : I32 = 7;\n",
            lambda s:s+"\nClass MalformedInterface { Public { field : I32 = 7; } };\n",
        ]
        for i,transform in enumerate(transformations):
            with self.subTest(case=i):
                lib.write_bytes(change_interfaces(original,lambda n,s:transform(s)))
                self.assert_rejected_preserving("--link",lib)
        lib.write_bytes(original)
        self.compile("--link",lib)
        self.output.write_bytes(change_interfaces(self.output.read_bytes(),
            lambda n,s:s+"\n// CMIMPORT undefined_symbol_for_test\n" if n.endswith(".EXZCMOT") else s))
        r=self.run_tool(VM,"--verify",self.output)
        self.assertNotEqual(r.returncode,0); self.assertIn("unresolved",r.stderr)

    def test_adjacent_module_abis_rejected_before_initialization_or_link_output(self):
        library=self.compile_library('observable_abi','''
I32 InitializeAbi () { Println("ABI library initialized"); Return 42; }
AbiValue : I32 = InitializeAbi();
I32 answer () { Return AbiValue; }
''')
        self.source.write_bytes(BEGIN+b'I32 main () { Println("application main"); Return answer(); }\n'+END)
        self.compile('--link',library)
        accepted=self.root/'accepted.exz';accepted.write_bytes(self.output.read_bytes())
        good_library=library.read_bytes();good_app=accepted.read_bytes()
        expected_stdout='ABI library initialized\napplication main\n'
        self.assertEqual(self.run_tool(VM,accepted,expected=42).stdout,expected_stdout)
        for abi in (module_abi()-1,module_abi()+1):
            replacement=f'// CMOTIVE-MODULE {abi}'
            with self.subTest(abi=abi,entry='library-link'):
                library.write_bytes(change_interfaces(good_library,
                    lambda _name,text:text.replace(MODULE_HEADER,replacement,1)))
                before=library.read_bytes()
                verified=self.run_tool(VM,'--verify',library)
                self.assertNotEqual(verified.returncode,0)
                self.assertEqual(verified.stdout,'')
                self.assertRegex(verified.stderr.lower(),r'module|metadata|abi')
                refused=self.run_tool(VM,library)
                self.assertNotEqual(refused.returncode,0)
                self.assertEqual(refused.stdout,'','a rejected library initialized itself')
                self.assertRegex(refused.stderr.lower(),r'module|metadata|abi')
                linked=self.assert_rejected_preserving('--link',library)
                self.assertEqual(linked.stdout,'')
                self.assertRegex(linked.stderr.lower(),r'module|metadata|abi')
                self.assertEqual(library.read_bytes(),before)
            for suffix in ('.EXZCMOT','.LIBCMOT'):
                with self.subTest(abi=abi,entry=suffix):
                    invalid=self.root/f'abi-{abi}-{suffix[1:]}.exz'
                    invalid.write_bytes(change_interfaces(good_app,
                        lambda name,text:text.replace(MODULE_HEADER,replacement,1)
                        if name.endswith(suffix) else text))
                    before=invalid.read_bytes()
                    for options in (('--verify',invalid),(invalid,)):
                        rejected=self.run_tool(VM,*options)
                        self.assertNotEqual(rejected.returncode,0)
                        self.assertEqual(rejected.stdout,'','wrong-ABI code initialized or executed')
                        self.assertRegex(rejected.stderr.lower(),r'module|metadata|abi')
                    self.assertEqual(invalid.read_bytes(),before)
        library.write_bytes(good_library)
        self.assertEqual(accepted.read_bytes(),good_app)
        self.assertEqual(self.run_tool(VM,accepted,expected=42).stdout,expected_stdout)

    def test_malformed_archives_and_limits(self):
        self.compile(); good=self.output.read_bytes()
        for i,data in enumerate([b"",good[:-1],bytes(4096),pad(b"\x7fELF"+bytes(100)),good+bytes(4096),good+good]):
            with self.subTest(case=i):
                self.output.write_bytes(data)
                self.assertNotEqual(self.run_tool(VM,"--verify",self.output).returncode,0)
        self.source.write_bytes(SOURCE)
        for module in ("../escape","has space",";shell","slash/name","é", "x"*161):
            self.assert_rejected_preserving("--module",module)
        # Recursion limit should fail quickly and preserve an existing output.
        for i in range(66):
            h=self.root/f"depth{i}.HMOT"
            h.write_bytes(BEGIN+(f'#include "depth{i+1}.HMOT"\n'.encode() if i<65 else b"")+END)
        self.source.write_bytes(BEGIN+b'#include "depth0.HMOT"\n'+BODY+END)
        self.assert_rejected_preserving()

    def test_pragma_and_parser_depth_fail_closed(self):
        for body in ["#pragma once extra\nI32 main () { Return 0; }",
                     "I32 main () { Return "+"("*2500+"0"+")"*2500+"; }",
                     "I32 main () { Return "+"!"*2500+"0; }",
                     "I32 main () { "+"{"*2500+"Return 0;"+"}"*2500+" }"]:
            with self.subTest(prefix=body[:40]):
                self.assert_rejected_preserving(source=BEGIN+body.encode()+b"\n"+END)

    def test_recursive_types_and_undeclared_types_rejected(self):
        cases=[
            "Class A Inherits A { Public {} }; I32 main () { a : A; Return 0; }",
            "Class A Inherits B { Public {} }; Class B Inherits A { Public {} }; I32 main () { a : A; Return 0; }",
            "Class A { Public { child : A; } }; I32 main () { a : A; Return 0; }",
            "Class A { Public { child : B; } }; Class B { Public { child : A; } }; I32 main () { a : A; Return 0; }",
            "I32 main () { bad : UndeclaredType; Return 0; }",
        ]
        for body in cases:
            with self.subTest(body=body): self.assert_rejected_preserving(source=BEGIN+body.encode()+b"\n"+END)

    @unittest.skipUnless(hasattr(os,"mkfifo"),"POSIX FIFO regression")
    def test_fifo_source_archive_and_include_do_not_hang(self):
        for filename,tool,args in [("fifo.CMOT",BCC,["--check"]),("fifo.exz",VM,["--verify"])]:
            fifo=self.root/filename; os.mkfifo(fifo)
            self.assertNotEqual(self.run_tool(tool,*args,fifo,timeout=3).returncode,0)
        h=self.root/"fifo.HMOT"; os.mkfifo(h)
        self.source.write_bytes(BEGIN+b'#include "fifo.HMOT"\n'+BODY+END)
        self.assertNotEqual(self.run_tool(BCC,self.source,"--check",timeout=3).returncode,0)

if __name__=="__main__": unittest.main(verbosity=2)
