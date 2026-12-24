#!/usr/bin/env python3
"""ICU C ABI plus real interpreted Unicode scenarios.

Execution receipts identify the actual SDK, compiled commands and outcomes.
Python unicodedata is an independent oracle only for the named, old assigned
code points below; it is not a claim of complete Unicode18/Python equivalence.
The pinned CaseFolding/SpecialCasing/UnicodeData context supplies separate
versioned expectations for explicit locale and special-I behavior.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import patch

from native_tools import command_path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import network_build
from native_evidence import clean_loader_environment

NORMAL_GROUPS=("descriptor_contract","initialization_profile","utf8_validation","normalization_vectors",
               "folding_vectors","locale_vectors","phase_status_contract","capacity_and_aliasing",
               "allocation_failures","output_limits","typed_gateway")


class UnicodeServices(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix="cmotive-unicode-")
        self.addCleanup(temporary.cleanup)
        self.directory=Path(temporary.name)
        self.sequence=0
        # Only reuse bytecode for byte-identical generated query source within
        # this isolated test method. Each query still launches a fresh VM and
        # checks every oracle outcome. Other compiler tests are unchanged.
        self.query_archives={}

    def compile(self,body,*,headers=True):
        self.sequence+=1
        source=self.directory/f"unicode-{self.sequence}.CMOT"
        archive=source.with_suffix(".exz")
        prefix="Plugin Sys::Unicode;\nPlugin Sys::File;\n" if headers else ""
        source.write_text("#####CMotive\n"+prefix+body+"\n#####CMotive-End\n",encoding="utf-8")
        command=[str(command_path("compiler")),str(source),"-o",str(archive)]
        command += ["-I",str(ROOT/"stdlib/include")] if headers else ["--link",str(ROOT/"stdlib/Sys.exz")]
        result=subprocess.run(command,cwd=self.directory,capture_output=True,timeout=90,
                              env=clean_loader_environment())
        self.assertEqual(result.returncode,0,(result.stdout+result.stderr).decode("utf-8","replace"))
        self.assertTrue(archive.is_file())
        return archive

    def execute(self,archive,*arguments,environment=None):
        result=subprocess.run([str(command_path("vm")),str(archive),"--",*map(str,arguments)],cwd=self.directory,
                              env=clean_loader_environment(environment),capture_output=True,timeout=60)
        self.assertEqual(result.returncode,0,(result.stdout+result.stderr).decode("utf-8","replace"))
        self.assertEqual(result.stderr,b"")
        return result.stdout.decode("utf-8","strict")

    def query(self,operation,payload,*,option=0,locale="",capacity=4096):
        self.assertIn(operation,("normalize","fold","lower","upper"))
        self.assertLessEqual(len(payload),1048576)
        source_path,output_path=self.directory/"input.bin",self.directory/"output.bin"
        source_path.write_bytes(payload)
        names={"normalize":("NormalizeSize","Normalize"),"fold":("FoldSize","Fold"),
               "lower":("LowerSize","Lower"),"upper":("UpperSize","Upper")}
        size_name,write_name=names[operation]
        parameter=str(option) if operation in ("normalize","fold") else "argv[3]"
        body=f"""I32 main argc:I32 argv:Char** () {{
            u:Sys::Unicode; file:File; input:Uchar[{max(1,len(payload))}]; output:Uchar[4096];
            If(!u.Available()) {{Println(u.InitializationError());Return 90;}}
            If(!file.open(argv[1],"rb")) {{Return 1;}}
            If(file.read(input,{len(payload)})!={len(payload)}) {{Return 2;}} file.close();
            For(i:Int=0;i<4096;i++) {{output[i]=165;}}
            Println(u.ValidateUTF8(input,{len(payload)}));
            needed:Int=u.{size_name}(input,{len(payload)},{parameter}); Println(needed);
            actual:Int=u.{write_name}(input,{len(payload)},{parameter},output,{capacity}); Println(actual);
            If(!file.open(argv[2],"wb")) {{Return 3;}}
            If(file.write(output,4096)!=4096) {{Return 4;}} file.close();Return 0;
        }}"""
        archive=self.query_archives.get(body)
        if archive is None:
            archive=self.compile(body)
            self.query_archives[body]=archive
        else:
            self.assertTrue(archive.is_file(), "Cached query bytecode disappeared")
        # A fresh VM is required even for identical bytecode. Also remove the
        # preceding output so a skipped/failed write cannot look successful.
        output_path.unlink(missing_ok=True)
        output=self.execute(archive,source_path,output_path,locale).splitlines()
        self.assertEqual(len(output),3)
        validated,needed,actual=map(int,output)
        data=output_path.read_bytes()
        self.assertEqual(len(data),4096)
        if actual<0:
            self.assertEqual(data,b"\xa5"*4096,"Failed transform changed the destination")
        else:
            self.assertEqual(actual,needed)
            self.assertLessEqual(actual,capacity)
            self.assertEqual(data[actual:],b"\xa5"*(4096-actual),"Transform wrote past its result")
        return validated,needed,actual,data[:actual] if actual>=0 else b""

    def exact(self,operation,text,expected,**options):
        payload=text.encode("utf-8") if isinstance(text,str) else text
        output=expected.encode("utf-8") if isinstance(expected,str) else expected
        actual=self.query(operation,payload,**options)
        self.assertEqual(actual,(0,len(output),len(output),output))

    def test_query_cache_only_reuses_identical_generated_program(self):
        with patch.object(self,"compile",wraps=self.compile) as compilation, \
             patch.object(self,"execute",wraps=self.execute) as execution:
            self.exact("lower","I","ı",locale="tr")
            self.exact("lower","I","i",locale="")
            self.assertEqual(compilation.call_count,1)
            self.assertEqual(execution.call_count,2)
            self.assertEqual(self.query("lower",b"I",locale="",capacity=0),
                             (0,1,-11006,b""))
            self.assertEqual(compilation.call_count,2)
            self.assertEqual(execution.call_count,3)

    def test_provider_versions_and_stateless_copy(self):
        archive=self.compile("""I32 main () { first:Sys::Unicode; copy:Sys::Unicode=first;
            If(!first.Available() || !copy.Available()) {Println(first.InitializationError());Return 1;}
            Println(first.Version());Println(first.UnicodeVersion());Println(first.DataVersion());
            Return 0; }""")
        lines=self.execute(archive).splitlines()
        self.assertEqual(lines[:2],["79.1","18.0"])
        self.assertEqual(len(lines),3)
        self.assertRegex(lines[2],r"^\d+(?:\.\d+){1,3}$")
        print("Unicode actual observed versions: library="+lines[0]+" Unicode="+lines[1]+" data="+lines[2],flush=True)

    def test_normalization_against_independent_legacy_subset(self):
        texts=["e\u0301","Å①ﬃ","a\u0315\u0300","가","𝔄", "é\0Å"]
        for form,name in enumerate(("NFC","NFD","NFKC","NFKD")):
            for text in texts:
                with self.subTest(form=name,text=text):
                    self.exact("normalize",text,unicodedata.normalize(name,text),option=form)

    def test_empty_input_and_zero_capacity(self):
        for operation in ("normalize","fold","lower","upper"):
            with self.subTest(operation=operation):
                self.exact(operation,b"",b"",capacity=0)
        self.exact("fold",b"",b"",option=1,capacity=0)

    def test_strict_utf8_rejects_invalid_bytes_after_nul(self):
        invalid=[b"\xc0\xaf",b"\xed\xa0\x80",b"\xf4\x90\x80\x80",b"\xf0\x9f",b"a\0\x80",b"\xe2(\xa1"]
        for payload in invalid:
            with self.subTest(payload=payload):
                self.assertEqual(self.query("normalize",payload),(-11001,-11001,-11001,b""))

    def test_nul_and_supplementary_round_trip(self):
        self.exact("normalize","😀\0𝔄\0é","😀\0A\0e\u0301",option=3)
        self.exact("lower","A\0B","a\0b")
        self.exact("upper","a\0b","A\0B")

    def test_default_casefold_against_common_subset(self):
        for text in ("Straße","Iİıi","Σσς","A\u00ad","é\0B"):
            with self.subTest(text=text):
                self.exact("fold",text,text.casefold())

    def test_special_i_fold_is_explicit_and_locale_independent(self):
        self.exact("fold","Iİıi","ıiıi",option=1)
        self.exact("fold","Iİıi","ii\u0307ıi",option=0)
        self.exact("fold","A\u00ad","a\u00ad")

    def test_explicit_root_lower_upper(self):
        self.exact("lower","Iİ","ii\u0307",locale="")
        self.exact("upper","iı","II",locale="")
        self.exact("upper","straße","STRASSE",locale="")

    def test_turkish_tags_strip_only_keywords(self):
        for locale in ("tr","TR","tr-Latn-TR","tr-u-ca-gregory","tr-x-demo","tr-u-ca-gregory-ca-buddhist"):
            with self.subTest(locale=locale):
                self.exact("lower","Iİ","ıi",locale=locale)
                self.exact("upper","iı","İI",locale=locale)

    def test_explicit_provider_accepted_generic_and_legacy_tags(self):
        for locale in ("und","und-Latn-US","x-elmer","bogus","root","i-default","i-navajo-latn-us"):
            with self.subTest(locale=locale):
                self.exact("lower","I","i",locale=locale)

    def test_context_sensitive_greek_and_lithuanian(self):
        self.exact("lower","ΟΣ","ος",locale="")
        self.exact("lower","ΟΣΑ","οσα",locale="")
        self.exact("lower","I\u0301","i\u0307\u0301",locale="lt")
        self.exact("upper","i\u0307","I",locale="lt")

    def test_invalid_and_partially_consumed_locale_tags(self):
        invalid=("123","en_us","de-de_euro","en-latn-x","en-","-en","en--US"," tr","en\tUS",
                 "de-1901-1901","en-a-foo-a-bar","tr@calendar=gregorian","tr, en;q=0.8","é")
        for locale in invalid:
            with self.subTest(locale=locale):
                self.assertEqual(self.query("lower",b"I",locale=locale),(0,-11005,-11005,b""))

    def test_locale_input_255_256_boundary(self):
        locale="x-abcdefgh"+"-abcdefgh"*27+"-a"
        self.assertEqual(len(locale),255)
        self.exact("lower","I","i",locale=locale)
        self.assertEqual(self.query("lower",b"I",locale=locale+"b"),(0,-11005,-11005,b""))

    def test_size_queries_and_short_outputs_are_transactional(self):
        self.assertEqual(self.query("normalize",b"e\xcc\x81",capacity=1),(0,2,-11006,b""))
        self.assertEqual(self.query("normalize",b"x",capacity=0),(0,1,-11006,b""))
        self.exact("normalize","e\u0301","é",capacity=2)
        self.assertEqual(self.query("normalize",b"a",capacity=-1),(0,1,-11000,b""))
        self.assertEqual(self.query("normalize",b"a",capacity=4097),(0,1,-11000,b""))

    def test_mode_flags_and_null_locale_reject(self):
        self.assertEqual(self.query("normalize",b"a",option=4),(0,-11000,-11000,b""))
        self.assertEqual(self.query("fold",b"a",option=2),(0,-11000,-11000,b""))
        archive=self.compile("""I32 main () {u:Sys::Unicode; input:Uchar[1]={73};output:Uchar[1]={165};
            If(u.Lower(input,1,Null,output,1)!=-11005 || output[0]!=165) {Return 1;} Return 0;}""")
        self.assertEqual(self.execute(archive),"")

    def test_null_locale_preserves_host_error_in_header_and_library(self):
        # Compare with an ordinary rejected locale to avoid hard-coding errno.
        # Every Null locale must retain the output and update the host error;
        # the explicit empty root locale still succeeds and clears that error.
        body = """I32 main () {u:Sys::Unicode; input:Uchar[1]={73};
            output:Uchar[4]={165,165,165,165}; locale:Char* = Null;
            If(u.LowerSize(input,1,"en_us")!=-11005) {Return 1;}
            localeError:Int=cmotive_sys_error_last(); If(localeError==0) {Return 2;}
        """
        for operation in ("LowerSize", "Lower", "UpperSize", "Upper"):
            for locale in ("Null", "locale"):
                for count in (0, 1):
                    suffix = "" if operation.endswith("Size") else ",output,4"
                    body += f"""
                        If(u.ValidateUTF8(input,1)!=0 || cmotive_sys_error_last()!=0) {{Return 3;}}
                        If(u.{operation}(input,{count},{locale}{suffix})!=-11005) {{Return 4;}}
                        If(cmotive_sys_error_last()!=localeError) {{Return 5;}}
                        If(output[0]!=165 || output[1]!=165 || output[2]!=165 || output[3]!=165) {{Return 6;}}
                    """
        body += """
            If(locale!=Null) {Return 7;}
            If(u.LowerSize(input,-1,Null)!=-11000 || u.Upper(input,-1,locale,output,4)!=-11000) {Return 8;}
            If(output[0]!=165 || output[1]!=165 || output[2]!=165 || output[3]!=165) {Return 9;}
            If(u.Lower(input,1,"",output,4)!=1 || output[0]!=105 || cmotive_sys_error_last()!=0) {Return 10;}
            If(output[1]!=165 || output[2]!=165 || output[3]!=165) {Return 11;}
            Return 0;}
        """
        for headers in (True, False):
            with self.subTest(headers=headers):
                self.assertEqual(self.execute(self.compile(body, headers=headers)), "")

    def test_aliasing_and_header_free_interpreted_library(self):
        archive=self.compile("""I32 main () {u:Sys::Unicode; data:Uchar[8]={101,204,129,165,165,165,165,165};
            If(u.NFC(data,3,data,8)!=2 || data[0]!=195 || data[1]!=169 || data[2]!=129 || data[3]!=165) {Return 1;}
            other:Uchar[8]={120,101,204,129,165,165,165,165};
            If(u.NFC(other+1,3,other,8)!=2 || other[0]!=195 || other[1]!=169 || other[2]!=204 || other[4]!=165) {Return 2;}
            Return 0;}""",headers=False)
        self.assertEqual(self.execute(archive),"")

    def test_output_and_intermediate_limits(self):
        self.assertEqual(self.query("normalize","é".encode()*350000,option=1),(0,-11002,-11002,b""))
        self.assertEqual(self.query("normalize","\ufdfa".encode()*60000,option=3),(0,-11002,-11002,b""))

    def test_external_icu_data_environment_does_not_supply_a_fallback(self):
        # This establishes no dependency on the named empty external directory
        # when the correct private data library is present. It does not by
        # itself prove OS file-open absence or the negative missing-DSO audit.
        empty=self.directory/"empty-icu-data";empty.mkdir()
        archive=self.compile("""I32 main () {u:Sys::Unicode; input:Uchar[3]={101,204,129};output:Uchar[2];
            If(!u.Available()) {Println(u.InitializationError());Return 1;}
            If(u.NFC(input,3,output,2)!=2 || output[0]!=195 || output[1]!=169) {Return 2;}
            Println(u.DataVersion());Return 0;}""")
        environment=dict(os.environ,ICU_DATA=str(empty),LC_ALL="C")
        output=self.execute(archive,environment=environment).strip()
        self.assertRegex(output,r"^\d+(?:\.\d+){1,3}$")

    def native_contracts(self,profile):
        binary=self.directory/("native-unicode-"+profile)
        command=["cc","-std=c11","-O1","-g","-Isrc","-Wall","-Wextra","-Wpedantic","-Werror"]
        if profile=="asan-ubsan":
            command += ["-fsanitize=address,undefined","-fno-sanitize-recover=all","-fno-omit-frame-pointer"]
        if profile!="disabled":
            prefix=ROOT/"3rd_party/install"
            for relative in ("include/unicode/uvernum.h","lib/libicuuc.so","lib/libicudata.so"):
                self.assertTrue((prefix/relative).is_file(),"Pinned real private ICU common/data SDK is required: "+relative)
            command += ["-DCMOTIVE_HAVE_UNICODE=1","-I"+str(prefix/"include")]
        extensions=[p for p in network_build.extension_sources(ROOT) if Path(p).name!="host_unicode.c"]
        command += ["tests/test_unicode.c","src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c","src/platform.c",*extensions]
        if profile!="disabled":
            command += ["-L"+str(prefix/"lib"),"-Wl,-rpath,"+str(prefix/"lib"),"-licuuc","-licudata"]
        command += ["-lm","-pthread","-o",str(binary)]
        environment=clean_loader_environment()
        built=subprocess.run(command,cwd=ROOT,env=environment,capture_output=True,timeout=180)
        self.assertEqual(built.returncode,0,(built.stdout+built.stderr).decode("utf-8","replace"))
        environment.update(LC_ALL="C",ASAN_OPTIONS="detect_leaks=0:halt_on_error=1",
                           UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
        cases=[((),NORMAL_GROUPS),(('init-failure',),("initialization_failure_cached",)),
               (('concurrent-first',),("concurrent_first_use",)),(('ambient-default',),("explicit_root_ignores_ambient",))]
        if profile=="disabled":cases=[((),("descriptor_contract","disabled_profile"))]
        for arguments,groups in cases:
            with self.subTest(profile=profile,mode=arguments):
                result=subprocess.run([str(binary),*arguments],cwd=ROOT,env=environment,capture_output=True,timeout=90)
                output=result.stdout.decode("utf-8","strict")
                self.assertEqual(result.returncode,0,output+result.stderr.decode("utf-8","replace"))
                self.assertEqual(result.stderr,b"")
                rows=re.findall(r"^Unicode group ([a-z0-9_]+): ([1-9][0-9]*) checks passed$",output,re.M)
                self.assertEqual(tuple(name for name,count in rows),groups)
                count=sum(int(n) for name,n in rows)
                self.assertTrue(output.endswith(f"Unicode native: {count} checks passed\n"))
                observed=re.findall(r"^Unicode actual data version: (\d+(?:\.\d+){1,3})$",output,re.M)
                self.assertEqual(len(observed),int(profile!="disabled" and not arguments))
                self.assertEqual(len(output.splitlines()),len(groups)+1+len(observed))
                print(f"Unicode native {profile} {arguments or ('normal',)}: {count} checks passed in {len(groups)} groups",flush=True)
                if observed:print("Unicode native actual data version: "+observed[0],flush=True)

    def test_native_ordinary(self):
        self.native_contracts("ordinary")

    def test_native_asan_ubsan(self):
        self.native_contracts("asan-ubsan")

    def test_native_disabled(self):
        self.native_contracts("disabled")


if __name__=="__main__":
    unittest.main(verbosity=2)
