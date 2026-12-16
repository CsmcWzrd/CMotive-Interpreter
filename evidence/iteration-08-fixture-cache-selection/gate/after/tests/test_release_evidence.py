#!/usr/bin/env python3
"""Prevent incomplete or stale receipts from qualifying a release.

All receipts, retained builds and logs are synthetic files under a temporary
mocked ROOT. This suite never reads, rewrites or executes canonical evidence.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import py_compile
import struct
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('cmotive_release_gate_under_test', PROJECT / 'tools/release_gate.py')
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sanitizer_object_bytes(soname, *, machine=62):
    """ELF metadata only; synthetic detector files are never executed or loaded."""
    data = bytearray(1024)
    data[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HHI', data, 16, 3, machine, 1)
    struct.pack_into('<Q', data, 32, 64)
    struct.pack_into('<HHH', data, 52, 64, 56, 2)
    strings = b'\0' + soname.encode('ascii') + b'\0'
    fields = ((14, 1), (5, 0x400200), (10, len(strings)), (0, 0))
    struct.pack_into('<IIQQQQQQ', data, 64, 1, 5, 0, 0x400000, 0, len(data), len(data), 4096)
    struct.pack_into('<IIQQQQQQ', data, 120, 2, 6, 256, 0x400100, 0, 16 * len(fields), 16 * len(fields), 8)
    for index, field in enumerate(fields):
        struct.pack_into('<qQ', data, 256 + index * 16, *field)
    data[512:512 + len(strings)] = strings
    return bytes(data)


class ReleaseEvidence(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='cmotive-evidence-unit-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        root_patch = patch.object(gate, 'ROOT', self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        host_patch = patch.object(gate.platform_evidence, 'host_identity', return_value={
            'system': 'Linux', 'architecture': 'x86_64', 'pointer_bytes': 8})
        host_patch.start()
        self.addCleanup(host_patch.stop)
        self.source = digest(b'qualified implementation')
        self.tests = digest(b'qualified tests')
        inputs = ['tools/qualify_network.py', 'tools/network_build.py', 'tools/qualify_sanitized_commands.py', 'tools/qualify_race.py', 'tools/release_gate.py', 'tools/check_clean_build.py',
                  'tools/bootstrap.sh', 'tools/build_parrot.sh', 'tools/build_examples.sh',
                  'tools/apply_parrot_patches.pl', 'Makefile', 'src/compiler.c', 'src/driver.c',
                  'src/host_bridge.c', 'src/host_services.c', 'examples/example.CMOT', 'vendor/parrot-source.zip',
                  '3rd_party/build.py', '3rd_party/build_native.py', '3rd_party/relocate.py', '3rd_party/runtime-feature-probe.c', '3rd_party/sqlite-feature-test.c']
        self.inputs = {name: self.write(name, ('source ' + name + '\n').encode()) for name in inputs}
        self.inputs['3rd_party/lock.json'] = self.write('3rd_party/lock.json', b'{"libraries":[{"name":"synthetic-locked-sdk"}]}\n')
        self.inputs['vendor/parrot-runtime-patches.json'] = self.write('vendor/parrot-runtime-patches.json', b'{"base_archive":"parrot-source.zip","patches":[]}\n')
        self.binaries = {name: self.write(name, ('canonical artifact ' + name).encode()) for name in gate.BINARY_PATHS}
        self.write('examples/example.exz', b'example EXZ bytes')
        self.sdk_fixture = {name:self.write(name, ('pinned ' + name).encode()) for name in ('3rd_party/install/include/curl/curl.h','3rd_party/install/lib/libcurl.so.4')}
        self.peer_fixture = {name:self.write(name, b'independent peer') for name in ('3rd_party/test-tools/h2/__init__.py',)}
        self.detector_files = {}
        for soname in ('libasan.so.8', 'libubsan.so.1', 'libtsan.so.2'):
            relative = 'system-runtimes/' + soname
            self.write(relative, sanitizer_object_bytes(soname))
            self.detector_files[soname] = self.root / relative
        self.native = self.native_receipt()
        self.sanitized = self.sanitized_receipt()
        self.clean = self.clean_receipt()
        self.race = self.race_receipt()
        self.network = self.network_receipt()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return digest(data)

    def log(self, name, text='observed synthetic execution result\n'):
        relative = 'evidence/' + name + '.log'
        return {'log': relative, 'log_sha256': self.write(relative, text.encode())}

    def command(self, name, *, code=0, text='observed synthetic execution result\n', prefix='command', cwd='.'):
        return {'name': name, 'command': ['synthetic-runner', name], 'cwd': cwd, 'exit': code,
                'status': 'PASS' if code == 0 else 'FAIL', **self.log(prefix + '-' + name, text)}

    def common(self):
        return {'status': 'PASS', 'source_fingerprint': self.source, 'test_fingerprint': self.tests,
                'binary_sha256': dict(self.binaries), 'host': {'system': 'Linux', 'machine': 'x86_64'},
                'build_identity_unchanged': True, 'test_identity_unchanged': True}

    def detector_pins(self, *sonames):
        return {str(self.detector_files[name].resolve()): gate.sha(self.detector_files[name]) for name in sonames}

    def native_receipt(self):
        report = self.common()
        tree, work = 'build/instrumented', 'build/native-components'
        report.update(ordinary_runtime_sha256=self.binaries['lib/libparrot.so.8.2.0'],
                      patch_manifest_sha256=self.inputs['vendor/parrot-runtime-patches.json'],
                      instrumented_runtime_tree=str(self.root / tree), work_directory=work,
                      instrumented_runtime_sha256=self.write(tree + '/blib/lib/libparrot.so.8.2.0', b'instrumented VM'),
                      instrumented_sdk_config_sha256=self.write(tree + '/include/parrot/config.h', b'instrumented SDK'),
                      leak_sanitizer={'status': 'BLOCKED', 'claimed_leak_checks': 0},
                      sanitizer_environment={'ASAN_OPTIONS': 'detect_leaks=0', 'UBSAN_OPTIONS': 'halt_on_error=1'},
                      commands=[], components=[])
        for name in ('compiler-version', 'lsan-probe-build', 'parrot-sanitizer-symbols'):
            text = '__asan_init\n__ubsan_handle_add_overflow\n' if name.endswith('symbols') else 'observed build\n'
            report['commands'].append(self.command(name, text=text, prefix='native'))
        for name in ('lsan-clean', 'lsan-intentional-leak'):
            report['commands'].append(self.command(name, code=1, text='LeakSanitizer does not work under ptrace\n', prefix='native'))
        for mode in ('ordinary', 'sanitized'):
            for name in sorted(gate.NATIVE_COMPONENTS):
                label = mode + '-' + name
                run = self.command(label, prefix='native')
                row = {'mode': mode, 'name': name, 'status': 'PASS',
                       'whole_vm_instrumented': mode == 'sanitized' and name in gate.VM_COMPONENTS,
                       'run_log': run['log'], 'run_log_sha256': run['log_sha256'], 'output': 'checks passed\n'}
                if name != 'integer-opcodes':
                    build = self.command(label + '-build', prefix='native')
                    report['commands'].append(build)
                    row.update(build_log=build['log'], binary_sha256=self.write(work + '/' + mode + '/' + name, label.encode()))
                report['commands'].append(run)
                if name == 'platform':
                    launch = self.command(label + '-process', prefix='native')
                    report['commands'].append(launch)
                    row['process_launch'] = {'status': 'PASS', 'log': launch['log'], 'log_sha256': launch['log_sha256'], 'output': 'process checks passed\n'}
                report['components'].append(row)
        return report

    def sanitized_receipt(self):
        report = self.common()
        snapshot = 'build/sanitized/project'
        report.update(snapshot_directory=snapshot, snapshot_input_sha256={**self.inputs, **self.sdk_fixture, **self.peer_fixture},
                      sanitizer_runtime_sha256=self.detector_pins('libasan.so.8', 'libubsan.so.1'),
                      network_sdk_sha256=dict(self.sdk_fixture), peer_tool_sha256=dict(self.peer_fixture),
                      runtime_sha256=self.native['instrumented_runtime_sha256'],
                      runtime_source=self.native['instrumented_runtime_tree'],
                      source_identity_unchanged=True, binary_identity_unchanged=True,
                      snapshot_identity_unchanged=True, canonical_inputs_match_snapshot=True,
                      artifact_identity_unchanged=True, artifact_sha256={}, commands=[], suites=[])
        for name in report['snapshot_input_sha256']:
            self.write(snapshot + '/' + name, (self.root / name).read_bytes())
        for name in gate.BINARY_PATHS:
            data = b'instrumented VM' if name == 'lib/libparrot.so.8.2.0' else ('instrumented ' + name).encode()
            report['artifact_sha256'][name] = self.write(snapshot + '/' + name, data)
        report['artifact_sha256']['bin/build-tool-images'] = self.write(snapshot + '/bin/build-tool-images', b'image builder')
        names = ['build-compiler', 'build-host_bridge', 'build-host_services', 'link-CMotive', 'link-CMotiveBCC',
                 'link-build-tool-images', 'tool-images', 'library-CMotiveAndObjective', 'library-Sys', 'library-SysSTL']
        report['commands'] = [self.command(name, prefix='sanitized', cwd=snapshot) for name in names]
        report['suites'] = [self.command(name, prefix='sanitized', cwd=snapshot) for name in sorted(gate.SANITIZED_SUITES)]
        return report

    def clean_receipt(self):
        report = self.common()
        copied = {name: value for name, value in self.inputs.items() if name not in ('tools/check_clean_build.py', 'tools/release_gate.py', 'tools/qualify_sanitized_commands.py')}
        archives = {name: value for name, value in self.binaries.items() if name.endswith('.exz')}
        archives['examples/example.exz'] = gate.sha(self.root / 'examples/example.exz')
        report.update(input_sha256={**copied, **{name: self.inputs[name] for name in ('tools/check_clean_build.py', 'tools/release_gate.py')}},
                      snapshot_input_sha256=copied, input_identity_unchanged=True, snapshot_identity_unchanged=True,
                      all_exz_byte_identical=True, canonical_exz_sha256=archives, expected_exz_paths=sorted(archives),
                      expected_exz_count=len(archives), byte_identical_exz_count=len(archives),
                      commands=[], logs=[], builds=[], comparisons=[], work_directory='build/clean')
        for label in ('first', 'second'):
            directory = 'build/clean/' + label
            for name in copied:
                self.write(directory + '/' + name, (self.root / name).read_bytes())
            for name in archives:
                self.write(directory + '/' + name, (self.root / name).read_bytes())
            native = {name: self.write(directory + '/' + name, (label + '-' + name).encode())
                      for name in ('bin/CMotive', 'bin/CMotiveBCC', 'bin/build-tool-images', 'lib/libparrot.so.8.2.0')}
            library = directory + '/lib/libparrot.so.8.2.0'
            sdk_library = directory + '/vendor/parrot-master/blib/lib/libparrot.so.8.2.0'
            self.write(sdk_library, (self.root / library).read_bytes())
            self.write(directory + '/vendor/parrot-master/parrot', ('parrot-' + label).encode())
            config = self.write(directory + '/vendor/parrot-master/include/parrot/config.h', ('config-' + label).encode())
            build = {'name': label, 'directory': directory, 'status': 'PASS', 'clean_start': True,
                     'source_inputs_unchanged': True, 'native_sha256': native,
                     'exz_sha256': dict(archives), 'sdk_config_sha256': config, 'loader_resolution': []}
            external_path = directory + '/3rd_party/provenance/source-build.json'
            external = {'mode':'source-build', 'fresh_source_build_commands_executed':True, 'exit_status':0,
                        'libraries':[{'name':'synthetic-locked-sdk'}],
                        'recipe_sha256':self.inputs['3rd_party/build_native.py'], 'lock_sha256':self.inputs['3rd_party/lock.json']}
            build['third_party_source_build'] = external_path
            build['third_party_source_build_sha256'] = self.write(external_path, json.dumps(external).encode())
            dependency_names = ['curl.so.4','sqlite3.so.0','ssh.so.4','netsnmp.so.40','ssl.so.3','crypto.so.3','z.so.1','nghttp2.so.14','nghttp3.so.9','ngtcp2.so.16','ngtcp2_crypto_ossl.so.0']
            dependency_paths = ['3rd_party/install/lib/lib' + name for name in dependency_names]
            sdk_paths = dependency_paths + ['3rd_party/install/include/curl/curl.h', '3rd_party/install/include/sqlite3.h']
            build['third_party_sdk_sha256'] = {name:self.write(directory + '/' + name, (label + ' ' + name).encode()) for name in sdk_paths}
            private_loaded = {directory + '/' + name:build['third_party_sdk_sha256'][name] for name in dependency_paths}
            for stage in ('bootstrap', 'verify-patches', 'examples', 'version-CMotive', 'version-CMotiveBCC'):
                report['commands'].append(self.command(label + '-' + stage, prefix='clean', cwd=directory))
            for name in ('bin/CMotive', 'bin/CMotiveBCC', 'bin/build-tool-images', 'vendor/parrot-master/parrot'):
                resolved = sdk_library if name.startswith('vendor/') else library
                logtext = 'libparrot.so.8.2.0 => ' + str(self.root / resolved) + ' (0x12345678)\n'
                command = self.command(label + '-loader-' + Path(name).name, text=logtext, prefix='clean', cwd=directory)
                report['commands'].append(command)
                build['loader_resolution'].append({'binary': name, 'resolved_library': resolved,
                    'runtime_sha256': native['lib/libparrot.so.8.2.0'], 'own_rebuilt_runtime': True,
                    'private_network_sha256': private_loaded if name.startswith('bin/') else {},
                    'log': command['log'], 'log_sha256': command['log_sha256']})
            for suffix in ('parrot-configure.log', 'parrot-build.log', 'parrot-version.txt'):
                path = 'evidence/clean-build-' + label + '-' + suffix
                report['logs'].append({'log': path, 'log_sha256': self.write(path, b'observed runtime build\n')})
            report['builds'].append(build)
        for name, value in archives.items():
            report['comparisons'].append({'path': name, 'canonical_sha256': value, 'first_sha256': value,
                'second_sha256': value, 'builds_byte_identical': True,
                'first_matches_canonical': True, 'second_matches_canonical': True})
        return report

    def race_receipt(self):
        report = self.common()
        work, tree = 'build/race', 'build/race-sdk'
        snapshot = work + '/project'
        report.update(detector_available=True, whole_vm_instrumented=True,
                      sanitizer_runtime_sha256=self.detector_pins('libtsan.so.2'),
                      snapshot_directory=snapshot, snapshot_input_sha256={**self.inputs, **self.sdk_fixture, **self.peer_fixture},
                      network_sdk_sha256=dict(self.sdk_fixture), peer_tool_sha256=dict(self.peer_fixture),
                      snapshot_identity_unchanged=True, canonical_inputs_match_snapshot=True,
                      source_identity_unchanged=True, canonical_binary_identity_unchanged=True,
                      artifact_identity_unchanged=True, instrumented_runtime_identity_unchanged=True,
                      completed_native_components=1, completed_whole_vm_components=7,
                      completed_interpreted_suites=16, work_directory=work,
                      instrumented_runtime_tree=str(self.root / tree),
                      instrumented_runtime_sha256=self.write(tree + '/blib/lib/libparrot.so.8.2.0', b'TSan VM'),
                      instrumented_sdk_config_sha256=self.write(tree + '/include/parrot/config.h', b'TSan SDK'),
                      patch_manifest_sha256=self.inputs['vendor/parrot-runtime-patches.json'],
                      sanitizer_environment={'TSAN_OPTIONS': 'halt_on_error=1:exitcode=66:history_size=4'},
                      runtime_reused=False, artifact_sha256={}, commands=[], components=[], suites=[])
        for name in report['snapshot_input_sha256']:
            self.write(snapshot + '/' + name, (self.root / name).read_bytes())
        for name in gate.BINARY_PATHS:
            data = b'TSan VM' if name == 'lib/libparrot.so.8.2.0' else ('TSan ' + name).encode()
            report['artifact_sha256'][name] = self.write(snapshot + '/' + name, data)
        report['artifact_sha256']['bin/build-tool-images'] = self.write(snapshot + '/bin/build-tool-images', b'TSan image builder')
        names = ['probe-build-clean', 'probe-build-intentional-race', 'probe-clean', 'probe-intentional-race',
                 'parrot-patches', 'parrot-configure', 'parrot-build', 'parrot-symbols', 'command-images',
                 'command-build-compiler', 'command-build-host_bridge', 'command-build-host_services',
                 'command-link-CMotive', 'command-link-CMotiveBCC', 'command-link-build-tool-images',
                 'library-CMotiveAndObjective', 'library-Sys', 'library-SysSTL']
        for name in names:
            text = {'probe-clean': 'counter=400000\n',
                    'probe-intentional-race': 'WARNING: ThreadSanitizer: data race\n',
                    'parrot-symbols': 'U __tsan_read8\nU __tsan_write8\n'}.get(name, 'completed instrumented build\n')
            row = self.command(name, code=66 if name == 'probe-intentional-race' else 0, text=text, prefix='race', cwd=snapshot)
            row['status'] = 'PASS'
            report['commands'].append(row)
        for name in ('host-services', 'embedding', 'embedding-lifetime', 'lifetime-paths', 'extended-bridge', 'format-bridge', 'callback', 'alarm'):
            report['commands'].append(self.command(name + '-build', prefix='race', cwd=snapshot))
            run = self.command(name, text='PASS: completed native checks\n', prefix='race', cwd=snapshot)
            report['commands'].append(run)
            report['components'].append({'name': name, 'status': 'PASS', 'whole_vm_instrumented': name != 'host-services',
                'binary_sha256': self.write(work + '/' + name, ('TSan binary ' + name).encode()),
                'run_log': run['log'], 'run_log_sha256': run['log_sha256']})
        for name in ('test_tool_images', 'test_sys_stdlib', 'test_sys_stl', 'test_sys_compatibility', 'test_sys_extended', 'test_class_value_arrays', 'test_array_value_models', 'test_formatted_output', 'test_format_library', 'test_web_backend', 'test_backend_services', 'test_network_transfer', 'test_ssh_snmp', 'test_tls_quic', 'test_database', 'test_noncopyable'):
            run = self.command(name, prefix='race', cwd=snapshot)
            report['commands'].append(run)
            report['suites'].append(dict(run))
        return report

    def network_receipt(self):
        report = self.common()
        for flag in ('source_identity_unchanged', 'test_identity_unchanged', 'binary_identity_unchanged', 'sdk_identity_unchanged', 'peer_identity_unchanged'):
            report[flag] = True
        report['network_sdk_sha256'] = {name: self.write(name, ('pinned ' + name).encode()) for name in (
            '3rd_party/install/include/curl/curl.h', '3rd_party/install/lib/libcurl.so.4')}
        report['peer_tool_sha256'] = {name: self.write(name, b'independent peer') for name in ('3rd_party/test-tools/h2/__init__.py',)}
        report['suites'] = []
        for name in ('test_web_backend', 'test_backend_services', 'test_network_transfer', 'test_ssh_snmp', 'test_tls_quic', 'test_database', 'test_noncopyable'):
            row = self.command(name, text='Ran 1 test in 0.1s\n\nOK\n', prefix='network')
            self.write('tests/'+name+'.py', b'import unittest\nclass Fixture(unittest.TestCase):\n    def test_case(self): pass\n')
            row['command'] = ['python3','-B','tests/'+name+'.py']
            row.update(test_methods=1, skipped_methods=0)
            report['suites'].append(row)
        report.update(test_methods=7, skipped_methods=0, passed_methods=7,
                      leak_checks_completed=0, full_imap4rev2_conformance=False, commands=[])
        names = ['resource-' + mode for mode in ('ordinary', 'asan-ubsan', 'tsan')]
        names += ['web-' + mode for mode in ('ordinary', 'asan-ubsan')]
        names += ['backend-' + mode for mode in ('ordinary', 'asan-ubsan', 'disabled')]
        for name in names:
            count = 26714 if name.startswith('web-') else (13 if name.endswith('-disabled') else 1890)
            text = '6146 exact destructors\n' if name.startswith('resource-') else ('contracts: ' + str(count) + ' checks passed\n')
            row = self.command(name, text=text, prefix='network')
            row['binary'] = 'build/network-resource-qualification/' + name
            row['binary_sha256'] = self.write(row['binary'], ('executable ' + name).encode())
            if not name.startswith('resource-'):
                row.update(checks=count, expected_checks=count)
            report['commands'] += [self.command(name + '-build', prefix='network'), row]
        protocol = self.command('ssh-snmp-asan-ubsan', prefix='network',
            text='17 SSH/SNMP checks passed\n267 SSH/SNMP checks passed\n340 SSH/SNMP checks passed\n201 SSH/SNMP checks passed\nRan 4 tests in 1.0s\nOK\n')
        protocol.update(test_methods=4, skipped_methods=0, checks=825, expected_checks=825,
                        group_checks=[17,267,340,201], environment={
                            'CMOTIVE_TEST_CFLAGS':'-fsanitize=address,undefined -fno-omit-frame-pointer',
                            'ASAN_OPTIONS':'detect_leaks=0:halt_on_error=1', 'UBSAN_OPTIONS':'halt_on_error=1'})
        protocol['command'] = ['python3','-B','tests/test_ssh_snmp.py','NativeProtocolTests']
        report['protocol_sanitizers'] = [protocol]
        return report

    def test_diagnostic_snapshots_require_all_dependencies_and_peer_inputs(self):
        for kind,original in (('sanitized',self.sanitized), ('race',self.race)):
            with self.subTest(kind=kind):
                report=copy.deepcopy(original)
                report['snapshot_input_sha256']={name:value for name,value in report['snapshot_input_sha256'].items() if not name.startswith('3rd_party/')}
                self.rejects(kind,report,'instrumented snapshots cannot omit private dependency inputs')
                report=copy.deepcopy(original);report['network_sdk_sha256']={}
                self.rejects(kind,report,'instrumented snapshots require the measured private SDK')
                report=copy.deepcopy(original);report['peer_tool_sha256']={}
                self.rejects(kind,report,'instrumented snapshots require independent peer identities')

    def test_current_complete_network_evidence_is_accepted(self):
        self.assertEqual(self.errors('network', self.network), [])

    def test_network_manifest_requires_the_complete_sdk_and_peer_inventory(self):
        for field in ('network_sdk_sha256', 'peer_tool_sha256'):
            with self.subTest(field=field):
                report = copy.deepcopy(self.network)
                report[field].pop(next(iter(report[field])))
                self.rejects('network', report, 'incomplete dependency identity cannot qualify')
        self.write('3rd_party/install/lib/libcurl.so.4', b'replaced private library')
        self.rejects('network', self.network, 'replaced SDK invalidates execution evidence')

    def test_network_test_counts_skips_and_native_executables_are_bound(self):
        for key, value in (('test_methods', 8), ('passed_methods', 5), ('leak_checks_completed', 1), ('full_imap4rev2_conformance', True)):
            with self.subTest(key=key):
                report = copy.deepcopy(self.network); report[key] = value
                self.rejects('network', report, 'unsupported execution totals or claims cannot qualify')
        report = copy.deepcopy(self.network); report['suites'][0]['skipped_methods'] = 1
        self.rejects('network', report, 'unexpected skip cannot qualify')
        report = copy.deepcopy(self.network); report['suites'][0]['test_methods'] = 2
        self.rejects('network', report, 'test count must match retained execution log')
        row = next(row for row in self.network['commands'] if row['name'] == 'resource-tsan')
        self.write(row['binary'], b'replaced resource harness')
        self.rejects('network', self.network, 'replaced instrumented executable invalidates result')

    def test_network_receipt_rejects_missing_or_duplicate_work_and_stale_source(self):
        report = copy.deepcopy(self.network); report['suites'][0] = copy.deepcopy(report['suites'][1])
        self.rejects('network', report, 'duplicate suite cannot replace another protocol suite')
        report = copy.deepcopy(self.network); report['commands'].pop()
        self.rejects('network', report, 'native components cannot be omitted')
        report = copy.deepcopy(self.network); report['source_fingerprint'] = 'changed'
        self.rejects('network', report, 'stale source cannot qualify')
        report = copy.deepcopy(self.network); report['suites'][0]['command'].append('Fixture.test_case')
        self.rejects('network', report, 'a selected method cannot substitute for the complete suite')
        self.write('tests/test_web_backend.py', b'import unittest\nclass Fixture(unittest.TestCase):\n    def test_case(self): pass\n    def test_omitted(self): pass\n')
        self.rejects('network', self.network, 'every declared test method must be executed')

    def test_network_raw_failure_logs_override_pass_metadata_for_every_suite(self):
        # Exercise each integration point, not just the shared parser. These
        # contradictory receipts remain entirely inside the mocked ROOT.
        for index, original in enumerate(self.network['suites']):
            with self.subTest(suite=original['name']):
                path = self.root / original['log']
                saved = path.read_bytes()
                try:
                    report = copy.deepcopy(self.network)
                    row = report['suites'][index]
                    row['log_sha256'] = self.write(row['log'], b'Ran 1 test in 0.1s\n\nFAILED (failures=1)\n')
                    errors = self.errors('network', report)
                    self.assertTrue(any(original['name'] + ': raw unittest result ' in error for error in errors), errors)
                finally:
                    path.write_bytes(saved)

    def test_network_and_protocol_raw_results_require_one_complete_success_summary(self):
        for section in ('suites', 'protocol_sanitizers'):
            original = self.network[section][0]
            path = self.root / original['log']
            saved = path.read_bytes()
            prefix = saved[:saved.index(b'Ran ')].decode()
            count = original['test_methods']
            summary = f'Ran {count} tests in 0.1s\n'
            invalid = {
                'missing-count': 'OK\n',
                'missing-result': summary,
                'zero-count': 'Ran 0 tests in 0.1s\n\nOK\n',
                'partial-count': f'Ran {count} tests in \n\nOK\n',
                'wrong-count': f'Ran {count + 1} tests in 0.1s\n\nOK\n',
                'duplicate-count': summary + summary + '\nOK\n',
                'duplicate-result': summary + '\nOK\nOK\n',
                'failure': summary + '\nFAILED (failures=1)\n',
                'error': summary + '\nFAILED (errors=1)\n',
                'hidden-error': 'ERROR: test_case (__main__.Fixture.test_case)\n' + summary + '\nOK\n',
                'hidden-failure': 'FAIL: test_case (__main__.Fixture.test_case)\n' + summary + '\nOK\n',
                'traceback-before-success': 'Traceback (most recent call last):\n' + summary + '\nOK\n',
                'retry-mixed-results': summary + '\nFAILED (errors=1)\n' + summary + '\nOK\n',
                'expected-failure': summary + '\nOK (expected failures=1)\n',
                'unreported-skip': summary + '\nOK (skipped=1)\n',
                'wrong-order': 'OK\n' + summary,
                'output-after-result': summary + '\nOK\nunfinished output\n',
            }
            try:
                for name, text in invalid.items():
                    with self.subTest(section=section, defect=name):
                        report = copy.deepcopy(self.network)
                        row = report[section][0]
                        row['log_sha256'] = self.write(row['log'], (prefix + text).encode())
                        errors = self.errors('network', report)
                        self.assertTrue(any(': raw unittest result ' in error for error in errors), errors)
            finally:
                path.write_bytes(saved)

    def test_network_tls_skip_is_bound_to_the_named_leak_detector_method(self):
        report = copy.deepcopy(self.network)
        row = next(item for item in report['suites'] if item['name'] == 'test_tls_quic')
        self.write('tests/test_tls_quic.py', b'import unittest\nclass TLSQUIC(unittest.TestCase):\n'
                   b'    def test_native_binary_streams_lifetimes_and_rejections(self): pass\n'
                   b'    def test_native_strict_leak_sanitizer(self): pass\n')
        row.update(test_methods=2, skipped_methods=1)
        report.update(test_methods=8, skipped_methods=1, passed_methods=7)
        skip = (
            "test_native_strict_leak_sanitizer (__main__.TLSQUIC.test_native_strict_leak_sanitizer) ... skipped "
            "'strict LSan is a separate explicit gate; this environment previously rejected its ptrace-based detector'\n"
        )
        summary = '\nRan 2 tests in 0.1s\n\nOK (skipped=1)\n'
        row['log_sha256'] = self.write(row['log'], (skip + summary).encode())
        self.assertEqual(self.errors('network', report), [])
        invalid = {
            'interpreted-tls-skip': skip.replace('test_native_strict_leak_sanitizer', 'test_interpreted_tls_classes'),
            'interpreted-quic-skip': skip.replace('test_native_strict_leak_sanitizer', 'test_interpreted_quic_classes'),
            'wrong-class': skip.replace('.TLSQUIC.', '.OtherFixture.'),
            'wrong-reason': skip.replace('strict LSan is a separate explicit gate', 'fixture is unavailable'),
            'missing-verbose-row': '',
            'duplicate-skip-row': skip + skip,
        }
        for name, text in invalid.items():
            with self.subTest(defect=name):
                row['log_sha256'] = self.write(row['log'], (text + summary).encode())
                errors = self.errors('network', report)
                self.assertTrue(any(': raw unittest result ' in error for error in errors), errors)
        # A log's count cannot turn a completely skipped execution into proof.
        self.write('tests/test_tls_quic.py', b'import unittest\nclass TLSQUIC(unittest.TestCase):\n'
                   b'    def test_native_strict_leak_sanitizer(self): pass\n')
        row.update(test_methods=1, skipped_methods=1)
        report.update(test_methods=7, skipped_methods=1, passed_methods=6)
        row['log_sha256'] = self.write(row['log'], (skip + '\nRan 1 test in 0.1s\n\nOK (skipped=1)\n').encode())
        errors = self.errors('network', report)
        self.assertTrue(any(': raw unittest result ' in error for error in errors), errors)

    def test_protocol_native_sanitizer_results_cannot_be_omitted_or_substituted(self):
        for key, value in (('checks', 824), ('group_checks', [17,267,340]), ('test_methods', 3), ('environment', {})):
            with self.subTest(key=key):
                report = copy.deepcopy(self.network); report['protocol_sanitizers'][0][key] = value
                self.rejects('network', report, 'all native protocol sanitizer groups must execute')
        report = copy.deepcopy(self.network); report['protocol_sanitizers'] = []
        self.rejects('network', report, 'native protocol sanitizer coverage cannot be omitted')

    def errors(self, kind, report):
        if kind == 'network':
            return gate.network_receipt_errors(report, self.source, self.tests, self.binaries)
        if kind == 'native':
            return gate.native_component_errors(report, self.source, self.tests, self.binaries)
        if kind == 'sanitized':
            return gate.sanitized_command_errors(report, self.source, self.tests, self.binaries, self.native)
        if kind == 'race':
            return gate.race_receipt_errors(report, self.source, self.tests, self.binaries)
        return gate.clean_build_errors(report, self.source, self.tests, self.binaries)

    def rejects(self, kind, report, reason):
        errors = self.errors(kind, report)
        self.assertIsInstance(errors, list)
        self.assertTrue(errors, reason)

    def test_complete_consistent_receipts_are_accepted(self):
        for kind in ('native', 'sanitized', 'clean'):
            with self.subTest(kind=kind):
                self.assertEqual(self.errors(kind, getattr(self, kind)), [])

    def test_detector_pins_cannot_be_missing_malformed_or_hash_mismatched(self):
        for kind in ('sanitized', 'race'):
            original = getattr(self, kind)
            pin = next(iter(original['sanitizer_runtime_sha256']))
            mutations = {'missing': None, 'empty': {}, 'list': [], 'string': 'not a map',
                         'null': None, 'malformed-hash': {pin: 'bad'},
                         'wrong-hash': {pin: '0' * 64}, 'non-string-hash': {pin: 1},
                         'missing-file': {str(self.root / 'absent.so'): '0' * 64}}
            for name, value in mutations.items():
                with self.subTest(kind=kind, mutation=name):
                    changed = copy.deepcopy(original)
                    if name == 'missing': changed.pop('sanitizer_runtime_sha256')
                    else: changed['sanitizer_runtime_sha256'] = value
                    errors = self.errors(kind, changed)
                    self.assertTrue(any('sanitizer runtime pins' in error for error in errors))

    def test_detector_pins_require_the_exact_supported_detector_set(self):
        sets = {
            'sanitized': [('libasan.so.8',), ('libubsan.so.1',), ('libtsan.so.2',),
                          ('libasan.so.8', 'libubsan.so.1', 'libtsan.so.2')],
            'race': [('libasan.so.8',), ('libasan.so.8', 'libubsan.so.1'),
                     ('libtsan.so.2', 'libasan.so.8')],
        }
        for kind, selections in sets.items():
            for selection in selections:
                with self.subTest(kind=kind, selection=selection):
                    changed = copy.deepcopy(getattr(self, kind))
                    changed['sanitizer_runtime_sha256'] = self.detector_pins(*selection)
                    errors = self.errors(kind, changed)
                    self.assertTrue(any('pins require exactly' in error for error in errors))

    def test_detector_pin_paths_and_duplicate_sonames_are_rejected(self):
        for kind in ('sanitized', 'race'):
            original = getattr(self, kind)
            pin, expected = next(iter(original['sanitizer_runtime_sha256'].items()))
            path = Path(pin)
            for name, replacement in (
                    ('relative', path.relative_to(self.root).as_posix()),
                    ('noncanonical', str(path.parent / '..' / 'system-runtimes' / path.name))):
                with self.subTest(kind=kind, mutation=name):
                    changed = copy.deepcopy(original)
                    changed['sanitizer_runtime_sha256'].pop(pin)
                    changed['sanitizer_runtime_sha256'][replacement] = expected
                    self.rejects(kind, changed, 'detector pins require canonical absolute regular files')
            duplicate = self.root / ('duplicate-' + kind + '.so')
            duplicate.write_bytes(path.read_bytes())
            changed = copy.deepcopy(original)
            changed['sanitizer_runtime_sha256'][str(duplicate)] = expected
            self.rejects(kind, changed, 'two paths cannot declare the same detector SONAME')

    def test_detector_runtime_file_hash_target_and_provider_are_rechecked(self):
        for kind in ('sanitized', 'race'):
            original = getattr(self, kind)
            pin = next(iter(original['sanitizer_runtime_sha256']))
            path = Path(pin)
            data = path.read_bytes()
            soname = gate.platform_evidence.elf_dynamic(path)['soname']
            mutations = (
                ('changed-file', data + b'changed', False),
                ('wrong-native-target', sanitizer_object_bytes(soname, machine=183), True),
                ('private-provider', sanitizer_object_bytes('libcrypto.so.3'), True),
            )
            for name, replacement, update_digest in mutations:
                with self.subTest(kind=kind, mutation=name):
                    try:
                        path.write_bytes(replacement)
                        changed = copy.deepcopy(original)
                        if update_digest: changed['sanitizer_runtime_sha256'][pin] = gate.sha(path)
                        self.rejects(kind, changed, 'retained detector identity cannot be replaced')
                    finally:
                        path.write_bytes(data)

    def test_missing_duplicate_or_unsupported_components_are_rejected(self):
        for mutation in ('missing', 'duplicate', 'blocked', 'uninstrumented'):
            with self.subTest(mutation=mutation):
                report = copy.deepcopy(self.native)
                if mutation == 'missing': report['components'].pop()
                elif mutation == 'duplicate': report['components'].append(copy.deepcopy(report['components'][0]))
                elif mutation == 'blocked': report['components'][0]['status'] = 'BLOCKED'
                else: next(row for row in report['components'] if row['mode'] == 'sanitized' and row['name'] in gate.VM_COMPONENTS)['whole_vm_instrumented'] = False
                self.rejects('native', report, 'component scope cannot be inferred from overall PASS')

    def test_failed_or_uncorrelated_native_commands_cannot_hide_under_pass(self):
        for mutation in ('run-exit', 'missing-build', 'wrong-run-log', 'missing-process'):
            with self.subTest(mutation=mutation):
                report = copy.deepcopy(self.native)
                if mutation == 'run-exit':
                    row = next(row for row in report['commands'] if row['name'] == 'ordinary-host-services')
                    row['exit'], row['status'] = 1, 'FAIL'
                elif mutation == 'missing-build': report['commands'] = [row for row in report['commands'] if row['name'] != 'sanitized-host-services-build']
                elif mutation == 'wrong-run-log':
                    report['components'][0].update(run_log=report['components'][1]['run_log'], run_log_sha256=report['components'][1]['run_log_sha256'])
                else: next(row for row in report['components'] if row['name'] == 'platform')['process_launch']['status'] = 'BLOCKED'
                self.rejects('native', report, 'successful execution must be bound to the named component')

    def test_changed_execution_logs_are_rejected(self):
        rows = [('native', self.native['components'][0]['run_log']),
                ('sanitized', self.sanitized['suites'][0]['log']), ('clean', self.clean['logs'][0]['log'])]
        for kind, path in rows:
            with self.subTest(kind=kind):
                self.write(path, b'changed after qualification')
                self.rejects(kind, getattr(self, kind), 'a retained execution log changed')

    def test_stale_identity_or_unestablished_snapshot_is_rejected(self):
        for kind in ('native', 'sanitized', 'clean'):
            for field in ('source_fingerprint', 'test_fingerprint', 'build_identity_unchanged'):
                with self.subTest(kind=kind, field=field):
                    report = copy.deepcopy(getattr(self, kind))
                    report[field] = False if field.endswith('unchanged') else digest(b'stale')
                    self.rejects(kind, report, 'stale qualification identity was accepted')
        for field in ('snapshot_identity_unchanged', 'canonical_inputs_match_snapshot', 'artifact_identity_unchanged'):
            report = copy.deepcopy(self.sanitized); report[field] = False
            self.rejects('sanitized', report, field + ' is required independently of PASS')

    def test_instrumented_runtime_must_match_retained_runtime_and_commands(self):
        changed = copy.deepcopy(self.sanitized); changed['runtime_sha256'] = digest(b'other runtime')
        self.rejects('sanitized', changed, 'command VM differs from instrumented component VM')
        self.write('build/instrumented/blib/lib/libparrot.so.8.2.0', b'replaced runtime')
        self.rejects('native', self.native, 'instrumented runtime file changed after qualification')

    def test_blocked_leak_probe_cannot_be_mislabeled_as_leak_pass(self):
        changed = copy.deepcopy(self.native); changed['leak_sanitizer']['status'] = 'PASS'
        self.rejects('native', changed, 'two failed ptrace probes cannot establish a leak-check pass')
        changed = copy.deepcopy(self.native); changed['leak_sanitizer']['status'] = 'AVAILABLE'
        self.rejects('native', changed, 'availability alone is not completed instrumentation evidence')

    def test_missing_duplicate_or_failed_sanitized_suites_are_rejected(self):
        for mutation in ('missing', 'duplicate', 'blocked', 'nonzero'):
            with self.subTest(mutation=mutation):
                report = copy.deepcopy(self.sanitized)
                if mutation == 'missing': report['suites'].pop()
                elif mutation == 'duplicate': report['suites'].append(copy.deepcopy(report['suites'][0]))
                elif mutation == 'blocked': report['suites'][0]['status'] = 'BLOCKED'
                else: report['suites'][0]['exit'] = 1
                self.rejects('sanitized', report, 'instrumented suite execution is incomplete')

    def test_sanitized_snapshot_and_artifact_files_are_rechecked(self):
        snapshot = self.sanitized['snapshot_directory']
        self.write(snapshot + '/src/compiler.c', b'changed isolated compiler input')
        self.rejects('sanitized', self.sanitized, 'snapshot differs despite asserted equality flags')
        self.write(snapshot + '/src/compiler.c', (self.root / 'src/compiler.c').read_bytes())
        self.write(snapshot + '/bin/CMotive', b'changed isolated command artifact')
        self.rejects('sanitized', self.sanitized, 'instrumented command changed after its tests')

    def test_sanitized_build_and_artifact_manifest_cannot_be_implicit(self):
        for mutation in ('missing-build', 'failed-build', 'missing-artifact', 'null-digest'):
            with self.subTest(mutation=mutation):
                report = copy.deepcopy(self.sanitized)
                if mutation == 'missing-build': report['commands'] = [row for row in report['commands'] if row['name'] != 'link-CMotive']
                elif mutation == 'failed-build': report['commands'][0].update(exit=1, status='FAIL')
                elif mutation == 'missing-artifact': report['artifact_sha256'].pop('libexec/CMotive.exz')
                else: report['artifact_sha256']['bin/CMotive'] = None
                self.rejects('sanitized', report, 'required executed build and artifact identity are missing')

    def test_clean_build_requires_two_distinct_builds_commands_and_runtime_logs(self):
        for mutation in ('missing-build', 'same-directory', 'missing-bootstrap', 'no-logs', 'null-logs'):
            with self.subTest(mutation=mutation):
                report = copy.deepcopy(self.clean)
                if mutation == 'missing-build': report['builds'].pop()
                elif mutation == 'same-directory': report['builds'][1]['directory'] = report['builds'][0]['directory']
                elif mutation == 'missing-bootstrap': report['commands'] = [row for row in report['commands'] if row['name'] != 'second-bootstrap']
                elif mutation == 'no-logs': report['logs'] = []
                else: report['logs'] = None
                self.rejects('clean', report, 'two independent executed builds were not established')

    def test_clean_build_rechecks_source_native_outputs_and_loader_ownership(self):
        report = copy.deepcopy(self.clean)
        report['builds'][0]['loader_resolution'][0]['resolved_library'] = 'lib/libparrot.so.8.2.0'
        self.rejects('clean', report, 'a fresh command used the canonical runtime instead of its rebuilt runtime')
        directory = self.clean['builds'][0]['directory']
        self.write(directory + '/src/compiler.c', b'changed clean-build input')
        self.rejects('clean', self.clean, 'retained clean-build sources changed')
        self.write(directory + '/src/compiler.c', (self.root / 'src/compiler.c').read_bytes())
        self.write(directory + '/bin/CMotive', b'changed native build output')
        self.rejects('clean', self.clean, 'retained native build output changed')

    def test_clean_build_requires_every_archive_comparison(self):
        for mutation in ('missing', 'duplicate', 'wrong-digest', 'false-comparison'):
            with self.subTest(mutation=mutation):
                report = copy.deepcopy(self.clean)
                if mutation == 'missing': report['comparisons'].pop()
                elif mutation == 'duplicate': report['comparisons'].append(copy.deepcopy(report['comparisons'][0]))
                elif mutation == 'wrong-digest': report['comparisons'][0]['second_sha256'] = digest(b'other archive')
                else: report['comparisons'][0]['second_matches_canonical'] = False
                self.rejects('clean', report, 'byte-for-byte equality was not established for every shipped archive')

    def test_complete_fully_instrumented_race_receipt_is_accepted(self):
        self.assertEqual(self.errors('race', self.race), [])

    def test_race_receipt_rejects_stale_or_replaced_instrumented_runtime(self):
        for field in ('source_fingerprint', 'test_fingerprint', 'instrumented_runtime_sha256'):
            with self.subTest(field=field):
                changed = copy.deepcopy(self.race)
                changed[field] = digest(b'other execution identity')
                self.rejects('race', changed, 'race execution does not qualify a different build or VM')
        self.write('build/race-sdk/blib/lib/libparrot.so.8.2.0', b'replaced TSan VM')
        self.rejects('race', self.race, 'the recorded instrumented runtime file changed')

    def test_native_only_or_incomplete_vm_race_execution_cannot_claim_pass(self):
        for mutation in ('native-only', 'missing-component', 'missing-suite', 'duplicate-suite', 'detector-not-executed',
                         'no-tsan-symbols', 'recorded-race', 'race-in-component-log'):
            with self.subTest(mutation=mutation):
                changed = copy.deepcopy(self.race)
                if mutation == 'native-only':
                    changed.update(whole_vm_instrumented=False, completed_whole_vm_components=0,
                                   completed_interpreted_suites=0, suites=[])
                    changed['components'] = [row for row in changed['components'] if row['name'] == 'host-services']
                elif mutation == 'missing-component': changed['components'].pop()
                elif mutation == 'missing-suite': changed['suites'].pop()
                elif mutation == 'duplicate-suite': changed['suites'].append(copy.deepcopy(changed['suites'][0]))
                elif mutation == 'detector-not-executed': changed['detector_available'] = False
                elif mutation == 'no-tsan-symbols':
                    row = next(row for row in changed['commands'] if row['name'] == 'parrot-symbols')
                    row.update(self.log('race-missing-tsan-symbols', 'ordinary symbols only\n'))
                elif mutation == 'recorded-race':
                    changed['first_race'] = {'command': 'embedding', 'diagnostic': 'ThreadSanitizer: data race'}
                else:
                    row = next(row for row in changed['commands'] if row['name'] == 'embedding')
                    row.update(self.log('race-real-warning', 'WARNING: ThreadSanitizer: data race\n'))
                    component = next(row for row in changed['components'] if row['name'] == 'embedding')
                    component.update(run_log=row['log'], run_log_sha256=row['log_sha256'])
                self.rejects('race', changed, 'an overall PASS label cannot replace full VM and managed-task execution')

    def test_missing_or_label_only_other_host_receipts_cannot_qualify(self):
        # These are deliberately incomplete claims, not fabricated successful
        # native runs. The production verifier must refuse every one of them.
        import json
        for target in gate.NATIVE_TARGETS.values():
            self.write('evidence/native-' + target + '-installation.json',
                       json.dumps({'status': 'PASS', 'target': target}).encode())
        qualified, outstanding, evidence = gate.native_platform_results(
            self.source, self.tests, self.binaries)
        self.assertEqual(qualified, [])
        self.assertEqual(outstanding, list(gate.NATIVE_TARGETS))
        self.assertTrue(all(row['errors'] for row in evidence.values()))

    def test_other_host_gate_uses_exact_target_and_strict_verification(self):
        calls = []
        def verifier(report, root, source, tests, *, expected_target):
            calls.append((root, source, tests, expected_target))
            return [] if expected_target == 'Darwin-aarch64' else ['unqualified fixture']
        with patch.object(gate.platform_evidence, 'native_receipt_errors', side_effect=verifier):
            qualified, outstanding, evidence = gate.native_platform_results(
                self.source, self.tests, self.binaries)
        self.assertEqual(qualified, ['macOS-arm64'])
        self.assertEqual(evidence['macOS-arm64']['receipt'],
                         'evidence/native-Darwin-aarch64-installation.json')
        self.assertNotIn('macOS-arm64', outstanding)
        self.assertEqual(calls, [(self.root, self.source, self.tests, target)
                                 for target in gate.NATIVE_TARGETS.values()])

    def test_complete_linux_make_receipt_remains_a_supported_path(self):
        with patch.object(gate, 'native_receipt_errors', return_value=[]):
            qualified, outstanding, evidence = gate.native_platform_results(
                self.source, self.tests, self.binaries)
        self.assertEqual(qualified, ['Linux-x86_64'])
        self.assertNotIn('Linux-x86_64', outstanding)
        self.assertEqual(evidence['Linux-x86_64']['receipt'],
                         'evidence/native-Linux-x86_64.json')

    def test_source_identity_uses_posix_paths_and_stable_case_sensitive_order(self):
        upper, lower = self.root/'src/Z.c', self.root/'src/a.c'
        upper.write_bytes(b'upper')
        lower.write_bytes(b'lower')
        expected = digest(b'src/Z.c\0upper\0src/a.c\0lower\0')
        self.assertEqual(gate.fingerprint([lower, upper, lower]), expected)

    def test_fixture_cache_generation_does_not_change_test_identity(self):
        # Fill the gate's fixed inputs with synthetic bytes, never canonical evidence.
        fixed = ('stdlib/api-baseline.json', 'tools/qualify_linux.py', 'tools/release_gate.py',
                 'tools/package_release.py', 'tools/check_distribution.py', 'tools/build_examples.sh',
                 'tools/qualify_native.py', 'tools/test_host_services.sh', 'tools/qualify_native_components.py',
                 'tools/qualify_sanitized_commands.py', 'tools/check_clean_build.py', 'tools/qualify_race.py',
                 'tools/native_evidence.py', 'tools/qualification_preflight.py', 'tools/network_build.py',
                 'tools/qualify_network.py')
        for name in fixed:
            if not (self.root/name).is_file():
                self.write(name, ('synthetic input '+name+'\n').encode())
        preserved = {
            'python/snmp_loopback_values.py': b'VALUE = 1\n',
            'native/helper.c': b'int fixture_value = 1;\n',
            'language/example.CMOT': b'fixture source bytes\n',
            'wire/reply.bin': b'\x00\xff\r\n',
            'ordinary/__pycache__': b'a data file, not a cache directory',
            '__pycache__-notes/value.dat': b'ordinary directory data',
            'almost__pycache__/value.dat': b'ordinary directory data',
            'wire/capture.PYC': b'case-sensitive arbitrary data',
            'wire/capture.pyc.txt': b'ordinary text data',
        }
        for name, data in preserved.items():
            self.write('tests/fixtures/'+name, data)
        baseline = gate.test_fingerprint()
        source = self.root/'tests/fixtures/python/snmp_loopback_values.py'
        generated = Path(py_compile.compile(str(source), doraise=True))
        self.assertTrue(generated.is_file())
        self.assertEqual(gate.test_fingerprint(), baseline, 'an actual generated cache is not a test input')
        caches = [generated]
        for name in ('legacy.pyc', 'legacy.pyo', 'nested/__pycache__/extra.dat'):
            self.write('tests/fixtures/'+name, b'generated cache bytes')
            caches.append(self.root/'tests/fixtures'/name)
            self.assertEqual(gate.test_fingerprint(), baseline, name)
        for path in caches:
            with self.subTest(cache=path.relative_to(self.root).as_posix()):
                path.write_bytes(b'different generated cache bytes')
                self.assertEqual(gate.test_fingerprint(), baseline)
        for name, data in preserved.items():
            with self.subTest(preserved_fixture=name):
                path = self.root/'tests/fixtures'/name
                path.write_bytes(data+b'\x01')
                self.assertNotEqual(gate.test_fingerprint(), baseline, 'source and data changes must invalidate identity')
                path.write_bytes(data)
                self.assertEqual(gate.test_fingerprint(), baseline)
        for path in caches:
            path.unlink()
        self.assertEqual(gate.test_fingerprint(), baseline, 'cache removal is not a test change')


if __name__ == '__main__':
    unittest.main(verbosity=2)
