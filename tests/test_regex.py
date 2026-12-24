#!/usr/bin/env python3
"""Managed PCRE2 contracts and independent small oracles.

Run from a complete checkout with the compiled private provider SDK. Python re supplies an independent oracle only for the
explicit shared syntax/Unicode subset below; it does not execute CMotive or
establish Python/PHP compatibility. PCRE2-specific expectations are separate.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from native_tools import command_path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import network_build
from native_evidence import clean_loader_environment

NATIVE_GROUPS = (
    "registry_contract", "descriptor_contract", "provider_profile", "compile_policy",
    "unicode_and_binary", "capture_snapshot", "search_shapes", "copy_transaction",
    "provider_limits", "quota_accounting", "quota_exhaustion", "lifetime_teardown",
    "handle_contract", "parallel_contexts",
)


class RegexServices(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="cmotive-regex-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.sequence = 0

    def compile(self, body, *, headers=True, accepted=True):
        self.sequence += 1
        source = self.directory / f"regex-{self.sequence}.CMOT"
        archive = source.with_suffix(".exz")
        imports = "Plugin Sys::Regex;\nPlugin Sys::File;\n" if headers else ""
        source.write_text("#####CMotive\n" + imports + body + "\n#####CMotive-End\n", encoding="utf-8")
        command = [str(command_path("compiler")), str(source), "-o", str(archive)]
        if headers:
            command += ["-I", str(ROOT / "stdlib/include")]
        else:
            command += ["--link", str(ROOT / "stdlib/Sys.exz")]
        built = subprocess.run(command, cwd=self.directory, capture_output=True, timeout=90,
                               env=clean_loader_environment())
        message = (built.stdout + built.stderr).decode("utf-8", "replace")
        if accepted:
            self.assertEqual(built.returncode, 0, message)
            self.assertTrue(archive.is_file())
            return archive
        self.assertNotEqual(built.returncode, 0, message)
        self.assertFalse(archive.exists(), "Rejected owner copy created an archive")
        return message

    def execute(self, archive, *arguments, accepted=True, diagnostic=None):
        result = subprocess.run([str(command_path("vm")), str(archive), "--", *map(str, arguments)],
                                cwd=self.directory, capture_output=True, timeout=45,
                                env=clean_loader_environment())
        output = result.stdout.decode("utf-8", "strict")
        errors = result.stderr.decode("utf-8", "replace")
        if accepted:
            self.assertEqual(result.returncode, 0, output + errors)
        else:
            self.assertGreater(result.returncode, 0, output + errors)
            self.assertLess(result.returncode, 128, output + errors)
            self.assertIn(diagnostic, errors)
        return output

    def query(self, pattern, subject, *, binary=False, flags=0, start=0, operation="Search"):
        self.assertIn(operation, ("Search", "MatchAt", "FullMatch"))
        self.assertLessEqual(len(pattern), 65537)
        self.assertLessEqual(len(subject), 1048576)
        pattern_path, subject_path, output_path = (self.directory / name for name in ("pattern.bin", "subject.bin", "captures.bin"))
        pattern_path.write_bytes(pattern)
        subject_path.write_bytes(subject)
        output_path.write_bytes(b"")
        query = f"result.{operation}(&pattern, subject_bytes, {len(subject)}"
        query += f", {start})" if operation != "FullMatch" else ")"
        archive = self.compile(f"""I32 main argc:I32 argv:Char** () {{
            pattern:RegexPattern; result:RegexMatch; file:File;
            pattern_bytes:Uchar[65537]; subject_bytes:Uchar[1048576]; output_bytes:Uchar[1048576];
            If(!pattern.Available()) {{Return 90;}}
            If(!file.open(argv[1],"rb")) {{Return 1;}}
            If(file.read(pattern_bytes,{len(pattern)})!={len(pattern)}) {{Return 2;}} file.close();
            If(!file.open(argv[2],"rb")) {{Return 3;}}
            If(file.read(subject_bytes,{len(subject)})!={len(subject)}) {{Return 4;}} file.close();
            compiled:Boolean=pattern.Compile(pattern_bytes,{len(pattern)},{int(binary)},{flags});
            Println(pattern.ErrorCode()); Println(pattern.ErrorByteOffset());
            If(!compiled) {{Println("COMPILE_ERROR");Return 0;}}
            state:Int={query}; Println(state); Println(result.ErrorCode());
            If(result.HasResult()) {{Println(1);}} Else {{Println(0);}}
            pattern.Close();
            If({len(subject)}>0) {{subject_bytes[0]=165;}}
            If(state<0) {{Return 0;}}
            Println(result.GroupCount());
            If(!file.open(argv[3],"wb")) {{Return 5;}}
            For(index:Int=0;index<result.GroupCount();index++) {{
                If(result.GroupMatched(index)) {{Println(1);}} Else {{Println(0);}}
                Println(result.StartByte(index)); Println(result.EndByte(index));
                length:Int=result.GroupBytes(index); Println(length);
                If(length>=0) {{
                    If(result.CopyGroup(index,output_bytes,length)!=length) {{Return 6;}}
                    If(file.write(output_bytes,length)!=length) {{Return 7;}}
                }}
            }}
            file.close(); Return 0;
        }}""")
        lines = self.execute(archive, pattern_path, subject_path, output_path).splitlines()
        self.assertGreaterEqual(len(lines), 3)
        compile_code, compile_offset = map(int, lines[:2])
        if lines[2] == "COMPILE_ERROR":
            self.assertEqual(len(lines), 3)
            self.assertNotEqual(compile_code, 0)
            self.assertEqual(output_path.read_bytes(), b"")
            return {"compile_error": compile_code, "compile_offset": compile_offset}
        self.assertEqual((compile_code, compile_offset), (0, -1))
        status, match_code, has_result = map(int, lines[2:5])
        if status < 0:
            self.assertEqual(len(lines), 5)
            self.assertEqual((status, has_result), (-1, 0))
            self.assertNotEqual(match_code, 0)
            self.assertEqual(output_path.read_bytes(), b"")
            return {"match_error": match_code}
        self.assertIn(status, (0, 1))
        self.assertEqual((match_code, has_result), (0, 1))
        groups = int(lines[5])
        self.assertGreaterEqual(groups, 1)
        self.assertEqual(len(lines), 6 + groups * 4)
        captures = []
        payload = output_path.read_bytes()
        cursor = 0
        for index in range(groups):
            present, first, last, length = map(int, lines[6+4*index:10+4*index])
            if present:
                self.assertGreaterEqual(first, 0)
                self.assertEqual(last-first, length)
                self.assertLessEqual(last, len(subject))
                data = payload[cursor:cursor+length]
                self.assertEqual(len(data), length)
                cursor += length
                captures.append((first, last, data))
            else:
                self.assertEqual((present, first, last, length), (0, -1, -1, -1))
                captures.append(None)
        self.assertEqual(cursor, len(payload))
        return {"matched": bool(status), "captures": captures}

    def check_oracle(self, pattern, subject, *, binary=False, flags=0, start=0, operation="Search"):
        options = sum(value for bit, value in ((1,re.I),(2,re.M),(4,re.S),(8,re.X)) if flags & bit)
        source_pattern = pattern if binary else pattern.decode("utf-8")
        source_subject = subject if binary else subject.decode("utf-8")
        character_start = start if binary else len(subject[:start].decode("utf-8"))
        compiled = re.compile(source_pattern, options)
        method = {"Search": compiled.search, "MatchAt": compiled.match, "FullMatch": compiled.fullmatch}[operation]
        expected = method(source_subject, character_start)
        actual = self.query(pattern, subject, binary=binary, flags=flags, start=start, operation=operation)
        self.assertEqual(actual.get("matched"), expected is not None, actual)
        self.assertEqual(len(actual["captures"]), compiled.groups+1)
        for index, capture in enumerate(actual["captures"]):
            if expected is None or expected.start(index) < 0:
                self.assertIsNone(capture)
            elif binary:
                self.assertEqual(capture, (*expected.span(index), expected.group(index)))
            else:
                first, last = expected.span(index)
                self.assertEqual(capture, (len(source_subject[:first].encode("utf-8")),
                                           len(source_subject[:last].encode("utf-8")),
                                           expected.group(index).encode("utf-8")))
        return actual

    def test_available_version_and_unused_close(self):
        archive = self.compile("""I32 main () { pattern:RegexPattern; result:RegexMatch;
            If(!pattern.Available() || pattern.IsOpen() || result.HasResult()) {Return 1;}
            Println(pattern.Version()); Println(pattern.UnicodeVersion());
            If(pattern.Close()!=0 || result.Close()!=0 || result.CopyGroup(0,Null,0)!=-1) {Return 2;}
            Return 0; }""")
        self.assertEqual(self.execute(archive), "10.49\n17.0.0\n")

    def test_shared_subset_optional_empty_and_later_groups(self):
        self.check_oracle(b"(a)?()(b)(c)?", b"b", operation="FullMatch")
        self.check_oracle(b"(a)?()(b)(c)?", b"x")
        self.check_oracle(b"(abc)(x(yz)?)?", b"abc", operation="FullMatch")

    def test_unicode_offsets_and_embedded_nul(self):
        self.check_oracle("(.)(\0)(.)".encode(), "é\0😀".encode(), operation="FullMatch")
        self.check_oracle(r"(\w+)".encode(), "--élève--".encode())

    def test_binary_nul_and_non_utf8(self):
        self.check_oracle(b"(a\0b)(.)", b"a\0b\xff", binary=True, flags=4, operation="FullMatch")
        self.check_oracle(b"(.+)", bytes(range(256)), binary=True, flags=4, operation="FullMatch")

    def test_search_match_at_and_full_match(self):
        for operation in ("Search", "MatchAt", "FullMatch"):
            with self.subTest(operation=operation):
                self.check_oracle(b"b", b"ab", operation=operation)
        self.check_oracle(b"b", b"ab", operation="MatchAt", start=1)

    def test_empty_subject_and_end_offset(self):
        self.check_oracle(b"()", b"", operation="FullMatch")
        self.check_oracle(b"$", "é".encode(), start=2)

    def test_flags_against_shared_subset(self):
        cases = [(b"a",b"A",1),(b"^b$",b"a\nb\nc",2),
                 (b"a.b",b"a\nb",4),(b"a  # comment\n b",b"ab",8),
                 (b"^ a . b $",b"A\nB",15)]
        for pattern, subject, flags in cases:
            with self.subTest(flags=flags):
                self.check_oracle(pattern, subject, flags=flags)

    def test_utf8_rejection_including_prefix_before_start(self):
        for invalid in (b"\xc0\xaf", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xf0\x9f"):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.query(invalid,b""), {"compile_error":-10001,"compile_offset":-1})
        self.assertEqual(self.query(b"a",b"\x80a",start=1), {"match_error":-10001})
        self.assertEqual(self.query(b".","é".encode(),start=1), {"match_error":-10001})

    def test_binary_directives_cannot_enable_unicode(self):
        for pattern in (b"(*UTF)a", b"(*UCP)a", br"\C"):
            with self.subTest(pattern=pattern):
                result = self.query(pattern,b"a",binary=True)
                self.assertGreater(result["compile_error"],0)
        self.assertGreater(self.query(br"\C",b"a")["compile_error"],0)
        self.assertTrue(self.query(b"(*UTF)(*UCP)a",b"a")["matched"])

    def test_fixed_newline_and_bsr_profile(self):
        for pattern in (b"(*CR)a", br"(*BSR_UNICODE)\R"):
            self.assertEqual(self.query(pattern,b"a"), {"compile_error":-10004,"compile_offset":-1})
        self.assertFalse(self.query(br"\R",b"\v",operation="FullMatch")["matched"])
        self.assertTrue(self.query(br"\R",b"\r\n",operation="FullMatch")["matched"])

    def test_pcre_specific_reset_start_retains_byte_contract(self):
        self.assertEqual(self.query(br"a\Kb",b"ab",operation="FullMatch"),
                         {"matched":True,"captures":[(1,2,b"b")]})

    def test_failed_compile_preserves_previous_pattern(self):
        archive=self.compile("""I32 main () { p:RegexPattern; r:RegexMatch; a:Uchar[1]={97}; bad:Uchar[1]={40};
            If(!p.CompileUTF8(a,1) || p.CompileUTF8(bad,1) || p.ErrorCode()<=0 || !p.IsOpen()) {Return 1;}
            If(r.FullMatch(&p,a,1)!=1 || r.GroupBytes(0)!=1) {Return 2;}
            If(!p.CompileBinary(a,1) || p.ErrorCode()!=0 || p.Mode()!=1) {Return 3;}
            Return 0; }""")
        self.assertEqual(self.execute(archive),"")

    def test_failed_match_does_not_expose_previous_captures(self):
        archive=self.compile("""I32 main () { p:RegexPattern; r:RegexMatch; a:Uchar[2]={97,97}; out:Uchar[1]={165};
            If(!p.CompileUTF8(a,1) || r.Search(&p,a,2,0)!=1 || !r.HasResult()) {Return 1;}
            If(r.Search(&p,a,3,0)!=-1 || r.ErrorCode()!=-10000 || r.HasResult() || r.Matched()) {Return 2;}
            If(r.GroupCount()!=0 || r.StartByte(0)!=-1 || r.GroupBytes(0)!=-1) {Return 3;}
            If(r.CopyGroup(0,out,1)!=-1 || out[0]!=165) {Return 4;}
            If(r.Search(&p,a,2,0)!=1 || !r.HasResult()) {Return 5;} Return 0; }""")
        self.assertEqual(self.execute(archive),"")

    def test_source_flags_and_offsets_reject_without_partial_results(self):
        self.assertEqual(self.query(b"a"*65537,b""), {"compile_error":-10002,"compile_offset":-1})
        self.assertEqual(self.query(b"a",b"a",flags=16), {"compile_error":-10000,"compile_offset":-1})
        self.assertEqual(self.query(b"a",b"a",start=2), {"match_error":-10000})
        self.assertEqual(self.query(b"a",b"a",start=-1), {"match_error":-10000})

    def test_provider_limit_errors_are_not_no_match(self):
        cases = [(b"(*NO_START_OPT)(*NO_AUTO_POSSESS)(*LIMIT_MATCH=1)(a+)+$",-47),
                 (b"(*NO_START_OPT)(*LIMIT_DEPTH=1)(a)",-53),
                 (b"(*NO_START_OPT)(*LIMIT_HEAP=0)(a)",-63)]
        for pattern,code in cases:
            with self.subTest(code=code):
                self.assertEqual(self.query(pattern,b"a",operation="FullMatch"), {"match_error":code})

    def test_invalid_capabilities_halt(self):
        cases = [("saved:Void*=p.Handle();p.Close();cmotive_sys_regex_pattern_mode(saved);","closed"),
                 ("cmotive_sys_regex_match_matched(p.Handle());","wrong type"),
                 ("r.FullMatch(&p,a,1);r.StartByte(1);","group index"),
                 ("r.FullMatch(&p,a,1);r.CopyGroup(0,out,0);","too small")]
        for operation,diagnostic in cases:
            with self.subTest(operation=operation):
                archive=self.compile("I32 main () {p:RegexPattern;r:RegexMatch;a:Uchar[1]={97};out:Uchar[1]={165};"
                                     "If(!p.CompileUTF8(a,1)){Return 90;}" + operation + "Return 0;}")
                self.execute(archive,accepted=False,diagnostic=diagnostic)

    def test_owner_copy_rejected_before_archive_creation(self):
        for name in ("RegexPattern","RegexMatch"):
            with self.subTest(owner=name):
                diagnostic=self.compile(f"I32 main () {{ a:{name}; b:{name}=a; Return 0; }}",accepted=False)
                self.assertIn("NonCopyable",diagnostic)

    def test_header_free_interpreted_library_surface(self):
        archive=self.compile("""I32 main () {
            p:Sys::Regex::RegexPattern;r:Sys::Regex::RegexMatch;a:Uchar[1]={97};out:Uchar[1];
            If(!p.CompileUTF8(a,1) || r.FullMatch(&p,a,1)!=1) {Return 1;}
            p.Close();a[0]=120;
            If(r.CopyGroup(0,out,1)!=1 || out[0]!=97) {Return 2;} Return 0;
        }""",headers=False)
        self.assertEqual(self.execute(archive),"")

    def native_contracts(self, profile):
        binary=self.directory / ("native-regex-"+profile)
        command=["cc","-std=c11","-O1","-g","-Isrc","-Wall","-Wextra","-Wpedantic","-Werror"]
        if profile=="asan-ubsan":
            command += ["-fsanitize=address,undefined","-fno-sanitize-recover=all","-fno-omit-frame-pointer"]
        if profile!="disabled":
            prefix=ROOT / "3rd_party/install"
            self.assertTrue((prefix / "include/pcre2.h").is_file(),"Pinned private PCRE2 SDK is required; no host fallback")
            command += ["-DCMOTIVE_HAVE_REGEX=1","-I"+str(prefix / "include")]
        # test_regex.c includes host_regex.c once to observe private lifetimes.
        extensions=[path for path in network_build.extension_sources(ROOT) if Path(path).name!="host_regex.c"]
        command += ["tests/test_regex.c","src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c","src/platform.c",*extensions]
        if profile!="disabled":
            command += ["-L"+str(prefix / "lib"),"-Wl,-rpath,"+str(prefix / "lib"),"-lpcre2-8"]
        command += ["-lm","-pthread","-o",str(binary)]
        environment=clean_loader_environment()
        built=subprocess.run(command,cwd=ROOT,env=environment,capture_output=True,timeout=180)
        self.assertEqual(built.returncode,0,(built.stdout+built.stderr).decode("utf-8","replace"))
        environment.update(ASAN_OPTIONS="detect_leaks=0:halt_on_error=1",
                           UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
        checked=subprocess.run([str(binary)],cwd=ROOT,env=environment,capture_output=True,timeout=90)
        output=checked.stdout.decode("utf-8","strict")
        errors=checked.stderr.decode("utf-8","replace")
        self.assertEqual(checked.returncode,0,output+errors)
        self.assertNotRegex(errors,r"AddressSanitizer|runtime error:|UndefinedBehaviorSanitizer")
        rows=re.findall(r"^regex group ([a-z_]+): ([1-9][0-9]*) checks passed$",output,re.M)
        expected=NATIVE_GROUPS if profile!="disabled" else ("registry_contract","descriptor_contract","disabled_profile")
        self.assertEqual(tuple(name for name,count in rows),expected)
        total=sum(int(count) for name,count in rows)
        self.assertTrue(output.endswith(f"regex native: {total} checks passed\n"))
        self.assertEqual(len(output.splitlines()),len(expected)+1)
        print(f"Regex native {profile}: {total} checks passed in {len(rows)} groups",flush=True)

    def test_native_ordinary(self):
        self.native_contracts("ordinary")

    def test_native_asan_ubsan(self):
        self.native_contracts("asan-ubsan")

    def test_native_disabled(self):
        self.native_contracts("disabled")


if __name__ == "__main__":
    unittest.main(verbosity=2)
