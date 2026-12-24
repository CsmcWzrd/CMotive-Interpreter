#!/usr/bin/env python3
"""Run independent TSan probes, native services, then a fully TSan Parrot VM.

All compilation/execution uses retained build snapshots. Canonical binaries and
libraries are never replaced. A native-service pass is not whole-VM race
qualification. Boost Software License 1.0.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

from qualify_native import save_receipt
import network_build
from native_evidence import windows_layout_inputs, sanitizer_runtime_pins, audit_linux_runtime, runtime_libraries
from qualify_native_components import verify_patch_targets
from release_gate import source_fingerprint, test_fingerprint, current_binary_hashes

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'evidence'
FLAGS = ['-O1', '-g', '-fno-omit-frame-pointer', '-fsanitize=thread']
VM_SOURCES = ['src/parrot_bridge.c', 'src/platform.c', 'src/host_bridge.c', 'src/host_services.c', 'src/host_extended.c', 'src/extended80.c', 'src/extended80_parse.c', 'src/extended80_decimal.c', 'src/extended80_hex.c', *network_build.extension_sources(ROOT)]
PROBE = r'''#define _POSIX_C_SOURCE 200809L
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
static volatile int counter;
static pthread_barrier_t start;
MUTEX_DECL
static void *worker(void *unused) {
    int index;
    (void)unused;
    pthread_barrier_wait(&start);
    for(index=0;index<200000;index++) {
        LOCK_CALL
        counter++;
        UNLOCK_CALL
        if((index&1023)==0)sched_yield();
    }
    return NULL;
}
int main(void) {
    pthread_t first,second;
    if(pthread_barrier_init(&start,NULL,2))return 10;
    if(pthread_create(&first,NULL,worker,NULL))return 11;
    if(pthread_create(&second,NULL,worker,NULL))return 12;
    if(pthread_join(first,NULL)||pthread_join(second,NULL))return 13;
    if(pthread_barrier_destroy(&start))return 14;
    printf("counter=%d\n",counter);
    FINAL_CHECK
    return 0;
}
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=EVIDENCE / 'race-qualification.json')
    parser.add_argument('--cc', default='cc')
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--native-only', action='store_true')
    parser.add_argument('--reuse-runtime-receipt', type=Path,
                        help='Reuse the exact TSan runtime identified by a retained successful runtime-build receipt')
    args = parser.parse_args()
    report = {'format': 1, 'status': 'RUNNING', 'scope': 'ThreadSanitizer availability, native services, full Parrot/adapters and interpreted task paths',
              'host': {'system': platform.system(), 'machine': platform.machine(), 'release': platform.release()},
              'commands': [], 'components': [], 'suites': [], 'availability': [],
              'completed_native_components': 0, 'completed_whole_vm_components': 0,
              'completed_interpreted_suites': 0, 'whole_vm_instrumented': False,
              'limitations': ['Executed paths only; race detection does not prove race freedom.',
                              'Managed CMotive tasks use one owning interpreter and cooperative scheduling.',
                              'The new adapter/registry contracts are TSan-built; their external provider DSOs are ordinary private source builds.',
                              'No unavailable detector check is counted as completed.']}
    EVIDENCE.mkdir(exist_ok=True)
    (ROOT / 'build').mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='race-qualification-', dir=ROOT / 'build'))
    report['work_directory'] = str(work.relative_to(ROOT))
    log_directory = EVIDENCE / work.name
    log_directory.mkdir()
    report['log_directory'] = str(log_directory.relative_to(ROOT))
    started = time.monotonic()
    env = os.environ.copy()
    for name in ('LD_PRELOAD', 'LD_LIBRARY_PATH', 'ASAN_OPTIONS', 'LSAN_OPTIONS', 'UBSAN_OPTIONS', 'TSAN_OPTIONS'):
        env.pop(name, None)
    for name in list(env):
        if name.startswith('CMOTIVE_'):
            env.pop(name, None)
    env['TSAN_OPTIONS'] = 'halt_on_error=1:exitcode=66:history_size=4'
    report['sanitizer_environment'] = {'TSAN_OPTIONS': env['TSAN_OPTIONS']}

    def save():
        save_receipt(args.output, report)

    def run(name, command, cwd, *, expected=0, timeout=600, race_oracle=False):
        log = log_directory / (name + '.log')
        begin = time.monotonic()
        print('TSan ' + name + ': starting', flush=True)
        with log.open('wb') as output:
            try:
                result = subprocess.run([str(x) for x in command], cwd=cwd, env=env,
                                        stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
                code, timed_out = result.returncode, False
            except subprocess.TimeoutExpired:
                output.write(b'\nTSAN QUALIFICATION TIMEOUT\n')
                code, timed_out = 124, True
        text = log.read_text(errors='replace')
        row = {'name': name, 'command': [str(x) for x in command], 'cwd': str(cwd), 'exit': code,
               'status': 'PASS' if code == expected else 'FAIL', 'timeout': timed_out,
               'seconds': round(time.monotonic()-begin, 3), 'log': str(log.relative_to(ROOT)),
               'log_sha256': digest(log)}
        report['commands'].append(row)
        if 'ThreadSanitizer: data race' in text and not race_oracle:
            row['status'] = 'RACE_DETECTED'
            report['first_race'] = {'command': name, 'log': row['log'], 'log_sha256': row['log_sha256'],
                                    'diagnostic': text[-24000:]}
            report['status'] = 'RACE_DETECTED'
            print('TSan REAL RACE: ' + row['log'], flush=True)
            save()
            raise RuntimeError('ThreadSanitizer detected a race: ' + row['log'])
        save()
        require(code == expected, name + ' exited ' + str(code) + '; see ' + row['log'])
        print('TSan ' + name + ': ' + row['status'], flush=True)
        return row, text

    save()
    try:
        require((platform.system(), platform.machine()) == ('Linux', 'x86_64'), 'This runner qualifies Linux x86_64 only.')
        require(1 <= args.jobs <= 16, 'jobs must be 1..16')
        require(not (args.native_only and args.reuse_runtime_receipt), 'runtime reuse cannot be combined with --native-only')
        cc = shutil.which(args.cc)
        require(cc is not None, 'C compiler is unavailable')
        report['sanitizer_runtime_sha256'] = sanitizer_runtime_pins(cc, ('libtsan.so',))
        env['CMOTIVE_TEST_SANITIZER_LIBRARIES'] = json.dumps(report['sanitizer_runtime_sha256'], sort_keys=True)
        for tool in ('perl', 'make', 'nm'):
            require(shutil.which(tool), 'required tool unavailable: ' + tool)
        report.update(source_fingerprint=source_fingerprint(), test_fingerprint=test_fingerprint(),
                      binary_sha256=current_binary_hashes(), compiler_path=str(Path(cc).resolve()),
                      compiler_sha256=digest(Path(cc).resolve()))
        _, text = run('compiler-version', [cc, '--version'], work)
        report['compiler_version'] = text.splitlines()[0]
        probes = work / 'probes'; probes.mkdir()
        for name in ('clean', 'intentional-race'):
            clean = name == 'clean'
            source = PROBE.replace('MUTEX_DECL', 'static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;' if clean else '')
            source = source.replace('UNLOCK_CALL', 'pthread_mutex_unlock(&lock);' if clean else '')
            source = source.replace('LOCK_CALL', 'pthread_mutex_lock(&lock);' if clean else '')
            source = source.replace('FINAL_CHECK', 'if(counter!=400000)return 15;\n    if(pthread_mutex_destroy(&lock))return 16;' if clean else '')
            path, binary = probes / (name + '.c'), probes / name
            path.write_text(source)
            item = {'name': name, 'source': str(path.relative_to(ROOT)), 'source_sha256': digest(path), 'status': 'RUNNING'}
            report['availability'].append(item)
            run('probe-build-' + name, [cc, '-std=c11', *FLAGS, '-Wall', '-Wextra', '-Werror', '-pthread', path, '-o', binary], work)
            item['binary_sha256'] = digest(binary)
            row, text = run('probe-' + name, [binary], work, expected=0 if clean else 66, timeout=30, race_oracle=not clean)
            require(('counter=400000\n' in text and 'ThreadSanitizer' not in text) if clean else 'ThreadSanitizer: data race' in text,
                    'detector availability oracle did not match: ' + name)
            item.update(status='PASS' if clean else 'DETECTED_EXPECTED_RACE', log=row['log'], log_sha256=row['log_sha256'])
        report['detector_available'] = True
        snapshot = work / 'project'; snapshot.mkdir()
        paths = []
        for directory in ('src', 'stdlib', 'tools', 'examples'):
            paths += [p for p in (ROOT / directory).rglob('*') if p.is_file() and p.suffix not in {'.exz', '.pyc'} and '__pycache__' not in p.parts]
        paths += [p for p in (ROOT / 'tests').glob('*') if p.is_file() and p.suffix in {'.py', '.c'}]
        paths += [p for p in (ROOT / 'tests/fixtures').rglob('*')
                  if p.is_file() and p.suffix not in {'.pyc', '.pyo'}
                  and '__pycache__' not in p.relative_to(ROOT / 'tests/fixtures').parts[:-1]]
        paths += [p for p in (ROOT / 'vendor').glob('*') if p.is_file() and p.suffix in {'.zip', '.patch', '.json'}]
        paths += [ROOT / name for name in ('Makefile', 'CMakeLists.txt', 'CMakePresets.json', 'LICENSE')]
        paths += windows_layout_inputs(ROOT)
        inputs = {}
        for source in sorted(set(paths)):
            relative = source.relative_to(ROOT); data = source.read_bytes()
            destination = snapshot / relative; destination.parent.mkdir(parents=True, exist_ok=True); destination.write_bytes(data)
            inputs[str(relative)] = hashlib.sha256(data).hexdigest()
        report.update(snapshot_directory=str(snapshot.relative_to(ROOT)), snapshot_input_sha256=inputs)
        require(all((ROOT / name).is_file() and digest(ROOT / name) == value for name, value in inputs.items()),
                'inputs changed while the isolated snapshot was being copied; rerun after source freeze')
        for name in ('bin', 'lib', 'libexec', 'evidence'):
            (snapshot / name).mkdir(exist_ok=True)
        report['network_sdk_sha256'] = network_build.stage_sdk(ROOT, snapshot, test_tools=True)
        inputs.update(report['network_sdk_sha256'])
        inputs.update({p.relative_to(ROOT).as_posix():digest(p) for p in network_build.source_inputs(ROOT)})
        report['peer_tool_sha256'] = {p.relative_to(ROOT).as_posix():digest(p) for p in (ROOT/'3rd_party/test-tools').rglob('*')
                                     if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'}
        inputs.update(report['peer_tool_sha256'])
        host = work / 'host-services'
        run('host-services-build', [cc, '-std=c11', *FLAGS, '-Wall', '-Wextra', '-Werror', '-pedantic', '-Isrc',
                                   *network_build.compile_flags(snapshot), 'tests/test_host_services.c', 'src/host_services.c', 'src/host_extended.c', 'src/extended80.c', 'src/extended80_parse.c', 'src/extended80_decimal.c', 'src/extended80_hex.c', *network_build.extension_sources(snapshot), *network_build.link_flags(snapshot), '-lm', '-pthread', '-o', host], snapshot)
        row, text = run('host-services', [host], snapshot, timeout=120)
        require('checks passed' in text, 'native host harness did not report completed checks')
        report['components'].append({'name': 'host-services', 'status': 'PASS', 'whole_vm_instrumented': False,
                                     'binary_sha256': digest(host), 'run_log': row['log'], 'run_log_sha256': row['log_sha256']})
        report['completed_native_components'] = 1
        # These C contracts instrument the adapter, registry and included
        # first-party helpers with TSan. External provider DSOs are the ordinary
        # pinned SDK; this makes no claim that their internals are instrumented.
        for name, marker in (
                ('xml', r'^xml: ([1-9][0-9]*) checks passed\n\Z'),
                ('regex', r'^regex native: ([1-9][0-9]*) checks passed\n\Z'),
                ('unicode', r'^Unicode native: ([1-9][0-9]*) checks passed\n\Z')):
            binary = work / name
            extensions = [p for p in network_build.extension_sources(snapshot)
                          if Path(p).name != 'host_' + name + '.c']
            run(name + '-build', [cc, '-std=c11', *FLAGS, '-Wall', '-Wextra', '-Werror', '-pedantic', '-Isrc',
                *network_build.compile_flags(snapshot), 'tests/test_' + name + '.c',
                'src/host_services.c', 'src/host_extended.c', 'src/extended80.c', 'src/extended80_parse.c', 'src/extended80_decimal.c', 'src/extended80_hex.c', 'src/platform.c', *extensions,
                *[flag for flag in network_build.link_flags(snapshot) if not flag.startswith('-Wl,-rpath,')],
                '-Wl,-rpath,$ORIGIN/project/3rd_party/install/lib', '-lm', '-pthread', '-o', binary], snapshot)
            row, text = run(name, [binary], snapshot, timeout=120)
            completed = re.search(marker, text, re.MULTILINE)
            require(completed, name + ' native contract did not report completed checks')
            result = {'name': name, 'status': 'PASS', 'whole_vm_instrumented': False,
                      'external_provider_instrumented': False, 'checks': int(completed.group(1)),
                      'binary_sha256': digest(binary), 'run_log': row['log'], 'run_log_sha256': row['log_sha256']}
            if name == 'unicode':
                # A fresh process is essential: pthread_once must still be
                # uninitialized when four barrier-synchronized threads call it.
                first, output = run('unicode-concurrent-first', [binary, 'concurrent-first'], snapshot, timeout=120)
                matched = re.fullmatch(r'Unicode group concurrent_first_use: ([1-9][0-9]*) checks passed\nUnicode native: \1 checks passed\n', output)
                require(matched, 'Unicode simultaneous first-use assertions did not finish')
                result['concurrent_first_use'] = {'command': first['name'], 'checks': int(matched.group(1)),
                    'log': first['log'], 'log_sha256': first['log_sha256']}
            report['components'].append(result)
            report['completed_native_components'] += 1
        backend_audit = audit_linux_runtime(work, [work / name for name in ('xml', 'regex', 'unicode')],
            runtime_libraries(snapshot / '3rd_party/install/lib'), sanitizer_pins=report['sanitizer_runtime_sha256'])
        backend_audit_path = work / 'native-backend-loader-audit.json'
        save_receipt(backend_audit_path, backend_audit)
        report['native_backend_loader_audit'] = {'path': str(backend_audit_path.relative_to(ROOT)),
            'sha256': digest(backend_audit_path)}
        if args.native_only:
            report['status'] = 'NATIVE_ONLY_PASS'
        else:
            manifest = json.loads((snapshot / 'vendor/parrot-runtime-patches.json').read_text())
            archive = snapshot / 'vendor' / manifest['base_archive']
            require(digest(archive) == manifest['base_sha256'], 'pinned Parrot ZIP digest mismatch')
            report['patch_manifest_sha256'] = digest(snapshot / 'vendor/parrot-runtime-patches.json')
            if args.reuse_runtime_receipt:
                provenance_path = args.reuse_runtime_receipt.resolve(strict=True)
                provenance = json.loads(provenance_path.read_text())
                require(provenance.get('whole_vm_instrumented') is True and
                        provenance.get('patch_manifest_sha256') == report['patch_manifest_sha256'] and
                        provenance.get('compiler_sha256') == report['compiler_sha256'],
                        'reused runtime receipt does not match the pinned patches and C compiler')
                build_rows = [row for row in provenance.get('commands', [])
                              if row.get('name') in {'parrot-patches', 'parrot-configure', 'parrot-build'}]
                require(len(build_rows) == 3 and len({row['name'] for row in build_rows}) == 3,
                        'reused runtime receipt lacks all three distinct runtime build commands')
                for row in build_rows:
                    log = (ROOT / row['log']).resolve(strict=True)
                    require(log.is_relative_to(ROOT / 'evidence') and row.get('exit') == 0 and
                            row.get('status') == 'PASS' and digest(log) == row.get('log_sha256'),
                            'reused runtime build log or outcome differs from its receipt')
                tree = Path(provenance['instrumented_runtime_tree']).resolve(strict=True)
                require(tree.is_relative_to(ROOT / 'build'), 'reused runtime is outside the retained build directory')
                require(digest(tree / 'blib/lib/libparrot.so.8.2.0') == provenance.get('instrumented_runtime_sha256') and
                        digest(tree / 'include/parrot/config.h') == provenance.get('instrumented_sdk_config_sha256'),
                        'reused runtime library or generated SDK configuration changed')
                require('-fsanitize=thread' in (tree / 'Makefile').read_text(),
                        'reused runtime was not configured for ThreadSanitizer')
                report.update(runtime_reused=True,
                              runtime_build_receipt={'path': str(provenance_path.relative_to(ROOT)), 'sha256': digest(provenance_path)},
                              runtime_build_commands=build_rows)
            else:
                with zipfile.ZipFile(archive) as bundle:
                    for member in bundle.namelist():
                        name = PurePosixPath(member)
                        require(not name.is_absolute() and '..' not in name.parts and '\\' not in member, 'unsafe pinned source member')
                    bundle.extractall(work / 'instrumented')
                tree = work / 'instrumented/parrot-master'
                run('parrot-patches', ['perl', snapshot / 'tools/apply_parrot_patches.pl', tree], snapshot)
                flags = ' '.join(FLAGS)
                configure = ['perl', 'Configure.pl', '--nomanicheck', '--without-gmp', '--without-libffi', '--without-icu',
                             '--without-gettext', '--without-opengl', '--without-readline', '--without-pcre', '--without-zlib',
                             '--cc=' + cc, '--link=' + cc, '--ld=' + cc, '--ccflags=' + flags,
                             '--linkflags=' + flags, '--ldflags=' + flags, '--prefix=' + str(work / 'install')]
                run('parrot-configure', configure, tree, timeout=300)
                run('parrot-build', ['make', '-j' + str(args.jobs)], tree, timeout=900)
                report['runtime_reused'] = False
            report['instrumented_runtime_tree'] = str(tree)
            verify_patch_targets(tree, manifest)
            library = tree / 'blib/lib/libparrot.so.8.2.0'
            _, symbols = run('parrot-symbols', ['nm', '-D', library], tree)
            require('__tsan_' in symbols, 'built Parrot does not reference ThreadSanitizer instrumentation')
            report.update(whole_vm_instrumented=True, instrumented_runtime_sha256=digest(library),
                          instrumented_sdk_config_sha256=digest(tree / 'include/parrot/config.h'))
            definitions = [('embedding', 'tests/test_parrot_bridge.c', VM_SOURCES, True),
                           ('embedding-lifetime', 'tests/test_parrot_bridge_stress.c', VM_SOURCES, True),
                           ('lifetime-paths', 'tests/test_parrot_lifetime_paths.c', VM_SOURCES, True),
                           ('extended-bridge', 'tests/test_extended_bridge.c', VM_SOURCES, True),
                           ('format-bridge', 'tests/test_format_bridge.c', VM_SOURCES, True),
                           ('callback', 'tests/test_parrot_callback.c', ['src/platform.c'], False),
                           ('alarm', 'tests/test_parrot_alarm.c', [], False)]
            callbacks = work / 'callback-fixtures'; callbacks.mkdir()
            for number in range(4):
                run('callback-fixture-' + str(number), [tree / 'parrot', '-o', callbacks / ('callback-' + str(number) + '.pbc'),
                    snapshot / 'tests/fixtures/parrot_callback' / ('callback-' + str(number) + '.pir')], snapshot)
            for name, source, dependencies, fixture_argument in definitions:
                binary = work / name
                run(name + '-build', [cc, '-std=c11', *FLAGS, '-Wall', '-Wextra', '-Isrc', '-I' + str(tree / 'include'),
                    *network_build.compile_flags(snapshot), source, *dependencies, library, *network_build.link_flags(snapshot), '-Wl,-rpath,' + str(library.parent), '-lm', '-pthread', '-o', binary], snapshot)
                arguments = [callbacks] if name == 'callback' else []
                if fixture_argument:
                    fixtures = work / (name + '-fixtures'); fixtures.mkdir()
                    arguments = [fixtures]
                row, text = run(name, [binary, *arguments], snapshot, timeout=240)
                completion = {'embedding': r'PASS: [1-9][0-9]* native embedding checks\n$',
                              'embedding-lifetime': r'LIFETIME \{"iterations":36,"checks":[1-9][0-9]*,.*\}\n$',
                              'lifetime-paths': r'PASS: seven compile/run/error paths, 36 complete lifetimes each\n$',
                              'extended-bridge': r'PASS: [1-9][0-9]* checks across 14 extended gateway scenarios\n$',
                              'format-bridge': r'PASS: [1-9][0-9]* checks across 40 formatted gateway scenarios\n$',
                              'callback': r'PASS: [1-9][0-9]* public API callback checks across exit0, exit7, exception, return, and recovered API errors\n$',
                              'alarm': r'PASS: [1-9][0-9]* alarm checks\n$'}
                require(re.search(completion[name], text), name + ' produced no final completed-check marker')
                report['components'].append({'name': name, 'status': 'PASS', 'whole_vm_instrumented': True,
                    'binary_sha256': digest(binary), 'run_log': row['log'], 'run_log_sha256': row['log_sha256']})
                report['completed_whole_vm_components'] += 1
            shutil.copy2(library, snapshot / 'lib/libparrot.so.8.2.0')
            objects = work / 'objects'; objects.mkdir()
            common = [cc, '-std=c11', *FLAGS, '-DCM_EXZ_LZMA_ABI_SHIM=1', '-Isrc', '-I' + str(tree / 'include'), *network_build.compile_flags(snapshot)]
            object_paths = []
            for source in sorted((snapshot / 'src').glob('*.c')):
                if source.name == 'driver.c': continue
                output = objects / (source.stem + '.o'); object_paths.append(output)
                run('command-build-' + source.stem, [*common, '-c', source, '-o', output], snapshot)
            for name, defines in [('CMotive', []), ('CMotiveBCC', ['-DCMOTIVE_BCC=1']), ('build-tool-images', ['-DCMOTIVE_IMAGE_BUILDER=1'])]:
                run('command-link-' + name, [*common, *defines, 'src/driver.c', *object_paths, '-Llib',
                    '-l:libparrot.so.8.2.0', '-l:liblzma.so.5', '-lm', '-pthread', '-Wl,-rpath,$ORIGIN/../lib', *network_build.link_flags(snapshot, relative=True), '-o', snapshot / 'bin' / name], snapshot)
            run('command-images', [snapshot / 'bin/build-tool-images', snapshot / 'libexec'], snapshot)
            report['instrumented_command_sha256'] = {name: digest(snapshot / 'bin' / name) for name in ('CMotive', 'CMotiveBCC')}
            for module in ('CMotiveAndObjective', 'Sys', 'SysSTL'):
                run('library-' + module, [snapshot / 'bin/CMotiveBCC', snapshot / 'stdlib' / (module + '.CMOT'),
                    '-I', snapshot / 'stdlib/include', '--library', '--module', module,
                    '-o', snapshot / 'stdlib' / (module + '.exz')], snapshot)
            report['artifact_sha256'] = {str(path.relative_to(snapshot)): digest(path)
                for directory in ('bin', 'lib', 'libexec', 'stdlib')
                for path in (snapshot / directory).glob('*')
                if path.is_file() and (directory != 'stdlib' or path.suffix == '.exz')}
            for filename in ('test_tool_images.py', 'test_sys_stdlib.py', 'test_sys_stl.py', 'test_sys_compatibility.py', 'test_sys_extended.py', 'test_class_value_arrays.py', 'test_array_value_models.py', 'test_formatted_output.py', 'test_format_library.py', 'test_web_backend.py', 'test_backend_services.py', 'test_network_transfer.py', 'test_ssh_snmp.py', 'test_tls_quic.py', 'test_database.py', 'test_noncopyable.py', 'test_xml.py', 'test_regex.py', 'test_unicode.py'):
                row, _ = run(filename.removesuffix('.py'), [sys.executable, snapshot / 'tests' / filename], snapshot, timeout=900)
                report['suites'].append(row); report['completed_interpreted_suites'] += 1
            report['status'] = 'PASS'
        report['snapshot_identity_unchanged'] = all(digest(snapshot / name) == value for name, value in inputs.items())
        report['canonical_inputs_match_snapshot'] = all((ROOT / name).is_file() and digest(ROOT / name) == value for name, value in inputs.items())
        report['source_identity_unchanged'] = report['source_fingerprint'] == source_fingerprint()
        report['test_identity_unchanged'] = report['test_fingerprint'] == test_fingerprint()
        report['canonical_binary_identity_unchanged'] = report['binary_sha256'] == current_binary_hashes()
        report['artifact_identity_unchanged'] = all((snapshot / name).is_file() and digest(snapshot / name) == value
            for name, value in report.get('artifact_sha256', {}).items())
        report['instrumented_runtime_identity_unchanged'] = args.native_only or (
            digest(library) == report['instrumented_runtime_sha256'] and
            digest(tree / 'include/parrot/config.h') == report['instrumented_sdk_config_sha256'])
        require(report['snapshot_identity_unchanged'] and report['canonical_inputs_match_snapshot'] and
                report['source_identity_unchanged'] and report['test_identity_unchanged'] and report['canonical_binary_identity_unchanged'] and
                report['artifact_identity_unchanged'] and report['instrumented_runtime_identity_unchanged'],
                'canonical or snapshot identities changed during qualification')
    except Exception as error:
        if report['status'] != 'RACE_DETECTED': report['status'] = 'FAIL'
        report['error'] = str(error)
        print('TSan qualification ' + report['status'] + ': ' + str(error), flush=True)
    finally:
        report['seconds'] = round(time.monotonic()-started, 3)
        save()
    return 0 if report['status'] in {'PASS', 'NATIVE_ONLY_PASS'} else 1


if __name__ == '__main__':
    raise SystemExit(main())
