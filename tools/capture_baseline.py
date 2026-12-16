#!/usr/bin/env python3
"""Development-only capture from the supplied baseline's independent tests.

The original native library is an explicit test oracle input; it is never linked
to CMotive, included in interpreted packages, or needed to run the captured tests.
Sampling stores only independent stateless calls with typed before/after buffers.
"""
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import random
import runpy
import sys
import threading

baseline = Path(sys.argv[1]).resolve()
destination = Path(sys.argv[2]).resolve()
destination.mkdir(parents=True, exist_ok=True)
library = baseline / 'prebuilt/linux-x86_64/libCMotiveAndObjective-1.0.0.so'
sys.path.insert(0, str(baseline / 'tests'))
import native_vectors


class Recorder(native_vectors.Recorder):
    def __init__(self, api):
        super().__init__(api)
        self.samples = {}
        self.totals = {}
        self.rng = random.Random(712830)
        self.lock = threading.RLock()

    def capture(self, api, args, run):
        with self.lock:
            key = api['cls'] + '.' + api['name']
            self.count[key] = 0  # the inherited snapshot's ten-case cap is replaced below
            snap = self.snapshot(api, args)
            result = run()
            if snap is None:
                return result
            values, buffers = snap
            for index, obj in buffers:
                values[index]['after'] = list(obj) if isinstance(obj, C.Array) else [obj.value]
            row = {'api': api, 'args': values, 'result': result}
            n = self.totals[key] = self.totals.get(key, 0) + 1
            rows = self.samples.setdefault(key, [])
            if len(rows) < 16:
                rows.append(row)
            else:
                index = self.rng.randrange(n)
                if index < 16:
                    rows[index] = row
            return result

    def write(self, directory, source_fp, tests_fp):
        rows = [row for key in sorted(self.samples) for row in self.samples[key]]
        output = {
            'status': 'CAPTURED_AFTER_INDEPENDENT_BASELINE_PASS',
            'baseline_source_fingerprint': source_fp,
            'baseline_tests_fingerprint': tests_fp,
            'baseline_library_sha256': hashlib.sha256(library.read_bytes()).hexdigest(),
            'sampling_seed': 712830,
            'methods': sorted(self.samples),
            'cases': rows,
        }
        (destination / 'baseline-vectors.json').write_text(json.dumps(output, separators=(',', ':')) + '\n')
        print('Captured', len(rows), 'stateless bytecode replay vectors across', len(self.samples), 'methods.', flush=True)


native_vectors.Recorder = Recorder
os.environ['CMO_RECORD_VECTORS'] = str(destination)
sys.argv = [str(baseline / 'tests/test_core.py'), str(library), str(destination / 'baseline-oracle-report.json')]
runpy.run_path(sys.argv[0], run_name='__main__')
