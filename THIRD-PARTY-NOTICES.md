# Third-party notices and source provenance

This is a distribution with several licenses. The Boost Software License covers
CMotive's own applicable source; each external component retains its original
terms. The tables and build instructions below identify the shipped materials
and do not replace or relicense their governing texts.

## CMotive interpreter additions

The C compiler backend, CLI drivers, source reader, archive codec, host adapter,
and accompanying newly authored tests are distributed under the Boost Software
License 1.0 in `LICENSE`. Python scripts are development/test tooling; the two
user commands consist of C bootstrap/engine components and real embedded-Parrot
bytecode command frontends. The OS service bridge and interpreted Sys/STL ports
are newly authored code; the supplied MIT frontend remains their API baseline.

## Original CMotiveAndObjective standard library

The 43 supplied headers and the unified compilation unit come from the
iteration-43 CMotiveAndObjective 1.0.0 core. Their existing Boost 1.0 notices
are retained. Interpreter copies add the mandatory source envelopes. The
source-by-source hashes are in `stdlib/SOURCE-PROVENANCE.json`. The original
input archive SHA-256 is:

`ccd813f52374efb561589572ff059dc229dd9e7b2673499dd3c7a460c445fada`

The native library from that archive was used solely as an explicit development
test oracle when capturing already independently verified expected results.
It is not linked to, loaded by, or bundled as part of the interpreter runtime.

## Original CMotive frontend

The CMotive 0.3.0 frontend is MIT licensed. Its original license is retained
in `licenses/CMotive-Frontend-MIT.txt`. The original source archive is preserved
in `vendor/cmotive-frontend-0.3.0-source.zip` as a grammar, behavior and future
porting baseline. The new backend follows that language's declaration/token
model and lowers directly to Parrot PIR; it does not invoke the native compiler.
This does not imply complete parity with every original language feature.

## Parrot

The actual supplied Parrot VM implementation is linked into the host programs
as `libparrot.so.8.2.0` on the tested Linux host. It remains under Artistic
License 2.0; see `licenses/Parrot-Artistic-2.0.txt` and the original license
and notices inside the complete included source archive. No relicensing of
Parrot under Boost is claimed. The supplied archive checksum is:

`ed78ba952fcb80611c46eb83974ac4a37c7be415818344dd6dac2a43761aaa8f`

The distributed runtime includes eight documented CMotive patches: initialize
IMCC scanner coordinates; preserve public embedding API callback state; correct
observed runtime undefined behavior and incomplete IMCC cleanup; reduce
IMCC register-use analysis cost; define integer word arithmetic without signed
overflow; synchronize alarm-counter reads with the alarm worker's mutex;
skip null-buffer copies for empty string exports while preserving allocated
encoding terminators; and zero newly grown debug-line storage before serialization.
The unchanged source ZIP, all complete patches,
exact input/output hash manifest and portable patch installer are included in
both source and runtime distributions. The modified Parrot files remain under Artistic 2.0;
recipients may redistribute their source under that original license, as
provided by section 4(c)(i). See `docs/PARROT-MODIFICATIONS.md` for the dated
change, exact hashes and reproducible application instructions.

Build configuration disables optional GMP, libffi, ICU, gettext, OpenGL,
readline, PCRE and zlib dependencies. The build script records the complete
configuration and output. Runtime integration uses the public embedding and
IMCC APIs, including bytecode compilation and serialization; it does not
require a separately invoked Parrot executable.

## XZ/liblzma

The codec dynamically links the host's liblzma. The liblzma implementation is
not copied into this project's C files. Normal builds use the installed SDK;
the tested Linux environment uses a small declaration-only adapter for stable
public buffer APIs because development headers are unavailable. API reference
URLs and the exact used declarations are in `src/exz.c`.

Any redistribution of a host's liblzma binary must retain that version's own
notices. The binary bundle relies on the installed system liblzma.so.5 and
does not ship a replacement.

## Source-built network and database libraries

The enabled native extension profile dynamically links the nine libraries
below. Exact upstream URLs, versions and SHA256 values are recorded in
[`3rd_party/lock.json`](3rd_party/lock.json). Original release archives are
included unchanged under `3rd_party/downloads/` in both source and runtime
distributions. The corresponding notice files below are also included in both.
The original sources contain any additional file-specific copyright notices.

| Component | Version | Original source archive in `3rd_party/downloads/` | Governing notice in `3rd_party/licenses/` |
|---|---|---|---|
| OpenSSL | 3.5.10 | `openssl-3.5.10.tar.gz` | `openssl-LICENSE.txt`: Apache License 2.0 |
| curl / libcurl | 8.24.0 | `curl-8.24.0.tar.xz` | `curl-LICENSE.txt`: curl license, inspired by MIT/X but with its own terms |
| nghttp2 | 1.71.0 | `nghttp2-1.71.0.tar.xz` | `nghttp2-LICENSE.txt`: MIT License |
| nghttp3 | 1.18.0 | `nghttp3-1.18.0.tar.xz` | `nghttp3-LICENSE.txt`: MIT License |
| ngtcp2 | 1.26.0 | `ngtcp2-1.26.0.tar.xz` | `ngtcp2-LICENSE.txt`: MIT License |
| libssh | 0.12.2 | `libssh-0.12.2.tar.xz` | `libssh-LICENSE.txt`: LGPL 2.1 or later, including the upstream OpenSSL linking exception |
| Net-SNMP | 5.9.5.2 | `net-snmp-5.9.5.2.tar.gz` | `net-snmp-LICENSE.txt`: the complete multipart permissive/BSD-style notice; all parts apply as specified |
| zlib | 1.4 | `zlib-1.4.tar.xz` | `zlib-LICENSE.txt`: zlib license |
| SQLite | 3.55.0 | `sqlite-autoconf-3550000.tar.gz` | `sqlite-LICENSE.txt`: upstream public-domain source notice, with separately licensed build-script notices described below |

OpenSSL 3.5.10 uses Apache 2.0, rather than the license used by pre-3.0 OpenSSL
releases. The full Net-SNMP notice is retained, including its distinct copyright
holders, binary-redistribution terms and non-endorsement clauses. SQLite's
deliverable library code is dedicated to the public domain; the amalgamation
archive also contains build scripts with separate notices. Those notices and
the upstream public-domain statement are retained in
`3rd_party/licenses/sqlite-3.55.0/`. No SQLite command-line shell is built or
distributed by this dependency recipe.

The library source archives have not been patched for this integration.
Configuration choices, shared-library builds, and the runtime search-path
adjustments are recorded separately. Installed ELF files use relative RUNPATHs;
their SONAME aliases are materialized as ordinary files for the archive format.
These packaging changes do not change the upstream licenses.

### Corresponding source and offline rebuilding

The source and runtime distributions include the same library source archives,
notices and portable recipe:

```sh
python3 3rd_party/build.py
```

That command verifies the locked cached archives and builds the native SDK
offline. It uses `3rd_party/build_native.py`, then performs the relocation audit
with `3rd_party/relocate.py`. The qualified recipe targets Linux x86-64 and
requires the ordinary system compiler/build prerequisites documented in
[`3rd_party/README.md`](3rd_party/README.md). Missing archives can be fetched
explicitly with `python3 3rd_party/build.py --fetch-only`; runtime commands never
download or compile a dependency. Build and verification receipts are retained
under `3rd_party/provenance/`, with their raw output under `3rd_party/logs/`.

The runtime bundle includes the native SDK under `3rd_party/install/`; the source
bundle carries source and recipes without claiming that its SDK has already
been built. The public system CA store, base operating-system libraries and
host liblzma remain separately supplied system prerequisites.

### libssh dynamic replacement and LGPL rights

CMotive uses libssh through its public interface and an independently replaceable
shared library. The supplied Linux SONAME is `libssh.so.4`; the SDK also contains
its development and full-version aliases. libssh is not statically merged into
CMotive's executable or bytecode. The full LGPL text and OpenSSL exception are
in `3rd_party/licenses/libssh-LICENSE.txt`, and the complete source is
`3rd_party/downloads/libssh-0.12.2.tar.xz`.

Recipients may modify and rebuild libssh under its applicable license. Use the
included source and recorded CMake/build arguments to produce an ABI-compatible
shared library, and replace the installed libssh SONAME and aliases in the
private shared-library directory before starting CMotive. The loader audit
records the exact directory used by a particular installation. CMotive does
not impose a restriction on reverse engineering needed to debug such library
modifications. Preserve libssh's license and notices, and distribute modified
libssh source under its applicable LGPL terms when redistributing it.

The locked hashes identify the tested upstream build. A recipient's rebuilt or
modified library changes those identities and requires fresh qualification for
that modified distribution; the old qualification receipts cannot describe it.
This evidence policy does not remove the recipient's right to use a compatible
replacement library. The upstream OpenSSL linking exception is preserved and
does not remove the other obligations attached to libssh.

## Dependency build tools and test-only packages

The native dependency build uses pinned CMake 4.5.1 and patchelf 0.19.3.0 tool
wheels. They are build tools, not libraries loaded by the CMotive interpreter.
Their exact wheels are included under `3rd_party/downloads/`, and their hashes
are in the `build_tools` section of `3rd_party/lock.json`.

CMake and its bundled components retain the texts in
`3rd_party/licenses/cmake-build-tool-*` and `cmake-component-*`. CMake's own code
uses its BSD-style license; the Python distribution wrapper and embedded
components retain their separate notices. The patchelf native program uses
GPL 3.0 or later, while its Python distribution wrapper uses Apache 2.0. Both
texts are retained as `patchelf-build-tool-1-COPYING` and
`patchelf-build-tool-0-LICENSE` in the same notice directory. The exact patchelf
corresponding source package is also included as
`3rd_party/downloads/patchelf-0.19.3.0.tar.gz`, including the native source,
CMake/Make inputs and Python packaging build descriptors.

Independent Python HTTP/2 and HTTP/3 peers and their supporting packages are
pinned separately in `3rd_party/test-tools-lock.json` and
`3rd_party/test-tools-requirements.txt`. They run in the test environment and are
not linked into or loaded by CMotive. The current distribution recipe carries
their pin/installation information, not the installed Python environment.

## Primary references for the added dependencies

The exact license texts were checked against the included release archives on
2026-12-13. Upstream reference locations include:

- [OpenSSL licensing](https://openssl-library.org/source/license/)
- [curl copyright and license](https://curl.se/docs/copyright.html)
- [nghttp2 source license](https://github.com/nghttp2/nghttp2/blob/v1.71.0/COPYING)
- [nghttp3 source license](https://github.com/ngtcp2/nghttp3/blob/v1.18.0/COPYING)
- [ngtcp2 source license](https://github.com/ngtcp2/ngtcp2/blob/v1.26.0/COPYING)
- [libssh licensing and linking](https://www.libssh.org/features/) and the exact
  `COPYING` file in the included 0.12.2 source archive
- [Net-SNMP licensing](https://www.net-snmp.org/about/license.html), supplemented
  by the complete notice from the pinned 5.9.5.2 source archive
- [zlib license](https://zlib.net/zlib_license.html)
- [SQLite public-domain statement](https://www.sqlite.org/copyright.html)

Neither this dependency inventory nor use of Boost for CMotive's own additions
describes the complete bundle as exclusively Boost-licensed.
