#!/usr/bin/env python3
"""Verify the five documentation examples in a relocated, header-free runtime.

This is focused documentation-example verification, not release qualification.
Only loopback HTTP/TLS fixtures and fresh local databases/files are used. TLS
private keys are generated in a temporary directory and are never retained.
"""
import argparse
import base64
import contextlib
import datetime
import gzip
import hashlib
import http.server
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback

sys.dont_write_bytecode = True
PACKET = Path(__file__).resolve().parent
NAMES = ('http-fetch', 'sqlite-notes', 'form-json', 'crypto-tokens', 'gzip-roundtrip')
EXTRA_LIBRARY = {'form-json', 'crypto-tokens'}
BASE_RUNTIME = (
    'bin/CMotive', 'bin/CMotiveBCC', 'lib/libparrot.so.8.2.0',
    'libexec/CMotive.exz', 'libexec/CMotiveBCC.exz', 'stdlib/Sys.exz',
    'stdlib/CMotiveAndObjective.exz', 'stdlib/SysSTL.exz',
)
EXPECTED_PRIVATE = (
    'libparrot.so', 'libcurl.so', 'libcrypto.so', 'libssl.so', 'libz.so',
    'libsqlite3.so', 'libssh.so', 'libnetsnmp.so', 'libnghttp2.so',
    'libnghttp3.so', 'libngtcp2.so',
)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def require(condition, explanation):
    if not condition:
        raise AssertionError(explanation)


def fixture_tls(directory):
    """Generate one ephemeral CA and one loopback server identity."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    directory.mkdir()
    now = datetime.datetime.now(datetime.timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,
                                       'CMotive quickstart local test CA')])
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
          .public_key(key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - datetime.timedelta(days=1))
          .not_valid_after(now + datetime.timedelta(days=2))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                         key_encipherment=False, data_encipherment=False, key_agreement=False,
                         key_cert_sign=True, crl_sign=True, encipher_only=None,
                         decipher_only=None), critical=True)
          .sign(key, hashes.SHA256()))
    ca_path = directory / 'local-test-ca.pem'
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    cert = (x509.CertificateBuilder().subject_name(server_name).issuer_name(name)
            .public_key(server_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([
                x509.DNSName('localhost'),
                x509.IPAddress(ipaddress.ip_address('127.0.0.1')),
            ]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = directory / 'server.pem', directory / 'server-key.pem'
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(server_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    key_path.chmod(0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert_path), str(key_path))
    return context, ca_path


class Evidence:
    def __init__(self, output, root):
        self.output, self.root = output, root
        self.logs = output / 'logs'
        self.logs.mkdir(parents=True, exist_ok=True)
        self.commands = []
        self.checks = []
        self.environment = dict(os.environ)
        removed = []
        for key in list(self.environment):
            if key.startswith('CMOTIVE_') or key.startswith('LD_') or key in {
                'http_proxy', 'https_proxy', 'all_proxy', 'HTTP_PROXY',
                'HTTPS_PROXY', 'ALL_PROXY', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
                'CURL_CA_BUNDLE', 'LIBRARY_PATH', 'CPATH', 'C_INCLUDE_PATH',
                'CPLUS_INCLUDE_PATH', 'PYTHONPATH',
            }:
                removed.append(key)
                del self.environment[key]
        self.environment.update(PYTHONDONTWRITEBYTECODE='1',
                                NO_PROXY='localhost,127.0.0.1,::1')
        self.report = {
            'schema': 1,
            'scope': 'focused documentation-example verification; not canonical release qualification',
            'status': 'RUNNING',
            'started_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'root': str(root),
            'python': sys.version,
            'compiler_interface_abi': 7,
            'environment_removed_names': sorted(removed),
            'environment_overrides': {
                'PYTHONDONTWRITEBYTECODE': '1', 'NO_PROXY': 'localhost,127.0.0.1,::1',
            },
            'fixtures': 'ephemeral loopback HTTP/TLS, local generated CA/key, local SQLite database',
            'private_keys_retained': False,
            'compiled_examples': 0,
            'verified_archives': 0,
            'scenario_checks': 0,
            'isolation_checks': 0,
            'checks': self.checks,
        }

    def check(self, category, name):
        self.checks.append({'category': category, 'name': name, 'status': 'PASS'})

    def command(self, name, argv, cwd, expected=0, timeout=60):
        number = len(self.commands) + 1
        stem = f'{number:02d}-' + re.sub(r'[^A-Za-z0-9_.-]+', '-', name)
        stdout_path, stderr_path = self.logs / (stem + '.stdout.log'), self.logs / (stem + '.stderr.log')
        row = {'name': name, 'argv': list(map(str, argv)), 'cwd': str(cwd),
               'expected_exit': expected, 'timeout_seconds': timeout,
               'stdout_log': str(stdout_path.relative_to(self.output)),
               'stderr_log': str(stderr_path.relative_to(self.output))}
        self.commands.append(row)
        started = time.monotonic()
        try:
            result = subprocess.run(row['argv'], cwd=cwd, env=self.environment,
                                    capture_output=True, timeout=timeout)
            stdout_path.write_bytes(result.stdout)
            stderr_path.write_bytes(result.stderr)
            row['exit_code'] = result.returncode
        except subprocess.TimeoutExpired as exc:
            stdout_path.write_bytes(exc.stdout or b'')
            stderr_path.write_bytes(exc.stderr or b'')
            row['timed_out'] = True
            raise
        finally:
            row['seconds'] = round(time.monotonic() - started, 6)
            for label, path in (('stdout', stdout_path), ('stderr', stderr_path)):
                if path.exists():
                    row[label + '_sha256'] = sha256(path)
            write_json(self.output / 'commands.json', self.commands)
        require(result.returncode == expected,
                f'{name}: expected exit {expected}, got {result.returncode}; see {stderr_path}')
        print(f'{number:02d} PASS {name}', flush=True)
        return result.stdout.decode('utf-8'), result.stderr.decode('utf-8', 'replace')

    def finish(self, status):
        self.report['status'] = status
        self.report['finished_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        self.report['scenario_checks'] = sum(c['category'] == 'scenario' for c in self.checks)
        self.report['isolation_checks'] = sum(c['category'] == 'isolation' for c in self.checks)
        self.report['total_checks'] = len(self.checks)
        self.report['commands'] = len(self.commands)
        self.report['command_ledger_sha256'] = sha256(self.output / 'commands.json') if self.commands else None
        write_json(self.output / 'validation.json', self.report)


def validate_sources(evidence):
    doc = evidence.root / 'docs/BACKEND-QUICKSTART.md'
    blocks = re.findall(r'```cmotive\n(.*?)\n```', doc.read_text(), flags=re.S)
    require(len(blocks) == len(NAMES), 'quickstart must contain exactly five complete CMotive code blocks')
    source_hashes = {}
    for name, block in zip(NAMES, blocks):
        path = PACKET / 'sources' / (name + '.CMOT')
        source = path.read_text()
        require(source == block + '\n', f'{name}: retained source differs from the documentation block')
        require(source.startswith('#####CMotive\n') and source.endswith('\n#####CMotive-End\n'),
                f'{name}: exact source markers are missing')
        require(not re.search(r'^\s*(?:Plugin\b|#\s*include\b)', source, flags=re.M),
                f'{name}: source-header import found')
        source_hashes[path.name] = sha256(path)
    evidence.report['source_sha256'] = source_hashes
    evidence.report['document_sha256'] = sha256(doc)
    evidence.report['harness_sha256'] = sha256(__file__)
    evidence.check('isolation', 'All five marked source files exactly match the header-free documentation blocks')


def stage_runtime(evidence, stage):
    paths = list(BASE_RUNTIME)
    private = evidence.root / '3rd_party/install/lib'
    paths.extend(str(path.relative_to(evidence.root)) for path in sorted(private.rglob('*'))
                 if path.is_file() and re.fullmatch(r'lib[^/]+\.so(?:\..*)?', path.name))
    require(len(paths) > len(BASE_RUNTIME), 'private shared libraries are missing')
    manifest = []
    for relative in paths:
        source, target = evidence.root / relative, stage / relative
        before = sha256(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        require(before == sha256(source) == sha256(target), f'runtime input changed during staging: {relative}')
        manifest.append({'path': relative, 'sha256': before, 'bytes': target.stat().st_size})
    write_json(evidence.output / 'runtime-manifest.json', manifest)
    evidence.report['runtime_manifest_sha256'] = sha256(evidence.output / 'runtime-manifest.json')
    evidence.report['runtime_file_count'] = len(manifest)
    evidence.report['binary_sha256'] = {name: sha256(stage / 'bin' / name) for name in ('CMotive', 'CMotiveBCC')}
    evidence.report['stdlib_sha256'] = {path.name: sha256(path) for path in sorted((stage / 'stdlib').glob('*.exz'))}
    require(not (stage / 'stdlib/include').exists() and not (stage / '3rd_party/install/include').exists(),
            'staged runtime unexpectedly contains an include directory')
    require(not any(path.suffix.lower() in ('.h', '.hpp', '.hmot', '.hmtv') for path in stage.rglob('*')),
            'staged runtime unexpectedly contains a source header')
    evidence.check('isolation', 'Relocated runtime contains commands, command/library EXZs and DSOs with no language/native headers')
    resolved = {}
    for name in ('CMotive', 'CMotiveBCC'):
        stdout, _ = evidence.command('loader-' + name, ['ldd', stage / 'bin' / name], stage)
        require('not found' not in stdout and str(evidence.root) not in stdout,
                name + ': unresolved or original-checkout loader dependency')
        libraries = {}
        for library, target in re.findall(r'^\s*(\S+)\s+=>\s+(\S+)', stdout, flags=re.M):
            if any(library.startswith(prefix) for prefix in EXPECTED_PRIVATE):
                require(Path(target).resolve().is_relative_to(stage),
                        name + ': private dependency resolved outside the staged runtime: ' + target)
                libraries[library] = str(Path(target).relative_to(stage))
        for prefix in EXPECTED_PRIVATE:
            require(any(library.startswith(prefix) for library in libraries),
                    name + ': expected private dependency was not resolved: ' + prefix)
        resolved[name] = libraries
    evidence.report['resolved_private_libraries'] = resolved
    evidence.check('isolation', 'Both commands resolve all expected private providers inside the header-free relocated runtime')


def compile_examples(evidence, stage, application):
    application.mkdir()
    archives = evidence.output / 'archives'
    archives.mkdir(exist_ok=True)
    for name in NAMES:
        source = application / (name + '.CMOT')
        shutil.copy2(PACKET / 'sources' / source.name, source)
        target = application / (name + '.exz')
        command = [stage / 'bin/CMotiveBCC', source, '--link', stage / 'stdlib/Sys.exz']
        if name in EXTRA_LIBRARY:
            command.extend(['--link', stage / 'stdlib/CMotiveAndObjective.exz'])
        command.extend(['-o', target])
        evidence.command('compile-' + name, command, stage, timeout=180)
        evidence.report['compiled_examples'] += 1
        evidence.command('verify-' + name, [stage / 'bin/CMotive', '--verify', target], stage)
        evidence.report['verified_archives'] += 1
        evidence.check('archive', name + ' executable EXZ verification')
        shutil.copy2(target, archives / target.name)
    evidence.report['archive_sha256'] = {path.name: sha256(path) for path in sorted(archives.glob('*.exz'))}


def run_scenarios(evidence, stage, application, work):
    body = b'{"message":"CMotive"}\n'
    binary = bytes(range(256)) * 20 + b'\x00\xff'
    fixture_errors = queue.SimpleQueue()

    def run(name, label, arguments=(), expected=0):
        return evidence.command(label, [stage / 'bin/CMotive', application / (name + '.exz'),
                                       '--', *arguments], stage, expected=expected)

    class FixtureServer(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            fixture_errors.put(traceback.format_exc())

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            require(self.headers.get('Accept') == 'application/json', 'fixture received wrong Accept header')
            payload = {'/ok': body, '/binary': binary, '/empty': b'', '/missing': b'missing',
                       '/large': b'x' * 65537, '/redirect': b''}[self.path]
            self.send_response(404 if self.path == '/missing' else 302 if self.path == '/redirect' else 200)
            self.send_header('Content-Length', str(len(payload)))
            if self.path == '/redirect':
                self.send_header('Location', '/ok')
            self.end_headers()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(payload)

    @contextlib.contextmanager
    def server(context=None):
        instance = FixtureServer(('127.0.0.1', 0), Handler)
        if context is not None:
            instance.socket = context.wrap_socket(instance.socket, server_side=True)
        thread = threading.Thread(target=instance.serve_forever,
                                  kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        try:
            yield ('https' if context is not None else 'http') + '://127.0.0.1:' + str(instance.server_port)
        finally:
            instance.shutdown()
            instance.server_close()
            thread.join(3)
            require(not thread.is_alive(), 'loopback HTTP server did not terminate')
            if not fixture_errors.empty():
                raise AssertionError(fixture_errors.get())

    with server() as base:
        for endpoint, payload in (('/ok', body), ('/binary', binary), ('/empty', b'')):
            destination = work / ('http-' + endpoint[1:] + '.bin')
            output, _ = run('http-fetch', 'http-' + endpoint[1:], [base + endpoint, destination])
            require(output == str(len(payload)) + '\n' and destination.read_bytes() == payload,
                    'HTTP binary-safe output mismatch for ' + endpoint)
            evidence.check('scenario', 'HTTP ' + endpoint + ' binary-safe file output')
        for endpoint, code in (('/missing', 3), ('/redirect', 3), ('/large', 2)):
            destination = work / ('http-' + endpoint[1:] + '.bin')
            run('http-fetch', 'http-' + endpoint[1:] + '-rejected', [base + endpoint, destination], code)
            require(not destination.exists(), 'rejected HTTP response created an output file')
            evidence.check('scenario', 'HTTP ' + endpoint + ' rejected without output file')

    context, ca = fixture_tls(work / 'ephemeral-local-tls')
    with server(context) as base:
        destination = work / 'https.json'
        output, _ = run('http-fetch', 'https-explicit-ca', [base + '/ok', destination, ca])
        require(output == str(len(body)) + '\n' and destination.read_bytes() == body,
                'trusted HTTPS response mismatch')
        evidence.check('scenario', 'HTTPS explicit CA verification')
        destination = work / 'untrusted.json'
        run('http-fetch', 'https-untrusted-rejected', [base + '/ok', destination], 2)
        require(not destination.exists(), 'untrusted HTTPS response created an output file')
        evidence.check('scenario', 'HTTPS untrusted certificate rejected')

    database = work / 'notes.sqlite'
    output, _ = run('sqlite-notes', 'sqlite-first-insert', [database, 'first note'])
    require(output == '1\nfirst note\n', 'first prepared insert output mismatch')
    output, _ = run('sqlite-notes', 'sqlite-quoted-value', [database, "O'Reilly"])
    require(output == "1\nfirst note\n2\nO'Reilly\n", 'quoted bound value was not preserved')
    run('sqlite-notes', 'sqlite-constraint-rollback', [database, 'first note'], 5)
    with contextlib.closing(sqlite3.connect(database)) as independent:
        rows = independent.execute('SELECT id,title FROM notes ORDER BY id').fetchall()
    require(rows == [(1, 'first note'), (2, "O'Reilly")], 'independent SQLite oracle found wrong committed rows')
    evidence.report['python_sqlite_version'] = sqlite3.sqlite_version
    evidence.report['sqlite_oracle_rows'] = rows
    evidence.check('scenario', 'SQLite insert/read with positional text binding')
    evidence.check('scenario', 'SQLite quote preserved as data')
    evidence.check('scenario', 'SQLite duplicate constraint rolled back')

    output, _ = run('form-json', 'form-json-output')
    lines = output.splitlines()
    require(len(lines) == 6 and lines[:4] == [
        'name=Ada+%26+%22Bob%22&tag=web&tag=sqlite', 'web', 'sqlite',
        'Ada &amp; &quot;Bob&quot;',
    ], 'form duplicate order or HTML attribute output mismatch')
    require(json.loads(lines[4]) == 'Ada & "Bob"' and lines[5] == '6',
            'JSON string or document token count mismatch')
    evidence.check('scenario', 'Form duplicate order and component encoding')
    evidence.check('scenario', 'HTML attribute escaping')
    evidence.check('scenario', 'JSON string encoding and full-document token count')

    output, _ = run('crypto-tokens', 'crypto-output')
    lines = output.splitlines()
    require(len(lines) == 3 and re.fullmatch(r'[A-Za-z0-9_-]{43}', lines[0]),
            'token is not unpadded 43-character Base64URL')
    require(len(base64.urlsafe_b64decode(lines[0] + '=')) == 32, 'decoded token length mismatch')
    require(lines[1] == hashlib.sha256(b'abc').hexdigest(), 'SHA-256 known answer mismatch')
    require(re.fullmatch(r'[0-9a-f]{64}', lines[2]) is not None, 'HMAC output shape mismatch')
    evidence.check('scenario', '32-byte provider token encoded as unpadded Base64URL and decoded back')
    evidence.check('scenario', 'SHA-256 known answer')
    evidence.check('scenario', 'HMAC recomputation and constant-time equality in the CMotive program')

    compressed = work / 'payload.gz'
    output, _ = run('gzip-roundtrip', 'gzip-output', [compressed])
    lines = output.splitlines()
    require(len(lines) == 2 and int(lines[0]) == compressed.stat().st_size and int(lines[1]) == 8,
            'gzip compressed/decoded length mismatch')
    require(gzip.decompress(compressed.read_bytes()) == b'Hello\0\xff\n',
            'independent gzip decode differs from original binary payload')
    evidence.check('scenario', 'Gzip binary round-trip and independent Python decode')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=PACKET.parents[1],
                        help='prepared source checkout with current runtime commands and EXZ libraries')
    parser.add_argument('--output', type=Path, default=PACKET,
                        help='retained command/log/receipt output directory')
    args = parser.parse_args()
    root, output = args.root.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    evidence = Evidence(output, root)
    try:
        validate_sources(evidence)
        with tempfile.TemporaryDirectory(prefix='cmotive-header-free-quickstart-') as temporary:
            work = Path(temporary)
            require(not work.is_relative_to(root), 'verification workspace must be outside the source tree')
            stage, application = work / 'runtime', work / 'application'
            evidence.report['temporary_runtime'] = str(stage)
            stage_runtime(evidence, stage)
            compile_examples(evidence, stage, application)
            run_scenarios(evidence, stage, application, work)
        require(evidence.report['compiled_examples'] == 5 and evidence.report['verified_archives'] == 5,
                'missing compiled or verified example')
        require(sum(c['category'] == 'scenario' for c in evidence.checks) == 18,
                'missing example scenario checks')
        require(sum(c['category'] == 'isolation' for c in evidence.checks) == 3,
                'missing source/staging/loader isolation checks')
        evidence.finish('PASS')
    except Exception as exc:
        evidence.report['failure'] = {'type': type(exc).__name__, 'message': str(exc)}
        (output / 'failure.log').write_text(traceback.format_exc())
        evidence.finish('FAIL')
        print(traceback.format_exc(), file=sys.stderr)
        return 1
    print(json.dumps({key: evidence.report[key] for key in (
        'status', 'scope', 'compiled_examples', 'verified_archives', 'scenario_checks',
        'isolation_checks', 'total_checks', 'commands',
    )}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
