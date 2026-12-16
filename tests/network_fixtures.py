"""Bounded loopback-only fixtures. Never used as a production server."""
import asyncio
import contextlib
import datetime
import ipaddress
from pathlib import Path
import queue
import socket
import ssl
import threading
import time


def certificates(directory):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    directory = Path(directory)
    now = datetime.datetime.now(datetime.timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'CMotive loopback fixture')])
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(days=1))
          .not_valid_after(now+datetime.timedelta(days=2))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                         key_encipherment=False, data_encipherment=False, key_agreement=False,
                         key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
          .sign(key, hashes.SHA256()))
    ca_path = directory/'ca.pem'
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    results = {'ca':ca_path}
    for label, hostname, expired in [('server','localhost',False),('wrong','elsewhere.invalid',False),('expired','localhost',True)]:
        server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        names = [x509.DNSName(hostname)]
        if label != 'wrong':
            names.append(x509.IPAddress(ipaddress.ip_address('127.0.0.1')))
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,hostname)]))
                .issuer_name(name).public_key(server_key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-datetime.timedelta(days=3))
                .not_valid_after(now-datetime.timedelta(days=1) if expired else now+datetime.timedelta(days=1))
                .add_extension(x509.SubjectAlternativeName(names), critical=False)
                .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
                .sign(key, hashes.SHA256()))
        cert_path, key_path = directory/(label+'.pem'), directory/(label+'-key.pem')
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(server_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        key_path.chmod(0o600)
        results[label]=(cert_path,key_path)
    return results


def tls_context(certificates, label='server', alpn=None):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(*map(str, certificates[label]))
    if alpn:
        ctx.set_alpn_protocols(alpn)
    return ctx


class Peer:
    """One TCP conversation, with errors propagated after a bounded join."""
    def __init__(self, handler, *, tls=None, tolerate_tls_failure=False):
        self.handler,self.tls,self.tolerate_tls_failure=handler,tls,tolerate_tls_failure
        self.socket=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        self.socket.bind(('127.0.0.1',0)); self.socket.listen(4); self.socket.settimeout(.2)
        self.port=self.socket.getsockname()[1]
        self.errors=queue.Queue();self.transcript=[];self.connection=None;self.stop=threading.Event()
        self.thread=threading.Thread(target=self._run,daemon=True)
    def _run(self):
        try:
            deadline=time.monotonic()+120
            while not self.stop.is_set():
                try:conn,_=self.socket.accept();break
                except socket.timeout:
                    if time.monotonic()>=deadline:raise AssertionError('fixture accept deadline')
            else:return
            self.connection=conn;conn.settimeout(8)
            with conn:
                if self.tls:
                    try:conn=self.tls.wrap_socket(conn,server_side=True);self.connection=conn
                    except ssl.SSLError:
                        if self.tolerate_tls_failure:return
                        raise
                try:
                    with conn:self.handler(conn,self)
                except (ssl.SSLError, BrokenPipeError, ConnectionResetError):
                    # A verified client can reject identity after the server's
                    # handshake completes and before sending any application data.
                    if not (self.tls and self.tolerate_tls_failure):raise
        except Exception as exc:
            self.errors.put(exc)
    def __enter__(self):self.thread.start();return self
    def __exit__(self,typ,value,tb):
        if typ is None:self.thread.join(10)
        self.stop.set()
        if self.thread.is_alive() and self.connection:
            with contextlib.suppress(OSError):self.connection.shutdown(socket.SHUT_RDWR)
        self.socket.close();self.thread.join(2)
        if self.connection:self.connection.close()
        if typ is None:
            if self.thread.is_alive():raise AssertionError('fixture did not terminate')
            if not self.errors.empty():raise self.errors.get()


def line_reader(conn, transcript):
    data=bytearray()
    while True:
        b=conn.recv(1)
        if not b:
            return bytes(data)
        data+=b
        if len(data)>65536:raise AssertionError('fixture command limit')
        if data.endswith(b'\n'):
            transcript.append(bytes(data));return bytes(data)


def http_handler(body=b'network-ok',status=200,headers=(),delay=0):
    def serve(conn,peer):
        head=bytearray()
        while not head.endswith(b'\r\n\r\n'):
            chunk=conn.recv(1)
            if not chunk:return
            head+=chunk
            if len(head)>65536:raise AssertionError('request header bound')
        peer.transcript.append(bytes(head))
        length=0
        for line in head.split(b'\r\n'):
            if line.lower().startswith(b'content-length:'):length=int(line.split(b':',1)[1])
        if b"\r\nexpect: 100-continue\r\n" in head.lower():conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
        upload=bytearray()
        while len(upload)<length:
            chunk=conn.recv(length-len(upload))
            if not chunk:raise AssertionError('request body truncated')
            upload+=chunk
        peer.upload=bytes(upload)
        time.sleep(delay)
        payload=body(peer) if callable(body) else body
        response=f'HTTP/1.1 {status} Fixture\r\nContent-Length: {len(payload)}\r\nConnection: close\r\n'.encode()
        for name,value in headers:response+=name.encode()+b': '+value.encode()+b'\r\n'
        response+=b'\r\n'
        if not head.startswith(b'HEAD '):response+=payload
        with contextlib.suppress(BrokenPipeError,ConnectionResetError):conn.sendall(response)
    return serve


def smtp_handler(*,starttls=None,reject_starttls=False,reject_recipient=False):
    def serve(conn,peer):
        conn.sendall(b'220 localhost fixture\r\n')
        while True:
            command=line_reader(conn,peer.transcript)
            if not command:return
            upper=command.upper()
            if upper.startswith(b'EHLO'):
                if starttls:conn.sendall(b'250-localhost\r\n250-STARTTLS\r\n250 SIZE 1048576\r\n')
                else:conn.sendall(b'250-localhost\r\n250 SIZE 1048576\r\n')
            elif upper.startswith(b'STARTTLS'):
                if reject_starttls:conn.sendall(b'454 TLS unavailable\r\n');continue
                conn.sendall(b'220 Ready for TLS\r\n');conn=starttls.wrap_socket(conn,server_side=True);peer.connection=conn
            elif upper.startswith(b'MAIL FROM:'):conn.sendall(b'250 Sender OK\r\n')
            elif upper.startswith(b'RCPT TO:'):conn.sendall(b'550 Rejected\r\n' if reject_recipient else b'250 Recipient OK\r\n')
            elif upper.startswith(b'DATA'):
                conn.sendall(b'354 End with dot\r\n');message=[]
                while True:
                    part=line_reader(conn,peer.transcript)
                    if part==b'.\r\n':break
                    if not part:raise AssertionError('SMTP DATA ended without terminator')
                    message.append(part[1:] if part.startswith(b'..') else part)
                peer.message=b''.join(message);conn.sendall(b'250 Queued locally\r\n')
            elif upper.startswith(b'QUIT'):conn.sendall(b'221 Bye\r\n');return
            else:raise AssertionError('unexpected SMTP command: '+repr(command))
    return serve


def pop3_handler(*,starttls=None,message=b'Subject: fixture\r\n\r\nlocal body\r\n',bad_auth=False):
    def serve(conn,peer):
        conn.sendall(b'+OK fixture ready\r\n')
        while True:
            command=line_reader(conn,peer.transcript)
            if not command:return
            upper=command.upper()
            if upper.startswith(b'CAPA'):
                conn.sendall(b'+OK capabilities\r\nUSER\r\n'+(b'STLS\r\n' if starttls else b'')+b'.\r\n')
            elif upper.startswith(b'STLS'):
                conn.sendall(b'+OK begin TLS\r\n');conn=starttls.wrap_socket(conn,server_side=True);peer.connection=conn
            elif upper.startswith(b'USER'):conn.sendall(b'+OK user\r\n')
            elif upper.startswith(b'PASS'):conn.sendall(b'-ERR bad password\r\n' if bad_auth else b'+OK authenticated\r\n')
            elif upper.startswith(b'LIST'):conn.sendall(b'+OK listing\r\n1 '+str(len(message)).encode()+b'\r\n.\r\n')
            elif upper.startswith(b'RETR'):conn.sendall(b'+OK message\r\n'+message+b'.\r\n')
            elif upper.startswith(b'NOOP'):conn.sendall(b'+OK alive\r\n')
            elif upper.startswith(b'QUIT'):conn.sendall(b'+OK bye\r\n');return
            else:raise AssertionError('unexpected POP3 command: '+repr(command))
    return serve


def imap_handler(*,starttls=None,message=b'Subject: fixture\r\n\r\nlocal body\r\n',rev2=False):
    def serve(conn,peer):
        version=b'IMAP4rev2' if rev2 else b'IMAP4rev1'
        conn.sendall(b'* OK local IMAP fixture\r\n')
        while True:
            command=line_reader(conn,peer.transcript)
            if not command:return
            tag,rest=command.rstrip(b'\r\n').split(b' ',1);upper=rest.upper()
            if upper.startswith(b'CAPABILITY'):
                conn.sendall(b'* CAPABILITY '+version+(b' STARTTLS' if starttls else b'')+b'\r\n'+tag+b' OK capabilities\r\n')
            elif upper.startswith(b'STARTTLS'):
                conn.sendall(tag+b' OK begin TLS\r\n');conn=starttls.wrap_socket(conn,server_side=True);peer.connection=conn
            elif upper.startswith(b'LOGIN'):conn.sendall(tag+b' OK authenticated\r\n')
            elif upper.startswith(b'SELECT'):
                conn.sendall(b'* 1 EXISTS\r\n* FLAGS (\\Seen)\r\n* OK [UIDVALIDITY 42] valid\r\n'+tag+b' OK [READ-WRITE] selected\r\n')
            elif b'FETCH' in upper:
                conn.sendall(b'* 1 FETCH (UID 7 BODY[] {'+str(len(message)).encode()+b'}\r\n'+message+b')\r\n'+tag+b' OK fetched\r\n')
            elif upper.startswith(b'UID SEARCH') or upper.startswith(b'SEARCH'):
                conn.sendall(b'* SEARCH 7\r\n'+tag+b' OK searched\r\n')
            elif upper.startswith(b'NOOP'):conn.sendall(tag+b' OK alive\r\n')
            elif upper.startswith(b'LOGOUT'):
                conn.sendall(b'* BYE local fixture\r\n'+tag+b' OK logged out\r\n');return
            else:raise AssertionError('unexpected IMAP command: '+repr(command))
    return serve


def strict_imap_handler(*, starttls=None, allow_plaintext=False, revision='dual',
                        username=b'fixture-user', password=b'fixture-pass',
                        bad_auth=False, reject_starttls=False,
                        capability_lines=None, capability_result=b'OK braces {123}',
                        enabled_lines=None, enable_result=b'OK braces {123}',
                        message=b'Subject: rev2 fixture\r\n\r\nlocal rev2 body\r\n',
                        esearch=b'UID ALL 7 COUNT 1', expected_command=None,
                        expect_abort_after=None, barriers=None,
                        disconnect_after=None, timeout=8.0):
    """Independent, bounded IMAP revision peer for a single logical operation.

    Only local dummy credentials are accepted. Authentication payloads are
    consumed but never placed in the transcript or diagnostic messages.
    ``capability_lines`` and ``enabled_lines`` are tuples of exact wire bytes
    replacing the authenticated control responses, including their CRLFs.
    None uses valid defaults; an empty tuple omits the untagged response.
    Completion result bytes exclude the command tag and final CRLF. This
    intentionally permits a test to supply malformed response grammar.

    Barriers map ``capability``/``enable``/``operation`` to a pair of Events:
    (response_sent, release). The independent driver releases them outside
    native callbacks. A requested disconnect then signals imap_disconnected
    before accepting exactly one replacement connection. The replacement may
    perform normal TLS/authentication but no new application command.

    An explicit expect_abort_after phase accepts EOF or cleanup LOGOUT there;
    any further negotiation/mailbox operation is a fixture failure. Without
    that expectation, EOF before the actual operation completes is a failure.
    This is a finite test peer, not a general IMAP server or conformance claim.
    """
    import base64
    import binascii

    if revision not in {'dual', 'rev2', 'rev1'}:
        raise ValueError('unsupported strict IMAP fixture revision')
    phases = {'greeting', 'starttls', 'auth', 'capability', 'enable', 'operation', 'reconnect'}
    if expect_abort_after is not None and expect_abort_after not in phases:
        raise ValueError('unsupported strict IMAP abort phase')
    if disconnect_after not in {None, 'capability', 'enable'}:
        raise ValueError('unsupported strict IMAP disconnect phase')
    if not (0 < timeout <= 60):
        raise ValueError('strict IMAP fixture timeout must be in (0, 60] seconds')
    if not isinstance(username, bytes) or not isinstance(password, bytes):
        raise TypeError('strict IMAP dummy credentials must be bytes')
    if not username or len(username) > 256 or len(password) > 256 or b'\x00' in username + password:
        raise ValueError('invalid strict IMAP dummy credential shape')
    if not isinstance(message, bytes) or len(message) > 2 * 1024 * 1024:
        raise ValueError('strict IMAP fixture message bound')
    if not isinstance(esearch, bytes) or len(esearch) > 8192 or any(c in esearch for c in (b'\r', b'\n', b'\x00')):
        raise ValueError('invalid strict IMAP ESEARCH response data')
    if expected_command is not None and (not isinstance(expected_command, bytes)
                                        or not expected_command or len(expected_command) > 8192
                                        or any(c in expected_command for c in (b'\r', b'\n', b'\x00'))):
        raise ValueError('invalid strict IMAP expected command')
    for result in (capability_result, enable_result):
        if not isinstance(result, bytes) or len(result) > 65536:
            raise ValueError('strict IMAP completion response bound')
    raw_capabilities = None if capability_lines is None else tuple(capability_lines)
    raw_enabled = None if enabled_lines is None else tuple(enabled_lines)
    for lines in (raw_capabilities, raw_enabled):
        if lines is not None and (len(lines) > 512 or any(not isinstance(line, bytes) for line in lines)
                                  or sum(len(line) for line in lines) > 2 * 1024 * 1024):
            raise ValueError('strict IMAP configured response bound')
    barriers = dict(barriers or {})
    if any(phase not in {'capability', 'enable', 'operation'} for phase in barriers):
        raise ValueError('unsupported strict IMAP barrier phase')
    if any(not isinstance(pair, (tuple, list)) or len(pair) != 2
           or any(not hasattr(event, 'set') or not hasattr(event, 'wait') for event in pair)
           for pair in barriers.values()):
        raise ValueError('strict IMAP barriers require Event pairs')
    versions = {'dual': b'IMAP4rev1 IMAP4rev2', 'rev2': b'IMAP4rev2', 'rev1': b'IMAP4rev1'}[revision]
    default_capabilities = b'* CAPABILITY ' + versions + b' AUTH=PLAIN ENABLE\r\n'
    expected_abort = expect_abort_after
    if expected_abort is None and bad_auth:
        expected_abort = 'auth'
    if expected_abort is None and reject_starttls:
        expected_abort = 'starttls'

    def serve(first_conn, peer):
        deadline = time.monotonic() + timeout
        peer.imap_events = []
        peer.imap_response_headers = b''
        peer.imap_operation_body = b''
        peer.imap_disconnected = threading.Event()
        peer.imap_connection_count = 0
        peer.imap_last_operation = None
        peer.imap_command_count = 0
        peer.imap_received_bytes = 0
        peer.imap_sent_bytes = 0
        conn = first_conn

        def remaining():
            value = deadline - time.monotonic()
            if value <= 0:
                raise AssertionError('strict IMAP fixture lifecycle deadline')
            return value

        def event(name, **fields):
            if len(peer.imap_events) >= 128:
                raise AssertionError('strict IMAP fixture event bound')
            peer.imap_events.append({'event': name, 'connection': peer.imap_connection_count, **fields})

        def send(payload, *, operation_header=False):
            if len(payload) > 4 * 1024 * 1024 - peer.imap_sent_bytes:
                raise AssertionError('strict IMAP fixture response byte bound')
            peer.imap_sent_bytes += len(payload)
            if operation_header:
                peer.imap_response_headers += payload
            conn.settimeout(remaining())
            conn.sendall(payload)

        def read_line(*, authentication=False):
            data = bytearray()
            while True:
                conn.settimeout(remaining())
                part = conn.recv(1)
                if not part:
                    if data:
                        raise AssertionError('strict IMAP truncated command')
                    return None
                peer.imap_received_bytes += len(part)
                if peer.imap_received_bytes > 65536 or len(data) >= 8192:
                    raise AssertionError('strict IMAP command byte bound')
                data += part
                if part == b'\n':
                    if not data.endswith(b'\r\n') or b'\r' in data[:-2] or b'\x00' in data:
                        raise AssertionError('strict IMAP command framing')
                    line = bytes(data)
                    if authentication:
                        peer.transcript.append(b'<AUTHENTICATE PLAIN response redacted>\r\n')
                    else:
                        fields = line[:-2].split(b' ', 2)
                        if len(fields) > 1 and fields[1].upper() in {b'AUTHENTICATE', b'LOGIN'}:
                            peer.transcript.append(fields[0] + b' ' + fields[1].upper() + b' <redacted>\r\n')
                        else:
                            peer.transcript.append(line)
                    return line[:-2]

        def phase_boundary(phase, state):
            event('phase_complete', phase=phase)
            if phase in barriers:
                reached, release = barriers[phase]
                reached.set()
                if not release.wait(remaining()):
                    raise AssertionError('strict IMAP phase barrier deadline: ' + phase)
            if disconnect_after == phase and peer.imap_connection_count == 1:
                event('disconnect', phase=phase)
                # Intentional disconnect is a named negative scenario. It is
                # acknowledged before the driver starts the following phase.
                conn.shutdown(socket.SHUT_RDWR)
                conn.close()
                peer.imap_disconnected.set()
                return True
            return False

        def can_end(state):
            if state['operation_complete']:
                return True
            if peer.imap_connection_count == 2 and state['phase'] == 'auth':
                return True
            return expected_abort is not None and state['phase'] == expected_abort

        try:
            for connection_index in range(2 if disconnect_after else 1):
                peer.imap_connection_count = connection_index + 1
                state = {'phase': 'greeting', 'tls': isinstance(conn, ssl.SSLSocket),
                         'authenticated': False, 'capability': False, 'enabled': False,
                         'selected': False, 'operation_complete': False}
                peer.connection = conn
                event('connect', tls=state['tls'])
                send(b'* OK strict local IMAP fixture\r\n')
                disconnected = False
                while True:
                    try:
                        line = read_line()
                        if line is None:
                            if not can_end(state):
                                raise AssertionError('strict IMAP EOF before expected operation/abort')
                            event('eof', phase=state['phase'])
                            return
                        peer.imap_command_count += 1
                        if peer.imap_command_count > 32:
                            raise AssertionError('strict IMAP command count bound')
                        if b' ' not in line:
                            raise AssertionError('strict IMAP command lacks tag separator')
                        tag, command = line.split(b' ', 1)
                        if not tag or len(tag) > 256 or any(ch <= 32 or ch >= 127 for ch in tag):
                            raise AssertionError('strict IMAP invalid command tag')
                        upper = command.upper()
                        if upper == b'LOGOUT':
                            if not can_end(state):
                                raise AssertionError('strict IMAP unexpected early LOGOUT')
                            event('logout', phase=state['phase'])
                            send(b'* BYE strict fixture complete\r\n' + tag + b' OK logged out\r\n')
                            return
                        if state['operation_complete'] or (can_end(state) and state['phase'] != 'operation'):
                            raise AssertionError('strict IMAP received command after terminal operation/abort phase')
                        if upper == b'CAPABILITY':
                            if state['selected']:
                                raise AssertionError('strict IMAP CAPABILITY after mailbox selection')
                            if not state['authenticated']:
                                event('capability', authenticated=False, tls=state['tls'])
                                caps = versions + b' AUTH=PLAIN ENABLE'
                                if not state['tls'] and not allow_plaintext:
                                    caps += b' LOGINDISABLED'
                                    if starttls is not None:
                                        caps += b' STARTTLS'
                                send(b'* CAPABILITY ' + caps + b'\r\n' + tag + b' OK preauthentication capabilities\r\n')
                            else:
                                if state['capability']:
                                    raise AssertionError('strict IMAP repeated authenticated CAPABILITY')
                                state['phase'] = 'capability'
                                state['capability'] = True
                                event('capability', authenticated=True, tls=state['tls'])
                                lines = (default_capabilities,) if raw_capabilities is None else raw_capabilities
                                send(b''.join(lines) + tag + b' ' + capability_result + b'\r\n')
                                if phase_boundary('capability', state):
                                    disconnected = True
                                    break
                        elif upper == b'STARTTLS':
                            if state['tls'] or state['authenticated'] or starttls is None:
                                raise AssertionError('strict IMAP invalid STARTTLS state')
                            state['phase'] = 'starttls'
                            event('starttls')
                            if reject_starttls:
                                send(tag + b' NO TLS unavailable\r\n')
                                continue
                            send(tag + b' OK begin TLS\r\n')
                            conn.settimeout(remaining())
                            try:
                                conn = starttls.wrap_socket(conn, server_side=True)
                            except ssl.SSLError:
                                if peer.tolerate_tls_failure and expected_abort == 'starttls':
                                    event('tls_rejected')
                                    return
                                raise
                            peer.connection = conn
                            state['tls'] = True
                            event('tls_established')
                        elif upper == b'AUTHENTICATE PLAIN' or upper.startswith(b'AUTHENTICATE PLAIN '):
                            if state['authenticated'] or (not state['tls'] and not allow_plaintext):
                                raise AssertionError('strict IMAP authentication outside allowed TLS/state')
                            state['phase'] = 'auth'
                            event('authenticate_plain', tls=state['tls'])
                            fields = command.split(b' ')
                            if len(fields) == 2:
                                send(b'+ \r\n')
                                payload = read_line(authentication=True)
                                if payload is None:
                                    raise AssertionError('strict IMAP missing SASL response')
                            elif len(fields) == 3:
                                payload = fields[2]
                            else:
                                raise AssertionError('strict IMAP invalid SASL initial response shape')
                            try:
                                decoded = base64.b64decode(payload, validate=True)
                            except (binascii.Error, ValueError):
                                raise AssertionError('strict IMAP invalid SASL encoding') from None
                            credentials = decoded.split(b'\x00')
                            accepted = (not bad_auth and len(credentials) == 3
                                        and credentials[0] in {b'', username}
                                        and credentials[1] == username and credentials[2] == password)
                            if accepted:
                                state['authenticated'] = True
                                send(tag + b' OK authenticated\r\n')
                                event('authenticated')
                            else:
                                if expected_abort != 'auth':
                                    raise AssertionError('strict IMAP dummy authentication unexpectedly failed')
                                send(tag + b' NO authentication failed\r\n')
                                event('authentication_rejected')
                        elif upper.startswith(b'LOGIN'):
                            raise AssertionError('strict IMAP requires negotiated AUTHENTICATE PLAIN, not LOGIN')
                        elif upper == b'ENABLE IMAP4REV2':
                            if (not state['authenticated'] or not state['capability']
                                    or state['selected'] or state['enabled'] or revision != 'dual'):
                                raise AssertionError('strict IMAP ENABLE outside expected state')
                            state['phase'] = 'enable'
                            event('enable')
                            lines = (b'* ENABLED IMAP4rev2\r\n',) if raw_enabled is None else raw_enabled
                            send(b''.join(lines) + tag + b' ' + enable_result + b'\r\n')
                            state['enabled'] = True
                            if phase_boundary('enable', state):
                                disconnected = True
                                break
                        else:
                            if (not state['authenticated'] or not state['capability']
                                    or revision == 'rev1' or (revision == 'dual' and not state['enabled'])):
                                raise AssertionError('strict IMAP operation before authenticated revision activation')
                            state['phase'] = 'operation'
                            if upper.startswith(b'SELECT '):
                                if state['selected']:
                                    raise AssertionError('strict IMAP repeated SELECT')
                                state['selected'] = True
                                event('select')
                                response = (b'* 1 EXISTS\r\n* FLAGS (\\Seen)\r\n'
                                            b'* LIST () "/" "INBOX"\r\n'
                                            b'* OK [PERMANENTFLAGS (\\Seen \\*)] flags\r\n'
                                            b'* OK [UIDNEXT 8] next\r\n'
                                            b'* OK [UIDVALIDITY 42] valid\r\n'
                                            + tag + b' OK [READ-WRITE] selected\r\n')
                                send(response, operation_header=True)
                                if expected_command != command:
                                    continue
                            else:
                                if expected_command is not None and command != expected_command:
                                    raise AssertionError('strict IMAP caller command differed from expected bytes')
                                if upper.startswith(b'UID FETCH ') or upper.startswith(b'FETCH '):
                                    if not state['selected']:
                                        raise AssertionError('strict IMAP FETCH before SELECT')
                                    event('fetch')
                                    peer.imap_operation_body = message
                                    send(b'* 1 FETCH (UID 7 BODY[] {' + str(len(message)).encode() + b'}\r\n', operation_header=True)
                                    send(message)
                                    send(b')\r\n' + tag + b' OK fetched\r\n', operation_header=True)
                                elif upper.startswith(b'UID SEARCH '):
                                    if not state['selected']:
                                        raise AssertionError('strict IMAP SEARCH before SELECT')
                                    event('search')
                                    response = b'* ESEARCH (TAG "' + tag + b'") ' + esearch + b'\r\n'
                                    peer.imap_operation_body = response
                                    send(response + tag + b' OK searched\r\n', operation_header=True)
                                elif upper == b'NOOP':
                                    event('noop')
                                    send(tag + b' OK alive\r\n', operation_header=True)
                                else:
                                    raise AssertionError('strict IMAP unexpected caller operation')
                            peer.imap_last_operation = command
                            state['operation_complete'] = True
                            if phase_boundary('operation', state):
                                raise AssertionError('strict IMAP unexpected operation disconnect setting')
                    except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError):
                        if can_end(state):
                            event('expected_close', phase=state['phase'])
                            return
                        raise AssertionError('strict IMAP connection failed before expected terminal phase') from None
                if not disconnected:
                    raise AssertionError('strict IMAP connection ended without explicit outcome')
                peer.socket.settimeout(remaining())
                conn, address = peer.socket.accept()
                if address[0] != '127.0.0.1':
                    conn.close()
                    raise AssertionError('strict IMAP replacement was not loopback')
                conn.settimeout(remaining())
                if peer.tls is not None:
                    conn = peer.tls.wrap_socket(conn, server_side=True)
                peer.connection = conn
            raise AssertionError('strict IMAP fixture exceeded connection bound')
        finally:
            if conn is not first_conn:
                conn.close()

    return serve


def telnet_handler(conn,peer):
    # WILL ECHO and DO SUPPRESS-GO-AHEAD force real IAC negotiation.
    conn.sendall(b'\xff\xfb\x01\xff\xfd\x03ready\r\n')
    data=bytearray()
    while b'ping\r\n' not in data:
        part=conn.recv(4096)
        if not part:raise AssertionError('Telnet input missing')
        data+=part
        if len(data)>8192:raise AssertionError('Telnet bound')
    peer.transcript.append(bytes(data));conn.sendall(b'pong\r\n')
    conn.shutdown(socket.SHUT_WR)
    with contextlib.suppress(OSError):
        while conn.recv(4096):pass


def http2_handler(conn,peer):
    import h2.config,h2.connection,h2.events
    peer.h2_alpn=conn.selected_alpn_protocol();peer.h2_events=[];peer.h2_request_events=[]
    peer.h2_response_stream=None;peer.h2_shutdown=None
    if peer.h2_alpn!='h2':raise AssertionError('HTTP/2 fixture did not negotiate h2')
    conn.suppress_ragged_eofs=False
    deadline=time.monotonic()+8;received=0
    def remaining_timeout():
        remaining=deadline-time.monotonic()
        if remaining<=0:raise AssertionError('HTTP/2 fixture lifecycle deadline')
        conn.settimeout(remaining)
    def finish_tls():
        remaining_timeout();conn.unwrap().close();peer.h2_shutdown='close_notify'
    protocol=h2.connection.H2Connection(config=h2.config.H2Configuration(client_side=False,header_encoding='utf-8'))
    protocol.initiate_connection();conn.sendall(protocol.data_to_send())
    while True:
        remaining_timeout()
        data=conn.recv(65536)
        if not data:
            if peer.h2_response_stream is None:raise AssertionError('HTTP/2 EOF before response')
            finish_tls();return
        received+=len(data)
        if received>65536:raise AssertionError('HTTP/2 fixture input/control byte limit')
        events=protocol.receive_data(data)
        for event in events:
            peer.h2_events.append(type(event).__name__)
            if isinstance(event,h2.events.RequestReceived):
                if peer.transcript:raise AssertionError('HTTP/2 fixture expected one request')
                peer.transcript.append(event.headers);peer.h2_request_events.append(('RequestReceived',event.stream_id))
            if isinstance(event,h2.events.StreamEnded):
                if peer.h2_response_stream is not None or peer.h2_request_events!=[('RequestReceived',event.stream_id)]:
                    raise AssertionError('HTTP/2 fixture received an unexpected stream end')
                peer.h2_request_events.append(('StreamEnded',event.stream_id))
                protocol.send_headers(event.stream_id,[(':status','200'),('content-length','7')])
                protocol.send_data(event.stream_id,b'h2-body',end_stream=True)
                peer.h2_response_stream=event.stream_id
            if isinstance(event,h2.events.ConnectionTerminated):
                if peer.h2_response_stream is None or event.error_code:
                    raise AssertionError('HTTP/2 connection terminated before a successful response')
                # h2 is CLOSED after GOAWAY: finish TLS without parsing more
                # HTTP/2 frames or generating another settings acknowledgement.
                finish_tls();return
        pending=protocol.data_to_send()
        if pending:conn.sendall(pending)


class HTTP3Peer:
    def __init__(self,certificates):
        self.certificates=certificates;self.ready=threading.Event();self.errors=queue.Queue();self.loop=None;self.server=None
        self.transcript=[];self.thread=threading.Thread(target=self._thread,daemon=True)
    def _thread(self):
        try:asyncio.run(self._serve())
        except Exception as exc:self.errors.put(exc);self.ready.set()
    async def _serve(self):
        from aioquic.asyncio import serve,QuicConnectionProtocol
        from aioquic.h3.connection import H3_ALPN,H3Connection
        from aioquic.h3.events import HeadersReceived
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.events import ProtocolNegotiated
        owner=self
        class Protocol(QuicConnectionProtocol):
            http=None
            def quic_event_received(self,event):
                if isinstance(event,ProtocolNegotiated):self.http=H3Connection(self._quic)
                if self.http:
                    for item in self.http.handle_event(event):
                        if isinstance(item,HeadersReceived):
                            owner.transcript.append(item.headers)
                            self.http.send_headers(item.stream_id,[(b':status',b'200'),(b'content-length',b'7')])
                            self.http.send_data(item.stream_id,b'h3-body',end_stream=True)
                            self.transmit()
        config=QuicConfiguration(is_client=False,alpn_protocols=H3_ALPN)
        config.load_cert_chain(*map(str,self.certificates['server']))
        self.loop=asyncio.get_running_loop();self.stop=asyncio.Event()
        self.server=await serve('127.0.0.1',0,configuration=config,create_protocol=Protocol)
        self.port=self.server._transport.get_extra_info('sockname')[1]
        self.ready.set();await self.stop.wait();self.server.close()
        await asyncio.sleep(.05)
    def __enter__(self):
        self.thread.start()
        if not self.ready.wait(10):raise AssertionError('HTTP/3 fixture startup timeout')
        if not self.errors.empty():raise self.errors.get()
        return self
    def __exit__(self,typ,value,tb):
        self.loop.call_soon_threadsafe(self.stop.set);self.thread.join(10)
        if self.thread.is_alive():raise AssertionError('HTTP/3 fixture stop timeout')
        if typ is None and not self.errors.empty():raise self.errors.get()
