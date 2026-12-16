# TLS and native QUIC transport

The `Sys::TLS` and `Sys::QUIC` interpreted headers expose owning classes
`TLSConnection`, `TLSListener`, `QUICConnection`, `QUICListener`, and
`QUICStream`. Their handle fields are private. `Close` and each destructor
release the owned resource. The intrinsic layer uses separately typed,
interpreter-owned transport handles. They use the pinned, source-built OpenSSL
3.5.10 library. The first qualified target for this packet is Linux x86-64;
builds without `CMOTIVE_HAVE_NETWORK` and the Windows implementation currently
return an explicit unavailable diagnostic. Building successfully on Linux is
not evidence of qualification on other platforms.

All five owning classes are `NonCopyable`. Compiler checks reject copies of an
existing connection, listener or stream, including copies through enclosing
values, arrays or by-value arguments. Use pointers when sharing access to the
same owner. Fresh construction and a fresh factory result retain single-owner
semantics. The property survives header-free library linking in module ABI 7;
see [NonCopyable semantics](NONCOPYABLE.md).

## Connection and authentication contract

`Connect(address, port, serverName, caFile, alpn, timeoutMs)` takes a numeric IPv4
or IPv6 network address and a separate certificate identity. `serverName` is
verified as a DNS name or IP subject alternative name; DNS names also supply
SNI. `caFile` must contain the trusted CA certificates in PEM format. There is
no certificate-verification bypass. TLS permits TLS 1.2 and TLS 1.3; obsolete
SSL and TLS 1.0/1.1 are excluded. QUIC uses TLS 1.3 as required by its protocol.

`Listen(address, port, certificateFile, keyFile, alpn)` opens a server endpoint.
A port of zero allocates an ephemeral port, obtainable with `LocalPort`.
`Accept(listener, timeoutMs)` returns a fully handshaken connection. The server
presents its certificate chain; this first API does **not** provide mutual TLS
client-certificate policy. Private-key files must be unencrypted PEM files;
applications protect their filesystem permissions.

ALPN is a single protocol identifier of at most 255 bytes. TLS permits an empty
identifier. QUIC requires a nonempty identifier. If an identifier is requested,
the handshake must negotiate that exact identifier. `ALPN(connection)` returns
the selected value. `Version(connection)` in TLS returns the negotiated TLS
version. Returned strings are managed snapshots.

Numeric endpoint addresses make the timeout contract explicit: these functions
perform no blocking DNS lookup. Hostname discovery belongs to the caller or the
higher-level transfer library. Scoped IPv6 address syntax is not supported in
this first packet.

## Bounded I/O and lifecycle

Timeouts are integer milliseconds in the inclusive range 1–300000. Each connect,
accept, read, write, stream-open, stream-accept and shutdown operation uses a
monotonic deadline. All sockets and QUIC objects are nonblocking internally.
QUIC readiness waits also honor the library's retransmission timer. Per-call
timeouts do not establish a lifetime budget for a connection, and synchronous
host calls occupy the calling interpreter until completion or timeout.

`Read(handle, buffer, count, timeoutMs)` and `Write(...)` operate on binary data,
including zero bytes, with a maximum of 1 MiB per call. The count must fit the
actual managed buffer. A read returns the number of bytes received, zero for a
clean EOF, or `-1` for an ordinary transport failure. Writes return the number of
bytes accepted, or `-1`. A failed write may have sent part of the requested data;
applications must not blindly replay it. Receiving an unexpected TCP EOF
without a TLS close notification is an error.

Class `Connect` and `Listen` methods return `False` on failure; `Accept` and
stream factories return `Null`. Intrinsic creation failures return a null
handle. Ordinary I/O failures return `-1`.
The shared host `LastError` contains a platform error code. Malformed bounds,
invalid deadlines, nonnumeric endpoints, stale handles and wrong handle types
halt the intrinsic call with a diagnostic. Handshake identity failures use an
access-denied error. The APIs never reveal native addresses or socket numbers.

TLS `Shutdown` performs the close-notification exchange within its deadline.
`Close` frees the resource owned by the receiver immediately. The intrinsic
`listener_close` closes a listener handle.
Closing a listener does not invalidate accepted TLS connections. Thread-local
SIGPIPE handling prevents disconnected TCP peers from terminating the process
without changing the application's global signal disposition.

## QUIC streams

The native QUIC API is an application transport, separate from HTTP/3 framing.
Use the transfer API's HTTP/3 mode for HTTP requests.

`OpenStream(connection, direction, timeoutMs)` creates an explicit stream;
direction zero is bidirectional and one is unidirectional. `AcceptStream`
returns a stream initiated by the peer. No implicit default stream is used.
`StreamId` returns the protocol stream ID. Read and write operations take a
stream handle, not a connection handle. `QUICStream.Finish` sends a normal FIN for
the sending half; the receiving half remains usable. `QUICStream.Close` releases the
stream. An unfinished stream can be reset when it is freed.

`Shutdown(connection, timeoutMs)` begins the QUIC closing procedure and waits
within the stated deadline. `Close` releases the application's connection
handle. Stream handles retain the underlying connection, and accepted
connections retain their listener. Consequently, closing parent handles before
children does not cause dangling pointers or prematurely close the shared UDP
socket. Interpreter teardown releases all remaining handles in any order.

Network activity must continue to advance while connections are in use. Calls
to read/write/accept/open/shutdown service QUIC events. `Tick(connection)` is
available while the application is otherwise idle. This first packet does not
add a background reactor, datagram extension, connection migration controls,
0-RTT API, resumption persistence, listener scheduling, congestion tuning,
mutual authentication, or cross-interpreter handle transfer. Servers that serve
many connections need their own scheduling policy around these synchronous
operations.

## Verification

`tests/test_tls_quic.c` exercises actual loopback TLS/QUIC exchanges against the
same native extension API and the real interpreter resource registry.
`tests/test_tls_quic.py` generates a private test CA and server credentials,
builds/runs the native fixture, and can run interpreted examples when the
integrated compiler is available. Test credentials are disposable local
fixtures; no test contacts a public TLS or QUIC service.

Required cases include binary payloads, ALPN, certificate identity rejection,
untrusted certificates, server accept deadlines, idle read deadlines, byte
bounds, wrong and stale resource types, QUIC stream FIN and direction, closing
parents while children remain in use, and interpreter cleanup. Evidence is the
actual recorded test output; this document alone does not assert a passing
release gate.

Upstream API references are retained in the exact source archive:
`doc/man3/SSL_new_listener.pod`, `SSL_new_stream.pod`,
`SSL_accept_stream.pod`, `SSL_stream_conclude.pod`,
`SSL_get_event_timeout.pod`, `SSL_get_rpoll_descriptor.pod`, and
`SSL_set1_initial_peer_addr.pod`. The public upstream documentation is available
at <https://docs.openssl.org/3.5/>.
