#!/usr/bin/env python3
"""Real isolated compiler/EXZ/VM controls; no canonical file writes."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


ROOT = Path('/workspace/scratch/91d2091f9332/cmotive-phase2')
HERE = Path(__file__).resolve().parent
NATIVE = ROOT / 'build/native/phase2-linux-x86_64-attempt2'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    original = json.loads((HERE / 'original.json').read_text())
    for path in ('src/compiler.c', 'tests/test_compiler_semantics.py', 'src/host_bridge.c', 'stdlib/include/Sys/XML.HMOT'):
        assert digest(ROOT / path) == original['before'][path]
    build = HERE / 'diagnostic-build'
    build.mkdir()
    (build / 'bin').mkdir()
    (build / 'libexec').mkdir()
    logs = HERE / 'focused-logs'
    logs.mkdir()
    library = ROOT / '3rd_party/install/lib'
    core = NATIVE / 'libcmotive_core.a'
    driver = NATIVE / 'CMakeFiles/CMotiveBCC.dir/src/driver.c.o'
    image = ROOT / 'libexec/CMotiveBCC.exz'
    private = ['curl', 'ssh', 'netsnmp', 'ssl', 'crypto', 'z', 'sqlite3', 'xml2', 'pcre2-8', 'icuuc', 'icudata']
    inputs = [core, driver, image, ROOT / 'bin/CMotive', ROOT / 'lib/libparrot.so.8.2.0',
              ROOT / 'src/compiler.c', ROOT / 'src/host_bridge.c', ROOT / 'tests/test_xml.py',
              ROOT / 'tests/test_compiler_semantics.py', ROOT / 'stdlib/include/Sys/XML.HMOT',
              HERE / 'after/src/compiler.c', HERE / 'after/tests/test_compiler_semantics.py',
              ROOT / '3rd_party/install/share/cmotive/backend-providers.json',
              ROOT / '3rd_party/install/share/cmotive/curl-modification.json',
              *(library / ('lib' + name + '.so') for name in private)]
    hashes = {str(path): digest(path) for path in inputs}
    report = {'format': 1, 'status': 'RUNNING',
              'scope': 'staged compiler object plus retained native core; real focused source-to-EXZ-to-VM checks',
              'canonical_modified': False, 'full_qualification': False, 'provider_rebuilt': False,
              'inputs': hashes, 'commands': [], 'original_failure_sha256': original['before']['evidence/network-test_xml.log']}
    result_path = HERE / 'focused-result.json'

    def save():
        result_path.write_text(json.dumps(report, indent=2) + '\n')

    env = {key: value for key, value in os.environ.items()
           if key not in {'LD_LIBRARY_PATH', 'LD_PRELOAD', 'LD_AUDIT', 'PYTHONPATH'}
           and not key.startswith('CMOTIVE_')}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')

    def run(name, argv, timeout=120, extra=None):
        print(name + ': START', flush=True)
        started = time.monotonic()
        command = list(map(str, argv))
        active = dict(env)
        active.update(extra or {})
        result = subprocess.run(command, cwd=ROOT, env=active, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=timeout)
        out, err = logs / (name + '.stdout'), logs / (name + '.stderr')
        out.write_bytes(result.stdout)
        err.write_bytes(result.stderr)
        row = {'name': name, 'argv': command, 'cwd': str(ROOT), 'exit_code': result.returncode,
               'seconds': round(time.monotonic() - started, 4), 'stdout': str(out), 'stdout_sha256': digest(out),
               'stderr': str(err), 'stderr_sha256': digest(err)}
        report['commands'].append(row)
        save()
        assert result.returncode == 0, name + ' failed; see ' + str(err)
        print(name + ': PASS', flush=True)
        return result

    save()
    try:
        obj = build / 'compiler.o'
        run('compile-staged-compiler', ['cc', '-std=c11', '-O3', '-DNDEBUG', '-g', '-Wall', '-Wextra',
              '-Wpedantic', '-Werror', '-DCMOTIVE_HAVE_NETWORK=1', '-DCMOTIVE_HAVE_REGEX=1',
              '-DCMOTIVE_HAVE_UNICODE=1', '-DCMOTIVE_HAVE_XML=1', '-DCM_EXZ_LZMA_ABI_SHIM=1',
              '-I' + str(ROOT / 'src'), '-c', HERE / 'after/src/compiler.c', '-o', obj])
        compiler = build / 'bin/CMotiveBCC'
        linkmap = build / 'link.map'
        run('link-diagnostic-compiler', ['cc', obj, driver, core, '-o', compiler,
              '-L' + str(ROOT / 'lib'), '-Wl,-rpath,' + str(ROOT / 'lib'), '-l:libparrot.so.8.2.0',
              '-l:liblzma.so.5', '-L' + str(library), '-Wl,-rpath,' + str(library),
              '-Wl,-rpath-link,' + str(library), '-Wl,-Map,' + str(linkmap),
              *['-l' + name for name in private], '-lm', '-pthread'], timeout=60)
        assert 'libcmotive_core.a(compiler.c.o)' not in linkmap.read_text()
        shutil.copyfile(image, build / 'libexec/CMotiveBCC.exz')
        loader = run('diagnostic-compiler-loader', ['ldd', compiler], timeout=15)
        assert b'not found' not in loader.stdout
        assert str(ROOT / 'lib/libparrot.so.8.2.0').encode() in loader.stdout
        run('diagnostic-compiler-version', [compiler, '--version'], timeout=15)
        overrides = {'CMOTIVE_BCC': str(compiler), 'CMOTIVE_VM': str(ROOT / 'bin/CMotive')}
        run('original-xml-null-range-bom', [sys.executable, '-B', ROOT / 'tests/test_xml.py',
              'XMLServices.test_null_zero_negative_oversized_counts_and_valid_utf8_bom'], extra=overrides)
        run('host-null-lifetime-range-controls', [sys.executable, '-B', HERE / 'after/tests/test_compiler_semantics.py',
              'CompilerSemantics.test_null_host_arguments_reach_managed_gateway',
              'CompilerSemantics.test_host_preflight_preserves_nonnull_lifetime_and_pointer_bounds',
              'CompilerSemantics.test_valid_host_ranges_references_and_null_free_are_preserved'], extra=overrides)
        report['artifacts'] = {str(path): digest(path) for path in (obj, compiler, linkmap, build / 'libexec/CMotiveBCC.exz')}
        report['input_identity_unchanged'] = all(digest(Path(path)) == value for path, value in hashes.items())
        assert report['input_identity_unchanged']
        report['status'] = 'PASS'
    except Exception as error:
        report['status'] = 'FAIL'
        report['error'] = str(error)
        raise
    finally:
        save()
    print(json.dumps({'status': report['status'], 'commands': len(report['commands']),
                      'canonical_modified': False, 'provider_rebuilt': False, 'full_qualification': False}))


if __name__ == '__main__':
    main()
