#!/usr/bin/env python3
"""Build and bind the private XML/regex/Unicode SDK; no runtime downloads.

A READY record can only be created after the
source commands, real-data probe, and existing loader/relocation audit succeed.
The record is local provenance, not a remote-build attestation or product gate.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import stat
import sys
import tarfile
import tempfile
import time

sys.dont_write_bytecode = True
STATE = Path('share/cmotive/backend-providers.json')
PROOF = Path('share/cmotive/backend-provenance')
NAMES = ('libxml2', 'pcre2', 'icu')
VERSIONS = {'libxml2': '2.15.4', 'pcre2': '10.49', 'icu': '79.1'}
NATIVE_TARGETS = ('linux-x86_64', 'linux-aarch64')


def target_contract(lock, profile):
    # Preserve legacy x64-only records for inspection; the new profile must
    # explicitly and identically declare both targets in the two locked inputs.
    require(profile.get('target') == 'linux-x86_64', 'Unsupported backend profile target')
    if 'native_targets' not in lock and 'native_targets' not in profile:
        return NATIVE_TARGETS[:1]
    require(lock.get('target') == profile['target'] and
            lock.get('native_targets') == profile.get('native_targets') == list(NATIVE_TARGETS),
            'Private provider native target contract differs')
    return NATIVE_TARGETS


def native_target(lock, profile):
    from relocate import native_profile
    observed = native_profile()
    target = 'linux-' + observed['architecture']
    require(target in target_contract(lock, profile),
            'Provider source-build target is unsupported: ' + target)
    return target, observed


def verify_native_payload(prefix, inventory, loader, expected):
    # On new SDKs the closed loader record and actual bytes must agree with the
    # native Python process ABI. A rewritten receipt cannot turn x64 into ARM64.
    from relocate import check_elf, elf_files
    require(loader.get('native_elf_profile') == expected,
            'Retained SDK loader ABI differs from native host')
    prefix = Path(prefix).resolve(strict=True)
    required = {name for name in inventory if name.startswith('lib/') and
                re.fullmatch(r'lib/[^/]+\.so(?:\.[0-9]+)*', name)}
    required.update(('bin/cmotive-backend-probe', 'bin/cmotive-network-probe',
                     'bin/curl', 'bin/openssl', 'lib/libcurl.so', 'lib/libsqlite3.so'))
    for name in required:
        check_elf(regular(prefix, name), expected)
    for path in elf_files(prefix):
        check_elf(path, expected)
    return expected

RECIPES = ('build.py', 'build_native.py', 'relocate.py', 'backend_providers.py',
           'backend-profiles.json', 'backend-feature-probe.c')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def completed_build_receipt(name):
    """Keep the aggregate record distinct from every raw command receipt."""
    require(name in NAMES, 'Unknown completed backend provider')
    return 'provenance/backend-' + name + '-source-build.json'


def relative(value):
    require(isinstance(value, str) and value and '\\' not in value and ':' not in value,
            'Invalid backend metadata path')
    require(not value.startswith('/') and all(x not in ('', '.', '..') for x in value.split('/')),
            'Unsafe backend metadata path')
    return value


def regular(base, name):
    name = relative(name)
    current = Path(base)
    for part in PurePosixPath(name).parts[:-1]:
        current /= part
        require(stat.S_ISDIR(current.lstat().st_mode), 'Backend input ancestor is not a real directory')
    path = Path(base) / name
    require(stat.S_ISREG(path.lstat().st_mode), 'Expected regular backend file: ' + str(path))
    return path


def sha(path):
    path = Path(path)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode), 'Expected regular file: ' + str(path))
    identity = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    digest = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        require(identity(os.fstat(fd)) == identity(before), 'Backend file changed at open')
        for block in iter(lambda: os.read(fd, 1024 * 1024), b''):
            digest.update(block)
        require(identity(os.fstat(fd)) == identity(before) == identity(path.lstat()),
                'Backend file changed during hashing')
    finally:
        os.close(fd)
    return digest.hexdigest()


def write_json(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.cmotive-backend-state-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(record, stream, indent=2, sort_keys=True)
            stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def contract(base):
    base = Path(base)
    lock = json.loads(regular(base, 'lock.json').read_text())
    profile = json.loads(regular(base, 'backend-profiles.json').read_text())
    require(profile.get('format') == 1, 'Unsupported backend profile contract')
    target_contract(lock, profile)
    rows = profile.get('providers', [])
    require(isinstance(rows, list) and [p.get('name') for p in rows] == list(NAMES),
            'Backend provider inventory is incomplete or reordered')
    selected = {}
    for provider in rows:
        name = provider['name']
        libraries = [p for p in lock.get('libraries', []) if p.get('name') == name]
        require(len(libraries) == 1, 'Exactly one locked backend library is required: ' + name)
        library = libraries[0]
        require(library.get('version') == provider.get('version') == VERSIONS[name] and
                library.get('source_build_required') is True and library.get('linkage') == 'shared',
                'Backend lock version/linkage differs: ' + name)
        require(provider.get('archive') == {key: library[key] for key in ('filename', 'sha256')},
                'Backend archive pin differs: ' + name)
        require(Path(relative(provider['archive_root'])).name == provider['archive_root'],
                'Backend archive root must be one directory')
        for key in ('required_files', 'header_roots', 'notice_files'):
            require(isinstance(provider.get(key), list) and provider[key], 'Missing backend path inventory')
            for value in provider[key]:
                relative(value)
        require(provider['runtime_stems'] and provider['required_sonames'] and
                all(re.fullmatch(r'lib[A-Za-z0-9_-]+\.so(?:\.[0-9]+)*', value)
                    for value in provider['runtime_stems'] + provider['required_sonames']),
                'Invalid backend runtime-library rule')
        for notice in provider['notice_files']:
            require(notice.startswith('licenses/') and regular(base, notice).stat().st_size,
                    'Backend notice is absent or empty')
        selected[name] = (library, provider)
    return profile, selected


def inputs(base):
    profile, selected = contract(base)
    paths = {'lock.json', *RECIPES}
    for _, provider in selected.values():
        paths.update(provider['notice_files'])
    verification = Path(base) / 'source-verification'
    require(verification.is_dir(), 'Original backend acquisition context is absent')
    paths.update(p.relative_to(base).as_posix() for p in verification.rglob('*') if p.is_file())
    return {'format': 1, 'profile_id': profile['profile_id'],
            'archives': {name: provider['archive'] for name, (_, provider) in selected.items()},
            'files_sha256': {name: sha(regular(base, name)) for name in sorted(paths)}}


def invalidate_sdk(base, prefix):
    write_json(Path(prefix) / STATE, {'format': 1, 'status': 'BUILD_INCOMPLETE',
               'inputs': inputs(base), 'started_unix_ns': time.time_ns()})


def prepare_source(base, name, library, provider):
    archive = regular(base, 'downloads/' + library['filename'])
    require(sha(archive) == library['sha256'], 'Backend source archive SHA256 differs')
    source_parent = Path(base) / 'sources'
    source_parent.mkdir(exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='backend-' + name + '-', dir=source_parent))
    with tarfile.open(archive) as package:
        members = package.getmembers()
        require(0 < len(members) <= provider['max_members'], 'Backend archive member limit exceeded')
        seen, total = set(), 0
        for member in members:
            value = member.name.rstrip('/')
            relative(value)
            parts = PurePosixPath(value).parts
            require(parts and parts[0] == provider['archive_root'] and value not in seen,
                    'Backend archive root/path/duplicate differs')
            require(member.isdir() or member.isfile(), 'Backend archive contains a link or special file')
            require(not member.mode & 0o7000 and member.size >= 0, 'Unsafe backend archive mode or size')
            seen.add(value)
            if member.isfile():
                total += member.size
            require(total <= provider['max_unpacked_bytes'], 'Backend expanded source bound exceeded')
        package.extractall(directory, filter='data')
    root = directory / provider['archive_root']
    record = {'format': 1, 'status': 'FRESH_SOURCE_EXTRACTED_NOT_BUILT', 'provider': name,
              'archive': provider['archive'], 'source_root': str(root),
              'member_count': len(members), 'unpacked_regular_file_bytes': total,
              'inputs': inputs(base), 'source_tree_reused': False}
    write_json(Path(base) / 'provenance' / ('backend-' + name + '-source.json'), record)
    return root


def stage_subset(staging, prefix, provider):
    """Called after full install; notably never copies ICU's intermediate stub data."""
    staging, prefix = Path(staging).resolve(), Path(prefix).resolve()
    paths = []
    for value in provider['header_roots']:
        item = staging / value
        require(item.exists(), 'Installed provider header root missing: ' + str(item))
        paths += [item] if item.is_file() else [p for p in item.rglob('*') if p.is_file()]
    for stem in provider['runtime_stems']:
        selected = [p for p in (staging / 'lib').glob(stem + '*')
                    if re.fullmatch(re.escape(stem) + r'(?:\.[0-9]+)*', p.name)]
        require(selected, 'Installed provider runtime missing: ' + stem)
        paths += selected
    paths += [staging / 'lib/pkgconfig' / name for name in provider['stage_pkgconfig']]
    staged = {}
    for source in sorted(set(paths)):
        resolved = source.resolve(strict=True)
        require(resolved.is_relative_to(staging) and resolved.is_file(),
                'Provider install link escapes its private staging directory')
        name = source.relative_to(staging).as_posix()
        destination = prefix / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        require(not destination.is_symlink(), 'Refuse to overwrite a linked provider destination')
        if source.suffix == '.pc':
            text = resolved.read_text().replace(str(staging), '${prefix}')
            for key, value in (('prefix', '${pcfiledir}/../..'), ('exec_prefix', '${prefix}'),
                               ('libdir', '${prefix}/lib'), ('includedir', '${prefix}/include')):
                # ICU's installed template spells "prefix = ...". Replace
                # that assignment as well as the conventional "prefix=...";
                # prepending a duplicate could leave a later self-reference.
                text, count = re.subn(r'^[ \t]*' + key + r'[ \t]*=.*$', key + '=' + value, text, flags=re.M)
                require(count <= 1, 'Duplicate pkg-config variable: ' + key)
                if not count:
                    text = key + '=' + value + '\n' + text
            destination.write_text(text)
        else:
            shutil.copy2(resolved, destination)
        staged[name] = sha(destination)
    for value in provider['required_files']:
        require((prefix / value).is_file(), 'Provider staging omitted required file: ' + value)
    return staged


def icu_macro_prefix_flag(source):
    """Compiler-owned diagnostic normalization; preserve the original source bytes."""
    prefix = str((Path(source) / 'source').resolve(strict=True))
    # The single flag is recorded in the effective environment. Quoting keeps
    # it one compiler argument when the configure/make recipes expand it.
    return shlex.quote('-fmacro-prefix-map=' + prefix + '=icu-source')


def build_provider(base, prefix, name, run, environment):
    """Recipe entry used only by an explicit build_native.py invocation."""
    base, prefix = Path(base), Path(prefix)
    _, providers = contract(base)
    require(name in providers, 'Unknown backend provider')
    library, provider = providers[name]
    invalidate_sdk(base, prefix)
    identity = inputs(base)
    source = prepare_source(base, name, library, provider)
    work_parent = base / 'build'
    work_parent.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='backend-' + name + '-', dir=work_parent))
    build, staging = work / 'build', work / 'install'
    build.mkdir(); staging.mkdir()
    # Construct a whitelist even if the caller accidentally passed a broader env.
    allowed = ('PATH', 'HOME', 'CC', 'CXX', 'AR', 'RANLIB', 'TMPDIR')
    env = {key: environment[key] for key in allowed if key in environment}
    env.update(LANG='C', LC_ALL='C', TZ='UTC', PKG_CONFIG_PATH='', PKG_CONFIG_LIBDIR='',
               CFLAGS='-O2 -g', CXXFLAGS=provider.get('cxxflags', '-O2 -g'))
    labels, tools = [], {}

    def command(phase, argv, cwd=build):
        label = 'backend-' + name + '-' + phase
        run(label, [str(x) for x in argv], cwd, env)
        labels.append(label)

    for role, invocation in [('cc', env.get('CC', 'cc')),
                             ('cxx', env.get('CXX', 'c++')),
                             ('make', 'make'), ('python', 'python3')]:
        argv = shlex.split(invocation)
        require(argv, 'Empty provider build-tool invocation')
        executable = shutil.which(argv[0], path=env.get('PATH'))
        require(executable, 'Missing provider build tool: ' + argv[0])
        resolved = Path(executable).resolve(strict=True)
        tools[role] = {'invocation': argv, 'resolved_executable': str(resolved), 'sha256': sha(resolved)}
        command('tool-' + role, [*argv, '--version'])
    if name == 'icu':
        # ICU 79.1 assertion self-tests inspect __FILE__ diagnostic text for
        # numeric strings (e.g. "41"). Arbitrary source path names can falsely
        # satisfy those negative assertions. Normalize the compile-time source
        # prefix, without editing/skipping the tests or changing data paths.
        env['CXXFLAGS'] += ' ' + icu_macro_prefix_flag(source)
        env['PYTHON'] = tools['python']['resolved_executable']
        env['PYTHON3'] = tools['python']['resolved_executable']
    if provider['build_kind'] == 'cmake':
        from build import selected_tool
        cmake = selected_tool(base,'cmake')
        ctest = selected_tool(base,'ctest')
        tools['cmake'] = {'resolved_executable': str(cmake), 'sha256': sha(cmake)}
        tools['ctest'] = {'resolved_executable': str(ctest), 'sha256': sha(ctest)}
        args = [cmake, '-S', source, '-B', build, '-DCMAKE_BUILD_TYPE=Release',
                '-DCMAKE_C_FLAGS_RELEASE=-O2 -g -DNDEBUG', '-DCMAKE_INSTALL_PREFIX=' + str(staging),
                '-DCMAKE_INSTALL_LIBDIR=lib', '-DCMAKE_INSTALL_RPATH=$ORIGIN',
                '-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF', '-DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF']
        args += ['-D' + key + '=' + value for key, value in provider['configure_options'].items()]
        command('configure', args)
        command('build', [cmake, '--build', build, '--parallel', '3'])
        command('check', [ctest, '--test-dir', build, '--output-on-failure', '--no-tests=error'])
        command('install', [cmake, '--install', build])
        configured = build / 'CMakeCache.txt'
    else:
        require(provider['build_kind'] == 'icu-autoconf', 'Unknown provider build recipe')
        command('configure', [source / 'source/configure', '--prefix=' + str(staging),
                              '--libdir=' + str(staging / 'lib'), *provider['configure_options']])
        command('build', ['make', '-j3'])
        command('check', ['make', 'check'])
        command('install', ['make', 'install'])
        configured = build / 'config/Makefile.inc'
    staged = stage_subset(staging, prefix, provider)
    configure_copy = base / 'provenance' / ('backend-' + name + '-configuration.txt')
    shutil.copy2(configured, configure_copy)
    command_rows = []
    for label in labels:
        receipt = base / 'provenance' / (label + '.json')
        log = base / 'logs' / (label + '.log')
        row = json.loads(receipt.read_text())
        require(row.get('exit_status') == 0 and row.get('label') == label and row.get('command'),
                'Provider build command did not complete: ' + label)
        command_rows.append({'label': label, 'record': row, 'receipt_sha256': sha(receipt),
                             'log_sha256': sha(log)})
    require(inputs(base) == identity, 'Provider recipe inputs changed during build')
    record = {'format': 1, 'status': 'PROVIDER_SOURCE_BUILD_COMPLETED', 'provider': name,
              'version': library['version'], 'inputs': identity, 'archive': provider['archive'],
              'source_root': str(source), 'build_directory': str(build), 'full_install_directory': str(staging),
              'source_preparation_sha256': sha(base / 'provenance' / ('backend-' + name + '-source.json')),
              'configuration_sha256': sha(configure_copy), 'commands': command_rows,
              'build_tools': tools, 'staged_before_relocation_sha256': staged,
              'effective_environment': env,
              'environment_policy': 'explicit whitelist; no inherited ICU data filters, plugin paths or provider customization',
              'scope': 'Successful source commands and limited staging; not SDK READY, product qualification or universal upstream conformance'}
    write_json(base / completed_build_receipt(name), record)


def artifact_inventory(prefix, providers):
    prefix = Path(prefix)
    paths = {prefix / 'bin/cmotive-backend-probe'}
    for _, provider in providers.values():
        for value in provider['required_files']:
            paths.add(regular(prefix, value))
        for value in provider['header_roots']:
            item = prefix / value
            paths.update([item] if item.is_file() else (p for p in item.rglob('*') if p.is_file()))
        for stem in provider['runtime_stems']:
            paths.update(p for p in (prefix / 'lib').glob(stem + '*')
                         if re.fullmatch(re.escape(stem) + r'(?:\.[0-9]+)*', p.name))
        paths.update(prefix / 'lib/pkgconfig' / value for value in provider['stage_pkgconfig'])
    require(len(paths) < 4096, 'Unexpected backend SDK inventory growth')
    return {p.relative_to(prefix).as_posix(): sha(regular(prefix, p.relative_to(prefix).as_posix()))
            for p in sorted(paths)}


def validate_probe(value):
    require(isinstance(value, dict) and value.get('format') == 1 and value.get('status') == 'PASS',
            'Backend feature probe did not report completed success')
    xml, regex, icu = (value.get(name, {}) for name in NAMES)
    require(all(isinstance(row, dict) for row in (xml, regex, icu)), 'Malformed backend feature observation')
    require(xml.get('version') == VERSIONS['libxml2'] and xml.get('encoded_version') == '21504' and
            xml.get('required_features') is True, 'XML feature probe differs')
    require(regex == {'version': '10.49', 'unicode_version': '17.0.0', 'unicode': 1, 'jit': 0,
                      'never_backslash_c': 1, 'newline': 2, 'bsr': 1, 'captures': True},
            'PCRE2 feature probe differs')
    require(icu.get('version') == VERSIONS['icu'] and icu.get('no_files') is True and
            icu.get('normalization_and_fold') is True and icu.get('locale_data_and_casing') is True and
            icu.get('unicode_version') == '18.0' and
            all(isinstance(icu.get(key), str) and re.fullmatch(r'[0-9]+(?:\.[0-9]+){0,3}', icu[key])
                for key in ('unicode_version', 'data_version')), 'ICU real-data feature probe is incomplete')
    # DataVersion is observed and bound. It is deliberately not guessed from 79.1.
    return value


def validate_closed_proof(prefix, record, providers):
    """Bind retained raw proof and exact provider rows; do not execute subject code."""
    proofs = record.get('proof_files_sha256', {})
    require(isinstance(proofs, dict) and proofs, 'Backend source-build evidence was not retained with SDK')
    for name, digest in proofs.items():
        require(relative(name).startswith(PROOF.as_posix() + '/') and sha(regular(prefix, name)) == digest,
                'Retained backend build/probe/loader evidence differs')
    required = {'provenance/loader-audit.json', 'provenance/backend-feature-probe-build.json',
                'logs/backend-feature-probe-build.log'}

    def proof(name):
        member = (PROOF / relative(name)).as_posix()
        require(member in proofs, 'Required SDK provenance member missing: ' + name)
        return regular(prefix, member)

    builds = record.get('source_builds', {})
    require(isinstance(builds, dict) and set(builds) == set(NAMES), 'Backend completed build inventory differs')
    for name, build in builds.items():
        library, provider = providers[name]
        build_name = completed_build_receipt(name)
        source_name = 'provenance/backend-' + name + '-source.json'
        configuration = 'provenance/backend-' + name + '-configuration.txt'
        required.update((build_name, source_name, configuration))
        require(json.loads(proof(build_name).read_text()) == build and
                build.get('status') == 'PROVIDER_SOURCE_BUILD_COMPLETED' and build.get('provider') == name and
                build.get('inputs') == record['inputs'] and build.get('version') == library['version'] and
                build.get('archive') == provider['archive'], 'Retained completed backend build binding differs')
        source = json.loads(proof(source_name).read_text())
        require(source.get('status') == 'FRESH_SOURCE_EXTRACTED_NOT_BUILT' and source.get('source_tree_reused') is False
                and source.get('inputs') == record['inputs'] and source.get('archive') == provider['archive']
                and sha(proof(source_name)) == build.get('source_preparation_sha256') and
                sha(proof(configuration)) == build.get('configuration_sha256'), 'Retained provider source/configuration differs')
        commands = build.get('commands', [])
        phases = {'backend-' + name + '-' + phase for phase in
                  ('tool-cc', 'tool-cxx', 'tool-make', 'tool-python', 'configure', 'build', 'check', 'install')}
        require(isinstance(commands, list) and len(commands) == len(phases) and
                {row.get('label') for row in commands} == phases, 'Backend source command inventory differs')
        for row in commands:
            label = row['label']
            receipt_name, log_name = 'provenance/' + label + '.json', 'logs/' + label + '.log'
            required.update((receipt_name, log_name))
            actual = json.loads(proof(receipt_name).read_text())
            require(actual == row.get('record') and actual.get('label') == label and
                    actual.get('exit_status') == 0 and actual.get('command')
                    and sha(proof(receipt_name)) == row.get('receipt_sha256')
                    and sha(proof(log_name)) == row.get('log_sha256'), 'Backend completed command proof differs')
    require(set(proofs) == {(PROOF / name).as_posix() for name in required},
            'Backend SDK proof inventory is incomplete or has unexpected members')
    probe_build = json.loads(proof('provenance/backend-feature-probe-build.json').read_text())
    require(probe_build.get('exit_status') == 0 and probe_build.get('command'), 'Retained backend probe build failed')
    loader = json.loads(proof('provenance/loader-audit.json').read_text())
    features = validate_probe(record.get('observed_features'))
    require(loader.get('passed') is True and loader.get('loader_overrides_removed') is True and
            loader.get('backend_feature_probe') == features == loader.get('backend_feature_probe_original'),
            'Retained original/relocated feature observation differs')
    expected_sonames = {s for _, p in providers.values() for s in p['required_sonames']}
    expected_entries = {}
    for field in ('original', 'relocated'):
        entries = loader.get(field, [])
        require(isinstance(entries, list) and expected_sonames <= {row.get('soname') for row in entries},
                'Retained backend SONAME observation is incomplete')
        expected_entries[field] = [row for row in entries if row.get('soname') in expected_sonames]
        for row in expected_entries[field]:
            name = relative(row.get('path'))
            require(name.startswith('lib/') and record['provider_artifacts_sha256'].get(name) == row.get('sha256'),
                    'Retained backend loader artifact differs from staged bytes')
    require(record.get('observed_loader_entries') == expected_entries, 'Retained backend loader subset differs')


def _retain_proof(base, prefix, names):
    result = {}
    for name in sorted(set(names)):
        source = regular(base, name)
        member = (PROOF / relative(name)).as_posix()
        destination = Path(prefix) / member
        destination.parent.mkdir(parents=True, exist_ok=True)
        require(not destination.is_symlink(), 'Linked SDK proof destination')
        shutil.copy2(source, destination)
        require(sha(destination) == sha(source), 'Backend proof changed while copying')
        result[member] = sha(destination)
    return result


def publish_sdk(base, prefix):
    base, prefix = Path(base), Path(prefix)
    identity = inputs(base)
    pending = json.loads(regular(prefix, STATE.as_posix()).read_text())
    require(pending.get('status') == 'BUILD_INCOMPLETE' and pending.get('inputs') == identity,
            'Backend publication requires current incomplete state')
    _, providers = contract(base)
    proof_names, builds = ['provenance/loader-audit.json', 'provenance/backend-feature-probe-build.json',
                           'logs/backend-feature-probe-build.log'], {}
    for name in NAMES:
        path = completed_build_receipt(name)
        build = json.loads(regular(base, path).read_text())
        require(build.get('status') == 'PROVIDER_SOURCE_BUILD_COMPLETED' and build.get('provider') == name
                and build.get('inputs') == identity, 'No completed current source build: ' + name)
        proof_names += [path, 'provenance/backend-' + name + '-source.json',
                        'provenance/backend-' + name + '-configuration.txt']
        require(build.get('commands') and len({row['label'] for row in build['commands']}) == len(build['commands']),
                'Duplicate/missing provider command records')
        phases = {row['label'] for row in build['commands']}
        require({'backend-' + name + '-' + phase for phase in ('configure', 'build', 'check', 'install')} <= phases,
                'Provider source-build phases incomplete')
        for row in build['commands']:
            label = row['label']
            require(re.fullmatch('backend-' + name + r'-[a-z0-9-]+', label), 'Unsafe provider command label')
            receipt, log = 'provenance/' + label + '.json', 'logs/' + label + '.log'
            require(row['record'].get('exit_status') == 0 and sha(regular(base, receipt)) == row['receipt_sha256']
                    and sha(regular(base, log)) == row['log_sha256'], 'Completed provider command evidence changed')
            require(json.loads(regular(base, receipt).read_text()) == row['record'], 'Provider command record differs')
            proof_names += [receipt, log]
        builds[name] = build
    loader = json.loads(regular(base, 'provenance/loader-audit.json').read_text())
    require(loader.get('passed') is True and loader.get('prefix') == str(prefix.resolve()) and
            loader.get('loader_overrides_removed') is True, 'Current private SDK relocation did not pass')
    probe = validate_probe(loader.get('backend_feature_probe'))
    require(loader.get('backend_feature_probe_original') == probe, 'Backend results changed after relocation')
    expected_sonames = {s for _, p in providers.values() for s in p['required_sonames']}
    for field in ('original', 'relocated'):
        entries = loader.get(field, [])
        require(expected_sonames <= {row.get('soname') for row in entries},
                'Observed private backend SONAME inventory is incomplete')
    probe_build = json.loads(regular(base, 'provenance/backend-feature-probe-build.json').read_text())
    require(probe_build.get('exit_status') == 0 and probe_build.get('command'), 'Backend probe was not built successfully')
    state = {'format': 1, 'status': 'READY', 'inputs': identity,
             'provider_artifacts_sha256': artifact_inventory(prefix, providers),
             'source_builds': builds, 'observed_features': probe,
             'observed_loader_entries': {key: [row for row in loader[key] if row.get('soname') in expected_sonames]
                                         for key in ('original', 'relocated')},
             'proof_files_sha256': _retain_proof(base, prefix, proof_names),
             'published_unix_ns': time.time_ns(),
             'scope': 'Current source/profile/output/probe/relocation identity; reuse is not a fresh build or CMotive qualification'}
    validate_closed_proof(prefix, state, providers)
    lock = json.loads(regular(base, 'lock.json').read_text())
    profile, _ = contract(base)
    if 'native_targets' in lock:
        target, expected = native_target(lock, profile)
        state['native_target'] = target
        state['native_elf_profile'] = verify_native_payload(prefix, state['provider_artifacts_sha256'], loader, expected)
    write_json(prefix / STATE, state)
    write_json(base / 'provenance/backend-sdk-state.json', state)
    return state


def verify_sdk(base, prefix):
    base, prefix = Path(base), Path(prefix)
    record = json.loads(regular(prefix, STATE.as_posix()).read_text())
    require(record.get('format') == 1 and record.get('status') == 'READY', 'Backend SDK is incomplete; source build required')
    require(record.get('inputs') == inputs(base), 'Backend SDK source/profile/recipe identity is stale')
    _, providers = contract(base)
    require(record.get('provider_artifacts_sha256') == artifact_inventory(prefix, providers),
            'Backend SDK artifact/header/pkg-config bytes differ')
    validate_closed_proof(prefix, record, providers)
    lock = json.loads(regular(base, 'lock.json').read_text())
    profile, _ = contract(base)
    if 'native_targets' in lock:
        target, expected = native_target(lock, profile)
        require(record.get('native_target') == target and record.get('native_elf_profile') == expected,
                'Backend SDK target/ABI record differs from native host')
        loader = json.loads(regular(prefix, (PROOF / 'provenance/loader-audit.json').as_posix()).read_text())
        verify_native_payload(prefix, record['provider_artifacts_sha256'], loader, expected)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-sdk', type=Path, required=True)
    args = parser.parse_args()
    verify_sdk(Path(__file__).resolve().parent, args.verify_sdk)
    print('Current private XML/regex/Unicode SDK source and artifact identity verified; no new build or product qualification')


if __name__ == '__main__':
    main()
