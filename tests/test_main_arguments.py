#!/usr/bin/env python3
"""Formal main receives checked, mutable, terminated UTF-8 argv storage."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get('CMOTIVE_BCC', ROOT/'bin/CMotiveBCC')).resolve()
VM = Path(os.environ.get('CMOTIVE_VM', ROOT/'bin/CMotive')).resolve()


class FormalMain(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='cmotive argv μ-')
        self.directory = Path(self.temporary.name)
        self.serial = 0

    def tearDown(self):
        self.temporary.cleanup()

    def compile(self, body, extension='CMOT', rejected=False):
        self.serial += 1
        source = self.directory/f'source {self.serial}.{extension}'
        archive = self.directory/f'program {self.serial} μ.exz'
        source.write_text('#####CMotive\n'+body+'\n#####CMotive-End\n', encoding='utf-8')
        sentinel = b'existing archive must survive rejection'
        if rejected:
            archive.write_bytes(sentinel)
        result = subprocess.run([str(BCC), str(source), '-o', str(archive)],
                                capture_output=True, text=True, timeout=90)
        if rejected:
            self.assertGreater(result.returncode, 0, result.stderr)
            self.assertLess(result.returncode, 124, result.stderr)
            self.assertIn('main must return an integer', result.stderr)
            self.assertEqual(archive.read_bytes(), sentinel)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(archive.is_file(), 'successful compilation produced no archive')
        return archive

    def execute(self, archive, arguments=(), code=0, output=None, prefix=()):
        result = subprocess.run([str(VM), *map(str, prefix), str(archive), *arguments],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stderr)
        if output is not None:
            self.assertEqual(result.stdout, output)
        return result

    def test_no_argument_main_is_compatible(self):
        archive = self.compile('I32 main () { Println(42); Return 7; }')
        self.execute(archive, ['', '--help', 'μ'], code=7, output='42\n')

    def test_program_name_count_and_null_sentinel(self):
        archive = self.compile('''I32 main argc:I32 argv:Char** () {
            If (argc != 1 || argv == Null || argv[0] == Null || argv[argc] != Null) { Return 1; }
            Println(argv[0]); Return 0;
        }''')
        self.execute(archive, output=str(archive)+'\n')

    def test_unicode_empty_quotes_spaces_and_option_values(self):
        archive = self.compile('''I32 main argc:I32 argv:Char** () {
            Println(argc); index:I32=0;
            While (index < argc) { Println(argv[index]); index++; }
            If (argv[argc] != Null) { Return 1; } Return 0;
        }''')
        arguments = ['', 'two words', 'μ漢字🙂', 'quote"single\'back\\slash', '--help', '-x', '--']
        self.execute(archive, ['--', *arguments],
                     output=str(len(arguments)+1)+'\n'+str(archive)+'\n'+'\n'.join(arguments)+'\n')

    def test_utf8_bytes_and_signed_char_values(self):
        archive = self.compile('''I32 main argc:Int argv:Char** () {
            If (argc != 3 || argv[1][0] != -50 || argv[1][1] != -68 || argv[1][2] != 0) { Return 1; }
            If ((Uchar)argv[2][0] != 240 || (Uchar)argv[2][1] != 159 ||
                (Uchar)argv[2][2] != 153 || (Uchar)argv[2][3] != 130 || argv[2][4] != 0) { Return 2; }
            Return 0;
        }''')
        self.execute(archive, ['μ', '🙂'])

    def test_managed_argument_mutation_and_pointer_aliases(self):
        archive = self.compile('''Void Replace p:Char** () { p[1][0]='X'; p[2]=p[1]; }
        I32 main argc:U32 argv:Char** () {
            If (argc != 3) { Return 1; } Replace(argv);
            If (argv[1] != argv[2] || argv[2][0] != 'X') { Return 2; }
            Println(argv[1]); Println(argv[2]); Return 0;
        }''')
        self.execute(archive, ['one', 'two'], output='Xne\nXne\n')

    def test_nested_runtime_image_preserves_application_argv0(self):
        archive = self.compile('''I32 main argc:I32 argv:Char** () {
            If (argc != 2) { Return 1; } Println(argv[0]); Println(argv[1]); Return 37;
        }''')
        self.execute(archive, ['nested'], code=37,
                     output=str(archive)+'\nnested\n', prefix=[VM.parent.parent/'libexec/CMotive.exz'])

    def test_vector_and_string_bounds_are_checked(self):
        for expression, arguments in [('argv[argc+1]', []), ('argv[1][1]', [''])]:
            with self.subTest(expression=expression):
                archive = self.compile('I32 main argc:I32 argv:Char** () { Println('+expression+'); Return 0; }')
                result = self.execute(archive, arguments, code=1)
                self.assertIn('out of bounds', result.stderr)

    def test_argument_storage_cannot_be_deleted_as_new(self):
        for expression in ('argv', 'argv[1]'):
            with self.subTest(expression=expression):
                archive = self.compile('I32 main argc:I32 argv:Char** () { Delete '+expression+'; Return 0; }')
                result = self.execute(archive, ['value'], code=1)
                self.assertIn('Delete', result.stderr)

    def test_large_argument_and_many_empty_arguments(self):
        archive = self.compile('''I32 main argc:I32 argv:Char** () {
            If (argc != 1026 || argv[1][65535] != 'a' || argv[1][65536] != 0) { Return 1; }
            index:I32=2; While (index < argc) { If (argv[index][0] != 0) { Return 2; } index++; }
            Return argv[argc] == Null ? 0 : 3;
        }''')
        self.execute(archive, ['a'*65536, *(['']*1024)])

    def test_all_source_extensions_and_integer_count_aliases(self):
        for extension, count in [('CMOT','I32'), ('CMTV','Int32'), ('HMOT','Int'), ('HMTV','U64')]:
            with self.subTest(extension=extension, count=count):
                archive = self.compile(f'I32 main argc:{count} argv:Char** () {{ Return argc == 1 && argv[1] == Null ? 0 : 1; }}', extension)
                self.execute(archive)

    def test_invalid_main_signatures_preserve_existing_output(self):
        signatures = [
            'I32 main argc:I32 ()', 'I32 main argc:Double argv:Char** ()',
            'I32 main argc:I8 argv:Char** ()', 'I32 main argc:I32* argv:Char** ()',
            'I32 main argc:I32 argv:Char* ()', 'I32 main argc:I32 argv:I32** ()',
            'I32 main argc:I32 argv:Char** extra:I32 ()',
            'I32 main argc:I32=1 argv:Char**=Null ()', 'Double main ()',
        ]
        for signature in signatures:
            with self.subTest(signature=signature):
                self.compile(signature+' { Return 0; }', rejected=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
