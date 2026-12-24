#!/usr/bin/env python3
"""Qualify implemented network/backend paths; never promote full protocol parity."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from release_gate import source_fingerprint,test_fingerprint,current_binary_hashes
from qualify_native import save_receipt
import network_build
import provider_imap_evidence

ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=ROOT/'evidence'
SUITES=('test_web_backend','test_backend_services','test_network_transfer','test_ssh_snmp','test_tls_quic','test_database','test_noncopyable',
        'test_xml','test_regex','test_unicode')
PROTOCOL_SANITIZER_ENV={
    'CMOTIVE_TEST_CFLAGS':'-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer',
    'ASAN_OPTIONS':'detect_leaks=0:halt_on_error=1',
    'UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1',
}
PROTOCOL_SANITIZER_GROUP_CHECKS=[17,267,340,201]


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    EVIDENCE.mkdir(exist_ok=True)
    started=time.monotonic()
    source_id,test_id,binaries=source_fingerprint(),test_fingerprint(),current_binary_hashes()
    sdk_before=network_build.sdk_manifest(ROOT)
    peer_before={p.relative_to(ROOT).as_posix():sha(p) for p in sorted((ROOT/'3rd_party/test-tools').rglob('*'))
                 if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
    env=dict(os.environ,PYTHONUNBUFFERED='1',PYTHONDONTWRITEBYTECODE='1')
    for key in list(env):
        if key.startswith('CMOTIVE_') or key in {'LD_PRELOAD','LD_LIBRARY_PATH'}:env.pop(key,None)
    env['CMOTIVE_TLS_QUIC_EVIDENCE']=str(EVIDENCE/'tls-quic-details.json')
    report={'format':1,'status':'RUNNING','scope':'implemented Linux networking and backend APIs; controlled loopback peers',
            'source_fingerprint':source_id,'test_fingerprint':test_id,'binary_sha256':binaries,
            'network_sdk_sha256':sdk_before,'peer_tool_sha256':peer_before,'commands':[],'suites':[],
            'protocol_sanitizers':[], 'provider_imap':None,
            'limitations':['Full IMAP4rev2 conformance is not established by the UID-operation interoperability fixture.',
              'Third-party dependency libraries are source-built but not uniformly sanitizer-instrumented.',
              'LeakSanitizer is a separate unmet production gate; a skipped strict-LSan test is not a pass.',
              'Network transfers are synchronous; server/gateway and async facilities remain separate work.',
              'Native execution on other OS/architectures is not inferred from this Linux run.']}
    save_receipt(EVIDENCE/'network-qualification.json',report)
    def run(name,command,environment=None,timeout=900,log_directory=None):
        log=(log_directory or EVIDENCE)/('network-'+name+'.log');begin=time.monotonic()
        with log.open('wb') as output:
            try:code=subprocess.run(list(map(str,command)),cwd=ROOT,env=environment or env,stdout=output,stderr=subprocess.STDOUT,timeout=timeout).returncode
            except subprocess.TimeoutExpired:code=124;output.write(b'\nNETWORK QUALIFICATION TIMEOUT\n')
        text=log.read_text(errors='replace')
        row={'name':name,'command':list(map(str,command)),'exit':code,'status':'PASS' if code==0 else 'FAIL',
             'elapsed_seconds':round(time.monotonic()-begin,3),'log':log.relative_to(ROOT).as_posix(),'log_sha256':sha(log)}
        counts=re.findall(r'^Ran (\d+) tests? in ',text,re.MULTILINE)
        skip=re.findall(r'^OK \(skipped=(\d+)\)',text,re.MULTILINE)
        if counts:row.update(test_methods=int(counts[-1]),skipped_methods=int(skip[-1]) if skip else 0)
        print(name+': '+row['status'],flush=True)
        return row,text
    failures=[]
    try:
        if not sdk_before or not peer_before:raise RuntimeError('Required private SDK or pinned independent peer tools absent')
        # This is a separately retained public-libcurl proof. Its 29 cases are
        # neither VM unit-test methods nor full IMAP4rev2 conformance. A unique
        # output directory preserves every attempted run and its partial data.
        provider_work=Path(tempfile.mkdtemp(prefix='provider-imap-',dir=EVIDENCE))
        provider_output=provider_work/'results'
        compiler=shutil.which('cc')
        if not compiler:raise RuntimeError('Native compiler missing for provider capability qualification')
        command=[sys.executable,'-B',provider_imap_evidence.RUNNER,'--project',str(ROOT),
                 '--output',str(provider_output),'--cc',compiler]
        row,_=run('imap-capability-provider',command,timeout=420,log_directory=provider_work)
        report['provider_imap']=row
        result=provider_output/'result.json'
        if result.is_file():
            row.update(result=result.relative_to(ROOT).as_posix(),result_sha256=sha(result))
        if row['exit']==0:
            try:
                summary=provider_imap_evidence.validate_result(ROOT,result,compiler=compiler)
                row.update(cases=summary['cases'],evidence_sha256=summary['evidence_sha256'])
                errors=provider_imap_evidence.receipt_errors(ROOT,row)
                if errors:
                    row['status']='FAIL';row['validation_errors']=errors;failures.extend(errors)
            except (OSError,ValueError,RuntimeError,KeyError,TypeError,AssertionError) as error:
                row['status']='FAIL';row['validation_errors']=[str(error)];failures.append(row['name']+': '+str(error))
        else:
            failures.append(row['name'])
        save_receipt(EVIDENCE/'network-qualification.json',report)
        work=ROOT/'build/network-resource-qualification';work.mkdir(parents=True,exist_ok=True)
        report['work_directory']=work.relative_to(ROOT).as_posix()
        base=['cc','-std=c11','-O1','-g','-ffunction-sections','-fdata-sections','-Isrc','-Wall','-Wextra','-Wpedantic','-Werror',
              'tests/test_extension_resources.c','src/host_services.c', 'src/host_extended.c', 'src/extended80.c', 'src/extended80_parse.c', 'src/extended80_decimal.c', 'src/extended80_hex.c','-Wl,--gc-sections','-lm','-pthread']
        for mode,flags in [('ordinary',[]),('asan-ubsan',['-fsanitize=address,undefined','-fno-sanitize-recover=all','-fno-omit-frame-pointer']),
                           ('tsan',['-fsanitize=thread','-fno-omit-frame-pointer'])]:
            binary=work/('resource-'+mode)
            row,_=run('resource-'+mode+'-build',[*base,*flags,'-o',binary],timeout=120);report['commands'].append(row)
            if row['exit']:failures.append(row['name']);continue
            run_env=dict(env,ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1',TSAN_OPTIONS='halt_on_error=1')
            row,text=run('resource-'+mode,[binary],run_env,120);row['binary']=binary.relative_to(ROOT).as_posix();row['binary_sha256']=sha(binary);report['commands'].append(row)
            if row['exit'] or '6146 exact destructors' not in text:failures.append(row['name'])
        # Run the native Web/Backend contracts through the registered dispatcher
        # as well as through the actual compiler/VM suites below.
        for component,source,checks in [('web','tests/test_web_backend.c',26714),('backend','tests/test_backend_services.c',1890)]:
            for mode in ('ordinary','asan-ubsan','disabled'):
                if mode=='disabled' and component!='backend':continue
                name=component+'-'+mode;binary=work/name
                flags=['-fsanitize=address,undefined','-fno-sanitize-recover=all','-fno-omit-frame-pointer'] if mode=='asan-ubsan' else []
                enabled=mode!='disabled'
                command=['cc','-std=c11','-O1','-g','-Isrc','-Wall','-Wextra','-Wpedantic','-Werror',*flags]
                if enabled:command+=network_build.compile_flags(ROOT)
                command += [source,'src/host_services.c', 'src/host_extended.c', 'src/extended80.c', 'src/extended80_parse.c', 'src/extended80_decimal.c', 'src/extended80_hex.c','src/platform.c',*network_build.extension_sources(ROOT)]
                if enabled:command+=network_build.link_flags(ROOT)
                command+=['-lm','-pthread','-o',str(binary)]
                row,_=run(name+'-build',command,timeout=180);report['commands'].append(row)
                if row['exit']:failures.append(row['name']);continue
                run_env=dict(env,ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
                row,text=run(name,[binary],run_env,180)
                row['binary']=binary.relative_to(ROOT).as_posix();row['binary_sha256']=sha(binary)
                expected=13 if mode=='disabled' else checks
                row['expected_checks']=expected
                row['checks']=int(re.search(r': (\d+) checks passed',text).group(1)) if re.search(r': (\d+) checks passed',text) else 0
                report['commands'].append(row)
                if row['exit'] or row['checks']!=expected:failures.append(name)
        # The ordinary SSH/SNMP suite builds its own native adapter harness.
        # Run that exact four-method subset again with sanitizer flags; a
        # sanitizer pass on unrelated resource/Web/Backend code is not protocol
        # adapter coverage. The external dependency DSOs remain ordinary builds.
        protocol_env=dict(env,**PROTOCOL_SANITIZER_ENV)
        row,text=run('ssh-snmp-asan-ubsan',
                     [sys.executable,'-B','tests/test_ssh_snmp.py','NativeProtocolTests'],
                     protocol_env,300)
        groups=[int(value) for value in re.findall(r'\b(\d+) SSH/SNMP checks passed\b',text)]
        row.update(environment=dict(PROTOCOL_SANITIZER_ENV),group_checks=groups,
                   expected_group_checks=list(PROTOCOL_SANITIZER_GROUP_CHECKS),
                   checks=sum(groups),expected_checks=sum(PROTOCOL_SANITIZER_GROUP_CHECKS))
        if (row['exit'] or row.get('test_methods')!=4 or row.get('skipped_methods')!=0 or
                groups!=PROTOCOL_SANITIZER_GROUP_CHECKS or row['checks']!=825):
            row['status']='FAIL';failures.append(row['name'])
        report['protocol_sanitizers'].append(row)
        def suite(name):return run(name,[sys.executable,'-B','tests/'+name+'.py'])
        with ThreadPoolExecutor(max_workers=2) as pool:
            for row,text in pool.map(suite,SUITES):
                report['suites'].append(row)
                if row['exit'] or not row.get('test_methods') or (row.get('skipped_methods',0) and row['name']!='test_tls_quic'):
                    failures.append(row['name'])
                if row['name']=='test_tls_quic' and row.get('skipped_methods',0)>1:failures.append(row['name']+' unexpected skipped tests')
        report['source_identity_unchanged']=source_id==source_fingerprint()
        report['test_identity_unchanged']=test_id==test_fingerprint()
        report['binary_identity_unchanged']=binaries==current_binary_hashes()
        report['sdk_identity_unchanged']=sdk_before==network_build.sdk_manifest(ROOT)
        report['peer_identity_unchanged']=all((ROOT/p).is_file() and sha(ROOT/p)==value for p,value in peer_before.items())
        for key in ('source_identity_unchanged','test_identity_unchanged','binary_identity_unchanged','sdk_identity_unchanged','peer_identity_unchanged'):
            if not report[key]:failures.append(key)
        report['status']='FAIL' if failures else 'PASS'
    except Exception as error:
        failures.append(str(error));report['status']='FAIL'
    report['failures']=failures
    report['elapsed_seconds']=round(time.monotonic()-started,3)
    report['test_methods']=sum(row.get('test_methods',0) for row in report['suites'])
    report['skipped_methods']=sum(row.get('skipped_methods',0) for row in report['suites'])
    report['passed_methods']=report['test_methods']-report['skipped_methods'] if report['status']=='PASS' else None
    report['leak_checks_completed']=0
    report['full_imap4rev2_conformance']=False
    save_receipt(EVIDENCE/'network-qualification.json',report)
    print(json.dumps({key:report[key] for key in ('status','test_methods','skipped_methods','passed_methods','failures','elapsed_seconds')}))
    return 0 if report['status']=='PASS' else 1

if __name__=='__main__':sys.exit(main())
