#!/usr/bin/env python3
"""Evaluate executed evidence; a ready flag or iteration count cannot promote GA."""
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import platform
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
_NATIVE_SPEC = importlib.util.spec_from_file_location(
    'cmotive_native_evidence_for_release', Path(__file__).resolve().with_name('native_evidence.py'))
platform_evidence = importlib.util.module_from_spec(_NATIVE_SPEC)
_NATIVE_SPEC.loader.exec_module(platform_evidence)
_PROVIDER_SPEC = importlib.util.spec_from_file_location(
    'cmotive_provider_imap_evidence_for_release', Path(__file__).resolve().with_name('provider_imap_evidence.py'))
provider_imap_evidence = importlib.util.module_from_spec(_PROVIDER_SPEC)
_PROVIDER_SPEC.loader.exec_module(provider_imap_evidence)
NATIVE_TARGETS = {
    'Linux-x86_64': 'Linux-x86_64',
    'Linux-x86': 'Linux-x86',
    'Windows-x86_64': 'Windows-x86_64',
    'Windows-x86': 'Windows-x86',
    'Windows-arm32': 'Windows-arm',
    'Windows-arm64': 'Windows-aarch64',
    'macOS-x86_64': 'Darwin-x86_64',
    'macOS-arm64': 'Darwin-aarch64',
    'Linux-arm32': 'Linux-arm',
    'Linux-arm64': 'Linux-aarch64',
}
BINARY_PATHS = ('bin/CMotive', 'bin/CMotiveBCC', 'lib/libparrot.so.8.2.0',
                'stdlib/CMotiveAndObjective.exz', 'stdlib/Sys.exz', 'stdlib/SysSTL.exz',
                'libexec/CMotive.exz', 'libexec/CMotiveBCC.exz')
REQUIRED_SUITES = frozenset(('integration', 'driver-hardening', 'compiler-semantics',
    'preprocessor', 'exz-independent', 'numeric-edges', 'original-preprocessor-replay',
    'stdlib-replay', 'stdlib-models', 'distribution-tools',
    'tool-images', 'language-completion', 'sys-stdlib', 'sys-stl', 'parrot-patches',
    'original-semantic-probes', 'main-arguments', 'sys-compatibility', 'native-components',
    'original-language-replay', 'sanitized-commands', 'sys-extended', 'clean-build',
    'release-evidence', 'original-examples-inventory', 'class-value-arrays',
    'legacy-compatibility', 'array-value-models', 'native-evidence', 'formatted-output', 'format-library', 'network-backend',
    'runtime-diagnostics', 'sorting-diagnostic', 'provider-imap-evidence', 'provider-build-records', 'adapter-bindings', 'apache-backend'))
NATIVE_COMPONENTS = frozenset(('exz', 'platform', 'compiler-fuzz', 'preprocessor',
    'host-services', 'extended-bridge', 'format-bridge', 'embedding', 'embedding-lifetime',
    'lifetime-paths', 'master-lifetime', 'callback', 'alarm', 'offsets', 'random', 'integer-opcodes',
    'xml', 'regex', 'unicode'))
VM_COMPONENTS = NATIVE_COMPONENTS - {'exz', 'platform', 'compiler-fuzz', 'preprocessor', 'host-services', 'xml', 'regex', 'unicode'}
BACKEND_NATIVE_MARKERS = {
    'xml': r'^xml: ([1-9][0-9]*) checks passed\n\Z',
    'regex': r'^regex native: ([1-9][0-9]*) checks passed\n\Z',
    'unicode': r'^Unicode native: ([1-9][0-9]*) checks passed\n\Z',
}
BINARY80_SNAPSHOT_INPUTS = (
    'src/host_services.h',
    'src/host_extended.c',
    'src/extended80.c',
    'src/extended80_trig_table.h',
    'src/extended80_parse.c',
    'src/extended80_decimal.c',
    'src/extended80_hex.c',
    'src/extended80_format.h',
    'src/extended80.h',
    'src/extended80_parse.h',
    'src/extended80_hex.h',
    'src/extended80_decimal.h',
)
BACKEND_SNAPSHOT_INPUTS = (
    'src/host_extensions.h', 'src/host_intrinsics.def', 'stdlib/Sys.CMOT',
    'src/host_xml.c', 'src/xml_intrinsics.def', 'stdlib/include/Sys/XML.HMOT', 'tests/test_xml.c', 'tests/test_xml.py',
    'src/host_regex.c', 'src/regex_intrinsics.def', 'stdlib/include/Sys/Regex.HMOT', 'tests/test_regex.c', 'tests/test_regex.py',
    'src/host_unicode.c', 'src/unicode_intrinsics.def', 'stdlib/include/Sys/Unicode.HMOT', 'tests/test_unicode.c', 'tests/test_unicode.py',
)
SANITIZED_SUITES = frozenset(('test_tool_images', 'test_integration',
    'test_compiler_semantics', 'test_language_completion', 'test_main_arguments',
    'test_driver_hardening', 'test_sys_stdlib', 'test_sys_stl',
    'test_sys_compatibility', 'test_sys_extended', 'test_class_value_arrays',
    'test_legacy_compatibility', 'test_array_value_models', 'test_formatted_output', 'test_format_library',
    'test_web_backend', 'test_backend_services', 'test_network_transfer', 'test_ssh_snmp', 'test_tls_quic', 'test_database', 'test_noncopyable',
    'test_xml', 'test_regex', 'test_unicode', 'test_runtime_diagnostics'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(name):
    p = ROOT / 'evidence' / name
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def fingerprint(paths):
    h = hashlib.sha256()
    # Receipts from native Windows, macOS and Linux must identify the same
    # source bytes. Host separators and platform-specific Path ordering are
    # not part of the implementation identity.
    for p in sorted(set(paths), key=lambda item: item.relative_to(ROOT).as_posix()):
        h.update(p.relative_to(ROOT).as_posix().encode() + b'\0' + p.read_bytes() + b'\0')
    return h.hexdigest()


def source_fingerprint():
    """All implementation, core compilation-unit and offline build inputs."""
    paths = [p for p in (ROOT/'src').rglob('*') if p.is_file()]
    paths += [p for p in (ROOT/'stdlib').rglob('*') if p.is_file() and
              p.suffix.upper() in {'.CMOT', '.CMTV', '.HMOT', '.HMTV'}]
    paths += [ROOT/name for name in ('Makefile', 'CMakeLists.txt',
              'tools/bootstrap.sh', 'tools/build_parrot.sh', 'CMakePresets.json',
              'tools/build_native.ps1', 'tools/windows_vs2022.py', 'tools/windows_sdk_bootstrap.py', 'tools/prepare_windows_sdk.py', 'tools/build_cmake.py', 'tools/apply_parrot_patches.pl',
              'vendor/parrot-runtime-patches.json')]
    paths += list((ROOT/'vendor').glob('*.zip'))
    paths += list((ROOT/'vendor').glob('*.patch'))
    paths += platform_evidence.phase2_product_inputs(ROOT) + platform_evidence.windows_layout_inputs(ROOT)
    base = ROOT/'3rd_party'
    if base.is_dir():
        paths += [p for p in base.iterdir() if p.is_file() and p.suffix in {'.json', '.py', '.sh', '.txt', '.md', '.c', '.patch'}]
        for directory in ('downloads', 'licenses', 'test-downloads', 'source-verification'):
            paths += [p for p in (base/directory).rglob('*') if p.is_file()]
    return fingerprint(paths)


def test_fingerprint():
    paths = [p for p in (ROOT/'tests').glob('*') if p.is_file() and p.suffix in {'.py', '.c'}]
    fixtures = ROOT/'tests/fixtures'
    paths += [p for p in fixtures.rglob('*') if p.is_file() and p.suffix not in {'.pyc', '.pyo'}
              and '__pycache__' not in p.relative_to(fixtures).parts[:-1]]
    # Include the pinned, hash-bound numbered corpus in the qualification identity.
    paths += [p for p in (ROOT/'examples/numbered').rglob('*') if p.is_file()]
    paths += platform_evidence.phase2_test_inputs(ROOT)
    paths += [ROOT/name for name in ('stdlib/api-baseline.json', 'tools/qualify_linux.py',
              'tools/release_gate.py', 'tools/package_release.py',
              'tools/check_distribution.py', 'tools/build_examples.sh',
              'tools/qualify_native.py', 'tools/test_host_services.sh',
              'tools/qualify_native_components.py', 'tools/qualify_sanitized_commands.py',
              'tools/check_clean_build.py', 'tools/qualify_race.py',
              'tools/native_evidence.py', 'tools/qualification_preflight.py', 'tools/network_build.py', 'tools/qualify_network.py',
              'tools/diagnose_sorting.py', 'tools/provider_imap_evidence.py')]
    return fingerprint(paths)


def current_binary_hashes():
    paths = list(BINARY_PATHS)
    paths += [p.relative_to(ROOT).as_posix() for p in sorted((ROOT/'3rd_party/install/lib').glob('*.so*')) if p.is_file() and not p.is_symlink()]
    # The threaded backend is an executed product, not only a source recipe.
    # Bind its server, native module and private DSOs to the same receipt.
    apache = ROOT / '3rd_party/apache/install'
    paths += [p.relative_to(ROOT).as_posix() for p in
              [ROOT/'apache/mod_cmotive.so', apache/'bin/httpd']
              if p.is_file() and not p.is_symlink()]
    for directory in ('lib', 'modules'):
        paths += [p.relative_to(ROOT).as_posix() for p in sorted((apache/directory).glob('*.so*'))
                  if p.is_file() and not p.is_symlink()]
    return {name: sha(ROOT/name) if (ROOT/name).is_file() else None for name in paths}


def safe_report_path(name):
    if not isinstance(name, str) or not name or '\\' in name:
        return None
    rel = PurePosixPath(name)
    if rel.is_absolute() or '..' in rel.parts or '.' in rel.parts or str(rel) != name:
        return None
    p = ROOT / rel
    try:
        p.resolve().relative_to(ROOT.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def check_manifest(manifest, required, label):
    errors = []
    if not isinstance(manifest, dict) or not set(required).issubset(manifest):
        return [label + ': missing required input identity']
    for name, expected in manifest.items():
        p = safe_report_path(name)
        if p is None or not isinstance(expected, str) or sha(p) != expected:
            errors.append(label + ': changed or invalid input ' + str(name))
    return errors


def native_receipt_errors(receipt, source_id, test_id, binaries):
    errors = []
    if receipt.get('status') != 'PASS':
        errors.append('Linux native receipt is absent or not PASS')
    if receipt.get('source_fingerprint') != source_id:
        errors.append('Linux native receipt does not match current implementation/build inputs')
    if receipt.get('test_fingerprint') != test_id:
        errors.append('Linux native receipt does not match current test inputs')
    if receipt.get('binary_sha256') != binaries or any(v is None for v in binaries.values()):
        errors.append('Linux native receipt does not match current binary/library artifacts')
    if receipt.get('build_identity_unchanged') is not True or receipt.get('test_identity_unchanged') is not True:
        errors.append('Linux native receipt did not establish unchanged build and test identities')
    host = receipt.get('host', {})
    if host.get('system') != 'Linux' or host.get('machine') != 'x86_64':
        errors.append('Linux native receipt has the wrong host')
    suites = receipt.get('suites', [])
    if not isinstance(suites, list):
        return errors + ['Linux suite receipt list is invalid']
    names = [row.get('name') for row in suites if isinstance(row, dict)]
    if len(names) != len(suites) or len(names) != len(set(names)) or not REQUIRED_SUITES.issubset(names):
        errors.append('Linux receipt is missing required suites or has duplicate/invalid suites')
    for row in suites:
        if not isinstance(row, dict):
            continue
        label = str(row.get('name'))
        if row.get('status') != 'PASS' or row.get('exit') != 0:
            errors.append('Linux suite ' + label + ' is not PASS')
        log = safe_report_path(row.get('log'))
        if log is None or not str(row.get('log', '')).startswith('evidence/') or sha(log) != row.get('log_sha256'):
            errors.append('Linux suite ' + label + ' log is missing or changed')
    return errors


def native_platform_results(source_id, test_id, binaries):
    """Accept only each host's retained and verified execution evidence.

    Linux's complete Make qualification remains a supported receipt. The
    portable CMake receipt independently binds actual installed binaries,
    fixtures, native host/numeric probes, CTest and semantic-suite logs. A
    renamed ELF file, a cross build, a synthetic fixture or a PASS label is
    never sufficient evidence for another host.
    """
    qualified, evidence = [], {}
    linux_errors = native_receipt_errors(read('native-Linux-x86_64.json'),
                                         source_id, test_id, binaries)
    for display, target in NATIVE_TARGETS.items():
        name = 'native-' + target + '-installation.json'
        report = read(name)
        portable_errors = platform_evidence.native_receipt_errors(
            report, ROOT, source_id, test_id, expected_target=target)
        if display == 'Linux-x86_64' and not linux_errors:
            qualified.append(display)
            evidence[display] = {'status': 'PASS', 'receipt': 'evidence/native-Linux-x86_64.json',
                                 'scope': 'Complete Linux Make qualification'}
        elif not portable_errors:
            qualified.append(display)
            evidence[display] = {'status': 'PASS', 'receipt': 'evidence/' + name,
                                 'scope': 'Retained native CMake build and installed execution'}
        else:
            evidence[display] = {'status': 'UNQUALIFIED' if report else 'ABSENT',
                                 'recorded_status': report.get('status', 'ABSENT'),
                                 'receipt': 'evidence/' + name, 'errors': portable_errors}
            if display == 'Linux-x86_64':
                evidence[display]['linux_make_errors'] = linux_errors
    return qualified, [name for name in NATIVE_TARGETS if name not in qualified], evidence


def report_identity_errors(name, script, extra=(), require_pass=True):
    source_id, binaries = source_fingerprint(), current_binary_hashes()
    report = read(name)
    errors = []
    valid_states = {'PASS'} if require_pass else {'PASS', 'FAIL'}
    if report.get('status') not in valid_states:
        errors.append(name + ': absent, incomplete or not in the required result state')
    if report.get('source_fingerprint') != source_id or report.get('binary_sha256') != binaries:
        errors.append(name + ': stale source/build/binary identity')
    if report.get('build_identity_unchanged') is not True or report.get('input_identity_unchanged') is not True:
        errors.append(name + ': unchanged identities not established')
    errors += check_manifest(report.get('input_sha256'), (script, 'tests/evidence_helpers.py', *extra), name)
    if report.get('evidence_errors'):
        errors.append(name + ': contains evidence errors')
    if name in {'original-conformance.json', 'original-language-replay.json'} and (
            report.get('canonical_commands') is not True or
            report.get('compiler_sha256') != binaries['bin/CMotiveBCC'] or
            report.get('vm_sha256') != binaries['bin/CMotive']):
        errors.append(name + ': executed command identities differ from the canonical build')
    return errors


def evidence_log_errors(row, label, path_key='log', digest_key='log_sha256'):
    if not isinstance(row, dict):
        return [label + ': invalid evidence row']
    path = safe_report_path(row.get(path_key))
    if path is None or not str(row.get(path_key, '')).startswith('evidence/') or sha(path) != row.get(digest_key):
        return [label + ': missing or changed execution log']
    return []


def valid_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def retained_path(name):
    """Resolve a qualification work file/directory only inside this project."""
    if not isinstance(name, str) or not name or '\\' in name or '..' in Path(name).parts:
        return None
    path = Path(name)
    if not path.is_absolute():
        path = ROOT/path
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(ROOT.resolve())
        return resolved
    except (OSError, ValueError):
        return None


def retained_manifest_errors(directory, manifest, required, label):
    base = retained_path(directory)
    if base is None or not base.is_dir():
        return [label + ': retained qualification directory is absent or invalid']
    if not isinstance(manifest, dict) or not set(required).issubset(manifest):
        return [label + ': missing required retained artifact identity']
    errors = []
    for name, expected in manifest.items():
        if not isinstance(name, str) or not name or '\\' in name or PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts:
            errors.append(label + ': invalid retained member name')
            continue
        path = retained_path(str(base/name))
        if path is None or not path.is_file() or not path.is_relative_to(base) or not valid_digest(expected) or sha(path) != expected:
            errors.append(label + ': changed or absent retained member ' + name)
    return errors


def command_receipt_errors(rows, required, label, allowed_nonzero=()):
    if not isinstance(rows, list) or not rows:
        return [label + ': command evidence is absent'], {}
    errors, by_name = [], {}
    for row in rows:
        errors += evidence_log_errors(row, label + ': command')
        if not isinstance(row, dict):
            continue
        name = row.get('name')
        if not isinstance(name, str) or not name or name in by_name:
            errors.append(label + ': invalid or duplicate command name')
            continue
        by_name[name] = row
        code = row.get('exit')
        if type(code) is not int or (code != 0 and name not in allowed_nonzero):
            errors.append(label + ': command ' + name + ' did not exit successfully')
        if 'status' in row and row.get('status') != ('PASS' if code == 0 else 'FAIL'):
            errors.append(label + ': contradictory command status ' + name)
    if not set(required).issubset(by_name):
        errors.append(label + ': required command records are missing')
    return errors, by_name


def native_component_errors(report, source_id, test_id, binaries):
    """A label alone cannot qualify a fully instrumented VM/component run."""
    label = 'native-components.json'
    errors = []
    if report.get('status') != 'PASS':
        errors.append(label + ': absent or not PASS')
    if report.get('source_fingerprint') != source_id or report.get('test_fingerprint') != test_id:
        errors.append(label + ': stale implementation or test identity')
    if report.get('build_identity_unchanged') is not True or report.get('test_identity_unchanged') is not True:
        errors.append(label + ': unchanged identities not established')
    if report.get('ordinary_runtime_sha256') != binaries.get('lib/libparrot.so.8.2.0'):
        errors.append(label + ': canonical runtime differs')
    manifest = ROOT/'vendor/parrot-runtime-patches.json'
    if not manifest.is_file() or report.get('patch_manifest_sha256') != sha(manifest):
        errors.append(label + ': changed patch chain')
    if report.get('host', {}).get('system') != 'Linux' or report.get('host', {}).get('machine') != 'x86_64':
        errors.append(label + ': wrong execution host')
    errors += retained_manifest_errors(report.get('instrumented_runtime_tree'), {
        'blib/lib/libparrot.so.8.2.0': report.get('instrumented_runtime_sha256'),
        'include/parrot/config.h': report.get('instrumented_sdk_config_sha256'),
    }, ('blib/lib/libparrot.so.8.2.0', 'include/parrot/config.h'), label + ': instrumented SDK')
    leak_status = report.get('leak_sanitizer', {}).get('status')
    allowed = {'lsan-intentional-leak'}
    if leak_status == 'BLOCKED':
        if report.get('leak_sanitizer', {}).get('claimed_leak_checks') != 0 or 'detect_leaks=0' not in report.get('sanitizer_environment', {}).get('ASAN_OPTIONS', ''):
            errors.append(label + ': blocked leak checker is presented as executed')
        allowed.add('lsan-clean')
    elif leak_status != 'PASS':
        errors.append(label + ': leak-checker outcome was not established')
    required_commands = {'compiler-version', 'lsan-probe-build', 'lsan-clean', 'lsan-intentional-leak', 'parrot-sanitizer-symbols'}
    required_commands |= {mode+'-'+name for mode in ('ordinary', 'sanitized') for name in NATIVE_COMPONENTS}
    required_commands |= {mode+'-'+name+'-build' for mode in ('ordinary', 'sanitized') for name in NATIVE_COMPONENTS if name != 'integer-opcodes'}
    required_commands |= {mode+'-platform-process' for mode in ('ordinary', 'sanitized')}
    found, commands = command_receipt_errors(report.get('commands'), required_commands, label, allowed)
    errors += found
    if leak_status == 'BLOCKED':
        blocked_words = ('Could not attach', 'LeakSanitizer has encountered a fatal error', 'does not work under ptrace', 'Failed suspending threads')
        for name in ('lsan-clean', 'lsan-intentional-leak'):
            row = commands.get(name, {})
            log = safe_report_path(row.get('log'))
            if log is None or not any(word in log.read_text(errors='replace') for word in blocked_words):
                errors.append(label + ': blocked leak checker lacks independent probe evidence')
    elif leak_status == 'PASS':
        probe = commands.get('lsan-intentional-leak', {})
        log = safe_report_path(probe.get('log'))
        if probe.get('exit') in (None, 0) or log is None or 'detected memory leaks' not in log.read_text(errors='replace'):
            errors.append(label + ': intentional leak was not independently detected')
        if 'detect_leaks=1' not in report.get('sanitizer_environment', {}).get('ASAN_OPTIONS', ''):
            errors.append(label + ': leak checking was disabled during qualification')
    components = report.get('components', [])
    if not isinstance(components, list):
        return errors + [label + ': invalid component list']
    expected = {(mode, name) for mode in ('ordinary', 'sanitized') for name in NATIVE_COMPONENTS}
    actual = [(row.get('mode'), row.get('name')) for row in components if isinstance(row, dict)]
    if len(actual) != len(components) or len(actual) != len(set(actual)) or set(actual) != expected:
        errors.append(label + ': required ordinary/sanitized components are missing or duplicated')
    for row in components:
        if not isinstance(row, dict):
            continue
        component = label + ': ' + str(row.get('mode')) + '/' + str(row.get('name'))
        if row.get('status') != 'PASS':
            errors.append(component + ': not PASS')
        if row.get('mode') == 'sanitized' and row.get('name') in VM_COMPONENTS and row.get('whole_vm_instrumented') is not True:
            errors.append(component + ': full VM instrumentation not established')
        errors += evidence_log_errors(row, component, 'run_log', 'run_log_sha256')
        command = commands.get(str(row.get('mode'))+'-'+str(row.get('name')), {})
        if command.get('exit') != 0 or command.get('log') != row.get('run_log') or command.get('log_sha256') != row.get('run_log_sha256'):
            errors.append(component + ': run does not match a successful command record')
        if row.get('name') in BACKEND_NATIVE_MARKERS:
            log = safe_report_path(row.get('run_log'))
            match = re.search(BACKEND_NATIVE_MARKERS[row['name']], log.read_text(errors='replace'), re.MULTILINE) if log is not None else None
            argv = command.get('command', [])
            work = retained_path(report.get('work_directory'))
            binary = work / str(row.get('mode')) / row['name'] if work is not None else None
            if (match is None or type(row.get('checks')) is not int or row['checks'] != int(match.group(1)) or
                    binary is None or not isinstance(argv, list) or len(argv) != 1 or retained_path(argv[0]) != binary):
                errors.append(component + ': new backend native assertions did not finish')
        if row.get('name') != 'integer-opcodes':
            build = commands.get(str(row.get('mode'))+'-'+str(row.get('name'))+'-build', {})
            if build.get('exit') != 0 or build.get('log') != row.get('build_log'):
                errors.append(component + ': build does not match a successful command record')
            work = report.get('work_directory')
            if isinstance(work, str):
                member = str(row.get('mode'))+'/'+str(row.get('name'))
                errors += retained_manifest_errors(work, {member: row.get('binary_sha256')}, (member,), component)
            else:
                errors.append(component + ': retained component binary directory is absent')
        if row.get('name') == 'platform':
            launch = row.get('process_launch', {})
            if launch.get('status') != 'PASS':
                errors.append(component + ': native process launch did not pass')
            errors += evidence_log_errors(launch, component + ' process launch')
            command = commands.get(str(row.get('mode'))+'-platform-process', {})
            if command.get('exit') != 0 or command.get('log') != launch.get('log') or command.get('log_sha256') != launch.get('log_sha256'):
                errors.append(component + ': process launch differs from a successful command record')
    return errors


def network_snapshot_errors(report, label):
    """Diagnostic snapshots bind the complete SDK, peer tools and locked sources."""
    sdk = {p.relative_to(ROOT).as_posix():sha(p) for p in (ROOT/'3rd_party/install').rglob('*') if p.is_file()}
    peers = {p.relative_to(ROOT).as_posix():sha(p) for p in (ROOT/'3rd_party/test-tools').rglob('*')
             if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'}
    base = ROOT/'3rd_party'
    paths = [p for p in base.glob('*') if p.is_file() and p.suffix in {'.json','.py','.sh','.txt','.md','.c','.patch'}]
    paths += [p for name in ('downloads','licenses','test-downloads','source-verification') for p in (base/name).rglob('*') if p.is_file()]
    sources = {p.relative_to(ROOT).as_posix():sha(p) for p in paths}
    errors = []
    try:
        platform_evidence._network_build_module().verify_sdk(ROOT)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        errors.append(label + ': diagnostic SDK source-build identity is invalid: ' + str(error))
    if not sdk or report.get('network_sdk_sha256') != sdk:
        errors.append(label + ': complete diagnostic SDK identity is missing or changed')
    if not peers or report.get('peer_tool_sha256') != peers:
        errors.append(label + ': complete diagnostic test-peer identity is missing or changed')
    expected = {**sdk, **peers, **sources}
    inputs = report.get('snapshot_input_sha256', {})
    if not isinstance(inputs, dict) or any(inputs.get(name) != value for name,value in expected.items()):
        errors.append(label + ': diagnostic snapshot omitted SDK, test-peer or locked-source inputs')
    errors += retained_manifest_errors(report.get('snapshot_directory'), expected, tuple(expected), label + ': diagnostic dependencies')
    return errors


def sanitizer_pin_errors(report, expected_sonames, label):
    """Validate retained detector inventory; loader observation is a separate audit."""
    try:
        inventory = platform_evidence._sanitizer_runtime_inventory(report.get('sanitizer_runtime_sha256'))
    except (OSError, ValueError) as error:
        return [label + ': invalid diagnostic sanitizer runtime pins: ' + str(error)]
    if set(inventory) != set(expected_sonames):
        return [label + ': diagnostic sanitizer runtime pins require exactly ' + ', '.join(sorted(expected_sonames))]
    return []


def windows_snapshot_inputs():
    return ("tools/windows_vs2022.py", "tools/prepare_windows_sdk.py", "tools/build_cmake.py") + tuple(
        p.relative_to(ROOT).as_posix() for p in platform_evidence.windows_layout_inputs(ROOT))


def sanitized_command_errors(report, source_id, test_id, binaries, components):
    label = 'sanitized-commands.json'
    errors = []
    if report.get('status') != 'PASS':
        errors.append(label + ': absent or not PASS')
    errors += sanitizer_pin_errors(report, ('libasan.so.8', 'libubsan.so.1'), label)
    if report.get('source_fingerprint') != source_id or report.get('test_fingerprint') != test_id or report.get('binary_sha256') != binaries:
        errors.append(label + ': stale canonical implementation, test or binary identity')
    errors += network_snapshot_errors(report, label)
    for flag in ('build_identity_unchanged', 'test_identity_unchanged',
                 'source_identity_unchanged', 'binary_identity_unchanged',
                 'artifact_identity_unchanged', 'snapshot_identity_unchanged',
                 'canonical_inputs_match_snapshot'):
        if report.get(flag) is not True:
            errors.append(label + ': ' + flag + ' not established')
    if not report.get('runtime_sha256') or report.get('runtime_sha256') != components.get('instrumented_runtime_sha256'):
        errors.append(label + ': runtime differs from the instrumented component qualification')
    required = ('tools/qualify_sanitized_commands.py', 'tools/release_gate.py',
                'src/compiler.c', 'src/host_bridge.c', 'src/host_services.c',
                'src/driver.c', 'vendor/parrot-runtime-patches.json') + BACKEND_SNAPSHOT_INPUTS + BINARY80_SNAPSHOT_INPUTS + windows_snapshot_inputs()
    errors += check_manifest(report.get('snapshot_input_sha256'), required, label)
    errors += retained_manifest_errors(report.get('snapshot_directory'), report.get('snapshot_input_sha256'), required, label + ': snapshot inputs')
    suites = report.get('suites', [])
    if not isinstance(suites, list):
        return errors + [label + ': invalid suite list']
    names = [row.get('name') for row in suites if isinstance(row, dict)]
    if len(names) != len(suites) or len(names) != len(set(names)) or not SANITIZED_SUITES.issubset(names):
        errors.append(label + ': required instrumented command suites are missing or duplicated')
    for row in suites:
        if not isinstance(row, dict):
            continue
        if row.get('status') != 'PASS' or row.get('exit') != 0:
            errors.append(label + ': suite ' + str(row.get('name')) + ' did not pass')
        errors += evidence_log_errors(row, label + ': suite')
    required_commands = {'link-CMotive', 'link-CMotiveBCC', 'link-build-tool-images', 'tool-images',
                         'library-CMotiveAndObjective', 'library-Sys', 'library-SysSTL'}
    found, _ = command_receipt_errors(report.get('commands'), required_commands, label)
    errors += found
    artifacts = report.get('artifact_sha256', {})
    if not isinstance(artifacts, dict) or not set(BINARY_PATHS).issubset(artifacts):
        errors.append(label + ': required instrumented commands, images or libraries are absent')
    elif artifacts.get('lib/libparrot.so.8.2.0') != report.get('runtime_sha256'):
        errors.append(label + ': instrumented command library differs from tested runtime')
    errors += retained_manifest_errors(report.get('snapshot_directory'), artifacts, BINARY_PATHS, label + ': instrumented artifacts')
    return errors


def clean_build_errors(report, source_id, test_id, binaries):
    label = 'clean-build-reproducibility.json'
    errors = []
    if report.get('status') != 'PASS':
        errors.append(label + ': absent or not PASS')
    if report.get('source_fingerprint') != source_id or report.get('test_fingerprint') != test_id or report.get('binary_sha256') != binaries:
        errors.append(label + ': stale implementation, test or binary identity')
    if report.get('host', {}).get('system') != 'Linux' or report.get('host', {}).get('machine') != 'x86_64':
        errors.append(label + ': wrong execution host')
    for flag in ('build_identity_unchanged', 'test_identity_unchanged',
                 'input_identity_unchanged', 'snapshot_identity_unchanged', 'all_exz_byte_identical'):
        if report.get(flag) is not True:
            errors.append(label + ': ' + flag + ' not established')
    expected = {name for name in BINARY_PATHS if name.endswith('.exz')}
    expected |= {str(path.relative_to(ROOT).with_suffix('.exz'))
                 for path in (ROOT/'examples').rglob('*') if path.is_file() and
                 path.relative_to(ROOT).parts[:2] != ('examples', 'numbered') and
                 path.suffix.upper() in {'.CMOT', '.CMTV', '.HMOT', '.HMTV'}}
    if report.get('expected_exz_paths') != sorted(expected) or report.get('expected_exz_count') != len(expected) or report.get('byte_identical_exz_count') != len(expected):
        errors.append(label + ': incomplete required archive inventory')
    canonical = report.get('canonical_exz_sha256', {})
    errors += check_manifest(canonical, expected, label + ': canonical archives')
    required_inputs = ('tools/check_clean_build.py', 'tools/release_gate.py',
                       'tools/bootstrap.sh', 'tools/build_parrot.sh', 'tools/build_examples.sh',
                       'tools/apply_parrot_patches.pl', 'vendor/parrot-runtime-patches.json',
                       'Makefile', 'src/compiler.c', 'src/driver.c',
                       '3rd_party/build.py', '3rd_party/build_native.py', '3rd_party/relocate.py',
                       '3rd_party/lock.json', '3rd_party/runtime-feature-probe.c', '3rd_party/sqlite-feature-test.c')
    if (ROOT/'examples/numbered').is_dir():
        required_inputs += ('tests/run_numbered_examples.py',)
        required_inputs += tuple(p.relative_to(ROOT).as_posix()
                                 for p in sorted((ROOT/'examples/numbered').rglob('*')) if p.is_file())
    errors += check_manifest(report.get('input_sha256'), required_inputs, label)
    snapshot = report.get('snapshot_input_sha256', {})
    snapshot_required = tuple(name for name in required_inputs if name not in {'tools/check_clean_build.py', 'tools/release_gate.py'})
    errors += check_manifest(snapshot, snapshot_required, label + ': snapshot inputs')
    commands_required = {build+'-'+action for build in ('first', 'second') for action in (
        'bootstrap', 'verify-patches', 'examples', 'version-CMotive', 'version-CMotiveBCC',
        'loader-CMotive', 'loader-CMotiveBCC', 'loader-build-tool-images', 'loader-parrot')}
    found, commands = command_receipt_errors(report.get('commands'), commands_required, label)
    errors += found
    builds = report.get('builds', [])
    if not isinstance(builds, list):
        return errors + [label + ': invalid build list']
    if len(builds) != 2 or {row.get('name') for row in builds if isinstance(row, dict)} != {'first', 'second'}:
        errors.append(label + ': exactly two distinct fresh builds are required')
    directories = [retained_path(row.get('directory')) for row in builds if isinstance(row, dict)]
    if len(directories) != 2 or None in directories or len(set(directories)) != 2:
        errors.append(label + ': two distinct retained source builds are required')
    fresh_provider_owners = set()
    fresh_provider_source_roots = set()
    for build in builds:
        if not isinstance(build, dict):
            errors.append(label + ': invalid build record')
            continue
        if build.get('status') != 'PASS' or build.get('clean_start') is not True or build.get('source_inputs_unchanged') is not True:
            errors.append(label + ': fresh source-only build did not pass unchanged')
        if build.get('exz_sha256') != canonical:
            errors.append(label + ': rebuilt archive digests differ from canonical outputs')
        directory = build.get('directory')
        errors += retained_manifest_errors(directory, snapshot, snapshot_required, label + ': copied source')
        errors += retained_manifest_errors(directory, build.get('exz_sha256'), expected, label + ': rebuilt archives')
        native_names = ('bin/CMotive', 'bin/CMotiveBCC', 'bin/build-tool-images', 'lib/libparrot.so.8.2.0')
        native = build.get('native_sha256', {})
        errors += retained_manifest_errors(directory, native, native_names, label + ': native rebuild')
        sdk = retained_path(str(Path(directory)/'vendor/parrot-master')) if isinstance(directory, str) else None
        if sdk is not None:
            errors += retained_manifest_errors(str(sdk), {
                'include/parrot/config.h': build.get('sdk_config_sha256'),
                'blib/lib/libparrot.so.8.2.0': native.get('lib/libparrot.so.8.2.0') if isinstance(native, dict) else None,
            }, ('include/parrot/config.h', 'blib/lib/libparrot.so.8.2.0'), label + ': rebuilt SDK')
        else:
            errors.append(label + ': rebuilt SDK is absent')
        external_path = safe_report_path(build.get('third_party_source_build'))
        expected_external = str(PurePosixPath(directory)/'3rd_party/provenance/source-build.json') if isinstance(directory, str) else None
        if external_path is None or build.get('third_party_source_build') != expected_external or sha(external_path) != build.get('third_party_source_build_sha256'):
            errors.append(label + ': rebuilt third-party source receipt is missing or changed')
        else:
            try:
                external = json.loads(external_path.read_text())
                lock = json.loads((ROOT/'3rd_party/lock.json').read_text())
                if not isinstance(external, dict):
                    raise ValueError('third-party build receipt must be an object')
                if (external.get('mode') != 'source-build' or external.get('fresh_source_build_commands_executed') is not True or
                        external.get('exit_status') != 0 or external.get('libraries') != lock['libraries'] or
                        external.get('recipe_sha256') != sha(ROOT/'3rd_party/build_native.py') or
                        external.get('lock_sha256') != sha(ROOT/'3rd_party/lock.json')):
                    errors.append(label + ': private SDK was not built from current locked sources')
                rebuilt = retained_path(directory)
                if rebuilt is None:
                    raise ValueError('rebuilt SDK directory is absent')
                helper = platform_evidence._network_build_module()
                owner_digest = helper.verify_fresh_source_claim(rebuilt, external)
                if owner_digest in fresh_provider_owners:
                    errors.append(label + ': fresh provider source-build owner reused across clean builds')
                fresh_provider_owners.add(owner_digest)
                source_root = external['private_source_root']
                if source_root in fresh_provider_source_roots:
                    errors.append(label + ': fresh provider source root reused across clean builds')
                fresh_provider_source_roots.add(source_root)
                states = helper.verify_sdk(rebuilt)
                curl_state, backend_state = states['curl_patch'], states['backend_providers']
                if (external.get('curl_modification_state_sha256') != sha(rebuilt/'3rd_party/install/share/cmotive/curl-modification.json') or
                        external.get('curl_modification_inputs') != curl_state['inputs'] or
                        external.get('backend_provider_state_sha256') != sha(rebuilt/'3rd_party/install/share/cmotive/backend-providers.json') or
                        external.get('backend_provider_inputs') != backend_state['inputs'] or
                        external.get('backend_observed_features') != backend_state['observed_features']):
                    errors.append(label + ': current provider source-build/probe/artifact binding differs')
            except (ValueError, OSError, KeyError, TypeError, RuntimeError):
                errors.append(label + ': malformed third-party build receipt')
        dependency_manifest = build.get('third_party_sdk_sha256')
        dependency_required = ('3rd_party/install/include/curl/curl.h', '3rd_party/install/include/sqlite3.h',
                               '3rd_party/install/lib/libcurl.so.4', '3rd_party/install/lib/libsqlite3.so.0',
                               '3rd_party/install/include/libxml2/libxml/parser.h', '3rd_party/install/include/pcre2.h',
                               '3rd_party/install/include/unicode/uvernum.h',
                               '3rd_party/install/lib/libxml2.so.16', '3rd_party/install/lib/libpcre2-8.so.0',
                               '3rd_party/install/lib/libicuuc.so.79', '3rd_party/install/lib/libicudata.so.79',
                               '3rd_party/install/bin/cmotive-backend-probe',
                               '3rd_party/install/share/cmotive/curl-modification.json',
                               '3rd_party/install/share/cmotive/backend-providers.json')
        errors += retained_manifest_errors(directory, dependency_manifest, dependency_required, label + ': rebuilt private SDK')
        sdk_root = retained_path(str(Path(directory)/'3rd_party/install')) if isinstance(directory, str) else None
        if sdk_root is None or not sdk_root.is_dir():
            errors.append(label + ': rebuilt private SDK directory is absent')
        else:
            sdk_paths = [path for path in sdk_root.rglob('*') if path.is_file()]
            measured_sdk = {'3rd_party/install/' + path.relative_to(sdk_root).as_posix(): sha(path) for path in sdk_paths}
            if any(path.is_symlink() for path in sdk_paths) or dependency_manifest != measured_sdk:
                errors.append(label + ': complete rebuilt private SDK inventory differs')
        resolutions = build.get('loader_resolution', [])
        required_binaries = {'bin/CMotive', 'bin/CMotiveBCC', 'bin/build-tool-images', 'vendor/parrot-master/parrot'}
        if not isinstance(resolutions, list):
            errors.append(label + ': invalid loader evidence')
            continue
        if len(resolutions) != 4 or {row.get('binary') for row in resolutions if isinstance(row, dict)} != required_binaries:
            errors.append(label + ': own-runtime resolution is incomplete')
        for row in resolutions:
            if not isinstance(row, dict) or row.get('own_rebuilt_runtime') is not True:
                errors.append(label + ': a rebuilt command did not use its own rebuilt runtime')
            errors += evidence_log_errors(row, label + ': loader')
            if not isinstance(row, dict):
                continue
            expected_library = ('vendor/parrot-master/blib/lib/libparrot.so.8.2.0' if row.get('binary') == 'vendor/parrot-master/parrot'
                                else 'lib/libparrot.so.8.2.0')
            expected_path = retained_path(str(Path(directory)/expected_library)) if isinstance(directory, str) else None
            if expected_path is None or retained_path(row.get('resolved_library')) != expected_path or not isinstance(native, dict) or row.get('runtime_sha256') != native.get('lib/libparrot.so.8.2.0'):
                errors.append(label + ': loader record does not identify its own freshly built runtime')
            command_name = str(build.get('name'))+'-loader-'+Path(str(row.get('binary'))).name
            command = commands.get(command_name, {})
            if command.get('exit') != 0 or command.get('log') != row.get('log') or command.get('log_sha256') != row.get('log_sha256'):
                errors.append(label + ': loader record differs from its executed command')
            if row.get('binary', '').startswith('bin/'):
                loaded = row.get('private_network_sha256')
                sonames = row.get('private_network_sonames')
                prefix = str(PurePosixPath(directory)/'3rd_party/install/lib')+'/' if isinstance(directory, str) else ''
                stems = {stem for values in platform_evidence.PRIVATE_LIBRARY_STEMS.values() for stem in values}
                if (not isinstance(loaded, dict) or not isinstance(sonames, dict) or not prefix or
                        any(not isinstance(name, str) or not name.startswith(prefix) for name in loaded) or
                        set(sonames.values()) != set(loaded) or
                        any(not isinstance(name, str) or not any(name == stem or name.startswith(stem + '.') for stem in stems) for name in sonames) or
                        not all(any(name == stem or name.startswith(stem + '.') for name in sonames) for stem in stems)):
                    errors.append(label + ': fresh command did not identify all private dependency libraries')
                else:
                    errors += check_manifest(loaded, set(loaded), label + ': freshly loaded private dependencies')
                    log = safe_report_path(row.get('log'))
                    observed = {}
                    snapshot_root = retained_path(directory)
                    private_root = snapshot_root / '3rd_party/install/lib' if snapshot_root is not None else None
                    if (log is not None and sha(log) == row.get('log_sha256') and
                            command.get('exit') == 0 and command.get('status') == 'PASS' and
                            command.get('log') == row.get('log') and
                            command.get('log_sha256') == row.get('log_sha256')):
                        for soname, resolved in re.findall(r'^\s*(\S+)\s*=>\s*(.*?)\s+\(0x[0-9a-fA-F]+\)\s*$', log.read_text(errors='replace'), re.MULTILINE):
                            if not any(soname == stem or soname.startswith(stem + '.') for stem in stems):
                                continue
                            # ldd preserves $ORIGIN/../ spellings. Normalize
                            # only authenticated absolute observations; receipt
                            # paths retain the generic lexical traversal ban.
                            path = None
                            if Path(resolved).is_absolute() and '\\' not in resolved:
                                try:
                                    candidate = Path(resolved).resolve(strict=True)
                                    if (private_root is not None and candidate.is_file() and
                                            candidate.is_relative_to(private_root)):
                                        path = candidate
                                except (OSError, ValueError, RuntimeError):
                                    pass
                            if soname in observed or path is None:
                                errors.append(label + ': duplicate or external private dependency in loader output')
                            else:
                                observed[soname] = path.relative_to(ROOT.resolve()).as_posix()
                    if observed != sonames:
                        errors.append(label + ': private dependency inventory differs from the executed loader output')
    comparisons = report.get('comparisons', [])
    if not isinstance(comparisons, list):
        return errors + [label + ': invalid comparisons']
    names = [row.get('path') for row in comparisons if isinstance(row, dict)]
    if len(names) != len(comparisons) or len(names) != len(set(names)) or set(names) != expected:
        errors.append(label + ': missing or duplicate archive comparison')
    for row in comparisons:
        if not isinstance(row, dict):
            continue
        reference = canonical.get(row.get('path')) if isinstance(canonical, dict) else None
        if not reference or any(row.get(key) != reference for key in ('canonical_sha256', 'first_sha256', 'second_sha256')) or any(
                row.get(key) is not True for key in ('builds_byte_identical', 'first_matches_canonical', 'second_matches_canonical')):
            errors.append(label + ': archive comparison did not establish equality')
    logs = report.get('logs', [])
    if not isinstance(logs, list):
        errors.append(label + ': invalid runtime log list')
    else:
        required_logs = {'evidence/clean-build-'+build+'-'+name for build in ('first', 'second')
                         for name in ('parrot-configure.log', 'parrot-build.log', 'parrot-version.txt')}
        names = [row.get('log') for row in logs if isinstance(row, dict)]
        if len(names) != len(logs) or len(names) != len(set(names)) or not required_logs.issubset(names):
            errors.append(label + ': missing or duplicated fresh runtime build logs')
        for row in logs:
            errors += evidence_log_errors(row, label + ': runtime build')
    return errors


def race_receipt_errors(report, source_id, test_id, binaries):
    label = 'race-qualification.json'
    errors = []
    if report.get('first_race'):
        errors.append(label + ': an observed runtime race remains in the receipt')
    if report.get('status') != 'PASS' or report.get('detector_available') is not True or report.get('whole_vm_instrumented') is not True:
        errors.append(label + ': complete instrumented execution is absent or not PASS')
    errors += sanitizer_pin_errors(report, ('libtsan.so.2',), label)
    if report.get('source_fingerprint') != source_id or report.get('test_fingerprint') != test_id or report.get('binary_sha256') != binaries:
        errors.append(label + ': stale canonical identities')
    errors += network_snapshot_errors(report, label)
    for flag in ('snapshot_identity_unchanged', 'canonical_inputs_match_snapshot', 'source_identity_unchanged',
                 'test_identity_unchanged', 'canonical_binary_identity_unchanged', 'artifact_identity_unchanged',
                 'instrumented_runtime_identity_unchanged'):
        if report.get(flag) is not True:
            errors.append(label + ': ' + flag + ' not established')
    required_inputs = ('tools/qualify_race.py', 'tools/release_gate.py', 'src/compiler.c',
                       'src/host_services.c', 'src/host_bridge.c', 'vendor/parrot-runtime-patches.json') + BACKEND_SNAPSHOT_INPUTS + BINARY80_SNAPSHOT_INPUTS + windows_snapshot_inputs()
    errors += check_manifest(report.get('snapshot_input_sha256'), required_inputs, label)
    errors += retained_manifest_errors(report.get('snapshot_directory'), report.get('snapshot_input_sha256'), required_inputs, label + ': copied inputs')
    errors += retained_manifest_errors(report.get('snapshot_directory'), report.get('artifact_sha256'), BINARY_PATHS, label + ': artifacts')
    errors += retained_manifest_errors(report.get('instrumented_runtime_tree'), {
        'blib/lib/libparrot.so.8.2.0': report.get('instrumented_runtime_sha256'),
        'include/parrot/config.h': report.get('instrumented_sdk_config_sha256'),
    }, ('blib/lib/libparrot.so.8.2.0', 'include/parrot/config.h'), label + ': instrumented SDK')
    artifacts = report.get('artifact_sha256', {})
    if not isinstance(artifacts, dict) or artifacts.get('lib/libparrot.so.8.2.0') != report.get('instrumented_runtime_sha256'):
        errors.append(label + ': command runtime differs from the instrumented SDK')
    native_components = {'host-services', 'xml', 'regex', 'unicode'}
    components_required = native_components | {'embedding', 'embedding-lifetime', 'lifetime-paths', 'extended-bridge', 'format-bridge', 'callback', 'alarm'}
    suites_required = {'test_tool_images', 'test_sys_stdlib', 'test_sys_stl', 'test_sys_compatibility', 'test_sys_extended', 'test_class_value_arrays', 'test_array_value_models', 'test_formatted_output', 'test_format_library', 'test_web_backend', 'test_backend_services', 'test_network_transfer', 'test_ssh_snmp', 'test_tls_quic', 'test_database', 'test_noncopyable', 'test_xml', 'test_regex', 'test_unicode'}
    commands_required = {'probe-build-clean', 'probe-build-intentional-race', 'probe-clean', 'probe-intentional-race',
                         'parrot-patches', 'parrot-configure', 'parrot-build', 'parrot-symbols', 'command-images',
                         'command-link-CMotive', 'command-link-CMotiveBCC', 'command-link-build-tool-images',
                         'library-CMotiveAndObjective', 'library-Sys', 'library-SysSTL'}
    commands_required |= components_required | {name+'-build' for name in components_required} | suites_required
    commands_required.add('unicode-concurrent-first')
    rows = report.get('commands')
    if report.get('runtime_reused') is True:
        record = report.get('runtime_build_receipt', {})
        path = safe_report_path(record.get('path')) if isinstance(record, dict) else None
        previous = {}
        if path is None or sha(path) != record.get('sha256'):
            errors.append(label + ': reused runtime build receipt is absent or changed')
        else:
            try:
                previous = json.loads(path.read_text())
                if not isinstance(previous, dict):
                    previous = {}
            except (OSError, ValueError):
                pass
        originals = previous.get('commands', [])
        originals = {row.get('name'): row for row in originals if isinstance(row, dict)} if isinstance(originals, list) else {}
        build_rows = report.get('runtime_build_commands')
        names = [row.get('name') for row in build_rows if isinstance(row, dict)] if isinstance(build_rows, list) else []
        if len(names) != 3 or set(names) != {'parrot-patches', 'parrot-configure', 'parrot-build'}:
            errors.append(label + ': incomplete reused runtime build commands')
        if isinstance(build_rows, list):
            for row in build_rows:
                if not isinstance(row, dict) or originals.get(row.get('name')) != row:
                    errors.append(label + ': reused build record differs from its retained original')
            if isinstance(rows, list):
                rows = rows + build_rows
        for key in ('compiler_sha256', 'patch_manifest_sha256', 'instrumented_runtime_sha256', 'instrumented_sdk_config_sha256'):
            if not valid_digest(report.get(key)) or previous.get(key) != report.get(key):
                errors.append(label + ': reused runtime identity differs: ' + key)
    manifest = ROOT/'vendor/parrot-runtime-patches.json'
    if not manifest.is_file() or report.get('patch_manifest_sha256') != sha(manifest):
        errors.append(label + ': runtime patch manifest differs')
    # The deliberate race must fail with the detector's configured status66.
    # Preserve its original PASS expectation while normalizing only this known
    # nonzero oracle for the generic command consistency check.
    normalized = [] if isinstance(rows, list) else None
    if isinstance(rows, list):
        for row in rows:
            copy = dict(row) if isinstance(row, dict) else row
            if isinstance(copy, dict) and copy.get('name') == 'probe-intentional-race':
                if copy.get('status') != 'PASS' or copy.get('exit') != 66:
                    errors.append(label + ': expected-race detector oracle did not pass')
                copy.pop('status', None)
            normalized.append(copy)
    found, commands = command_receipt_errors(normalized, commands_required, label, {'probe-intentional-race'})
    errors += found
    symbols = safe_report_path(commands.get('parrot-symbols', {}).get('log'))
    if symbols is None or '__tsan_' not in symbols.read_text(errors='replace'):
        errors.append(label + ': retained runtime does not establish TSan instrumentation')
    for name, row in commands.items():
        if name == 'probe-intentional-race':
            continue
        log = safe_report_path(row.get('log'))
        if log is not None and 'ThreadSanitizer: data race' in log.read_text(errors='replace'):
            errors.append(label + ': observed race in ' + name)
    for name, expected in (('probe-clean', 'counter=400000'), ('probe-intentional-race', 'ThreadSanitizer: data race')):
        log = safe_report_path(commands.get(name, {}).get('log'))
        if log is None or expected not in log.read_text(errors='replace'):
            errors.append(label + ': missing independent detector oracle ' + name)
    components = report.get('components', [])
    if not isinstance(components, list):
        errors.append(label + ': invalid component records')
        components = []
    names = [row.get('name') for row in components if isinstance(row, dict)]
    if len(names) != len(components) or len(names) != len(set(names)) or set(names) != components_required:
        errors.append(label + ': required component scope is incomplete or duplicated')
    for row in components:
        if not isinstance(row, dict):
            continue
        name = row.get('name')
        if row.get('status') != 'PASS' or (name not in native_components and row.get('whole_vm_instrumented') is not True):
            errors.append(label + ': component did not pass with required instrumentation')
        errors += evidence_log_errors(row, label + ': component', 'run_log', 'run_log_sha256')
        command = commands.get(name, {})
        if command.get('exit') != 0 or command.get('log') != row.get('run_log') or command.get('log_sha256') != row.get('run_log_sha256'):
            errors.append(label + ': component does not match its executed command')
        errors += retained_manifest_errors(report.get('work_directory'), {name: row.get('binary_sha256')}, (name,), label + ': component binary')
        if name in BACKEND_NATIVE_MARKERS:
            log = safe_report_path(row.get('run_log'))
            match = re.search(BACKEND_NATIVE_MARKERS[name], log.read_text(errors='replace'), re.MULTILINE) if log is not None else None
            build_argv = commands.get(name + '-build', {}).get('command', [])
            expected_source = 'tests/test_' + name + '.c'
            argv = command.get('command', [])
            work = retained_path(report.get('work_directory'))
            binary = work / name if work is not None else None
            if (match is None or type(row.get('checks')) is not int or row['checks'] != int(match.group(1)) or
                    row.get('whole_vm_instrumented') is not False or row.get('external_provider_instrumented') is not False or
                    not isinstance(build_argv, list) or '-fsanitize=thread' not in build_argv or
                    build_argv.count(expected_source) != 1 or 'src/host_' + name + '.c' in build_argv or
                    binary is None or not isinstance(argv, list) or len(argv) != 1 or retained_path(argv[0]) != binary):
                errors.append(label + ': backend adapter assertion or first-party TSan profile differs: ' + str(name))
        if name == 'unicode':
            first = row.get('concurrent_first_use', {})
            executed = commands.get('unicode-concurrent-first', {})
            log = safe_report_path(first.get('log')) if isinstance(first, dict) else None
            output = log.read_text(errors='replace') if log is not None else ''
            match = re.fullmatch(r'Unicode group concurrent_first_use: ([1-9][0-9]*) checks passed\nUnicode native: \1 checks passed\n', output)
            argv = executed.get('command', [])
            work = retained_path(report.get('work_directory'))
            binary = work / 'unicode' if work is not None else None
            if (not isinstance(first, dict) or first.get('command') != 'unicode-concurrent-first' or
                    first.get('log') != executed.get('log') or first.get('log_sha256') != executed.get('log_sha256') or
                    log is None or sha(log) != first.get('log_sha256') or match is None or
                    type(first.get('checks')) is not int or first['checks'] != int(match.group(1)) or
                    binary is None or not isinstance(argv, list) or len(argv) != 2 or retained_path(argv[0]) != binary or argv[1] != 'concurrent-first'):
                errors.append(label + ': fresh-process Unicode simultaneous initialization is incomplete')
    audit_record = report.get('native_backend_loader_audit', {})
    audit_path = retained_path(audit_record.get('path')) if isinstance(audit_record, dict) else None
    work = retained_path(report.get('work_directory'))
    snapshot = retained_path(report.get('snapshot_directory'))
    try:
        if audit_path is None or work is None or snapshot is None or sha(audit_path) != audit_record.get('sha256'):
            raise ValueError('retained native backend loader audit is missing or changed')
        expected_audit = platform_evidence.audit_linux_runtime(work, [work / name for name in ('xml', 'regex', 'unicode')],
            platform_evidence.runtime_libraries(snapshot / '3rd_party/install/lib'),
            sanitizer_pins=report.get('sanitizer_runtime_sha256'))
        if json.loads(audit_path.read_text()) != expected_audit:
            raise ValueError('native backend loader observation differs from the exact TSan pins/private SDK')
    except (OSError, ValueError, TypeError, KeyError) as error:
        errors.append(label + ': ' + str(error))
    suites = report.get('suites', [])
    if not isinstance(suites, list):
        errors.append(label + ': invalid interpreted-suite records')
        suites = []
    names = [row.get('name') for row in suites if isinstance(row, dict)]
    if len(names) != len(suites) or len(names) != len(set(names)) or set(names) != suites_required:
        errors.append(label + ': required managed-task suites are incomplete or duplicated')
    for row in suites:
        if not isinstance(row, dict):
            continue
        if row.get('status') != 'PASS' or row.get('exit') != 0 or commands.get(row.get('name')) != row:
            errors.append(label + ': interpreted suite does not match a passing executed command')
        errors += evidence_log_errors(row, label + ': interpreted suite')
    if report.get('completed_native_components') != len(native_components) or report.get('completed_whole_vm_components') != len(components_required - native_components) or report.get('completed_interpreted_suites') != len(suites_required):
        errors.append(label + ': recorded completion totals differ from required scope')
    if report.get('host', {}).get('system') != 'Linux' or report.get('host', {}).get('machine') != 'x86_64':
        errors.append(label + ': wrong execution host')
    return errors


def evidence_freshness_errors():
    source_id, test_id, binaries = source_fingerprint(), test_fingerprint(), current_binary_hashes()
    errors = native_receipt_errors(read('native-Linux-x86_64.json'), source_id, test_id, binaries)
    components = read('native-components.json')
    errors += native_component_errors(components, source_id, test_id, binaries)
    errors += sanitized_command_errors(read('sanitized-commands.json'), source_id, test_id, binaries, components)
    errors += clean_build_errors(read('clean-build-reproducibility.json'), source_id, test_id, binaries)
    errors += network_receipt_errors(read('network-qualification.json'), source_id, test_id, binaries)
    reports = (
        ('integration-report.json', 'tests/test_integration.py', ()),
        ('stdlib-replay-report.json', 'tests/test_stdlib_replay.py', ('tests/fixtures/baseline-vectors.json',)),
        ('stdlib-models-report.json', 'tests/test_stdlib_models.py', ('stdlib/api-baseline.json',)),
        ('tool-bytecode-images.json', 'tests/test_tool_images.py', ()),
        ('original-conformance.json', 'tests/test_original_conformance.py', ('vendor/cmotive-frontend-0.3.0-source.zip',)),
        ('original-preprocessor-replay.json', 'tests/replay_original_preprocessor.py', ('vendor/cmotive-frontend-0.3.0-source.zip',)),
    )
    for name, script, extra in reports:
        errors += report_identity_errors(name, script, extra)
    # An honestly failed complete original-language replay may accompany a
    # development package. It stays a production blocker below; stale or
    # interrupted replay cannot be substituted for an executed result.
    errors += report_identity_errors('original-language-replay.json',
        'tests/replay_original_language.py', ('vendor/cmotive-frontend-0.3.0-source.zip',), require_pass=False)
    inventory = read('original-examples-inventory.json')
    identity = inventory.get('identity_before', {})
    if (inventory.get('status') != 'COMPLETE' or inventory.get('identity_unchanged') is not True or
            inventory.get('canonical_compiler') is not True or inventory.get('errors') or
            identity.get('source_fingerprint') != source_id or
            identity.get('compiler_sha256') != binaries['bin/CMotiveBCC'] or
            identity.get('runner_sha256') != sha(ROOT/'tests/inventory_original_examples.py') or
            identity.get('baseline_zip_sha256') != sha(ROOT/'vendor/cmotive-frontend-0.3.0-source.zip') or
            inventory.get('summary', {}).get('total_sources') != 165 or
            inventory.get('summary', {}).get('all_original_bodies_preserved') is not True or
            inventory.get('executed_examples') != 0 or inventory.get('claims_runtime_parity') is not False):
        errors.append('original-examples-inventory.json: incomplete, stale or overstated check-only inventory')
    return errors


def network_unittest_result_errors(text, count, skipped, label, *, allow_strict_lsan_skip=False):
    """Require one completed raw unittest result matching its receipt metadata.

    JSON PASS/exit fields cannot override a failed, partial or ambiguous log.
    The only permitted skip is the explicitly named TLS leak-detector method.
    """
    prefix = label + ': raw unittest result '
    errors = []
    if (type(count) is not int or type(skipped) is not int or count < 1 or
            skipped < 0 or skipped >= count or skipped > int(allow_strict_lsan_skip)):
        return [prefix + 'has invalid executed/skip counts']
    lines = text.splitlines()
    summaries = [line for line in lines if re.match(r'^Ran\b', line)]
    summary = re.fullmatch(r'Ran ([1-9][0-9]*) tests? in [0-9]+(?:\.[0-9]+)?s', summaries[0]) if len(summaries) == 1 else None
    if summary is None or int(summary[1]) != count:
        errors.append(prefix + 'lacks one complete matching nonzero test-count summary')
    expected = 'OK' if not skipped else 'OK (skipped=1)'
    terminals = [line for line in lines if re.match(r'^(?:OK|FAILED)\b', line)]
    nonempty = [line for line in lines if line.strip()]
    if terminals != [expected] or not nonempty or nonempty[-1] != expected:
        errors.append(prefix + 'lacks one exact terminal success summary')
    if (summary is not None and terminals == [expected] and
            [line for line in lines[lines.index(summaries[0]) + 1:] if line.strip()] != [expected]):
        errors.append(prefix + 'contains unexpected output after its test-count summary')
    if re.search(r'(?m)^(?:FAILED\b|FAIL:|ERROR:|Traceback \(most recent call last\):)', text):
        errors.append(prefix + 'contains a failure or error diagnostic')
    skip_rows = [line for line in lines if re.search(r'\.\.\. skipped\b', line)]
    expected_skip = (
        "test_native_strict_leak_sanitizer (__main__.TLSQUIC.test_native_strict_leak_sanitizer) ... skipped "
        "'strict LSan is a separate explicit gate; this environment previously rejected its ptrace-based detector'"
    )
    if skip_rows != ([expected_skip] if skipped else []):
        errors.append(prefix + 'does not identify only the permitted strict-LSan skip')
    return errors


def network_receipt_errors(report, source_id=None, test_id=None, binaries=None):
    errors = []
    errors += provider_imap_evidence.receipt_errors(ROOT, report.get('provider_imap'))
    source_id = source_fingerprint() if source_id is None else source_id
    test_id = test_fingerprint() if test_id is None else test_id
    binaries = current_binary_hashes() if binaries is None else binaries
    if report.get('status') != 'PASS':
        errors.append('network/backend qualification is absent or failed')
    if report.get('source_fingerprint') != source_id or report.get('test_fingerprint') != test_id or report.get('binary_sha256') != binaries:
        errors.append('network/backend source, tests or binary identity differs')
    try:
        platform_evidence._network_build_module().verify_sdk(ROOT)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        errors.append('network/backend current private source-build identity is invalid: ' + str(error))
    for name in ('source_identity_unchanged', 'test_identity_unchanged', 'binary_identity_unchanged', 'sdk_identity_unchanged', 'peer_identity_unchanged'):
        if report.get(name) is not True:
            errors.append('network/backend stability not established: ' + name)
    expected = {'test_web_backend', 'test_backend_services', 'test_network_transfer', 'test_ssh_snmp', 'test_tls_quic', 'test_database', 'test_noncopyable',
                'test_xml', 'test_regex', 'test_unicode'}
    rows = report.get('suites', [])
    if not isinstance(rows, list) or {r.get('name') for r in rows if isinstance(r, dict)} != expected or len(rows) != len(expected):
        errors.append('network/backend suite inventory differs')
    else:
        methods = skips = 0
        for row in rows:
            count, skipped = row.get('test_methods'), row.get('skipped_methods')
            command = row.get('command', [])
            script = 'tests/' + str(row.get('name')) + '.py'
            if (not isinstance(command, list) or len(command) != 3 or
                    not isinstance(command[0], str) or not Path(command[0]).name.startswith('python') or
                    command[1:] != ['-B', script]):
                errors.append('network/backend suite invocation does not execute the complete declared script: ' + str(row.get('name')))
            try:
                declared = platform_evidence.unittest_count(ROOT/script)
                if count != declared or declared < 1:
                    errors.append('network/backend suite did not execute all declared methods: ' + str(row.get('name')))
            except (OSError, ValueError, SyntaxError):
                errors.append('network/backend suite declaration could not be validated: ' + str(row.get('name')))
            if row.get('status') != 'PASS' or row.get('exit') != 0 or type(count) is not int or count < 1:
                errors.append('network/backend suite did not execute successfully: ' + str(row.get('name')))
            if type(skipped) is not int or skipped < 0 or (skipped and (row.get('name') != 'test_tls_quic' or skipped != 1)):
                errors.append('unexpected network/backend skipped tests')
            log = safe_report_path(row.get('log'))
            if log is None or sha(log) != row.get('log_sha256'):
                errors.append('network/backend log changed: ' + str(row.get('name')))
            else:
                errors += network_unittest_result_errors(
                    log.read_text(errors='replace'), count, skipped,
                    'network/backend ' + str(row.get('name')),
                    allow_strict_lsan_skip=row.get('name') == 'test_tls_quic')
            methods += count if type(count) is int else 0
            skips += skipped if type(skipped) is int else 0
        if report.get('test_methods') != methods or report.get('skipped_methods') != skips or report.get('passed_methods') != methods - skips:
            errors.append('network/backend reported test totals differ from executed suites')
    inventories = {
        'network_sdk_sha256': [p for p in (ROOT/'3rd_party/install').rglob('*') if p.is_file()],
        'peer_tool_sha256': [p for p in (ROOT/'3rd_party/test-tools').rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'],
    }
    for field, paths in inventories.items():
        expected_inputs = {p.relative_to(ROOT).as_posix(): sha(p) for p in paths}
        if not expected_inputs or report.get(field) != expected_inputs:
            errors.append('network/backend complete input manifest differs: ' + field)
    commands = report.get('commands', [])
    run_names = {'resource-' + mode for mode in ('ordinary', 'asan-ubsan', 'tsan')}
    run_names |= {'web-' + mode for mode in ('ordinary', 'asan-ubsan')}
    run_names |= {'backend-' + mode for mode in ('ordinary', 'asan-ubsan', 'disabled')}
    expected_commands = run_names | {name + '-build' for name in run_names}
    if not isinstance(commands, list) or {r.get('name') for r in commands if isinstance(r, dict)} != expected_commands or len(commands) != len(expected_commands):
        errors.append('extension-resource/Web/Backend native evidence missing or duplicated')
    else:
        for row in commands:
            log = safe_report_path(row.get('log'))
            if row.get('status') != 'PASS' or row.get('exit') != 0 or log is None or sha(log) != row.get('log_sha256'):
                errors.append('extension native command/log differs: ' + str(row.get('name')))
            if row.get('name') in run_names:
                binary = safe_report_path(row.get('binary'))
                if binary is None or sha(binary) != row.get('binary_sha256'):
                    errors.append('extension native executable differs: ' + str(row.get('name')))
                if log is not None:
                    text = log.read_text(errors='replace')
                    if row['name'].startswith('resource-'):
                        if '6146 exact destructors' not in text:
                            errors.append('extension resource lifetime assertions did not finish')
                    else:
                        count = 26714 if row['name'].startswith('web-') else (13 if row['name'].endswith('-disabled') else 1890)
                        if row.get('checks') != count or row.get('expected_checks') != count or (': ' + str(count) + ' checks passed') not in text:
                            errors.append('extension native contract assertions did not finish: ' + row['name'])
    if report.get('leak_checks_completed') != 0 or report.get('full_imap4rev2_conformance') is not False:
        errors.append('network/backend report overstates leak or full-IMAP conformance')
    protocol = report.get('protocol_sanitizers')
    if not isinstance(protocol, list) or len(protocol) != 1 or not isinstance(protocol[0], dict):
        errors.append('SSH/SNMP native sanitizer evidence is missing')
    else:
        row = protocol[0]
        log = safe_report_path(row.get('log'))
        if (row.get('name') != 'ssh-snmp-asan-ubsan' or row.get('status') != 'PASS' or row.get('exit') != 0 or
                row.get('test_methods') != 4 or row.get('skipped_methods') != 0 or
                row.get('checks') != 825 or row.get('expected_checks') != 825 or
                row.get('group_checks') != [17,267,340,201] or log is None or sha(log) != row.get('log_sha256')):
            errors.append('SSH/SNMP native sanitizer scope or retained log differs')
        else:
            text = log.read_text(errors='replace')
            if [int(value) for value in re.findall(r'\b(\d+) SSH/SNMP checks passed\b', text)] != [17,267,340,201]:
                errors.append('SSH/SNMP native sanitizer assertions did not complete')
            errors += network_unittest_result_errors(text, 4, 0, 'SSH/SNMP native sanitizer')
        env = row.get('environment', {})
        command = row.get('command', [])
        if (not isinstance(command, list) or len(command) != 4 or not isinstance(command[0], str) or
                not Path(command[0]).name.startswith('python') or command[1:] != ['-B','tests/test_ssh_snmp.py','NativeProtocolTests']):
            errors.append('SSH/SNMP native sanitizer command differs from the required complete native fixture class')
        if ('-fsanitize=address,undefined' not in env.get('CMOTIVE_TEST_CFLAGS','') or
                'detect_leaks=0' not in env.get('ASAN_OPTIONS','') or
                'halt_on_error=1' not in env.get('UBSAN_OPTIONS','')):
            errors.append('SSH/SNMP native sanitizer profile is not explicit')
    return errors


def evaluate():
    source_id = source_fingerprint()
    network = read('network-qualification.json')
    network_errors = network_receipt_errors(network)
    replay, models = read('stdlib-replay-report.json'), read('stdlib-models-report.json')
    integration, original = read('integration-report.json'), read('original-conformance.json')
    api = {x['cls']+'.'+x['name'] for x in json.loads((ROOT/'stdlib/api-baseline.json').read_text())}
    covered = set(replay.get('methods', [])) | set(models.get('methods', []))
    missing = sorted(api - covered)
    errors = evidence_freshness_errors()
    blockers = []
    if network_errors:
        blockers.append({'id':'NETWORK_BACKEND_QUALIFICATION','detail':network_errors})
    blockers.append({'id':'NETWORK_BACKEND_SCOPE','detail':{
        'full_imap4rev2_conformance':False,
        'remaining':['Complete RFC9051 interoperability/conformance beyond the tested UID/search subset',
                     'Asynchronous transfer cancellation and scheduler integration',
                     'Remaining typed IMAP operations and broader MIME/session/database facilities beyond the documented APIs'],
        'implemented_scope_document':'docs/PYTHON-PHP-BACKEND-MAP.md'}})
    if errors:
        blockers.append({'id': 'EVIDENCE_FRESHNESS', 'detail': errors})
    if missing:
        blockers.append({'id': 'CORE_API_COVERAGE', 'detail': missing})
    summary = original.get('summary', {})
    if summary.get('semantic_gaps'):
        blockers.append({'id': 'SEMANTIC_GAPS', 'detail': summary['semantic_gaps']})
    images = read('tool-bytecode-images.json')
    if images.get('status') != 'PASS' or images.get('source_fingerprint') != source_id:
        blockers.append({'id': 'TOOL_BYTECODE_IMAGES', 'detail':
            'Real bytecode command images require fresh passing execution, relocation, archive, and engine-result evidence; a renamed native file or success exit without an output artifact cannot qualify.'})
    parity = read('original-language-replay.json')
    parity_summary = parity.get('summary', {})
    # Check-only acceptance is an inventory, not execution proof. Rejected
    # supplied positive programs remain visible alongside executable QA gaps.
    rejected = [row.get('name') for row in original.get('cases', [])
                if row.get('status') != 'ACCEPTED_CHECK_ONLY']
    complete = (parity.get('status') == 'PASS' and
                parity_summary.get('positive_groups') == 44 and
                parity_summary.get('positive_groups_passed') == 44 and
                parity_summary.get('original_assertions_in_passed_groups') == 736 and
                parity_summary.get('negative_cases') == 48 and
                parity_summary.get('negative_cases_passed') == 48 and
                summary.get('semantic_pass') == 15 and not rejected)
    if not complete:
        blockers.append({'id': 'SUPPLIED_LANGUAGE_REPLAY', 'detail': {
            'message': 'The complete supplied language/Sys test inventory is not qualified; unsupported positive cases remain gaps.',
            'original_qa': parity_summary, 'check_only_rejections': rejected,
            'unsupported_semantic_probes': summary.get('unsupported_probes', []),
        }})
    compatibility_current = not native_receipt_errors(read('native-Linux-x86_64.json'),
        source_id, test_fingerprint(), current_binary_hashes())
    blockers.append({'id': 'ORIGINAL_LANGUAGE_PARITY', 'detail': {
        'confirmed_source_gaps': [],
        'implemented_source_compatibility': [
            'Class-value arrays with initialized-prefix ownership, checked aliases and copy/assignment semantics.',
            'Dynamic/Type managed opaque aliases, flat nested class declarations, untyped New(), and $Class out-of-class method definitions.',
            'Typed multiple-conversion output with sequential or numbered argument selection, dynamic width/precision and managed FormatArguments through separately compiled Sys libraries.',
        ],
        'source_compatibility_execution_current': compatibility_current,
        'execution_profile_differences': [
            'Managed tasks are cooperatively scheduled rather than simultaneously executing callbacks on native OS threads.',
            'Formatted output supports at most 32 typed values, 32 conversions and a 4096-byte format, with sequential or positional conversions and dynamic width/precision. Unrestricted native variadics and matching general variadic input are not implemented; legacy single-value formatting retains its separate rules.',
        ],
        'audit': 'docs/ORIGINAL-LANGUAGE-BOUNDARIES.md',
        'example_inventory': 'docs/ORIGINAL-EXAMPLE-INVENTORY.md',
        'interpretation': 'Passing the complete supplied QA is a bounded result, not exhaustive original-language parity. Native linkage and pointer reinterpretation are separately excluded by the interpreter design.',
    }})
    qualified, outstanding, native_evidence = native_platform_results(
        source_id, test_fingerprint(), current_binary_hashes())
    if outstanding:
        blockers.append({'id': 'NATIVE_PLATFORM_QUALIFICATION', 'detail': outstanding})
    components = read('native-components.json')
    leak = components.get('leak_sanitizer', {})
    if leak.get('status') != 'PASS' or components.get('source_fingerprint') != source_id:
        blockers.append({'id': 'LEAK_QUALIFICATION', 'detail': {
            'message': 'Complete leak-detector qualification is absent. Post-warmup allocation counters and ASan/UBSan do not replace an executed LeakSanitizer check.',
            'recorded_leak_sanitizer': leak,
        }})
    race = read('race-qualification.json')
    race_errors = race_receipt_errors(race, source_id, test_fingerprint(), current_binary_hashes())
    race_current = not race_errors
    if not race_current:
        blockers.append({'id': 'RACE_QUALIFICATION', 'detail': {
            'message': 'Current fully instrumented component/VM and managed-task race qualification has not been established. Detector availability alone is not a component/VM pass.',
            'recorded_status': race.get('status', 'ABSENT'),
            'evidence_errors': race_errors,
        }})
    return {
        'version': '0.9.1-dev', 'status': 'NOT_GA' if blockers else 'GA',
        'production_ready': not blockers, 'evidence_fresh': not errors,
        'source_fingerprint': source_id, 'test_fingerprint': test_fingerprint(),
        'binary_sha256': current_binary_hashes(),
        'quality_level': 'tested native interpreter implementation for the reported scope' if not errors else 'qualification pending or stale',
        'host': {'system': platform.system(), 'machine': platform.machine(), 'python_test_runtime': platform.python_version()},
        'core_public_classes': 36, 'core_headers': 43, 'core_public_methods': len(api),
        'core_methods_exercised': len(covered & api), 'missing_core_methods': missing,
        'stateless_replay_cases': replay.get('case_count', 0), 'stateless_replay_assertions': replay.get('assertions', 0),
        'stateful_model_groups': models.get('case_groups', 0), 'stateful_model_assertions': models.get('assertions', 0),
        'independent_arithmetic_cases': integration.get('independent_arithmetic_cases', 0),
        'original_conformance': summary, 'original_language_qa': parity_summary,
        'supplied_language_replay_complete': complete,
        'original_language_parity': False,
        'race_qualification_current': race_current,
        'network_backend_qualification_current': not network_errors,
        'network_backend_test_methods': network.get('test_methods',0),
        'network_backend_skipped_methods': network.get('skipped_methods',0),
        'qualified_native_hosts': qualified,
        'native_platform_evidence': native_evidence,
        'outstanding_native_hosts': outstanding, 'blockers': blockers,
        'runtime_policy': 'Trusted compiler-generated bytecode; not a hostile-code sandbox.',
    }


if __name__ == '__main__':
    report = evaluate()
    (ROOT/'PRODUCTION-READINESS.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    if '--require-production' in sys.argv and not report['production_ready']:
        raise SystemExit(3)
