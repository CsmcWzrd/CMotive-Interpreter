#!/usr/bin/env python3
"""Negative release-tool regressions. Synthetic PBC is validated, never run."""
import copy
import hashlib
import importlib.util
import json
import lzma
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT/'tools'/filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


distribution = module('distribution_under_test', 'check_distribution.py')
package = module('packaging_under_test', 'package_release.py')
gate = module('gate_under_test', 'release_gate.py')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pad(data):
    return data + bytes((-len(data)) % 4096)


def raw_archive():
    raw = bytearray(4096)
    raw[:8] = b'CMEXZ002'
    struct.pack_into('<IIIIQ', raw, 8, 2, 1, 2, 4096, 7*4096)
    raw[32:64] = b'parrot-8.2-pbc-13.1'.ljust(32, b'\0')
    payload = b'\xfePBC\r\n\x1a\n' + bytes((8, 0, 0, 8, 2, 0, 13, 1, 0, 0)) + bytes(14)
    metadata = b'meta'
    for name, kind in [('a.LIBCMOT', 2), ('z.EXZCMOT', 1)]:
        header = bytearray(4096)
        struct.pack_into('<IIQQQQ', header, 0, kind, len(name), len(payload), len(metadata), 4096, 4096)
        header[40:72] = hashlib.sha256(payload).digest()
        header[72:104] = hashlib.sha256(metadata).digest()
        header[104:104+len(name)] = name.encode()
        raw += header + pad(metadata) + pad(payload)
    return raw


def compress(raw, check=lzma.CHECK_CRC64):
    raw = bytearray(raw)
    raw[64:96] = hashlib.sha256(raw[4096:]).digest()
    return pad(lzma.compress(raw, format=lzma.FORMAT_XZ, check=check))


class DistributionToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cmotive-distribution-test-')
        self.base = Path(self.temp.name)
        self.root = self.base/'project'
        self.root.mkdir()
        self.sequence = 0

    def tearDown(self):
        self.temp.cleanup()

    def next_path(self, name):
        self.sequence += 1
        return self.base/f'{self.sequence}-{name}'

    def release(self):
        path = self.next_path('release')
        path.mkdir()
        (path/'one.txt').write_bytes(b'one')
        (path/'two.txt').write_bytes(b'two')
        (path/'SHA256SUMS.txt').write_text(digest(b'one')+'  one.txt\n'+digest(b'two')+'  two.txt\n')
        return path

    def private_sources(self, *, cmake=False):
        root = self.next_path('private-release')
        base = root / ('share/cmotive/3rd_party' if cmake else '3rd_party')
        notices = root / ('share/cmotive/licenses/third_party' if cmake else '3rd_party/licenses')
        (base / 'downloads').mkdir(parents=True)
        notices.mkdir(parents=True)
        entries = []
        for name in distribution.native.PRIVATE_LIBRARY_STEMS:
            data = ('retained upstream source for ' + name).encode()
            filename = name + '-1.0.tar.xz'
            (base / 'downloads' / filename).write_bytes(data)
            (notices / (name + '-LICENSE.txt')).write_text('Retained ' + name + ' notice\n')
            entries.append({'name': name, 'version': '1.0', 'filename': filename, 'sha256': digest(data),
                            'source_build_required': True, 'linkage': 'shared'})
        (notices / 'libssh-extra').mkdir()
        (notices / 'libssh-extra/OpenSSL-exception.txt').write_text('Retained additional linking exception\n')
        (base / 'lock.json').write_text(json.dumps({'schema_version': 1, 'libraries': entries}))
        for name in ('build.py', 'build_native.py', 'relocate.py', 'runtime-feature-probe.c', 'sqlite-feature-test.c', 'README.md',
                     'backend_providers.py', 'backend-feature-probe.c'):
            (base / name).write_text('retained build input: ' + name)
        providers = []
        (base/'licenses').mkdir(exist_ok=True)
        for name in ('libxml2', 'pcre2', 'icu'):
            entry = next(row for row in entries if row['name'] == name)
            notice = name + '-LICENSE.txt'
            (base/'licenses'/notice).write_bytes((notices/notice).read_bytes())
            providers.append({'name': name, 'version': entry['version'],
                              'archive': {key: entry[key] for key in ('filename', 'sha256')},
                              'notice_files': ['licenses/' + notice]})
        (base/'backend-profiles.json').write_text(json.dumps({
            'format': 1, 'target': 'linux-x86_64', 'providers': providers}))
        (base/'source-verification').mkdir()
        (base/'source-verification/acquisition.json').write_text('{"synthetic_fixture":true}\n')
        return root, base, notices

    def archive(self, entries):
        path = self.next_path('release.zip')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with zipfile.ZipFile(path, 'w') as z:
                for name, data, mode in entries:
                    info = zipfile.ZipInfo(name)
                    info.create_system = 3
                    info.external_attr = mode << 16
                    z.writestr(info, data)
        return path

    def exz(self, raw=None, blob=None):
        path = self.next_path('archive.exz')
        path.write_bytes(blob if blob is not None else compress(raw if raw is not None else raw_archive()))
        return path

    def test_manifest_complete_and_unchanged(self):
        release = self.release()
        self.assertEqual(set(distribution.verify_manifest(release)), {'one.txt', 'two.txt'})
        (release/'one.txt').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            distribution.verify_manifest(release)

    def test_manifest_omissions_duplicates_and_unsafe_paths(self):
        for case in ('omitted', 'extra', 'duplicate', 'parent', 'absolute', 'drive', 'noncanonical', 'bad_digest', 'self'):
            with self.subTest(case=case):
                release = self.release(); manifest = release/'SHA256SUMS.txt'; text = manifest.read_text()
                if case == 'omitted': text = text.splitlines()[0]+'\n'
                elif case == 'extra': text += digest(b'absent')+'  absent.txt\n'
                elif case == 'duplicate': text += text.splitlines()[0]+'\n'
                elif case == 'bad_digest': text = 'g'+text[1:]
                else:
                    name = {'parent':'../secret', 'absolute':'/etc/passwd', 'drive':'C:/secret',
                            'noncanonical':'./one.txt', 'self':'SHA256SUMS.txt'}[case]
                    text += digest(b'unknown')+'  '+name+'\n'
                manifest.write_text(text)
                with self.assertRaises(ValueError): distribution.verify_manifest(release)

    def test_extract_rejects_unsafe_and_conflicting_members_before_writing(self):
        regular = stat.S_IFREG | 0o644
        cases = [
            [('../outside', b'x', regular)], [('/absolute', b'x', regular)],
            [('root/a\\b', b'x', regular)], [('root/C:evil', b'x', regular)],
            [('root/./a', b'x', regular)], [('root/a', b'x', regular), ('root/a', b'y', regular)],
            [('root/link', b'../../outside', stat.S_IFLNK | 0o777)],
            [('root/a', b'x', regular), ('root/a/b', b'y', regular)],
            [('root/a', b'x', regular), ('other/a', b'y', regular)],
            [('root/dir/', b'', stat.S_IFREG | 0o644)],
        ]
        for entries in cases:
            with self.subTest(entries=entries):
                path = self.archive(entries); dest = self.next_path('extract')
                with self.assertRaises(ValueError): distribution.extract(path, dest)
                self.assertFalse(dest.exists(), 'preflight must finish before any file is extracted')

    def test_package_roundtrip_determinism_and_source_preservation(self):
        (self.root/'document Ω.txt').write_bytes(b'content')
        (self.root/'bin').mkdir(); tool = self.root/'bin/tool'; tool.write_bytes(b'tool'); tool.chmod(0o755)
        members = ['document Ω.txt', 'bin/tool']
        before = {p: p.read_bytes() for p in (self.root/'document Ω.txt', tool)}
        one, two = self.next_path('one.zip'), self.next_path('two.zip')
        with mock.patch.object(package, 'ROOT', self.root):
            package.write_zip(one, members, 'Release')
            package.write_zip(two, list(reversed(members)), 'Release')
        self.assertEqual(one.read_bytes(), two.read_bytes())
        release = distribution.extract(one, self.next_path('extracted'))
        self.assertEqual(set(distribution.verify_manifest(release)), set(members))
        self.assertTrue((release/'bin/tool').stat().st_mode & stat.S_IXUSR)
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_fixture_package_ignores_generated_caches_and_preserves_source_and_data(self):
        fixtures = self.root/'tests/fixtures'
        retained = ('module.py', 'helper.c', 'example.CMOT', 'payload.bin',
                    'upper.PYC', '__pycache__-data/keep.bin', 'ordinary/__pycache__')
        caches = ('module.pyc', 'legacy.pyo', '__pycache__/module.cpython-312.pyc',
                  '__pycache__/arbitrary.bin', 'nested/__pycache__/source.py')
        for name in retained + caches:
            path = fixtures/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(('fixture: '+name).encode())
        expected = {'tests/fixtures/'+name for name in retained}
        one, two = self.next_path('fixtures-one.zip'), self.next_path('fixtures-two.zip')
        with mock.patch.object(package, 'ROOT', self.root):
            self.assertEqual(set(package.fixture_source_members()), expected)
            package.write_zip(one, package.fixture_source_members(), 'Release')
            for name in caches:
                (fixtures/name).write_bytes(b'regenerated bytecode cache')
            (fixtures/'new.pyc').write_bytes(b'new cache')
            self.assertEqual(set(package.fixture_source_members()), expected)
            package.write_zip(two, package.fixture_source_members(), 'Release')
            self.assertEqual(one.read_bytes(), two.read_bytes())
            for name in retained:
                with self.subTest(protected_fixture=name):
                    path = fixtures/name
                    before = path.read_bytes()
                    path.write_bytes(before+b' changed')
                    changed = self.next_path('fixtures-changed.zip')
                    package.write_zip(changed, package.fixture_source_members(), 'Release')
                    self.assertNotEqual(one.read_bytes(), changed.read_bytes())
                    path.write_bytes(before)
        release = distribution.extract(one, self.next_path('fixtures-extracted'))
        self.assertEqual(set(distribution.verify_manifest(release)), expected)

    def test_atomic_package_preserves_old_file_on_late_failure(self):
        for name in ('a', 'b'): (self.root/name).write_bytes(name.encode())
        output = self.next_path('existing.zip'); output.write_bytes(b'previous valid release')
        original = package.read_member
        def fail_on_second(path):
            if path.name == 'b': raise OSError('injected read failure')
            return original(path)
        with mock.patch.object(package, 'ROOT', self.root):
            with mock.patch.object(package, 'read_member', side_effect=fail_on_second):
                with self.assertRaises(OSError): package.write_zip(output, ['a', 'b'], 'Release')
            self.assertEqual(output.read_bytes(), b'previous valid release')
            with mock.patch.object(zipfile.ZipFile, 'testzip', return_value='corrupt-member'):
                with self.assertRaises(RuntimeError): package.write_zip(output, ['a'], 'Release')
            self.assertEqual(output.read_bytes(), b'previous valid release')
            def changed(): raise ValueError('stale qualification')
            with self.assertRaises(ValueError): package.write_zip(output, ['a'], 'Release', changed)
        self.assertEqual(output.read_bytes(), b'previous valid release')
        self.assertEqual(list(self.base.glob(output.name+'.tmp-*')), [])

    def test_package_member_preflight_refuses_missing_unsafe_and_nonregular(self):
        (self.root/'a').write_bytes(b'a')
        output = self.next_path('existing.zip'); output.write_bytes(b'old')
        cases = [['missing'], ['../outside'], ['/absolute'], ['a', 'a'], ['SHA256SUMS.txt'], ['./a']]
        if hasattr(os, 'symlink'):
            (self.root/'link').symlink_to(self.root/'a'); cases.append(['link'])
        if hasattr(os, 'mkfifo'):
            os.mkfifo(self.root/'pipe'); cases.append(['pipe'])
        with mock.patch.object(package, 'ROOT', self.root):
            for members in cases:
                with self.subTest(members=members):
                    with self.assertRaises((OSError, ValueError)): package.write_zip(output, members, 'Release')
                    self.assertEqual(output.read_bytes(), b'old')

    def test_fresh_not_ga_report_allowed_and_stale_report_refused(self):
        report = {'status':'NOT_GA', 'production_ready':False, 'evidence_fresh':True,
                  'blockers':[{'id':'TOOL_BYTECODE_IMAGES'}]}
        synthetic = SimpleNamespace(evidence_freshness_errors=lambda: [], evaluate=lambda: copy.deepcopy(report))
        with mock.patch.object(package, 'ROOT', self.root), mock.patch.dict(sys.modules, {'release_gate':synthetic}):
            self.assertEqual(package.prepare_readiness(), report)
            self.assertEqual(json.loads((self.root/'PRODUCTION-READINESS.json').read_text()), report)
            package.readiness_unchanged(report)
            synthetic.evidence_freshness_errors = lambda: ['binary changed']
            with self.assertRaisesRegex(ValueError, 'fresh executed evidence'): package.prepare_readiness()
            with self.assertRaisesRegex(ValueError, 'changed while packaging'): package.readiness_unchanged(report)
        self.assertEqual(json.loads((self.root/'PRODUCTION-READINESS.json').read_text()), report)

    def test_exz_valid_and_all_packaged_archives_get_native_verification(self):
        expected = ['examples/math.exz', 'extra/dependency.exz', 'stdlib/core.exz']
        for name in expected:
            p = self.root/name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(compress(raw_archive()))
        calls = []
        rows = distribution.verify_archives(self.root, dict.fromkeys(expected), self.root/'bin/CMotive', calls.append)
        self.assertEqual([r['file'] for r in rows], expected)
        self.assertEqual([str(call[2].relative_to(self.root)) for call in calls], expected)
        self.assertTrue(all(call[1] == '--verify' for call in calls))
        with self.assertRaises(ValueError): distribution.verify_archives(self.root, {}, None, calls.append)

    def test_exz_rehashed_malformed_headers_names_padding_and_profile(self):
        for offset, fmt, value in [(12,'<I',3),(12,'<I',2),(16,'<I',0),(16,'<I',129),
                (4096,'<I',3),(4100,'<I',241),(4104,'<Q',2**64-1),(4112,'<Q',2**64-1),(4120,'<Q',8192)]:
            with self.subTest(offset=offset, value=value):
                raw = raw_archive(); struct.pack_into(fmt,raw,offset,value)
                with self.assertRaises(ValueError): distribution.check_exz(self.exz(raw))
        for offset in (32,96,8191,8192+4,12288+32):
            with self.subTest(padding_or_engine=offset):
                raw=raw_archive();raw[offset]=1
                with self.assertRaises(ValueError): distribution.check_exz(self.exz(raw))
        for name in ('../a.LIBCMOT','.hidden.LIBCMOT','a/lib.LIBCMOT','a.libcmot','z.EXZCMOT'):
            with self.subTest(name=name):
                raw=raw_archive();struct.pack_into('<I',raw,4100,len(name));raw[4200:8192]=bytes(3992)
                raw[4200:4200+len(name)]=name.encode()
                with self.assertRaises(ValueError): distribution.check_exz(self.exz(raw))
        for byte in (16,17):
            raw=raw_archive();raw[12288+byte]=1;raw[4136:4168]=hashlib.sha256(raw[12288:12320]).digest()
            with self.assertRaises(ValueError): distribution.check_exz(self.exz(raw))
        raw=raw_archive();raw[8192]=0;raw[4168:4200]=hashlib.sha256(raw[8192:8196]).digest()
        with self.assertRaises(ValueError): distribution.check_exz(self.exz(raw))

    def test_exz_rejects_concatenation_truncation_and_wrong_checksum(self):
        valid=compress(raw_archive())
        cases=[valid+valid,valid+bytes(4096),valid[:-1],valid[:-1]+b'\1',
               compress(raw_archive(),lzma.CHECK_CRC32),pad(b'\x7fELF'+bytes(20))]
        for blob in cases:
            with self.subTest(size=len(blob), prefix=blob[:8]):
                with self.assertRaises(ValueError): distribution.check_exz(self.exz(blob=blob))

    def test_validation_remains_active_under_python_optimization(self):
        raw=raw_archive();struct.pack_into('<I',raw,12,3);bad=self.exz(raw)
        release=self.release();(release/'SHA256SUMS.txt').write_text('')
        program='''
import importlib.util,sys
from pathlib import Path
from types import SimpleNamespace
s=importlib.util.spec_from_file_location("check",sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
calls=[lambda:m.check_exz(Path(sys.argv[2])),lambda:m.verify_manifest(Path(sys.argv[3])),lambda:m.validate_command(SimpleNamespace(returncode=7,stdout="bad"),0,"expected",{})]
for check in calls:
    try:check()
    except ValueError:continue
    raise SystemExit("validation disabled under optimization")
'''
        result=subprocess.run([sys.executable,'-O','-c',program,str(ROOT/'tools/check_distribution.py'),str(bad),str(release)],
                              capture_output=True,text=True,timeout=20,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_native_gate_rejects_wrong_binary_unstable_missing_suite_and_changed_log(self):
        binaries={name:digest(name.encode()) for name in gate.BINARY_PATHS}
        suites=[];(self.root/'evidence').mkdir()
        for name in sorted(gate.REQUIRED_SUITES):
            log=self.root/'evidence'/(name+'.log');log.write_text('PASS\n')
            suites.append({'name':name,'status':'PASS','exit':0,'log':str(log.relative_to(self.root)), 'log_sha256':digest(log.read_bytes())})
        good={'status':'PASS','source_fingerprint':'source','test_fingerprint':'tests',
              'binary_sha256':binaries,'build_identity_unchanged':True,'test_identity_unchanged':True,
              'host':{'system':'Linux','machine':'x86_64'},'suites':suites}
        with mock.patch.object(gate,'ROOT',self.root):
            self.assertEqual(gate.native_receipt_errors(good,'source','tests',binaries),[])
            for failure in ('binary','build','test_identity','source','tests','missing','duplicate','failed','host','log_digest'):
                with self.subTest(failure=failure):
                    receipt=copy.deepcopy(good)
                    if failure=='binary':receipt['binary_sha256']['bin/CMotive']='0'*64
                    elif failure=='build':receipt['build_identity_unchanged']=False
                    elif failure=='test_identity':receipt['test_identity_unchanged']=False
                    elif failure=='source':receipt['source_fingerprint']='old'
                    elif failure=='tests':receipt['test_fingerprint']='old'
                    elif failure=='missing':receipt['suites'].pop()
                    elif failure=='duplicate':receipt['suites'].append(receipt['suites'][0])
                    elif failure=='failed':receipt['suites'][0]['exit']=1
                    elif failure=='host':receipt['host']['machine']='arm64'
                    elif failure=='log_digest':receipt['suites'][0]['log_sha256']='0'*64
                    self.assertTrue(gate.native_receipt_errors(receipt,'source','tests',binaries))
            (self.root/suites[0]['log']).write_text('changed\n')
            self.assertTrue(gate.native_receipt_errors(good,'source','tests',binaries))

    def test_private_dependency_sources_preserve_locks_archives_and_all_notices(self):
        make, _, _ = self.private_sources()
        cmake, _, _ = self.private_sources(cmake=True)
        a = distribution.native.dependency_sources(make)
        b = distribution.native.dependency_sources(cmake)
        self.assertEqual(distribution.native.dependency_identity(a), distribution.native.dependency_identity(b))
        self.assertEqual(len(a['libraries']), 12)
        self.assertEqual(len(a['archives']), 12)
        self.assertEqual(len(a['notices']), 13)
        self.assertTrue(any(name.endswith('OpenSSL-exception.txt') for name in a['notices']))
        self.assertFalse(any(str(make) in name for name in (*a['archives'], *a['notices'], *a['recipes'])))

    def test_private_dependency_sources_reject_missing_or_changed_required_files(self):
        for missing in ('lock.json', 'downloads/curl-1.0.tar.xz', 'README.md', 'LICENSE'):
            with self.subTest(missing=missing):
                root, base, notices = self.private_sources()
                path = notices / 'curl-LICENSE.txt' if missing == 'LICENSE' else base / missing
                path.unlink()
                with self.assertRaises((ValueError, OSError)):
                    distribution.native.dependency_sources(root)
        root, base, _ = self.private_sources()
        (base / 'downloads/curl-1.0.tar.xz').write_bytes(b'substituted source')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            distribution.native.dependency_sources(root)

    def test_private_dependency_lock_rejects_unsafe_names_duplicates_and_non_source_profiles(self):
        for change in ('path', 'duplicate', 'digest', 'shared', 'source', 'empty-license'):
            with self.subTest(change=change):
                root, base, notices = self.private_sources()
                path = base / 'lock.json'
                lock = json.loads(path.read_text())
                entry = lock['libraries'][0]
                if change == 'path': entry['filename'] = '../outside.tar.xz'
                elif change == 'duplicate': lock['libraries'].append(entry.copy())
                elif change == 'digest': entry['sha256'] = 'not-a-digest'
                elif change == 'shared': entry['linkage'] = 'static'
                elif change == 'source': entry['source_build_required'] = False
                elif change == 'empty-license': (notices / (entry['name'] + '-LICENSE.txt')).write_bytes(b'')
                path.write_text(json.dumps(lock))
                with self.assertRaises(ValueError):
                    distribution.native.dependency_sources(root)

    def test_private_runtime_probe_requires_exact_locked_versions_and_real_digest(self):
        root, _, _ = self.private_sources()
        sources = distribution.native.dependency_sources(root)
        lines = [hashlib.sha256(b'abc').hexdigest(), '1.0/openssl/zlib', '1.0', 'OpenSSL 1.0 fixture', '1.0',
                 'libcurl/1.0 OpenSSL/1.0 libssh/1.0/openssl/zlib nghttp2/1.0 ngtcp2/1.0 nghttp3/1.0', '1.0',
                 '1.0', '1.0', '17.0.0', '1.0', '18.0', '79.1']
        self.assertTrue(distribution.native.verify_private_runtime_output('\n'.join(lines) + '\n', sources))
        for index in range(len(lines)):
            with self.subTest(line=index):
                changed = lines.copy()
                changed[index] += 'changed'
                if index == 1: changed[index] = '1.01/openssl/zlib'
                if index == 3: changed[index] = 'OpenSSL 1.01 fixture'
                if index == 5: changed[index] = changed[index].replace('libcurl/1.0 ', 'libcurl/1.01 ')
                with self.assertRaises(ValueError):
                    distribution.native.verify_private_runtime_output('\n'.join(changed), sources)
        for changed in (lines[:-1], lines + ['extra']):
            with self.assertRaises(ValueError):
                distribution.native.verify_private_runtime_output('\n'.join(changed), sources)
        probe = distribution.native.private_runtime_probe(sources['libraries'])
        self.assertTrue(probe.startswith('#####CMotive\n') and probe.endswith('#####CMotive-End\n'))
        self.assertIn('CREATE TABLE staging', probe)
        self.assertNotIn('http://', probe)


if __name__=='__main__':unittest.main(verbosity=2)
