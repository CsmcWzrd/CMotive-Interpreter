#!/usr/bin/env python3
"""One authorized, bounded, loopback-only future-design proof. No retries."""
import sys
sys.dont_write_bytecode = True
import contextlib
import datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import queue
import shlex
import shutil
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1] / 'cmotive-interpreter'
SDK = ROOT / '3rd_party/install'
CURL_SOURCE = ROOT.parent / 'network-dependency-work/sources/curl-8.24.0'
sys.path.insert(0, str(ROOT / '3rd_party/test-tools'))
BODY = b'proof-body\r\n'
CASES = [
    {'name': 'stable-dual', 'code': 0, 'stages': ['CAPABILITY', 'ENABLE', 'FETCH'], 'connections': 1},
    {'name': 'rev2-only', 'code': 0, 'stages': ['CAPABILITY', 'FETCH'], 'connections': 1},
    {'name': 'missing-enabled-confirmation', 'code': 41, 'stages': ['CAPABILITY', 'ENABLE'], 'connections': 1},
    {'name': 'reconnect-after-capability', 'code': 42, 'stages': ['CAPABILITY', 'ENABLE'], 'connections': 2, 'barrier': 'CAPABILITY'},
    {'name': 'reconnect-after-enable', 'code': 42, 'stages': ['CAPABILITY', 'ENABLE', 'FETCH'], 'connections': 2, 'barrier': 'ENABLE'},
    {'name': 'verified-starttls-auth-order', 'code': 0, 'stages': ['CAPABILITY', 'ENABLE', 'FETCH'], 'connections': 1, 'tls': True},
]

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')

def identities():
    paths = [
        ROOT/'src/host_transfer.c', ROOT/'src/transfer_intrinsics.def',
        ROOT/'stdlib/include/Sys/Network.HMOT', ROOT/'tests/network_fixtures.py',
        ROOT/'tests/test_network_transfer.py', ROOT/'3rd_party/lock.json',
        ROOT/'bin/CMotive', ROOT/'bin/CMotiveBCC', ROOT/'stdlib/Sys.exz',
        ROOT/'lib/libparrot.so.8.2.0',
    ]
    paths += [CURL_SOURCE/'lib'/name for name in ['imap.c', 'multi.c', 'api.c', 'easy.c', 'getinfo.c', 'pingpong.c']]
    paths += sorted((SDK/'lib').glob('libcurl.so*'))
    return {str(path): sha(path) for path in paths}

def certificates(directory):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'CMotive isolated IMAP design proof CA')])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now-datetime.timedelta(days=1)).not_valid_after(now+datetime.timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
          .sign(ca_key, hashes.SHA256()))
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    leaf = (x509.CertificateBuilder().subject_name(leaf_name).issuer_name(ca_name)
            .public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-datetime.timedelta(days=1)).not_valid_after(now+datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .sign(ca_key, hashes.SHA256()))
    ca_path, leaf_path, key_path = [Path(directory)/name for name in ['ca.pem', 'server.pem', 'server-key.pem']]
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    leaf_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    key_path.chmod(0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(leaf_path, key_path)
    # Retain only public, locally generated test certificates. The harness regenerates keys.
    shutil.copyfile(ca_path, HERE/'local-test-ca.pem')
    shutil.copyfile(leaf_path, HERE/'local-test-server.pem')
    return ca_path, context

class Fixture:
    def __init__(self, case, tls_context):
        self.case, self.context = case, tls_context
        self.events, self.errors = [], []
        self.lock = threading.Lock()
        self.closed_ids = set()
        self.connection = None
        self.connection_id = None
        self.stopping = False
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(2)
        self.listener.settimeout(7)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.run, daemon=True)

    def event(self, **row):
        with self.lock:
            self.events.append(row)

    def send(self, conn, cid, value):
        self.event(event='server-bytes', connection=cid, hex=value.hex())
        conn.sendall(value)

    def line(self, conn, cid):
        data = bytearray()
        while len(data) <= 4096:
            try:
                part = conn.recv(1)
            except OSError:
                if cid in self.closed_ids or self.stopping:
                    return b''
                raise
            if not part:
                if data:
                    raise AssertionError('partial command at EOF')
                return b''
            data += part
            if data.endswith(b'\r\n'):
                return bytes(data)
        raise AssertionError('fixture command bound')

    def run(self):
        try:
            for cid in range(1, self.case['connections']+1):
                conn, address = self.listener.accept()
                if address[0] != '127.0.0.1':
                    raise AssertionError('non-loopback peer')
                conn.settimeout(6)
                with self.lock:
                    self.connection, self.connection_id = conn, cid
                self.event(event='accepted', connection=cid)
                try:
                    self.conversation(conn, cid)
                finally:
                    with contextlib.suppress(OSError):
                        conn.close()
        except Exception:
            if not self.stopping:
                self.errors.append(traceback.format_exc())

    def conversation(self, conn, cid):
        auth = selected = enabled = secure = False
        self.send(conn, cid, b'* OK isolated IMAP design fixture\r\n')
        try:
            while True:
                line = self.line(conn, cid)
                if not line:
                    self.event(event='client-eof', connection=cid)
                    return
                fields = shlex.split(line.decode('ascii').rstrip('\r\n'))
                tag, command = fields[0], fields[1].upper()
                args = fields[2:]
                self.event(event='command', connection=cid, tag=tag, command=command,
                           args=args, tls=secure, authenticated=auth, selected=selected,
                           enabled=enabled, wire_hex=line.hex())
                encoded_tag = tag.encode('ascii')
                if command == 'CAPABILITY':
                    assert not args
                    caps = b'IMAP4rev2' if self.case['name'] == 'rev2-only' else b'IMAP4rev1 IMAP4rev2'
                    if self.case.get('tls') and not secure:
                        caps += b' STARTTLS LOGINDISABLED'
                    self.send(conn, cid, b'* CAPABILITY '+caps+b'\r\n'+encoded_tag+b' OK capabilities\r\n')
                elif command == 'STARTTLS':
                    assert self.case.get('tls') and not secure and not auth and not args
                    self.send(conn, cid, encoded_tag+b' OK begin TLS\r\n')
                    conn = self.context.wrap_socket(conn, server_side=True, suppress_ragged_eofs=False)
                    conn.settimeout(6)
                    with self.lock:
                        self.connection = conn
                    secure = True
                    self.event(event='tls-established', connection=cid, protocol=conn.version(), cipher=conn.cipher()[0])
                elif command == 'LOGIN':
                    assert not auth and args == ['fixture', 'test-password']
                    assert not self.case.get('tls') or secure
                    auth = True
                    self.send(conn, cid, encoded_tag+b' OK authenticated\r\n')
                elif command == 'ENABLE':
                    assert auth and not selected and args == ['IMAP4rev2']
                    assert self.case['name'] != 'rev2-only'
                    enabled = self.case['name'] != 'missing-enabled-confirmation'
                    confirmation = b'* ENABLED IMAP4rev2\r\n' if enabled else b'* ENABLED\r\n'
                    self.send(conn, cid, confirmation+encoded_tag+b' OK enable complete\r\n')
                elif command == 'SELECT':
                    assert auth and args == ['INBOX']
                    assert enabled or self.case['name'] == 'rev2-only'
                    selected = True
                    self.send(conn, cid, b'* FLAGS (\\Seen)\r\n* OK [PERMANENTFLAGS (\\Seen)] permanent\r\n'
                              b'* 1 EXISTS\r\n* OK [UIDVALIDITY 42] valid\r\n* OK [UIDNEXT 8] next\r\n'
                              b'* LIST () "/" INBOX\r\n'+encoded_tag+b' OK [READ-WRITE] selected\r\n')
                elif command == 'UID':
                    assert auth and selected and args == ['FETCH', '7', 'BODY[]']
                    self.send(conn, cid, b'* 1 FETCH (UID 7 BODY[] {'+str(len(BODY)).encode()+b'}\r\n'
                              +BODY+b')\r\n'+encoded_tag+b' OK fetched\r\n')
                elif command == 'LOGOUT':
                    assert not args
                    self.send(conn, cid, b'* BYE bye\r\n'+encoded_tag+b' OK logout\r\n')
                    return
                else:
                    raise AssertionError('unexpected command: '+command)
        finally:
            with contextlib.suppress(OSError):
                conn.close()

    def force_close(self, phase):
        with self.lock:
            cid, conn = self.connection_id, self.connection
            if cid != 1 or conn is None:
                raise AssertionError('forced close has wrong connection')
            self.closed_ids.add(cid)
        self.event(event='forced-close-at-barrier', connection=cid, phase=phase)
        with contextlib.suppress(OSError):
            conn.shutdown(socket.SHUT_RDWR)
        conn.close()

    def finish(self):
        self.thread.join(0.5)
        self.stopping = True
        with contextlib.suppress(OSError):
            self.listener.shutdown(socket.SHUT_RDWR)
        self.listener.close()
        if self.thread.is_alive() and self.connection is not None:
            with contextlib.suppress(OSError):
                self.connection.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                self.connection.close()
        self.thread.join(0.5)
        if self.thread.is_alive():
            self.errors.append('fixture thread did not terminate')

def collect_lines(stream, output):
    try:
        for line in iter(stream.readline, b''):
            output.put(line)
    finally:
        output.put(None)

def check_case(case, records, fixture, code):
    assert code == case['code'], ('exit', code, case['code'])
    assert not fixture.errors, fixture.errors
    stages = [r for r in records if r['event'] == 'stage']
    assert [r['phase'] for r in stages] == case['stages'], stages
    assert all(r['curl_code'] == 0 for r in stages[:-1])
    assert stages[-1]['curl_code'] == (42 if case['code'] == 42 else 0)
    callbacks = [r for r in records if r['event'] == 'callback']
    assert [r['phase'] for r in callbacks] == case['stages'], callbacks
    assert all(r['getinfo'] == 0 and r['conn_id'] >= 0 for r in callbacks)
    first = callbacks[0]['conn_id']
    if case['code'] == 42:
        assert all(r['conn_id'] == first and r['decision'] == 0 for r in callbacks[:-1])
        assert callbacks[-1]['conn_id'] != first and callbacks[-1]['decision'] == 1
    else:
        assert all(r['conn_id'] == first and r['decision'] == 0 for r in callbacks)
    results = [r for r in records if r['event'] == 'result']
    assert len(results) == 1 and results[0]['exit_code'] == code
    assert 0 <= results[0]['total_ms'] < 10000
    commands = [e for e in fixture.events if e['event'] == 'command']
    accepted = [e for e in fixture.events if e['event'] == 'accepted']
    assert len(accepted) == case['connections']
    postauth_caps = [e for e in commands if e['command'] == 'CAPABILITY' and e['authenticated']]
    assert len(postauth_caps) == 1 and postauth_caps[0]['connection'] == 1
    selection = [e for e in commands if e['command'] == 'SELECT']
    fetch = [e for e in commands if e['command'] == 'UID']
    enable = [e for e in commands if e['command'] == 'ENABLE']
    if code == 0:
        assert len(selection) == len(fetch) == 1
        assert selection[0]['connection'] == fetch[0]['connection'] == 1
        assert bytes.fromhex(stages[-1]['body_hex']) == BODY
        if case['name'] == 'rev2-only':
            assert not enable
        else:
            assert len(enable) == 1 and commands.index(postauth_caps[0]) < commands.index(enable[0]) < commands.index(selection[0]) < commands.index(fetch[0])
    else:
        assert not selection and not fetch
        if code == 41:
            assert results[0]['reason'] == 'missing-enabled-confirmation' and len(enable) == 1
        elif case.get('barrier') == 'CAPABILITY':
            assert not enable
        else:
            assert len(enable) == 1 and enable[0]['connection'] == 1
        assert not [e for e in commands if e['connection'] == 2 and e['command'] in {'ENABLE', 'SELECT', 'UID'}]
    if case.get('tls'):
        tls_events = [e for e in fixture.events if e['event'] == 'tls-established']
        assert len(tls_events) == 1
        assert all(e['tls'] for e in commands if e['command'] in {'LOGIN', 'ENABLE', 'SELECT', 'UID'} or e['authenticated'])
        assert results[0]['ssl_verify_result'] == 0
    provider = [r for r in records if r['event'] == 'provider']
    assert len(provider) == 1 and Path(provider[0]['path']).resolve().is_relative_to((SDK/'lib').resolve())
    return {'callback_ids': [r['conn_id'] for r in callbacks], 'callback_decisions': [r['decision'] for r in callbacks],
            'stage_codes': [r['curl_code'] for r in stages], 'native_result': results[0],
            'command_order': [{'connection': r['connection'], 'command': r['command'], 'tls': r['tls'], 'authenticated': r['authenticated']} for r in commands]}

def run_case(case, ca, context, environment):
    start = time.monotonic()
    fixture = Fixture(case, context)
    fixture.thread.start()
    command = [str(HERE/'probe'), f'imap://127.0.0.1:{fixture.port}/',
               '1' if case.get('tls') else '0', str(ca) if case.get('tls') else '-', case.get('barrier', '-')]
    row = {'name': case['name'], 'expected': case, 'argv': command, 'environment': environment,
           'classification': 'future-design-native-public-API-proof', 'status': 'RUNNING'}
    save(HERE/(case['name']+'.json'), row)
    process = None
    records, raw = [], bytearray()
    error = None
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
        output = queue.Queue()
        reader = threading.Thread(target=collect_lines, args=(process.stdout, output), daemon=True)
        reader.start()
        deadline = start + 7
        while True:
            left = deadline-time.monotonic()
            if left <= 0:
                raise TimeoutError('case subprocess seven-second deadline')
            line = output.get(timeout=left)
            if line is None:
                break
            raw.extend(line)
            if len(raw) > 1024*1024:
                raise AssertionError('native output bound')
            record = json.loads(line)
            records.append(record)
            if record['event'] == 'barrier':
                assert record['phase'] == case.get('barrier')
                fixture.force_close(record['phase'])
                process.stdin.write(b'G')
                process.stdin.flush()
        code = process.wait(timeout=max(0.001, deadline-time.monotonic()))
        stderr = process.stderr.read()
        assert not stderr, stderr
        reader.join(0.5)
        fixture.finish()
        row['actual'] = check_case(case, records, fixture, code)
        row['status'] = 'PASS'
        row['exit_code'] = code
    except BaseException:
        error = traceback.format_exc()
        row['status'] = 'UNEXPECTED'
        row['error'] = error
        if process and process.poll() is None:
            process.kill()
            process.wait(timeout=1)
        stderr = process.stderr.read() if process and process.stderr else b''
        fixture.finish()
    finally:
        (HERE/(case['name']+'.stdout.log')).write_bytes(raw)
        (HERE/(case['name']+'.stderr.log')).write_bytes(stderr)
        row['elapsed_seconds'] = time.monotonic()-start
        row['records'] = records
        row['wire_events'] = fixture.events
        row['fixture_errors'] = fixture.errors
        save(HERE/(case['name']+'.json'), row)
    return row, error

def main():
    began = time.monotonic()
    signal.signal(signal.SIGALRM, lambda *args: (_ for _ in ()).throw(TimeoutError('overall 120-second proof deadline')))
    signal.alarm(120)
    before = identities()
    compiler = Path(shutil.which('cc')).resolve()
    environment = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'LD_LIBRARY_PATH': str(SDK/'lib')}
    command = [str(compiler), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
               '-I'+str(SDK/'include'), str(HERE/'probe.c'), '-L'+str(SDK/'lib'),
               '-Wl,-rpath,'+str(SDK/'lib'), '-lcurl', '-ldl', '-o', str(HERE/'probe')]
    receipt = {'schema': 1, 'classification': 'isolated-future-design-proof-not-canonical-qualification',
               'case_limit': 6, 'per_case_subprocess_limit_seconds': 7, 'logical_C_deadline_ms': 5000,
               'case_total_limit_seconds': 10,
               'whole_proof_limit_seconds': 120, 'loopback_only': True, 'automatic_test_repeats': 0,
               'build_argv': command, 'build_environment': environment, 'compiler_sha256': sha(compiler),
               'source_sha256': sha(HERE/'probe.c'), 'harness_sha256': sha(Path(__file__)),
               'identities_before': before, 'cases': [], 'status': 'RUNNING'}
    save(HERE/'result.json', receipt)
    try:
        compiled = subprocess.run(command, capture_output=True, env=environment, timeout=30)
        (HERE/'compile.stdout.log').write_bytes(compiled.stdout)
        (HERE/'compile.stderr.log').write_bytes(compiled.stderr)
        receipt['compile_exit_code'] = compiled.returncode
        if compiled.returncode:
            raise AssertionError('compile failed; stop without corrections or reruns')
        receipt['probe_sha256'] = sha(HERE/'probe')
        with tempfile.TemporaryDirectory(prefix='cmotive-imap-design-fixture-', dir=HERE) as temporary:
            ca, context = certificates(temporary)
            for case in CASES:
                row, error = run_case(case, ca, context, environment)
                receipt['cases'].append({'name': case['name'], 'status': row['status'], 'receipt': case['name']+'.json'})
                print(case['name']+': '+row['status'], flush=True)
                save(HERE/'result.json', receipt)
                if error:
                    raise AssertionError('first unexpected case result; no later cases executed')
        receipt['status'] = 'PASS'
    except BaseException:
        receipt['status'] = 'UNEXPECTED_STOPPED'
        receipt['error'] = traceback.format_exc()
    finally:
        receipt['identities_after'] = identities()
        receipt['inspected_inputs_unchanged'] = before == receipt['identities_after']
        if not receipt['inspected_inputs_unchanged']:
            receipt['status'] = 'UNEXPECTED_STOPPED'
        receipt['elapsed_seconds'] = time.monotonic()-began
        libraries = {}
        for case in receipt['cases']:
            value = json.loads((HERE/case['receipt']).read_text())
            for row in value.get('records', []):
                if row['event'] == 'loaded_object' and Path(row['path']).is_file():
                    path = Path(row['path']).resolve()
                    libraries[str(path)] = sha(path)
        receipt['observed_loaded_file_sha256'] = libraries
        save(HERE/'result.json', receipt)
        signal.alarm(0)
    print(json.dumps({'status': receipt['status'], 'cases': len(receipt['cases']),
                      'elapsed_seconds': receipt['elapsed_seconds'],
                      'inputs_unchanged': receipt['inspected_inputs_unchanged']}), flush=True)
    return 0 if receipt['status'] == 'PASS' else 1

if __name__ == '__main__':
    raise SystemExit(main())
