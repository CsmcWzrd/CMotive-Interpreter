#!/usr/bin/env python3
"""Run the single exact diagnostic EXZ once, under the model's existing bound."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import time

ROOT=Path('/workspace/scratch/59e80f5ccddf/cmotive-interpreter')
PACKET=Path(__file__).resolve().parent

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    compile_result=json.loads((PACKET/'result.json').read_text())
    assert compile_result['exit_code']==0 and not compile_result['timed_out']
    program=PACKET/'ArrayVectorI64.exz'
    assert sha(program)==compile_result['output_sha256']
    identities={name:sha(ROOT/name) for name in compile_result['canonical_binary_sha256_before']}
    assert identities==compile_result['canonical_binary_sha256_before']
    source=PACKET/'ArrayVectorI64.CMOT'
    assert sha(source)==compile_result['input_sha256']
    checks=[int(value) for value in re.findall(r'ArrayVectorI64 check (\d+)',source.read_text())]
    assert checks==list(range(1,len(checks)+1))
    command=[str(ROOT/'bin/CMotive'),str(program)]
    report={'scope':'One execution of the exact diagnostic ArrayVectorI64 model; not full-suite or release qualification','command':command,'cwd':str(ROOT),'timeout_seconds':90,'source_sha256':sha(source),'exz_sha256':sha(program),'generated_model_assertions':len(checks),'canonical_binary_sha256_before':identities,'started_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'status':'RUNNING'}
    result_file=PACKET/'model-result.json'
    assert not result_file.exists(), 'Do not repeat or overwrite a diagnostic execution'
    result_file.write_text(json.dumps(report,indent=2)+'\n')
    before=resource.getrusage(resource.RUSAGE_CHILDREN);start=time.monotonic();timed_out=False
    with (PACKET/'model-stdout.log').open('wb') as stdout,(PACKET/'model-stderr.log').open('wb') as stderr:
        process=subprocess.Popen(command,cwd=ROOT,stdout=stdout,stderr=stderr,start_new_session=True)
        try:code=process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            timed_out=True;os.killpg(process.pid,signal.SIGKILL);process.wait();code=process.returncode
    wall=time.monotonic()-start;after=resource.getrusage(resource.RUSAGE_CHILDREN)
    report.update(status='TIMEOUT' if timed_out else ('PASS' if code==0 else 'FAIL'),exit_code=code,timed_out=timed_out,wall_seconds=wall,user_cpu_seconds=after.ru_utime-before.ru_utime,system_cpu_seconds=after.ru_stime-before.ru_stime,peak_rss_kib=after.ru_maxrss,minor_page_faults=after.ru_minflt-before.ru_minflt,major_page_faults=after.ru_majflt-before.ru_majflt,voluntary_context_switches=after.ru_nvcsw-before.ru_nvcsw,involuntary_context_switches=after.ru_nivcsw-before.ru_nivcsw,stdout_bytes=(PACKET/'model-stdout.log').stat().st_size,stderr_bytes=(PACKET/'model-stderr.log').stat().st_size,stdout_sha256=sha(PACKET/'model-stdout.log'),stderr_sha256=sha(PACKET/'model-stderr.log'),canonical_binaries_unchanged=identities=={name:sha(ROOT/name) for name in identities},source_and_exz_unchanged=sha(source)==report['source_sha256'] and sha(program)==report['exz_sha256'])
    result_file.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({key:report[key] for key in ['status','exit_code','timed_out','generated_model_assertions','wall_seconds','user_cpu_seconds','system_cpu_seconds','peak_rss_kib','stdout_bytes','stderr_bytes','canonical_binaries_unchanged','source_and_exz_unchanged']},indent=2))
    assert report['canonical_binaries_unchanged'] and report['source_and_exz_unchanged']

if __name__=='__main__':main()
