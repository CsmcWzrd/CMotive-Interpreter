#!/usr/bin/env python3
"""Apply the pinned local curl patch and bind SDK reuse to completed build bytes.

This module never downloads sources. The original archive pin is unchanged.
Application, build completion, and relocated SDK publication are distinct states.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tarfile
import tempfile
import time

sys.dont_write_bytecode = True
STATE = Path('share/cmotive/curl-modification.json')
RECIPES = ('build.py', 'build_native.py', 'relocate.py', 'curl_patch.py')


def require(value, message):
    if not value:
        raise RuntimeError(message)


def sha(path):
    path = Path(path)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode), 'Expected regular file: '+str(path))
    identity = lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mode,s.st_mtime_ns,s.st_ctime_ns)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    digest = hashlib.sha256()
    try:
        require(identity(os.fstat(fd)) == identity(before), 'File changed at open')
        while True:
            block = os.read(fd, 1024*1024)
            if not block:
                break
            digest.update(block)
        require(identity(os.fstat(fd)) == identity(before) == identity(path.lstat()), 'File changed during hashing')
    finally:
        os.close(fd)
    return digest.hexdigest()


def relative(value):
    require(isinstance(value,str) and value and '\\' not in value and ':' not in value, 'Invalid provider input path')
    require(not value.startswith('/') and all(x not in ('','.','..') for x in value.split('/')), 'Unsafe provider input path')
    return value


def write_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.cmotive-curl-state-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump(record,out,indent=2,sort_keys=True);out.write('\n');out.flush();os.fsync(out.fileno())
        os.replace(temporary,path)
        parent = os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def contract(base):
    base = Path(base)
    lock = json.loads((base/'lock.json').read_text())
    selected = [x for x in lock['libraries'] if x.get('name') == 'curl']
    require(len(selected) == 1, 'Exactly one locked curl provider is required')
    library = selected[0]; pin = library['source_modifications']
    manifest_name = relative(pin['manifest'])
    require(Path(manifest_name).name == manifest_name, 'Patch manifest must be a top-level provider input')
    require(sha(base/manifest_name) == pin['sha256'], 'Local curl patch manifest hash mismatch')
    manifest = json.loads((base/manifest_name).read_text())
    require(manifest['format'] == 1 and manifest['provider'] == 'curl' and manifest['version'] == library['version'] and manifest['modification_id'] == pin['id'], 'Curl modification contract differs')
    archive = manifest['upstream_archive']
    require(archive['filename'] == library['filename'] and archive['sha256'] == library['sha256'], 'Original upstream archive pin differs')
    require(Path(relative(archive['root'])).name == archive['root'], 'Invalid upstream source root')
    require(len(manifest['patches']) == 1, 'This recipe supports the selected full v2 patch only')
    patch = manifest['patches'][0]
    require(patch['strip'] == 1 and len(patch['targets']) == 1 and patch['targets'][0]['path'] == 'lib/imap.c', 'Unexpected local patch scope')
    patch_name = relative(patch['file'])
    require(Path(patch_name).name == patch_name and sha(base/patch_name) == patch['sha256'], 'Local curl patch hash mismatch')
    headers = [line for line in (base/patch_name).read_text().splitlines() if line.startswith(('--- ','+++ '))]
    require(headers == ['--- a/lib/imap.c','+++ b/lib/imap.c'], 'Patch names anything outside its one locked target')
    notice_relative = PurePosixPath(relative(manifest['license_notice']))
    require(notice_relative.parts[0] == 'licenses' and len(notice_relative.parts) > 1, 'Notice must remain in the license directory')
    notice = base/notice_relative
    require(notice.is_file() and not notice.is_symlink() and notice.stat().st_size > 0, 'Modified-provider license notice missing')
    return library, manifest


def inputs(base):
    base = Path(base); library, manifest = contract(base)
    names = ['lock.json',*RECIPES,library['source_modifications']['manifest'],manifest['license_notice']]
    names += [p['file'] for p in manifest['patches']]
    return {'format':1,'provider':'curl','version':library['version'],'modification_id':manifest['modification_id'],
            'original_archive':{'filename':library['filename'],'sha256':library['sha256']},
            'files_sha256':{name:sha(base/name) for name in sorted(names)}}


def invalidate_sdk(base, prefix):
    """Do this before source-build commands; failure must not leave an old READY stamp."""
    base,prefix = Path(base),Path(prefix)
    prior = prefix/STATE
    if prior.exists():
        digest = sha(prior)
        retained = base/'provenance'/('curl-sdk-prior-'+digest+'.json')
        if retained.exists():
            require(sha(retained) == digest, 'Prior SDK state retention conflicts')
        else:
            retained.parent.mkdir(parents=True,exist_ok=True)
            with retained.open('xb') as out:
                out.write(prior.read_bytes())
    write_json(prior,{'format':1,'status':'BUILD_INCOMPLETE','inputs':inputs(base),'started_unix_ns':time.time_ns(),
                      'scope':'No SDK reuse until the complete requested source build and relocation succeed'})


def prepare_source(base, run, env):
    base = Path(base); library, manifest = contract(base); identity = inputs(base)
    archive = base/'downloads'/library['filename']
    require(sha(archive) == library['sha256'], 'Original curl archive digest mismatch')
    # Always a new source directory. Existing sources/curl-* or compiled objects
    # cannot bypass the preimage check or supply stale objects after a patch change.
    work = Path(tempfile.mkdtemp(prefix='curl-modified-',dir=base/'build'))
    src = work/manifest['upstream_archive']['root']
    receipt = {'format':1,'status':'SOURCE_PREPARATION_STARTED','inputs':identity,'source':str(src.relative_to(base)),
               'source_archive_sha256':library['sha256'],'steps':[],'fresh_extraction':True}
    # run() retains a raw command receipt at <label>.json. The application
    # aggregate must not overwrite that separate execution record.
    receipt_name = 'curl-patch-'+work.name+'-application.json'
    try:
        with tarfile.open(archive) as package:
            members = package.getmembers()
            for member in members:
                name = PurePosixPath(member.name)
                require(not name.is_absolute() and '..' not in name.parts and name.parts and name.parts[0] == src.name, 'Unexpected authenticated archive layout')
            package.extractall(work,filter='data')
        require(src.is_dir() and not src.is_symlink(), 'Missing original curl source root')
        for patch in manifest['patches']:
            target = patch['targets'][0]; path = src/target['path']
            before = sha(path)
            require(before == target['preimage_sha256'] and path.stat().st_size == target['preimage_bytes'], 'Curl original source target differs; no patch attempted')
            label = 'curl-patch-'+work.name
            run(label,['patch','--batch','--forward','--fuzz=0','--no-backup-if-mismatch','-p1','-i',str(base/patch['file'])],src,env)
            after = sha(path)
            require(after == target['postimage_sha256'] and path.stat().st_size == target['postimage_bytes'], 'Curl patched source target differs')
            receipt['steps'].append({'patch':patch['file'],'patch_sha256':patch['sha256'],'target':target['path'],
                                     'preimage_sha256':before,'postimage_sha256':after,'log':'logs/'+label+'.log',
                                     'command_receipt':'provenance/'+label+'.json',
                                     'command_receipt_sha256':sha(base/'provenance'/(label+'.json')),
                                     'command_record':json.loads((base/'provenance'/(label+'.json')).read_text()),
                                     'log_sha256':sha(base/'logs'/(label+'.log'))})
        require(inputs(base) == identity, 'Patch/recipe inputs changed during application')
        receipt['status'] = 'APPLIED_NOT_BUILT'
    except BaseException as error:
        receipt['status'] = 'FAILED';receipt['error'] = {'type':type(error).__name__,'message':str(error)}
        raise
    finally:
        write_json(base/'provenance'/receipt_name,receipt)
    return src, receipt_name


def validate_application(base, applied, *, raw=True):
    """Bind the fresh guarded patch application and its distinct raw command."""
    base = Path(base); _, manifest = contract(base)
    require(isinstance(applied,dict) and applied.get('status') == 'APPLIED_NOT_BUILT'
            and applied.get('inputs') == inputs(base) and applied.get('fresh_extraction') is True,
            'Application receipt is not current and freshly extracted')
    source = relative(applied.get('source'))
    require(applied.get('source_archive_sha256') == manifest['upstream_archive']['sha256'],
            'Patch application archive differs')
    rows = applied.get('steps')
    require(isinstance(rows,list) and len(rows) == len(manifest['patches']), 'Patch command inventory differs')
    for patch,row in zip(manifest['patches'],rows):
        target = patch['targets'][0]
        require(isinstance(row,dict) and all(row.get(key) == value for key,value in {
            'patch':patch['file'],'patch_sha256':patch['sha256'],'target':target['path'],
            'preimage_sha256':target['preimage_sha256'],'postimage_sha256':target['postimage_sha256']}.items()),
            'Patch source/preimage/postimage binding differs')
        receipt_name,log_name = relative(row.get('command_receipt')),relative(row.get('log'))
        label = Path(receipt_name).stem
        require(receipt_name == 'provenance/'+label+'.json' and log_name == 'logs/'+label+'.log'
                and label.startswith('curl-patch-curl-modified-') and not label.endswith('-application'),
                'Patch command path is not a distinct raw execution record')
        record = row.get('command_record')
        require(isinstance(record,dict) and record.get('label') == label and
                type(record.get('exit_status')) is int and record['exit_status'] == 0,
                'Patch command was not completed')
        command = record.get('command')
        require(isinstance(command,list) and len(command) == 8 and command[:7] ==
                ['patch','--batch','--forward','--fuzz=0','--no-backup-if-mismatch','-p1','-i']
                and Path(command[7]).name == patch['file'] and Path(record.get('cwd','')).as_posix().endswith('/'+source),
                'Patch command invocation/source differs')
        require(all(isinstance(row.get(key),str) and re.fullmatch('[0-9a-f]{64}',row[key])
                    for key in ('command_receipt_sha256','log_sha256')), 'Patch command digest missing')
        if raw:
            require(json.loads((base/receipt_name).read_text()) == record and
                    sha(base/receipt_name) == row['command_receipt_sha256'] and sha(base/log_name) == row['log_sha256'],
                    'Retained patch command receipt/log differs')


def record_build(base, src, application_name):
    base,src = Path(base),Path(src)
    applied = json.loads((base/'provenance'/application_name).read_text())
    validate_application(base,applied)
    require(applied['source'] == str(src.relative_to(base)), 'Build source differs from patch source')
    _,manifest = contract(base)
    for patch in manifest['patches']:
        for target in patch['targets']:
            require(sha(src/target['path']) == target['postimage_sha256'], 'Patched source changed while building')
    steps = {}
    for name in ('curl-configure','curl-make','curl-install','curl-version'):
        path = base/'provenance'/(name+'.json'); record = json.loads(path.read_text())
        require(record['exit_status'] == 0 and record['cwd'] == str(src), 'Incomplete or mismatched curl build step')
        log = base/'logs'/(name+'.log')
        steps[name] = {'receipt':record,'receipt_sha256':sha(path),'raw_log_sha256':sha(log)}
    record = {'format':1,'status':'CURL_SOURCE_BUILD_COMPLETED','inputs':inputs(base),'application':applied,
              'application_receipt':application_name,'application_receipt_sha256':sha(base/'provenance'/application_name),
              'steps':steps,'scope':'Only curl application/configure/build/install/version; not protocol or product qualification'}
    write_json(base/'provenance'/('curl-build-'+src.parent.name+'.json'),record)
    write_json(base/'provenance/curl-modified-build.json',record)


def artifacts(prefix):
    prefix = Path(prefix)
    paths = [prefix/'bin/curl',*sorted((prefix/'lib').glob('libcurl.so*'))]
    require(all((prefix/name).is_file() for name in ('bin/curl','lib/libcurl.so','lib/libcurl.so.4')), 'Curl SDK artifacts missing')
    return {path.relative_to(prefix).as_posix():sha(path) for path in paths}


def publish_sdk(base, prefix):
    """Called only after all native commands, the feature probe and relocation pass."""
    base,prefix = Path(base),Path(prefix)
    build = json.loads((base/'provenance/curl-modified-build.json').read_text())
    identity = inputs(base)
    require(build['status'] == 'CURL_SOURCE_BUILD_COMPLETED' and build['inputs'] == identity, 'No completed current modified curl build')
    validate_application(base,build.get('application'))
    application_name = relative(build.get('application_receipt'))
    require(Path(application_name).name == application_name and application_name.endswith('-application.json')
            and sha(base/'provenance'/application_name) == build.get('application_receipt_sha256')
            and json.loads((base/'provenance'/application_name).read_text()) == build['application'],
            'Completed curl application aggregate differs')
    require(set(build.get('steps',{})) == {'curl-configure','curl-make','curl-install','curl-version'},
            'Completed curl command inventory differs')
    source_cwd = build['application']['steps'][0]['command_record']['cwd']
    for name,row in build['steps'].items():
        path,log = base/'provenance'/(name+'.json'),base/'logs'/(name+'.log')
        actual = json.loads(path.read_text())
        require(actual == row.get('receipt') and actual.get('label') == name and
                type(actual.get('exit_status')) is int and actual['exit_status'] == 0 and
                actual.get('cwd') == source_cwd and actual.get('command') and
                sha(path) == row.get('receipt_sha256') and sha(log) == row.get('raw_log_sha256'),
                'Completed curl command proof changed')
    pending = json.loads((prefix/STATE).read_text())
    require(pending['status'] == 'BUILD_INCOMPLETE' and pending['inputs'] == identity, 'SDK publication was not preceded by current invalidation')
    loader = base/'provenance/loader-audit.json'
    report = json.loads(loader.read_text())
    require(report.get('passed') is True and report.get('prefix') == str(prefix.resolve()), 'SDK relocation did not pass')
    state = {'format':1,'status':'READY','inputs':identity,'curl_artifacts_sha256':artifacts(prefix),
             'modified_provider_build':build,'loader_audit_sha256':sha(loader),'published_unix_ns':time.time_ns(),
             'scope':'Modified curl source-build/output identity and relocation; complete CMotive qualification remains separate'}
    write_json(prefix/STATE,state)
    write_json(base/'provenance/curl-sdk-state.json',state)
    return state


def verify_sdk(base, prefix):
    base,prefix = Path(base),Path(prefix)
    path = prefix/STATE
    require(path.is_file() and not path.is_symlink(), 'Modified curl SDK receipt missing; rebuild from current locked sources')
    record = json.loads(path.read_text())
    require(record.get('format') == 1 and record.get('status') == 'READY', 'Modified curl SDK is incomplete')
    require(record.get('inputs') == inputs(base), 'SDK uses stale patch/lock/recipe inputs; rebuild required')
    build = record.get('modified_provider_build',{})
    require(build.get('status') == 'CURL_SOURCE_BUILD_COMPLETED' and build.get('inputs') == record['inputs'], 'Missing completed modified-provider build binding')
    validate_application(base,build.get('application'),raw=False)
    source_cwd = build['application']['steps'][0]['command_record']['cwd']
    application_name = relative(build.get('application_receipt'))
    require(Path(application_name).name == application_name and application_name.endswith('-application.json') and
            isinstance(build.get('application_receipt_sha256'),str) and
            re.fullmatch('[0-9a-f]{64}',build['application_receipt_sha256']),
            'Modified curl application aggregate identity missing')
    require(set(build.get('steps',{})) == {'curl-configure','curl-make','curl-install','curl-version'} and
            all(isinstance(row.get('receipt'),dict) and type(row['receipt'].get('exit_status')) is int
                and row['receipt']['exit_status'] == 0 and row['receipt'].get('label') == name and
                row['receipt'].get('cwd') == source_cwd and row['receipt'].get('command') and
                all(isinstance(row.get(key),str) and re.fullmatch('[0-9a-f]{64}',row[key])
                    for key in ('receipt_sha256','raw_log_sha256')) for name,row in build['steps'].items()),
            'Modified curl SDK completed command inventory differs')
    require(isinstance(record.get('loader_audit_sha256'),str) and
            re.fullmatch('[0-9a-f]{64}',record['loader_audit_sha256']), 'Modified curl loader audit identity missing')
    require(record.get('curl_artifacts_sha256') == artifacts(prefix), 'SDK curl bytes differ from the completed modified build')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-sdk',type=Path,required=True)
    args = parser.parse_args()
    verify_sdk(Path(__file__).resolve().parent,args.verify_sdk)
    print('Current modified curl SDK identity verified; no build or protocol qualification performed')


if __name__ == '__main__':
    main()
