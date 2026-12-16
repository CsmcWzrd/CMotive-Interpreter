#!/usr/bin/env python3
"""One bounded canonical compile of the retained timeout input, without source edits."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import time

ROOT=Path('/workspace/scratch/59e80f5ccddf/cmotive-interpreter')
PACKET=Path(__file__).resolve().parent
BASE=PACKET.parent
EXPECTED='c797b975694981c5b9f9dafbd7c8d0f231a3d01e0bf144502f78afd8772b107c'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def host_state():
    values={'affinity':sorted(os.sched_getaffinity(0))}
    for name in ['/proc/loadavg','/sys/fs/cgroup/cpu.max','/sys/fs/cgroup/cpu.stat','/sys/fs/cgroup/memory.max','/sys/fs/cgroup/memory.current','/sys/fs/cgroup/memory.events']:
        try: values[name]=Path(name).read_text()
        except OSError as error: values[name]={'unavailable':str(error)}
    return values

def process_sample(pid,elapsed):
    result={'elapsed_seconds':round(elapsed,6)}
    for name in ['stat','status','wchan']:
        try: result[name]=Path('/proc')/str(pid)/name;result[name]=result[name].read_text()
        except OSError as error: result[name]={'unavailable':str(error)}
    try:
        maps=(Path('/proc')/str(pid)/'maps').read_text()
        result['mapped_files']=sorted({line.split(None,5)[5] for line in maps.splitlines() if len(line.split(None,5))==6 and line.split(None,5)[5].startswith('/')})
    except OSError as error: result['mapped_files']={'unavailable':str(error)}
    return result

def main():
    original=BASE/'ArrayVectorI64.CMOT'
    assert original.stat().st_size==46763 and sha(original)==EXPECTED
    source=PACKET/'ArrayVectorI64.CMOT';source.write_bytes(original.read_bytes())
    historical=json.loads((BASE/'stdlib-models-report.json').read_text())
    identities={name:sha(ROOT/name) for name in historical['binary_sha256']}
    assert identities==historical['binary_sha256'], 'Canonical binaries differ from retained failed run'
    selected=['src/compiler.c','tests/test_stdlib_models.py','tests/evidence_helpers.py','tools/release_gate.py']
    inputs={name:sha(ROOT/name) for name in selected}
    assert inputs['tests/test_stdlib_models.py']==historical['input_sha256']['tests/test_stdlib_models.py']
    output=PACKET/'ArrayVectorI64.exz'
    assert not output.exists(), 'Do not overwrite a diagnostic compile output'
    command=[str(ROOT/'bin/CMotiveBCC'),str(source),'--link',str(ROOT/'stdlib/CMotiveAndObjective.exz'),'-o',str(output)]
    report={'scope':'One isolated diagnostic compile of the exact previously timed-out input; not suite qualification','command':command,'cwd':str(ROOT),'hard_wall_limit_seconds':180,'original_model_timeout_seconds':90,'input_sha256':EXPECTED,'input_bytes':46763,'canonical_binary_sha256_before':identities,'source_files_sha256_before':inputs,'host_before':host_state(),'environment':{key:os.environ.get(key) for key in ['CMOTIVE_ROOT','CMOTIVE_TOOL_DIR','CMOTIVE_TEST_VM','CMOTIVE_TEST_COMPILER','LD_LIBRARY_PATH','LD_PRELOAD','PARROT_RUNTIME','ASAN_OPTIONS','UBSAN_OPTIONS','LSAN_OPTIONS']},'started_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'status':'RUNNING','samples':[]}
    (PACKET/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    before=resource.getrusage(resource.RUSAGE_CHILDREN)
    started=time.monotonic();timed_out=False
    with (PACKET/'stdout.log').open('wb') as stdout,(PACKET/'stderr.log').open('wb') as stderr:
        process=subprocess.Popen(command,cwd=ROOT,stdout=stdout,stderr=stderr,start_new_session=True)
        report['process_id']=process.pid
        print('Started one isolated canonical compile, PID',process.pid,flush=True)
        deadline=started+180
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0:
                timed_out=True
                os.killpg(process.pid,signal.SIGKILL)
                process.wait()
                break
            try:
                code=process.wait(timeout=min(10,remaining))
                break
            except subprocess.TimeoutExpired:
                report['samples'].append(process_sample(process.pid,time.monotonic()-started))
                (PACKET/'progress.json').write_text(json.dumps({'process_id':process.pid,'samples':report['samples']},indent=2)+'\n')
        code=process.returncode
    elapsed=time.monotonic()-started
    after=resource.getrusage(resource.RUSAGE_CHILDREN)
    identities_after={name:sha(ROOT/name) for name in identities}
    inputs_after={name:sha(ROOT/name) for name in selected}
    report.update(status='TIMEOUT' if timed_out else 'COMPLETED',exit_code=code,timed_out=timed_out,wall_seconds=elapsed,user_cpu_seconds=after.ru_utime-before.ru_utime,system_cpu_seconds=after.ru_stime-before.ru_stime,peak_rss_kib=after.ru_maxrss,minor_page_faults=after.ru_minflt-before.ru_minflt,major_page_faults=after.ru_majflt-before.ru_majflt,voluntary_context_switches=after.ru_nvcsw-before.ru_nvcsw,involuntary_context_switches=after.ru_nivcsw-before.ru_nivcsw,input_blocks=after.ru_inblock-before.ru_inblock,output_blocks=after.ru_oublock-before.ru_oublock,host_after=host_state(),canonical_binaries_unchanged=identities_after==identities,source_files_unchanged=inputs_after==inputs,input_unchanged=sha(source)==EXPECTED,stdout_sha256=sha(PACKET/'stdout.log'),stderr_sha256=sha(PACKET/'stderr.log'),stdout_bytes=(PACKET/'stdout.log').stat().st_size,stderr_bytes=(PACKET/'stderr.log').stat().st_size,output_exists=output.is_file(),output_sha256=sha(output) if output.is_file() else None,output_bytes=output.stat().st_size if output.is_file() else None)
    (PACKET/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({key:report[key] for key in ['status','exit_code','timed_out','wall_seconds','user_cpu_seconds','system_cpu_seconds','peak_rss_kib','stdout_bytes','stderr_bytes','output_exists','output_bytes','canonical_binaries_unchanged','source_files_unchanged']},indent=2),flush=True)
    assert report['canonical_binaries_unchanged'] and report['source_files_unchanged'] and report['input_unchanged']

if __name__=='__main__':main()
