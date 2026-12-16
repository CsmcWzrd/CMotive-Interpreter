#!/usr/bin/env python3
"""Bounded selector-only check; never imports or executes the race qualifier."""
import ast
import hashlib
import json
from pathlib import Path
import tempfile

BASE = Path('/workspace/scratch/59e80f5ccddf')
ROOT = BASE / 'cmotive-interpreter'
OUT = BASE / 'recovery/fixture-cache-selection-alignment'
BEFORE = OUT / 'before/tools/qualify_race.py'
CURRENT = ROOT / 'tools/qualify_race.py'
EXPECTED = {'peer.py', 'data.bin', 'upper.PYC', 'upper.PYO', 'literal/__pycache__',
            '__pycache__-data/value.bin', 'prefix__pycache__/value.bin',
            '__PYCACHE__/value.bin', 'nested/peer.py', 'nested/cache.pyc.bin'}
EXCLUDED = {'peer.pyc', 'peer.pyo', 'nested/peer.pyc', 'nested/peer.pyo',
            'nested/__pycache__/peer.py', 'nested/__pycache__/deep/data.bin',
            'other/__pycache__/upper.PYC'}


def selector(path):
    source = path.read_text()
    tree = ast.parse(source)
    choices = [node for node in ast.walk(tree) if isinstance(node, ast.ListComp)
               and any(isinstance(value, ast.Constant) and value.value == 'tests/fixtures'
                       for value in ast.walk(node))]
    assert len(choices) == 1, 'Expected one actual fixture selection expression'
    return compile(ast.Expression(choices[0]), str(path), 'eval'), ast.get_source_segment(source, choices[0])


def selected(code, root):
    return {path.relative_to(root / 'tests/fixtures').as_posix()
            for path in eval(code, {'ROOT': root, '__builtins__': {}})}


def main():
    old, old_text = selector(BEFORE)
    new, new_text = selector(CURRENT)
    original_hash = hashlib.sha256(CURRENT.read_bytes()).hexdigest()
    cases = []
    with tempfile.TemporaryDirectory(prefix='cmotive-race-selector-only-') as temporary:
        for location in ('ordinary/project', 'ancestor/__pycache__/project'):
            root = Path(temporary) / location
            fixtures = root / 'tests/fixtures'
            for name in EXPECTED | EXCLUDED:
                path = fixtures / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'\x00\xff arbitrary fixture data\n')
            before = selected(old, root)
            after = selected(new, root)
            assert after == EXPECTED
            assert before != EXPECTED, 'Historical selector unexpectedly satisfies every boundary control'
            for name in EXCLUDED:
                (fixtures / name).write_bytes(b'regenerated Python cache\n')
            assert selected(new, root) == EXPECTED
            cases.append({'location': location, 'corrected_status': 'PASS',
                          'selected': sorted(after), 'excluded': sorted(EXCLUDED),
                          'historical_missing_inputs': sorted(EXPECTED - before),
                          'historical_extra_inputs': sorted(before - EXPECTED),
                          'cache_byte_regeneration_changes_selection': False})
    assert hashlib.sha256(CURRENT.read_bytes()).hexdigest() == original_hash
    result = {'status': 'PASS', 'scope': 'AST extraction of the actual fixture list comprehension only; no race qualifier, compiler, VM, or sanitizer process executed',
              'case_count': len(cases), 'cases': cases, 'before_selector': old_text,
              'corrected_selector': new_text, 'before_sha256': hashlib.sha256(BEFORE.read_bytes()).hexdigest(),
              'corrected_sha256': original_hash, 'source_unchanged_during_check': True}
    (OUT / 'race-selector-result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'status': result['status'], 'case_count': len(cases), 'source_unchanged_during_check': True}))


if __name__ == '__main__':
    main()
