#!/usr/bin/env python3
"""Create deterministic source and Linux runtime distributions from verified files."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent/'deliverables'
VERSION = '0.9.1-dev'
STAMP = (2026, 12, 16, 0, 0, 0)


def member_path(name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name \
            or any(ord(c) < 32 or ord(c) == 127 for c in name) \
            or any(p in ('', '.', '..') for p in name.split('/')):
        raise ValueError('unsafe package member path: ' + repr(name))
    rel = PurePosixPath(name)
    if rel.is_absolute() or rel.as_posix() != name:
        raise ValueError('noncanonical package member path')
    return rel


def file_identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def read_member(path):
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('package input must be a regular file: ' + str(path))
    path.resolve(strict=True).relative_to(ROOT.resolve())
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as source:
        opened = os.fstat(source.fileno())
        if file_identity(opened) != file_identity(before) or not stat.S_ISREG(opened.st_mode):
            raise ValueError('package input changed while opening: ' + str(path))
        data = source.read()
        after = os.fstat(source.fileno())
    if file_identity(after) != file_identity(before) or len(data) != before.st_size:
        raise ValueError('package input changed while reading: ' + str(path))
    return data, before


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.tmp-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def prepare_readiness():
    from release_gate import evaluate, evidence_freshness_errors
    errors = evidence_freshness_errors()
    if errors:
        raise ValueError('packaging requires fresh executed evidence: ' + '; '.join(errors))
    report = evaluate()
    if report.get('evidence_fresh') is not True:
        raise ValueError('release gate did not establish fresh executed evidence')
    # Substantive NOT_GA gaps remain visible; packaging cannot promote them.
    atomic_write(ROOT/'PRODUCTION-READINESS.json', (json.dumps(report, indent=2) + '\n').encode())
    return report


def readiness_unchanged(report):
    from release_gate import evaluate, evidence_freshness_errors
    errors = evidence_freshness_errors()
    if errors or evaluate() != report:
        raise ValueError('qualification evidence changed while packaging: ' + '; '.join(errors))


def write_zip(path, members, prefix, before_publish=None):
    path = Path(path)
    if len(member_path(prefix).parts) != 1:
        raise ValueError('release prefix must be one path component')
    names = list(members)
    if len(names) != len(set(names)):
        raise ValueError('duplicate package member')
    sources = {}
    # Finish preflight before touching a previous deliverable or opening a stage.
    for rel in sorted(names):
        member_path(rel)
        if rel == 'SHA256SUMS.txt':
            raise ValueError('manifest filename is reserved')
        source = ROOT/rel
        source.resolve(strict=True).relative_to(ROOT.resolve())
        st = source.lstat()
        if not stat.S_ISREG(st.st_mode):
            raise ValueError('package input is not a regular file: ' + rel)
        sources[rel] = (source, file_identity(st))
    if not sources:
        raise ValueError('empty release package')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.tmp-', dir=path.parent)
    os.close(fd)
    hashes = []
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for rel, (source, expected) in sources.items():
                data, state = read_member(source)
                if file_identity(state) != expected:
                    raise ValueError('package input changed after preflight: ' + rel)
                info = zipfile.ZipInfo(prefix+'/'+rel, STAMP)
                info.create_system = 3
                mode = 0o755 if state.st_mode & stat.S_IXUSR or rel.startswith('bin/') else 0o644
                info.external_attr = (stat.S_IFREG | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data, compresslevel=9)
                hashes.append(hashlib.sha256(data).hexdigest()+'  '+rel)
            info = zipfile.ZipInfo(prefix+'/SHA256SUMS.txt', STAMP)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, '\n'.join(hashes)+'\n', compresslevel=9)
        with zipfile.ZipFile(temporary) as z:
            if z.testzip() is not None:
                raise RuntimeError('archive integrity failure')
        for rel, (source, expected) in sources.items():
            if file_identity(source.lstat()) != expected:
                raise ValueError('package input changed during staging: ' + rel)
        if before_publish is not None:
            before_publish()
        with open(temporary, 'rb') as staged:
            os.fsync(staged.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def fixture_source_members():
    fixtures = ROOT/'tests/fixtures'
    return [str(p.relative_to(ROOT)) for p in fixtures.rglob('*')
            if p.is_file() and p.suffix not in {'.pyc', '.pyo'}
            and '__pycache__' not in p.relative_to(fixtures).parts[:-1]]


def main():
    OUT.mkdir(exist_ok=True)
    readiness = prepare_readiness()
    top = ['README.md','LICENSE','THIRD-PARTY-NOTICES.md','Makefile','CMakeLists.txt','CMakePresets.json',
           'PRODUCTION-READINESS.json','VERIFICATION.md','ITERATIONS.json']
    for name in top + ['vendor/parrot-runtime-patches.json', 'tools/apply_parrot_patches.pl',
                       'docs/PARROT-MODIFICATIONS.md', 'docs/TEST-SCENARIOS.md']:
        if not (ROOT/name).is_file():
            raise RuntimeError('missing required deliverable: '+name)
    source = list(top)
    for directory in ['src','docs','licenses','tools','evidence']:
        source += [str(p.relative_to(ROOT)) for p in (ROOT/directory).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    source += [str(p.relative_to(ROOT)) for p in (ROOT/'tests').glob('*') if p.is_file() and p.suffix in ['.c','.py']]
    source += fixture_source_members()
    from native_evidence import phase2_product_inputs, phase2_test_inputs, windows_layout_inputs
    phase2_source = [str(p.relative_to(ROOT)) for p in phase2_product_inputs(ROOT)]
    source += phase2_source
    source += [p.relative_to(ROOT).as_posix() for p in windows_layout_inputs(ROOT)]
    source += [str(p.relative_to(ROOT)) for p in phase2_test_inputs(ROOT)]
    source += [str(p.relative_to(ROOT)) for p in (ROOT/'vendor').glob('*.zip')]
    source += [str(p.relative_to(ROOT)) for p in (ROOT/'vendor').glob('*.patch')]
    source += ['vendor/parrot-runtime-patches.json']
    source += [str(p.relative_to(ROOT)) for p in (ROOT/'stdlib').rglob('*') if p.is_file() and p.suffix!='.exz']
    source += [str(p.relative_to(ROOT)) for p in (ROOT/'examples').glob('*') if p.is_file() and p.suffix!='.exz']
    numbered_sources = [p.relative_to(ROOT).as_posix() for p in (ROOT/'examples/numbered').rglob('*') if p.is_file()]
    source += numbered_sources
    runtime = ['README.md','LICENSE','THIRD-PARTY-NOTICES.md','VERIFICATION.md','PRODUCTION-READINESS.json',
               'ITERATIONS.json','bin/CMotive','bin/CMotiveBCC','lib/libparrot.so.8.2.0',
               'libexec/CMotive.exz','libexec/CMotiveBCC.exz','stdlib/CMotiveAndObjective.exz',
               'stdlib/Sys.exz','stdlib/SysSTL.exz']
    runtime += [str(p.relative_to(ROOT)) for p in (ROOT/'licenses').glob('*') if p.is_file()]
    runtime += [str(p.relative_to(ROOT)) for p in (ROOT/'stdlib').rglob('*')
                if p.is_file() and p.suffix.upper() in {'.HMOT', '.HMTV', '.CMOT', '.CMTV', '.JSON', '.MD'}]
    runtime += [str(p.relative_to(ROOT)) for p in (ROOT/'examples').glob('*') if p.is_file()]
    runtime += numbered_sources
    # Complete corresponding Parrot source travels with the runtime distribution.
    runtime += ['vendor/parrot-source-8.2.0.zip','tools/build_parrot.sh',
                'tools/apply_parrot_patches.pl','vendor/parrot-runtime-patches.json']
    runtime += [str(p.relative_to(ROOT)) for p in (ROOT/'vendor').glob('*.zip')
                if p.name != 'parrot-source-8.2.0.zip']
    runtime += [str(p.relative_to(ROOT)) for p in (ROOT/'docs').glob('*') if p.is_file() and p.suffix in {'.md', '.json', '.csv'}]
    runtime += [str(p.relative_to(ROOT)) for p in (ROOT/'vendor').glob('*.patch')]
    # Corresponding sources, retained notices and portable build recipes travel
    # with both distributions, including the replaceable LGPL SSH library.
    third_party = []
    base = ROOT/'3rd_party'
    third_party += [str(p.relative_to(ROOT)) for p in base.glob('*') if p.is_file()]
    for directory in ('downloads', 'licenses', 'provenance', 'logs', 'source-verification'):
        third_party += [str(p.relative_to(ROOT)) for p in (base/directory).rglob('*') if p.is_file()]
    source += third_party
    source += [str(p.relative_to(ROOT)) for p in (base/'test-downloads').rglob('*') if p.is_file()]
    runtime += third_party
    runtime += phase2_source
    runtime += [str(p.relative_to(ROOT)) for p in (ROOT/'3rd_party/apache/install').rglob('*')
                if p.is_file() and not p.is_symlink()]
    runtime += ['apache/mod_cmotive.so']
    runtime += [str(p.relative_to(ROOT)) for p in (base/'install').rglob('*') if p.is_file() and not p.is_symlink()]
    paths=[]
    for kind,members in [('source',source),('linux-x86_64',runtime)]:
        path=OUT/f'CMotive-Interpreter-{VERSION}-{kind}.zip'
        write_zip(path,members,f'CMotive-Interpreter-{VERSION}',
                  before_publish=lambda: readiness_unchanged(readiness))
        paths.append(path)
    sums=[]
    for p in paths:
        digest=hashlib.sha256(p.read_bytes()).hexdigest()
        sums.append(digest+'  '+p.name)
        print(json.dumps({'file':str(p),'size_bytes':p.stat().st_size,'sha256':digest}))
    atomic_write(OUT/'SHA256SUMS.txt', ('\n'.join(sums)+'\n').encode())


if __name__=='__main__':main()
