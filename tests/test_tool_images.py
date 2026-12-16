#!/usr/bin/env python3
"""Command-image scenarios exercised through the installed-style launchers.

These tests require observable effects: an archive must be created, expected
output must appear, and failures must preserve existing output. A process that
exits successfully before doing the requested work cannot pass this suite.
"""
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from native_tools import command_image, command_path, diagnostic_sanitizer_pins, module_abi, relocate_commands, verify_native_binary

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import native_evidence
BCC = command_path('compiler')
VM = command_path('vm')
BUILDER = command_path('image_builder')
IMAGES = {'CMotive.exz': command_image('vm'), 'CMotiveBCC.exz': command_image('compiler')}
SOURCE = '#####CMotive\nI32 main () { Println(42); Return 0; }\n#####CMotive-End\n'


def members(blob):
    """Independent XZ/extent/hash oracle, without using the C EXZ reader."""
    if len(blob) % 4096:
        raise ValueError('physical archive is not padded to 4096')
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    raw = decoder.decompress(blob)
    if not decoder.eof or decoder.check != lzma.CHECK_CRC64 or any(decoder.unused_data):
        raise ValueError('invalid XZ envelope')
    if raw[:8] != b'CMEXZ002':
        raise ValueError('wrong container format')
    version, kind, count, alignment, length = struct.unpack_from('<IIIIQ', raw, 8)
    if (version, alignment, length) != (2, 4096, len(raw)):
        raise ValueError('wrong container dimensions')
    if raw[64:96] != hashlib.sha256(raw[4096:]).digest():
        raise ValueError('container digest mismatch')
    result, offset = [], 4096
    for _ in range(count):
        header = raw[offset:offset+4096]
        role, name_size, data_size, text_size, data_pad, text_pad = struct.unpack_from('<IIQQQQ', header)
        name = header[104:104+name_size].decode('ascii')
        if any(header[104+name_size:]) or data_pad != (data_size+4095)//4096*4096 or text_pad != (text_size+4095)//4096*4096:
            raise ValueError('member alignment/padding mismatch')
        offset += 4096
        metadata = raw[offset:offset+text_size]
        if any(raw[offset+text_size:offset+text_pad]):
            raise ValueError('nonzero metadata padding')
        offset += text_pad
        data = raw[offset:offset+data_size]
        if any(raw[offset+data_size:offset+data_pad]):
            raise ValueError('nonzero bytecode padding')
        offset += data_pad
        if header[40:72] != hashlib.sha256(data).digest() or header[72:104] != hashlib.sha256(metadata).digest():
            raise ValueError('member digest mismatch')
        result.append((role, name, data, metadata.decode('utf-8')))
    if offset != len(raw):
        raise ValueError('unaccounted container data')
    return kind, result


class ToolImages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for command in (BCC, VM, BUILDER):
            verify_native_binary(command)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='cmotive-command-images-')
        self.directory = Path(self.temporary.name)
        self.source = self.directory/'main.CMOT'
        self.source.write_text(SOURCE)
        self.output = self.directory/'main.exz'

    def tearDown(self):
        self.temporary.cleanup()

    def command(self, arguments, expected=None, cwd=None, env=None, timeout=30):
        result = subprocess.run(list(map(str, arguments)), cwd=cwd or self.directory,
            env=env, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
        self.assertGreaterEqual(result.returncode, 0, 'process terminated by a signal')
        if os.name == 'nt':
            # These scenarios use small, nonnegative application statuses.
            # A Windows exception/loader NTSTATUS must not pass a rejection case.
            self.assertLess(result.returncode, 0x80000000, 'native Windows process exception or loader failure')
        self.assertNotIn('Exception caught while looking for a handler', result.stderr)
        self.assertNotIn('AddressSanitizer', result.stderr)
        if expected is not None:
            self.assertEqual(result.returncode, expected,
                f'{arguments}\nstdout={result.stdout!r}\nstderr={result.stderr!r}')
        return result

    def compile(self, *extra, direct=False):
        prefix = [VM, IMAGES['CMotiveBCC.exz'], '--'] if direct else [BCC]
        result = self.command([*prefix, self.source, '-o', self.output, *extra], expected=0)
        self.assertTrue(self.output.is_file(), 'successful compiler did not create the requested archive')
        members(self.output.read_bytes())
        self.assertEqual(result.stderr, '')
        return result

    def test_images_contain_real_bytecode_and_padded_members(self):
        for name in ('CMotive', 'CMotiveBCC'):
            with self.subTest(name=name):
                kind, entries = members(IMAGES[name+'.exz'].read_bytes())
                self.assertEqual(kind, 1)
                self.assertEqual(len(entries), 1)
                role, member, data, metadata = entries[0]
                self.assertEqual((role, member), (1, name+'.EXZCMOT'))
                self.assertTrue(data.startswith(b'\xfePBC\r\n\x1a\n'))
                self.assertIn(f'// CMOTIVE-MODULE {module_abi()}\n', metadata)
                self.assertIn('// CMTOOL '+name+' 1\n', metadata)
                self.assertIn('// CMEXPORT cmotive_entry\n', metadata)

    def test_versions_and_help_run_both_images(self):
        for name, command in (('CMotive', VM), ('CMotiveBCC', BCC)):
            direct = [VM, IMAGES[name+'.exz'], '--']
            for option in ('--version', '--help'):
                with self.subTest(name=name, option=option):
                    native = self.command([command, option], expected=0)
                    image = self.command([*direct, option], expected=0)
                    self.assertEqual(native.stdout, image.stdout)
                    self.assertIn(name, native.stdout)
                    self.assertNotEqual(native.stdout, '')
                    self.assertEqual(native.stderr+image.stderr, '')

    def test_command_version_agrees_with_source_and_image_module_abi(self):
        expected = module_abi()
        for name, command in (('CMotive', VM), ('CMotiveBCC', BCC)):
            with self.subTest(command=name):
                result = self.command([command, '--version'], expected=0)
                reported = re.findall(r'\bmodule ABI (\d+)\b', result.stdout)
                self.assertEqual(reported, [str(expected)])
                _, entries = members(IMAGES[name+'.exz'].read_bytes())
                self.assertEqual(len(entries), 1)
                headers = re.findall(r'^// CMOTIVE-MODULE (\d+)$', entries[0][3], re.M)
                self.assertEqual(headers, reported,
                                 'command version and actual encoded image use different module ABIs')

    def test_compile_and_execute_observable_program(self):
        self.compile()
        result = self.command([VM, self.output], expected=0)
        self.assertEqual((result.stdout, result.stderr), ('42\n', ''))

    def test_direct_compiler_and_runtime_images(self):
        self.compile(direct=True)
        result = self.command([VM, IMAGES['CMotive.exz'], '--', self.output], expected=0)
        self.assertEqual((result.stdout, result.stderr), ('42\n', ''))

    def test_nonzero_program_status_survives_staged_dispatch(self):
        self.source.write_text(SOURCE.replace('Return 0', 'Return 37'))
        self.compile()
        for prefix in ([VM], [VM, IMAGES['CMotive.exz'], '--']):
            with self.subTest(prefix=prefix):
                result = self.command([*prefix, self.output], expected=37)
                self.assertEqual(result.stdout, '42\n')

    def test_runtime_failure_after_host_callback_returns_diagnostic(self):
        self.source.write_text('#####CMotive\nI32 main () { cmotive_sys_io_print_int(9); x : Int = 0; Println(7/x); Return 0; }\n#####CMotive-End\n')
        self.compile()
        result = self.command([VM, self.output])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('9', result.stdout)
        self.assertIn('zero', result.stderr.lower())

    def test_invalid_source_preserves_old_output_before_loading_links(self):
        sentinel = b'previous complete result\x00'
        variants = [SOURCE.replace('#####CMotive\n', '', 1),
                    SOURCE.replace('#####CMotive-End', '#####cmotive-End'),
                    '\n'+SOURCE, SOURCE+'unexpected\n']
        for source in variants:
            with self.subTest(source=source):
                self.source.write_text(source)
                self.output.write_bytes(sentinel)
                result = self.command([BCC, self.source, '-o', self.output,
                    '--link', self.directory/'absent.exz'])
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.output.read_bytes(), sentinel)
                self.assertNotIn('cannot open', result.stderr.lower())

    def test_all_source_extensions(self):
        for extension in ('CMOT', 'CMTV', 'HMOT', 'HMTV', 'cmot', 'cmtv', 'hmot', 'hmtv'):
            with self.subTest(extension=extension):
                self.source = self.directory/('source.'+extension)
                self.source.write_text(SOURCE)
                self.compile()
                self.assertEqual(self.command([VM, self.output], expected=0).stdout, '42\n')

    def test_library_warns_and_cannot_be_executed(self):
        self.source.write_text('#####CMotive\nI32 answer () { Return 42; }\n#####CMotive-End\n')
        self.compile('--library')
        kind, entries = members(self.output.read_bytes())
        self.assertEqual(kind, 2)
        self.assertTrue(all(entry[1].endswith('.LIBCMOT') for entry in entries))
        for prefix in ([VM], [VM, IMAGES['CMotive.exz'], '--']):
            result = self.command([*prefix, self.output])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertIn('warning', result.stderr.lower())
            self.assertRegex(result.stderr.lower(), r'librar(?:y|ies)')

    def test_separate_library_linking_and_source_markers(self):
        library_source = self.directory/'answer.HMTV'
        library_source.write_text('#####CMotive\nI32 answer () { Return 42; }\n#####CMotive-End\n')
        library = self.directory/'answer.exz'
        self.command([BCC, library_source, '--library', '-o', library], expected=0)
        self.assertTrue(library.is_file())
        self.source.write_text('#####CMotive\nI32 main () { Println(answer()); Return 0; }\n#####CMotive-End\n')
        self.compile('--link', library)
        self.assertEqual(len(members(self.output.read_bytes())[1]), 2)
        self.assertEqual(self.command([VM, self.output], expected=0).stdout, '42\n')

    def test_inspect_and_verify_do_not_run_program(self):
        self.compile()
        result = self.command([VM, '--inspect', self.output], expected=0)
        metadata = json.loads(result.stdout)
        self.assertEqual(metadata['kind'], 'executable')
        self.assertEqual(len(metadata['entries']), 1)
        result = self.command([VM, '--verify', self.output], expected=0)
        self.assertIn('Verified 1 module', result.stdout)
        self.assertNotIn('42', result.stdout)

    def test_check_and_preprocess_have_no_archive_side_effect(self):
        result = self.command([BCC, self.source, '--check'], expected=0)
        self.assertEqual(result.stdout+result.stderr, '')
        self.assertFalse(self.output.exists())
        result = self.command([BCC, '-E', self.source], expected=0)
        self.assertIn('Println(42)', result.stdout)
        self.assertFalse(self.output.exists())

    def test_diagnostic_pir_is_created_only_at_requested_path(self):
        pir = self.directory/'diagnostic output.pir'
        self.compile('--emit-pir', pir)
        self.assertTrue(pir.is_file())
        self.assertIn('cmotive_entry', pir.read_text())
        before = pir.read_bytes()
        result = self.command([BCC, self.source, '-o', self.output, '--emit-pir', pir])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(pir.read_bytes(), before)

    def test_cli_rejects_native_flags_and_extra_inputs(self):
        for option in ('-c', '-S', '--native', '--shared', '-Wl,example', 'extra.CMOT'):
            with self.subTest(option=option):
                result = self.command([BCC, self.source, '-o', self.output, option], expected=2)
                self.assertIn('unknown', result.stderr)
                self.assertFalse(self.output.exists())

    def test_cli_requires_option_values(self):
        for option in ('-o', '--module', '--emit-pir', '--link', '-I'):
            with self.subTest(option=option):
                result = self.command([BCC, self.source, option], expected=2)
                self.assertIn('requires a value', result.stderr)

    def test_unicode_paths_and_both_include_spellings(self):
        include = self.directory/'headers café क'
        include.mkdir()
        (include/'answer.HMOT').write_text('#####CMotive\nI32 answer () { Return 42; }\n#####CMotive-End\n')
        self.source = self.directory/"main ' quoted café.CMOT"
        self.source.write_text('#####CMotive\n#include "answer.HMOT"\nI32 main () { Println(answer()); Return 0; }\n#####CMotive-End\n')
        self.output = self.directory/"result ' quoted क.exz"
        previous = None
        for arguments in (['-I', include], ['-I'+str(include)]):
            self.compile(*arguments)
            blob = self.output.read_bytes()
            if previous is not None:
                self.assertEqual(blob, previous)
            previous = blob
            self.assertEqual(self.command([VM, self.output], expected=0).stdout, '42\n')

    def test_unknown_runtime_options_and_nonexistent_archives(self):
        self.command([VM, '--native'], expected=2)
        result = self.command([VM, self.directory/'missing.exz'])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('cannot open', result.stderr)

    def test_include_option_limit_is_enforced_by_bytecode(self):
        arguments = ['-I'+str(self.directory)]*128
        self.compile(*arguments)
        before = self.output.read_bytes()
        result = self.command([BCC, self.source, '-o', self.output, *arguments,
                               '-I'+str(self.directory)], expected=2)
        self.assertIn('limit', result.stderr)
        self.assertEqual(self.output.read_bytes(), before)

    def relocate(self):
        return relocate_commands(self.directory/'relocated café К')

    def test_relocation_without_path_or_loader_environment(self):
        installation = self.relocate()
        env = dict(native_evidence.clean_loader_environment(), PATH='')
        self.command([installation['compiler'], self.source, '-o', self.output], expected=0, env=env)
        self.assertTrue(self.output.is_file())
        result = self.command([installation['vm'], self.output], expected=0, env=env)
        self.assertEqual(result.stdout, '42\n')

    def test_relocation_executes_private_protocol_crypto_compression_and_database(self):
        installation = self.relocate()
        sources = native_evidence.dependency_sources(ROOT)
        self.source.write_text(native_evidence.private_runtime_probe(sources['libraries']), encoding='utf-8')
        env = dict(native_evidence.clean_loader_environment(), PATH='')
        self.command([installation['compiler'], self.source, '-o', self.output], expected=0, env=env)
        result = self.command([installation['vm'], self.output], expected=0, env=env)
        self.assertFalse(result.stderr)
        native_evidence.verify_private_runtime_output(result.stdout, sources)
        relocated = installation['compiler'].parent.parent
        self.assertTrue(any(path.name == 'legacy.so' and path.parent.name == 'ossl-modules'
                            for path in native_evidence.runtime_libraries(relocated)))

    def test_relocation_audit_rejects_missing_private_crypto_and_system_fallback(self):
        installation = self.relocate()
        relocated = installation['compiler'].parent.parent
        crypto = [path for path in native_evidence.runtime_libraries(relocated)
                  if path.name == 'libcrypto.so' or path.name.startswith('libcrypto.so.')]
        self.assertTrue(crypto)
        for path in crypto:
            path.unlink()
        with self.assertRaisesRegex(ValueError, 'Unresolved relocated runtime|fell back outside'):
            native_evidence.audit_linux_runtime(relocated, [installation['compiler'], installation['vm']],
                                                sanitizer_pins=diagnostic_sanitizer_pins())

    def test_missing_image_never_falls_back_to_native_parser(self):
        installation = self.relocate()
        installation['compiler_image'].unlink()
        for arguments in (['--version'], [self.source, '-o', self.output]):
            result = self.command([installation['compiler'], *arguments])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('cannot open', result.stderr)
            self.assertFalse(self.output.exists())

    def test_damaged_image_is_rejected_before_any_request(self):
        installation = self.relocate()
        image = installation['compiler_image']
        damaged = bytearray(image.read_bytes())
        damaged[-1] = 1
        image.write_bytes(damaged)
        result = self.command([installation['compiler'], self.source, '-o', self.output])
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.output.exists())

    def test_nested_command_limit_returns_to_host(self):
        result = self.command([VM, *([IMAGES['CMotive.exz']]*20), self.directory/'missing.exz'])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('nested command image limit', result.stderr)

    def test_tool_images_rebuild_reproducibly(self):
        builder = BUILDER
        self.assertTrue(builder.is_file())
        directories = [self.directory/'build one', self.directory/'build two']
        for directory in directories:
            directory.mkdir()
            self.command([builder, directory], expected=0)
        for name in ('CMotive.exz', 'CMotiveBCC.exz'):
            self.assertEqual((directories[0]/name).read_bytes(), (directories[1]/name).read_bytes())
            self.assertEqual((directories[0]/name).read_bytes(), IMAGES[name].read_bytes())


if __name__ == '__main__':
    from evidence_helpers import EvidenceRun
    report = {'scope': 'real bytecode command images and staged C engines', 'status': 'RUNNING'}
    with EvidenceRun(ROOT/'evidence/tool-bytecode-images.json', report, script=__file__,
                     fixtures=[ROOT/'src/tool_images.c', ROOT/'src/tool_services.c',
                               ROOT/'tests/native_tools.py', ROOT/'tools/native_evidence.py']) as evidence:
        result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ToolImages))
        report.update(status='PASS' if result.wasSuccessful() else 'FAIL',
                      test_groups=result.testsRun, skipped=len(result.skipped),
                      failures=len(result.failures), errors=len(result.errors))
    raise SystemExit(0 if report['status'] == 'PASS' else 1)
