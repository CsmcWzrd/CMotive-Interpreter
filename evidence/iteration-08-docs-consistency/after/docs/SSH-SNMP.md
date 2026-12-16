# SSH and SNMP interpreted system libraries

`Plugin Sys::SSH;` and `Plugin Sys::SNMP;` expose native protocol clients through the interpreter's typed host boundary. The CMotive classes themselves remain interpreted bytecode. The runtime dynamically links the independently built libssh and Net-SNMP dependencies; an EXZ archive never contains an address, native session object, or socket descriptor.

This packet targets the Linux network dependency profile. A build without that profile reports `Available() == False`; it does not silently fall back to command-line tools. The implementations are in `src/host_ssh.c` and `src/host_snmp.c`, with their descriptors in the matching `*_intrinsics.def` files. The public source libraries retain the exact case-sensitive CMotive opening and closing markers.

## External dependencies and licensing

| Component | Pinned source release | Role | License handling |
| --- | --- | --- | --- |
| libssh | 0.12.2 | SSHv2 client, and a test-only local SSH server | LGPL 2.1 or later, with its explicit OpenSSL linking exception; preserve notices, license text, source availability and replacement/relinking rights for distribution |
| Net-SNMP | 5.9.5.2 | SNMPv1, SNMPv2c, SNMPv3 USM, and a test-only local agent | Preserve all copyright, disclaimer, and third-party notices in the upstream multipart BSD-style license |
| OpenSSL | 3.5.10 | Cryptographic dependency of the libraries | Apache 2.0; preserve the required license and notices |
| zlib | 1.4 | Compression dependency of libssh | Preserve zlib's license and source notices |

The CMotive adapter code retains the Boost Software License 1.0. That license does not replace the external libraries' licenses. Dynamic linking is intentional. The runtime does not download dependencies in response to untrusted CMotive source or network data; the separate, pinned dependency build prepares them before compilation.

Upstream references: [libssh release](https://www.libssh.org/2026/07/28/libssh-0-12-2-security-release/), [libssh features and license](https://www.libssh.org/features/), [libssh API](https://api.libssh.org/stable/), [Net-SNMP releases](https://www.net-snmp.org/download.html), [Net-SNMP license](https://www.net-snmp.org/about/license.html), [Net-SNMP thread model](https://www.net-snmp.org/docs/README.thread.html), [OpenSSL source releases](https://openssl-library.org/source/), and [zlib source](https://zlib.net/).

## Shared return values and ownership

All resource identifiers are interpreter-owned capabilities with exact resource type tags. The host registry rejects a stale handle, a handle belonging to another interpreter, a file handle used as an SSH session, or an SNMP response used as an SNMP client. Native addresses are never accepted as handles.

Ordinary protocol/transport failure returns `False`, `Null`, or `-1`, according to the method. `cmotive_sys_error_last()` exposes the saved platform error number. A successful operation does not automatically clear an earlier error. Invalid argument ranges, malformed OIDs, wrong resource types, and stale capabilities raise a runtime error before continuing. Do not interpret a stale `LastError` after a successful return as a failure of that operation.

Each owner class has a destructor and `Close()`. Calling `Close()` again on the
same owner is harmless because the owner clears its field first. `Session`,
`Channel`, `Client` and `Response` are `NonCopyable`: the ABI 7 compiler rejects
copying an existing owner, assignment, passing an existing owner by value and
returning it by copy. This also applies through enclosing values and arrays,
before opening a resource and after closing it. Fresh exact-class construction
and fresh factory-result ownership transfer remain available. Pass existing
owners by typed pointer; see [NONCOPYABLE.md](NONCOPYABLE.md).

Explicit misuse of a closed, stale or wrong-kind raw capability still fails
host validation. Closing one interpreter cleans up all remaining resources.
Returned text is an independent managed string snapshot; binary data is copied
into an explicitly bounded CMotive buffer.

## SSHv2 API

Import `Sys::SSH`. Its package provides `Available()`, `Version()`, `Session`, and `Channel`.

| Method | Behavior |
| --- | --- |
| `Session.Connect(address, port, user, knownHosts, timeoutMs)` | Connects to a numeric IPv4/IPv6 address, completes SSH key exchange, verifies the server against the explicitly supplied known-hosts file, and returns a Boolean |
| `Session.AuthPassword(password)` | Authenticates once with the provided password; returns 0 on success, -1 on denial/failure |
| `Session.AuthKey(keyFile, passphrase)` | Imports the specified private key and authenticates; returns 0 on success, -1 on failure |
| `Session.Handle()` | Returns an opaque capability for the typed host interface |
| `Session.Close()` | Disconnects the session and invalidates its channels; returns 0 |
| `Channel.Open(&session, timeoutMs)` | Opens a session channel after successful authentication; returns a Boolean |
| `Channel.Exec(command, timeoutMs)` | Requests one remote command on the channel; returns 0 on acceptance, -1 on rejection/failure |
| `Channel.Read(destination, count, stderrStream, timeoutMs)` | Reads stdout when `False`, stderr when `True`; returns a byte count, 0 at that stream's EOF, or -1 on failure |
| `Channel.Write(source, count, timeoutMs)` | Writes bytes to stdin; returns the actual count, which may be less than requested, or -1 on failure |
| `Channel.SendEOF(timeoutMs)` | Ends local stdin without discarding remaining output; returns 0 or -1 |
| `Channel.EOF()` | Reports EOF after buffered channel output is drained |
| `Channel.ExitStatus()` | Returns the received unsigned 32-bit remote exit status as `Int`; returns -1 with `EAGAIN` if it is not available yet or `EINTR` if the server reported termination by a signal |
| `Channel.Close()` | Releases the channel; returns 0 |

### SSH trust, authentication, and limits

Server identity is verified **before** either authentication method can be called. Missing, unknown, changed, or mismatched trust data fails with `EACCES`. The adapter never automatically writes a known-hosts entry. It disables user/system SSH configuration processing and unrelated global known-hosts entries. It does not use an agent, implicit identity files, an interactive password prompt, or ProxyCommand. Applications supply their trust database and credentials explicitly.

The connection endpoint is a numeric IPv4 or IPv6 address. Names such as `example.test` are rejected. Known-hosts entries therefore refer to the numeric endpoint and, for non-default ports, its bracketed host/port form. Hostname resolution and a separate logical host verification name are not implemented. IPv6 zone identifiers are also outside this initial API.

Network operations use nonblocking libssh calls, polling and a monotonic deadline. Every explicit timeout must be 1–60000 ms. Authentication uses the timeout supplied to `Connect`. A timeout disconnects the session; pending channel state cannot be reused. A surviving `Channel` owner can still be closed safely after its parent has been disconnected or explicitly closed. Local trust/key file access and cryptographic work are not a preemptible wall-clock sandbox: use stable local files, not mutable or remote-mounted configuration files.

| Input/resource | Limit |
| --- | --- |
| Username | 1–255 bytes |
| Password | 1–1024 bytes |
| Private-key passphrase | 0–1024 bytes |
| Known-hosts/private-key path | 1–4096 bytes |
| Known-hosts file | Nonempty regular file, at most 1 MiB |
| Private-key file | Nonempty regular file, at most 65536 bytes; no embedded NUL |
| Remote command | 1–4096 bytes, one accepted request per channel |
| Read/write request | At most 1 MiB and never beyond the managed buffer capacity |
| Open resources | Shared interpreter limit of 4096 handles |

The private-key loader opens with nonblocking and close-on-exec flags, rejects devices/FIFOs/directories, bounds the file, avoids interactive callbacks, and clears its temporary key buffer after import. Supplied CMotive strings remain the caller's managed data; the adapter does not promise to wipe every copy of a caller-provided secret.

Read stdout and stderr according to the remote program's behavior. A program producing substantial output on both streams may need interleaved draining. This API has no event-loop integration, PTY, interactive shell helper, port forwarding, SFTP wrapper, agent authentication, keyboard-interactive authentication, or SSH server API. `Exec` is a normal SSH command request, so applications must choose and authorize the requested operation themselves.

## SNMP API

Import `Sys::SNMP`. Its package provides `Available()`, `Version()`, `Client`, `Response`, and numeric type-tag helpers.

| Method | Behavior |
| --- | --- |
| `Client.OpenCommunity(address, port, version, community, timeoutMs, retries)` | Opens an SNMPv1 (`version=1`) or SNMPv2c (`version=2`) client |
| `Client.OpenUSM(address, port, user, authPassphrase, privacyPassphrase, timeoutMs, retries)` | Opens SNMPv3 USM `authPriv`, with HMAC-SHA-256 authentication and AES-128 privacy |
| `Client.Close()` | Releases the native session |
| `Response.Get(&client, oid)` | Sends a single-OID GET |
| `Response.GetNext(&client, oid)` | Sends a single-OID GETNEXT |
| `Response.GetBulk(&client, oid, maxRepetitions)` | Sends GETBULK for one starting OID with zero non-repeaters; v2c/v3 only |
| `Response.SetInteger(&client, oid, value)` | Sends signed 32-bit ASN.1 INTEGER |
| `Response.SetUnsigned(&client, oid, type, value)` | Sends unsigned 32-bit Counter32, Gauge32, or TimeTicks |
| `Response.SetBytes(&client, oid, buffer, count)` | Sends ASN.1 OCTET STRING, including embedded NUL bytes |
| `Response.SetOID(&client, oid, valueOID)` | Sends ASN.1 OBJECT IDENTIFIER |
| `Response.Count()` | Returns the number of varbinds |
| `Response.Status()` / `ErrorIndex()` | Returns the agent's SNMP error-status and one-based error-index; zero means no error |
| `Response.OID(index)` / `Type(index)` | Returns the numeric dotted OID and raw ASN.1 type tag at a zero-based index |
| `Response.Integer(index)` | Returns a supported scalar integer as `Int` |
| `Response.Text(index)` | Returns an exact scalar/text representation where defined |
| `Response.Size(index)` / `Bytes(index, destination)` | Returns the size or copies raw octet/opaque/IpAddress bytes |
| `Response.Close()` | Releases the retained response PDU |

Every request replaces the previous response held by that `Response` owner. The request method returns `True` when a response was retained, including an SNMP error response. Always inspect `Status()`: agent errors are not equivalent to transport failures. A response remains valid after `Client.Close()` because it owns a separate native PDU. It can still expose exception varbinds such as `noSuchObject`, `noSuchInstance`, and `endOfMibView`.

### SNMP protocol and value constraints

Endpoints must be numeric IPv4/IPv6 addresses. The transport is UDP. OIDs must be numeric dotted decimal, optionally beginning with a dot, with 2–128 arcs. Each arc fits unsigned 32 bits; roots follow ASN.1's first/second-arc constraints. Symbolic names such as `SNMPv2-MIB::sysDescr.0` are rejected. The client does not load a MIB database or application/global Net-SNMP configuration files.

USM explicitly fixes `authPriv` to SHA-256/AES-128; there is no silent downgrade. Authentication and privacy passphrases are separate, 8–1024 bytes each; the username is 1–32 bytes. Session-specific USM user records prevent one session's localized keys from being reused for another session with the same username and engine ID. Net-SNMP calls, including teardown, are serialized across interpreters because upstream maintains process-global state. This synchronous API does not promise concurrent SNMP operations.

Community strings are 1–255 bytes. They are SNMPv1/v2c credentials without transport encryption. Choose SNMPv3 `OpenUSM` when authenticated privacy is required.

Timeout is 1–1000 ms per native attempt, with 0–2 retries. Discovery and protocol/report handling can add stages, especially when opening a v3 session. These parameters bound native attempts; they are not a single end-to-end wall-clock cancellation deadline. `ETIMEDOUT` distinguishes no response from an agent error returned in a PDU.

GETBULK permits 1–64 repetitions. A retained response contains at most 128 varbinds, each value at most 64000 bytes, with at most 1 MiB of total value data. Requested OCTET STRING SET data is likewise limited to 64000 bytes and the source buffer's capacity. Application-specific MIB constraints still apply: a conforming agent may reject a well-typed SET, for example because a value is read-only or violates a textual convention.

`Integer()` accepts ASN.1 INTEGER, Counter32, Gauge32, TimeTicks, Unsigned32 and Counter64. Counter64 above `INT64_MAX` is rejected by `Integer()`; `Text()` returns its full unsigned decimal value without losing precision. Object identifiers render numerically. Octet/opaque values containing NUL must use `Bytes()`; `Text()` rejects them instead of truncating them. `Bytes()` requires enough destination capacity for the complete value and never silently truncates it.

This initial packet has no traps, informs, notification listener, agent/server API, arbitrary multi-OID request builder, MIB loader, DTLS/TLS SNMP transport, alternative v3 algorithm selection, or application-defined SNMP context name. SNMPv3's discovery/cache machinery retains upstream process-global engine bookkeeping until process exit; credentials use session-owned records.

Relevant protocol references: [RFC 3411, SNMP architecture](https://www.rfc-editor.org/rfc/rfc3411), [RFC 3416, protocol operations](https://www.rfc-editor.org/rfc/rfc3416), [RFC 3826, AES privacy](https://www.rfc-editor.org/rfc/rfc3826), and [RFC 7860, HMAC-SHA-2 authentication](https://www.rfc-editor.org/rfc/rfc7860).

## Reproducible local test scenarios

With dependencies installed under `3rd_party/install`, run:

```sh
python3 tests/test_ssh_snmp.py
```

For a separate build prefix:

```sh
CMOTIVE_NETWORK_PREFIX=/absolute/path/to/prefix python3 tests/test_ssh_snmp.py
```

The actual `CMotive` and `CMotiveBCC` binaries must have been rebuilt with the network dependency profile before the interpreted tests run. `CMOTIVE_TEST_VM` and `CMOTIVE_TEST_COMPILER` select alternate test binaries. `python3 tests/test_ssh_snmp.py NativeProtocolTests` runs only the native-host portion when qualifying the adapter before the VM rebuild. `CMOTIVE_TEST_CFLAGS` may add sanitizer flags to the native test and fixture builds.

The suite compiles a test-only libssh server from `tests/fixtures/ssh_loopback_server.c`. It binds only `127.0.0.1`, generates fresh server/client keys, and recognizes fixed `fixture`, `echo`, `signal`, and `stall` requests. It never starts a shell or executes a command. A separate isolated `snmpd` process binds only a fresh loopback UDP port with temporary credentials and persistence files. An independent, fixed-OID BER value fixture supplies scalar boundaries and validates the actual SET type tags emitted on the wire; it does not replace the real-agent v1/v2c/v3 tests. Silent local TCP/UDP peers exercise timeouts. Test cleanup terminates the fixture process groups and removes temporary files.

| Area | Executable scenarios |
| --- | --- |
| SSH trust and authentication | Matching/wrong/missing known-hosts files; bad/correct password; encrypted private key with wrong/correct passphrase; channel before authentication |
| SSH data and state | Binary stdout/stdin including NUL and 0xff; stderr separation; EOF; exit status; duplicate command request; stall timeout; closed session after timeout |
| SSH ownership | Parent closed before child; implicit interpreter destruction with live children; stale and wrong-kind handles; another interpreter's handle; repeated owner close |
| SNMP versions | v1/v2c GET and GETNEXT; v2c GETBULK; v1 GETBULK rejection; v3 SHA-256/AES authPriv |
| SNMP failures | Incorrect community; silent-peer timeout; wrong auth/privacy passphrases before and after a successful concurrent v3 session |
| SNMP values | Numeric OID validation; signed/type bounds; exact Counter64 maximum; positive typed INTEGER/Counter32/Gauge32/TimeTicks/OCTET STRING/OID SET wire encodings; octet/opaque/IP results; NUL-aware text rejection; missing-object response; buffer/index and retained-value bounds |
| SNMP ownership | Response outlives client; stale/wrong-kind handles; repeated owner close; interpreter cleanup with live native objects |
| Interpreter/compiler | HMOT plugin import, class method lowering, resource calls through the actual descriptor registry, binary buffers, compilation into `.exz`, and execution by the actual VM |

These are release evidence scenarios, not a claim that every upstream protocol feature or operating system has been qualified. The release's actual test logs determine the validated state. Interoperability against other SSH/SNMP implementations, high-load soak tests, non-Linux platforms, IPv6 integration fixtures, and the explicitly missing APIs remain separate qualification work.

### Packet validation on 2026-12-13

The ordinary suite passed **9 unittest groups**, comprising **825 native assertion checks** and **5 interpreted compiler/VM programs**, against the canonical private SDK under `3rd_party/install`. The five interpreted cases exercised SSH binary streams and parent/child cleanup, SNMPv2c response lifetime, SNMPv3 authPriv, and invalid-OID rejection. Mutable agent contact data and all fixed-OID value-fixture state are reset before each test.

| Native group | Assertion checks | Ordinary build | ASan + UBSan |
| --- | ---: | --- | --- |
| Disabled-profile capability and empty-owner cleanup | 17 | Pass | Pass |
| Independent SNMP scalar boundaries and typed wire encodings | 267 | Pass | Pass |
| Real-agent SNMPv1/v2c/v3, credentials, values and resource lifetime | 340 | Pass | Pass |
| SSHv2 trust, password/key authentication, streams, deadlines and resource lifetime | 201 | Pass | Pass |
| Total native checks | 825 | Pass | Pass |

The final sanitizer command was:

```sh
CMOTIVE_TEST_CFLAGS='-fsanitize=address,undefined -fno-omit-frame-pointer' \
ASAN_OPTIONS=detect_leaks=0:halt_on_error=1 \
UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
python3 tests/test_ssh_snmp.py NativeProtocolTests
```

This instruments the native host adapters, their test harness and the local SSH fixture. It uses the previously built external shared libraries. The run completed with no address-sanitizer or undefined-behavior diagnostic. LeakSanitizer could not operate in the execution environment because of its ptrace restriction, so leak qualification remains an explicit open gate; disabling its unsupported check is not a leak-test pass.

Two initialization/cleanup regressions were resolved before this result: Net-SNMP's application type must be registered before USM initialization, and empty resource owners must remain destructible in a build with networking disabled. SSH private-key import also preserves an explicitly empty passphrase instead of selecting OpenSSL's interactive PEM fallback. Tests cover encrypted OpenSSH and PEM keys, including a missing PEM passphrase without a terminal prompt.
