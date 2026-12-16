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
