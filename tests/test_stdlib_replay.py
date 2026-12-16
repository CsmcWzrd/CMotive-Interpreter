#!/usr/bin/env python3
"""Execute baseline-checked scalar and typed-buffer vectors as CMotive bytecode.

This test requires no native CMotive library. Expected values were captured only
after the supplied baseline passed its independent Python behavioral oracles.
Every executed function is the original CMotive standard-library implementation
compiled by CMotiveBCC and loaded from CMotiveAndObjective.exz.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from evidence_helpers import EvidenceRun, run_command

ROOT = Path(__file__).resolve().parents[1]


def literal(value):
    return '(-9223372036854775807-1)' if value == -(1 << 63) else str(int(value))


def case_source(row, index):
    api = row['api']
    name = api['cls'] + '.' + api['name']
    lines = [f'I32 Case{index} () {{', f'obj : {api["cls"]};']
    args, checks = [], 0
    for argid, arg in enumerate(row['args']):
        typ = arg['type']
        if arg.get('null'):
            args.append('Null')
        elif 'before' in arg:
            buf = f'b{argid}'
            lines.append(f'{buf} : {typ[:-1]}[{len(arg["before"])}] = {{'+','.join(map(literal, arg['before']))+'};')
            args.append(buf)
        else:
            args.append(f'({typ})({literal(arg["value"])})')
    call = f'obj.{api["name"]}('+','.join(args)+')'
    if api['returns'] == 'Void':
        lines.append(call+';')
    else:
        lines.append(f'actual : {api["returns"]} = {call};')
        lines.append(f'If (actual != ({api["returns"]})({literal(row["result"])})) {{ Println("case {index}: {name} result"); Println(actual); Return 1; }}')
        checks += 1
    for argid, arg in enumerate(row['args']):
        if 'after' not in arg:
            continue
        n = len(arg['after'])
        lines.append(f'e{argid} : {arg["type"][:-1]}[{n}] = {{'+','.join(map(literal, arg['after']))+'};')
        lines.append(f'k{argid} : I64 = 0; While (k{argid} < {n}) {{')
        lines.append(f'If (b{argid}[k{argid}] != e{argid}[k{argid}]) {{ Println("case {index}: {name} buffer {argid}"); Println(k{argid}); Return 1; }}')
        lines.append(f'k{argid}++; }}')
        checks += n
    lines.append('Return 0; }')
    return '\n'.join(lines), checks


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--samples', type=int, default=16)
    p.add_argument('--class-name')
    p.add_argument('--batch-size', type=int, default=24)
    args = p.parse_args()
    fixture = ROOT/'tests/fixtures/baseline-vectors.json'
    name = 'stdlib-replay-report'+('-'+args.class_name if args.class_name else '')+'.json'
    report = {'suite': 'standard-library-bytecode-replay', 'status': 'RUNNING',
              'case_count': 0, 'assertions': 0, 'methods': [],
              'parameters': vars(args),
              'passed_batches': 0, 'failures': []}
    with EvidenceRun(ROOT/'evidence'/name, report, script=__file__,
                     fixtures=[fixture, ROOT/'stdlib/api-baseline.json']) as evidence:
        if args.samples < 1 or args.batch_size < 1:
            raise ValueError('samples and batch size must be positive')
        data = json.loads(fixture.read_text())
        grouped = defaultdict(list)
        for row in data['cases']:
            if not args.class_name or row['api']['cls'] == args.class_name:
                grouped[row['api']['cls']+'.'+row['api']['name']].append(row)
        selected = [r for rows in grouped.values() for r in rows[:args.samples]]
        if not selected:
            raise ValueError('no baseline cases selected')
        report.update(fixture_sha256=hashlib.sha256(fixture.read_bytes()).hexdigest(),
                      case_count=len(selected), methods=sorted(grouped))
        work = ROOT/'tests/generated/replay'
        work.mkdir(parents=True, exist_ok=True)
        evidence.checkpoint()
        for start in range(0, len(selected), args.batch_size):
            rows = selected[start:start+args.batch_size]
            pieces, count = [], 0
            for off, row in enumerate(rows):
                text, n = case_source(row, start+off)
                pieces.append(text)
                count += n
            pieces.append('I32 main () {')
            for index in range(start, start+len(rows)):
                pieces.append(f'If (Case{index}() != 0) {{ Return 1; }}')
            pieces.append('Return 0; }')
            src = work/f'batch_{start}.CMOT'
            out = src.with_suffix('.exz')
            src.write_text('#####CMotive\n'+'\n'.join(pieces)+'\n#####CMotive-End\n')
            build = run_command([str(ROOT/'bin/CMotiveBCC'), str(src), '--link', str(ROOT/'stdlib/CMotiveAndObjective.exz'), '-o', str(out)], capture_output=True, text=True, timeout=120)
            if build.returncode:
                report['failures'].append({'batch': start, 'stage': 'compile', 'error': build.stdout+build.stderr,
                                          'exit': build.returncode, 'timeout': build.timed_out})
                print(f'batch {start}: COMPILE FAIL\n{build.stderr}', flush=True)
                evidence.checkpoint()
                continue
            run = run_command([str(ROOT/'bin/CMotive'), str(out)], capture_output=True, text=True, timeout=120)
            if run.returncode:
                report['failures'].append({'batch': start, 'stage': 'execute', 'error': run.stdout+run.stderr,
                                          'exit': run.returncode, 'timeout': run.timed_out})
                print(f'batch {start}: RUN FAIL\n{run.stdout}{run.stderr}', flush=True)
            else:
                report['assertions'] += count
                report['passed_batches'] += 1
                print(f'batch {start}: PASS ({len(rows)} cases, {count} checks)', flush=True)
            evidence.checkpoint()
        report['status'] = 'FAIL' if report['failures'] else 'PASS'
    print(json.dumps({k:report[k] for k in ['suite','status','case_count','assertions',
                                          'passed_batches','elapsed_seconds','evidence_errors']}, sort_keys=True))
    return report['status'] != 'PASS'


if __name__ == '__main__':
    raise SystemExit(main())
