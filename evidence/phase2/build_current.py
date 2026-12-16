#!/usr/bin/env python3
"""Retain the ordinary current-product build before separate qualification."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs():
    paths = []
    for name in ('src', 'stdlib', 'examples'):
        paths += [p for p in (ROOT/name).rglob('*') if p.is_file() and
                  p.suffix.lower() in {'.c', '.h', '.def', '.inc', '.cmot', '.cmtv', '.hmot', '.hmtv'}]
    paths += [ROOT/'Makefile', ROOT/'tools/build_examples.sh']
    paths += [p for p in (ROOT/'3rd_party/install').rglob('*') if p.is_file()]
    return {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(set(paths))}


def main():
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    work = ROOT/'evidence/phase2'/('product-build-' + stamp)
    work.mkdir()
    receipt = work/'receipt.json'
    environment = os.environ.copy()
    removed = {'LD_LIBRARY_PATH', 'LD_PRELOAD', 'LD_AUDIT', 'LIBRARY_PATH',
               'CPATH', 'C_INCLUDE_PATH', 'CPLUS_INCLUDE_PATH', 'CC', 'CFLAGS',
               'CPPFLAGS', 'LDFLAGS', 'LDLIBS', 'MAKEFLAGS', 'MAKEOVERRIDES',
               'ASAN_OPTIONS', 'UBSAN_OPTIONS', 'LSAN_OPTIONS', 'TSAN_OPTIONS'}
    cleared = []
    for key in list(environment):
        if key in removed or key.startswith(('CMOTIVE_', 'DYLD_')):
            cleared.append(key); environment.pop(key)
    environment['CMOTIVE_NETWORK'] = '1'
    report = {'format': 1, 'status': 'RUNNING', 'profile': 'ordinary provider-enabled Linux product build',
              'production_qualification_implied': False, 'commands': [], 'input_sha256': inputs(),
              'cleared_environment_keys': sorted(cleared),
              'source_and_sdk_identity_unchanged': False}
    def save():
        receipt.write_text(json.dumps(report, indent=2) + '\n')
    save()
    options = ['CMOTIVE_NETWORK=1', 'CMOTIVE_NETWORK_PREFIX=' + str(ROOT/'3rd_party/install')]
    commands = [('commands-and-images', ['make', '-j2', *options], 900),
                ('standard-libraries', ['make', 'stdlib', *options], 600),
                ('examples', ['sh', 'tools/build_examples.sh'], 600)]
    for name, argv, timeout in commands:
        log = work/(name + '.log')
        begin = time.monotonic()
        with log.open('wb') as stream:
            try:
                result = subprocess.run(argv, cwd=ROOT, env=environment, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
                code = result.returncode
            except subprocess.TimeoutExpired:
                stream.write(b'\nCURRENT PRODUCT BUILD TIMEOUT\n'); code = 124
        report['commands'].append({'name': name, 'argv': argv, 'timeout_seconds': timeout,
                                   'exit': code, 'seconds': round(time.monotonic()-begin,3),
                                   'log': log.relative_to(ROOT).as_posix(), 'log_sha256': digest(log)})
        if code:
            report['status'] = 'FAIL'; save(); print(str(receipt), flush=True); return 1
        save(); print(name + ': PASS', flush=True)
    report['source_and_sdk_identity_unchanged'] = report['input_sha256'] == inputs()
    products = [p for directory in ('bin','lib','libexec','stdlib','examples')
                for p in (ROOT/directory).glob('*') if p.is_file() and
                (directory in {'bin','lib','libexec'} or p.suffix == '.exz')]
    report['product_sha256'] = {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(products)}
    report['status'] = 'PASS' if report['source_and_sdk_identity_unchanged'] else 'FAIL'
    save(); print(str(receipt), flush=True)
    return 0 if report['status']=='PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
