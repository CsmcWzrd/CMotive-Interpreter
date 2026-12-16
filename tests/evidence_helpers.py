"""Atomic, build-bound evidence for executable test suites.

A running or interrupted suite must never inherit an earlier PASS receipt.
Only a completed suite whose inputs and binaries stayed unchanged may pass.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.release_gate import current_binary_hashes, source_fingerprint


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                         dir=path.parent, prefix=path.name+'.',
                                         suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _output_text(value):
    if value is None:
        return ''
    return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value


def run_command(command, *, timeout, **kwargs):
    """Turn a killed timed-out child into an ordinary recorded test failure."""
    try:
        result = subprocess.run(command, timeout=timeout, **kwargs)
        result.timed_out = False
        return result
    except subprocess.TimeoutExpired as error:
        result = subprocess.CompletedProcess(
            command, 124, _output_text(error.stdout),
            _output_text(error.stderr)+f'\nTIMEOUT after {timeout} seconds\n')
        result.timed_out = True
        return result


class EvidenceRun:
    def __init__(self, path, report, *, script, fixtures=()):
        self.path = Path(path)
        self.report = report
        self.started = time.monotonic()
        self.before = None
        paths = [Path(script).resolve(), Path(__file__).resolve(),
                 ROOT/'tools/release_gate.py', ROOT/'Makefile',
                 ROOT/'stdlib/CMotiveAndObjective.CMOT']
        paths.extend(Path(p).resolve() for p in fixtures)
        self.inputs = sorted(set(paths))
        self.report.update({
            'evidence_schema': 1, 'run_id': uuid.uuid4().hex,
            'status': 'RUNNING', 'started_at_utc': _utc_now(),
            'command': list(sys.argv), 'process_id': os.getpid(),
            'build_identity_unchanged': False, 'input_identity_unchanged': False,
            'evidence_errors': [],
        })

    def _identity(self):
        inputs = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in self.inputs}
        native_path = os.environ.get("CMOTIVE_NATIVE_ARTIFACT_MANIFEST")
        if native_path:
            from tools.native_evidence import load_artifact_manifest
            manifest = load_artifact_manifest(ROOT, native_path, require_host=True)
            native_path = Path(native_path)
            if not native_path.is_absolute():
                native_path = ROOT / native_path
            native_path = native_path.resolve(strict=True)
            inputs[native_path.relative_to(ROOT).as_posix()] = hashlib.sha256(native_path.read_bytes()).hexdigest()
            binaries = {
                row["path"]: hashlib.sha256((ROOT / row["path"]).read_bytes()).hexdigest()
                for row in manifest["artifacts"].values()
            }
        else:
            binaries = current_binary_hashes()
        missing = [name for name, digest in binaries.items() if digest is None]
        if missing:
            raise FileNotFoundError('Required build artifacts are missing: '+', '.join(missing))
        return {'source_fingerprint': source_fingerprint(),
                'binary_sha256': binaries,
                'input_sha256': inputs}

    def __enter__(self):
        self.checkpoint()
        try:
            self.before = self._identity()
            self.report.update(self.before)
            self.checkpoint()
        except BaseException as error:
            self._finish(error)
            raise
        return self

    def checkpoint(self):
        self.report['elapsed_seconds'] = round(time.monotonic()-self.started, 3)
        _atomic_json(self.path, self.report)

    def _finish(self, error=None):
        if error is not None:
            self.report['status'] = 'FAIL'
            self.report['evidence_errors'].append({
                'type': type(error).__name__, 'error': str(error)})
        elif self.report['status'] != 'PASS':
            self.report['status'] = 'FAIL'
        try:
            after = self._identity()
            if self.before is not None:
                build_stable = (
                    self.before['source_fingerprint'] == after['source_fingerprint']
                    and self.before['binary_sha256'] == after['binary_sha256'])
                input_stable = self.before['input_sha256'] == after['input_sha256']
                self.report['build_identity_unchanged'] = build_stable
                self.report['input_identity_unchanged'] = input_stable
                if not build_stable or not input_stable:
                    self.report['status'] = 'FAIL'
                    self.report['identity_after'] = after
                    self.report['evidence_errors'].append({
                        'type': 'ChangedIdentity',
                        'error': 'Source, build, binary or test inputs changed during execution.'})
            else:
                self.report['status'] = 'FAIL'
        except BaseException as identity_error:
            self.report['status'] = 'FAIL'
            self.report['evidence_errors'].append({
                'type': type(identity_error).__name__,
                'error': 'Final identity capture failed: '+str(identity_error)})
        self.report['finished_at_utc'] = _utc_now()
        self.checkpoint()

    def __exit__(self, kind, error, traceback):
        self._finish(error)
        return False
