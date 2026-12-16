#!/usr/bin/env python3
"""Exercise Sys::Web through the real compiler, EXZ loader and Parrot bridge.

Python supplies independent standard-library expectations for the documented
overlap. The suite does not substitute Python for CMotive execution or assert
that CMotive implements Python/PHP coercion or permissive decoding semantics.
"""
import html
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest
import urllib.parse


ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get("CMOTIVE_TEST_COMPILER", os.environ.get("CMOTIVE_BCC", str(ROOT / "bin/CMotiveBCC"))))
VM = Path(os.environ.get("CMOTIVE_TEST_VM", os.environ.get("CMOTIVE_VM", str(ROOT / "bin/CMotive"))))
INCLUDE = ROOT / "stdlib/include"


def literal(value):
    return json.dumps(value, ensure_ascii=False)


class WebBackend(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-web-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.serial = 0

    def compile(self, body):
        self.serial += 1
        source = self.directory / f"web-{self.serial}.CMOT"
        archive = self.directory / f"web-{self.serial}.exz"
        source.write_text("#####CMotive\nPlugin Sys::Web;\nPlugin Sys::String;\n" + body + "\n#####CMotive-End\n", encoding="utf-8")
        result = subprocess.run([str(BCC), str(source), "-I", str(INCLUDE), "-o", str(archive)],
                                capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode("utf-8", "replace"))
        self.assertTrue(archive.is_file())
        self.assertGreater(archive.stat().st_size, 0)
        return archive

    def execute(self, archive, arguments=(), *, accepted=True, diagnostic=None, timeout=45):
        result = subprocess.run([str(VM), str(archive), "--", *arguments], capture_output=True, timeout=timeout)
        output = result.stdout.decode("utf-8", "strict")
        errors = result.stderr.decode("utf-8", "replace")
        if accepted:
            self.assertEqual(result.returncode, 0, output + errors)
        else:
            self.assertGreater(result.returncode, 0, output + errors)
            self.assertLess(result.returncode, 128, output + errors)
            if diagnostic:
                self.assertIn(diagnostic, errors)
        return output, errors

    def run_source(self, body, **kwargs):
        return self.execute(self.compile(body), **kwargs)

    def test_codecs_and_html_against_independent_stdlib(self):
        rng = random.Random(0x574542)
        alphabet = "Az019-._~ /+%&=<>\"'\t\r\nMünchen漢字😀"
        values = ["", "a b+c/d", "München", "&amp;", "\r\n\t"]
        values += ["".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 48))) for _ in range(96)]
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            web:Web; index:Int=1;
            While(index<argc) {
                Println(web.EncodeComponent(argv[index])); Println(web.EncodeForm(argv[index]));
                Println(web.EscapeHtml(argv[index])); Println(web.EscapeAttribute(argv[index]));
                index++;
            }
            Return 0;
        }""")
        output, _ = self.execute(archive, values)
        expected = "".join("\n".join((urllib.parse.quote(value, safe=""), urllib.parse.quote_plus(value, safe=""),
                                        html.escape(value, quote=False), html.escape(value, quote=True))) + "\n" for value in values)
        self.assertEqual(output, expected)

    def test_decoders_distinguish_plus_and_decode_once(self):
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            web:Web; index:Int=1;
            While(index<argc) { Println(web.DecodeComponent(argv[index])); Println(web.DecodeForm(argv[index])); index++; }
            Return 0;
        }""")
        values = ["", "a+b%2bc", "%252F", "%E2%82%AC%F0%9F%98%80", "rawMünchen", "%0A%09", "%7e%41"]
        output, _ = self.execute(archive, values)
        expected = "".join(urllib.parse.unquote(value, errors="strict") + "\n" +
                           urllib.parse.unquote_plus(value, errors="strict") + "\n" for value in values)
        self.assertEqual(output, expected)

    def test_malformed_percent_nul_and_utf8_stop_the_call(self):
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            web:Web; Println(web.DecodeComponent(argv[1])); Println("unreachable"); Return 0;
        }""")
        for value in ["%", "%0", "%GG", "%0G", "%00", "a%00b", "%80", "%C0%AF", "%ED%A0%80", "%F4%90%80%80", "%C2", "%E2%82", "%F0%90%80"]:
            with self.subTest(value=value):
                output, _ = self.execute(archive, [value], accepted=False, diagnostic="web")
                self.assertEqual(output, "")

    def test_invalid_native_text_and_null_rejected(self):
        for expression, diagnostic in [(r'"\xff"', "web text"), ("Null", "managed allocation")]:
            with self.subTest(expression=expression):
                output, _ = self.run_source("I32 main () {web:Web; Println(web.EncodeComponent(" + expression + ")); Return 0;}",
                                            accepted=False, diagnostic=diagnostic)
                self.assertEqual(output, "")

    def test_ordered_form_pairs_and_snapshot_lifetime(self):
        output, _ = self.run_source("""Char* Detached () {
            fields:FormFields; fields.Add("key", "detached"); Return fields.ValueAt(0);
        }
        I32 main () {
            fields:FormFields;
            If(fields.Parse("tag=one&tag=two&empty=&=blank&flag")!=5) {Return 1;}
            If(fields.Find("tag",0)!=0 || fields.Find("tag",1)!=1 || fields.Find("tag",2)!=-1) {Return 2;}
            If(fields.GetFirst("missing")!=Null || strcmp(fields.GetFirst("tag"),"one")!=0) {Return 3;}
            If(strcmp(fields.NameAt(3),"")!=0 || strcmp(fields.ValueAt(4),"")!=0) {Return 4;}
            snapshot:Char*=fields.ValueAt(0); snapshot[0]='X';
            If(strcmp(fields.ValueAt(0),"one")!=0) {Return 5;}
            Println(fields.Encode()); fields.Close(); fields.Close();
            If(strcmp(snapshot,"Xne")!=0 || strcmp(Detached(),"detached")!=0) {Return 6;}
            fields.Clear(); fields.Add("a[b]. c","x+y /€"); Println(fields.Encode()); Return 0;
        }""")
        self.assertEqual(output, "tag=one&tag=two&empty=&=blank&flag=\na%5Bb%5D.+c=x%2By+%2F%E2%82%AC\n")

    def test_query_pair_overlap_against_independent_parser(self):
        rng = random.Random(93074)
        alphabet = "ab .[]é😀&=+;/"
        encoded = ["", "a=b=c&&flag&semi=a;b&", "=blank&empty=&tag=1&tag=2", "a.b=x&a+b=y&a%5Bb%5D=z"]
        for _ in range(64):
            pairs = [("".join(rng.choice(alphabet) for _ in range(rng.randrange(5))),
                      "".join(rng.choice(alphabet) for _ in range(rng.randrange(9)))) for _ in range(rng.randrange(1, 8))]
            encoded.append(urllib.parse.urlencode(pairs))
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            fields:FormFields; index:Int=1;
            While(index<argc) { fields.Parse(argv[index]); Println(fields.Encode()); index++; } Return 0;
        }""")
        output, _ = self.execute(archive, encoded)
        expected = "".join(urllib.parse.urlencode(urllib.parse.parse_qsl(value, keep_blank_values=True)) + "\n" for value in encoded)
        self.assertEqual(output, expected)

    def test_query_limits_indexes_and_malformed_tail(self):
        bodies = [
            'fields.Parse("a=1&",1,100);',
            'fields.Parse("a=1",1,2);',
            'fields.Parse("",0,100);',
            'fields.Parse("",1,0);',
            'fields.Parse("a=valid&b=%00");',
            'fields.Add("k","v"); fields.ValueAt(1);',
            'fields.Add("k","v"); fields.NameAt(-1);',
            'fields.Find("k",-1);',
            'fields.Find("k",1);',
            'fields.Parse("a=",1,2); fields.Add("b","");',
        ]
        for body in bodies:
            with self.subTest(body=body):
                output, _ = self.run_source('I32 main () {fields:FormFields; ' + body + ' Println("unreachable"); Return 0;}',
                                            accepted=False, diagnostic="web")
                self.assertEqual(output, "")

    def test_headers_keep_set_cookie_duplicates_and_case(self):
        output, _ = self.run_source("""I32 main () {
            headers:HttpHeaders; web:Web;
            If(!web.HeaderNameValid("X-Test") || web.HeaderNameValid("Bad Name")) {Return 1;}
            If(!web.HeaderValueValid("value\\t") || web.HeaderValueValid("line\\n")) {Return 2;}
            headers.Add("Set-Cookie", "a=1"); headers.Add("set-cookie", "b=2");
            headers.Add("X-Text", "value");
            If(headers.Count()!=3 || headers.Find("SET-COOKIE",0)!=0 || headers.Find("SET-COOKIE",1)!=1) {Return 3;}
            If(strcmp(headers.NameAt(1),"set-cookie")!=0 || strcmp(headers.GetFirst("set-cookie"),"a=1")!=0) {Return 4;}
            If(headers.GetFirst("missing")!=Null) {Return 5;}
            snapshot:Char*=headers.ValueAt(0); Println(headers.Encode()); headers.Clear();
            If(headers.Count()!=0 || strcmp(snapshot,"a=1")!=0) {Return 6;}
            headers.Close(); headers.Close(); Return 0;
        }""")
        self.assertEqual(output, "Set-Cookie: a=1\r\nset-cookie: b=2\r\nX-Text: value\r\n\n")

    def test_invalid_header_fields_halt_before_output(self):
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            fields:HttpHeaders; fields.Add(argv[1],argv[2]); Println(fields.Encode()); Return 0;
        }""")
        for name, value in [("", "x"), ("Bad Name", "x"), ("Bad:", "x"), ("é", "x"),
                            ("X", "a\rb"), ("X", "a\nb"), ("X", "\x01"), ("X", "\x7f"), ("X", "a"*8193)]:
            with self.subTest(name=name, value=value[:20]):
                output, _ = self.execute(archive, [name, value], accepted=False, diagnostic="web")
                self.assertEqual(output, "")

    def test_cookie_options_and_explicit_empty_values(self):
        output, _ = self.run_source("""I32 main () {
            web:Web;
            Println(web.Cookie("session","a b+c€","/","example.test",3600,True,True,"Lax"));
            Println(web.Cookie("empty","","","",-1,False,False,""));
            Println(web.Cookie("empty","","","",0,False,False,""));
            Println(web.Cookie("__Host-id","v","/","",-1,True,True,"Strict"));
            Return 0;
        }""")
        self.assertEqual(output, "session=a%20b%2Bc%E2%82%AC; Path=/; Domain=example.test; Max-Age=3600; Secure; HttpOnly; SameSite=Lax\n"
                         "empty=\nempty=; Max-Age=0\n__Host-id=v; Path=/; Secure; HttpOnly; SameSite=Strict\n")

    def test_cookie_invalid_policy_and_characters(self):
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            web:Web; Println(web.Cookie(argv[1],"v",argv[2],argv[3],-1,False,True,argv[4])); Return 0;
        }""")
        for values in [("x", "/", "", "None"), ("__Secure-x", "/", "", "Lax"),
                       ("__Host-x", "/", "", "Lax"), ("bad name", "/", "", ""),
                       ("x", "relative", "", ""), ("x", "/a;b", "", ""),
                       ("x", "/", "a..b", ""), ("x", "/", "", "lax")]:
            with self.subTest(values=values):
                output, _ = self.execute(archive, values, accepted=False, diagnostic="web")
                self.assertEqual(output, "")

    def test_status_and_deterministic_mime_helpers(self):
        output, _ = self.run_source("""I32 main () {
            web:Web;
            If(strcmp(web.StatusReason(200),"OK")!=0 || web.StatusClass(503)!=5 || web.StatusReason(599)!=Null) {Return 1;}
            Println(web.MimeType("folder/index.HTML")); Println(web.MimeType("value.json"));
            Println(web.MimeType("folder.css/file")); Println(web.MimeType("file.js?query=1")); Return 0;
        }""")
        self.assertEqual(output, "text/html\napplication/json\napplication/octet-stream\napplication/octet-stream\n")
        self.run_source("I32 main () {web:Web; web.StatusClass(600); Return 0;}", accepted=False, diagnostic="100..599")

    def test_typed_resources_stale_handles_and_snapshot_ownership(self):
        cases = [
            ('handle:Void*=cmotive_sys_web_headers_new(); cmotive_sys_web_query_count(handle);', "type"),
            ('handle:Void*=cmotive_sys_web_query_new(); cmotive_sys_web_query_close(handle); cmotive_sys_web_query_count(handle);', "handle"),
            ('web:Web; freePtr(web.EncodeComponent("x"));', "allocation"),
        ]
        for body, diagnostic in cases:
            with self.subTest(body=body):
                self.run_source("I32 main () {" + body + " Return 0;}", accepted=False, diagnostic=diagnostic)

    def test_scope_cleanup_passes_shared_handle_capacity(self):
        self.run_source("""I32 main () {
            index:Int=0;
            While(index<4100) {
                {fields:FormFields; headers:HttpHeaders; fields.Add("k","v"); headers.Add("X","v");}
                index++;
            }
            fields:FormFields; If(fields.Count()!=0) {Return 1;} Return 0;
        }""", timeout=90)


if __name__ == "__main__":
    unittest.main()
