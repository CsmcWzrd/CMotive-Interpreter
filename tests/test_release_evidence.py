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
                  '3rd_party/build.py', '3rd_party/build_native.py', '3rd_party/relocate.py', '3rd_party/runtime-feature-probe.c', '3rd_party/sqlite-feature-test.c',
                  '3rd_party/backend_providers.py', '3rd_party/backend-profiles.json', '3rd_party/backend-feature-probe.c',
                  '3rd_party/curl_patch.py', '3rd_party/curl-patches.json', '3rd_party/curl-local.patch',
                  '3rd_party/source-verification/acquisition.json',
                  'tools/diagnose_sorting.py', 'tools/provider_imap_evidence.py']
        inputs += list(gate.BACKEND_SNAPSHOT_INPUTS) + list(gate.BINARY80_SNAPSHOT_INPUTS) + list(gate.windows_snapshot_inputs())
        self.fixture_test_source = b'import unittest\nclass Fixture(unittest.TestCase):\n    def test_case(self): pass\n'
        self.inputs = {name: self.write(name, self.fixture_test_source if name.startswith('tests/') and name.endswith('.py')
                                       else ('source ' + name + '\n').encode()) for name in inputs}
        self.inputs['3rd_party/lock.json'] = self.write('3rd_party/lock.json', b'{"libraries":[{"name":"synthetic-locked-sdk"}]}\n')
        self.inputs['vendor/parrot-runtime-patches.json'] = self.write('vendor/parrot-runtime-patches.json', b'{"base_archive":"parrot-source.zip","patches":[]}\n')
        self.binaries = {name: self.write(name, ('canonical artifact ' + name).encode()) for name in gate.BINARY_PATHS}
        self.write('examples/example.exz', b'example EXZ bytes')
        self.sdk_fixture = {name:self.write(name, ('pinned ' + name).encode()) for name in (
            '3rd_party/install/include/curl/curl.h', '3rd_party/install/lib/libcurl.so.4',
            '3rd_party/install/include/libxml2/libxml/parser.h', '3rd_party/install/lib/libxml2.so.16',
            '3rd_party/install/include/pcre2.h', '3rd_party/install/lib/libpcre2-8.so.0',
            '3rd_party/install/include/unicode/uvernum.h', '3rd_party/install/lib/libicuuc.so.79',
            '3rd_party/install/lib/libicudata.so.79')}
        self.peer_fixture = {name:self.write(name, b'independent peer') for name in ('3rd_party/test-tools/h2/__init__.py',)}
        self.detector_files = {}
        for soname in ('libasan.so.8', 'libubsan.so.1', 'libtsan.so.2'):
            relative = 'system-runtimes/' + soname
            self.write(relative, sanitizer_object_bytes(soname))
            self.detector_files[soname] = self.root / relative
        # These integrity units do not build a provider or ask the OS to load
        # synthetic bytes. Only those two external observation boundaries are
        # substituted; the gate still rechecks retained files and record links.
        self.provider_states = {}
        self.sdk_verification_calls = []
        self.network_helper = gate.platform_evidence._network_build_module()
        self.network_helper.verify_sdk = self.synthetic_sdk_verification
        canonical_states = {
            'curl_patch': {'status': 'READY', 'inputs': {'synthetic-canonical-curl': digest(b'canonical curl input')}},
            'backend_providers': {'status': 'READY', 'inputs': {'synthetic-canonical-backend': digest(b'canonical backend input')},
                                  'observed_features': {'fixture_only': True, 'data_version': '122.3'}}}
        self.provider_states[self.root.resolve()] = copy.deepcopy(canonical_states)
        for key,filename in (('curl_patch', 'curl-modification.json'), ('backend_providers', 'backend-providers.json')):
            path = '3rd_party/install/share/cmotive/' + filename
            self.sdk_fixture[path] = self.write(path, json.dumps(canonical_states[key], sort_keys=True).encode())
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

    @staticmethod
    def backend_output(name, checks):
        prefix = {'xml': 'xml', 'regex': 'regex native', 'unicode': 'Unicode native'}[name]
        return prefix + ': ' + str(checks) + ' checks passed\n'

    def synthetic_sdk_verification(self, root, prefix=None):
        root = Path(root).resolve()
        self.sdk_verification_calls.append(root)
        states = self.provider_states.get(root)
        if states is None or prefix is not None and Path(prefix) != root / '3rd_party/install':
            raise ValueError('synthetic SDK observation requested for another build')
        for key, filename in (('curl_patch', 'curl-modification.json'), ('backend_providers', 'backend-providers.json')):
            path = root / '3rd_party/install/share/cmotive' / filename
            if json.loads(path.read_text()) != states[key] or states[key].get('status') != 'READY':
                raise ValueError('synthetic provider state differs from its independent observation')
        return copy.deepcopy(states)

    def synthetic_loader_observation(self, root, programs, libraries=None, *, sanitizer_pins=None):
        """Independent, explicitly synthetic loader result; no ELF execution."""
        expected_root = (self.root / 'build/race').resolve()
        expected_programs = [expected_root / name for name in ('xml', 'regex', 'unicode')]
        expected_libraries = gate.platform_evidence.runtime_libraries(expected_root / 'project/3rd_party/install/lib')
        if Path(root).resolve() != expected_root or list(programs) != expected_programs or list(libraries or []) != expected_libraries:
            raise ValueError('synthetic loader was asked to inspect another retained closure')
        expected_pins = self.detector_pins('libtsan.so.2')
        if sanitizer_pins != expected_pins:
            raise ValueError('synthetic loader detector pin differs')
        return {'format': 1, 'synthetic_fixture': True,
                'program_sha256': {path.relative_to(expected_root).as_posix(): gate.sha(path) for path in expected_programs},
                'private_library_sha256': {path.relative_to(expected_root).as_posix(): gate.sha(path) for path in expected_libraries},
                'sanitizer_runtime_sha256': dict(expected_pins)}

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
                text = self.backend_output(name, 17) if name in ('xml', 'regex', 'unicode') else 'observed synthetic execution result\n'
                run = self.command(label, prefix='native', text=text)
                if name in ('xml', 'regex', 'unicode'):
                    # A completed marker must belong to the retained component
                    # executable, including in this explicitly synthetic fixture.
                    run['command'] = [str(self.root / work / mode / name)]
                row = {'mode': mode, 'name': name, 'status': 'PASS',
                       'whole_vm_instrumented': mode == 'sanitized' and name in gate.VM_COMPONENTS,
                       'run_log': run['log'], 'run_log_sha256': run['log_sha256'], 'output': 'checks passed\n'}
                if name in ('xml', 'regex', 'unicode'):
                    row['checks'] = 17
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
            owner_root = str((self.root / directory / '3rd_party').resolve())
            owner = {'format':1,'claim':'FRESH_SOURCE_BUILD_CLAIMED','pid':1,
                     'started_unix':1,'private_source_root':owner_root}
            owner_hash = self.write(directory + '/3rd_party/provenance/source-build-owner.json', json.dumps(owner).encode())
            external = {'mode':'source-build', 'status':'PASS', 'fresh_source_build_commands_executed':True, 'exit_status':0,
                        'private_source_root':owner_root,'fresh_owner':{'path':'provenance/source-build-owner.json','sha256':owner_hash},
                        'libraries':[{'name':'synthetic-locked-sdk'}],
                        'recipe_sha256':self.inputs['3rd_party/build_native.py'], 'lock_sha256':self.inputs['3rd_party/lock.json']}
            curl_state = {'status': 'READY', 'inputs': {'synthetic-curl-source': digest(b'current curl input')}}
            backend_state = {'status': 'READY', 'inputs': {'synthetic-backend-source': digest(b'current backend input')},
                             'observed_features': {'fixture_only': True, 'data_version': '123.4'}}
            self.provider_states[(self.root / directory).resolve()] = {
                'curl_patch': copy.deepcopy(curl_state), 'backend_providers': copy.deepcopy(backend_state)}
            state_paths = {}
            for field, filename, value in (
                    ('curl', 'curl-modification.json', curl_state),
                    ('backend', 'backend-providers.json', backend_state)):
                name = '3rd_party/install/share/cmotive/' + filename
                state_paths[name] = self.write(directory + '/' + name, json.dumps(value, sort_keys=True).encode())
            external.update(curl_modification_state_sha256=state_paths['3rd_party/install/share/cmotive/curl-modification.json'],
                            curl_modification_inputs=copy.deepcopy(curl_state['inputs']),
                            backend_provider_state_sha256=state_paths['3rd_party/install/share/cmotive/backend-providers.json'],
                            backend_provider_inputs=copy.deepcopy(backend_state['inputs']),
                            backend_observed_features=copy.deepcopy(backend_state['observed_features']))
            build['third_party_source_build'] = external_path
            build['third_party_source_build_sha256'] = self.write(external_path, json.dumps(external).encode())
            dependency_names = ['curl.so.4','sqlite3.so.0','ssh.so.4','netsnmp.so.40','ssl.so.3','crypto.so.3','z.so.1','nghttp2.so.14','nghttp3.so.9','ngtcp2.so.16','ngtcp2_crypto_ossl.so.0',
                                'xml2.so.16','pcre2-8.so.0','icuuc.so.79','icudata.so.79']
            dependency_paths = ['3rd_party/install/lib/lib' + name for name in dependency_names]
            sdk_paths = dependency_paths + ['3rd_party/install/include/curl/curl.h', '3rd_party/install/include/sqlite3.h',
                '3rd_party/install/include/libxml2/libxml/parser.h', '3rd_party/install/include/pcre2.h',
                '3rd_party/install/include/unicode/uvernum.h', '3rd_party/install/bin/cmotive-backend-probe',
                '3rd_party/install/share/cmotive/nonrequired-build-note.txt']
            build['third_party_sdk_sha256'] = {**state_paths,
                **{name:self.write(directory + '/' + name, (label + ' ' + name).encode()) for name in sdk_paths}}
            private_loaded = {directory + '/' + name:build['third_party_sdk_sha256'][name] for name in dependency_paths}
            private_sonames = {'lib' + soname:directory + '/' + path for soname,path in zip(dependency_names, dependency_paths)}
            for stage in ('bootstrap', 'verify-patches', 'examples', 'version-CMotive', 'version-CMotiveBCC'):
                report['commands'].append(self.command(label + '-' + stage, prefix='clean', cwd=directory))
            for name in ('bin/CMotive', 'bin/CMotiveBCC', 'bin/build-tool-images', 'vendor/parrot-master/parrot'):
                resolved = sdk_library if name.startswith('vendor/') else library
                logtext = 'libparrot.so.8.2.0 => ' + str(self.root / resolved) + ' (0x12345678)\n'
                if name.startswith('bin/'):
                    logtext += ''.join(soname + ' => ' + str(self.root / path) + ' (0x12345678)\n'
                                       for soname,path in sorted(private_sonames.items()))
                command = self.command(label + '-loader-' + Path(name).name, text=logtext, prefix='clean', cwd=directory)
                report['commands'].append(command)
                build['loader_resolution'].append({'binary': name, 'resolved_library': resolved,
                    'runtime_sha256': native['lib/libparrot.so.8.2.0'], 'own_rebuilt_runtime': True,
                    'private_network_sha256': private_loaded if name.startswith('bin/') else {},
                    'private_network_sonames': private_sonames if name.startswith('bin/') else {},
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
                      completed_native_components=4, completed_whole_vm_components=7,
                      completed_interpreted_suites=19, work_directory=work,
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
        for name in ('host-services', 'xml', 'regex', 'unicode', 'embedding', 'embedding-lifetime', 'lifetime-paths', 'extended-bridge', 'format-bridge', 'callback', 'alarm'):
            build = self.command(name + '-build', prefix='race', cwd=snapshot)
            if name in ('xml', 'regex', 'unicode'):
                build['command'] = ['synthetic-cc', '-fsanitize=thread', 'tests/test_' + name + '.c',
                                    'src/host_services.c', 'src/platform.c', '-o', str(self.root / work / name)]
            report['commands'].append(build)
            text = self.backend_output(name, 17) if name in ('xml', 'regex', 'unicode') else 'PASS: completed native checks\n'
            run = self.command(name, text=text, prefix='race', cwd=snapshot)
            if name in ('xml', 'regex', 'unicode'):
                run['command'] = [str(self.root / work / name)]
            report['commands'].append(run)
            component = {'name': name, 'status': 'PASS', 'whole_vm_instrumented': name not in ('host-services', 'xml', 'regex', 'unicode'),
                'binary_sha256': self.write(work + '/' + name, ('TSan binary ' + name).encode()),
                'run_log': run['log'], 'run_log_sha256': run['log_sha256']}
            if name in ('xml', 'regex', 'unicode'):
                component.update(checks=17, external_provider_instrumented=False)
            if name == 'unicode':
                first = self.command('unicode-concurrent-first', prefix='race', cwd=snapshot,
                    text='Unicode group concurrent_first_use: 23 checks passed\nUnicode native: 23 checks passed\n')
                first['command'] = [str(self.root / work / 'unicode'), 'concurrent-first']
                report['commands'].append(first)
                component['concurrent_first_use'] = {'command': first['name'], 'checks': 23,
                    'log': first['log'], 'log_sha256': first['log_sha256']}
            report['components'].append(component)
        for name in ('test_tool_images', 'test_sys_stdlib', 'test_sys_stl', 'test_sys_compatibility', 'test_sys_extended', 'test_class_value_arrays', 'test_array_value_models', 'test_formatted_output', 'test_format_library', 'test_web_backend', 'test_backend_services', 'test_network_transfer', 'test_ssh_snmp', 'test_tls_quic', 'test_database', 'test_noncopyable', 'test_xml', 'test_regex', 'test_unicode'):
            run = self.command(name, prefix='race', cwd=snapshot)
            report['commands'].append(run)
            report['suites'].append(dict(run))
        audit = self.synthetic_loader_observation(self.root / work,
            [self.root / work / name for name in ('xml', 'regex', 'unicode')],
            gate.platform_evidence.runtime_libraries(self.root / snapshot / '3rd_party/install/lib'),
            sanitizer_pins=report['sanitizer_runtime_sha256'])
        audit_path = work + '/native-backend-loader-audit.json'
        report['native_backend_loader_audit'] = {
            'path': audit_path, 'sha256': self.write(audit_path, json.dumps(audit, sort_keys=True).encode())}
        return report

    def network_receipt(self):
        report = self.common()
        for flag in ('source_identity_unchanged', 'test_identity_unchanged', 'binary_identity_unchanged', 'sdk_identity_unchanged', 'peer_identity_unchanged'):
            report[flag] = True
        report['network_sdk_sha256'] = dict(self.sdk_fixture)
        report['peer_tool_sha256'] = {name: self.write(name, b'independent peer') for name in ('3rd_party/test-tools/h2/__init__.py',)}
        report['suites'] = []
        for name in ('test_web_backend', 'test_backend_services', 'test_network_transfer', 'test_ssh_snmp', 'test_tls_quic', 'test_database', 'test_noncopyable', 'test_xml', 'test_regex', 'test_unicode'):
            row = self.command(name, text='Ran 1 test in 0.1s\n\nOK\n', prefix='network')
            self.write('tests/'+name+'.py', self.fixture_test_source)
            row['command'] = ['python3','-B','tests/'+name+'.py']
            row.update(test_methods=1, skipped_methods=0)
            report['suites'].append(row)
        report.update(test_methods=10, skipped_methods=0, passed_methods=10,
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

    def test_network_preserves_independent_provider_validation_failure(self):
        self.provider_imap_errors = ['IMAP provider evidence: missing retained provider proof']
        errors = self.errors('network', self.network)
        self.assertEqual(errors, self.provider_imap_errors)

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
        report.update(test_methods=11, skipped_methods=1, passed_methods=10)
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
        report.update(test_methods=10, skipped_methods=1, passed_methods=9)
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
        with patch.object(gate.platform_evidence, '_network_build_module', return_value=self.network_helper):
            if kind == 'network':
                # Provider transcripts and source-built DSOs are tested by the
                # standalone validator's adversarial suite. These synthetic
                # receipt tests substitute only that observation boundary.
                with patch.object(gate.provider_imap_evidence, 'receipt_errors',
                                  return_value=getattr(self, 'provider_imap_errors', [])) as observed:
                    result = gate.network_receipt_errors(report, self.source, self.tests, self.binaries)
                    observed.assert_called_once_with(self.root, report.get('provider_imap'))
                    return result
            if kind == 'native':
                return gate.native_component_errors(report, self.source, self.tests, self.binaries)
            if kind == 'sanitized':
                return gate.sanitized_command_errors(report, self.source, self.tests, self.binaries, self.native)
            if kind == 'race':
                with patch.object(gate.platform_evidence, 'audit_linux_runtime', side_effect=self.synthetic_loader_observation) as observed:
                    result = gate.race_receipt_errors(report, self.source, self.tests, self.binaries)
                    self.last_loader_audit_calls = list(observed.call_args_list)
                    return result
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

    def test_required_native_targets_cover_explicit_32_and_64_bit_builds(self):
        expected = {
            "Linux-x86": "Linux-x86", "Linux-x86_64": "Linux-x86_64",
            "Linux-arm32": "Linux-arm", "Linux-arm64": "Linux-aarch64",
            "Windows-x86": "Windows-x86", "Windows-x86_64": "Windows-x86_64",
            "Windows-arm32": "Windows-arm", "Windows-arm64": "Windows-aarch64",
            "macOS-x86_64": "Darwin-x86_64", "macOS-arm64": "Darwin-aarch64",
        }
        self.assertEqual(gate.NATIVE_TARGETS, expected)
        new_targets = {"Linux-x86", "Windows-x86", "Windows-arm"}
        with patch.object(gate.platform_evidence, "native_receipt_errors",
                          side_effect=lambda *args, expected_target: ["absent"] if expected_target in new_targets else []):
            qualified, outstanding, evidence = gate.native_platform_results(
                self.source, self.tests, self.binaries)
        self.assertEqual(set(outstanding), {"Linux-x86", "Windows-x86", "Windows-arm32"})
        self.assertEqual(len(qualified), 7)
        self.assertTrue(all(evidence[name]["errors"] for name in outstanding))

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

    def test_phase_two_nested_inputs_change_their_corresponding_identity(self):
        fixed = ('CMakeLists.txt', 'CMakePresets.json', 'tools/build_native.ps1',
                 'tools/windows_sdk_bootstrap.py',
                 'stdlib/api-baseline.json', 'tools/qualify_linux.py',
                 'tools/package_release.py', 'tools/check_distribution.py',
                 'tools/qualify_native.py', 'tools/test_host_services.sh',
                 'tools/qualify_native_components.py', 'tools/native_evidence.py',
                 'tools/qualification_preflight.py')
        for name in fixed:
            if not (self.root/name).is_file():
                self.write(name, ('synthetic input ' + name).encode())
        for name, function in (
                ('apache/mod_cmotive.c', gate.source_fingerprint),
                ('apache/build_server.py', gate.source_fingerprint),
                ('3rd_party/apache/downloads/httpd-pinned.tar.bz2', gate.source_fingerprint),
                ('tests/provider_imap/tests/imap_capability_probe.c', gate.test_fingerprint),
                ('tools/prepare_windows_sdk.py', gate.source_fingerprint),
                ('tools/windows_sdk_bootstrap.py', gate.source_fingerprint),
                ('tools/build_cmake.py', gate.source_fingerprint),
                ('build-windows.bat', gate.source_fingerprint),
                ('build-unix.bash', gate.source_fingerprint),
                ('CMotive-Interpreter.sln', gate.source_fingerprint)):
            with self.subTest(input=name):
                self.write(name, b'original retained input')
                before = function()
                self.write(name, b'changed retained input')
                self.assertNotEqual(function(), before)
        before = gate.test_fingerprint()
        self.write('tests/provider_imap/tests/__pycache__/fixture.pyc', b'generated cache')
        self.assertEqual(gate.test_fingerprint(), before)


    def test_each_new_backend_suite_is_required_once_in_every_pipeline(self):
        for kind in ('network', 'sanitized', 'race'):
            original = getattr(self, kind)
            self.assertEqual(self.errors(kind, original), [])
            for name in ('test_xml', 'test_regex', 'test_unicode'):
                for mutation in ('missing', 'duplicate'):
                    with self.subTest(kind=kind, suite=name, mutation=mutation):
                        report = copy.deepcopy(original)
                        row = next(row for row in report['suites'] if row['name'] == name)
                        if mutation == 'missing':
                            report['suites'].remove(row)
                        else:
                            report['suites'].append(copy.deepcopy(row))
                        self.rejects(kind, report, 'each backend suite must have its own complete execution record')

    def test_backend_snapshot_requires_adapters_interfaces_tests_and_provider_records(self):
        names = (*gate.BACKEND_SNAPSHOT_INPUTS, '3rd_party/curl-local.patch',
                 '3rd_party/source-verification/acquisition.json')
        for kind in ('sanitized', 'race'):
            original = getattr(self, kind)
            self.assertEqual(self.errors(kind, original), [])
            for name in names:
                with self.subTest(kind=kind, missing=name):
                    report = copy.deepcopy(original)
                    report['snapshot_input_sha256'].pop(name)
                    self.rejects(kind, report, 'source and provider records may not disappear from the execution closure')
            for name in ('3rd_party/curl-local.patch', '3rd_party/source-verification/acquisition.json'):
                path = self.root / original['snapshot_directory'] / name
                saved = path.read_bytes()
                try:
                    path.write_bytes(saved + b'changed after capture\n')
                    self.rejects(kind, original, 'retained provider records must still match the captured input')
                finally:
                    path.write_bytes(saved)
        # A rehashed SDK inventory still cannot turn an unfinished provider
        # state into the independent READY observation required by the gate.
        relative = '3rd_party/install/share/cmotive/backend-providers.json'
        for kind in ('network', 'sanitized', 'race'):
            with self.subTest(kind=kind, provider_state='unready'):
                report = copy.deepcopy(getattr(self, kind))
                path = self.root / relative
                paths = [path]
                if kind != 'network':
                    paths.append(self.root / report['snapshot_directory'] / relative)
                saved = {item:item.read_bytes() for item in paths}
                try:
                    value = json.loads(saved[path]); value['status'] = 'BUILD_INCOMPLETE'
                    changed = json.dumps(value).encode()
                    for item in paths: item.write_bytes(changed)
                    report['network_sdk_sha256'][relative] = digest(changed)
                    if kind != 'network': report['snapshot_input_sha256'][relative] = digest(changed)
                    errors = self.errors(kind, report)
                    self.assertTrue(any('source-build identity is invalid' in error for error in errors), errors)
                finally:
                    for item,data in saved.items(): item.write_bytes(data)

    def test_windows_snapshot_inputs_are_required_and_bound(self):
        for kind in ('sanitized', 'race'):
            original = getattr(self, kind)
            self.assertEqual(self.errors(kind, original), [])
            for name in gate.windows_snapshot_inputs():
                with self.subTest(kind=kind, missing=name):
                    report = copy.deepcopy(original)
                    report['snapshot_input_sha256'].pop(name)
                    self.rejects(kind, report, 'Windows build inputs may not disappear from the execution closure')
                with self.subTest(kind=kind, changed=name):
                    path = self.root / original['snapshot_directory'] / name
                    saved = path.read_bytes()
                    try:
                        path.write_bytes(saved + b'changed after capture\n')
                        self.rejects(kind, original, 'retained Windows build inputs must match captured bytes')
                    finally:
                        path.write_bytes(saved)

    def test_each_backend_native_component_is_required_once_in_each_mode(self):
        for kind in ('native', 'race'):
            original = getattr(self, kind)
            self.assertEqual(self.errors(kind, original), [])
            modes = ('ordinary', 'sanitized') if kind == 'native' else (None,)
            for mode in modes:
                for name in ('xml', 'regex', 'unicode'):
                    for mutation in ('missing', 'duplicate'):
                        with self.subTest(kind=kind, mode=mode, component=name, mutation=mutation):
                            report = copy.deepcopy(original)
                            row = next(row for row in report['components'] if row['name'] == name and row.get('mode') == mode)
                            if mutation == 'missing':
                                report['components'].remove(row)
                            else:
                                report['components'].append(copy.deepcopy(row))
                            self.rejects(kind, report, 'a backend native contract cannot be replaced by another component')

    def test_backend_native_counts_require_the_exact_finished_marker(self):
        for kind in ('native', 'race'):
            original = getattr(self, kind)
            self.assertEqual(self.errors(kind, original), [])
            modes = ('ordinary', 'sanitized') if kind == 'native' else (None,)
            for mode in modes:
                for name in ('xml', 'regex', 'unicode'):
                    mutations = {'missing-marker': 'provider available\n',
                                 'zero-checks': self.backend_output(name, 0),
                                 'unfinished': self.backend_output(name, 17).rstrip('\n'),
                                 'output-after-marker': self.backend_output(name, 17) + 'unfinished work\n',
                                 'wrong-provider': self.backend_output('regex' if name == 'xml' else 'xml', 17),
                                 'different-count': self.backend_output(name, 18)}
                    for defect, text in mutations.items():
                        with self.subTest(kind=kind, mode=mode, component=name, defect=defect):
                            report = copy.deepcopy(original)
                            component = next(row for row in report['components'] if row['name'] == name and row.get('mode') == mode)
                            command_name = name if mode is None else mode + '-' + name
                            command = next(row for row in report['commands'] if row['name'] == command_name)
                            changed = self.log('backend-marker-' + kind + '-' + str(mode) + '-' + name + '-' + defect, text)
                            command.update(changed)
                            component.update(run_log=changed['log'], run_log_sha256=changed['log_sha256'])
                            errors = self.errors(kind, report)
                            self.assertTrue(any('backend' in error and ('assertion' in error or 'assertions' in error) for error in errors), errors)
                    for count in (None, True, '17', 0, 18):
                        with self.subTest(kind=kind, mode=mode, component=name, recorded_count=count):
                            report = copy.deepcopy(original)
                            component = next(row for row in report['components'] if row['name'] == name and row.get('mode') == mode)
                            component['checks'] = count
                            self.rejects(kind, report, 'assertion totals must be positive integers matching completed output')
                    if kind == 'native':
                        for argv in (['synthetic-runner', mode + '-' + name],
                                     [str(self.root / original['work_directory'] / mode / 'other-component')]):
                            with self.subTest(mode=mode, component=name, wrong_command=argv):
                                report = copy.deepcopy(original)
                                command = next(row for row in report['commands'] if row['name'] == mode + '-' + name)
                                command['command'] = argv
                                self.rejects(kind, report, 'a finished marker cannot qualify a different executable')

    def test_backend_race_builds_require_tsan_and_one_included_adapter_harness(self):
        self.assertEqual(self.errors('race', self.race), [])
        for name in ('xml', 'regex', 'unicode'):
            for defect in ('no-tsan', 'missing-harness', 'duplicate-harness', 'separately-compiled-adapter',
                           'claimed-provider-instrumentation', 'claimed-vm-instrumentation', 'other-executable'):
                with self.subTest(component=name, defect=defect):
                    report = copy.deepcopy(self.race)
                    command = next(row for row in report['commands'] if row['name'] == name + '-build')
                    component = next(row for row in report['components'] if row['name'] == name)
                    harness = 'tests/test_' + name + '.c'
                    if defect == 'no-tsan': command['command'].remove('-fsanitize=thread')
                    elif defect == 'missing-harness': command['command'].remove(harness)
                    elif defect == 'duplicate-harness': command['command'].append(harness)
                    elif defect == 'separately-compiled-adapter': command['command'].append('src/host_' + name + '.c')
                    elif defect == 'claimed-provider-instrumentation': component['external_provider_instrumented'] = True
                    elif defect == 'claimed-vm-instrumentation': component['whole_vm_instrumented'] = True
                    else:
                        self.write('build/other/' + name, b'another synthetic executable')
                        executed = next(row for row in report['commands'] if row['name'] == name)
                        executed['command'] = [str(self.root / 'build/other' / name)]
                    errors = self.errors('race', report)
                    self.assertTrue(any('first-party TSan profile differs' in error for error in errors), errors)

    def test_unicode_first_use_requires_the_exact_fresh_process_command_and_result(self):
        self.assertEqual(self.errors('race', self.race), [])
        for defect in ('missing-result', 'missing-command', 'wrong-mode', 'extra-argument', 'same-basename-other-binary',
                       'different-count', 'mismatched-lines', 'duplicate-execution', 'extra-output'):
            with self.subTest(defect=defect):
                report = copy.deepcopy(self.race)
                component = next(row for row in report['components'] if row['name'] == 'unicode')
                command = next(row for row in report['commands'] if row['name'] == 'unicode-concurrent-first')
                first = component['concurrent_first_use']
                if defect == 'missing-result': component.pop('concurrent_first_use')
                elif defect == 'missing-command': report['commands'].remove(command)
                elif defect == 'wrong-mode': command['command'][1] = 'ambient-default'
                elif defect == 'extra-argument': command['command'].append('concurrent-first')
                elif defect == 'same-basename-other-binary':
                    self.write('build/other/unicode', b'another synthetic executable')
                    command['command'][0] = str(self.root / 'build/other/unicode')
                elif defect == 'different-count': first['checks'] = 24
                else:
                    text = 'Unicode group concurrent_first_use: 23 checks passed\nUnicode native: 23 checks passed\n'
                    if defect == 'mismatched-lines': text = text.replace('native: 23', 'native: 24')
                    elif defect == 'duplicate-execution': text += text
                    else: text += 'late output\n'
                    changed = self.log('unicode-first-' + defect, text)
                    command.update(changed)
                    first.update(changed)
                errors = self.errors('race', report)
                self.assertTrue(any('Unicode simultaneous initialization is incomplete' in error for error in errors), errors)

    def test_race_backend_audit_is_retained_and_rechecked_against_exact_inputs(self):
        self.assertEqual(self.errors('race', self.race), [])
        self.assertEqual(len(self.last_loader_audit_calls), 1)
        call = self.last_loader_audit_calls[0]
        work = self.root / self.race['work_directory']
        self.assertEqual(call.args[0], work)
        self.assertEqual(call.args[1], [work / name for name in ('xml', 'regex', 'unicode')])
        self.assertEqual(call.kwargs['sanitizer_pins'], self.race['sanitizer_runtime_sha256'])
        for defect in ('missing', 'wrong-digest', 'changed-observation', 'changed-loader-input'):
            with self.subTest(defect=defect):
                report = copy.deepcopy(self.race)
                if defect == 'missing': report.pop('native_backend_loader_audit')
                elif defect == 'wrong-digest': report['native_backend_loader_audit']['sha256'] = '0' * 64
                elif defect == 'changed-observation':
                    original = report['native_backend_loader_audit']
                    value = json.loads((self.root / original['path']).read_text())
                    value['program_sha256']['xml'] = '0' * 64
                    path = 'evidence/replaced-backend-loader-audit.json'
                    report['native_backend_loader_audit'] = {'path': path, 'sha256': self.write(path, json.dumps(value).encode())}
                else:
                    path = self.root / self.race['snapshot_directory'] / '3rd_party/install/lib/libcurl.so.4'
                    saved = path.read_bytes()
                    try:
                        path.write_bytes(saved + b'changed private provider')
                        errors = self.errors('race', report)
                    finally:
                        path.write_bytes(saved)
                    self.assertTrue(any('native backend loader observation differs' in error for error in errors), errors)
                    continue
                errors = self.errors('race', report)
                self.assertTrue(any('native backend loader' in error for error in errors), errors)

    def test_clean_build_requires_complete_sdk_inventory_beyond_required_headers(self):
        self.assertEqual(self.errors('clean', self.clean), [])
        for defect in ('omitted-nonrequired-file', 'unrecorded-file'):
            with self.subTest(defect=defect):
                report = copy.deepcopy(self.clean)
                build = report['builds'][0]
                extra = None
                if defect == 'omitted-nonrequired-file':
                    build['third_party_sdk_sha256'].pop('3rd_party/install/share/cmotive/nonrequired-build-note.txt')
                else:
                    extra = self.root / build['directory'] / '3rd_party/install/share/cmotive/unrecorded.txt'
                    extra.write_text('unrecorded retained input\n')
                try:
                    errors = self.errors('clean', report)
                    self.assertTrue(any('complete rebuilt private SDK inventory differs' in error for error in errors), errors)
                finally:
                    if extra is not None: extra.unlink()

    def test_clean_build_requires_distinct_retained_provider_ownership(self):
        self.assertEqual(self.errors('clean', self.clean), [])
        report=copy.deepcopy(self.clean)
        a,b=report['builds']
        a_owner=self.root/a['directory']/'3rd_party/provenance/source-build-owner.json'
        b_owner=self.root/b['directory']/'3rd_party/provenance/source-build-owner.json'
        b_receipt=self.root/b['third_party_source_build']
        saved_owner,saved_receipt=b_owner.read_bytes(),b_receipt.read_bytes()
        try:
            b_owner.write_bytes(a_owner.read_bytes())
            r=json.loads(saved_receipt)
            a_record=json.loads((self.root/a['third_party_source_build']).read_bytes())
            r['fresh_owner']=a_record['fresh_owner']
            r['private_source_root']=a_record['private_source_root']
            b['third_party_source_build_sha256']=self.write(b['third_party_source_build'],json.dumps(r).encode())
            errors=self.errors('clean',report)
            self.assertTrue(any('owner reused across clean builds' in e for e in errors),errors)
        finally:
            b_owner.write_bytes(saved_owner)
            b_receipt.write_bytes(saved_receipt)
        b_owner.write_bytes(b'tampered')
        try:
            errors=self.errors('clean',self.clean)
            self.assertTrue(any('malformed third-party build receipt' in e for e in errors),errors)
        finally:
            b_owner.write_bytes(saved_owner)

    def test_clean_build_rejects_rehashed_malformed_owner_receipt(self):
        self.assertEqual(self.errors('clean', self.clean), [])
        b=self.clean['builds'][0]
        receipt_file=self.root/b['third_party_source_build']
        owner_file=self.root/b['directory']/'3rd_party/provenance/source-build-owner.json'
        saved_owner,saved_receipt=owner_file.read_bytes(),receipt_file.read_bytes()
        original=json.loads(saved_owner)
        cases=[[], None, 3, 'owner', {**original,'format':True},
               {**original,'started_unix':True}, {**original,'started_unix':float('nan')},
               {**original,'started_unix':float('inf')}, {**original,'started_unix':-1},
               {**original,'private_source_root':original['private_source_root']+'/../3rd_party'},
               {**original,'private_source_root':original['private_source_root']+'/'}]
        try:
            for bad in cases:
                with self.subTest(owner=bad):
                    report=copy.deepcopy(self.clean)
                    owner_file.write_text(json.dumps(bad))
                    receipt=json.loads(saved_receipt)
                    receipt['fresh_owner']['sha256']=digest(owner_file.read_bytes())
                    if isinstance(bad,dict):
                        receipt['private_source_root']=bad['private_source_root']
                    report['builds'][0]['third_party_source_build_sha256']=self.write(
                        b['third_party_source_build'],json.dumps(receipt).encode())
                    errors=self.errors('clean',report)
                    self.assertTrue(any('malformed third-party build receipt' in e for e in errors),errors)
            for bad in ([],None,'receipt'):
                with self.subTest(receipt=bad):
                    report=copy.deepcopy(self.clean)
                    report['builds'][0]['third_party_source_build_sha256']=self.write(
                        b['third_party_source_build'],json.dumps(bad).encode())
                    errors=self.errors('clean',report)
                    self.assertTrue(any('malformed third-party build receipt' in e for e in errors),errors)
        finally:
            receipt_file.write_bytes(saved_receipt);owner_file.write_bytes(saved_owner)

    def test_clean_build_rejects_same_origin_with_different_owner_digest(self):
        self.assertEqual(self.errors('clean',self.clean),[])
        report=copy.deepcopy(self.clean)
        a,b=report['builds']
        a_owner=self.root/a['directory']/'3rd_party/provenance/source-build-owner.json'
        b_owner=self.root/b['directory']/'3rd_party/provenance/source-build-owner.json'
        b_receipt=self.root/b['third_party_source_build']
        saved_owner,saved_receipt=b_owner.read_bytes(),b_receipt.read_bytes()
        try:
            owner=json.loads(a_owner.read_bytes())
            owner['pid']+=1
            owner['started_unix']+=1
            owner_hash=self.write(b['directory']+'/3rd_party/provenance/source-build-owner.json',
                                  json.dumps(owner).encode())
            self.assertNotEqual(owner_hash,digest(a_owner.read_bytes()))
            r=json.loads(saved_receipt)
            r['fresh_owner']['sha256']=owner_hash
            r['private_source_root']=owner['private_source_root']
            b['third_party_source_build_sha256']=self.write(b['third_party_source_build'],json.dumps(r).encode())
            errors=self.errors('clean',report)
            self.assertTrue(any('source root reused across clean builds' in e for e in errors),errors)
        finally:
            b_owner.write_bytes(saved_owner);b_receipt.write_bytes(saved_receipt)

    def test_clean_build_binds_completed_provider_states_inputs_and_observations(self):
        self.assertEqual(self.errors('clean', self.clean), [])
        self.assertEqual(self.sdk_verification_calls[-2:], [
            (self.root / build['directory']).resolve() for build in self.clean['builds']])
        mutations = {'curl_modification_state_sha256': '0' * 64, 'curl_modification_inputs': {},
                     'backend_provider_state_sha256': '0' * 64, 'backend_provider_inputs': {},
                     'backend_observed_features': {'fixture_only': True, 'data_version': '124.5'}}
        for field,value in mutations.items():
            with self.subTest(field=field):
                report = copy.deepcopy(self.clean)
                build = report['builds'][0]
                path = self.root / build['third_party_source_build']
                saved = path.read_bytes()
                try:
                    record = json.loads(saved)
                    record[field] = value
                    build['third_party_source_build_sha256'] = self.write(build['third_party_source_build'], json.dumps(record).encode())
                    errors = self.errors('clean', report)
                    self.assertTrue(any('provider source-build/probe/artifact binding differs' in error for error in errors), errors)
                finally:
                    path.write_bytes(saved)

    def test_clean_build_rejects_unready_provider_state_even_after_receipt_rehash(self):
        self.assertEqual(self.errors('clean', self.clean), [])
        report = copy.deepcopy(self.clean)
        build = report['builds'][0]
        relative = '3rd_party/install/share/cmotive/backend-providers.json'
        path = self.root / build['directory'] / relative
        external_path = self.root / build['third_party_source_build']
        saved_state, saved_external = path.read_bytes(), external_path.read_bytes()
        try:
            state = json.loads(saved_state)
            state['status'] = 'BUILD_INCOMPLETE'
            state_hash = self.write(build['directory'] + '/' + relative, json.dumps(state).encode())
            build['third_party_sdk_sha256'][relative] = state_hash
            external = json.loads(saved_external)
            external['backend_provider_state_sha256'] = state_hash
            build['third_party_source_build_sha256'] = self.write(build['third_party_source_build'], json.dumps(external).encode())
            errors = self.errors('clean', report)
            self.assertTrue(any('malformed third-party build receipt' in error for error in errors), errors)
        finally:
            path.write_bytes(saved_state)
            external_path.write_bytes(saved_external)

    def test_clean_loader_requires_all_backend_families_and_raw_private_mapping(self):
        self.assertEqual(self.errors('clean', self.clean), [])
        for soname in ('libxml2.so.16', 'libpcre2-8.so.0', 'libicuuc.so.79', 'libicudata.so.79'):
            for defect in ('missing-family', 'raw-log-omission', 'outside-sdk'):
                with self.subTest(soname=soname, defect=defect):
                    report = copy.deepcopy(self.clean)
                    build = report['builds'][0]
                    row = next(row for row in build['loader_resolution'] if row['binary'] == 'bin/CMotive')
                    command = next(item for item in report['commands'] if item['name'] == 'first-loader-CMotive')
                    if defect == 'missing-family':
                        path = row['private_network_sonames'].pop(soname)
                        row['private_network_sha256'].pop(path)
                    elif defect == 'outside-sdk':
                        previous = row['private_network_sonames'][soname]
                        path = 'outside-sdk/' + soname
                        value = self.write(path, (self.root / previous).read_bytes())
                        row['private_network_sonames'][soname] = path
                        row['private_network_sha256'].pop(previous)
                        row['private_network_sha256'][path] = value
                    else:
                        text = (self.root / row['log']).read_text()
                        text = ''.join(line for line in text.splitlines(keepends=True) if not line.startswith(soname + ' => '))
                        changed = self.log('clean-loader-' + soname, text)
                        row.update(changed)
                        command.update(changed)
                    errors = self.errors('clean', report)
                    self.assertTrue(any('private dependenc' in error for error in errors), errors)

    def clean_loader_record(self, report, build_name='first', binary='bin/CMotive'):
        build = next(item for item in report['builds'] if item['name'] == build_name)
        row = next(item for item in build['loader_resolution'] if item['binary'] == binary)
        command = next(item for item in report['commands']
                       if item['name'] == build_name + '-loader-' + Path(binary).name)
        return build, row, command

    def bind_clean_loader_text(self, report, text, build_name='first', binary='bin/CMotive'):
        _, row, command = self.clean_loader_record(report, build_name, binary)
        changed = self.log('clean-loader-observation-' + build_name + '-' + Path(binary).name, text)
        row.update(changed)
        command.update(changed)
        return row, command

    def replace_clean_loader_path(self, report, raw_path, soname='libcurl.so.4'):
        _, row, _ = self.clean_loader_record(report)
        text = (self.root / row['log']).read_text()
        original = soname + ' => ' + str(self.root / row['private_network_sonames'][soname]) + ' '
        self.assertEqual(text.count(original), 1)
        return self.bind_clean_loader_text(report, text.replace(original, soname + ' => ' + str(raw_path) + ' ', 1))

    def test_clean_loader_accepts_normalized_and_origin_parent_paths(self):
        self.assertEqual(self.errors('clean', self.clean), [])
        report = copy.deepcopy(self.clean)
        observations = 0
        for build in report['builds']:
            for row in build['loader_resolution']:
                if not row['binary'].startswith('bin/'):
                    continue
                text = (self.root / row['log']).read_text()
                for soname, relative in row['private_network_sonames'].items():
                    raw = self.root / build['directory'] / 'bin/../3rd_party/install/lib' / Path(relative).name
                    self.assertIn('..', raw.parts)
                    self.assertEqual(raw.resolve(strict=True), self.root / relative)
                    text = text.replace(soname + ' => ' + str(self.root / relative) + ' ',
                                        soname + ' => ' + str(raw) + ' ')
                    observations += 1
                self.bind_clean_loader_text(report, ''.join('\t' + line for line in text.splitlines(keepends=True)),
                                            build['name'], row['binary'])
        self.assertEqual(observations, 90)
        self.assertEqual(self.errors('clean', report), [])

    def test_clean_loader_rejects_paths_outside_its_exact_sdk(self):
        temporary = tempfile.TemporaryDirectory(prefix='cmotive-external-loader-unit-')
        self.addCleanup(temporary.cleanup)
        external = Path(temporary.name) / 'libcurl.so.4'
        first = self.root / self.clean['builds'][0]['directory']
        external.write_bytes((first / '3rd_party/install/lib/libcurl.so.4').read_bytes())
        prefix_lookalike = first / '3rd_party/install/lib-other/libcurl.so.4'
        prefix_lookalike.parent.mkdir()
        prefix_lookalike.write_bytes(external.read_bytes())
        cases = {
            'canonical-sdk': first / 'bin/../../../../3rd_party/install/lib/libcurl.so.4',
            'sibling-sdk': first / 'bin/../../second/3rd_party/install/lib/libcurl.so.4',
            'prefix-lookalike': prefix_lookalike,
            'outside-project': external,
        }
        for name, raw in cases.items():
            with self.subTest(path=name):
                self.assertTrue(raw.resolve(strict=True).is_file())
                report = copy.deepcopy(self.clean)
                self.replace_clean_loader_path(report, raw)
                errors = self.errors('clean', report)
                self.assertTrue(any('duplicate or external private dependency in loader output' in error for error in errors), errors)

    def test_clean_loader_rejects_symlink_escapes_dangling_and_loops(self):
        first = self.root / self.clean['builds'][0]['directory']
        for name, target in (
                ('canonical', self.root / '3rd_party/install/lib/libcurl.so.4'),
                ('sibling', self.root / self.clean['builds'][1]['directory'] / '3rd_party/install/lib/libcurl.so.4'),
                ('dangling', first / '3rd_party/install/lib/missing-libcurl.so.4'),
                ('loop', None)):
            with self.subTest(link=name):
                link = first / 'bin' / ('loader-observation-' + name)
                link.symlink_to(link.name if target is None else target)
                report = copy.deepcopy(self.clean)
                self.replace_clean_loader_path(report, link)
                errors = self.errors('clean', report)
                self.assertTrue(any('duplicate or external private dependency in loader output' in error for error in errors), errors)

    def test_clean_loader_requires_absolute_existing_regular_files(self):
        first = self.root / self.clean['builds'][0]['directory']
        cases = {
            'project-relative': self.clean['builds'][0]['directory'] + '/3rd_party/install/lib/libcurl.so.4',
            'basename-only': 'libcurl.so.4',
            'directory': str(first / '3rd_party/install/lib'),
            'missing': str(first / '3rd_party/install/lib/missing-libcurl.so.4'),
            'nul-byte': str(first / '3rd_party/install/lib/libcurl.so.4') + '\0',
        }
        for name, raw in cases.items():
            with self.subTest(path=name):
                report = copy.deepcopy(self.clean)
                self.replace_clean_loader_path(report, raw)
                errors = self.errors('clean', report)
                self.assertTrue(any('duplicate or external private dependency in loader output' in error for error in errors), errors)

    def test_clean_loader_rejects_duplicate_sonames_after_normalization(self):
        for spelling in ('normalized', 'parent-segment'):
            with self.subTest(spelling=spelling):
                report = copy.deepcopy(self.clean)
                build, row, _ = self.clean_loader_record(report)
                raw = self.root / row['private_network_sonames']['libcurl.so.4']
                if spelling == 'parent-segment':
                    raw = self.root / build['directory'] / 'bin/../3rd_party/install/lib/libcurl.so.4'
                text = (self.root / row['log']).read_text() + 'libcurl.so.4 => ' + str(raw) + ' (0x12345678)\n'
                self.bind_clean_loader_text(report, text)
                errors = self.errors('clean', report)
                self.assertTrue(any('duplicate or external private dependency in loader output' in error for error in errors), errors)

    def test_clean_loader_keeps_inventory_and_hash_checks_after_normalization(self):
        for defect in ('different-private-file', 'unexpected-soname', 'wrong-recorded-hash'):
            with self.subTest(defect=defect):
                report = copy.deepcopy(self.clean)
                build, row, _ = self.clean_loader_record(report)
                raw = self.root / build['directory'] / 'bin/../3rd_party/install/lib/libcurl.so.4'
                self.replace_clean_loader_path(report, raw)
                self.assertEqual(self.errors('clean', report), [])
                if defect == 'different-private-file':
                    text = (self.root / row['log']).read_text().replace(str(raw), str(raw.with_name('libssl.so.3')))
                    self.bind_clean_loader_text(report, text)
                elif defect == 'unexpected-soname':
                    text = (self.root / row['log']).read_text() + 'libcurl.so.999 => ' + str(raw) + ' (0x12345678)\n'
                    self.bind_clean_loader_text(report, text)
                else:
                    relative = row['private_network_sonames']['libcurl.so.4']
                    row['private_network_sha256'][relative] = '0' * 64
                errors = self.errors('clean', report)
                expected = ('changed or invalid input' if defect == 'wrong-recorded-hash' else
                            'private dependency inventory differs from the executed loader output')
                self.assertTrue(any(expected in error for error in errors), errors)

    def test_clean_loader_authenticates_log_and_command_before_resolution(self):
        for defect in ('stale-log', 'command-hash', 'command-path', 'failed-command', 'failed-status'):
            with self.subTest(defect=defect):
                report = copy.deepcopy(self.clean)
                build, _, _ = self.clean_loader_record(report)
                raw = self.root / build['directory'] / 'bin/../3rd_party/install/lib/libcurl.so.4'
                row, command = self.replace_clean_loader_path(report, raw)
                if defect == 'stale-log':
                    path = self.root / row['log']
                    path.write_text(path.read_text() + '\n')
                elif defect == 'command-hash':
                    command['log_sha256'] = '0' * 64
                elif defect == 'command-path':
                    command.update(self.log('another-loader-command', (self.root / row['log']).read_text()))
                elif defect == 'failed-command':
                    command.update(exit=1, status='FAIL')
                else:
                    command['status'] = 'FAIL'
                resolve = Path.resolve
                def guarded_resolve(path, *args, **kwargs):
                    if str(path) == str(raw):
                        raise AssertionError('unbound raw loader observation was resolved')
                    return resolve(path, *args, **kwargs)
                with patch.object(Path, 'resolve', guarded_resolve):
                    self.assertTrue(self.errors('clean', report))

    def test_clean_loader_does_not_relax_generic_receipt_path_guards(self):
        relative = self.clean['builds'][0]['directory'] + '/bin/../3rd_party/install/lib/libcurl.so.4'
        raw = self.root / relative
        self.assertTrue(raw.resolve(strict=True).is_file())
        self.assertIsNone(gate.retained_path(str(raw)))
        self.assertIsNone(gate.retained_path(relative))
        self.assertIsNone(gate.safe_report_path(relative))
        self.assertIsNone(gate.safe_report_path(str(raw)))


if __name__ == '__main__':
    unittest.main(verbosity=2)
