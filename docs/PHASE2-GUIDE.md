# CMotive interpreter phase two

Version 0.9.1-dev, module ABI 7, EXZ container format 2.

This phase starts from the preserved 0.8.0-dev interpreter checkpoint and the
iteration-43 CMotiveAndObjective standard library. It adds implemented backend
APIs and an Apache module. The current validation report and readiness record
identify what was actually executed. The release remains a development build
until the substantive production gates pass; an API inventory is not a test
result.

## Build and run

The complete source package retains pinned upstream archives and licenses.
Downloads happen only through explicit build commands. Running a CMotive
application never fetches or compiles a dependency.

On Linux x86_64, with a C compiler, a C++17 compiler, GNU make, Perl, Python
3.12 or newer, unzip, and the system liblzma runtime:

```sh
# Needed only when a pinned source/build-tool archive is absent:
python3 3rd_party/build.py --fetch-only

# Build the actual Parrot runtime, private providers, commands and libraries:
sh tools/bootstrap.sh
sh tools/build_examples.sh

# Compile a header-free application against the interpreted system library:
bin/CMotiveBCC examples/phase2-backend-demo.CMOT \
    --link stdlib/Sys.exz -o examples/phase2-backend-demo.exz
bin/CMotive examples/phase2-backend-demo.exz -- backend-example.log
```

The example parses XML, matches a regular expression, normalizes decomposed
UTF-8 to NFC, and writes log records to the requested file. The checked-in
source uses the required first/last-line markers and ordinary typed CMotive
declarations. Keep the entire runtime tree together when moving it, including
the private shared libraries and ICU data.

The external build recipe currently targets Linux x86_64. CMake presets for
other platforms are retained, but a Linux provider SDK does not qualify or
replace a native Windows, macOS, ARM32 or ARM64 build.

## Network protocols

| Surface | Implemented role and boundary |
| --- | --- |
| `Sys::Network::HTTPClient` | HTTP/HTTPS requests, binary upload/download, response status/headers, bounded redirects and buffers, and explicit HTTP/1.x, HTTP/2 or HTTP/3 negotiation. |
| `SMTPClient`, `POP3Client` | Mail submission/retrieval with implicit TLS or required STARTTLS; plaintext is an explicit choice. Validation uses local peers and dummy accounts. |
| `IMAPClient` | Existing retrieval/command operations plus opt-in `RequireRev2(True)`. Capability/activation checks keep the following operation on the selected connection. |
| `TelnetClient` | Bounded Telnet exchange. Telnet itself does not supply TLS confidentiality. |
| `Sys::SSH` | SSHv2 sessions/channels, server-key verification, authentication and bounded channel I/O through libssh. |
| `Sys::SNMP` | Numeric-OID v1/v2c and v3 authenticated/encrypted client operations and typed responses through Net-SNMP. |
| `Sys::TLS` | Verified TLS 1.2/1.3 connections, listeners and binary I/O. Obsolete SSL versions are not enabled. |
| `Sys::QUIC` | Native QUIC connections, listeners and explicit streams. This API is separate from HTTP/3. |

The exact limits and operations are described in [NETWORK-CLIENTS.md](NETWORK-CLIENTS.md),
[SSH-SNMP.md](SSH-SNMP.md), and [TLS-QUIC.md](TLS-QUIC.md). Existing owning wrappers
remain `NonCopyable`; borrow an existing owner through a typed pointer.

### IMAP4rev2

The curl provider contains a reviewed local patch that discards stale
capabilities after STARTTLS and obtains current capabilities before selecting
authentication. The CMotive `RequireRev2` setting separately checks the
authenticated server capability/activation path. They solve different parts of
the protocol exchange.

RFC 9051 is the IMAP4rev2 reference. The bounded API and its controlled peers
do not establish complete RFC conformance. Wider typed operations, APPEND,
IDLE, UTF-8 mailbox behavior, cancellation and broader interoperability retain
their separate requirements. The provider's public-API capability tests are
preserved under `tests/provider_imap/`; their receipt is independent of the
CMotive EXZ tests. A provider being compiled successfully is not protocol proof.

## Backend library additions

| Module | API | Limits and error behavior |
| --- | --- | --- |
| `Sys::XML` | `Reader`, immutable `Document` metadata | UTF-8 XML 1.0 from counted memory; namespace-aware events, attributes and root metadata. External resources and DTDs are disabled. No file/URL parser, XPath or serialization is implied. |
| `Sys::Regex` | `RegexPattern`, `RegexMatch` | PCRE2 8-bit matching with explicit Unicode/binary modes, counted bytes, independent capture snapshots and match/depth/heap/allocation limits. No JIT or user native callback execution. |
| `Sys::Unicode` | `Unicode` | Strict UTF-8 validation, NFC/NFD/NFKC/NFKD, case folding, explicit-locale casing and provider/data versions. No ambient process-locale mutation. |
| `Sys::Logging` | `Logger`, package functions | Level filtering, file or console destination, flush, checked write failures and retained error codes. |
| `Sys::IO` | `IStream.ReadBytes`, `OStream.WriteBytes` | Counted binary input/output preserving embedded NUL bytes, with managed buffer checks and actual I/O results. |

XML uses libxml2 2.15.4; regex uses PCRE2 10.49; Unicode uses ICU 79.1. The
providers are external shared libraries compiled from retained sources. The
runtime checks their expected profiles. ICU's C API is used by the adapter;
its own build requires C++17. The documented adapter limits do not claim to
bound all provider-internal memory or total process RSS.

The existing JSON/token, CSV, UTF8/UTF16/UTF32, Base64/hex, URL/form/cookie,
HTML-escaping, cryptographic random/hash/HMAC/key-derivation, compression,
SQLite, dates and collection APIs remain available. The Python 3.15.0 and
PHP 8.2.0 request guides the capability selection. Python/PHP runtimes are not
embedded, and their entire libraries or coercion semantics are not claimed.
See [PYTHON-PHP-BACKEND-MAP.md](PYTHON-PHP-BACKEND-MAP.md).

## Logging and call stacks

All `Logger` values in one interpreter use that interpreter's private sink.
New interpreters begin with their diagnostic stream, normally stderr. Use
`SetConsole(1)` for stdout, `SetConsole(2)` for stderr, or `SetFile(path, append)`
for a file. Destination selection and `Flush()` return zero on success and
negative on an I/O failure; `LastError()` exposes the retained host error.
Opening a replacement file must succeed before the existing sink is closed.

```text
logger : Sys::Logging::Logger;
If(logger.SetFile("application.log", True)!=0) { Return 1; }
If(logger.info("request completed")<0) { Return 2; }
If(logger.Flush()!=0) { Return 3; }
```

Unhandled runtime failures retain their message and append a bounded call stack
retrieved through the Parrot embedding API. Exception objects remain rooted
while diagnostic strings are exported. These are actual runtime function/frame
locations. They are not a complete original-source debugger, and generated
PIR/PBC locations must not be described as original CMotive source lines.
Truncated stacks carry a truncation marker. Normal program exit status retains
its ordinary meaning.

Logging to the same file from several unrelated interpreter processes does not
create a centralized log-rotation or transaction service. Apache records child
diagnostics in its server error log; request stdout remains the response body.

## Apache 2 backend

The Apache module handles requests in a threaded MPM and invokes the configured
CMotive runtime as a separate child for each request. Input, output, diagnostic
buffers, execution limits and process ownership belong to the request. There
is no shell command construction and no shared interpreter state between
requests.

This architecture provides parallel request service with isolation. It incurs
process-start cost on each request. It is not direct in-process embedding or a
persistent interpreter pool. Apache threads and CMotive's cooperative managed
tasks are separate concurrency mechanisms. Native parallel callbacks within
one Parrot interpreter remain a distinct production requirement.

Build/setup directives, supported request/response details and exact limits are
in [apache/README.md](../apache/README.md). Only executed module/MPM results in
the validation report establish which server profile was tested.

`examples/apache-echo.CMOT` is a header-free binary request handler. The normal
example build compiles it against `Sys.exz`. Install its generated `.exz` under
the explicitly configured handler directory; its request body arrives on stdin
and its response uses the documented header/body format. The complete metadata
envelope is available through the separate sealed descriptor described in the
Apache guide, keeping request values out of the process command line.

## Standard and C-like libraries

`CMotiveAndObjective.exz` retains the iteration-43 implemented core: 43 headers,
36 public classes and 227 public methods. The original archive is preserved at
`vendor/cmotive-standard-library-iteration43-source.zip`. The interpreter's
`NonCopyable` annotations for three existing owning containers are recorded in
the corrected `stdlib/SOURCE-PROVENANCE.json`; their method bodies were retained.

`Sys.exz` includes the original compatible C-like APIs for streams/formatted
output, binary files, filesystem, byte/wide strings, memory operations, character
tests, numeric conversion, math, sockets, exceptions and logging. `SysSTL.exz`
retains the generic and typed collection interfaces. Managed-buffer and
ownership semantics apply; these APIs do not expose unrestricted native C
pointers or arbitrary C varargs.

The inherited 174-module Phobos reference is an inventory of partly implemented
and deferred work, not 174 complete CMotive modules. Full original-language,
standard-library and platform parity remain explicitly tracked in
[PRODUCTION-FOLLOWUP.md](PRODUCTION-FOLLOWUP.md).

## Validation and continuation

Tests exercise actual C adapters and CMotive source-to-EXZ-to-Parrot execution.
Provider tests, protocol fixtures, Apache requests, runtime diagnostics,
standard-library replay and native installation tests have separate evidence.
Synthetic receipt-integrity tests verify the release machinery; they cannot
stand in for functional execution.

The preserved interrupted phase-one race run remains an unresolved historical
failure. A new bounded diagnostic retains the fixture, command arguments,
60-second compiler limit, 30-second VM limit, immediate traceback and process
output. A new-host diagnostic success does not retroactively change the old
run or establish a full race-qualification pass.

`PRODUCTION-READINESS.json`, `VERIFICATION.md` and the saved continuation record
identify remaining blockers and exact saved checkpoint identities. Missing
platforms, unavailable detectors and partial runs remain visible. Scheduled
continuation avoids a live activity lease and resumes from the latest saved
checkpoint after it expires.

## Primary reference documentation

- [IMAP4rev2, RFC 9051](https://www.rfc-editor.org/rfc/rfc9051.html)
- [Apache threaded-module requirements](https://httpd.apache.org/docs/2.4/developer/thread_safety.html)
- [Python 3.15 standard library](https://docs.python.org/3.15/library/index.html)
- [PHP function reference](https://www.php.net/manual/en/funcref.php)
- [libcurl threading](https://curl.se/libcurl/c/threadsafe.html)
- [libxml2 parser API](https://gnome.pages.gitlab.gnome.org/libxml2/html/parser_8h.html)
- [PCRE2 documentation](https://www.pcre2.org/current/doc/html/)
- [ICU build documentation](https://unicode-org.github.io/icu/userguide/icu4c/build.html)
