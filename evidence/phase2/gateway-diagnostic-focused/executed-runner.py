#!/usr/bin/env python3
"""Run the three unchanged focused suites after coordinator-owned rebuilding."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True
PYTHON = '/opt/codex/runtimes/codex-primary-runtime/dependencies/python/bin/python3.12'
AFTER_SHA = '1284dafed08802e66993bd3afc33ff3569fdc85694ea02060c4f34d4438cf9a1'
MESSAGE = b'host service requires a bounded managed array from a live managed allocation'
SUITES = [('web', 'tests/test_web_backend.py', 14),
          ('compiler-semantics', 'tests/test_compiler_semantics.py', 44),
          ('xml', 'tests/test_xml.py', 24)]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root, output = args.project.resolve(), args.output.resolve()
    require(not output.exists(), 'Fresh focused-validation output directory required')
    require(sha(root / 'src/host_bridge.c') == AFTER_SHA, 'Canonical gateway candidate is not applied')
    review = json.loads(Path(__file__).with_name('review.json').read_text())
    for _, relative, _ in SUITES:
        require(sha(root / relative) == review['unchanged_test_sha256'][relative],
                'Focused test source changed: ' + relative)
    build_path = root / 'evidence/phase2/product-build-20261215T111858185528Z/receipt.json'
    build = json.loads(build_path.read_text())
    require(build['status'] == 'PASS' and build['source_and_sdk_identity_unchanged'] is True,
            'Canonical product build receipt is not a closed PASS')
    require(build['input_sha256']['src/host_bridge.c'] == AFTER_SHA,
            'Canonical product build used a different gateway source')
    for relative in ('bin/CMotive', 'bin/CMotiveBCC'):
        require(sha(root / relative) == build['product_sha256'][relative],
                'Command differs from the closed product build: ' + relative)
    sys.path.insert(0, str(root / 'tools'))
    import release_gate
    import network_build

    def identities():
        return {'source_fingerprint': release_gate.source_fingerprint(),
                'test_fingerprint': release_gate.test_fingerprint(),
                'binary_sha256': release_gate.current_binary_hashes(),
                'sdk_manifest': network_build.sdk_manifest(root)}

    before = identities()
    output.mkdir(parents=True)
    report = {'format': 1, 'status': 'RUNNING',
              'scope': 'Three unchanged focused suites after one gateway diagnostic literal correction; not full qualification',
              'started_utc': datetime.now(timezone.utc).isoformat(),
              'runner_sha256': sha(Path(__file__)), 'cwd': str(root),
              'gateway_source_sha256': AFTER_SHA, 'canonical_build_receipt_sha256': sha(build_path),
              'identities_before': before,
              'expected_methods': sum(count for _, _, count in SUITES), 'suites': []}

    def save():
        target = output / 'result.json'
        temporary = output / 'result.json.tmp'
        temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
        os.replace(temporary, target)

    save()
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
    for key in list(environment):
        if key.startswith('CMOTIVE_') or key in {'LD_PRELOAD', 'LD_LIBRARY_PATH'}:
            environment.pop(key, None)
    try:
        for name, relative, expected in SUITES:
            argv = [PYTHON, '-B', relative]
            log = output / (name + '.log')
            started = time.monotonic()
            with log.open('xb') as stream:
                try:
                    result = subprocess.run(argv, cwd=root, env=environment,
                                            stdout=stream, stderr=subprocess.STDOUT, timeout=600)
                    code = result.returncode
                except subprocess.TimeoutExpired:
                    stream.write(b'\nFOCUSED SUITE TIMEOUT: 600 seconds\n')
                    code = 124
            text = log.read_text(errors='replace')
            counts = re.findall(r'^Ran ([0-9]+) tests? in [0-9.]+s$', text, re.MULTILINE)
            exact_count = len(counts) == 1 and int(counts[0]) == expected
            ok = code == 0 and exact_count and re.search(r'^OK\s*$', text, re.MULTILINE) is not None
            row = {'name': name, 'argv': argv, 'exit_code': code,
                   'status': 'PASS' if ok else 'FAIL', 'expected_methods': expected,
                   'observed_method_counts': [int(value) for value in counts],
                   'seconds': time.monotonic() - started, 'timeout_seconds': 600,
                   'test_source_sha256': sha(root / relative),
                   'log': log.name, 'log_sha256': sha(log)}
            report['suites'].append(row)
            save()
            print(name + ': ' + row['status'], flush=True)
        after = identities()
        report['identities_after'] = after
        report['identities_unchanged'] = before == after
        report['status'] = 'PASS' if before == after and all(row['status'] == 'PASS' for row in report['suites']) else 'FAIL'
    except BaseException as error:
        report.update(status='FAIL', error=repr(error))
        raise
    finally:
        report['finished_utc'] = datetime.now(timezone.utc).isoformat()
        save()
    print(report['status'] + ': ' + str(output / 'result.json'), flush=True)
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
