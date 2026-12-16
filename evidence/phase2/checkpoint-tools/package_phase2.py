#!/usr/bin/env python3
"""Save a measured development checkpoint; this never promotes a release.

The release packager remains gated by fresh complete qualification. This tool
preserves partial work, current products, corresponding sources and raw logs
with explicit exclusions. Every archive member is verified before publication.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tarfile
import tempfile
import time
import zipfile

STAMP = (2026, 12, 15, 0, 0, 0)
EPOCH = 1797292800
VERSION = '0.9.0-dev'
MANIFEST = 'DEVELOPMENT-CHECKPOINT.json'
TOP = {'README.md', 'LICENSE', 'THIRD-PARTY-NOTICES.md', 'Makefile',
       'CMakeLists.txt', 'CMakePresets.json', 'PRODUCTION-READINESS.json',
       'VERIFICATION.md', 'ITERATIONS.json'}
SOURCE_REQUIRED = ('src/compiler.c', 'src/driver.c', 'src/parrot_bridge.c',
                   'src/host_services.c', 'stdlib/CMotiveAndObjective.CMOT',
                   'stdlib/Sys.CMOT', 'stdlib/SysSTL.CMOT', '3rd_party/lock.json',
                   'apache/mod_cmotive.c', 'apache/cmotive_process.c',
                   'apache/build_server.py', 'vendor/parrot-runtime-patches.json')
RUNTIME_REQUIRED = ('bin/CMotive', 'bin/CMotiveBCC', 'lib/libparrot.so.8.2.0',
                    'libexec/CMotive.exz', 'libexec/CMotiveBCC.exz',
                    'stdlib/CMotiveAndObjective.exz', 'stdlib/Sys.exz', 'stdlib/SysSTL.exz',
                    'apache/mod_cmotive.so', '3rd_party/apache/install/bin/httpd',
                    '3rd_party/apache/install/modules/mod_cmotive.so')
PROVIDER_REQUIRED = tuple('3rd_party/install/lib/lib' + name + '.so*' for name in
                         ('curl', 'ssh', 'netsnmp', 'ssl', 'crypto', 'z', 'sqlite3',
                          'xml2', 'pcre2-8', 'icuuc', 'icudata'))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stable_key(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def read_member(root, relative):
    path = root / relative
    before = path.lstat()
    mode = stat.S_IMODE(before.st_mode)
    if path.is_symlink():
        target = os.readlink(path)
        if Path(target).is_absolute():
            raise ValueError('absolute checkpoint symlink: ' + relative)
        path.resolve(strict=True).relative_to(root)
        data = os.fsencode(target)
        row = {'kind': 'symlink', 'target': target, 'bytes': len(data),
               'sha256': sha(data), 'mode': mode}
    elif stat.S_ISREG(before.st_mode):
        path.resolve(strict=True).relative_to(root)
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, 'rb') as stream:
            if stable_key(os.fstat(stream.fileno())) != stable_key(before):
                raise ValueError('checkpoint input changed while opening: ' + relative)
            data = stream.read()
            if stable_key(os.fstat(stream.fileno())) != stable_key(before):
                raise ValueError('checkpoint input changed while reading: ' + relative)
        row = {'kind': 'file', 'bytes': len(data), 'sha256': sha(data), 'mode': mode}
    else:
        raise ValueError('unsupported checkpoint input: ' + relative)
    if stable_key(path.lstat()) != stable_key(before):
        raise ValueError('checkpoint input changed after reading: ' + relative)
    return data, row, stable_key(before)


def selected(name, profile):
    parts = PurePosixPath(name).parts
    if name == MANIFEST or '.git' in parts or '__pycache__' in parts:
        return False
    if parts[0] in {'build', '.pytest_cache'} or name.endswith(('.pyc', '.pyo')):
        return False
    # Configured build trees are separate evidence artifacts. The checkpoint
    # retains the exact ordinary paired Parrot SDK, not discarded instrumented
    # or provider worktrees. These exclusions are recorded in its manifest.
    if name.startswith(('3rd_party/sources/', '3rd_party/build/',
                        '3rd_party/tools/', '3rd_party/apache/sources/',
                        '3rd_party/apache/build/')):
        return False
    if profile == 'checkpoint':
        return True
    if name in TOP or parts[0] in {'docs', 'licenses'}:
        return True
    if profile == 'source':
        if parts[0] in {'src', 'tools', 'tests'}:
            return True
        if parts[0] in {'stdlib', 'examples'}:
            return not name.endswith('.exz')
        if parts[0] == 'apache':
            return Path(name).suffix in {'.c', '.h', '.py', '.json', '.md', '.in', '.conf'} or parts[-1] == 'Makefile'
        if parts[0] == 'vendor':
            return len(parts) == 2 and Path(name).suffix in {'.zip', '.patch', '.json'}
        if parts[0] == '3rd_party':
            return len(parts) == 2 or parts[1] in {'downloads', 'licenses', 'source-verification', 'test-downloads'} or (parts[1] == 'apache' and len(parts)>2 and parts[2] in {'downloads', 'licenses'})
        return False
    if parts[0] in {'bin', 'lib', 'libexec', 'stdlib', 'examples'}:
        return True
    if parts[0] == 'apache':
        return len(parts) == 2 and (Path(name).suffix in {'.c', '.h', '.py', '.json', '.md', '.so'} or parts[-1] == 'Makefile')
    if parts[0] == 'vendor':
        return len(parts) == 2 and Path(name).suffix in {'.zip', '.patch', '.json'}
    if parts[0] == '3rd_party':
        return len(parts) == 2 or parts[1] in {'install', 'downloads', 'licenses', 'source-verification'} or (parts[1] == 'apache' and len(parts)>2 and parts[2] in {'install', 'downloads', 'licenses'})
    return name in {'tools/build_parrot.sh', 'tools/apply_parrot_patches.pl', 'tools/bootstrap.sh'}


def inventory(root, profile):
    names = []
    def scan_error(error):
        raise error
    def enter(name):
        parts = PurePosixPath(name).parts
        if any(part in {'.git', '__pycache__', '.pytest_cache'} for part in parts):
            return False
        if parts[0] == 'build' or name.startswith(('3rd_party/sources', '3rd_party/build',
                '3rd_party/tools', '3rd_party/apache/sources', '3rd_party/apache/build')):
            return False
        if profile == 'checkpoint' or parts[0] in {'docs', 'licenses'}:
            return True
        if parts[0] == 'vendor':
            return len(parts) == 1
        if parts[0] == '3rd_party':
            if len(parts) == 1:
                return True
            allowed = {'downloads', 'licenses', 'source-verification'}
            allowed |= {'test-downloads'} if profile == 'source' else {'install'}
            if parts[1] in allowed:
                return True
            if parts[1] == 'apache':
                return len(parts) == 2 or parts[2] in ({'downloads', 'licenses'} if profile == 'source' else {'install', 'downloads', 'licenses'})
            return False
        if profile == 'source':
            return parts[0] in {'src', 'tools', 'tests', 'stdlib', 'examples', 'apache'}
        if parts[0] == 'tools':
            return len(parts) == 1
        return parts[0] in {'bin', 'lib', 'libexec', 'stdlib', 'examples', 'apache'}
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=scan_error):
        dirs[:] = sorted(d for d in dirs if enter((Path(directory)/d).relative_to(root).as_posix()))
        for directory_name in list(dirs):
            path = Path(directory) / directory_name
            if path.is_symlink():
                files.append(directory_name)
                dirs.remove(directory_name)
        for filename in files:
            name = (Path(directory) / filename).relative_to(root).as_posix()
            if selected(name, profile):
                if any(part in {'.', '..', ''} for part in name.split('/')) or '\\' in name or ':' in name:
                    raise ValueError('noncanonical member: ' + name)
                names.append(name)
    return sorted(names)


def verify(path, kind, prefix, manifest):
    expected = {prefix + '/' + name: row for name, row in manifest['files'].items()}
    expected_manifest = prefix + '/' + MANIFEST
    seen = set()
    if kind == 'zip':
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                if member.filename in seen:
                    raise ValueError('duplicate ZIP member')
                seen.add(member.filename)
                data = archive.read(member)
                if member.filename == expected_manifest:
                    mode = member.external_attr >> 16
                    if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o644:
                        raise ValueError('checkpoint manifest ZIP type/mode differs')
                    if json.loads(data) != manifest:
                        raise ValueError('checkpoint manifest differs')
                    continue
                row = expected[member.filename]
                mode = member.external_attr >> 16
                if stat.S_IMODE(mode) != row['mode'] or stat.S_ISLNK(mode) != (row['kind'] == 'symlink') or (row['kind'] == 'file' and not stat.S_ISREG(mode)):
                    raise ValueError('ZIP mode/type differs: ' + member.filename)
                if len(data) != row['bytes'] or sha(data) != row['sha256']:
                    raise ValueError('ZIP payload differs: ' + member.filename)
    else:
        with tarfile.open(path, 'r:gz') as archive:
            for member in archive:
                if member.name in seen:
                    raise ValueError('duplicate TAR member')
                seen.add(member.name)
                if member.issym():
                    data = os.fsencode(member.linkname)
                elif member.isfile():
                    data = archive.extractfile(member).read()
                else:
                    raise ValueError('unexpected TAR member type')
                if member.name == expected_manifest:
                    if not member.isfile() or member.mode != 0o644:
                        raise ValueError('checkpoint manifest TAR type/mode differs')
                    if json.loads(data) != manifest:
                        raise ValueError('checkpoint manifest differs')
                    continue
                row = expected[member.name]
                if member.mode != row['mode'] or member.issym() != (row['kind'] == 'symlink'):
                    raise ValueError('TAR mode/type differs: ' + member.name)
                if len(data) != row['bytes'] or sha(data) != row['sha256']:
                    raise ValueError('TAR payload differs: ' + member.name)
    if seen != set(expected) | {expected_manifest}:
        raise ValueError('archive member inventory differs')
    return len(seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--profile', choices=['checkpoint', 'source', 'runtime'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--format', choices=['zip', 'tar.gz'], default='zip')
    parser.add_argument('--require-complete', action='store_true',
                        help='Refuse publication when this profile lacks a required payload')
    args = parser.parse_args()
    root, output = args.root.resolve(strict=True), args.output.resolve()
    if output.is_relative_to(root):
        raise ValueError('checkpoint output must be outside its source tree')
    names = inventory(root, args.profile)
    if not names or any(not (root / name).is_file() for name in TOP):
        raise ValueError('required product documentation or source is missing')
    retained = set(names)
    for name in names:
        path = root / name
        if path.is_symlink():
            target = os.readlink(path)
            if Path(target).is_absolute():
                raise ValueError('absolute checkpoint symlink: ' + name)
            # A path such as omitted/../retained still needs omitted to exist
            # during actual extraction-time resolution. Check each directory
            # before lexical normalization can erase that requirement.
            components = list(PurePosixPath(name).parent.parts)
            target_parts = target.split('/')
            for index, component in enumerate(target_parts):
                if not component:
                    raise ValueError('noncanonical checkpoint symlink target: ' + name)
                if component == '..':
                    if not components:
                        raise ValueError('checkpoint symlink escapes root: ' + name)
                    components.pop()
                elif component != '.':
                    components.append(component)
                if index < len(target_parts) - 1:
                    prefix = '/'.join(components)
                    if prefix:
                        directory = root / prefix
                        if directory.is_symlink() or not directory.is_dir() or not any(member.startswith(prefix + '/') for member in names):
                            raise ValueError('checkpoint symlink traverses an unretained directory: ' + name)
            immediate = os.path.normpath(str(path.parent / target))
            relative = Path(immediate).relative_to(root).as_posix()
            if relative not in retained and not any(member.startswith(relative + '/') for member in names):
                raise ValueError('checkpoint symlink target is not retained: ' + name)
    required = list(SOURCE_REQUIRED if args.profile == 'source' else RUNTIME_REQUIRED)
    if args.profile == 'checkpoint':
        required += list(SOURCE_REQUIRED) + ['vendor/parrot-master/include/parrot/config.h',
                                           'vendor/parrot-master/blib/lib/libparrot.so.8.2.0']
    missing = [name for name in required if name not in retained]
    if args.profile != 'source':
        for pattern in PROVIDER_REQUIRED:
            if not any(PurePosixPath(name).match(pattern) for name in names):
                missing.append(pattern)
    if args.require_complete and missing:
        raise ValueError('required checkpoint payloads missing: ' + ', '.join(missing))
    manifest = {
        'format': 2, 'version': VERSION, 'module_abi': 7,
        'status': 'DEVELOPMENT_CHECKPOINT_NOT_PRODUCTION',
        'production_ready': False, 'profile': args.profile,
        'payload_completeness': {'required_missing': missing, 'complete_for_profile': not missing,
                                 'qualification_implied': False},
        'original_project_root': str(root),
        'qualification_policy': 'No gate is bypassed or promoted. Consult the current validation/readiness records. Archive integrity is not functional qualification.',
        'excluded_worktrees': ['build/', '3rd_party/sources/', '3rd_party/build/',
                               '3rd_party/tools/', '3rd_party/apache/sources/', '3rd_party/apache/build/'],
        'recovery': ('Partial progress snapshot; missing required products/source are listed in payload_completeness. ' if missing else 'Required payloads are present for this profile; presence does not qualify execution. ') + 'The complete checkpoint profile includes the paired ordinary configured Parrot SDK and current runtime. Instrumented/provider/native-install worktrees are separate evidence artifacts; retained receipts may require those artifacts or fresh execution after restoration.',
        'files': {},
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=output.name + '.stage-', dir=output.parent)
    os.close(descriptor)
    prefix = 'CMotive-Interpreter-' + VERSION
    identities = {}
    started = time.monotonic()
    try:
        if args.format == 'zip':
            container = zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6)
            def add(name, data, row):
                member = zipfile.ZipInfo(prefix + '/' + name, STAMP)
                member.create_system = 3
                member.external_attr = ((stat.S_IFLNK if row['kind'] == 'symlink' else stat.S_IFREG) | row['mode']) << 16
                member.compress_type = zipfile.ZIP_DEFLATED
                container.writestr(member, data)
            extra = None
            raw = None
        else:
            raw = open(temporary, 'wb')
            extra = gzip.GzipFile(filename='', fileobj=raw, mode='wb', compresslevel=6, mtime=EPOCH)
            container = tarfile.open(fileobj=extra, mode='w')
            def add(name, data, row):
                member = tarfile.TarInfo(prefix + '/' + name)
                member.mode = row['mode']; member.mtime = EPOCH
                if row['kind'] == 'symlink':
                    member.type = tarfile.SYMTYPE; member.linkname = row['target']
                    container.addfile(member)
                else:
                    member.size = len(data); container.addfile(member, io.BytesIO(data))
        try:
            for name in names:
                data, row, identity = read_member(root, name)
                manifest['files'][name] = row; identities[name] = identity
                add(name, data, row)
            data = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode()
            add(MANIFEST, data, {'kind': 'file', 'mode': 0o644})
        finally:
            container.close()
            if extra is not None: extra.close()
            if raw is not None: raw.close()
        count = verify(temporary, args.format, prefix, manifest)
        if inventory(root, args.profile) != names:
            raise ValueError('checkpoint inventory changed while staging')
        for name, identity in identities.items():
            if stable_key((root / name).lstat()) != identity:
                raise ValueError('checkpoint input changed during staging: ' + name)
        with open(temporary, 'rb') as stream:
            os.fsync(stream.fileno())
        os.replace(temporary, output)
        with output.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        report = {'file': str(output), 'profile': args.profile, 'format': args.format,
                  'status': 'ARCHIVE_INTEGRITY_PASS_NOT_PRODUCTION', 'members': count,
                  'size_bytes': output.stat().st_size,
                  'sha256': digest,
                  'seconds': round(time.monotonic() - started, 3),
                  'source_identity_unchanged': True,
                  'all_payload_hashes_modes_types_verified': True}
        print(json.dumps(report, indent=2))
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


if __name__ == '__main__':
    main()
