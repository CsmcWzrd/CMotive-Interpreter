"""Resolve actual host artifacts for semantic tests, without executable aliases.

A native qualification manifest is authoritative: explicit command overrides
must name its verified artifact. Without a manifest, ordinary local test runs
retain installed-layout defaults and the existing command override variables.
Missing artifacts are failures, never evidence of another platform passing.
"""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import sys


ROOT = Path(__file__).resolve().parents[1]
_DLL_DIRECTORIES = {}
_COMMANDS = {
    'compiler': ('CMotiveBCC', ('CMOTIVE_BCC', 'CMOTIVE_TEST_BCC', 'CMOTIVE_TEST_COMPILER')),
    'vm': ('CMotive', ('CMOTIVE_VM', 'CMOTIVE_TEST_VM')),
    'image_builder': ('build-tool-images', ('CMOTIVE_IMAGE_BUILDER', 'CMOTIVE_TEST_IMAGE_BUILDER')),
}


def _evidence_module():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools import native_evidence
    return native_evidence


def diagnostic_sanitizer_pins():
    """Explicit test-runner pins; never read by production distribution audits."""
    value = os.environ.get('CMOTIVE_TEST_SANITIZER_LIBRARIES')
    if value is None:
        return None
    if len(value) > 8192:
        raise ValueError('diagnostic sanitizer pin map exceeds its bound')
    try:
        pins = json.loads(value)
    except (ValueError, TypeError) as error:
        raise ValueError('diagnostic sanitizer pin map is not valid JSON') from error
    _evidence_module()._sanitizer_runtime_inventory(pins)
    return pins


def native_artifact_manifest():
    """Return the fully verified native manifest, or None for a local run."""
    supplied = os.environ.get('CMOTIVE_NATIVE_ARTIFACT_MANIFEST')
    if not supplied:
        return None
    manifest = Path(supplied).expanduser().resolve()
    return _evidence_module().load_artifact_manifest(manifest.parent, manifest, require_host=True)


def native_artifact(role, default=None):
    """Return an absolute verified role path; optional absent fixtures return None."""
    manifest = native_artifact_manifest()
    if manifest is not None:
        entry = manifest['artifacts'].get(role)
        if entry is None:
            if role.startswith('fixture_'):
                return None
            raise ValueError('native artifact manifest does not contain role ' + role)
        snapshot = Path(os.environ['CMOTIVE_NATIVE_ARTIFACT_MANIFEST']).expanduser().resolve().parent
        return snapshot.joinpath(*entry['path'].split('/')).resolve()
    return None if default is None else Path(default).expanduser().resolve()


def command_path(role, default_name=None):
    """Resolve command overrides, manifest roles and native .exe defaults."""
    if role not in _COMMANDS:
        raise ValueError('unknown native command role ' + role)
    name, variables = _COMMANDS[role]
    name = default_name or name
    if os.name == 'nt' and not name.lower().endswith('.exe'):
        name += '.exe'
    selected = next((Path(os.environ[key]).expanduser().resolve()
                     for key in variables if os.environ.get(key)), None)
    declared = native_artifact(role, ROOT / 'bin' / name)
    if os.environ.get('CMOTIVE_NATIVE_ARTIFACT_MANIFEST'):
        for variable in variables:
            if os.environ.get(variable) and Path(os.environ[variable]).expanduser().resolve() != declared:
                raise ValueError(variable + ' differs from the verified native artifact for ' + role)
        return declared
    return selected or declared


def native_command(name):
    """Accept a role or the public command name; never rename its artifact."""
    for role, (command, _) in _COMMANDS.items():
        if name in (role, command, command + '.exe'):
            return command_path(role)
    raise ValueError('unknown native command ' + name)


def native_format(path):
    """Read actual ELF, PE or Mach-O identity using the qualification parser."""
    return _evidence_module().native_binary_identity(Path(path))


def verify_native_binary(path):
    """Require the actual command/runtime format to match this running host."""
    identity = native_format(path)
    # The common parser is also used by strict manifests. A singleton manifest
    # is not fabricated here: local binaries retain their real measured header.
    expected_arch = _evidence_module().architecture(platform.machine())
    if (identity['system'] != platform.system() or
            identity['architecture'] != expected_arch or
            identity['pointer_bytes'] != struct.calcsize('P')):
        raise ValueError('native artifact does not match the executing host: ' + str(path))
    return identity


def module_abi():
    """Use the checked-out/snapshotted source ABI, never a stale test literal."""
    declarations = re.findall(r'^#define\s+CMOTIVE_MODULE_ABI\s+(\d+)\s*$',
                              (ROOT / 'src/version.h').read_text(encoding='utf-8'), re.M)
    if len(declarations) != 1 or int(declarations[0]) < 1:
        raise ValueError('src/version.h must contain one positive CMOTIVE_MODULE_ABI')
    return int(declarations[0])


def fixture_path(role):
    if role not in ('fixture_preprocessor', 'fixture_exz'):
        raise ValueError('unknown native fixture role ' + role)
    return native_artifact(role)


def load_fixture(role):
    """Load a verified test DLL and retain Windows dependency search handles."""
    path = fixture_path(role)
    if path is None:
        return None
    verify_native_binary(path)
    if os.name == 'nt' and hasattr(os, 'add_dll_directory'):
        manifest = native_artifact_manifest()
        snapshot = Path(os.environ['CMOTIVE_NATIVE_ARTIFACT_MANIFEST']).resolve().parent
        directories = {path.parent}
        for entry in manifest['artifacts'].values():
            candidate = snapshot.joinpath(*entry['path'].split('/'))
            if candidate.suffix.lower() == '.dll':
                directories.add(candidate.parent)
        for directory in sorted(directories):
            if directory not in _DLL_DIRECTORIES:
                _DLL_DIRECTORIES[directory] = os.add_dll_directory(str(directory))
    return ctypes.CDLL(str(path))


def command_image(role):
    """Locate the image paired with the selected command, including CMake builds."""
    if role not in ('compiler', 'vm'):
        raise ValueError('command image requires compiler or vm role')
    command = command_path(role)
    installation = command.parent.parent if command.parent.name == 'bin' else command.parent
    name = 'CMotiveBCC.exz' if role == 'compiler' else 'CMotive.exz'
    return native_artifact(role + '_image', installation / 'libexec' / name)


def relocate_commands(destination):
    """Copy real commands/images and measured runtime dependencies for relocation.

    Manifest paths preserve their installed layout. Local runs use the actual
    selected command's sibling runtime directory, including real DLL/dylib names.
    This does not synthesize ELF names or add a loader-path escape hatch.
    """
    destination = Path(destination)
    evidence = _evidence_module()
    sanitizer_pins = diagnostic_sanitizer_pins()
    manifest = native_artifact_manifest()
    roles = ('compiler', 'vm', 'compiler_image', 'vm_image', 'parrot_runtime')
    copied = {}
    if manifest is not None:
        snapshot = Path(os.environ['CMOTIVE_NATIVE_ARTIFACT_MANIFEST']).resolve().parent
        dependencies = tuple(role for role in manifest['artifacts'] if role.startswith('runtime_dependency_'))
        for role in (*roles, *dependencies):
            if role not in manifest['artifacts']:
                raise ValueError('relocation requires manifest artifact ' + role)
            entry = manifest['artifacts'][role]
            source = snapshot.joinpath(*entry['path'].split('/'))
            target = destination.joinpath(*entry['path'].split('/'))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if hashlib.sha256(target.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError('relocated artifact digest mismatch for ' + role)
            copied[role] = target
        if platform.system() == 'Linux':
            evidence.audit_linux_runtime(destination, [copied['compiler'], copied['vm']], sanitizer_pins=sanitizer_pins)
        return copied
    for role in ('compiler', 'vm'):
        source = command_path(role)
        verify_native_binary(source)
        target = destination / 'bin' / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied[role] = target
        source = command_image(role)
        target = destination / 'libexec' / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied[role + '_image'] = target
    found_parrot = False
    # CMake installs a flat lib/ tree; Make's launchers also use the private
    # SDK layout. Retain both and preserve nested OpenSSL/provider modules.
    for role in ('compiler', 'vm'):
        command = command_path(role)
        installation = command.parent.parent if command.parent.name == 'bin' else command.parent
        directories = [(command.parent, Path('bin'))] if os.name == 'nt' else [
            (installation / 'lib', Path('lib')),
            (installation / '3rd_party/install/lib', Path('3rd_party/install/lib')),
        ]
        for directory, relative in directories:
            for source in evidence.runtime_libraries(directory):
                verify_native_binary(source)
                target = destination / relative / source.relative_to(directory)
                target.parent.mkdir(parents=True, exist_ok=True)
                expected = hashlib.sha256(source.read_bytes()).hexdigest()
                if target.exists():
                    if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                        raise ValueError('selected commands require incompatible private runtimes: ' + str(target))
                else:
                    shutil.copy2(source, target)
                    if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                        raise ValueError('relocated private runtime digest mismatch: ' + str(source))
                if 'parrot' in source.name.lower():
                    found_parrot = True
                    copied.setdefault('parrot_runtime', target)
    if not found_parrot:
        raise FileNotFoundError('no actual Parrot runtime found beside selected commands')
    if platform.system() == 'Linux':
        evidence.audit_linux_runtime(destination, [copied['compiler'], copied['vm']], sanitizer_pins=sanitizer_pins)
    return copied
