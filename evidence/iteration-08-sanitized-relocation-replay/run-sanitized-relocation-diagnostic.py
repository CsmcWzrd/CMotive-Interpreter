#!/usr/bin/env python3
"""One bounded before/fixed diagnostic; never a complete qualification receipt."""
from pathlib import Path
import difflib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

BASE = Path('/workspace/scratch/59e80f5ccddf')
ROOT = BASE / 'cmotive-interpreter'
ORIGINAL = ROOT / 'build/sanitized-commands-dfbpdoc9/project'
PACKET = BASE / 'recovery/qualification-08-interrupted-sanitized-relocation'
DEST = BASE / 'recovery/sanitized-relocation-diagnostic'
PROJECT = DEST / 'project'
HELPER = 'tools/native_evidence.py'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(root):
    result = {}
    for path in sorted(root.rglob('*')):
        metadata = path.lstat()
        name = path.relative_to(root).as_posix()
        if stat.S_ISREG(metadata.st_mode):
            result[name] = {'sha256': digest(path), 'bytes': metadata.st_size}
        elif stat.S_ISLNK(metadata.st_mode):
            result[name] = {'link_target': os.readlink(path)}
        elif not stat.S_ISDIR(metadata.st_mode):
            raise RuntimeError('Unexpected special file: ' + str(path))
    return result


def protected(name):
    return (name.startswith(('bin/', 'lib/', 'libexec/', '3rd_party/install/', 'tests/'))
            or name.startswith('stdlib/') and name.endswith('.exz'))


def save(name, value):
    (DEST / name).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def main():
    assert not DEST.exists(), 'Diagnostic directory already exists; do not overwrite or retry'
    DEST.mkdir()
    original_before = inventory(ORIGINAL)
    save('original-before.json', original_before)
    shutil.copytree(ORIGINAL, PROJECT, symlinks=True)
    copied = inventory(PROJECT)
    assert copied == original_before, 'Initial copied snapshot differs from preserved original'
    old_helper = (ORIGINAL / HELPER).read_bytes()
    new_helper = (ROOT / HELPER).read_bytes()
    assert old_helper != new_helper, 'Corrected helper was not supplied'
    (PROJECT / HELPER).write_bytes(new_helper)
    (DEST / 'helper.diff').write_text(''.join(difflib.unified_diff(
        old_helper.decode().splitlines(keepends=True), new_helper.decode().splitlines(keepends=True),
        fromfile='original/' + HELPER, tofile='corrected/' + HELPER)))
    prepared = inventory(PROJECT)
    differences = sorted(name for name in set(original_before) | set(prepared)
                         if original_before.get(name) != prepared.get(name))
    assert differences == [HELPER], 'Prepared copy differs in more than the corrected helper'
    save('diagnostic-before.json', prepared)
    spec = importlib.util.spec_from_file_location('original_diagnostic_native_evidence', ORIGINAL / HELPER)
    original_helper = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = original_helper
    spec.loader.exec_module(original_helper)
    pins = original_helper.sanitizer_runtime_pins('cc')
    loader = json.loads((PACKET / 'loader-chain.json').read_text())
    recorded = {str(Path(row['path']).resolve()): row['sha256'] for row in loader['objects']
                if row.get('soname') in {'libasan.so.8', 'libubsan.so.1'}}
    assert pins == recorded, 'Reconstructed compiler-selected pins differ from preserved loaded runtimes'
    native = json.loads((PACKET / 'project/evidence/native-components.json').read_text())
    settings = native['sanitizer_environment']
    assert settings == {
        'ASAN_OPTIONS': 'detect_leaks=0:detect_stack_use_after_return=0',
        'UBSAN_OPTIONS': 'halt_on_error=1:print_stacktrace=1',
    }
    environment = dict(os.environ)
    removed_keys = []
    for name in list(environment):
        if name.startswith(('CMOTIVE_', 'LD_', 'DYLD_')) or name in {'LSAN_OPTIONS', 'TSAN_OPTIONS'}:
            removed_keys.append(name)
            environment.pop(name)
    environment.update(settings)
    environment['CMOTIVE_TEST_SANITIZER_LIBRARIES'] = json.dumps(pins, sort_keys=True)
    environment['PYTHONUNBUFFERED'] = '1'
    environment['PYTHONDONTWRITEBYTECODE'] = '1'
    command = [sys.executable, '-B', str(PROJECT / 'tests/test_tool_images.py')]
    report = {
        'format': 1, 'status': 'RUNNING',
        'scope': 'One focused copied-snapshot sanitizer relocation diagnostic; not complete qualification',
        'original_snapshot': str(ORIGINAL), 'diagnostic_snapshot': str(PROJECT),
        'command': command, 'cwd': str(PROJECT), 'attempt_count': 1,
        'initial_copy_identical': True, 'only_pre_execution_difference': differences,
        'original_helper_sha256': hashlib.sha256(old_helper).hexdigest(),
        'corrected_helper_sha256': hashlib.sha256(new_helper).hexdigest(),
        'sanitizer_environment': settings, 'sanitizer_runtime_sha256': pins,
        'pin_provenance': 'Initial interrupted sanitizer receipt did not persist pins. Reconstructed with untouched original helper and cc selector; exact path/hash equality checked against preserved pre-correction loader-chain objects.',
        'required_cmotive_test_settings': {'CMOTIVE_TEST_SANITIZER_LIBRARIES': pins},
        'unrelated_environment_keys_removed': sorted(removed_keys),
        'protected_original_file_count': sum(protected(name) for name in original_before),
        'original_failure_log': str(PACKET / 'project/evidence/sanitized-commands-test_tool_images.log'),
        'original_failure_log_sha256': digest(PACKET / 'project/evidence/sanitized-commands-test_tool_images.log'),
    }
    save('result.json', report)
    print('Prepared copied snapshot; exactly one corrected helper difference. Starting the one authorized replay.', flush=True)
    started = time.monotonic()
    with (DEST / 'test_tool_images.log').open('wb') as stream:
        try:
            completed = subprocess.run(command, cwd=PROJECT, env=environment,
                                       stdout=stream, stderr=subprocess.STDOUT, timeout=1200)
            code = completed.returncode
        except subprocess.TimeoutExpired:
            stream.write(b'\nFOCUSED DIAGNOSTIC TIMEOUT after 1200 seconds\n')
            code = 124
    elapsed = time.monotonic() - started
    after = inventory(PROJECT)
    original_after = inventory(ORIGINAL)
    save('diagnostic-after.json', after)
    save('original-after.json', original_after)
    changed_protected = sorted(name for name in set(prepared) | set(after)
                               if protected(name) and prepared.get(name) != after.get(name))
    raw = (DEST / 'test_tool_images.log').read_text(errors='replace')
    counts = re.findall(r'^Ran (\d+) tests? in [\d.]+s$', raw, re.M)
    passed = code == 0 and counts == ['26'] and re.search(r'^OK$', raw, re.M) is not None
    stable = original_before == original_after and not changed_protected and digest(PROJECT / HELPER) == report['corrected_helper_sha256']
    report.update(status='PASS' if passed and stable else 'FAIL', exit=code,
                  elapsed_seconds=round(elapsed, 3), raw_test_counts=counts,
                  expected_test_count=26, raw_output_sha256=digest(DEST / 'test_tool_images.log'),
                  original_snapshot_unchanged=original_before == original_after,
                  protected_files_unchanged=not changed_protected, changed_protected_files=changed_protected,
                  corrected_helper_unchanged=digest(PROJECT / HELPER) == report['corrected_helper_sha256'],
                  complete_qualification_claimed=False)
    save('result.json', report)
    print(json.dumps({key: report[key] for key in ('status', 'exit', 'elapsed_seconds', 'raw_test_counts',
          'original_snapshot_unchanged', 'protected_files_unchanged', 'corrected_helper_unchanged')}, indent=2), flush=True)
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
