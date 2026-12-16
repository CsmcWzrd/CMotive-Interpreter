#!/usr/bin/env python3
"""Verify and execute an extracted runtime ZIP with no developer tools on PATH."""
import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path, PurePosixPath
import platform
import re
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools import native_evidence as native
BLOCK = 4096
MAX_RAW = 64 * 1024 * 1024
MAX_COMPRESSED = MAX_RAW + 1024 * 1024
MAX_RELEASE_BYTES = 512 * 1024 * 1024
MAX_RELEASE_FILES = 20000
ENGINE = b'parrot-8.2-pbc-13.1'.ljust(32, b'\0')
RUNTIME_FILES = frozenset({
    'bin/CMotive', 'bin/CMotiveBCC', 'lib/libparrot.so.8.2.0',
    'libexec/CMotive.exz', 'libexec/CMotiveBCC.exz',
    'stdlib/CMotiveAndObjective.exz', 'stdlib/Sys.exz', 'stdlib/SysSTL.exz',
    'vendor/parrot-source-8.2.0.zip', 'vendor/parrot-runtime-patches.json',
    'tools/apply_parrot_patches.pl', 'LICENSE', 'THIRD-PARTY-NOTICES.md',
    '3rd_party/lock.json', '3rd_party/build.py', '3rd_party/build_native.py',
    '3rd_party/relocate.py', '3rd_party/runtime-feature-probe.c', '3rd_party/README.md',
    '3rd_party/curl_patch.py', '3rd_party/curl-patches.json', '3rd_party/curl-8.24.0-imap-capability-v2.patch',
    '3rd_party/backend_providers.py', '3rd_party/backend-profiles.json', '3rd_party/backend-feature-probe.c',
    'examples/phase2-backend-demo.CMOT', 'examples/phase2-backend-demo.exz',
    'examples/apache-echo.CMOT', 'examples/apache-echo.exz',
    'apache/mod_cmotive.so', 'apache/mod_cmotive.c', 'apache/cmotive_process.c',
    'apache/dependencies.lock.json', 'apache/build_server.py', 'apache/README.md',
    '3rd_party/apache/install/bin/httpd', '3rd_party/apache/install/modules/mod_cmotive.so',
    '3rd_party/apache/install/modules/mod_mpm_event.so', '3rd_party/apache/install/modules/mod_mpm_worker.so',
})


def require(condition, message):
    # Release validation must remain active with python -O/PYTHONOPTIMIZE.
    if not condition:
        raise ValueError(message)


def safe_relative(name):
    require(isinstance(name, str) and bool(name), 'empty release path')
    require(not any(ord(c) < 32 or ord(c) == 127 for c in name), 'control character in release path')
    require('\\' not in name and ':' not in name, 'unsafe release path')
    parts = name.split('/')
    require(all(part not in ('', '.', '..') for part in parts), 'noncanonical release path')
    path = PurePosixPath(name)
    require(not path.is_absolute() and path.as_posix() == name, 'unsafe release path')
    return path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def extract(path, dest):
    require(not dest.exists() or not any(dest.iterdir()), 'extraction directory must be empty')
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        require(0 < len(entries) <= MAX_RELEASE_FILES, 'invalid release file count')
        require(sum(e.file_size for e in entries) <= MAX_RELEASE_BYTES, 'release extraction size limit')
        prefixes, names, files, planned = set(), set(), set(), []
        for entry in entries:
            rel = safe_relative(entry.filename[:-1] if entry.is_dir() else entry.filename)
            require(str(rel) not in names, 'duplicate archive path')
            names.add(str(rel))
            prefixes.add(rel.parts[0])
            mode = entry.external_attr >> 16
            if entry.is_dir():
                require(stat.S_ISDIR(mode) or mode == 0, 'invalid release directory type')
            else:
                require(len(rel.parts) >= 2 and stat.S_ISREG(mode), 'expected regular release files')
                files.add(str(rel))
            planned.append((entry, rel, mode))
        require(len(prefixes) == 1 and bool(files), 'expected one nonempty release root')
        for _, rel, _ in planned:
            require(not any(str(p) in files for p in rel.parents), 'file/directory path conflict')
        require(z.testzip() is None, 'ZIP integrity check failed')
        for entry, rel, mode in planned:
            target = dest / rel
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as output:
                output.write(z.read(entry))
            target.chmod(mode & 0o777)
    return dest / prefixes.pop()


def verify_manifest(release):
    manifest = release / 'SHA256SUMS.txt'
    require(stat.S_ISREG(manifest.lstat().st_mode), 'manifest must be a regular file')
    expected = {}
    for line in manifest.read_text(encoding='utf-8').splitlines():
        require(bool(re.fullmatch(r'[0-9a-f]{64}  .+', line)), 'malformed SHA256 manifest line')
        digest, name = line.split('  ', 1)
        safe_relative(name)
        require(name != 'SHA256SUMS.txt' and name not in expected, 'duplicate or self-referential manifest path')
        expected[name] = digest
    actual = set()
    for p in release.rglob('*'):
        mode = p.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        require(stat.S_ISREG(mode), 'nonregular file in extracted release')
        name = p.relative_to(release).as_posix()
        if name != 'SHA256SUMS.txt':
            actual.add(name)
    require(bool(expected) and set(expected) == actual,
            'manifest does not cover exactly every release file')
    for name, digest in expected.items():
        require(sha((release / name).read_bytes()) == digest, 'release hash mismatch: ' + name)
    return expected


def check_exz(path):
    data = path.read_bytes()
    require(0 < len(data) <= MAX_COMPRESSED and len(data) % BLOCK == 0, 'invalid EXZ physical length')
    require(data[:8] == b'\xfd7zXZ\x00\x00\x04', 'expected one XZ CRC64 stream')
    try:
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=128 * 1024 * 1024)
        raw = decoder.decompress(data, max_length=MAX_RAW + 1)
    except lzma.LZMAError as error:
        raise ValueError('invalid XZ stream') from error
    require(len(raw) <= MAX_RAW and decoder.eof and decoder.check == lzma.CHECK_CRC64,
            'truncated or oversized XZ stream')
    require(len(decoder.unused_data) < BLOCK and len(decoder.unused_data) % 4 == 0
            and not any(decoder.unused_data), 'invalid XZ trailing padding or concatenated stream')
    require(BLOCK <= len(raw) <= MAX_RAW and raw[:8] == b'CMEXZ002'
            and len(raw) % BLOCK == 0, 'invalid EXZ raw header')
    version, kind, count, align, total = struct.unpack_from('<IIIIQ', raw, 8)
    require(version == 2 and align == BLOCK and total == len(raw), 'invalid EXZ version/length/alignment')
    require(kind in (1, 2) and 1 <= count <= 128, 'invalid EXZ kind or member count')
    require(raw[32:64] == ENGINE and not any(raw[96:BLOCK]), 'unsupported engine or nonzero reserved header')
    require(raw[64:96] == hashlib.sha256(raw[BLOCK:]).digest(), 'EXZ directory SHA256 mismatch')
    pos, entries, previous = BLOCK, [], ''
    for _ in range(count):
        require(pos % BLOCK == 0 and pos + BLOCK <= len(raw), 'truncated member header')
        mk, name_len, size, meta_size, padded_size, padded_meta = struct.unpack_from('<IIQQQQ', raw, pos)
        header = raw[pos:pos+BLOCK]
        require(mk in (1, 2) and 1 <= name_len <= 240 and 18 <= size <= MAX_RAW
                and meta_size <= 1024 * 1024, 'invalid member metadata limits')
        try:
            name = header[104:104+name_len].decode('ascii')
        except UnicodeDecodeError as error:
            raise ValueError('non-ASCII EXZ member name') from error
        require(bool(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:EXZCMOT|LIBCMOT)', name))
                and name > previous, 'unsafe, duplicate, or unordered member name')
        previous = name
        require(mk == (1 if name.endswith('.EXZCMOT') else 2), 'member kind/name mismatch')
        require(not any(header[104+name_len:]), 'nonzero member header padding')
        require(padded_size == (size+BLOCK-1)//BLOCK*BLOCK
                and padded_meta == (meta_size+BLOCK-1)//BLOCK*BLOCK, 'invalid member padded lengths')
        pos += BLOCK
        require(pos + padded_meta + padded_size <= len(raw), 'truncated member content')
        metadata = raw[pos:pos+meta_size]
        try:
            metadata.decode('utf-8')
        except UnicodeDecodeError as error:
            raise ValueError('invalid UTF-8 metadata') from error
        require(b'\0' not in metadata and not any(raw[pos+meta_size:pos+padded_meta]),
                'invalid interface text or padding')
        require(header[72:104] == hashlib.sha256(metadata).digest(), 'interface SHA256 mismatch')
        pos += padded_meta
        payload = raw[pos:pos+size]
        require(payload[:8] == b'\xfePBC\r\n\x1a\n' and payload[8] in (4, 8)
                and payload[9] <= 1 and payload[10] <= 2 and payload[11:13] == bytes((8, 2))
                and payload[14:18] == bytes((13, 1, 0, 0)), 'unsupported Parrot bytecode header profile')
        require(header[40:72] == hashlib.sha256(payload).digest(), 'bytecode SHA256 mismatch')
        require(not any(raw[pos+size:pos+padded_size]), 'nonzero bytecode padding')
        pos += padded_size
        entries.append({'name': name, 'bytecode_bytes': size})
    require(pos == len(raw), 'unexpected trailing EXZ content')
    require(sum(e['name'].endswith('.EXZCMOT') for e in entries) == int(kind == 1), 'EXZ entry-point count mismatch')
    return {'file': str(path.name), 'physical_bytes': len(data), 'kind': kind, 'entries': entries}


def validate_command(result, expected, stdout, record):
    require(result.returncode == expected, 'unexpected command exit: ' + repr(record))
    if stdout is not None:
        require(result.stdout == stdout, 'unexpected command output: ' + repr(record))


def verify_archives(release, manifest, vm, call):
    packaged = [release/name for name in sorted(manifest) if name.endswith('.exz')]
    require(bool(packaged), 'runtime release contains no interpreted archives')
    verified = []
    for path in packaged:
        row = check_exz(path)
        row['file'] = path.relative_to(release).as_posix()
        verified.append(row)
        call([vm, '--verify', path])
    return verified


def check_distribution(archive):
    require((platform.system(), platform.machine()) == ('Linux', 'x86_64'),
            'this distribution execution check is for Linux x86_64')
    archive = Path(archive).resolve()
    checks, commands = [], []
    with tempfile.TemporaryDirectory(prefix='cmotive-relocated-') as td:
        dest = Path(td) / 'clean distribution Ω'
        dest.mkdir()
        release = extract(archive, dest)
        manifest = verify_manifest(release)
        require(RUNTIME_FILES.issubset(manifest), 'runtime release is missing required tools, images, libraries or corresponding source')
        checks.append('all_release_file_hashes')
        checks.append('complete_runtime_image_and_library_inventory')
        sources = native.dependency_sources(release)
        private_inventory = native.private_runtime_inventory(release, sources)
        checks.append('locked_private_sources_build_recipes_and_license_notices')
        checks.append('complete_locked_private_shared_library_inventory')
        env = native.clean_loader_environment()
        empty = Path(td)/'empty-path'
        empty.mkdir()
        env['PATH'] = str(empty)
        bcc, vm = release/'bin/CMotiveBCC', release/'bin/CMotive'
        loader_audit = native.audit_linux_runtime(release, [bcc, vm])
        checks.append('relocated_private_dso_closure_without_loader_overrides_or_system_fallback')
        def call(argv, expected=0, stdout=None, stdin=None):
            p = subprocess.run([str(a) for a in argv], cwd=release, env=env,
                               capture_output=True, text=True, input=stdin, timeout=180)
            commands.append({'argv': [str(a).replace(str(release), '<release>') for a in argv],
                             'exit': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr})
            validate_command(p, expected, stdout, commands[-1])
            return p
        call([bcc, '--version'])
        call([vm, '--version'])
        probe = release/'private-runtime-check.CMOT'
        probe.write_text(native.private_runtime_probe(sources['libraries']), encoding='utf-8')
        call([bcc, probe, '-o', release/'private-runtime-check.exz'])
        result = call([vm, release/'private-runtime-check.exz'])
        require(not result.stderr, 'private runtime probe emitted a diagnostic')
        native.verify_private_runtime_output(result.stdout, sources)
        checks.append('interpreted_private_crypto_compression_ssh_snmp_curl_and_database_execute')
        verified = verify_archives(release, manifest, vm, call)
        checks.append('every_packaged_exz_verified_by_native_vm')
        call([vm, 'examples/classes.exz'], stdout='42\n')
        call([vm, 'examples/linked.exz'], stdout='55\n')
        expected = 'Sorted values from interpreted CMotiveAndObjective:\n10\n20\n30\nInterpreted SHA-256 check passed.\n'
        call([vm, 'examples/sample-example.exz'], stdout=expected)
        call([vm, 'examples/sys-library-demo.exz'], stdout='linked Sys 42\n')
        call([vm, 'examples/stl-library-demo.exz'], stdout='linked STL 3\n')
        formatted_expected = 'CMotive | -7 | 18446744073709551615 | 1.25\nbuffer 0042:ok\n'
        call([vm, 'examples/formatted-output.exz'], stdout=formatted_expected)
        backend_expected = 'message\nregex matched\nNFC UTF-8 bytes\n2\n'
        backend_log = '[info] backend example started\n[info] backend example completed\n'
        result = call([vm, 'examples/phase2-backend-demo.exz'], stdout=backend_expected)
        require(result.stderr == backend_log, 'phase-two example logging differs after relocation')
        call([vm, 'examples/apache-echo.exz'], stdout='Content-Type: application/octet-stream\n\n', stdin='')
        checks.append('prebuilt_examples_in_relocated_utf8_space_path')
        call([bcc, 'examples/classes.CMOT', '-o', 'classes-new.exz'])
        call([vm, 'classes-new.exz'], stdout='42\n')
        call([bcc, 'examples/math.HMTV', '--library', '-o', 'math-new.exz'])
        call([bcc, 'examples/linked.CMTV', '--link', 'math-new.exz', '-o', 'linked-new.exz'])
        call([vm, 'linked-new.exz'], stdout='55\n')
        call([bcc, 'examples/sample-example.CMOT', '--link', 'stdlib/CMotiveAndObjective.exz', '-o', 'sample-new.exz'])
        call([vm, 'sample-new.exz'], stdout=expected)
        call([bcc, 'examples/sys-library-demo.CMOT', '--link', 'stdlib/Sys.exz', '-o', 'sys-new.exz'])
        call([vm, 'sys-new.exz'], stdout='linked Sys 42\n')
        call([bcc, 'examples/stl-library-demo.CMOT', '--link', 'stdlib/SysSTL.exz', '-o', 'stl-new.exz'])
        call([vm, 'stl-new.exz'], stdout='linked STL 3\n')
        call([bcc, 'examples/formatted-output.CMOT', '--link', 'stdlib/Sys.exz', '-o', 'formatted-new.exz'])
        call([vm, 'formatted-new.exz'], stdout=formatted_expected)
        call([bcc, 'examples/phase2-backend-demo.CMOT', '--link', 'stdlib/Sys.exz', '-o', 'backend-new.exz'])
        result = call([vm, 'backend-new.exz', '--', 'backend-new.log'], stdout=backend_expected)
        require(not result.stderr and (release/'backend-new.log').read_text() == backend_log,
                'phase-two relocated file logging differs')
        call([bcc, 'examples/apache-echo.CMOT', '--link', 'stdlib/Sys.exz', '-o', 'apache-echo-new.exz'])
        call([vm, 'apache-echo-new.exz'], stdout='Content-Type: application/octet-stream\n\n', stdin='')
        checks.append('compile_and_run_without_python_or_external_parrot_on_PATH')
        call([vm, 'libexec/CMotiveBCC.exz', 'examples/classes.CMOT', '-o', 'direct-image.exz'])
        require((release/'direct-image.exz').is_file(), 'compiler image returned without producing an archive')
        call([vm, 'libexec/CMotive.exz', 'direct-image.exz'], stdout='42\n')
        checks.append('actual_compiler_and_runtime_bytecode_images_execute')
        for name in ('CMotiveAndObjective', 'Sys', 'SysSTL'):
            rejected = call([vm, 'stdlib/'+name+'.exz'], expected=1)
            require('warning' in rejected.stderr.lower() and not rejected.stdout,
                    'library execution omitted its warning or executed output')
        checks.append('library_execution_warns_and_halts')
        src = release/'broken.CMOT'
        src.write_text('#####cmotive\nI32 main () { Return 0; }\n#####CMotive-End\n')
        out = release/'preserve.exz'
        out.write_bytes(b'existing output')
        call([bcc, src, '-o', out], expected=1)
        require(out.read_bytes() == b'existing output', 'failed compilation replaced existing output')
        checks.append('invalid_case_marker_preserves_existing_output')
        checks.append('independent_xz_padding_member_hash_validation')
        image = release/'libexec/CMotiveBCC.exz'
        image.rename(image.with_suffix('.unavailable'))
        missing = call([bcc, 'examples/classes.CMOT', '-o', 'must-not-exist.exz'], expected=1)
        require(bool(missing.stderr) and not (release/'must-not-exist.exz').exists(),
                'missing compiler image silently fell back to native compilation')
        image.with_suffix('.unavailable').rename(image)
        checks.append('missing_command_image_halts_without_native_fallback')
        tool_hashes = {name: sha((release/name).read_bytes()) for name in sorted(RUNTIME_FILES)
                       if name.startswith(('bin/', 'lib/', 'libexec/', 'stdlib/'))}
        tool_hashes.update(private_inventory)
    report = {'status': 'PASS', 'archive': archive.name, 'archive_sha256': sha(archive.read_bytes()),
              'checks': checks, 'binary_sha256': tool_hashes, 'commands': commands,
              'independent_archives': verified, 'host_scope': 'current Linux x86_64 only',
              'private_dependency_sources': sources, 'private_runtime_resolution': loader_audit,
              'native_host_commands': True, 'interpreted_tool_images': True,
              'tool_architecture': 'Parrot bytecode command frontends with C compiler/VM engine services'}
    return report


def write_report(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name+'.', suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            json.dump(value, output, indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('archive', type=Path)
    parser.add_argument('--report', type=Path, default=ROOT/'evidence/distribution-check.json')
    args = parser.parse_args()
    write_report(args.report, {'status': 'RUNNING', 'archive': str(args.archive)})
    try:
        report = check_distribution(args.archive)
    except BaseException as error:
        write_report(args.report, {'status': 'FAIL', 'archive': str(args.archive),
                                  'diagnostic': str(error), 'error_type': type(error).__name__})
        raise
    write_report(args.report, report)
    print(json.dumps({'status': report['status'], 'checks': len(report['checks']),
                      'commands': len(report['commands'])}))


if __name__ == '__main__':
    main()
