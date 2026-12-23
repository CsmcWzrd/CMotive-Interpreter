"""Shared network-profile inputs for builds and evidence; no downloads at runtime."""
import hashlib
import json
import importlib.util
import math
from pathlib import Path
import shutil

EXTENSION_NAMES=('host_web','host_transfer','host_ssh','host_snmp','host_tls','host_quic','host_backend','host_database',
                 'host_xml','host_regex','host_unicode')
LIBRARIES=('curl','ssh','netsnmp','ssl','crypto','z','sqlite3','xml2','pcre2-8','icuuc','icudata')


def extension_sources(root):
    root=Path(root)
    return [f'src/{name}.c' for name in EXTENSION_NAMES if (root/'src'/f'{name}.c').is_file()]


def sdk(root):
    return Path(root)/'3rd_party/install'


def verify_sdk(root, prefix=None):
    root=Path(root)
    # This module is a trusted build/evidence helper. Never import code from
    # the SDK/source root argument when merely inspecting a subject snapshot.
    trusted=Path(__file__).resolve().parents[1]/'3rd_party'
    records={}
    for name in ('curl_patch','backend_providers'):
        spec=importlib.util.spec_from_file_location('cmotive_'+name,trusted/(name+'.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        records[name]=module.verify_sdk(root/'3rd_party',sdk(root) if prefix is None else prefix)
    return records


def verify_fresh_source_claim(root, receipt):
    """Verify a retained owner, not a PASS label; supports relocated proof roots."""
    root = Path(root).resolve()
    if not isinstance(receipt, dict):
        raise ValueError("Fresh private SDK source-build receipt must be an object")
    claim = receipt.get("fresh_owner", {})
    path = root / "3rd_party/provenance/source-build-owner.json"
    if (receipt.get("status") != "PASS" or receipt.get("mode") != "source-build" or
            receipt.get("fresh_source_build_commands_executed") is not True or
            not isinstance(claim, dict) or claim.get("path") != "provenance/source-build-owner.json" or
            not path.is_file() or path.is_symlink() or path.resolve() != path or
            hashlib.sha256(path.read_bytes()).hexdigest() != claim.get("sha256")):
        raise ValueError("Fresh private SDK source-build owner is missing, changed or incomplete")
    owner = json.loads(path.read_text())
    if not isinstance(owner, dict):
        raise ValueError("Fresh private SDK source-build owner must be an object")
    started = owner.get("started_unix")
    if (type(owner.get("format")) is not int or owner["format"] != 1 or
            owner.get("claim") != "FRESH_SOURCE_BUILD_CLAIMED" or
            type(owner.get("pid")) is not int or owner["pid"] <= 0 or
            type(started) not in (int, float) or started <= 0 or
            (type(started) is float and not math.isfinite(started)) or
            not isinstance(owner.get("private_source_root"), str) or
            not Path(owner["private_source_root"]).is_absolute() or
            ".." in Path(owner["private_source_root"]).parts or
            str(Path(owner["private_source_root"])) != owner["private_source_root"] or
            "\x00" in owner["private_source_root"] or
            owner["private_source_root"] != receipt.get("private_source_root")):
        raise ValueError("Fresh private SDK source-build owner identity differs")
    return claim["sha256"]


def compile_flags(root):
    verify_sdk(root)
    prefix=sdk(root)
    if not (prefix/'include/curl/curl.h').is_file():
        raise RuntimeError('Source-built private network SDK missing: '+str(prefix))
    return ['-DCMOTIVE_HAVE_NETWORK=1','-DCMOTIVE_HAVE_XML=1',
            '-DCMOTIVE_HAVE_REGEX=1','-DCMOTIVE_HAVE_UNICODE=1',
            '-I'+str(prefix/'include'),'-I'+str(prefix/'include/libxml2')]


def link_flags(root, *, relative=False):
    verify_sdk(root)
    prefix=sdk(root)
    runtime_path='$ORIGIN/../3rd_party/install/lib' if relative else str(prefix/'lib')
    return ['-L'+str(prefix/'lib'),'-Wl,-rpath,'+runtime_path,*('-l'+name for name in LIBRARIES)]


def source_inputs(root):
    root=Path(root);base=root/'3rd_party';paths=[]
    if base.is_dir():
        paths += [p for p in base.iterdir() if p.is_file() and p.suffix in {'.json','.py','.sh','.txt','.md','.c','.patch'}]
        for directory in ('downloads','licenses','test-downloads','source-verification'):
            paths += [p for p in (base/directory).rglob('*') if p.is_file()]
    return sorted(set(paths))


def sdk_inputs(root):
    base=sdk(root)
    return sorted(p for p in base.rglob('*') if p.is_file())


def sdk_manifest(root):
    root=Path(root)
    if sdk(root).is_dir():verify_sdk(root)
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sdk_inputs(root)}


def stage_sdk(root,destination,*,test_tools=False):
    """Copy the exact source-built SDK into an isolated component snapshot.

    This is explicitly SDK reuse for instrumentation, not a clean-source build.
    Dereference private symlinks into ordinary files for portable receipts.
    """
    root,destination=Path(root),Path(destination)
    prefix=sdk(root)
    if not prefix.is_dir():raise RuntimeError('Missing private network SDK')
    verify_sdk(root)
    shutil.copytree(prefix,sdk(destination),symlinks=False,dirs_exist_ok=True)
    for p in source_inputs(root):
        target=destination/p.relative_to(root);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
    if test_tools:
        peer=root/'3rd_party/test-tools'
        if not peer.is_dir():raise RuntimeError('Pinned loopback peer dependencies missing')
        shutil.copytree(peer,destination/'3rd_party/test-tools',symlinks=False,dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    return sdk_manifest(destination)
