#!/usr/bin/env python3
"""One-shot, explicitly authorized cleanup of exactly 25 generated worktrees.

Never builds, publishes an SDK, changes a gate, or traverses a symlink for removal.
The first removal is preceded by checkpoint/proof/identity verification. The
receipt is written after every removal so any interrupted attempt is visible.
"""
import datetime
import hashlib
import importlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import zipfile

sys.dont_write_bytecode = True
ROOT = Path('/workspace/scratch/91d2091f9332/cmotive-phase2')
PACKET = ROOT / 'evidence/phase2/provider-worktree-reclamation'
PRESERVATION = ROOT / 'evidence/phase2/provider-worktree-preservation'
REPORT = ROOT.parent / 'recovery/provider-disk-preflight.json'
ARCHIVE = ROOT.parent / 'deliverables/CMotive-Interpreter-0.9.0-dev-development-checkpoint.zip'
LIBRARY_RECEIPT = ROOT.parent / 'recovery/phase2-corrected-checkpoint-library-receipt.json'
ARCHIVE_ROOT = 'CMotive-Interpreter-0.9.0-dev/'
EXPECTED_ARCHIVE_SHA = '5365b1323564f971439a1a610cf147f3ab76ee6375bab6795a9dad2894c61d92'
EXPECTED_REPORT_SHA = 'fd6ec594858343fe0ad6105e8bba7a7c93906716c9da91a32710e76a723cfded'
EXPECTED_SOURCE = '9ba89eab017a51367376f198e369ef097ca0a06e8b335e59e69016200c0ec5ff'
EXPECTED_TESTS = '7e737b63fb8934b55d1bae9abb86fe867d0edee25dd7bd6ba81fdb097e792a6e'
PROOF_PREFIXES = (
    'evidence/phase2/provider',
    'evidence/phase2/provider-worktree-preservation',
    'evidence/phase2/backend-corrections',
    'evidence/phase2/clean-version-correction',
    'evidence/phase2/native-sdk-tool-repair-20261215T102621224246Z',
    'evidence/phase2/unicode-regex-canonical-correction-1',
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def data_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def write_json(name, value):
    path = PACKET / name
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(0o644)
    os.replace(temporary, path)


def under(name, prefix):
    return name == prefix or name.startswith(prefix + '/')


def file_record(path):
    info = path.lstat()
    result = {'mode': stat.S_IMODE(info.st_mode)}
    if stat.S_ISREG(info.st_mode):
        result.update(kind='file', bytes=info.st_size, sha256=sha(path))
    elif stat.S_ISLNK(info.st_mode):
        target = os.readlink(path)
        result.update(kind='symlink', bytes=len(os.fsencode(target)), target=target)
    else:
        raise RuntimeError('Unexpected protected file type: ' + str(path))
    return result


def walk_files(base, excluded=()):
    result = []
    for parent, directories, filenames in os.walk(base, followlinks=False):
        parent = Path(parent)
        kept = []
        for name in sorted(directories):
            path = parent / name
            relative = path.relative_to(ROOT).as_posix()
            if any(under(relative, prefix) for prefix in excluded):
                continue
            if path.is_symlink():
                result.append(path)
            else:
                kept.append(name)
        directories[:] = kept
        result.extend(parent / name for name in sorted(filenames))
    return result


def protected_inventory(binary_paths, candidates):
    paths = walk_files(ROOT / '3rd_party', ('3rd_party/build', '3rd_party/sources'))
    paths += walk_files(ROOT / 'vendor')
    for prefix in PROOF_PREFIXES:
        base = ROOT / prefix
        require(base.is_dir() and not base.is_symlink(), 'Missing protected proof directory: ' + prefix)
        paths += walk_files(base)
    paths += [ROOT / name for name in binary_paths]
    inventory = {}
    for path in sorted(set(paths)):
        name = path.relative_to(ROOT).as_posix()
        require(not any(under(name, candidate) for candidate in candidates), 'Protected/removal scope overlap')
        record = file_record(path)
        if record['kind'] == 'symlink':
            target = path.resolve()
            require(not any(target.is_relative_to(ROOT / candidate) for candidate in candidates),
                    'Protected symlink depends on a removal candidate: ' + name)
        inventory[name] = record
    return inventory


def identities():
    sys.path.insert(0, str(ROOT / 'tools'))
    gate = importlib.import_module('release_gate')
    return {'source_sha256': gate.source_fingerprint(),
            'test_sha256': gate.test_fingerprint(),
            'binary_sha256': gate.current_binary_hashes()}


def sdk_check(label, compare_originals):
    argv = [sys.executable, '-B', str(PRESERVATION / 'preflight_provider_worktrees.py'),
            '--project', str(ROOT), '--sdk-read-only']
    if compare_originals:
        argv.append('--compare-originals')
    completed = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True, timeout=60,
                               env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    (PACKET / (label + '.stdout.json')).write_text(completed.stdout)
    (PACKET / (label + '.stderr.log')).write_text(completed.stderr)
    write_json(label + '.command.json', {'argv': argv, 'cwd': str(ROOT),
                                        'exit_code': completed.returncode, 'scope': 'Read-only archival/SDK inventory'})
    require(completed.returncode == 0, 'Read-only SDK check failed: ' + label)
    result = json.loads(completed.stdout)
    require(result['status'] == 'PASS', 'Read-only packet check failed')
    current = result['sdk_read_only_inventory']
    require(current['curl_state'] == current['backend_state'] == 'READY', 'Provider SDK is not READY')
    require(current['sdk_files'] == 1510 and current['locked_libraries'] == 12,
            'Unexpected SDK/dependency inventory')
    require(current['forbidden_access_attempts'] == [], 'SDK check used generated worktrees')
    return result


def measure_candidate(path):
    allocated = 0
    total_bytes = 0
    files = 0
    links = 0
    root_info = path.lstat()
    require(stat.S_ISDIR(root_info.st_mode), 'Candidate must be a real directory: ' + str(path))
    require(not os.path.ismount(path), 'Candidate is a mount point')
    pending = [path]
    while pending:
        current = pending.pop()
        info = current.lstat()
        require(info.st_dev == root_info.st_dev, 'Candidate crosses a mounted filesystem')
        allocated += info.st_blocks * 512
        if stat.S_ISLNK(info.st_mode):
            links += 1
        elif stat.S_ISDIR(info.st_mode):
            require(not os.path.ismount(current), 'Candidate contains a mount point')
            with os.scandir(current) as entries:
                pending.extend(Path(entry.path) for entry in entries)
        elif stat.S_ISREG(info.st_mode):
            files += 1
            total_bytes += info.st_size
        else:
            raise RuntimeError('Candidate contains unsupported special file: ' + str(current))
    return {'allocated_bytes': allocated, 'regular_file_bytes': total_bytes,
            'regular_files': files, 'symlinks': links,
            'device': root_info.st_dev, 'inode': root_info.st_ino}


def verify_checkpoint(protected):
    require(ARCHIVE.is_file() and not ARCHIVE.is_symlink(), 'Checkpoint archive missing or symlinked')
    require(ARCHIVE.stat().st_size == 358585418 and sha(ARCHIVE) == EXPECTED_ARCHIVE_SHA,
            'Saved checkpoint archive identity mismatch')
    library = json.loads(LIBRARY_RECEIPT.read_text())
    require(library['status'] == 'succeeded' and library['library_file_id'] == 'libfile_23b95350ba288191a63975d2f3e920bc'
            and library['current_version_number'] == 1 and library['file_size_bytes'] == 358585418,
            'Saved Library receipt mismatch')
    checked = {}
    with zipfile.ZipFile(ARCHIVE) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)), 'Duplicate checkpoint member names')
        manifest = json.loads(archive.read(ARCHIVE_ROOT + 'DEVELOPMENT-CHECKPOINT.json'))
        require(manifest['payload_completeness']['complete_for_profile'] is True,
                'Incomplete checkpoint payload')
        members = manifest['files']
        for name, expected in sorted(protected.items()):
            # Configured external build tools and Apache intermediate worktrees
            # are intentionally excluded from checkpoint profiles. Their local
            # bytes are still compared before/after this reclamation.
            excluded = any(under(name, prefix.rstrip('/')) for prefix in manifest['excluded_worktrees'])
            if excluded:
                continue
            if name.endswith(('.pyc', '.pyo')) or '__pycache__' in PurePosixPath(name).parts:
                continue
            require(name in members, 'Protected payload missing from checkpoint: ' + name)
            declared = members[name]
            require(expected['kind'] == 'file' and declared == expected,
                    'Current protected payload differs from saved checkpoint: ' + name)
            member = archive.getinfo(ARCHIVE_ROOT + name)
            require(stat.S_ISREG(member.external_attr >> 16) and
                    stat.S_IMODE(member.external_attr >> 16) == expected['mode'],
                    'Checkpoint mode/type differs: ' + name)
            data = archive.read(member)
            require(len(data) == expected['bytes'] and hashlib.sha256(data).hexdigest() == expected['sha256'],
                    'Checkpoint bytes differ: ' + name)
            checked[name] = expected
    packet_prefix = 'evidence/phase2/provider-worktree-preservation'
    packet_rows = {name: value for name, value in checked.items() if under(name, packet_prefix)}
    diagnostics = [name for name in packet_rows if under(name, packet_prefix + '/diagnostics')]
    require(len(packet_rows) == 55 and len(diagnostics) == 48, 'Saved diagnostic preservation packet is incomplete')
    require(packet_prefix + '/manifest.json' in packet_rows, 'Saved preservation manifest is missing')
    write_json('checkpoint-protected-payloads.json', checked)
    return {'path': str(ARCHIVE), 'sha256': EXPECTED_ARCHIVE_SHA, 'bytes': 358585418,
            'library_file_id': library['library_file_id'], 'library_version': 1,
            'library_receipt_sha256': sha(LIBRARY_RECEIPT),
            'protected_members_verified': len(checked),
            'preservation_packet_members_verified': len(packet_rows),
            'diagnostic_files_verified': len(diagnostics),
            'protected_payload_inventory_sha256': data_sha(checked)}


def run(report):
    require(Path(__file__).resolve().parent == PACKET, 'Unexpected recorder location')
    require(ROOT.resolve() == ROOT and ROOT.is_dir(), 'Unexpected project path or symlink')
    require(shutil.rmtree.avoids_symlink_attacks, 'fd-based symlink-resistant removal is unavailable')
    require(sha(REPORT) == EXPECTED_REPORT_SHA, 'Pinned reclamation allowlist report changed')
    preflight = json.loads(REPORT.read_text())
    rows = preflight['generated_worktree_candidates']
    names = [row['path'] for row in rows]
    require(len(rows) == len(set(names)) == 25, 'Expected exactly 25 candidate directories')
    for name in names:
        path = PurePosixPath(name)
        require(path.as_posix() == name and len(path.parts) == 3 and
                path.parts[:2] in {('3rd_party', 'build'), ('3rd_party', 'sources')} and
                all(part not in {'.', '..', ''} for part in path.parts), 'Unsafe candidate path')
        require((ROOT / path).resolve() == ROOT / path, 'Symlinked candidate or parent')
    report.update(allowlist_report_sha256=EXPECTED_REPORT_SHA,
                  source_report=str(REPORT),
                  removal_method='shutil.rmtree(name, dir_fd=O_NOFOLLOW parent descriptor); symlinks are unlinked, never traversed',
                  exclusions=preflight['retain_unchanged'],
                  exact_candidate_paths=names)
    before = identities()
    require(before['source_sha256'] == EXPECTED_SOURCE and before['test_sha256'] == EXPECTED_TESTS,
            'Frozen source or test identity mismatch')
    write_json('identities-before.json', before)
    protected = protected_inventory(before['binary_sha256'], names)
    write_json('protected-before.json', protected)
    report['checkpoint_verification'] = verify_checkpoint(protected)
    report['sdk_before'] = sdk_check('sdk-before', True)
    for row in rows:
        measured = measure_candidate(ROOT / row['path'])
        require(all(measured[key] == row[key] for key in
                    ('allocated_bytes', 'regular_file_bytes', 'regular_files', 'symlinks')),
                'Candidate changed since preflight: ' + row['path'])
        report['directories'].append({'path': row['path'], 'before': measured, 'status': 'VERIFIED_PRESENT'})
    report['protected_before_sha256'] = data_sha(protected)
    report['disk_before'] = shutil.disk_usage(ROOT)._asdict()
    report['status'] = 'PREFLIGHT_PASS_REMOVAL_STARTING'
    write_json('receipt.json', report)
    print('Checkpoint, protected payloads, identities and all 25 candidates verified.', flush=True)

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root_fd = os.open(ROOT, flags)
    third_fd = os.open('3rd_party', flags, dir_fd=root_fd)
    parent_fds = {}
    try:
        for category in ('build', 'sources'):
            parent_fds[category] = os.open(category, flags, dir_fd=third_fd)
        for row in report['directories']:
            parts = PurePosixPath(row['path']).parts
            parent_fd, name = parent_fds[parts[1]], parts[2]
            info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            require(stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) ==
                    (row['before']['device'], row['before']['inode']),
                    'Candidate identity changed before removal: ' + row['path'])
            row['status'] = 'REMOVAL_STARTED'
            row['started_utc'] = now()
            write_json('receipt.json', report)
            shutil.rmtree(name, dir_fd=parent_fd)
            try:
                os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise RuntimeError('Candidate still exists after removal: ' + row['path'])
            row['status'] = 'REMOVED'
            row['finished_utc'] = now()
            write_json('receipt.json', report)
            print('Removed ' + row['path'], flush=True)
    finally:
        for descriptor in parent_fds.values():
            os.close(descriptor)
        os.close(third_fd)
        os.close(root_fd)

    report['disk_after_removal'] = shutil.disk_usage(ROOT)._asdict()
    report['sdk_after'] = sdk_check('sdk-after', False)
    after = identities()
    write_json('identities-after.json', after)
    protected_after = protected_inventory(after['binary_sha256'], names)
    write_json('protected-after.json', protected_after)
    require(after == before, 'Source/test/binary identity changed during reclamation')
    require(protected_after == protected, 'Protected file content, mode, type or inventory changed')
    before_sdk = report['sdk_before']['sdk_read_only_inventory']
    after_sdk = report['sdk_after']['sdk_read_only_inventory']
    require(before_sdk == after_sdk, 'SDK or source inventory changed during reclamation')
    require(all(not os.path.lexists(ROOT / name) for name in names), 'Removed candidate reappeared')
    require(sha(ARCHIVE) == EXPECTED_ARCHIVE_SHA and sha(REPORT) == EXPECTED_REPORT_SHA,
            'Saved checkpoint or allowlist changed during reclamation')
    report.update(status='PASS_RECLAIMED_NO_QUALIFICATION_CREDIT', finished_utc=now(),
                  source_test_binary_identities_unchanged=True,
                  protected_file_records_unchanged=len(protected),
                  protected_after_sha256=data_sha(protected_after),
                  measured_candidate_allocated_bytes=sum(row['before']['allocated_bytes'] for row in report['directories']),
                  observed_free_bytes_increase=report['disk_after_removal']['free'] - report['disk_before']['free'],
                  disk_after_verification=shutil.disk_usage(ROOT)._asdict(),
                  directories_removed=len(report['directories']))
    write_json('receipt.json', report)
    print(json.dumps({key: report[key] for key in ('status', 'directories_removed',
                      'measured_candidate_allocated_bytes', 'observed_free_bytes_increase',
                      'protected_file_records_unchanged', 'disk_after_verification')}, indent=2), flush=True)


if __name__ == '__main__':
    require(not (PACKET / 'receipt.json').exists(), 'This one-shot reclamation already has a receipt')
    receipt = {'format': 1, 'status': 'VERIFYING', 'started_utc': now(),
               'scope': 'Authorized generated-provider-worktree reclamation after saved checkpoint; no build/test/gate credit',
               'execution_credit': False, 'recompilation_performed': False,
               'relocation_audit_executed': False, 'directories': []}
    try:
        run(receipt)
    except BaseException as error:
        receipt.update(status='FAILED_OR_INTERRUPTED', error=repr(error), finished_utc=now(),
                       disk_at_failure=shutil.disk_usage(ROOT)._asdict())
        write_json('receipt.json', receipt)
        raise
