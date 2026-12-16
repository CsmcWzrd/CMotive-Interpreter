#!/usr/bin/env python3
"""Small synthetic archive checks; no CMotive binary or provider is executed."""
import argparse
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tarfile
import zipfile
from unittest import mock


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument('--script', type=Path, required=True)
    arguments.add_argument('--output', type=Path, required=True)
    args = arguments.parse_args()
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    frozen = folder / 'package_phase2.reviewed.py'
    frozen.write_bytes(args.script.read_bytes())
    spec = importlib.util.spec_from_file_location('reviewed_phase2_packager', frozen)
    pack = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pack)
    prefix = 'CMotive-Interpreter-' + pack.VERSION
    records = []

    def fixture(name, base=None):
        root = folder / name
        if base is None:
            root.mkdir()
            for member in pack.TOP:
                (root / member).write_text('SYNTHETIC REVIEW FIXTURE; NOT PRODUCT DATA\n')
        else:
            shutil.copytree(base, root, symlinks=True)
        return root

    def package(root, name, kind='zip', profile='runtime'):
        output = folder / (name + ('.zip' if kind == 'zip' else '.tar.gz'))
        log = io.StringIO()
        argv = [str(frozen), '--root', str(root), '--profile', profile,
                '--output', str(output), '--format', kind]
        try:
            with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(log):
                pack.main()
            result = {'accepted': True, 'report': json.loads(log.getvalue())}
        except Exception as error:
            result = {'accepted': False, 'exception': type(error).__name__, 'message': str(error)}
        result.update(argv=argv, output_exists=output.exists())
        (folder / (name + '.result.json')).write_text(json.dumps(result, indent=2) + '\n')
        return output, result

    def read_manifest(path, kind):
        name = prefix + '/' + pack.MANIFEST
        if kind == 'zip':
            with zipfile.ZipFile(path) as archive:
                return json.loads(archive.read(name))
        with tarfile.open(path, 'r:gz') as archive:
            return json.loads(archive.extractfile(name).read())

    base = fixture('valid-fixture')
    (base / 'lib/versions').mkdir(parents=True)
    (base / 'lib/payload.txt').write_text('harmless payload\n')
    (base / 'lib/payload.txt').chmod(0o755)
    (base / 'lib/café.txt').write_text('UTF-8 fixture\n')
    (base / 'lib/versions/item.txt').write_text('directory-alias fixture\n')
    (base / 'lib/alias.txt').symlink_to('payload.txt')
    (base / 'lib/current').symlink_to('versions', target_is_directory=True)
    valid = {}
    for kind in ('zip', 'tar.gz'):
        first, first_result = package(base, 'valid-first-' + kind, kind)
        second, second_result = package(base, 'valid-second-' + kind, kind)
        assert first_result['accepted'] and second_result['accepted']
        assert first.read_bytes() == second.read_bytes()
        manifest = read_manifest(first, kind)
        assert pack.verify(first, kind, prefix, manifest) == len(manifest['files']) + 1
        valid[kind] = first, manifest
        records.append({'name': 'valid-symlink-utf8-modes-and-repeatability-' + kind,
                        'result': 'PASS', 'sha256': digest(first), 'members': len(manifest['files']) + 1})

    for shape in ('excluded-target', 'excluded-intermediate-alias'):
        root = fixture(shape, base)
        (root / 'build').mkdir()
        if shape == 'excluded-target':
            (root / 'build/omitted.txt').write_text('harmless excluded fixture\n')
            target = '../build/omitted.txt'
        else:
            (root / 'build/intermediate').symlink_to('../lib/payload.txt')
            target = '../build/intermediate'
        (root / 'lib/omitted').symlink_to(target)
        for kind in ('zip', 'tar.gz'):
            output, result = package(root, shape + '-' + kind, kind)
            assert not result['accepted'] and ('not retained' in result['message'] or 'unretained' in result['message']) and not output.exists()
            records.append({'name': shape + '-' + kind, 'result': 'PASS', 'rejection': result['message']})

    for kind, (original, manifest) in valid.items():
        altered = folder / ('manifest-mode-change.' + kind)
        if kind == 'zip':
            with zipfile.ZipFile(original) as source, zipfile.ZipFile(altered, 'w') as target:
                for member in source.infolist():
                    changed = copy.copy(member)
                    if member.filename == prefix + '/' + pack.MANIFEST:
                        changed.external_attr = (stat.S_IFREG | 0o600) << 16
                    target.writestr(changed, source.read(member))
        else:
            with tarfile.open(original, 'r:gz') as source, tarfile.open(altered, 'w:gz') as target:
                for member in source:
                    changed = copy.copy(member)
                    if member.name == prefix + '/' + pack.MANIFEST:
                        changed.mode = 0o600
                    target.addfile(changed, source.extractfile(member) if member.isfile() else None)
        try:
            pack.verify(altered, kind, prefix, manifest)
        except ValueError as error:
            assert 'manifest' in str(error) and 'mode' in str(error)
            records.append({'name': 'manifest-mode-change-' + kind, 'result': 'PASS', 'rejection': str(error)})
        else:
            raise AssertionError('Changed manifest permissions were accepted')

    root = fixture('omitted-directory-step', base)
    (root / 'build/placeholder').mkdir(parents=True)
    (root / 'lib/omitted-step').symlink_to('../build/placeholder/../../lib/payload.txt')
    output, result = package(root, 'omitted-directory-step')
    if result['accepted']:
        manifest = read_manifest(output, 'zip')
        restored = folder / 'restored-synthetic-members'
        restored.mkdir()
        # Restore only the generated, local fixture's known manifest members.
        # No third-party archive or outside-root target is accepted here.
        with zipfile.ZipFile(output) as archive:
            for name, row in manifest['files'].items():
                assert '..' not in Path(name).parts and not Path(name).is_absolute()
                path = restored / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if row['kind'] == 'file':
                    path.write_bytes(archive.read(prefix + '/' + name))
            for name, row in manifest['files'].items():
                if row['kind'] == 'symlink':
                    assert row['target'] in ('payload.txt', 'versions', '../build/placeholder/../../lib/payload.txt')
                    (restored / name).symlink_to(row['target'])
        assert not (restored / 'lib/omitted-step').exists()
        records.append({'name': 'omitted-directory-step', 'result': 'OBSERVED_GAP',
                        'detail': 'Lexically erased excluded directory components are still needed for actual link traversal after restoration.'})
    else:
        records.append({'name': 'omitted-directory-step', 'result': 'REJECTED', 'rejection': result['message']})

    root = fixture('walk-error-fixture')
    hidden = root / 'src/temporarily-unreadable'
    hidden.mkdir(parents=True)
    (hidden / 'source.c').write_text('/* harmless synthetic source */\n')
    original_scandir = os.scandir

    def unavailable(path):
        if Path(path) == hidden:
            raise PermissionError('Synthetic directory read failure')
        return original_scandir(path)

    with mock.patch.object(os, 'scandir', side_effect=unavailable):
        output, result = package(root, 'walk-error', profile='source')
    if result['accepted']:
        manifest = read_manifest(output, 'zip')
        assert 'src/temporarily-unreadable/source.c' not in manifest['files']
        records.append({'name': 'inventory-directory-read-error', 'result': 'OBSERVED_GAP',
                        'detail': 'os.walk suppressed a selected-directory scan failure; a partial inventory was published.'})
    else:
        records.append({'name': 'inventory-directory-read-error', 'result': 'REJECTED', 'rejection': result['message']})

    root = fixture('changed-input-fixture')
    (root / 'src').mkdir()
    (root / 'src/source.c').write_text('/* before */\n')
    output = folder / 'changed-input.zip'
    output.write_bytes(b'EXISTING OUTPUT MUST SURVIVE')
    original_read = pack.read_member

    def change_after_read(source_root, relative):
        value = original_read(source_root, relative)
        if relative == 'src/source.c':
            (source_root / relative).write_text('/* changed after capture */\n')
        return value

    with mock.patch.object(pack, 'read_member', side_effect=change_after_read):
        output, result = package(root, 'changed-input', profile='source')
    assert not result['accepted'] and 'changed' in result['message']
    assert output.read_bytes() == b'EXISTING OUTPUT MUST SURVIVE'
    assert not list(folder.glob('changed-input.zip.stage-*'))
    records.append({'name': 'changed-input-keeps-existing-output', 'result': 'PASS', 'rejection': result['message']})

    root = fixture('documentation-only-runtime')
    output, result = package(root, 'documentation-only-runtime')
    manifest = read_manifest(output, 'zip') if result['accepted'] else None
    records.append({'name': 'documentation-only-runtime', 'result': 'ACCEPTED_PARTIAL_PROFILE' if result['accepted'] else 'REJECTED',
                    'retained_non_manifest_members': len(manifest['files']) if manifest else 0,
                    'detail': 'Presence/completeness policy observation, not product qualification.'})

    report = {'scope': __doc__, 'script_sha256': digest(frozen), 'script_copy': str(frozen),
              'qualification_credit': False, 'records': records}
    (folder / 'review-results.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
