#!/usr/bin/env python3
"""Read-only storage projection from already built equivalent dependency files."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
import zlib

sys.dont_write_bytecode = True
ROOT = Path('/workspace/scratch/59e80f5ccddf/cmotive-interpreter')
WORK = ROOT.parent / 'network-dependency-work'
OUTPUT = WORK / 'retention-review'
spec = importlib.util.spec_from_file_location('retention_size_review', ROOT / 'RETAIN-QUALIFICATION-EVIDENCE.py')
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def regular_paths(root):
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = [n for n in dirs if n not in module.IGNORED_DIRS]
        for name in names:
            path = Path(current) / name
            if path.is_file() and not name.endswith(('.pyc', '.pyo')):
                yield path


def compress_file(path):
    compressor = zlib.compressobj(level=9, wbits=-15)
    size = packed = 0
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            size += len(chunk)
            packed += len(compressor.compress(chunk))
    packed += len(compressor.flush())
    return size, packed


def main():
    start = time.monotonic()
    groups = {}
    groups['dependency_sources'] = [p for name in json.loads((ROOT / '3rd_party/lock.json').read_text())['build_order']
        for directory in (ROOT / '3rd_party/sources').glob('sqlite-*') if name == 'sqlite' for p in regular_paths(directory)]
    for directory in (WORK / 'sources').iterdir():
        if directory.is_dir() and not directory.name.startswith('sqlite-'):
            groups['dependency_sources'].extend(regular_paths(directory))
    groups['dependency_original_archives'] = list(regular_paths(ROOT / '3rd_party/downloads'))
    groups['dependency_build_tools'] = list(regular_paths(ROOT / '3rd_party/tools'))
    groups['dependency_installed_sdk'] = list(regular_paths(ROOT / '3rd_party/install'))
    groups['dependency_relocated_sdk'] = list(regular_paths(ROOT / '3rd_party/install'))
    groups['dependency_other_build_files'] = list(regular_paths(WORK / 'build/libssh'))
    groups['dependency_receipts_logs_notices'] = [p for name in ('provenance', 'logs', 'licenses') for p in regular_paths(ROOT / '3rd_party' / name)]
    groups['dependency_test_state'] = list(regular_paths(WORK / 'test-state'))
    groups['old_clean_build_without_dependencies'] = list(regular_paths(ROOT / 'build/clean-build-ep11dwgz/first'))
    canonical, _ = module.inventory(ROOT, {}, [], set(), ROOT / 'RETAIN-QUALIFICATION-EVIDENCE.py')
    groups['canonical_retained_files'] = [v.physical for v in canonical.values()]
    for name in ('native-components-sh2l7bap', 'race-qualification-fr0pw8om', 'sanitized-commands-p7l0aui8'):
        groups[name] = list(regular_paths(ROOT / 'build' / name))
    groups['native_installation_work_current_partial'] = [p for directory in (ROOT / 'build').glob('native-Linux-x86_64-*') for p in regular_paths(directory)]
    # Stable real paths are compressed only once even when projected into
    # multiple snapshots. ZIP nevertheless stores each member separately.
    unique = sorted({p.resolve(strict=True) for paths in groups.values() for p in paths})
    rows = {}
    print(json.dumps({'unique_files':len(unique),'raw_bytes':sum(p.stat().st_size for p in unique)}),flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for index, (path, counts) in enumerate(zip(unique, pool.map(compress_file, unique)), 1):
            rows[path] = counts
            if index % 5000 == 0:
                print('Compressed read-only sample inventory '+str(index)+'/'+str(len(unique)),flush=True)
    result = {'scope':'Projection from existing equivalent builds; neither new fresh build nor completed native qualification is claimed',
              'seconds':round(time.monotonic()-start,3),'groups':{}}
    for name, paths in groups.items():
        counts = [rows[path.resolve(strict=True)] for path in paths]
        result['groups'][name] = {'files':len(paths),'raw_bytes':sum(x[0] for x in counts),'deflate9_payload_bytes':sum(x[1] for x in counts)}
    dependency = [v for n,v in result['groups'].items() if n.startswith('dependency_')]
    result['one_fresh_dependency_build_estimate'] = {key:sum(row[key] for row in dependency) for key in ('files','raw_bytes','deflate9_payload_bytes')}
    (OUTPUT / 'size-projection.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2),flush=True)


if __name__ == '__main__':
    main()
