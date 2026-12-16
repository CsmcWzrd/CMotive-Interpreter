#!/usr/bin/env python3
"""Isolated helper controls; no qualification receipts or source tests changed."""
import importlib.util
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
PROJECT = Path(os.environ.get('CMOTIVE_RETENTION_REVIEW_ROOT', Path.cwd())).resolve()
WORK = PROJECT.parent / 'network-dependency-work'
alias_candidates = [WORK, PROJECT / '3rd_party']
alias_candidates += sorted((PROJECT / 'build').glob('clean-build-*/*/3rd_party'))
ALIASES = Path(os.environ['CMOTIVE_RETENTION_ALIAS_ROOT']).resolve() if 'CMOTIVE_RETENTION_ALIAS_ROOT' in os.environ else next(
    (path for path in alias_candidates if (path / 'sources/curl-8.24.0/lib/.libs/libcurl.la').is_symlink()), WORK)
spec = importlib.util.spec_from_file_location('cmotive_retention_controls', PROJECT / 'RETAIN-QUALIFICATION-EVIDENCE.py')
retention = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = retention
spec.loader.exec_module(retention)


class RetentionControls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cmotive-retention-controls-')
        self.addCleanup(self.temp.cleanup)
        self.outer = Path(self.temp.name)
        self.root = self.outer / 'project'
        self.root.mkdir()
        (self.root / retention.CANONICAL_SDK).mkdir(parents=True)
        (self.root / 'real').write_bytes(b'original file\x00\xff')
        (self.root / 'other').write_bytes(b'other file')
        (self.root / 'd').mkdir()
        (self.outer / 'outside').write_bytes(b'outside project')

    def rejects(self, name):
        with self.assertRaises((retention.RetentionError, OSError)):
            retention.file_source(self.root, name)

    def test_actual_generated_dependency_file_aliases(self):
        aliases = sorted(path for path in (ALIASES / 'sources').rglob('*') if path.is_symlink())
        parent_aliases = 0
        self.assertGreaterEqual(len(aliases), 30)
        for path in aliases:
            with self.subTest(path=str(path)):
                before = os.readlink(path)
                source = retention.file_source(ALIASES, path.relative_to(ALIASES).as_posix())
                self.assertEqual(source.physical, path.resolve(strict=True))
                self.assertEqual(b''.join(retention.read_chunks(source)), path.read_bytes())
                self.assertEqual(source.links[0][1], before)
                parent_aliases += '..' in Path(before).parts
        self.assertGreaterEqual(parent_aliases, 12)

    def test_parent_alias(self):
        (self.root / 'd/alias').symlink_to('../real')
        source = retention.file_source(self.root, 'd/alias')
        self.assertEqual(b''.join(retention.read_chunks(source)), b'original file\x00\xff')
        self.assertEqual(source.links[0][1], '../real')

    def test_multiple_confined_parent_components(self):
        (self.root / 'd/e').mkdir()
        (self.root / 'd/e/alias').symlink_to('../../real')
        self.assertEqual(retention.file_source(self.root, 'd/e/alias').physical, self.root / 'real')

    def test_plain_intermediate_directory_and_parent(self):
        (self.root / 'alias').symlink_to('d/../real')
        self.assertEqual(retention.file_source(self.root, 'alias').physical, self.root / 'real')

    def test_relative_escape(self):
        (self.root / 'd/alias').symlink_to('../../outside')
        self.rejects('d/alias')

    def test_absolute_escape(self):
        (self.root / 'alias').symlink_to(self.outer / 'outside')
        self.rejects('alias')

    def test_absolute_confined_alias(self):
        (self.root / 'alias').symlink_to(self.root / 'real')
        self.assertEqual(retention.file_source(self.root, 'alias').physical, self.root / 'real')

    def test_directory_alias_as_file(self):
        (self.root / 'alias').symlink_to('d', target_is_directory=True)
        self.rejects('alias')

    def test_directory_alias_in_path(self):
        (self.root / 'dirlink').symlink_to(self.root, target_is_directory=True)
        (self.root / 'alias').symlink_to('dirlink/real')
        self.rejects('alias')
        self.rejects('dirlink/real')

    def test_parent_does_not_hide_directory_link(self):
        (self.root / 'dirlink').symlink_to(self.root / 'd', target_is_directory=True)
        (self.root / 'alias').symlink_to('dirlink/../real')
        self.rejects('alias')

    def test_parent_does_not_hide_missing_directory(self):
        (self.root / 'alias').symlink_to('missing/../real')
        self.rejects('alias')

    def test_cycle_and_depth(self):
        (self.root / 'a').symlink_to('b')
        (self.root / 'b').symlink_to('a')
        self.rejects('a')
        for index in range(42):
            (self.root / ('chain' + str(index))).symlink_to('real' if index == 41 else 'chain' + str(index + 1))
        self.rejects('chain0')

    def test_dangling_and_special_files(self):
        (self.root / 'alias').symlink_to('missing')
        self.rejects('alias')
        os.mkfifo(self.root / 'fifo')
        (self.root / 'pipealias').symlink_to('fifo')
        self.rejects('pipealias')

    def test_archive_and_receipt_paths_stay_strict(self):
        for text in ('../file', 'd/../real', 'd//real', 'd/./real', '/real', 'a:b', 'a\\b', 'a\nb'):
            with self.subTest(path=text):
                with self.assertRaises(retention.RetentionError):
                    retention.member_name(text)
        for text in ('../file', 'build/../real', str(self.outer / 'outside')):
            with self.assertRaises(retention.RetentionError):
                retention.relative_receipt_path(self.root, text, build=True)

    def test_invalid_link_text(self):
        for index, text in enumerate(('./real', 'd//../real', 'a:b', 'a\\b', 'a\nb')):
            name = 'alias' + str(index)
            (self.root / name).symlink_to(text)
            self.rejects(name)

    def test_changed_link_text_is_detected(self):
        path = self.root / 'd/alias'
        path.symlink_to('../real')
        source = retention.file_source(self.root, 'd/alias')
        path.unlink()
        path.symlink_to('../other')
        with self.assertRaises(retention.RetentionError):
            retention.digest_source(source)

    def test_recreated_link_same_text_is_detected(self):
        path = self.root / 'd/alias'
        path.symlink_to('../real')
        source = retention.file_source(self.root, 'd/alias')
        path.unlink()
        path.symlink_to('../real')
        with self.assertRaises(retention.RetentionError):
            retention.digest_source(source)

    def test_changed_target_data_is_detected(self):
        (self.root / 'd/alias').symlink_to('../real')
        source = retention.file_source(self.root, 'd/alias')
        (self.root / 'real').write_bytes(b'replaced target')
        with self.assertRaises(retention.RetentionError):
            retention.digest_source(source)

    def test_mutation_during_read_is_detected(self):
        (self.root / 'real').write_bytes(b'A' * (retention.BLOCK + 7))
        (self.root / 'd/alias').symlink_to('../real')
        source = retention.file_source(self.root, 'd/alias')
        chunks = retention.read_chunks(source)
        self.assertEqual(len(next(chunks)), retention.BLOCK)
        with (self.root / 'real').open('r+b') as changed:
            changed.seek(retention.BLOCK)
            changed.write(b'B')
        with self.assertRaises(retention.RetentionError):
            list(chunks)

    def test_intermediate_directory_mutation_is_detected(self):
        (self.root / 'alias').symlink_to('d/../real')
        source = retention.file_source(self.root, 'alias')
        (self.root / 'd').rmdir()
        (self.root / 'd').symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(retention.RetentionError):
            retention.digest_source(source)

    def test_optional_native_installation_selection(self):
        (self.root / 'build/base').mkdir(parents=True)
        base = 'build/base'
        receipts = {
            'native-components.json': {'work_directory': base, 'instrumented_runtime_tree': base},
            'sanitized-commands.json': {'snapshot_directory': base, 'runtime_source': base},
            'clean-build-reproducibility.json': {'builds': [{'directory': base, 'name': 'unit-fixture'}]},
            'race-qualification.json': {'work_directory': base, 'snapshot_directory': base, 'instrumented_runtime_tree': base},
            'network-qualification.json': {'work_directory': base},
        }
        self.assertEqual(set(retention.retained_trees(self.root, receipts)), {base, retention.CANONICAL_SDK})
        receipts['native-missing-installation.json'] = {'status': 'BLOCKED'}
        receipts['native-absent-installation.json'] = {'status': 'BLOCKED', 'work_directory': 'build/absent'}
        self.assertEqual(set(retention.retained_trees(self.root, receipts)), {base, retention.CANONICAL_SDK})
        (self.root / 'build/native').mkdir()
        receipts['native-local-installation.json'] = {'status': 'unit-fixture', 'work_directory': 'build/native'}
        self.assertEqual(set(retention.retained_trees(self.root, receipts)), {base, 'build/native', retention.CANONICAL_SDK})

    def test_canonical_sdk_identity_enforces_exact_pair(self):
        for name in (retention.CANONICAL_RUNTIME, retention.SDK_RUNTIME):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'isolated unit fixture runtime')
        for name in ('include/parrot/config.h', 'Makefile', 'parrot'):
            path = self.root / retention.CANONICAL_SDK / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'isolated configured SDK fixture')
        expected = hashlib.sha256(b'isolated unit fixture runtime').hexdigest()
        result = retention.canonical_sdk_identity(self.root, expected)
        self.assertTrue(result['sdk_runtime_matches_canonical'])
        self.assertTrue(result['complete_tree_retained'])
        self.assertEqual(result['files_sha256']['blib/lib/libparrot.so.8.2.0'], expected)
        with self.assertRaises(retention.RetentionError):
            retention.canonical_sdk_identity(self.root, '0' * 64)
        (self.root / retention.SDK_RUNTIME).write_bytes(b'a different clean-build runtime')
        with self.assertRaises(retention.RetentionError):
            retention.canonical_sdk_identity(self.root, expected)
        (self.root / retention.SDK_RUNTIME).write_bytes(b'isolated unit fixture runtime')
        (self.root / retention.CANONICAL_SDK / 'include/parrot/config.h').unlink()
        with self.assertRaises(OSError):
            retention.canonical_sdk_identity(self.root, expected)

    def test_canonical_sdk_tree_fully_inventoried(self):
        for name in retention.CANONICAL_TREES:
            (self.root / name).mkdir(exist_ok=True)
        for name in ('downloads', 'licenses', 'install', 'provenance', 'logs', 'test-tools', 'test-downloads'):
            (self.root / '3rd_party' / name).mkdir(parents=True, exist_ok=True)
        marker = retention.CANONICAL_SDK + '/deep/generated/retention-marker.o'
        (self.root / marker).parent.mkdir(parents=True)
        (self.root / marker).write_bytes(b'generated SDK object retained')
        selected = {retention.CANONICAL_SDK: ['explicit canonical SDK unit fixture']}
        inventory, absent = retention.inventory(self.root, selected, [], set(), PROJECT / 'RETAIN-QUALIFICATION-EVIDENCE.py')
        self.assertIn(marker, inventory)
        self.assertEqual(b''.join(retention.read_chunks(inventory[marker])), b'generated SDK object retained')
        self.assertEqual(absent, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
