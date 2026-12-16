# Apache 2.4 backend

`mod_cmotive` is a native Apache module that serves compiled `.exz` applications.
Apache's **event and worker MPMs** handle simultaneous requests. Each request
starts its own CMotive interpreter process, with private standard input, standard
output, standard error, environment, application state, and resource handles.
The module buffers and validates a completed application response before Apache
sends it. This architecture does not establish concurrent embedding of several
Parrot master interpreters inside one process, nor does it provide a persistent
interpreter pool or mod_php's execution model.

The implementation currently targets **Linux with glibc 2.34 or newer**. It uses
`posix_spawn`, descriptor closing in the child, sealed anonymous request files,
and request-owned process groups. No shell command, global `chdir`, process-wide
stdio redirection, environment mutation, or Apache signal-handler replacement
is involved in a request. An application executes with the Apache worker's OS
identity. Process isolation here is an ownership boundary, not a sandbox for
untrusted programs.

## Build the external server SDK and module

First build the project's ordinary private network/backend SDK, including its
pinned PCRE2 provider. From the source root:

```sh
python3 apache/build_server.py --jobs 2
python3 tests/test_apache_backend.py
```

The recipe downloads release source archives into `3rd_party/apache/downloads`,
verifies their pinned SHA-256 digests, extracts into `3rd_party/apache/sources`,
and compiles into `3rd_party/apache/build`. It installs the server, development
files, modules, and shared libraries into `3rd_party/apache/install`. Libraries
remain external, with their own source and licenses. No dependency is downloaded
while serving a request. `--offline` requires the exact archived source bytes;
`--from-component` resumes a recorded build and identifies earlier installed
components as reused in the new receipt.

| Component | Pinned release | Purpose |
| --- | --- | --- |
| Apache HTTP Server | 2.4.72 | Native module host; event and worker MPMs |
| APR | 1.7.6 | Apache portable runtime |
| APR-util | 1.6.6 | Apache utility library |
| Expat | 2.11.0 | APR-util XML dependency |
| PCRE2 | 10.49 | Apache regular-expression dependency; reused from the project's source-built private SDK |

Authoritative URLs and archive digests are in `dependencies.lock.json`. License
and NOTICE files are retained in `3rd_party/apache/licenses`. The core SDK
retains PCRE2's source and license. Detached Apache signatures are supplementary
acquisition files; the recipe's verification is SHA-256 pinning, not an asserted
OpenPGP trust-chain validation.

The supplied small server build enables event/worker MPMs, `unixd`, `authz_core`,
`mime`, `dir`, and dynamic module loading. It does not include Apache's TLS or
HTTP/2 modules. An administrator may instead build the module against their
Apache installation and configure that installation's normal TLS frontend:

```sh
make -C apache clean
make -C apache APXS=/absolute/path/to/apxs
```

This produces `apache/mod_cmotive.so`; install it in that server's module
directory and use the absolute path in `LoadModule`. The module must match the
server's Apache module ABI. It does not link a Parrot interpreter into Apache.

Build receipts and complete command logs are retained under
`evidence/phase2/apache/build-<UTC timestamp>`. A successful build is distinct
from a backend test pass and from overall product release qualification.

## Runtime layout and relocation

The optional SDK's ELF binaries and modules use `$ORIGIN/../lib`; its shared
libraries use `$ORIGIN`. The installation carries APR, APR-util, Expat and PCRE2
DSOs. File aliases are materialized as regular files for source/runtime ZIP
packaging, with all alias targets required to remain inside the SDK. The current
Linux host still supplies its glibc/ELF loader and `libcrypt.so.1` ABI. These are
host requirements, not vendored or rebuilt dependencies.

Move `bin/httpd`, the needed `modules/*.so`, and `lib/*.so*` together. Use an
explicit configuration file with paths for the moved runtime. Also move the
complete CMotive distribution, including its own shared libraries and tool
images; change `CMotiveExecutable` to that runtime. The integration test launches
both from a directory containing spaces with loader-path overrides removed and
checks actual Apache loaded-library paths.

`apxs`, APR configuration scripts, installed sample configurations and other
development files retain the original build prefix. They are not promised as
relocatable development tools. Rebuild the SDK at its new development prefix or
use the destination administrator's `apxs` when compiling another module.

## Server configuration

Example additions to an Apache configuration with a supported MPM:

```apache
LoadModule cmotive_module "/opt/cmotive-apache/modules/mod_cmotive.so"
CMotiveExecutable "/opt/cmotive/bin/CMotive"
CMotiveTimeout 30000
CMotiveMaxRequestBytes 1048576
CMotiveMaxResponseBytes 1048576
CMotiveMaxDiagnosticBytes 65536

<Directory "/srv/cmotive-apps">
    Require all granted
    AllowOverride None
    <FilesMatch "\.exz$">
        SetHandler cmotive-handler
    </FilesMatch>
</Directory>
```

Each directive is permitted at server or virtual-host scope. Virtual hosts
inherit omitted settings. The interpreter path must be an existing absolute
regular file; it must also be executable by the configured Apache worker.

| Directive | Default | Accepted range | Meaning |
| --- | --- | --- | --- |
| `CMotiveTimeout` | 30,000 ms | 1–300,000 ms | Request worker execution deadline |
| `CMotiveMaxRequestBytes` | 1 MiB | 1 byte–16 MiB | Complete decoded request body |
| `CMotiveMaxResponseBytes` | 1 MiB | 1 byte–16 MiB | Application standard output, including response headers |
| `CMotiveMaxDiagnosticBytes` | 64 KiB | 1 byte–1 MiB | Application standard error |

The body is read under Apache's request-reading controls before the interpreter
deadline starts. Configure Apache's normal request header/body timeouts, header
limits, authorization, and deployment process for the service. The module's
metadata envelope is limited to 65,535 bytes. A declared or decoded excess body
returns HTTP 413; metadata overflow returns HTTP 431.

The application is invoked as an argument vector, equivalent to:

```text
/opt/cmotive/bin/CMotive /srv/cmotive-apps/application.exz -- /proc/self/fd/3
```

No shell parses those arguments. The application's formal main receives `argc`
of 2: `argv[0]` is the archive path, and `argv[1]` is the fixed metadata-file path
`/proc/self/fd/3`. Read that file through `Sys::File::File` to obtain the UTF-8
JSON object; at most 65,535 bytes are present. Descriptor 3 refers to a separate,
sealed anonymous file owned by this request. Authorization, cookie, query and
other request values are not placed in process command-line arguments or in
environment variables. The request body is available on standard input.
Application environment variables are limited to
`LANG=C.UTF-8`, `LC_ALL=C.UTF-8`, and `TZ=UTC`; Apache's environment and unrelated
file descriptors are not inherited. Deployment-specific configuration can be
read by the application through its ordinary explicit file/database APIs.

For example, an application can read its metadata without touching body input:

```cmotive
metadata:Sys::File::File;
json:Uchar[65536];
If (!metadata.open(argv[1],"rb")) { Return 1; }
count:Int=metadata.read(json,65535);
If (count<=0 || metadata.close()!=0) { Return 2; }
json[count]=0;
```

Import `Sys::File` or link `Sys.exz`, then parse the bounded `json` buffer using
the application's JSON interface. The request process owns descriptor 3 until
exit, and unrelated descriptors above it are closed before execution.

### Request metadata version 1

```json
{
  "version": 1,
  "method": "POST",
  "uri": "/application.exz",
  "query": "page=1",
  "remote_address": "127.0.0.1",
  "remote_user": "",
  "body_bytes": 4,
  "headers": [["Content-Type", "application/octet-stream"]],
  "invalid_utf8_octets": false
}
```

`uri`, the raw query, remote identity, and headers come from Apache's request
record. Header order and repeated entries reflect Apache's table; Apache may
already have combined wire-level fields. Missing query or remote user becomes
an empty string. Valid UTF-8 metadata retains its Unicode value through normal
JSON parsing, including characters outside the BMP. Control octets are escaped.
An invalid UTF-8 octet is mapped to `\u00XX` and `invalid_utf8_octets` becomes
true for the envelope. That exceptional mapping is explicit but not a claim of
lossless arbitrary mixed-encoding text: applications needing strict Unicode can
reject such metadata. Parse/decode fields according to the application's
protocol rather than treating this envelope as URL decoding or form parsing.

### Application response

Standard output begins with a CGI-style header block, followed by one blank line
and optional binary body. Both LF and CRLF header lines are accepted. A status
defaults to 200 and content type defaults to `application/octet-stream`.

```text
Status: 201 Created
Content-Type: application/json
Set-Cookie: session=example; HttpOnly; SameSite=Lax

{"created":true}
```

There can be at most 64 header fields and the complete header block must finish
within 16 KiB. `Status` may appear once and must specify 200–599; `Content-Type`
may appear once and cannot be empty. Repeated end-to-end headers such as
`Set-Cookie` are retained. Apache computes the content length. Applications may
not provide `Content-Length`, `Transfer-Encoding`, `Connection`, `Keep-Alive`,
`Proxy-Authenticate`, `Proxy-Authorization`, `TE`, `Trailer`, or `Upgrade`.
HTTP 204 and 304 must have empty bodies. HEAD executes the application, preserves
the computed response length, and suppresses its body. TRACE and CONNECT are
rejected by the handler. Streaming output, protocol upgrades, WebSocket handling,
trailers, and asynchronous persistent workers are outside this interface.

Minimal binary echo application:

```cmotive
#####CMotive
Plugin Sys::IO;
I32 main argc:I32 argv:Char** () {
    Println("Content-Type: application/octet-stream");
    Println("");
    input:IStream;
    output:OStream;
    data:Uchar[4096];
    count:Int;
    While ((count=input.ReadBytes(data,4096))>0) {
        If (output.WriteBytes(data,count)!=count) { Return 2; }
    }
    If (count<0) { Return 1; }
    Return 0;
}
#####CMotive-End
```

Compile with the installed headers using `CMotiveBCC application.CMOT -I
/opt/cmotive/stdlib/include -o application.exz`, or link an application against
the compiled `Sys.exz` library. `ReadBytes` and `WriteBytes` require bounded managed
`Uchar` buffers, accept a count from zero to the accessible capacity, and return
the transferred byte count. EOF returns zero. An I/O error returns `-1` when no
bytes can be read; a partial read still reports its count and retains the I/O
error. Writes flush before returning and report write/flush errors as `-1`.

## Exceptions, logs and worker teardown

Unhandled runtime failures include a bounded **Call stack** with the generated
Parrot/PIR frames at the original failure, inner call first. Each exception keeps
one original stack snapshot when forwarded through cleanup or a task join, without
changing the existing handler-selection behavior or accumulating a trace for
every forwarding. `cmotive_entry` is the generated application's main entry.
This is a runtime function trace, not original CMotive source-line mapping.
Recompile application and library archives to obtain the original-stack
preservation emitted by this compiler; older archives retain their prior unwind
instructions and may expose only a later forwarding frame.
Caught exceptions do not print an unhandled trace. UTF-8 character-pointer
exceptions include their supplied text up to 1,024 bytes; longer or invalid text
has an explicit bounded display fallback. Typed caught payloads and exception
codes retain their original values. The runtime roots the exception while
formatting the trace and releases it before interpreter teardown; repeated
failure-lifecycle tests exercise this ownership.

`Sys::Logging::Logger` and package functions provide `SetFile(path, append)`,
`SetConsole(destination)`, `Flush()` and `LastError()`, alongside the existing six
severity levels. Console 1 means standard output and 2 means standard error;
standard error is the default. All Logger objects in one interpreter share that
interpreter's destination and level. Separate request processes have separate
logging state. Opening a replacement file must succeed before the old sink is
closed. File/console selection and flushing return zero on success or `-1` with
the saved OS error. Each emitted record is flushed and has the existing format
`[level] message`. Log rotation and atomic records shared between different
processes are not provided by this API.

Under Apache, ordinary application logs should use standard error so that they
do not become response bytes. The module records stderr separately in Apache's
error log, at INFO for a successful worker and ERROR for a failed worker. Control
bytes, non-ASCII octets and backslashes are escaped as `\xNN` in that record.
Worker PID, result category, exit code, signal and OS error accompany it. Apache
itself may further limit the length of an individual error-log record. Request
metadata is not automatically logged. Applications choose what they log.

Failures before a valid completed response return a generic HTTP error:

| Condition | HTTP status |
| --- | --- |
| Interpreter execution deadline | 504 |
| Interpreter cannot be started | 503 |
| Nonzero exit, signal, output/diagnostic cap, malformed response | 502 |
| Missing or non-`.exz` application | 404 |

Failure diagnostics and any partial application response are not copied into
the HTTP error body. The request owns, terminates and reaps its child. Its process
group is terminated before the child's PID can be reused. Deadline enforcement
uses SIGKILL and `waitpid`; ordinary userspace cannot promise a strict teardown
time for a task stuck in uninterruptible kernel I/O. The deadline also does not
replace memory/CPU limits for the Apache service.

## Qualification scope

`tests/test_apache_process.c` checks native child ownership, concurrent invocation,
binary input/output, simultaneous pipe draining, exact/excess output bounds,
timeout, exits/signals, descriptor/environment isolation, and descriptor cleanup.
The Python runner executes it in ordinary and ASan/UBSan builds; this instruments
the adapter, not every external dependency.

`tests/test_apache_backend.py` compiles real CMotive fixtures, launches actual
loopback Apache servers under both event and worker MPMs, observes simultaneous
interpreter PIDs, and verifies independent bodies/metadata, body bounds,
chunked input, headers/status/cookies/HEAD, error logging, exception privacy,
execution deadlines, graceful restart, and runtime relocation. It retains
source/archive/license/binary manifests, observed request results, server
configurations and logs under `evidence/phase2/apache/backend-<UTC timestamp>`.

The overall release gate still decides product readiness. These bounded local
checks do not supply sustained production load data, coverage for every Apache
module combination, non-Linux deployment validation, or native in-process VM
thread-safety evidence.

## Upstream references

- [Apache HTTP Server releases](https://httpd.apache.org/download.cgi)
- [APR and APR-util releases](https://apr.apache.org/download.cgi)
- [Expat releases](https://github.com/libexpat/libexpat/releases)
- [Apache module development](https://httpd.apache.org/docs/2.4/developer/modguide.html)
- [Apache event MPM](https://httpd.apache.org/docs/2.4/mod/event.html)
- [Apache worker MPM](https://httpd.apache.org/docs/2.4/mod/worker.html)
