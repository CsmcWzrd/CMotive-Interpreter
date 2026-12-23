# Pinned external network and backend dependencies

**Unexecuted integration candidate.** The twelve-provider recipe below includes
the proposed local curl modification and new XML/regex/Unicode build profiles.
Those changes have not been configured, compiled, loaded or qualified in this
packet. Existing nine-provider results do not qualify the changed recipe or
the three new providers. `lock.json` records required inputs, not a build result.

This directory contains the source-build recipe for CMotive's external network
SDK. It belongs at `3rd_party/` in the source distribution. The build uses the
exact release archives and SHA256 values in `lock.json`. Nothing in the runtime
downloads a dependency or executes a build tool.

## Layout and commands

The canonical layout is `downloads/`, `sources/`, `build/`, `install/`,
`licenses/`, `source-verification/`, `provenance/`, and `logs/`. `tools/` contains the independently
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
GNU make, GNU patch, Perl, pkg-config, curl, readelf, ldd, and standard Unix build utilities
are prerequisites. The included build-tool wheels target Linux x86-64.

### Experimental native host build tools

The existing exact x86-64 wheel path is the default. To prepare alternative
native Linux x86/ARM host tools, without using its x86-64 wheels or building
network libraries:

```sh
python3 3rd_party/build.py --prepare-native-tools-only --cmake-executable /absolute/path/to/cmake
```

Use a native CMake 3.21+ executable with adjacent CTest of the same version
and native C/C++17 compilers. The command checks the ELF machine, pointer
width, version and hashes; compiles the already locked patchelf 0.19.3.0
source archive (upstream patchelf 0.19.3, large-file C++17 flags, native ELF
page alignment), and executes a private dependency relocation fixture before
publishing a receipt. This tools-only command never downloads a compiler,
wheel or provider library. `--fetch` permits only retrieval of the locked
patchelf source archive. It is host-tool preparation only, not a full SDK
or target qualification.

For a fresh full **Linux x64** SDK, the experimental alternative may be
selected with `python3 3rd_party/build.py --native-build-tools` or the
top-level `./build-unix.bash --profile full --native-provider-build-tools`.
Each provider consumer verifies the receipt-bound native executable digest
before use. The separately built Apache recipe still uses its locked x64
build-tool wheel. Full non-x64 provider recipes, loader policy and peer-tool qualification
remain unresolved. Native host tool preparation on those architectures is
candidate functionality, not an executed target claim.

```sh
python3 3rd_party/build.py --audit-sdk /absolute/path/to/a/supplied/sdk
```

The audit mode explicitly records that no fresh source build was performed. It
checks the supplied SDK and a relocated copy. It cannot substitute for the
source-build evidence or qualify a different host platform.

## Local curl modification and SDK reuse

The upstream curl 8.24.0 archive and its original SHA256/signature evidence stay
unchanged. `curl-patches.json`, separately pinned by the curl lock entry, names
the exact local guarded IMAP capability-refresh v2 patch, its original/modified
`lib/imap.c` hashes, and its retained license notice. This is a local modified
provider, not an upstream-signed replacement release. Do not apply Option A or
v1 before or after this full v2 patch.

Each curl build authenticates the archive, extracts a fresh isolated source
root, checks the original target, applies the exact patch with no fuzz, then
checks the final target. The application receipt explicitly says not built
until all existing curl configure/make/install/version steps finish. No
protocol test or product qualification is inferred from those steps. Raw logs,
application/build receipts and the original archive/patch/notices remain in the
portable provenance/source bundle.

A source-build request first marks the SDK incomplete. Only completion of all
requested providers, the existing feature probe and relocation audit publishes
`install/share/cmotive/curl-modification.json` as READY. This receipt binds the
current lock/patch/recipe inputs and the exact relocated curl executable and
DSO aliases. Old, absent, incomplete or mismatched state is refused by SDK
staging, instrumentation flags, Make and CMake. This includes an old SDK whose
version string still says curl 8.24.0. Audit-only mode does not create the record
or relabel an old SDK as a fresh source build.

The integration changes build identity checks, not test assertions, protocol
deadlines or provider versions. Actual patch regression and full qualification
must be completed on the new source/SDK identities before a release claim.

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
| libxml2 | 2.15.4 | Memory-only XML reader/document adapter; the provider's XPath code is retained but no XPath API is exposed in this packet |
| PCRE2 | 10.49 | Eight-bit compiled patterns and copied first-match/capture results; Unicode17.0.0 tables |
| ICU | 79.1 | Common library plus real shared data; Unicode18.0 normalization, case folding and explicit-locale casing |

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

## Proposed XML, regex and Unicode source profiles

`backend-profiles.json` specifies the exact build and staging contract.
`backend_providers.py` extracts a fresh source directory for each requested new
provider after checking its archive SHA256, regular-file member types and size
bounds. It runs the pinned CMake/CTest tools for XML and PCRE2. ICU uses its
shipped configure script and a C++17 compiler. All three execute their configured
upstream check target before installation; a disabled or empty CTest selection
is an error. No successful execution is claimed by this source draft.

libxml2 enables the core thread, push-parser, reader and XPath facilities. The
profile disables catalog/network protocols, dynamic modules, iconv/ICU encoding
backends, compressed input, DTD validation, schema families, XInclude, writers,
HTML, programs and Python bindings. The adapter separately enforces its UTF-8
input and no-DTD/no-resource policies. Disabling network transport alone would
not prevent local-file resolution. Full `Copyright`, dict/list exceptions and
compiled XPath/Timsort notices are retained, as are shipped build/test/doc
notices; those files are not relicensed as Boost code.

PCRE2 builds only the eight-bit shared core with Unicode enabled, JIT disabled,
LF newline and the compiled `NEVER_BACKSLASH_C` restriction. Its configured
Unicode BSR setting is checked by the runtime probe. POSIX wrappers, other code
unit widths and test executables are not staged as supported SDK components.
The adapter separately fixes mode/flag choices, validates whole UTF-8 subjects,
and prevents pattern directives from enabling UTF/UCP in binary mode. The
complete BSD license and PCRE2 linking exception, SLJIT notice and build-script
notices remain with the exact source archive.

ICU builds and checks its full required tool/data/test graph in a private
intermediate prefix. **Staging happens only after that complete installation:**
ICU first installs stub data and later replaces it with the real packaged data
under the same SONAME family. The distributed SDK selects `icuuc` and
`icudata`, their linker/SONAME aliases and `icu-uc.pc`; it does not stage i18n,
I/O, test/tool libraries, `icu-i18n.pc`, `Makefile.inc` or `pkgdata.inc`. The
`include/unicode` tree is an upstream header superset, not a promise that every
header has a supported linked component. The recipe rewrites all four
pkg-config path assignments, including ICU's spaced assignment syntax, while
preserving generated compiler and library metadata. It clears inherited data
filters/build customizations and records the actual Python and C/C++ tools.

The fresh-process SDK probe sets `UDATA_NO_FILES` before loading ICU data,
requires exact code/Unicode versions, all four normalization readiness vectors,
case folding, keyTypeData language-tag mapping and explicit Turkish casing. It
queries the actual `DataVersion` resource. No data version is inferred from
"79.1", and no unobserved OS dependency is added to the loader allowlist.
The adapter has its own cached once-only initialization, and forbids foreign
ICU initialization/cleanup within its supported private-instance contract.
The complete ICU license, including its bundled code/data notices, is retained.

After the source commands, original-prefix feature probe and moved-prefix
probe/loader audit all complete, `backend_providers.py` can publish
`install/share/cmotive/backend-providers.json`. This separate READY record binds
the current recipes/source acquisition records/notices, exact selected headers,
pkg-config files, probe and DSO bytes, observed features, and retained raw
source/configure/build/check/install evidence. Reuse validation executes no
provider code: it checks retained identities and prior observations. A new
loader audit executes separately and is identified as such. The record is local
build provenance; it does not establish CMotive conformance, leak freedom or
production readiness.

Both READY guards are mandatory for enabled Make/CMake builds and isolated SDK
staging. `CMOTIVE_NETWORK=0` / `CMOTIVE_ENABLE_NETWORK=OFF` compiles explicit
unavailable stubs for the external profile. It does not use host XML/PCRE2/ICU as
a fallback. The source distribution preserves every archive, recipe, acquisition
record and notice; runtime libraries remain dynamically linked and replaceable.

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
The loader audit parses the complete path before each hexadecimal address,
including embedded spaces in a source tree or moved SDK. Missing, malformed,
relative and out-of-prefix private library mappings still fail closed.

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

The new prospective runner inventories add three adapter C contracts to each
ordinary/ASan pass, three managed suites to network/full-command/native/race
qualification, and three separate TSan-built adapter contracts. The Unicode
TSan contract also launches a fresh process for four barrier-synchronized
initial callers. Assertion totals come from completed raw runs. These entries
are declarations until executed; ordinary external DSOs are not thereby
sanitizer-instrumented. Existing strict leak-detector and protocol boundaries
remain unchanged, including the unresolved broader IMAP4rev2 scope.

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

The new libxml2 archive matched the GNOME release checksum. PCRE2 matched the
official release-asset SHA256; ICU matched the official asset SHA256 and
published SHA512 list. Their retained detached signatures are not represented
as independently verified signatures. The immutable acquisition records under
`source-verification/backend-acquisition/` preserve that distinction.

Official source locations are listed in `lock.json`; relevant project pages
include <https://curl.se/download.html>, <https://openssl-library.org/source/>,
<https://zlib.net/>, <https://www.libssh.org/files/0.12/>, and
<https://sourceforge.net/projects/net-snmp/files/net-snmp/5.9.5.2/>.
SQLite references are <https://www.sqlite.org/download.html>,
<https://www.sqlite.org/releaselog/3_55_0.html>,
<https://www.sqlite.org/copyright.html>, and
<https://www.sqlite.org/compile.html>.

### Native ELF relocation audit

The provider relocation audit identifies the native Linux process architecture
and checks the ELF machine, class, and byte order of every discovered ELF
executable/shared object before mutation or loader inspection. ARM32 additionally
requires matching explicit EABI5 soft/hard-float flags. The external system
runtime allowance is the existing exact glibc/C++ ABI list plus only the
selected architecture's glibc loader. Unknown mappings, missing DT_NEEDED
entries, foreign binaries and private libraries loaded outside the SDK fail.
This is an audit capability, **not** native provider-build qualification:
the source recipe's qualified target remains Linux x86-64, and native x86,
ARM32 and ARM64 source builds and execution are not yet qualified.

### Native compiler binding

Before a full source build, the recipe compiles and executes independent C11
and C++17 probes using the selected CC/CXX commands and checks their ELF
headers against the native profile. Compiler invocation aliases are preserved
(e.g. clang++); resolved binary hashes and probe logs are retained. Full SDK
recipe commands and feature probes reuse the measured compiler selectors, with
binding checks before provider commands and at completion. The Unix launcher
passes its selected C compiler into the provider recipe. The standalone
`python3 3rd_party/build.py --check-native-compilers-only` checks tools on
supported native Linux x86/ARM hosts without fetching/building any providers.
This preflight alone does not qualify a native target or a full SDK.

### Fresh source-build ownership and recovery

A full direct `build.py` source build accepts only a fresh generated-provider
tree. It atomically claims its private provenance directory and records RUNNING
before executing compiler/provider commands. Failed and interrupted ownership,
logs, sources and outputs are retained; a second invocation cannot silently
reuse or overwrite them. The terminal PASS is bound to the exact owner and the
clean-build verifier requires distinct ownership for both independent rebuilds.
Fetch-only verifies pinned archives without extracting tools, and standalone
native compiler/host-tool preflights do not claim a source build. For retries,
use the Unix launcher (which creates a fresh private dependency tree), or a new
source checkout. Never delete or relabel a failed receipt to claim fresh
qualification.

Fresh source qualification requires two distinct owner digests **and distinct recorded private source roots**. Retained receipts may be relocated, but non-object records, invalid or non-finite start times, non-canonical original source paths and a repeated source root fail the clean-build gate. These checks do not replace native qualification or reproducibility tests.
