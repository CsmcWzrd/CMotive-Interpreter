#!/usr/bin/env python3
"""Run the supplied frontend's executable QA against the interpreter edition.

Reads the unchanged vendored source ZIP. Only the required case-sensitive
interpreter envelope is added to positive/negative source copies. Sys imports
resolve to the marked interpreter libraries, never to the native runtime.
Unsupported positive cases remain gaps and make the conformance profile fail.
"""
import argparse
import collections
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile

from evidence_helpers import EvidenceRun, run_command

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT/'vendor/cmotive-frontend-0.3.0-source.zip'
PREFIX = 'cmotive-0.3.0-selfhost/quality-assurance/'
BEGIN, END = b'#####CMotive\n', b'\n#####CMotive-End\n'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(arguments, directory, timeout):
    result = run_command([str(a) for a in arguments], cwd=directory,
        capture_output=True, text=True, timeout=timeout)
    return {'exit': result.returncode, 'timeout': result.timed_out,
            'stdout': result.stdout[-12000:], 'stderr': result.stderr[-12000:]}


def run(compiler, vm, timeout, report_only=False):
    report = {'scope': 'unchanged original runtime/feature/negative QA with interpreter envelopes',
              'status': 'RUNNING', 'positive_cases': [], 'negative_cases': [],
              'compiler_sha256': digest(compiler.read_bytes()), 'vm_sha256': digest(vm.read_bytes()),
              'canonical_commands': compiler.resolve() == (ROOT/'bin/CMotiveBCC').resolve() and vm.resolve() == (ROOT/'bin/CMotive').resolve(),
              'baseline_zip_sha256': digest(VENDOR.read_bytes()),
              'source_changes': ['mandatory first and last interpreter marker lines'],
              'stdlib_resolution': 'marked interpreter Sys headers from stdlib/include'}
    destination = ROOT/'evidence/original-language-replay.json'
    with EvidenceRun(destination, report, script=__file__, fixtures=[VENDOR]) as evidence:
        with zipfile.ZipFile(VENDOR) as archive, tempfile.TemporaryDirectory(prefix='cmotive-original-qa-') as temporary:
            directory = Path(temporary)
            names = sorted(name for name in archive.namelist()
                           if name.startswith(PREFIX+'cases/') and not name.endswith('/'))
            sources = {}
            for name in names:
                relative = PurePosixPath(name[len(PREFIX):])
                if relative.is_absolute() or '..' in relative.parts or '\\' in name:
                    raise ValueError('invalid baseline member path')
                if relative.suffix.upper() in {'.CMOT', '.CMTV', '.HMOT', '.HMTV'}:
                    raw = archive.read(name)
                    sources[str(relative)] = raw
                    path = directory/str(relative)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(BEGIN+raw.rstrip(b'\r\n')+END)
            manifest = list(csv.DictReader(io.StringIO(archive.read(PREFIX+'manifest.tsv').decode()), delimiter='\t'))
            manifest_ids = collections.defaultdict(list)
            for row in manifest:
                manifest_ids[row['artifact']].append(row['id'])
            for relative, raw in sorted(sources.items()):
                if not relative.startswith(('cases/runtime/', 'cases/features/')) or not relative.endswith('.CMOT'):
                    continue
                path = directory/relative
                output = path.with_suffix('.exz')
                ids = re.findall(rb'QA-TEST:\s*([A-Z0-9-]+)', raw)
                identifiers = [value.decode() for value in ids]
                expected_count = 32 if '/runtime/' in relative else 4
                row = {'source': relative, 'source_sha256': digest(raw),
                       'assertion_ids': identifiers, 'assertion_count': len(identifiers)}
                report['positive_cases'].append(row)
                if len(identifiers) != expected_count or sorted(identifiers) != sorted(manifest_ids[relative]):
                    row.update(status='INVALID_FIXTURE', diagnostic='baseline IDs differ from its manifest')
                    continue
                compiled = command([compiler, path, '-I', ROOT/'stdlib/include',
                                    '-I', path.parent, '-o', output], directory, timeout)
                row['compile'] = compiled
                if compiled['timeout']:
                    row['status'] = 'TIMEOUT'
                elif compiled['exit'] < 0:
                    row['status'] = 'COMPILER_CRASH'
                elif compiled['exit'] != 0:
                    row['status'] = 'COMPILE_GAP'
                elif not output.is_file() or output.stat().st_size == 0:
                    row['status'] = 'MISSING_OUTPUT'
                else:
                    row['archive_sha256'] = digest(output.read_bytes())
                    executed = command([vm, output], directory, timeout)
                    row['run'] = executed
                    if executed['timeout']:
                        row['status'] = 'TIMEOUT'
                    elif executed['exit'] < 0:
                        row['status'] = 'RUNTIME_CRASH'
                    elif executed['exit'] != 0 or 'FAIL ' in executed['stdout']+executed['stderr']:
                        row['status'] = 'SEMANTIC_GAP'
                    else:
                        row['status'] = 'PASS'
                print(relative+': '+row['status'], flush=True)
                evidence.checkpoint()
            negative_manifest = csv.DictReader(io.StringIO(archive.read(PREFIX+'cases/negative/cases.tsv').decode()), delimiter='\t')
            for negative in negative_manifest:
                identifier, kind = negative['id'], negative['kind']
                path = directory/(identifier+'.CMOT')
                row = {'id': identifier, 'kind': kind, 'source': negative['path']}
                if kind != 'missing-input':
                    raw = archive.read(PREFIX+negative['path'])
                    path.write_bytes(BEGIN+raw.rstrip(b'\r\n')+END)
                    row['source_sha256'] = digest(raw)
                output = directory/(identifier+'.exz')
                sentinel = b'previous output must be preserved\x00'
                output.write_bytes(sentinel)
                outcome = command([compiler, path, '-o', output], directory, timeout)
                row['compile'] = outcome
                row['output_preserved'] = output.read_bytes() == sentinel
                row['status'] = 'PASS' if (0 < outcome['exit'] < 124 and
                    not outcome['timeout'] and bool(outcome['stderr']) and row['output_preserved']) else 'REJECTION_GAP'
                report['negative_cases'].append(row)
            positive = report['positive_cases']
            negative = report['negative_cases']
            report['summary'] = {
                'positive_groups': len(positive),
                'positive_groups_passed': sum(row['status']=='PASS' for row in positive),
                'original_assertions': sum(row['assertion_count'] for row in positive),
                'original_assertions_in_passed_groups': sum(row['assertion_count'] for row in positive if row['status']=='PASS'),
                'negative_cases': len(negative),
                'negative_cases_passed': sum(row['status']=='PASS' for row in negative),
                'gaps': [{'source': row.get('source'), 'status': row['status']}
                         for row in positive+negative if row['status']!='PASS'],
            }
            # A report-only run is useful during implementation, but the report
            # never labels unsupported or failed original programs as passing.
            report['status'] = 'PASS' if not report['summary']['gaps'] else 'FAIL'
    print(json.dumps(report['summary'], indent=2))
    return 0 if report_only or report['status']=='PASS' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--compiler', type=Path, default=ROOT/'bin/CMotiveBCC')
    parser.add_argument('--vm', type=Path, default=ROOT/'bin/CMotive')
    parser.add_argument('--timeout', type=int, default=120)
    parser.add_argument('--report-only', action='store_true', help='return success after writing a truthful gap report')
    options = parser.parse_args()
    raise SystemExit(run(options.compiler.resolve(), options.vm.resolve(), options.timeout, options.report_only))
