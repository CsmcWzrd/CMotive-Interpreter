"""Read-only scheduling comparison; does not execute product tests."""
from pathlib import Path
import ast
import difflib
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
PACKET = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'tools'))
import release_gate


def inventory(text):
    tree = ast.parse(text)
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    jobs = next(n.value for n in main.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'jobs' for t in n.targets))
    pooled = [(n.elts[0].value, ast.dump(n.elts[1], include_attributes=False)) for n in jobs.elts]
    serial = []
    for node in ast.walk(main):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == 'run' and isinstance(node.args[0], ast.Constant)):
            serial.append((node.args[0].value, ast.dump(node.args[1], include_attributes=False)))
    runner = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'run')
    return pooled, serial, ast.dump(runner, include_attributes=False)


before = (PACKET / 'qualify_linux.before.py').read_text()
after = (ROOT / 'tools/qualify_linux.py').read_text()
old_pool, old_serial, old_runner = inventory(before)
new_pool, new_serial, new_runner = inventory(after)
old_all, new_all = sorted(old_pool + old_serial), sorted(new_pool + new_serial)
if old_all != new_all or len(new_all) != 32 or len(set(n for n, _ in new_all)) != 32:
    raise SystemExit('Suite names/commands changed or are incomplete')
if set(n for n, _ in new_all) != release_gate.REQUIRED_SUITES:
    raise SystemExit('Required release-gate suite inventory differs')
if len(new_pool) != 29 or [n for n, _ in new_serial] != ['stdlib-models', 'sanitized-commands', 'clean-build']:
    raise SystemExit('Unexpected serial scheduling order')
if old_runner != new_runner:
    raise SystemExit('Command runner, environment or outer timeout changed')
model_tree = ast.parse((ROOT / 'tests/test_stdlib_models.py').read_text())
budgets = [kw.value.value for node in ast.walk(model_tree)
           if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'run_command'
           for kw in node.keywords if kw.arg == 'timeout' and isinstance(kw.value, ast.Constant)]
if budgets != [90, 90]:
    raise SystemExit('Model command deadlines changed')
previous = json.loads((PACKET / 'before-identities.json').read_text())
current = {'source': release_gate.source_fingerprint(), 'tests': release_gate.test_fingerprint(),
           'binaries': release_gate.current_binary_hashes()}
if current['source'] != previous['source'] or current['binaries'] != previous['binaries']:
    raise SystemExit('Implementation or binary identity changed')
patch = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
              fromfile='before/tools/qualify_linux.py', tofile='after/tools/qualify_linux.py'))
(PACKET / 'scheduling-only.patch').write_text(patch)
(PACKET / 'qualify_linux.after.py').write_text(after)
report = {'status': 'PASS', 'scope': 'Static orchestration inventory; no product runs',
          'product_runs': 0, 'unchanged_commands': 32, 'pooled_jobs': 29,
          'serial_jobs': [n for n, _ in new_serial], 'model_deadlines_seconds': budgets,
          'runner_environment_timeouts_unchanged': True, 'source_and_binaries_unchanged': True,
          'before_test_fingerprint': previous['tests'], 'after_test_fingerprint': current['tests'],
          'after_identities': current,
          'commands': [{'name': n, 'argv_ast': argv} for n, argv in new_all],
          'patch_sha256': hashlib.sha256(patch.encode()).hexdigest()}
(PACKET / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({k: v for k, v in report.items() if k not in {'commands', 'after_identities'}}))
