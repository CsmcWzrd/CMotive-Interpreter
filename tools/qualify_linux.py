#!/usr/bin/env python3
"""Run the full implemented-scope Linux suite and bind evidence to this build.

This receipt qualifies the executed Linux profile, including bytecode command
frontends. It does not certify other hosts or complete upstream VM safety.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

from release_gate import source_fingerprint, test_fingerprint, current_binary_hashes
from qualify_native import save_receipt

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'evidence'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identities():
    return current_binary_hashes()

def run(name, args):
    started = time.monotonic()
    log = EVIDENCE / (name + '.log')
    env = dict(os.environ, PYTHONUNBUFFERED='1')
    for key in list(env):
        if key.startswith('CMOTIVE_') or key in {'LD_PRELOAD', 'LD_LIBRARY_PATH'}:
            env.pop(key, None)
    # Two complete dependency/runtime source builds need a larger budget than
    # ordinary suites. Each child build also has its own bounded deadline.
    timeout = 9000 if name == 'clean-build' else 2400
    with log.open('wb') as output:
        try:
            result = subprocess.run(args, cwd=ROOT, env=env, stdout=output,
                                    stderr=subprocess.STDOUT, timeout=timeout)
            code = result.returncode
        except subprocess.TimeoutExpired:
            output.write(('\nQUALIFICATION TIMEOUT: '+str(timeout)+' seconds\n').encode())
            code = 124
    row = {'name': name, 'command': args, 'exit': code,
           'status': 'PASS' if code == 0 else 'FAIL',
           'elapsed_seconds': round(time.monotonic() - started, 3),
           'log': str(log.relative_to(ROOT)), 'log_sha256': digest(log)}
    print(name + ': ' + row['status'], flush=True)
    return row


def main():
    if (platform.system(), platform.machine()) != ('Linux', 'x86_64'):
        raise SystemExit('This qualification runner is explicitly for Linux x86_64.')
    EVIDENCE.mkdir(exist_ok=True)
    source_before, tests_before, binaries_before = source_fingerprint(), test_fingerprint(), identities()
    save_receipt(EVIDENCE/'native-Linux-x86_64.json', {
        'status': 'RUNNING', 'source_fingerprint': source_before,
        'test_fingerprint': tests_before, 'binary_sha256': binaries_before,
        'build_identity_unchanged': False, 'test_identity_unchanged': False,
    })
    jobs = [
        ('integration', [sys.executable, 'tests/test_integration.py']),
        ('driver-hardening', [sys.executable, 'tests/test_driver_hardening.py']),
        ('compiler-semantics', [sys.executable, 'tests/test_compiler_semantics.py']),
        ('preprocessor', [sys.executable, 'tests/test_preprocessor.py']),
        ('exz-independent', [sys.executable, 'tests/test_exz.py']),
        ('numeric-edges', [sys.executable, 'tests/test_numeric_edges.py']),
        ('original-preprocessor-replay', [sys.executable, 'tests/replay_original_preprocessor.py']),
        ('original-semantic-probes', [sys.executable, 'tests/test_original_conformance.py']),
        ('original-language-replay', [sys.executable, 'tests/replay_original_language.py']),
        ('original-examples-inventory', [sys.executable, 'tests/inventory_original_examples.py']),
        ('distribution-tools', [sys.executable, 'tests/test_distribution_tools.py']),
        ('release-evidence', [sys.executable, 'tests/test_release_evidence.py']),
        ('tool-images', [sys.executable, 'tests/test_tool_images.py']),
        ('language-completion', [sys.executable, 'tests/test_language_completion.py']),
        ('class-value-arrays', [sys.executable, 'tests/test_class_value_arrays.py']),
        ('legacy-compatibility', [sys.executable, 'tests/test_legacy_compatibility.py']),
        ('array-value-models', [sys.executable, 'tests/test_array_value_models.py']),
        ('formatted-output', [sys.executable, 'tests/test_formatted_output.py']),
        ('format-library', [sys.executable, 'tests/test_format_library.py']),
        ('runtime-diagnostics', [sys.executable, 'tests/test_runtime_diagnostics.py']),
        ('sorting-diagnostic', [sys.executable, 'tests/test_sorting_diagnostic.py']),
        ('provider-imap-evidence', [sys.executable, 'tests/test_provider_imap_evidence.py']),
        ('provider-build-records', [sys.executable, 'tests/test_provider_build_records.py']),
        ('adapter-bindings', [sys.executable, 'tests/test_adapter_bindings.py']),
        ('apache-backend', [sys.executable, 'tests/test_apache_backend.py']),
        ('network-backend', [sys.executable, 'tools/qualify_network.py']),
        ('native-evidence', [sys.executable, 'tests/test_native_evidence.py']),
        ('sys-stdlib', [sys.executable, 'tests/test_sys_stdlib.py']),
        ('sys-stl', [sys.executable, 'tests/test_sys_stl.py']),
        ('sys-compatibility', [sys.executable, 'tests/test_sys_compatibility.py']),
        ('sys-extended', [sys.executable, 'tests/test_sys_extended.py']),
        ('main-arguments', [sys.executable, 'tests/test_main_arguments.py']),
        ('parrot-patches', [sys.executable, 'tests/test_parrot_patches.py']),
        ('native-components', [sys.executable, 'tools/qualify_native_components.py']),
        ('stdlib-replay', [sys.executable, 'tests/test_stdlib_replay.py']),
    ]
    # Each suite uses separate temporary/generated files. Two workers bound
    # CPU and memory pressure while keeping the longer reference replay useful.
    started = time.monotonic()
    results = []
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(run, name, args) for name, args in jobs]
        for future in as_completed(futures):
            results.append(future.result())
    # Large generated model programs keep their existing per-command deadlines.
    # Compile them after native instrumentation work has finished so the two
    # CPU-intensive workloads do not compete within this qualification run.
    results.append(run('stdlib-models', [sys.executable, 'tests/test_stdlib_models.py']))
    # This runner consumes the fully instrumented SDK produced and pinned by
    # native-components. Keep that dependency sequential, not a parallel job.
    results.append(run('sanitized-commands', [sys.executable, 'tools/qualify_sanitized_commands.py']))
    results.append(run('clean-build', [sys.executable, 'tools/check_clean_build.py']))
    stable = source_before == source_fingerprint() and binaries_before == identities()
    tests_stable = tests_before == test_fingerprint()
    ok = stable and tests_stable and all(row['exit'] == 0 for row in results)
    report = {
        'status': 'PASS' if ok else 'FAIL', 'scope': 'implemented interpreter profile',
        'source_fingerprint': source_before, 'build_identity_unchanged': stable,
        'test_fingerprint': tests_before, 'test_identity_unchanged': tests_stable,
        'binary_sha256': binaries_before,
        'host': {'system': platform.system(), 'release': platform.release(),
                 'machine': platform.machine(), 'libc': list(platform.libc_ver())},
        'test_python': platform.python_version(),
        'elapsed_seconds': round(time.monotonic() - started, 3),
        'suites': sorted(results, key=lambda row: row['name']),
        'limitations': ['Supplied original-source replay is covered; it is not a proof of every possible language program.',
                       'No Windows, macOS or ARM execution is implied.',
                       'Does not replace upstream VM lifetime/race qualification.',
                       'Distribution relocation is reported separately.'],
    }
    save_receipt(EVIDENCE / 'native-Linux-x86_64.json', report)
    print('Linux implemented-scope qualification: ' + report['status'])
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
