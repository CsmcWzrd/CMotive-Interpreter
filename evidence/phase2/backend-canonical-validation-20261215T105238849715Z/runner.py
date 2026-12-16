#!/usr/bin/env python3
"""Record focused current-command regression execution without gate promotion."""
import ast
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path('/workspace/scratch/91d2091f9332/cmotive-phase2')
sys.path.insert(0, str(ROOT / 'tools'))
from release_gate import source_fingerprint, test_fingerprint, current_binary_hashes

stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
work = ROOT / 'evidence/phase2' / ('backend-canonical-validation-' + stamp)
work.mkdir()
(work / 'runner.py').write_bytes(Path(__file__).read_bytes())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
before = {'source': source_fingerprint(), 'tests': test_fingerprint(), 'binaries': current_binary_hashes()}
report = {'status': 'RUNNING', 'scope': 'Focused compiler and XML suites against rebuilt canonical enabled commands', 'production_ready': False, 'before': before, 'commands': [], 'helper_sha256': sha(Path(__file__))}
environment = os.environ.copy()
for key in list(environment):
    if key.startswith(('CMOTIVE_', 'DYLD_')) or key in {'LD_LIBRARY_PATH', 'LD_PRELOAD', 'LD_AUDIT', 'ASAN_OPTIONS', 'UBSAN_OPTIONS', 'TSAN_OPTIONS', 'LSAN_OPTIONS'}:
        environment.pop(key, None)
environment['PYTHONDONTWRITEBYTECODE'] = '1'
def save():
    (work / 'receipt.json').write_text(json.dumps(report, indent=2) + '\n')
save()
try:
    for name in ('test_compiler_semantics.py', 'test_xml.py'):
        script = ROOT / 'tests' / name
        tree = ast.parse(script.read_text())
        expected = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test_') for c in tree.body if isinstance(c, ast.ClassDef) for n in c.body)
        log = work / (name.removesuffix('.py') + '.log')
        argv = [sys.executable, '-B', str(script)]
        started = time.monotonic()
        with log.open('wb') as output:
            result = subprocess.run(argv, cwd=ROOT, env=environment, stdout=output, stderr=subprocess.STDOUT, timeout=600)
        text = log.read_text(errors='replace')
        counts = re.findall(r'^Ran (\d+) tests? in ', text, re.M)
        good = result.returncode == 0 and counts and int(counts[-1]) == expected and text.rstrip().endswith('OK')
        report['commands'].append({'name': name, 'argv': argv, 'exit': result.returncode, 'status': 'PASS' if good else 'FAIL', 'expected_methods': expected, 'observed_methods': int(counts[-1]) if counts else None, 'seconds': round(time.monotonic()-started,3), 'timeout_seconds': 600, 'log': log.relative_to(ROOT).as_posix(), 'log_sha256': sha(log)})
        save()
        print(name + ': ' + ('PASS' if good else 'FAIL'), flush=True)
        if not good:
            raise RuntimeError('Focused suite failed: ' + name)
    report['after'] = {'source': source_fingerprint(), 'tests': test_fingerprint(), 'binaries': current_binary_hashes()}
    report['identities_unchanged'] = report['before'] == report['after']
    if not report['identities_unchanged']:
        raise RuntimeError('Current inputs changed during focused execution')
    report['status'] = 'PASS'
except BaseException as error:
    report['status'] = 'FAIL'
    report['error'] = str(error)
    raise
finally:
    save()
    print(str(work / 'receipt.json'), flush=True)
