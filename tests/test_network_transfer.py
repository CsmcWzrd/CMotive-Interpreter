#!/usr/bin/env python3
"""Real EXZ/Parrot clients against bounded, loopback-only protocol peers."""
from pathlib import Path
import json
import os
import re
import selectors
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
TEST_TOOLS=Path(os.environ.get('CMOTIVE_NETWORK_TEST_TOOLS',str(ROOT/'3rd_party/test-tools')))
if TEST_TOOLS.is_dir():sys.path.insert(0,str(TEST_TOOLS))
from native_tools import command_path
from network_fixtures import (Peer,HTTP3Peer,certificates,tls_context,http_handler,
    smtp_handler,pop3_handler,imap_handler,strict_imap_handler,telnet_handler,http2_handler)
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
    # Candidate rev2 integration cases. These declarations have not been
    # executed in the frozen 0.8 checkout; all existing methods remain intact.
    def strict_imap(self,peer,*,scheme='imap',setup='',command=None,message=None,header_free=False):
        operation=(f'client.Command("{scheme}://127.0.0.1:{peer.port}/INBOX",{quote(command)});'
                   if command is not None else
                   f'client.Fetch("{scheme}://127.0.0.1:{peer.port}/INBOX/;UID=7");')
        statements=('client.RequireRev2(True);client.Credentials("fixture-user","fixture-pass");'+setup+
            'rc:Int32='+operation+
            'If(rc!=0||client.ErrorCode()!=0){cmotive_sys_io_print_int(rc);'
            'cmotive_sys_io_print(" ");cmotive_sys_io_print(client.ErrorText());Return 1;}')
        if message is not None:
            statements+=self.verify_body(message)
        if command is not None:
            statements+='''count:Int32=client.BodySize();If(count<0||count>4096){Return 2;}
                bytes:Char[4097];If(client.ReadBody(bytes,0,count)!=count){Return 3;}
                bytes[count]=0;cmotive_sys_io_print(bytes);cmotive_sys_io_print("::HEADERS::\\n");'''
        statements+='cmotive_sys_io_print(client.ResponseHeaders());client.Close();'
        name='Sys::Network::IMAPClient' if header_free else 'IMAPClient'
        return self.client(name,statements,expected=None,header_free=header_free)
    def strict_imap_failure(self,peer,code,*,setup='client.AllowPlaintext(True);',scheme='imap'):
        result=self.client('IMAPClient',
            'client.RequireRev2(True);client.Credentials("fixture-user","fixture-pass");'+setup+
            f'rc:Int32=client.Fetch("{scheme}://127.0.0.1:{peer.port}/INBOX/;UID=7");'+
            f'If(rc!=-{code}||client.ErrorCode()!={code}||client.BodySize()!=0){{'
            'cmotive_sys_io_print_int(rc);cmotive_sys_io_print(" ");'
            'cmotive_sys_io_print(client.ErrorText());Return 1;}'
            'cmotive_sys_io_print(client.ResponseHeaders());cmotive_sys_io_print("DIAGNOSTIC:");'
            'cmotive_sys_io_print(client.ErrorText());client.Close();',expected=None)
        self.assertTrue(result.stdout.startswith(b'DIAGNOSTIC:'),result.stdout)
        self.assertNotIn(b'fixture-pass',result.stdout)
        return result
    def test_imap_rev2_dual_revision_and_raw_output_separation(self):
        message=b'Subject: rev2 fixture\r\n\r\nlocal rev2 body\r\n'
        with Peer(strict_imap_handler(allow_plaintext=True,message=message)) as peer:
            result=self.strict_imap(peer,setup='client.AllowPlaintext(True);',message=message)
        self.assertEqual(result.stdout,peer.imap_response_headers)
        self.assertNotIn(b'CAPABILITY',result.stdout);self.assertNotIn(b'ENABLED',result.stdout)
        self.assertNotIn(b'authenticated',result.stdout);self.assertNotIn(b'logged out',result.stdout)
        sequence=[event['event'] for event in peer.imap_events]
        self.assertLess(sequence.index('authenticated'),sequence.index('enable'))
        self.assertLess(sequence.index('enable'),sequence.index('select'))
        self.assertLess(sequence.index('select'),sequence.index('fetch'))
        self.assertEqual(peer.imap_connection_count,1)
    def test_imap_rev2_only_does_not_send_enable(self):
        message=b'rev2-only\r\n'
        with Peer(strict_imap_handler(allow_plaintext=True,revision='rev2',message=message)) as peer:
            result=self.strict_imap(peer,setup='client.AllowPlaintext(True);',message=message)
        self.assertEqual(result.stdout,peer.imap_response_headers)
        self.assertNotIn('enable',[event['event'] for event in peer.imap_events])
    def test_imap_rev2_raw_esearch_results(self):
        command='UID SEARCH RETURN (ALL COUNT) ALL'
        for data in (b'UID ALL 7,9:11 COUNT 4',b'UID COUNT 0',b'UID COUNT 2 ALL 9,7'):
            with self.subTest(response=data):
                with Peer(strict_imap_handler(allow_plaintext=True,esearch=data,
                                              expected_command=command.encode())) as peer:
                    result=self.strict_imap(peer,setup='client.AllowPlaintext(True);',command=command)
                self.assertEqual(result.stdout,peer.imap_operation_body+b'::HEADERS::\n'+peer.imap_response_headers)
                self.assertIn(b'* ESEARCH (TAG "',peer.imap_operation_body)
                self.assertIn(b' UID ',peer.imap_operation_body)
    def test_imap_rev2_absent_or_replaced_capability_snapshot(self):
        cases=[
            ({'revision':'rev1'},21),
            ({'capability_lines':()},8),
            ({'capability_lines':(b'* CAPABILITY IMAP4rev1 IMAP4rev2\r\n',
                                  b'* CAPABILITY IMAP4rev1\r\n')},21),
            ({'capability_lines':(b'* OK [CAPABILITY IMAP4rev2] text\r\n',)},8),
        ]
        for options,code in cases:
            with self.subTest(options=options):
                with Peer(strict_imap_handler(allow_plaintext=True,expect_abort_after='capability',**options)) as peer:
                    self.strict_imap_failure(peer,code)
                self.assertFalse(any(event['event'] in {'enable','select','fetch'} for event in peer.imap_events))
    def test_imap_rev2_missing_or_wrong_enabling_confirmation(self):
        for lines in ((),(b'* ENABLED\r\n',),(b'* ENABLED X-OTHER\r\n',),(b'* ENABLED IMAP4rev2x\r\n',)):
            with self.subTest(lines=lines):
                with Peer(strict_imap_handler(allow_plaintext=True,enabled_lines=lines,
                                              expect_abort_after='enable')) as peer:
                    result=self.strict_imap_failure(peer,8)
                self.assertIn(b'enabling was not confirmed',result.stdout)
                self.assertFalse(any(event['event'] in {'select','fetch'} for event in peer.imap_events))
    def test_imap_rev2_malformed_control_completion_and_literals(self):
        cases=[
            ({'capability_result':b'OKAY invalid'},'capability'),
            ({'enable_result':b'OKAY invalid'},'enable'),
            ({'capability_result':b'OK'},'capability'),
            ({'capability_lines':(b'+ unexpected continuation\r\n',)},'capability'),
            ({'capability_lines':(b'* X-DATA {5}\r\n* CAPABILITY IMAP4rev2\r\n',)},'capability'),
            ({'capability_lines':(b'* X-DATA ~{5}\r\n* CAPABILITY IMAP4rev2\r\n',)},'capability'),
            ({'capability_lines':(b'* CAPABILITY IMAP4rev2 ]INVALID\r\n',)},'capability'),
        ]
        for options,phase in cases:
            with self.subTest(options=options):
                with Peer(strict_imap_handler(allow_plaintext=True,expect_abort_after=phase,**options)) as peer:
                    self.strict_imap_failure(peer,8)
                self.assertFalse(any(event['event'] in {'select','fetch'} for event in peer.imap_events))
    def test_imap_rev2_provider_rejection_preserves_failure(self):
        with Peer(strict_imap_handler(allow_plaintext=True,enable_result=b'NO denied',
                                      enabled_lines=(),expect_abort_after='enable')) as peer:
            self.strict_imap_failure(peer,21)
        self.assertFalse(any(event['event'] in {'select','fetch'} for event in peer.imap_events))
    def test_imap_rev2_control_buffer_bound_discards_output(self):
        large=b'* CAPABILITY IMAP4rev2 X-'+b'x'*1400+b'\r\n'
        with Peer(strict_imap_handler(allow_plaintext=True,capability_lines=(large,),
                                      expect_abort_after='capability')) as peer:
            result=self.strict_imap_failure(peer,23,
                setup='client.AllowPlaintext(True);client.Limits(500,2000,1024,1024);')
        self.assertIn(b'buffer limit',result.stdout)
        self.assertFalse(any(event['event'] in {'select','fetch'} for event in peer.imap_events))
    def test_imap_rev2_body_bound_discards_output(self):
        with Peer(strict_imap_handler(allow_plaintext=True,message=b'x'*64,
                                      expect_abort_after='operation')) as peer:
            self.strict_imap_failure(peer,23,
                setup='client.AllowPlaintext(True);client.Limits(500,2000,8,65536);')
        self.assertTrue(any(event['event']=='fetch' for event in peer.imap_events))
    def test_imap_rev2_default_query_rejected_before_connect(self):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
            listener.bind(('127.0.0.1',0));listener.listen(1);port=listener.getsockname()[1]
            self.client('IMAPClient',
                f'client.RequireRev2(True);client.Fetch("imap://127.0.0.1:{port}/INBOX?ALL");',
                code=1,error='DEFAULT URL-query search')
            listener.setblocking(False)
            with self.assertRaises(BlockingIOError):listener.accept()
    def test_imap_rev2_encoded_question_mark_is_mailbox_data(self):
        message=b'encoded mailbox\r\n'
        with Peer(strict_imap_handler(allow_plaintext=True,message=message)) as peer:
            result=self.client('IMAPClient',
                'client.RequireRev2(True);client.AllowPlaintext(True);'
                'client.Credentials("fixture-user","fixture-pass");'
                f'If(client.Fetch("imap://127.0.0.1:{peer.port}/INBOX%3Fmail/;UID=7")!=0){{'
                'cmotive_sys_io_print(client.ErrorText());Return 1;}'+self.verify_body(message)+'client.Close();')
        self.assertEqual(result.stdout,b'')
        self.assertTrue(any(b'INBOX?mail' in row for row in peer.transcript))
    def test_imap_rev2_false_retains_legacy_rev1_path(self):
        with Peer(imap_handler()) as peer:
            self.imap(peer,setup='client.RequireRev2(True);client.RequireRev2(False);client.AllowPlaintext(True);')
        self.assertFalse(any(b'ENABLE ' in row for row in peer.transcript))
    def test_imap_rev2_failure_then_legacy_result_clears_local_error(self):
        with Peer(strict_imap_handler(allow_plaintext=True,revision='rev1',
                                      expect_abort_after='capability')) as strict_peer:
            with Peer(imap_handler()) as legacy_peer:
                self.client('IMAPClient',
                    'client.RequireRev2(True);client.AllowPlaintext(True);'
                    'client.Credentials("fixture-user","fixture-pass");'
                    f'If(client.Fetch("imap://127.0.0.1:{strict_peer.port}/INBOX/;UID=7")!=-21){{Return 1;}}'
                    'client.RequireRev2(False);client.Credentials("fixture","test-password");'
                    f'If(client.Fetch("imap://127.0.0.1:{legacy_peer.port}/INBOX/;UID=7")!=0||client.ErrorCode()!=0){{Return 2;}}'
                    +self.verify_body(b'Subject: fixture\r\n\r\nlocal body\r\n')+
                    'cmotive_sys_io_print(client.ErrorText());client.Close();')
    def test_imap_rev2_previous_success_does_not_authorize_next_call(self):
        first=b'first operation\r\n'
        with Peer(strict_imap_handler(allow_plaintext=True,message=first)) as first_peer:
            with Peer(strict_imap_handler(allow_plaintext=True,revision='rev1',
                                          expect_abort_after='capability')) as second_peer:
                self.client('IMAPClient',
                    'client.RequireRev2(True);client.AllowPlaintext(True);'
                    'client.Credentials("fixture-user","fixture-pass");'
                    f'If(client.Fetch("imap://127.0.0.1:{first_peer.port}/INBOX/;UID=7")!=0){{Return 1;}}'
                    +self.verify_body(first)+
                    f'If(client.Fetch("imap://127.0.0.1:{second_peer.port}/INBOX/;UID=7")!=-21||'
                    'client.ErrorCode()!=21||client.BodySize()!=0){Return 2;}'
                    'cmotive_sys_io_print(client.ResponseHeaders());client.Close();')
        self.assertTrue(any(event['event']=='fetch' for event in first_peer.imap_events))
        self.assertFalse(any(event['event'] in {'enable','select','fetch'} for event in second_peer.imap_events))
    def test_imap_rev2_wrong_protocol_configuration_halts(self):
        self.run_source('Int32 main(){h:Void*=cmotive_sys_transfer_new(1);'
                        'cmotive_sys_transfer_imap_rev2(h,1);Return 0;}',
                        code=1,error='only on IMAP clients')
    def test_imap_rev2_verified_implicit_tls_with_sasl_plain(self):
        message=b'implicit TLS rev2\r\n'
        with Peer(strict_imap_handler(message=message),tls=tls_context(self.certs)) as peer:
            result=self.strict_imap(peer,scheme='imaps',setup=f'client.CAFile({quote(self.certs["ca"])});',message=message)
        self.assertEqual(result.stdout,peer.imap_response_headers)
        auth=[event for event in peer.imap_events if event['event']=='authenticate_plain']
        self.assertEqual(len(auth),1);self.assertTrue(auth[0]['tls'])
    def test_imap_rev2_verified_starttls_and_postauth_order(self):
        message=b'STARTTLS rev2\r\n'
        with Peer(strict_imap_handler(starttls=tls_context(self.certs),message=message)) as peer:
            result=self.strict_imap(peer,setup=f'client.CAFile({quote(self.certs["ca"])});',message=message)
        self.assertEqual(result.stdout,peer.imap_response_headers)
        sequence=[event['event'] for event in peer.imap_events]
        self.assertLess(sequence.index('tls_established'),sequence.index('authenticate_plain'))
        self.assertLess(sequence.index('authenticated'),sequence.index('enable'))
        caps=[event for event in peer.imap_events if event['event']=='capability']
        self.assertTrue(any(not event['authenticated'] and not event['tls'] for event in caps))
        self.assertTrue(any(not event['authenticated'] and event['tls'] for event in caps))
        self.assertTrue(any(event['authenticated'] and event['tls'] for event in caps))
    def test_imap_rev2_required_starttls_failure_has_no_authentication(self):
        with Peer(strict_imap_handler(starttls=tls_context(self.certs),reject_starttls=True)) as peer:
            self.strict_imap_failure(peer,64,setup=f'client.CAFile({quote(self.certs["ca"])});')
        self.assertFalse(any(event['event'] in {'authenticate_plain','enable','select','fetch'} for event in peer.imap_events))
    def test_imap_rev2_untrusted_implicit_tls_has_no_commands(self):
        with Peer(strict_imap_handler(expect_abort_after='greeting'),tls=tls_context(self.certs),
                  tolerate_tls_failure=True) as peer:
            self.strict_imap_failure(peer,60,setup='',scheme='imaps')
        self.assertEqual(peer.transcript,[])
    def test_imap_rev2_header_free_export(self):
        message=b'linked rev2\r\n'
        with Peer(strict_imap_handler(allow_plaintext=True,message=message)) as peer:
            result=self.strict_imap(peer,setup='client.AllowPlaintext(True);',message=message,header_free=True)
        self.assertEqual(result.stdout,peer.imap_response_headers)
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


class NativeIMAPRev2(unittest.TestCase):
    """Candidate native adapter/parser cases; provider DSOs stay ordinary builds."""
    @classmethod
    def setUpClass(cls):
        cls.temporary=tempfile.TemporaryDirectory(prefix='cmotive-imap-rev2-native-')
        cls.directory=Path(cls.temporary.name);cls.binaries={}
    @classmethod
    def tearDownClass(cls):cls.temporary.cleanup()
    def native_binary(self,mode='ordinary'):
        if mode in self.binaries:return self.binaries[mode]
        sys.path.insert(0,str(ROOT/'tools'))
        import network_build
        binary=self.directory/('imap-rev2-'+mode)
        command=['cc','-std=c11','-O1','-g','-Isrc','-Wall','-Wextra','-Wpedantic','-Werror']
        if mode=='asan-ubsan':
            command+=['-fsanitize=address,undefined','-fno-sanitize-recover=all','-fno-omit-frame-pointer']
        if mode!='disabled':command+=network_build.compile_flags(ROOT)
        extensions=[name for name in network_build.extension_sources(ROOT) if name!='src/host_transfer.c']
        command+=['tests/test_imap_rev2.c','src/host_services.c', 'src/host_extended.c', 'src/extended80.c', 'src/extended80_parse.c', 'src/extended80_decimal.c', 'src/extended80_hex.c','src/platform.c',*extensions]
        if mode!='disabled':command+=network_build.link_flags(ROOT)
        command+=['-lm','-pthread','-o',str(binary)]
        result=subprocess.run(command,cwd=ROOT,capture_output=True,timeout=180)
        self.assertEqual(result.returncode,0,(result.stdout+result.stderr).decode(errors='replace'))
        self.binaries[mode]=binary;return binary
    def environment(self):
        return dict(os.environ,ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',
                    UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
    def native_contracts(self,mode):
        result=subprocess.run([str(self.native_binary(mode))],cwd=ROOT,env=self.environment(),
                              capture_output=True,timeout=30)
        output=(result.stdout+result.stderr).decode(errors='replace')
        self.assertEqual(result.returncode,0,output)
        match=re.fullmatch(r'IMAP rev2 native: ([1-9][0-9]*) checks passed\n',result.stdout.decode('ascii'))
        self.assertIsNotNone(match,output);self.assertEqual(result.stderr,b'')
        if mode=='disabled':self.assertEqual(int(match.group(1)),7)
        else:self.assertGreater(int(match.group(1)),100,'enabled harness must execute parser/owner contracts')
        print(f'IMAP rev2 native {mode}: {match.group(1)} checks passed',flush=True)
    def test_native_parser_ordinary(self):self.native_contracts('ordinary')
    def test_native_parser_asan_ubsan(self):self.native_contracts('asan-ubsan')
    def test_native_disabled_profile(self):self.native_contracts('disabled')
    def phases(self,peer,mode,barrier,events=None):
        argv=[str(self.native_binary(mode)),'--phases',f'imap://127.0.0.1:{peer.port}/INBOX/;UID=7',
              'DEFAULT','1','',barrier]
        process=subprocess.Popen(argv,cwd=ROOT,env=self.environment(),stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        deadline=time.monotonic()+8;records=[];pending=b'';received=0
        selector=selectors.DefaultSelector();selector.register(process.stdout,selectors.EVENT_READ)
        os.set_blocking(process.stdout.fileno(),False)
        try:
            while selector.get_map():
                left=deadline-time.monotonic()
                self.assertGreater(left,0,'native IMAP phase harness deadline')
                ready=selector.select(left);self.assertTrue(ready,'native IMAP output deadline')
                part=os.read(process.stdout.fileno(),65536)
                if not part:
                    selector.unregister(process.stdout);break
                received+=len(part);self.assertLessEqual(received,262144,'native IMAP output bound')
                pending+=part
                while b'\n' in pending:
                    line,pending=pending.split(b'\n',1)
                    record=json.loads(line);records.append(record)
                    if record.get('event')=='barrier':
                        self.assertIsNotNone(events)
                        reached,release=events
                        self.assertTrue(reached.wait(max(0,deadline-time.monotonic())))
                        release.set()
                        self.assertTrue(peer.imap_disconnected.wait(max(0,deadline-time.monotonic())))
                        process.stdin.write(b'G');process.stdin.flush()
            self.assertEqual(pending,b'')
            process.wait(timeout=max(.1,deadline-time.monotonic()))
            errors=process.stderr.read(65536)
            self.assertEqual(errors,b'',errors.decode(errors='replace'))
            results=[row for row in records if row.get('event')=='result']
            self.assertEqual(len(results),1,records)
            return process.returncode,records,results[0]
        finally:
            selector.close()
            if process.poll() is None:process.kill();process.wait(timeout=3)
            for stream in (process.stdin,process.stdout,process.stderr):
                if stream:stream.close()
    def test_native_stable_phase_engine_and_pin(self):
        for mode in ('ordinary','asan-ubsan'):
            with self.subTest(mode=mode):
                self.native_binary(mode)
                with Peer(strict_imap_handler(allow_plaintext=True)) as peer:
                    code,records,result=self.phases(peer,mode,'none')
                self.assertEqual(code,0,records);self.assertEqual(result['error_code'],0)
                phases=[row for row in records if row.get('event')=='phase']
                self.assertEqual([row['phase'] for row in phases],['capability','enable','operation'])
                self.assertEqual(len({row['pin'] for row in phases}),1)
                self.assertTrue(all(row['pin']>=0 and row['accepted']==1 for row in phases))
                self.assertEqual(bytes.fromhex(result['body_hex']),peer.imap_operation_body)
                self.assertEqual(bytes.fromhex(result['headers_hex']),peer.imap_response_headers)
    def test_native_reconnect_is_rejected_between_phases(self):
        for mode in ('ordinary','asan-ubsan'):
            for phase in ('capability','enable'):
                with self.subTest(mode=mode,phase=phase):
                    self.native_binary(mode);reached,release=threading.Event(),threading.Event()
                    handler=strict_imap_handler(allow_plaintext=True,barriers={phase:(reached,release)},
                                                disconnect_after=phase)
                    with Peer(handler) as peer:
                        code,records,result=self.phases(peer,mode,phase,(reached,release))
                    self.assertEqual(code,42,records);self.assertEqual(result['return'],-42)
                    self.assertEqual(result['error_code'],42)
                    self.assertEqual(result['body_hex'],'');self.assertEqual(result['headers_hex'],'')
                    self.assertIn(b'connection changed',bytes.fromhex(result['diagnostic_hex']))
                    self.assertEqual(peer.imap_connection_count,2)
                    self.assertFalse(any(event['event'] in {'select','fetch'} for event in peer.imap_events))
                    second=[event['event'] for event in peer.imap_events if event['connection']==2]
                    self.assertIn('authenticated',second)
                    self.assertNotIn('enable',second)
    def test_native_expired_budget_starts_no_further_phase(self):
        for mode in ('ordinary','asan-ubsan'):
            with self.subTest(mode=mode):
                self.native_binary(mode)
                with Peer(strict_imap_handler(allow_plaintext=True,expect_abort_after='capability')) as peer:
                    code,records,result=self.phases(peer,mode,'expire-after-capability')
                self.assertEqual(code,28,records);self.assertEqual(result['return'],-28)
                self.assertEqual(result['body_hex'],'');self.assertEqual(result['headers_hex'],'')
                self.assertTrue(any(row['event']=='budget_expired' for row in records))
                self.assertFalse(any(event['event'] in {'enable','select','fetch'} for event in peer.imap_events))
    def test_native_same_phase_reentry_preserves_first_failure(self):
        for mode in ('ordinary','asan-ubsan'):
            with self.subTest(mode=mode):
                self.native_binary(mode)
                with Peer(strict_imap_handler(allow_plaintext=True,expect_abort_after='capability')) as peer:
                    code,records,result=self.phases(peer,mode,'reenter-after-capability')
                self.assertEqual(code,42,records);self.assertEqual(result['return'],-42)
                self.assertIn(b'phase replay was refused',bytes.fromhex(result['diagnostic_hex']))
                self.assertEqual(result['body_hex'],'');self.assertEqual(result['headers_hex'],'')
                self.assertFalse(any(event['event'] in {'enable','select','fetch'} for event in peer.imap_events))


if __name__=='__main__':unittest.main(verbosity=2)
