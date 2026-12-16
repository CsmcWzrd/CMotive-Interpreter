#!/usr/bin/env python3
"""Replay original supplied preprocessor QA through the actual native tools.

The only source adaptation is the mandatory interpreter marker envelope.
All 24 programs use marked interpreted headers, including the Sys::IO imports.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import zipfile
from evidence_helpers import EvidenceRun

ROOT=Path(__file__).resolve().parents[1]
PREFIX="cmotive-0.3.0-selfhost/quality-assurance/cases/preprocessor/"

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def replay(report):
    archive=ROOT/'vendor/cmotive-frontend-0.3.0-source.zip'
    compiler=ROOT/'bin/CMotiveBCC';runtime=ROOT/'bin/CMotive'
    results=[];passed=assertions=blocked=0
    with zipfile.ZipFile(archive) as z,tempfile.TemporaryDirectory(prefix='cmotive-original-preprocessor-') as tmp:
        directory=Path(tmp)
        for name in z.namelist():
            if not name.startswith(PREFIX):continue
            relative=PurePosixPath(name[len(PREFIX):])
            if relative.is_absolute() or '..' in relative.parts:raise ValueError('unsafe source archive path')
            if relative.suffix.upper() not in ('.CMOT','.CMTV','.HMOT','.HMTV'):continue
            path=directory.joinpath(*relative.parts);path.parent.mkdir(parents=True,exist_ok=True)
            body=z.read(name).decode('utf-8')
            path.write_text('#####CMotive\n'+body+'\n#####CMotive-End\n')
        for path in sorted(directory.glob('pp_*.CMOT')):
            number=int(path.stem.split('_')[1]);count=len(re.findall(r'QA-TEST:\s*PP-\d+',path.read_text()))
            output=path.with_suffix('.exz')
            build=subprocess.run([str(compiler),str(path),'-I',str(ROOT/'stdlib/include'),'-o',str(output)],capture_output=True,text=True,timeout=30)
            row={'file':str(PurePosixPath(PREFIX)/path.name),'assertion_markers':count,'compile_exit':build.returncode}
            if build.returncode:
                row.update(result='COMPILE_FAILURE',diagnostic=build.stderr.replace(str(directory),'<temporary-source>'))
                blocked+=1
            elif not output.is_file() or output.stat().st_size==0:
                row.update(result='MISSING_OUTPUT',diagnostic='successful compilation created no archive')
                blocked+=1
            else:
                run=subprocess.run([str(runtime),str(output)],capture_output=True,text=True,timeout=15)
                good=run.returncode==0 and not run.stdout and not run.stderr
                row.update(run_exit=run.returncode,stdout=run.stdout,stderr=run.stderr,result='PASS' if good else 'RUNTIME_FAILURE')
                if good:passed+=1;assertions+=count
                else:blocked+=1
            results.append(row)
    data={
        'schema':1,'source_adaptation':'Mandatory exact interpreter marker envelopes only',
        'original_archive':str(archive.relative_to(ROOT)),'original_archive_sha256':sha(archive),
        'compiler_sha256':sha(compiler),'runtime_sha256':sha(runtime),
        'source_sha256':{str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'src/source.c',ROOT/'src/preprocess.c',ROOT/'src/preprocess.h')},
        'passing_programs':passed,'passing_original_assertion_markers':assertions,
        'failing_programs':blocked,'cases':results,
    }
    data['status']='PASS' if (passed,assertions,blocked)==(24,192,0) else 'FAIL'
    if len(results)!=24 or sum(row['assertion_markers'] for row in results)!=192:raise AssertionError('original corpus shape changed')
    report.parent.mkdir(parents=True,exist_ok=True);report.write_text(json.dumps(data,indent=2)+'\n')
    print(f'Original preprocessor replay: {passed} programs / {assertions} inherited assertions PASS; {blocked} failing programs')
    return data

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--report',type=Path,default=ROOT/'evidence/original-preprocessor-replay.json')
    options=parser.parse_args();status={'status':'RUNNING'}
    with EvidenceRun(options.report,status,script=__file__,fixtures=[ROOT/'vendor/cmotive-frontend-0.3.0-source.zip']):
        status.update(replay(options.report))
    raise SystemExit(0 if status['status']=='PASS' else 1)
