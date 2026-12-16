#!/usr/bin/env python3
"""Real EXZ/Parrot clients against bounded, loopback-only protocol peers."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
TEST_TOOLS=Path(os.environ.get('CMOTIVE_NETWORK_TEST_TOOLS',str(ROOT/'3rd_party/test-tools')))
if TEST_TOOLS.is_dir():sys.path.insert(0,str(TEST_TOOLS))
from native_tools import command_path
from network_fixtures import (Peer,HTTP3Peer,certificates,tls_context,http_handler,
    smtp_handler,pop3_handler,imap_handler,telnet_handler,http2_handler)
COMPILER=command_path('compiler');VM=command_path('vm')


def quote(value):return json.dumps(str(value),ensure_ascii=True)


class NetworkTransfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.certificate_dir=tempfile.TemporaryDirectory(prefix='cmotive-network-ca-')
        cls.certs=certificates(cls.certificate_dir.name)
    @classmethod
    def tearDownClass(cls):cls.certificate_dir.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='cmotive-network-exz-')
        self.addCleanup(self.tmp.cleanup);self.directory=Path(self.tmp.name);self.number=0
    def run_source(self,body,*,expected=b'',code=0,error=None,header_free=False):
        self.number+=1;source=self.directory/f'case-{self.number}.CMOT';archive=source.with_suffix('.exz')
        source.write_text('#####CMotive\n'+('' if header_free else 'Plugin Sys::Network;\n')+body+'\n#####CMotive-End\n')
        command=[str(COMPILER),str(source),'-o',str(archive)]
        if header_free:command+=['--link',str(ROOT/'stdlib/Sys.exz')]
        else:command+=['-I',str(ROOT/'stdlib/include')]
        result=subprocess.run(command,capture_output=True,timeout=90)
        self.assertEqual(result.returncode,0,(result.stdout+result.stderr).decode(errors='replace'))
        result=subprocess.run([str(VM),str(archive)],capture_output=True,timeout=20)
        self.assertEqual(result.returncode,code,(result.stdout+result.stderr).decode(errors='replace'))
        if expected is not None:self.assertEqual(result.stdout,expected)
        if error:self.assertIn(error.encode(),result.stderr)
        return result
    def client(self,name,statements,*,code=0,error=None,expected=b'',header_free=False):
        return self.run_source('Int32 main () { client : '+name+'; '+statements+' Return 0; }',code=code,error=error,expected=expected,header_free=header_free)
    def verify_body(self,expected):
        checks=' || '.join(f'buffer[{i}] != {b if b<128 else b-256}' for i,b in enumerate(expected)) or 'False'
        return f'''If (client.BodySize() != {len(expected)}) {{ Return 41; }}
        buffer : Char[{max(1,len(expected)+2)}]; buffer[{len(expected)}] = 77;
        If (client.ReadBody(buffer,0,{len(expected)}) != {len(expected)} || {checks} || buffer[{len(expected)}] != 77) {{ Return 42; }}'''
    def test_private_libcurl_capabilities(self):
        result=self.run_source('Int32 main () { n : Network; cmotive_sys_io_print(n.Capabilities()); Return 0; }',expected=None)
        value=result.stdout.decode('ascii')
        for component in ('libcurl/8.24.0','OpenSSL/3.5.10','nghttp2/1.71.0','nghttp3/1.18.0','ngtcp2/1.26.0'):
            self.assertIn(component,value)
    def test_http_get_binary_and_duplicate_headers(self):
        body=b'A\x00B\xffC'
        with Peer(http_handler(body,headers=[('Set-Cookie','one=1'),('Set-Cookie','two=2')])) as peer:
            self.client('HTTPClient',f'If (client.Get("http://127.0.0.1:{peer.port}/bytes") != 0 || client.Status() != 200 || client.NegotiatedHTTP()!=11) {{ Return 1; }}'+self.verify_body(body)+'cmotive_sys_io_print(client.ResponseHeaders());client.Close();',expected=b'HTTP/1.1 200 Fixture\r\nContent-Length: 5\r\nConnection: close\r\nSet-Cookie: one=1\r\nSet-Cookie: two=2\r\n\r\n')
        self.assertIn(b'GET /bytes HTTP/',peer.transcript[0])
    def test_binary_post_upload(self):
        with Peer(http_handler(lambda p:p.upload)) as peer:
            self.client('HTTPClient',f'''payload : Char[4];payload[0]='a';payload[1]=0;payload[2]='b';payload[3]='c';
            client.AddHeader("X-Fixture","yes");If(client.Request("POST","http://127.0.0.1:{peer.port}/upload",payload,4)!=0){{Return 1;}}'''+self.verify_body(b'a\x00bc')+'client.Close();')
        self.assertEqual(peer.upload,b'a\x00bc');self.assertIn(b'X-Fixture: yes',peer.transcript[0])
    def test_explicit_empty_request_header(self):
        with Peer(http_handler()) as peer:
            self.client('HTTPClient',f'client.AddHeader("X-Empty", "");If(client.Get("http://127.0.0.1:{peer.port}/")!=0){{Return 1;}}client.Close();')
        self.assertIn(b'X-Empty:',peer.transcript[0])
    def test_redirect_method_and_body_semantics(self):
        for method,status,expected_method,expected_body in [('POST',303,'GET',b''),('PUT',303,'GET',b''),
                ('POST',307,'POST',b'body'),('PUT',307,'PUT',b'body'),('PUT',301,'PUT',b'body')]:
            with self.subTest(method=method,status=status):
                with Peer(http_handler(b'ok')) as target:
                    with Peer(http_handler(b'',status=status,headers=[('Location',f'http://127.0.0.1:{target.port}/next')])) as peer:
                        self.client('HTTPClient',f'client.Redirects(2);If(client.Request("{method}","http://127.0.0.1:{peer.port}/", "body", 4)!=0){{Return 1;}}client.Close();')
                self.assertTrue(target.transcript[0].startswith(expected_method.encode()+b' '),target.transcript)
                self.assertEqual(target.upload,expected_body)
    def test_http_error_status_is_not_transport_failure(self):
        with Peer(http_handler(b'missing',status=404)) as peer:
            self.client('HTTPClient',f'If(client.Get("http://127.0.0.1:{peer.port}/missing")!=0||client.Status()!=404||client.ErrorCode()!=0){{Return 1;}}'+self.verify_body(b'missing')+'client.Close();')
    def test_head_has_no_body(self):
        with Peer(http_handler(b'unread-body')) as peer:
            self.client('HTTPClient',f'If(client.Head("http://127.0.0.1:{peer.port}/")!=0||client.Status()!=200||client.BodySize()!=0){{Return 1;}}client.Close();')
    def test_redirects_disabled_by_default(self):
        with Peer(http_handler(b'',status=302,headers=[('Location','file:///not-a-network-resource')])) as peer:
            self.client('HTTPClient',f'If(client.Get("http://127.0.0.1:{peer.port}/")!=0||client.Status()!=302){{Return 1;}}client.Close();')
    def test_redirect_protocol_allowlist(self):
        with Peer(http_handler(b'',status=302,headers=[('Location','file:///not-a-network-resource')])) as peer:
            self.client('HTTPClient',f'client.Redirects(1);If(client.Get("http://127.0.0.1:{peer.port}/")>=0||client.BodySize()!=0){{Return 1;}}client.Close();')
    def test_http_follow_redirect_and_effective_url(self):
        with Peer(http_handler(b'redirected')) as target:
            with Peer(http_handler(b'',status=302,headers=[('Location',f'http://127.0.0.1:{target.port}/destination')])) as peer:
                self.client('HTTPClient',f'client.Redirects(2);If(client.Get("http://127.0.0.1:{peer.port}/")!=0||client.Status()!=200){{Return 1;}}'+self.verify_body(b'redirected')+'cmotive_sys_io_print(client.EffectiveURL());client.Close();',expected=f'http://127.0.0.1:{target.port}/destination'.encode())
    def test_response_body_limit_discards_partial_output(self):
        with Peer(http_handler(b'x'*200)) as peer:
            self.client('HTTPClient',f'client.Limits(500,1000,16,1024);If(client.Get("http://127.0.0.1:{peer.port}/")>=0||client.BodySize()!=0){{Return 1;}}cmotive_sys_io_print(client.ErrorText());client.Close();',expected=b'response exceeds the configured buffer limit')
    def test_response_header_limit(self):
        with Peer(http_handler(b'x',headers=[('X-Large','x'*300)])) as peer:
            self.client('HTTPClient',f'client.Limits(500,1000,1024,64);If(client.Get("http://127.0.0.1:{peer.port}/")>=0||client.BodySize()!=0){{Return 1;}}client.Close();')
    def test_operation_timeout(self):
        with Peer(http_handler(b'late',delay=.3)) as peer:
            self.client('HTTPClient',f'client.Limits(50,100,1024,1024);If(client.Get("http://127.0.0.1:{peer.port}/")>=0||client.ErrorCode()!=28||client.BodySize()!=0){{Return 1;}}client.Close();')
    def test_verified_https(self):
        with Peer(http_handler(b'tls-ok'),tls=tls_context(self.certs)) as peer:
            self.client('HTTPClient',f'client.CAFile({quote(self.certs["ca"])});If(client.Get("https://127.0.0.1:{peer.port}/")!=0){{Return 1;}}'+self.verify_body(b'tls-ok')+'client.Close();')
    def test_untrusted_certificate_rejected(self):
        with Peer(http_handler(),tls=tls_context(self.certs),tolerate_tls_failure=True) as peer:
            self.client('HTTPClient',f'If(client.Get("https://127.0.0.1:{peer.port}/")>=0||client.ErrorCode()!=60||client.BodySize()!=0){{Return 1;}}client.Close();')
        self.assertEqual(peer.transcript,[])
    def test_wrong_hostname_rejected(self):
        with Peer(http_handler(),tls=tls_context(self.certs,'wrong'),tolerate_tls_failure=True) as peer:
            self.client('HTTPClient',f'client.CAFile({quote(self.certs["ca"])});If(client.Get("https://127.0.0.1:{peer.port}/")>=0||client.ErrorCode()!=60||client.BodySize()!=0){{Return 1;}}client.Close();')
        self.assertEqual(peer.transcript,[])
    def test_expired_certificate_rejected(self):
        with Peer(http_handler(),tls=tls_context(self.certs,'expired'),tolerate_tls_failure=True) as peer:
            self.client('HTTPClient',f'client.CAFile({quote(self.certs["ca"])});If(client.Get("https://127.0.0.1:{peer.port}/")>=0||client.ErrorCode()!=60||client.BodySize()!=0){{Return 1;}}client.Close();')
        self.assertEqual(peer.transcript,[])
    def test_http2_negotiated_without_fallback(self):
        with Peer(http2_handler,tls=tls_context(self.certs,alpn=['h2'])) as peer:
            diagnostic='''Println("HTTP/2 failure: result, error code/text, status, negotiated version, body size");
                Println(result);Println(client.ErrorCode());Println(client.ErrorText());
                Println(client.Status());Println(client.NegotiatedHTTP());Println(client.BodySize());'''
            body_check=self.verify_body(b'h2-body').replace('Return 41;',diagnostic+'Return 41;').replace('Return 42;',diagnostic+'Return 42;')
            self.client('HTTPClient',f'''client.CAFile({quote(self.certs["ca"])});client.HTTPVersion(2);
                result:Int32=client.Get("https://127.0.0.1:{peer.port}/h2");
                If(result!=0||client.ErrorCode()!=0){{{diagnostic}Return 1;}}
                If(client.NegotiatedHTTP()!=2){{{diagnostic}Return 2;}}
                If(client.Status()!=200){{{diagnostic}Return 3;}}'''+body_check+'client.Close();')
        self.assertEqual(peer.h2_alpn,'h2')
        self.assertEqual(peer.transcript,[[(':method','GET'),(':scheme','https'),
            (':authority',f'127.0.0.1:{peer.port}'),(':path','/h2'),('accept','*/*')]])
        self.assertEqual(peer.h2_request_events,[('RequestReceived',1),('StreamEnded',1)])
        self.assertEqual(peer.h2_response_stream,1)
        self.assertIn('SettingsAcknowledged',peer.h2_events)
        self.assertEqual(peer.h2_shutdown,'close_notify')
    def test_http3_negotiated_without_fallback(self):
        with HTTP3Peer(self.certs) as peer:
            self.client('HTTPClient',f'client.CAFile({quote(self.certs["ca"])});client.HTTPVersion(3);If(client.Get("https://127.0.0.1:{peer.port}/h3")!=0||client.NegotiatedHTTP()!=3){{Return 1;}}'+self.verify_body(b'h3-body')+'client.Close();')
        self.assertTrue(peer.transcript)
    def smtp(self,peer,scheme='smtp',setup=''):
        message='Subject: fixture\r\n\r\nlocal only\r\n'
        self.client('SMTPClient',setup+f'''client.Sender("sender@example.test");client.Recipient("receiver@example.test");
        If(client.Send("{scheme}://127.0.0.1:{peer.port}",{quote(message)},{len(message)})!=0||client.Status()!=250){{Return 1;}}client.Close();''')
        return message.encode()
    def test_smtp_explicit_plaintext_local_delivery(self):
        with Peer(smtp_handler()) as peer:message=self.smtp(peer,setup='client.AllowPlaintext(True);')
        self.assertEqual(peer.message,message)
    def test_smtp_implicit_tls(self):
        with Peer(smtp_handler(),tls=tls_context(self.certs)) as peer:message=self.smtp(peer,'smtps',f'client.CAFile({quote(self.certs["ca"])});')
        self.assertEqual(peer.message,message)
    def test_smtp_mandatory_starttls(self):
        with Peer(smtp_handler(starttls=tls_context(self.certs))) as peer:message=self.smtp(peer,setup=f'client.CAFile({quote(self.certs["ca"])});')
        self.assertEqual(peer.message,message);self.assertIn(b'STARTTLS\r\n',peer.transcript)
    def test_smtp_starttls_unavailable_fails_closed(self):
        with Peer(smtp_handler()) as peer:
            self.client('SMTPClient',f'client.Sender("sender@example.test");client.Recipient("receiver@example.test");If(client.Send("smtp://127.0.0.1:{peer.port}","",0)>=0){{Return 1;}}client.Close();')
        self.assertFalse(hasattr(peer,'message'))
    def test_smtp_recipient_rejection(self):
        with Peer(smtp_handler(reject_recipient=True)) as peer:
            self.client('SMTPClient',f'client.AllowPlaintext(True);client.Sender("sender@example.test");client.Recipient("receiver@example.test");If(client.Send("smtp://127.0.0.1:{peer.port}","",0)>=0){{Return 1;}}client.Close();')
        self.assertFalse(hasattr(peer,'message'))
    def pop3(self,peer,scheme='pop3',setup=''):
        self.client('POP3Client',setup+f'client.Credentials("fixture","test-password");If(client.Fetch("{scheme}://127.0.0.1:{peer.port}/1")!=0){{Return 1;}}'+self.verify_body(b'Subject: fixture\r\n\r\nlocal body\r\n')+'client.Close();')
    def test_pop3_explicit_plaintext_retrieval(self):
        with Peer(pop3_handler()) as peer:self.pop3(peer,setup='client.AllowPlaintext(True);')
        self.assertIn(b'RETR 1\r\n',peer.transcript)
    def test_pop3_implicit_tls(self):
        with Peer(pop3_handler(),tls=tls_context(self.certs)) as peer:self.pop3(peer,'pop3s',f'client.CAFile({quote(self.certs["ca"])});')
    def test_pop3_mandatory_starttls(self):
        with Peer(pop3_handler(starttls=tls_context(self.certs))) as peer:self.pop3(peer,setup=f'client.CAFile({quote(self.certs["ca"])});')
        self.assertIn(b'STLS\r\n',peer.transcript)
    def test_pop3_wrong_password(self):
        with Peer(pop3_handler(bad_auth=True)) as peer:
            self.client('POP3Client',f'client.AllowPlaintext(True);client.Credentials("fixture","wrong");If(client.Fetch("pop3://127.0.0.1:{peer.port}/1")>=0||client.BodySize()!=0){{Return 1;}}client.Close();')
    def imap(self,peer,scheme='imap',setup=''):
        self.client('IMAPClient',setup+f'client.Credentials("fixture","test-password");If(client.Fetch("{scheme}://127.0.0.1:{peer.port}/INBOX/;UID=7")!=0){{Return 1;}}'+self.verify_body(b'Subject: fixture\r\n\r\nlocal body\r\n')+'client.Close();')
    def test_imap_uid_retrieval(self):
        with Peer(imap_handler()) as peer:self.imap(peer,setup='client.AllowPlaintext(True);')
        self.assertTrue(any(b'UID FETCH 7' in row for row in peer.transcript))
    def test_imap_implicit_tls(self):
        with Peer(imap_handler(),tls=tls_context(self.certs)) as peer:self.imap(peer,'imaps',f'client.CAFile({quote(self.certs["ca"])});')
    def test_imap_mandatory_starttls(self):
        with Peer(imap_handler(starttls=tls_context(self.certs))) as peer:self.imap(peer,setup=f'client.CAFile({quote(self.certs["ca"])});')
        self.assertTrue(any(b'STARTTLS' in row for row in peer.transcript))
    def test_imap_rev2_advertised_uid_operation(self):
        # One rev2-advertised UID FETCH is interoperability evidence, not full RFC9051 conformance.
        with Peer(imap_handler(rev2=True)) as peer:self.imap(peer,setup='client.AllowPlaintext(True);')
    def test_imap_custom_search_command(self):
        with Peer(imap_handler()) as peer:
            self.client('IMAPClient',f'client.AllowPlaintext(True);client.Credentials("fixture","test-password");If(client.Command("imap://127.0.0.1:{peer.port}/INBOX","UID SEARCH ALL")!=0){{Return 1;}}client.Close();')
        self.assertTrue(any(b'UID SEARCH ALL' in row for row in peer.transcript))
    def test_telnet_real_negotiation_and_byte_exchange(self):
        with Peer(telnet_handler) as peer:
            self.client('TelnetClient',f'If(client.Exchange("telnet://127.0.0.1:{peer.port}","ping\\r\\n",6)!=0){{Return 1;}}'+self.verify_body(b'ready\r\npong\r\n')+'client.Close();')
        self.assertIn(b'\xff',peer.transcript[0]);self.assertIn(b'ping\r\n',peer.transcript[0])
    def test_header_free_stdlib_client(self):
        with Peer(http_handler(b'linked')) as peer:
            self.client('HTTPClient',f'If(client.Get("http://127.0.0.1:{peer.port}/")!=0){{Return 1;}}'+self.verify_body(b'linked')+'client.Close();',header_free=True)
    def test_close_is_idempotent(self):self.client('HTTPClient','client.Close();client.Close();If(client.IsOpen()){Return 1;}')
    def test_closed_resource_halts(self):self.client('HTTPClient','client.Close();client.BodySize();',code=1,error='invalid or closed')
    def test_wrong_resource_type_halts(self):
        self.run_source('Int32 main () { h : Void* = cmotive_sys_web_query_new();cmotive_sys_transfer_status(h);Return 0; }',code=1,error='wrong type')
    def test_wrong_scheme_halts_before_transfer(self):self.client('HTTPClient','client.Get("file:///etc/passwd");',code=1,error='selected protocol')
    def test_url_credentials_rejected(self):self.client('HTTPClient','client.Get("http://user:secret@127.0.0.1/");',code=1,error='embedded credentials')
    def test_header_newline_rejected(self):self.client('HTTPClient','client.AddHeader("X-Test","value\\r\\nX-Other: injected");',code=1,error='invalid HTTP header')
    def test_header_name_rejected(self):self.client('HTTPClient','client.AddHeader("Bad Name","value");',code=1,error='invalid HTTP header')
    def test_invalid_limits_rejected(self):self.client('HTTPClient','client.Limits(1000,1,10,10);',code=1,error='network limits')
    def test_upload_bounds_rejected(self):self.client('HTTPClient','data : Char[2];client.Request("POST","http://127.0.0.1/",data,3);',code=1,error='upload byte count')
    def test_mail_command_newline_rejected(self):self.client('IMAPClient','client.Command("imap://127.0.0.1/","NOOP\\r\\nLOGOUT");',code=1,error='control characters')
    def test_missing_smtp_envelope_rejected(self):self.client('SMTPClient','client.Send("smtp://127.0.0.1/","",0);',code=1,error='envelope sender')
    def test_smtp_envelope_control_rejected(self):self.client('SMTPClient','client.Recipient("x@example.test\\r\\nDATA");',code=1,error='SMTP recipient')
    def test_response_read_bounds(self):self.client('HTTPClient','data : Char[1];client.ReadBody(data,0,2);',code=1,error='managed buffer bounds')


if __name__=='__main__':unittest.main(verbosity=2)
