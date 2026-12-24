#!/usr/bin/env python3
"""XML integration: real BCC -> EXZ -> Parrot scenarios.

These tests require the registry, dispatch, HMOT and private libxml2 SDK.
Their execution results are recorded separately for each source/build.
Python ElementTree/Expat provide independent expectations for valid inputs.
Native instrumentation covers adapter/host code; it does not turn the ordinary
external libxml2 build into an instrumented provider or qualify LeakSanitizer.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import xml.parsers.expat

from native_tools import command_path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import network_build
from native_evidence import clean_loader_environment

GOLDEN = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<r xmlns="urn:root" xmlns:p="urn:p" plain="A&amp;B" p:id="7">'
    '<p:c>hé &amp; <![CDATA[x<y]]>&#33;</p:c><!--note--><?work ok?><e/></r>'
).encode("utf-8")


class XMLServices(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-xml-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.serial = 0

    def compile(self, body, *, rejected=False):
        self.serial += 1
        source = self.directory / f"xml-{self.serial}.CMOT"
        archive = source.with_suffix(".exz")
        source.write_text("#####CMotive\nPlugin Sys::XML;\nPlugin Sys::File;\nPlugin Sys::String;\n" +
                          body + "\n#####CMotive-End\n", encoding="utf-8")
        sentinel = b"Existing EXZ sentinel\0\xff"
        if rejected:
            archive.write_bytes(sentinel)
        result = subprocess.run([str(command_path("compiler")), str(source), "-I", str(ROOT / "stdlib/include"),
                                 "-o", str(archive)], cwd=ROOT, capture_output=True, timeout=90,
                                env=clean_loader_environment())
        diagnostic = (result.stdout + result.stderr).decode("utf-8", "replace")
        if rejected:
            self.assertNotEqual(result.returncode, 0, diagnostic)
            self.assertIn("NonCopyable", diagnostic)
            self.assertEqual(archive.read_bytes(), sentinel)
        else:
            self.assertEqual(result.returncode, 0, diagnostic)
            self.assertTrue(archive.is_file())
        return archive

    def execute(self, archive, arguments=(), *, accepted=True, diagnostic=None, timeout=45):
        result = subprocess.run([str(command_path("vm")), str(archive), "--", *map(str, arguments)],
                                cwd=ROOT, capture_output=True, timeout=timeout,
                                env=clean_loader_environment())
        output = result.stdout.decode("utf-8", "strict")
        errors = result.stderr.decode("utf-8", "replace")
        if accepted:
            self.assertEqual(result.returncode, 0, output + errors)
        else:
            self.assertGreater(result.returncode, 0, output + errors)
            self.assertLess(result.returncode, 128, output + errors)
            self.assertTrue(errors, "A rejected host operation must report a diagnostic")
            if diagnostic:
                self.assertIn(diagnostic, errors)
        return output, errors

    def run_source(self, body, **kwargs):
        return self.execute(self.compile(body), **kwargs)

    def fixture(self, data):
        self.assertLessEqual(len(data), 16384)
        self.serial += 1
        path = self.directory / f"input-{self.serial}.xml"
        path.write_bytes(data)
        return path

    @staticmethod
    def input_program(body):
        return """I32 main argc:I32 argv:Char** () {
            file:File; source:Uchar[16384];
            If(!file.open(argv[1],"rb")) {Return 91;}
            count:Int=file.read(source,16384); file.close();
            If(count<0) {Return 92;}
        """ + body + "\nReturn 0; }"

    def test_available_version_unused_owners_and_idempotent_wrapper_close(self):
        output, _ = self.run_source("""I32 main () {
            reader:Reader; document:Document; text:CString;
            If(!reader.Available() || !document.Available() || reader.IsOpen() || document.IsOpen()) {Return 1;}
            text.Set(reader.Version()); If(!text.Equals("2.15.4")) {Return 2;}
            text.Set(document.Version()); If(!text.Equals("2.15.4")) {Return 3;}
            If(reader.ErrorCode()!=0 || document.ErrorCode()!=0) {Return 4;}
            If(reader.Close()!=0 || document.Close()!=0 || reader.Close()!=0 || document.Close()!=0) {Return 5;}
            Println("empty owners"); Return 0;
        }""")
        self.assertEqual(output, "empty owners\n")

    def test_document_namespace_metadata_and_element_count_independent(self):
        data = b"<?xml version='1.0'?><p:root xmlns:p='urn:demo' xmlns='urn:default'><child/><p:leaf>text</p:leaf></p:root>"
        independent = ET.fromstring(data)
        archive = self.compile(self.input_program("""
            document:Document;
            If(!document.ParseBytes(source,count) || !document.IsOpen()) {Return 1;}
            Println(document.RootLocalName()); Println(document.RootPrefix()); Println(document.RootNamespaceURI());
            Println(document.ElementCount()); Println(document.ErrorCode());
            If(document.Close()!=1 || document.IsOpen() || document.Close()!=0) {Return 2;}
        """))
        output, _ = self.execute(archive, [self.fixture(data)])
        self.assertEqual(independent.tag, "{urn:demo}root")
        self.assertEqual(output.splitlines(), ["root", "p", "urn:demo", str(sum(1 for _ in independent.iter())), "0"])

    def test_reader_namespace_attributes_text_comments_and_pi_independent(self):
        archive = self.compile(self.input_program("""
            reader:Reader; If(!reader.OpenBytes(source,count)) {Return 1;}
            state:Int=reader.Read();
            While(state==1) {
                kind:Int=reader.NodeType();
                If(kind==1) {
                    Println("E"); Println(reader.Depth()); Println(reader.LocalName()); Println(reader.Prefix());
                    Println(reader.NamespaceURI()); Println(reader.IsEmptyElement()?1:0); Println(reader.AttributeCount());
                    For(index:Int=0;index<reader.AttributeCount();index++) {
                        Println(reader.AttributeLocalName(index)); Println(reader.AttributePrefix(index));
                        Println(reader.AttributeNamespaceURI(index)); Println(reader.AttributeValue(index));
                        Println(reader.IsNamespaceDeclaration(index)?1:0);
                    }
                } Else If(kind==3 || kind==4 || kind==13 || kind==14) {Println("T"); Println(reader.Value());}
                Else If(kind==8) {Println("C"); Println(reader.Value());}
                Else If(kind==7) {Println("P"); Println(reader.LocalName()); Println(reader.Value());}
                Else If(kind!=15) {Return 2;}
                state=reader.Read();
            }
            If(state!=0 || reader.Read()!=0 || reader.ErrorCode()!=0) {Return 3;}
            Println("EOF");
        """))
        output, _ = self.execute(archive, [self.fixture(GOLDEN)])
        lines = iter(output.splitlines())
        elements, text, comments, instructions = [], [], [], []
        saw_eof = False
        for marker in lines:
            if marker == "E":
                depth, name, prefix, uri, empty, count = next(lines), next(lines), next(lines), next(lines), next(lines), next(lines)
                attributes = [tuple(next(lines) for _ in range(5)) for _ in range(int(count))]
                elements.append((int(depth), name, prefix, uri, int(empty), attributes))
            elif marker == "T":
                text.append(next(lines))
            elif marker == "C":
                comments.append(next(lines))
            elif marker == "P":
                instructions.append((next(lines), next(lines)))
            else:
                self.assertEqual(marker, "EOF")
                saw_eof = True
                self.assertEqual(list(lines), [])
        self.assertTrue(saw_eof)
        independent = ET.fromstring(GOLDEN)
        self.assertEqual(["{" + row[3] + "}" + row[1] for row in elements], [node.tag for node in independent.iter()])
        self.assertEqual([row[:5] for row in elements], [(0, "r", "", "urn:root", 0), (1, "c", "p", "urn:p", 0), (1, "e", "", "urn:root", 1)])
        normal = {(("{" + uri + "}" if uri else "") + name): value
                  for name, prefix, uri, value, namespace in elements[0][5] if namespace == "0"}
        self.assertEqual(normal, independent.attrib)
        declarations = [row for row in elements[0][5] if row[4] == "1"]
        self.assertEqual(sorted(row[3] for row in declarations), ["urn:p", "urn:root"])
        self.assertTrue(all(row[2] == "http://www.w3.org/2000/xmlns/" for row in declarations))
        self.assertEqual("".join(text), "".join(independent.itertext()))
        expected_comments, expected_pi = [], []
        parser = xml.parsers.expat.ParserCreate()
        parser.CommentHandler = expected_comments.append
        parser.ProcessingInstructionHandler = lambda target, value: expected_pi.append((target, value))
        parser.Parse(GOLDEN, True)
        self.assertEqual(comments, expected_comments)
        self.assertEqual(instructions, expected_pi)

    def test_owned_input_and_snapshots_survive_advance_close_and_scope(self):
        output, _ = self.run_source("""Char* local_snapshot () {
            data:Uchar[4]={60,114,47,62}; owner:Document;
            If(!owner.ParseBytes(data,4)) {Return Null;} Return owner.RootLocalName();
        }
        I32 main () {
            data:Uchar[4]={60,114,47,62}; reader:Reader; document:Document;
            If(!reader.OpenBytes(data,4) || !document.ParseBytes(data,4)) {Return 1;}
            data[1]=113;
            If(reader.Read()!=1) {Return 2;}
            first:Char*=reader.LocalName(); second:Char*=document.RootLocalName();
            If(reader.Read()!=0) {Return 3;} reader.Close(); document.Close();
            Println(first); Println(second); Println(local_snapshot()); Return 0;
        }""")
        self.assertEqual(output, "r\nr\nr\n")

    def test_utf8_byte_count_and_transactional_successful_buffer_copy(self):
        data = '<r a="München">東京🙂</r>'.encode("utf-8")
        attr_path, text_path = self.directory / "attribute.bin", self.directory / "text.bin"
        archive = self.compile(self.input_program("""
            reader:Reader; output:Uchar[64];
            For(i:Int=0;i<64;i++){output[i]=165;}
            If(!reader.OpenBytes(source,count) || reader.Read()!=1 || reader.AttributeCount()!=1) {Return 1;}
            If(reader.HasValue() || reader.ValueBytes()!=0 || reader.CopyValue(output,0)!=0 || output[0]!=165) {Return 2;}
            size:Int=reader.AttributeValueBytes(0);
            If(reader.CopyAttributeValue(0,output,size)!=size || output[size]!=165) {Return 3;}
            Println(size); If(!file.open(argv[2],"wb") || file.write(output,size)!=size) {Return 4;} file.close();
            For(j:Int=0;j<64;j++){output[j]=165;}
            If(reader.Read()!=1 || !reader.HasValue()) {Return 5;}
            size=reader.ValueBytes(); If(reader.CopyValue(output,size)!=size || output[size]!=165) {Return 6;}
            Println(size); If(!file.open(argv[3],"wb") || file.write(output,size)!=size) {Return 7;} file.close();
        """))
        output, _ = self.execute(archive, [self.fixture(data), attr_path, text_path])
        independent = ET.fromstring(data)
        self.assertEqual(attr_path.read_bytes(), independent.attrib["a"].encode("utf-8"))
        self.assertEqual(text_path.read_bytes(), independent.text.encode("utf-8"))
        self.assertEqual(output.splitlines(), [str(len(attr_path.read_bytes())), str(len(text_path.read_bytes()))])

    def test_explicit_count_preserves_range_and_ignores_bytes_outside_it(self):
        output, _ = self.run_source("""I32 main () {
            bytes:Uchar[8]={60,114,47,62,0,255,7,8}; reader:Reader; document:Document;
            If(!reader.OpenBytes(bytes,4) || !document.ParseBytes(bytes,4)) {Return 1;}
            If(reader.Read()!=1 || reader.Read()!=0 || document.ElementCount()!=1) {Return 2;}
            reader.Close(); document.Close();
            If(reader.OpenBytes(bytes,8) || reader.ErrorCode()!=2 || document.ParseBytes(bytes,8) || document.ErrorCode()!=2) {Return 3;}
            Return 0;
        }""")
        self.assertEqual(output, "")

    def test_strict_encoding_utf8_xml_version_and_full_input_policy(self):
        archive = self.compile(self.input_program("""
            reader:Reader; document:Document;
            If(reader.OpenBytes(source,count) || document.ParseBytes(source,count)) {Return 1;}
            If(reader.IsOpen() || document.IsOpen() || reader.ErrorCode()==0 || document.ErrorCode()==0) {Return 2;}
            If(reader.Read()!=-1 || reader.Read()!=-1 || reader.ErrorLine()<0 || reader.ErrorColumn()<0) {Return 3;}
            Println(reader.ErrorCode()); Println(document.ErrorCode());
        """))
        cases = [
            (b"", 1), (b"<r>\0</r>", 2), (b"<r>\xc0\xaf</r>", 2), (b"<r>\xed\xa0\x80</r>", 2),
            (b"<r>\xf4\x90\x80\x80</r>", 2), (b"<r>\xe2\x82", 2),
            (b"<?xml version='1.0' encoding='ISO-8859-1'?><r/>", 3), (b"<?xml version='1.1'?><r/>", 4),
            (b"<r/>trailing", None), (b"<r/><s/>", None), (b"<r>\1</r>", None), (b"<r>&#0;</r>", None),
        ]
        for data, expected in cases:
            with self.subTest(data=data[:50]):
                output, _ = self.execute(archive, [self.fixture(data)])
                codes = [int(value) for value in output.splitlines()]
                self.assertEqual(len(codes), 2)
                if expected is None:
                    self.assertTrue(all(value > 0 for value in codes))
                else:
                    self.assertEqual(codes, [expected, expected])

    def test_namespace_wellformedness_and_duplicate_attributes_fail(self):
        archive = self.compile(self.input_program("""
            reader:Reader; document:Document;
            If(reader.OpenBytes(source,count) || document.ParseBytes(source,count)) {Return 1;}
            If(reader.ErrorCode()==0 || document.ErrorCode()==0) {Return 2;}
        """))
        for data in [b"<p:r/>", b"<r a='1' a='2'/>", b"<r xmlns:p='urn:a' xmlns:q='urn:a' p:id='1' q:id='2'/>",
                     b"<r xmlns:xml='urn:wrong'/>", b"<r xmlns:xmlns='urn:wrong'/>", b"<r xmlns:p=''/>"]:
            with self.subTest(data=data):
                self.execute(archive, [self.fixture(data)])

    def test_predefined_numeric_references_and_doctype_looking_text(self):
        data = (b'<r a="&quot;&apos;">&lt;&gt;&amp;&#65;&#x1F642;'
                b'<![CDATA[<!DOCTYPE r>]]><!--<!DOCTYPE ignored>--></r>')
        target = self.directory / "references.bin"
        target.write_bytes(b"")
        archive = self.compile(self.input_program("""
            reader:Reader; document:Document; output:Uchar[256];
            If(!reader.OpenBytes(source,count) || !document.ParseBytes(source,count) || document.ElementCount()!=1) {Return 1;}
            If(reader.Read()!=1 || reader.AttributeCount()!=1) {Return 2;}
            Println(reader.AttributeValue(0));
            state:Int=reader.Read();
            While(state==1) {
                kind:Int=reader.NodeType();
                If(kind==3 || kind==4 || kind==13 || kind==14) {
                    size:Int=reader.ValueBytes();
                    If(reader.CopyValue(output,256)!=size || !file.open(argv[2],"ab")) {Return 3;}
                    If(file.write(output,size)!=size) {Return 4;} file.close();
                }
                state=reader.Read();
            }
            If(state!=0 || reader.ErrorCode()!=0) {Return 5;}
        """))
        output, _ = self.execute(archive, [self.fixture(data), target])
        independent = ET.fromstring(data)
        self.assertEqual(output, independent.attrib["a"] + "\n")
        self.assertEqual(target.read_bytes(), "".join(independent.itertext()).encode("utf-8"))

    def test_doctype_policy_rejects_before_exposing_a_tree(self):
        archive = self.compile(self.input_program("""
            reader:Reader; document:Document;
            If(reader.OpenBytes(source,count) || document.ParseBytes(source,count)) {Return 1;}
            If(reader.ErrorCode()!=5 || document.ErrorCode()!=5 || reader.IsOpen() || document.IsOpen()) {Return 2;}
            Println(reader.ErrorText()); Println(document.ErrorText());
        """))
        for data in [b"<!DOCTYPE r><r/>", b"<!DOCTYPE r [<!ELEMENT r EMPTY>]><r/>",
                     b"<!DOCTYPE r SYSTEM 'urn:cmotive:private-test-marker'><r/>"]:
            with self.subTest(data=data):
                output, errors = self.execute(archive, [self.fixture(data)])
                self.assertNotIn("private-test-marker", output + errors)
                self.assertEqual(output.splitlines(), ["XML DOCTYPE declarations are unsupported"] * 2)

    def test_stylesheet_schema_and_xinclude_markup_remain_inert(self):
        data = (b"<?xml-stylesheet href='urn:cmotive:stylesheet'?>"
                b"<r xmlns:xi='http://www.w3.org/2001/XInclude' xmlns:xsi='http://www.w3.org/2001/XMLSchema-instance' "
                b"xsi:schemaLocation='urn:root urn:cmotive:schema'><xi:include href='urn:cmotive:include'/></r>")
        archive = self.compile(self.input_program("""
            document:Document; reader:Reader;
            If(!document.ParseBytes(source,count) || document.ElementCount()!=2 || !reader.OpenBytes(source,count)) {Return 1;}
            state:Int=reader.Read(); elements:Int=0; instructions:Int=0;
            While(state==1){If(reader.NodeType()==1){elements++;} If(reader.NodeType()==7){instructions++;} state=reader.Read();}
            If(state!=0 || elements!=2 || instructions!=1 || reader.ErrorCode()!=0) {Return 2;}
        """))
        self.execute(archive, [self.fixture(data)])

    def test_failed_owner_requires_close_and_can_then_be_reopened(self):
        output, _ = self.run_source("""I32 main () {
            invalid:Char*="<r>"; valid:Char*="<r/>"; reader:Reader; document:Document;
            If(reader.OpenBytes(invalid,3) || document.ParseBytes(invalid,3)) {Return 1;}
            saved:Char*=document.ErrorText();
            If(reader.IsOpen() || document.IsOpen() || reader.ErrorCode()==0 || document.ErrorCode()==0) {Return 2;}
            reader.Close(); document.Close();
            If(!reader.OpenBytes(valid,4) || !document.ParseBytes(valid,4)) {Return 3;}
            If(reader.ErrorCode()!=0 || document.ErrorCode()!=0 || reader.Read()!=1 || reader.Read()!=0) {Return 4;}
            If(document.ElementCount()!=1) {Return 5;}
            text:CString; text.Set(saved); If(text.Length()==0) {Return 6;}
            Println("reopened"); Return 0;
        }""")
        self.assertEqual(output, "reopened\n")
        self.run_source("""I32 main () {
            owner:Reader; If(owner.OpenBytes("<r>",3)) {Return 1;}
            owner.OpenBytes("<r/>",4); Return 0;
        }""", accepted=False, diagnostic="requires an unused or explicitly closed owner")
        self.run_source("""I32 main () {
            owner:Document; If(owner.ParseBytes("<r>",3)) {Return 1;}
            owner.ParseBytes("<r/>",4); Return 0;
        }""", accepted=False, diagnostic="requires an unused or explicitly closed owner")

    def test_empty_values_distinguished_from_has_value_and_end_state(self):
        archive = self.compile(self.input_program("""
            reader:Reader; text:CString;
            If(!reader.OpenBytes(source,count) || reader.Read()!=1 || !reader.IsEmptyElement()) {Return 1;}
            If(reader.HasValue() || reader.ValueBytes()!=0 || reader.AttributeCount()!=1) {Return 2;}
            text.Set(reader.Value()); If(!text.Equals("")) {Return 3;}
            text.Set(reader.AttributeValue(0)); If(!text.Equals("") || reader.AttributeValueBytes(0)!=0) {Return 4;}
            output:Uchar[1]={165};
            If(reader.CopyAttributeValue(0,output,0)!=0 || output[0]!=165) {Return 5;}
            If(reader.Read()!=0 || reader.Read()!=0 || reader.ErrorCode()!=0) {Return 6;}
        """))
        self.execute(archive, [self.fixture(b"<r a=''/>")])

    def test_reader_preserves_whitespace_and_line_end_normalization(self):
        data = b"<r> \r\n<a/> \t</r>"
        target = self.directory / "whitespace.bin"
        target.write_bytes(b"")
        archive = self.compile(self.input_program("""
            reader:Reader; output:Uchar[128];
            If(!reader.OpenBytes(source,count)) {Return 1;}
            state:Int=reader.Read();
            While(state==1) {
                kind:Int=reader.NodeType();
                If(kind==3 || kind==4 || kind==13 || kind==14) {
                    size:Int=reader.ValueBytes();
                    If(reader.CopyValue(output,128)!=size || !file.open(argv[2],"ab")) {Return 2;}
                    If(file.write(output,size)!=size) {Return 3;} file.close();
                }
                state=reader.Read();
            }
            If(state!=0 || reader.ErrorCode()!=0) {Return 4;}
        """))
        self.execute(archive, [self.fixture(data), target])
        self.assertEqual(target.read_bytes(), "".join(ET.fromstring(data).itertext()).encode("utf-8"))
        self.assertEqual(target.read_bytes(), b" \n \t")

    def test_getters_reject_before_read_after_eof_and_after_parse_failure(self):
        cases = [
            'reader:Reader; If(!reader.OpenBytes("<r/>",4)){Return 1;} reader.NodeType();',
            'reader:Reader; If(!reader.OpenBytes("<r/>",4)){Return 1;} reader.Read(); reader.Read(); reader.Value();',
            'reader:Reader; If(reader.OpenBytes("<r>",3)){Return 1;} reader.LocalName();',
            'document:Document; If(document.ParseBytes("<r>",3)){Return 1;} document.RootLocalName();',
        ]
        for body in cases:
            with self.subTest(body=body):
                self.run_source("I32 main () {" + body + "Return 0;}", accepted=False)

    def test_copy_bounds_and_attribute_indices_halt_with_diagnostics(self):
        prefix = """I32 main () {
            reader:Reader; output:Uchar[4];
            If(!reader.OpenBytes("<r>abcd</r>",11) || reader.Read()!=1 || reader.Read()!=1) {Return 1;}
        """
        for body in ["reader.CopyValue(output,3);", "reader.CopyValue(output,5);", "reader.CopyValue(output,-1);",
                     "reader.AttributeValue(-1);", "reader.AttributeValue(0);"]:
            with self.subTest(body=body):
                self.run_source(prefix + body + "Return 0;}", accepted=False)
        self.run_source("""I32 main () {
            reader:Reader; output:Uchar[2];
            If(!reader.OpenBytes("<r a='abc'/>",12) || reader.Read()!=1) {Return 1;}
            reader.CopyAttributeValue(0,output,2); Return 0;
        }""", accepted=False, diagnostic="too small")

    def test_stale_wrong_kind_and_foreign_resource_kinds_are_rejected(self):
        self.run_source("""I32 main () {
            owner:Void*=cmotive_sys_xml_reader_new();
            cmotive_sys_xml_reader_close(owner); cmotive_sys_xml_reader_read(owner); Return 0;
        }""", accepted=False)
        self.run_source("""I32 main () {
            owner:Void*=cmotive_sys_xml_document_new();
            cmotive_sys_xml_reader_read(owner); Return 0;
        }""", accepted=False)
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            file:File; If(!file.open(argv[1],"rb")) {Return 1;}
            cmotive_sys_xml_document_root_local_name(file.handle); Return 0;
        }""")
        self.execute(archive, [self.fixture(b"<r/>")], accepted=False)

    def test_noncopyable_owners_are_rejected_before_output_replacement(self):
        for owner in ("Reader", "Document"):
            for statement in (f"first:{owner}; second:{owner}=first;", f"first:{owner}; second:{owner}; second=first;",
                              f"first:{owner}; first=first;", f"first:{owner}; alias:{owner}*=&first; second:{owner}=*alias;"):
                with self.subTest(owner=owner, statement=statement):
                    self.compile("I32 main () {" + statement + "Return 0;}", rejected=True)

    def test_depth_name_and_per_element_attribute_boundaries(self):
        archive = self.compile(self.input_program("""
            reader:Reader; document:Document;
            Println(reader.OpenBytes(source,count)?1:0); Println(reader.ErrorCode());
            Println(document.ParseBytes(source,count)?1:0); Println(document.ErrorCode());
        """))
        cases = []
        for depth in (128, 129):
            cases.append((b"<a>"*depth + b"</a>"*depth, depth == 128))
        for length in (4096, 4097):
            cases.append((b"<" + b"a"*length + b"/>", length == 4096))
        for count in (256, 257):
            cases.append((b"<r" + b"".join(f" a{i}='x'".encode("ascii") for i in range(count)) + b"/>", count == 256))
        for data, accepted in cases:
            with self.subTest(length=len(data), accepted=accepted):
                output, _ = self.execute(archive, [self.fixture(data)])
                self.assertEqual(output.splitlines(), ["1", "0", "1", "0"] if accepted else ["0", "7", "0", "7"])
        uri = b"urn:" + b"x"*4092
        data = b"<p:r xmlns:p='" + uri + b"'" + b"".join(f" p:a{i}='v'".encode("ascii") for i in range(255)) + b"/>"
        snapshot = self.compile(self.input_program("""
            reader:Reader; document:Document;
            If(!reader.OpenBytes(source,count) || !document.ParseBytes(source,count)) {Return 1;}
            If(reader.Read()!=-1 || reader.Read()!=-1 || reader.ErrorCode()!=7 || reader.IsOpen()) {Return 2;}
            If(document.ElementCount()!=1 || document.ErrorCode()!=0) {Return 3;}
        """))
        self.execute(snapshot, [self.fixture(data)])

    def test_scoped_owners_recycle_beyond_the_handle_table_size(self):
        output, _ = self.run_source("""I32 main () {
            For(i:Int=0;i<4100;i++) {
                reader:Reader; document:Document;
                If(!reader.OpenBytes("<r/>",4) || reader.Read()!=1 || !document.ParseBytes("<r/>",4)) {Return 1;}
            }
            Println("recycled"); Return 0;
        }""", timeout=90)
        self.assertEqual(output, "recycled\n")

    def test_null_zero_negative_oversized_counts_and_valid_utf8_bom(self):
        output, _ = self.run_source("""I32 main () {
            data:Uchar[4]={60,114,47,62}; reader:Reader; document:Document;
            If(reader.OpenBytes(data,0) || reader.ErrorCode()!=1) {Return 1;} reader.Close();
            If(reader.OpenBytes(data,-1) || reader.ErrorCode()!=1) {Return 2;} reader.Close();
            If(reader.OpenBytes(data,1048577) || reader.ErrorCode()!=1) {Return 3;} reader.Close();
            If(document.ParseBytes(data,5) || document.ErrorCode()!=1) {Return 4;} document.Close();
            Return 0;
        }""")
        self.assertEqual(output, "")
        self.run_source("I32 main () { document:Document; document.ParseBytes(Null,1); Return 0; }",
                        accepted=False, diagnostic="bounded managed array")
        archive = self.compile(self.input_program("""
            reader:Reader; document:Document;
            If(!reader.OpenBytes(source,count) || !document.ParseBytes(source,count) || document.ElementCount()!=1) {Return 1;}
            state:Int=reader.Read(); While(state==1){state=reader.Read();}
            If(state!=0 || reader.ErrorCode()!=0) {Return 2;}
        """))
        self.execute(archive, [self.fixture(b"\xef\xbb\xbf<?xml version='1.0' encoding='UTF-8'?><r/> \n")])

    def native_contracts(self, mode):
        binary = self.directory / ("native-xml-" + mode)
        prefix = ROOT / "3rd_party/install"
        command = ["cc", "-std=c11", "-O1", "-g", "-Isrc", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]
        if mode == "asan-ubsan":
            command += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
        if mode != "disabled":
            self.assertTrue((prefix / "include/libxml2/libxml/parser.h").is_file(), "Pinned private libxml2 headers are required")
            self.assertTrue((prefix / "lib/libxml2.so.16").is_file(), "Source-built private XML runtime is required")
            command += ["-DCMOTIVE_HAVE_XML=1", "-I" + str(prefix / "include/libxml2")]
        # test_xml.c includes host_xml.c exactly once. Other extensions use
        # their explicit disabled profile here; never define NETWORK=0 when a
        # source's feature guard checks defined(CMOTIVE_HAVE_NETWORK).
        extensions = [path for path in network_build.extension_sources(ROOT) if Path(path).stem != "host_xml"]
        command += ["tests/test_xml.c", "src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c", "src/platform.c", *extensions]
        if mode != "disabled":
            command += [str(prefix / "lib/libxml2.so.16"), "-Wl,-rpath," + str(prefix / "lib")]
        command += ["-lm", "-pthread", "-o", str(binary)]
        environment = clean_loader_environment()
        built = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, timeout=180)
        self.assertEqual(built.returncode, 0, (built.stdout + built.stderr).decode("utf-8", "replace"))
        environment.update(ASAN_OPTIONS="detect_leaks=0:halt_on_error=1", UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
        checked = subprocess.run([str(binary)], cwd=ROOT, env=environment, capture_output=True, timeout=90)
        output = (checked.stdout + checked.stderr).decode("utf-8", "replace")
        self.assertEqual(checked.returncode, 0, output)
        self.assertRegex(output, r"^xml: [1-9][0-9]* checks passed\n$")
        print(f"XML native {mode}: {output.strip()}", flush=True)

    def test_native_ordinary(self):
        self.native_contracts("ordinary")

    def test_native_asan_ubsan(self):
        self.native_contracts("asan-ubsan")

    def test_native_disabled(self):
        self.native_contracts("disabled")


if __name__ == "__main__":
    unittest.main()

