# Network clients in the interpreter edition

Version 0.8.0-dev adds class-based clients in `Sys::Network`. Their implementation
uses a private libcurl compiled from the pinned source release. This document
states the API contract; executed qualification is recorded separately.

```cmotive
#####CMotive
Plugin Sys::Network;
Int32 main () {
    client : HTTPClient;
    client.Limits(5000, 30000, 1048576, 65536);
    // For a deployment with a private CA: client.CAFile("deployment-ca.pem");
    result : Int32 = client.Get("https://example.test/resource");
    If (result != 0) { Return 1; }
    If (client.Status() != 200) { Return 2; }
    bytes : Char[4096];
    count : Int32 = client.ReadBody(bytes, 0, 4096);
    client.Close();
    Return 0;
}
#####CMotive-End
```

The example hostname is illustrative and is never used by the test suite.
The suite binds every server to loopback and never submits mail externally.

## Public classes

| Class | Operations beyond common configuration/results |
|---|---|
| `Network` | `Capabilities()` returns the actual loaded libcurl/backend version string. |
| `HTTPClient` | `Get`, `Head`, `Request(method,url,bytes,count)`, `HTTPVersion`, `NegotiatedHTTP`, `Redirects`, `AddHeader`, `ClearHeaders`. |
| `SMTPClient` | `Sender`, repeated `Recipient`, `ClearRecipients`, `Send(url,messageBytes,count)`, `AllowPlaintext`. |
| `POP3Client` | URL-selected `Fetch`, explicit `Command`, `AllowPlaintext`. |
| `IMAPClient` | URL-selected `Fetch`, explicit `Command`, `AllowPlaintext`. |
| `TelnetClient` | `Exchange(url,inputBytes,count)` performs Telnet negotiation and a bounded byte exchange until peer closure/deadline. |

Every owning client has `Close`, `IsOpen`, `Limits(connectMs,totalMs,bodyBytes,headerBytes)`,
`Credentials(user,password)`, `CAFile(path)`, `Status`, `ErrorCode`, `ErrorText`,
`EffectiveURL`, `BodySize`, `ReadBody(buffer,offset,count)`, and `ResponseHeaders`.
A default constructor creates the resource; the destructor closes it. Explicit
`Close` on the same object is idempotent. These owning clients are
`NonCopyable`: the compiler rejects copies, assignments and by-value calls that
would duplicate ownership. Share an existing owner through a pointer. Explicit
misuse of a closed low-level handle still fails validation. Handles are opaque, interpreter-owned, never OS descriptors or
external-library pointers. New extension identifiers are distinct across live
and destroyed interpreter contexts until the finite identifier space is exhausted.

## Results, bounds and error behavior

`Get`, `Head`, `Request`, `Send`, `Fetch`, `Command`, and `Exchange` return zero
for a completed transfer and a negative libcurl error code for a transport or
protocol failure. HTTP error statuses such as 404 are successful transfers;
inspect `Status()` separately. Malformed arguments, wrong resource kinds,
closed handles and invalid bounds halt the managed operation with a diagnostic.
Normal network failure preserves its code and generic message, sets `LastError`,
and discards partial body/header output. These diagnostics do not echo credentials.

Body data is binary. `BodySize()` and `ReadBody` use explicit byte counts, retain
embedded NULs, and do not append a terminator to the destination. Reading at the
end returns zero; offsets beyond the response fail. `ResponseHeaders()` is a
snapshot of the raw bounded header blocks, preserving repeated fields and interim
responses. Use the separate `Sys::Web` header facilities when constructing fields.
No returned string aliases a transient libcurl allocation.

Default limits are 5 seconds for connection, 30 seconds total, 1 MiB response
body and 64 KiB response headers. Configurable connection deadlines are 1–60,000ms,
total deadlines are at least the connection deadline and at most 300,000ms;
body/header bounds cannot exceed the stated hard limits. Upload buffers are also
bounded by the managed 1 MiB limit. Request headers are limited to 256 fields and
64 KiB; SMTP envelopes to 100 recipients. URL length is at most 8 KiB. Allocation
or configured-limit failures never report a successful partial transfer.

Clients currently perform synchronous operations. They block the calling
interpreter until completion or error; libcurl's multi-interface/event-loop
integration is a remaining feature. These APIs are clients; they do not implement
an HTTP application server or gateway deployment framework.

## HTTP and transport policy

HTTP methods are GET, HEAD, POST, PUT, PATCH, DELETE and OPTIONS. GET/HEAD uploads
are rejected. Header names use ASCII token syntax and values reject CR/LF/NUL and
other disallowed controls. URL credentials are rejected; credentials use their
separate configuration method. Client types enforce scheme allowlists. HTTP
cannot load files, mail cannot become an HTTP transfer, and redirects cannot
switch to unrelated protocols. Redirect following is disabled by default and
can be enabled with a maximum of ten hops. HTTPS redirects retain HTTPS even
when the original scheme uses uppercase letters. Ambient proxy variables are
not used by this profile; an explicit proxy API is not yet exposed.

TLS peer-chain and hostname verification are mandatory. `CAFile` supplies an
explicit trust bundle; an empty value uses the build's normal system trust paths.
The minimum enabled TLS version is 1.2; legacy SSLv3/TLS1.0/TLS1.1 are not enabled.
`HTTPVersion(0)` negotiates automatically, 10 and 11 select HTTP/1.0 and HTTP/1.1,
2 requests HTTP/2 prior knowledge/ALPN, and 3 requires HTTP/3 without a downgrade.
`NegotiatedHTTP()` reports 10, 11, 2 or 3. The tests assert the actual negotiated
protocol, so a fallback does not count as HTTP/2 or HTTP/3 evidence.

The HTTP/3 backend is libcurl + ngtcp2 + nghttp3 + OpenSSL. General QUIC connections
and streams are separate classes in `Sys::QUIC`; an HTTP/3 exchange does not
qualify that transport API.

## Mail and Telnet scope

SMTP, POP3 and IMAP require TLS by default: the implicit-TLS schemes are
`smtps`, `pop3s`, and `imaps`; plain schemes request mandatory STARTTLS/STLS.
A server that cannot provide the required upgrade causes failure. Legacy
cleartext operation requires `AllowPlaintext(True)` explicitly. The loopback
fixtures exercise that option solely for protocol interoperability tests.

SMTP accepts a separate envelope and message bytes. It does not invent an email
message from fields; MIME composition is a separate future API. Envelope values
must be bounded ASCII mailbox strings without controls, spaces or angle brackets.
An empty sender permits the protocol's null reverse path. SMTP credentials are
optional and authentication mechanisms are negotiated by the linked backend;
mechanism-specific conformance has its own future tests.

POP3 URL paths select retrieval operations; explicit single-line commands are
also available. IMAP URL paths support selected-mailbox/UID retrieval, and
explicit commands allow tested operations such as UID SEARCH. Command strings
reject controls/newlines. The suite covers capability/login/select/UID retrieval
and search against controlled peers, including a peer advertising IMAP4rev2.
This is **not complete RFC9051 conformance**: UTF-8 mailbox behavior, literals,
flags/store/copy/move semantics, unsolicited responses, cancellation, and broad
real-server interoperability remain qualification work. IMAP sends no mail.

Telnet uses libcurl's actual IAC negotiation. The current API is one bounded
exchange, not a persistent terminal UI/session abstraction. General SSH channels
are provided independently by `Sys::SSH`; SCP/SFTP is not counted as general SSH.

## Primary technical references

- [libcurl protocol allowlists](https://curl.se/libcurl/c/CURLOPT_PROTOCOLS_STR.html)
- [HTTP version selection and HTTP/3-only mode](https://curl.se/libcurl/c/CURLOPT_HTTP_VERSION.html)
- [Mandatory mail TLS upgrades](https://curl.se/libcurl/c/CURLOPT_USE_SSL.html)
- [curl HTTP/3 backend build](https://curl.se/docs/http3.html)
- [IMAP4rev2, RFC9051](https://www.rfc-editor.org/rfc/rfc9051.html)
