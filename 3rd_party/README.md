# Pinned external network and database dependencies

This directory contains the source-build recipe for CMotive's external network
SDK. It belongs at `3rd_party/` in the source distribution. The build uses the
exact release archives and SHA256 values in `lock.json`. Nothing in the runtime
downloads a dependency or executes a build tool.

## Layout and commands

The canonical layout is `downloads/`, `sources/`, `build/`, `install/`,
`licenses/`, `provenance/`, and `logs/`. `tools/` contains the independently
pinned CMake and patchelf build-tool wheels. Network libraries themselves are
compiled from their original upstream source archives. The GPL patchelf tool
also includes its exact corresponding source package and build descriptors;
its Python wheel wrapper retains its separate Apache license.

```sh
python3 3rd_party/build.py --fetch-only
python3 3rd_party/build.py
```

The first command retrieves and verifies missing archives using ordinary HTTPS
and the current network policy. The second command is offline and compiles the
libraries. `--fetch` permits fetching and building in one invocation. Existing
cached artifacts must match their locked SHA256; a mismatch stops immediately.
There is no automatic use of a different mirror, branch, version, system
library, TLS bypass, or global installation. Python 3.12+, a C/C++ compiler,
GNU make, Perl, pkg-config, curl, readelf, ldd, and standard Unix build utilities
are prerequisites. The included build-tool wheels target Linux x86-64.

```sh
python3 3rd_party/build.py --audit-sdk /absolute/path/to/a/supplied/sdk
```

The audit mode explicitly records that no fresh source build was performed. It
checks the supplied SDK and a relocated copy. It cannot substitute for the
source-build evidence or qualify a different host platform.

## Native dependency set

| Library | Pinned version | Role |
|---|---|---|
| OpenSSL | 3.5.10 LTS | TLS, native QUIC, crypto, SSH/SNMP TLS dependency |
| zlib | 1.4 | HTTP and SSH compression |
| nghttp2 | 1.71.0 | HTTP/2 |
| nghttp3 | 1.18.0 | HTTP/3 framing |
| ngtcp2 | 1.26.0 | curl QUIC transport, `libngtcp2_crypto_ossl` backend |
| libssh | 0.12.2 | SSH sessions/channels and curl SCP/SFTP |
| Net-SNMP | 5.9.5.2 | SNMP v1/v2c/v3 and local test agent |
| curl/libcurl | 8.24.0 | HTTP(S), SMTP(S), POP3(S), IMAP(S), Telnet and related client transfers |
| SQLite | 3.55.0 | Embedded SQL database, prepared statements, transactions, JSON and WAL |

OpenSSL is built with shared libraries, its default provider, and QUIC. libssh
uses this OpenSSL and zlib with server and SFTP support; GSSAPI, NaCl, packet
capture and ProxyCommand execution support are disabled. Net-SNMP keeps its
agent and client applications, IPv6 and USM crypto; embedded Perl and optional
Perl/Python modules are disabled. curl uses the complete private HTTP/2/3/TLS/SSH
chain; unrelated optional PSL, IDN2, Brotli, Zstd, GSSAPI, LDAP and RTMP
dependencies are disabled. The exact configure and build argv are in
`build_native.py` and the per-step receipts.

SQLite is built from the official 3.55.0 amalgamation with serialized thread
safety (`SQLITE_THREADSAFE=1`). Its shared library, public headers and pkg-config
metadata are installed; the SQLite command-line shell is not built or shipped.
The configuration omits loadable extensions and shared cache, disables
double-quoted string literals (`SQLITE_DQS=0`), enables API armor, enables foreign
keys by default, and disables trusted-schema privileges by default. Default
synchronous durability is retained. JSON and math functions remain available;
the CARRAY extension is disabled. Exact flags are recorded in the configure and
build receipts. These choices apply to the SQLite library; CMotive's database
adapter adds its own connection policy and operation limits.

The public system CA bundle location used by curl is
`/etc/ssl/certs/ca-certificates.crt`, with `/etc/ssl/certs` as its hashed CA path.
CMotive's direct TLS/QUIC APIs use an explicit CA file. OpenSSL's optional
external provider modules and configuration paths require explicit runtime
configuration after relocation; the APIs in this packet use the builtin
default provider. Applications that enable external providers must set
`OPENSSL_MODULES` to their own installed `lib/ossl-modules` directory and supply
their intended OpenSSL configuration.

## Relocation and evidence

`relocate.py` sets ELF RUNPATH relative to each artifact using `$ORIGIN`, audits
the runtime dependencies, copies the SDK to a different directory, and repeats
the audit with loader override variables removed. Unexpected system-library
fallbacks fail the audit. Only the explicitly listed base C/C++ runtime
libraries are accepted from the host. The moved curl must report HTTP/3 and all
required client protocols. The generated `provenance/loader-audit.json` includes
the exact DSO names, resolved paths, hashes, commands and version output.

Source-build receipts identify exact argv, relevant environment settings,
duration, exit status and raw logs. The lock's `source_build_required` field is
a requirement, not a claim that a build has already succeeded. A successful
`provenance/source-build.json` and component receipts provide the build result.
The recipe's dependency checks are scoped: nghttp2/nghttp3/ngtcp2 and zlib run
upstream check targets; OpenSSL runs focused SSL/QUIC API test targets;
Net-SNMP runs its default local-loopback test target. libssh's upstream CMocka
tests are not enabled; CMotive's actual SSH/server integration fixture provides
the relevant adapter evidence. CMotive's complete compiler/runtime/network
qualification remains a separate gate.

SQLite runs `sqlite-feature-test.c` against the installed shared library. This
checks the configured options, binary prepared-statement bindings, JSON,
foreign keys, rollback, WAL persistence, read-only access, busy handling,
integrity checks, and serialized concurrent use of one connection. This bounded
configuration test is not the complete upstream SQLite regression suite.

## Licenses and source availability

CMotive's own code remains under the Boost Software License. These external
components retain their individual licenses and notices in `licenses/` and the
original archives. In particular, libssh is LGPL-2.1-or-later with its upstream
OpenSSL linking exception. It remains an independently replaceable shared
library; its exact source archive and build recipe are included. The complete
bundle must not be described as exclusively Boost-licensed.

SQLite's deliverable library code is dedicated to the public domain. Its
upstream source notice, public-domain statement and separately licensed build
script notices are retained under `licenses/`; the original archive is
included unchanged.

Upstream verification evidence is recorded in the lock and retained receipts.
curl's detached signature was checked against its published signing
fingerprint. OpenSSL, zlib and Net-SNMP archives matched published hashes;
nghttp3/ngtcp2 matched the upstream release asset digests. The nghttp2 and
libssh archives were retrieved from their exact upstream HTTPS release URLs
and are pinned to their measured SHA256; libssh's detached signature is retained
but no signature-validation claim is made for it.
The SQLite archive SHA3-256 matched the official download page, and the
`sqlite3.c` SHA3-256 matched the 3.55.0 release log. Both are retained alongside
the fixed archive SHA256 in `lock.json` and the verification receipt.

Official source locations are listed in `lock.json`; relevant project pages
include <https://curl.se/download.html>, <https://openssl-library.org/source/>,
<https://zlib.net/>, <https://www.libssh.org/files/0.12/>, and
<https://sourceforge.net/projects/net-snmp/files/net-snmp/5.9.5.2/>.
SQLite references are <https://www.sqlite.org/download.html>,
<https://www.sqlite.org/releaselog/3_55_0.html>,
<https://www.sqlite.org/copyright.html>, and
<https://www.sqlite.org/compile.html>.
