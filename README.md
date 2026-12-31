# CMotive-C-Frontend: interpreter phase two

Version **0.9.1-dev — interpreter phase two**. This development release implements the isolated CMotive
interpreter profile using the supplied **Parrot 8.2 VM**. Its production status
is determined by executed evidence in `PRODUCTION-READINESS.json`, rather than
by a release name or iteration count. Read `VERIFICATION.md` for the tested
scope and remaining qualifications.

Phase two integrates source-built XML, regular-expression and Unicode providers,
explicit IMAP4rev2 capability selection, file/console logging, binary stream I/O,
runtime failure call stacks, and an Apache 2 backend. Apache runs each request in
an isolated CMotive child process; its worker threads can serve concurrent
requests without sharing a Parrot interpreter. Direct concurrent in-process
embedding remains a separate requirement. Start with
[the phase-two guide](docs/PHASE2-GUIDE.md) and [Apache setup](apache/README.md).

## Numbered language examples (P2-153)

All 158 numbered frontend examples are included in [examples/numbered](examples/numbered/README.md).
The native CTest suite and the Unix example build command run the corpus, including
explicit expected compiler rejections. The pinned, unmodified upstream originals
are preserved in its source archive. See the corpus README for commands and limitations.

## Commands and interpreted images

| Installed component | Purpose |
| --- | --- |
| `bin/CMotive` | Native bootstrap and VM engine; loads the required runtime command image |
| `libexec/CMotive.exz` | Real Parrot bytecode command frontend that parses runtime options and dispatches execution |
| `bin/CMotiveBCC` | Native bootstrap and C compiler engine; loads the required compiler command image |
| `libexec/CMotiveBCC.exz` | Real Parrot bytecode command frontend that parses compiler options and dispatches compilation |

The two user commands are **CMotive** and **CMotiveBCC**. Both require their
corresponding `.exz` image. A missing or damaged image halts the command; there
is no alternate native command parser in a normal release build. The images
are XZ archives containing actual `.EXZCMOT` Parrot bytecode, not renamed native
executables. The lexer, type checker, code generator, archive codec and host
services remain C engine components. This architecture does not claim that the
compiler has been rewritten in CMotive or is fully self-hosting.

Neither command requires Python or a separately installed Parrot executable.
Python is used for development tests, independent expected-result models, and
release packaging. The supplied native CMotive compiler and native standard
library are not part of the application execution path.

## Quick start: Linux runtime distribution

Keep the entire extracted distribution tree together when moving it, including
`bin/`, `lib/`, `libexec/`, `stdlib/` and the private SDK under
`3rd_party/install/`. The executed binary target is the recorded Linux x86_64 host.
It requires compatible glibc, libm, system `liblzma.so.5`, `libstdc++.so.6` and
`libgcc_s.so.1`. The C++ runtime dependencies enter through the compiled ICU
common library even though CMotive's adapter uses ICU's C API. The included
Apache SDK also requires the system `libcrypt.so.1` ABI.

The inherited 0.9.0 provider/runtime set was built on Debian 13 with glibc 2.41
and GCC 14.2.0. Its historical inspection covered 122 ELF paths (75 distinct
contents), with symbol versions through GLIBC_2.38, GLIBCXX_3.4.30,
CXXABI_1.3.9 and GCC_3.0. A current archive needs its own measured loader and
relocation report; historical bounds do not qualify a newly packaged runtime. Rebuild
from source when the destination cannot satisfy the required ABIs. Native
Windows, macOS and ARM execution requires its own build and qualification
receipt.

Diagnostic builds can also retain the system `libcrypt.so.1` ABI inherited by
Parrot's link configuration. The loader audit recognizes that exact optional OS
dependency; the protocol, cryptography, compression and database providers must
still resolve inside the private installation. Sanitizer runtimes are separately
selected by the compiler and checked against their exact paths and hashes.

```sh
export PATH="$PWD/bin:$PATH"

CMotiveBCC examples/classes.CMOT -o examples/classes.exz
CMotive examples/classes.exz
# prints 42

CMotiveBCC examples/sample-example.CMOT \
    --link stdlib/CMotiveAndObjective.exz -o examples/sample-example.exz
CMotive examples/sample-example.exz

CMotiveBCC examples/sys-library-demo.CMOT \
    --link stdlib/Sys.exz -o examples/sys-library-demo.exz
CMotive examples/sys-library-demo.exz

CMotiveBCC examples/stl-library-demo.CMOT \
    --link stdlib/SysSTL.exz -o examples/stl-library-demo.exz
CMotive examples/stl-library-demo.exz

CMotiveBCC examples/formatted-output.CMOT \
    --link stdlib/Sys.exz -o examples/formatted-output.exz
CMotive examples/formatted-output.exz
```

The two command images can also be run explicitly through the interpreter:

```sh
CMotive libexec/CMotiveBCC.exz examples/classes.CMOT -o example.exz
CMotive libexec/CMotive.exz example.exz
```

The bootstrap locates its image from the actual executable location, independent
of the working directory or a forged `argv[0]`. Engine requests are staged until
the frontend interpreter has finished and been destroyed. Program exit status
and errors are returned to the caller without retaining a second live master VM.

## Source contract

Every interpreted source or included header has these exact boundary lines:

```text
#####CMotive
I32 main () {
    Println(42);
    Return 0;
}
#####CMotive-End
```

The markers must occupy the first and last lines, with exactly this case.
Boundary and encoding validation precede bytecode compilation and link loading.
A rejected source preserves an existing output archive. UTF-8 with LF or CRLF
is supported; see `docs/SOURCE-CONTRACT.md` for the complete byte-level contract.

`.CMOT`, `.CMTV`, `.HMOT` and `.HMTV` are accepted with case-insensitive filename
extensions. Marker matching remains case-sensitive. `--library` explicitly
selects a library; a header extension can also be a top-level compilation input.

## Three interpreted standard-library archives

| Archive | Contents |
| --- | --- |
| `stdlib/CMotiveAndObjective.exz` | Original 43 core headers, 36 public classes and 227 public methods, including numeric/encoding/Unicode/checksum/JSON/CSV/date/PCG/container algorithms |
| `stdlib/Sys.exz` | Interpreted Sys APIs for streams, files, filesystem, strings, numeric math, networking, logging, algorithms, exceptions, cooperative tasks and synchronization |
| `stdlib/SysSTL.exz` | Generic container APIs and template definitions for consumer-side typed specialization into Parrot bytecode |

Core algorithms execute as bytecode. Sys wrappers use a typed host gateway for
OS services; managed pointers are checked and copied rather than treated as raw
native addresses. Host resource handles belong to one interpreter instance.
Allocated strings have explicit ownership and checked release, while borrowed
parser/error results are copied into GC-managed snapshots.

The supplied generic STL used linear storage for its map/hash families and
sorted-vector storage for its tree families. The port preserves those source
contracts; names such as `HashDict` and `BTree` do not imply new hashing or
balanced-tree complexity guarantees. Specialized core `HashMapI64` and
`RedBlackTreeI64` retain their original algorithms. Consult the Sys/STL
implementation documentation for ownership, limits and complexity details.

Tasks use Parrot's cooperative scheduler. `Yield`, `Join`, scheduler-aware locks
and task exception propagation are part of this profile. They do not imply
parallel native execution; blocking host IO can block cooperative tasks.

## Typed formatted output

The typed output API supports multiple checked conversions, dynamic width and
precision, and a managed `Sys::IO::FormatArguments` collection. Version 0.9.1
adds numbered value, width and precision operands, including repeated values. Signed and unsigned 64-bit
integers, Double, genuine extended-precision Ldouble and managed strings retain
their types at the VM boundary. A request accepts at most 32 total typed slots,
including dynamic width/precision operands, and a 4,096-byte format; all format, count, type and destination-capacity checks
finish before formatted bytes are committed.

Bare implicit `cout.expect(format).write(...)` supports zero or multiple values.
The existing one-value path keeps its legacy formatting rules. After a program
imports the ordinary `Sys::IO::cout`, use `stream.ExpectValues(format); stream.write(&arguments)`
or `stream.WriteFormat(format, &arguments)` for the new collection API. The library also
exports `Formatter.Printf`/`Sprintf` and Sys IO/Stdio collection overloads, which
work with separately compiled, header-free consumers.

Arguments are evaluated once in source order. The collection copies numbers
and borrows strings; expired string owners are rejected before rendering. The
gateway snapshots strings and destinations to support defined aliasing. Host
console writes flush before returning to VM `Print`/`Println`, preserving output
order across the two paths. An operating-system write or flush failure can still
leave external output partially written; the staging guarantee applies to
validation failures. Width and string precision count bytes, including for UTF-8.

See `docs/FORMATTED-OUTPUT.md` for examples, conversion rules, error behavior and
the exact legacy/new API distinction. `%2$s:%1$d:%1$d` selects and reuses
typed arguments; `%3$*1$.*2$f` selects a value plus width and precision. Mixed
numbering, missing positions and incompatible reuse fail before output. The
`%n` writeback conversion, raw native addresses and arbitrary native varargs
are outside this API.

## Libraries, linking and native-edition isolation

```sh
CMotiveBCC examples/math.HMTV --library -o math.exz
CMotiveBCC examples/linked.CMTV --link math.exz -o linked.exz
CMotive linked.exz
# prints 55
```

`--link` bundles separately compiled `.LIBCMOT` members and typed interfaces.
Duplicate exports, conflicting members, unresolved executable imports, wrong
archive kinds and multiple entry points are rejected. Identical dependencies
are deduplicated. Acyclic module initialization follows dependency order;
mutually dependent modules are diagnosed. Recursion within a module is allowed.

Running any library archive, for example `CMotive stdlib/Sys.exz`, displays a
warning and exits nonzero before loading library code. Native CMotive objects,
shared libraries, native linker options and `NativeInclude` are rejected.
P2-156 accepts `Extern` on body-defined, ordinary package-scope interpreted
functions only (not the entry point, methods, or native foreign declarations).
Normal interpreted package/EXZ linkage and signature checking apply; the
decorator does not enable native ABI linkage or loading of external symbols.

## EXZ archive contract

Every `.exz` is one Unix XZ/LZMA2 stream with CRC64, minimally zero-padded to a
4096-byte physical boundary. Its binary container stores the actual sizes of
each member, interface and bytecode payload. Every internal extent is separately
zero-padded to a multiple of 4096 bytes.

An executable archive has exactly one `name.EXZCMOT` member, whose main entry
is emitted as the Parrot `cmotive_entry` subroutine. Other members are libraries
named `name.LIBCMOT`. A library-only archive has no executable member.

The reader validates lengths, integer bounds, reserved bytes, ordering, member
names, checksums, padding and the supported PBC header before invoking Parrot.
The runtime does not extract arbitrary filesystem paths from the EXZ container.

```sh
CMotive --inspect linked.exz
CMotive --verify linked.exz
xz --test linked.exz
```

This release uses **EXZ format 2 / compiler-interface ABI 7**. Previous ABI
archives must be rebuilt. The engine is pinned to Parrot 8.2 / PBC 13.1.
`docs/EXZ-FORMAT.md` specifies the exact layout and resource limits.

## Offline source build

The source package includes the unchanged original Parrot and frontend ZIPs.
The tested Linux Make path requires Python 3.12+, C/C++ compilers, Perl, GNU
Make, pkg-config, curl, readelf, ldd, unzip, sha256sum and liblzma, together with
standard Unix build utilities. The source distribution includes the exact
dependency archives and pinned CMake/patchelf build-tool wheels for Linux
x86_64, so the default build needs no network download. A small public-ABI
adapter supports the current Linux host when liblzma headers are unavailable.
See [the dependency build contract](3rd_party/README.md) for the external
providers, source provenance, licenses and supported build host.

```sh
sh tools/bootstrap.sh
sh tools/build_examples.sh
```

The build validates the original ZIP and all exact patch inputs, applies eight
reviewed Parrot patches, compiles all nine private dependency libraries, builds
the native engine and bytecode command images, and compiles all three standard
libraries. The portable patch installer uses
core Perl. Unknown or partially modified input trees are rejected before any
source target is changed.

The patches correct scanner initialization, reentrant embedding API state,
observed runtime undefined behavior and cleanup, IMCC register analysis
cost, defined integer word arithmetic, synchronized alarm-counter access,
empty-string exports with allocated encoding terminators, and deterministic
zero-initialized growth of serialized debug-line storage.
Complete changes and source/output hashes are supplied under Parrot's
original Artistic License 2.0 in `docs/PARROT-MODIFICATIONS.md` and `vendor/`.
Optional GMP, libffi, ICU, gettext, OpenGL, readline, PCRE and zlib integrations
are disabled in the qualified Make configuration.

For an existing extracted SDK:

```sh
sh tools/build_parrot.sh /absolute/path/to/parrot-master
make PARROT_SRC=/absolute/path/to/parrot-master
make PARROT_SRC=/absolute/path/to/parrot-master stdlib
```

A checked-in Visual Studio 2022/2026 solution, architecture/configuration-isolated
CMake presets and a Windows PowerShell/Python build entry point are provided.
See [Windows build candidate](windows/README.md). They require architecture-matched SDKs. The limited core CMake graph has been tested on Linux; Windows and other native OS/architecture builds remain unverified. Providing the Windows solution is not a claim that those builds passed. `tools/qualify_native.py` retains actual native
build/install/relocation results, source snapshots, host probes, CTest results and
semantic-suite logs. It refuses to treat a cross build, skipped required test,
renamed binary or status-only receipt as native execution evidence. Read
`docs/NATIVE-EVIDENCE.md` for the invocation and evidence contract.

## Extensive test suite

**`docs/TEST-SCENARIOS.md`** is the scenario catalog for the compiler, interpreter,
archive format, standard libraries, host boundary, runtime lifetime, installation
and releases. It maps each scenario to its expected observable outcome and test
implementation. Automated coverage and execution results are distinguished.

```sh
make qualify
python3 tools/qualify_race.py
python3 tests/replay_original_language.py
python3 tests/test_original_conformance.py
python3 tools/release_gate.py --require-production
```

`make qualify` builds the libraries and examples and runs the implemented Linux profile,
including independent arithmetic/encoding/container models, malformed inputs,
bytecode command images, Sys/STL execution, package-tool regressions, full-runtime
ASan/UBSan command tests and two independent clean source rebuilds. A test
receipt binds results to the exact source, tests, command binaries, bytecode
images, libraries and Parrot runtime. Changed inputs invalidate previous receipts.

Run `python3 tools/qualify_race.py` separately for the complete pinned TSan runtime,
native components and interpreted command/task suites. `make qualify` does not
run ThreadSanitizer. Run these qualification commands sequentially in one checkout: the race runner also snapshots generated test outputs, and concurrent regeneration correctly fails its input-integrity check. The seventh patch has a focused 187-check ASan/UBSan callback
and string-export PASS in `evidence/empty-export-after.json`. The complete
eight-patch Linux profile, full-command sanitizers, standalone TSan qualification
and two-clean-build comparison have separate current passing receipts in
`VERIFICATION.md`. The eighth
patch corrects the uninitialized debug tail exposed by the preceding clean-build
comparison. Earlier broad upstream results remain historical five-patch evidence.

Original source replay adds only the mandatory interpreter marker lines to the
unchanged supplied QA. Unsupported positive cases remain failures or gaps.
Negative cases must diagnose and preserve old output; a crash is not a passing
rejection. The native C component runner adds mutation corpora and sanitizer
runs. Full-runtime instrumentation is reported separately from adapter-only
instrumentation, including unavailable or environment-blocked checks.

## Production status

`PRODUCTION-READINESS.json` records the current decision and concrete blockers.
The 50-item `ITERATIONS.json` records workstreams, rather than inventing fifty
completed releases. Full original-language coverage, outstanding native targets,
and complete lifetime/race qualification must be supported by executed evidence
before the full requested release can be called production-ready.

The detailed language specification records any remaining unsupported types or
syntax. Parrot is a trusted-application runtime, not a hostile-bytecode sandbox;
archive checksums establish transport integrity, not publisher authentication.
The original Boost, MIT and Artistic notices remain separate and are included
with their sources. See `THIRD-PARTY-NOTICES.md` and `docs/LICENSE-REVIEW.md`.


## Network and web backend extension (0.8)

The interpreter now has typed, class-based `Sys::Network`, `Sys::SSH`,
`Sys::SNMP`, `Sys::TLS`, `Sys::QUIC`, `Sys::Web`, `Sys::Backend`, and
`Sys::Database` interfaces.
Their bytecode is included in the ordinary interpreted `Sys.exz` library.
External network/crypto/compression providers are separately source-compiled
under `3rd_party` and dynamically linked; the VM never downloads code at runtime.
The host gateway preserves managed handles, explicit buffer lengths, ownership
and resource limits. Native CMotive edition artifacts remain excluded.

See `docs/NETWORK-CLIENTS.md`, `docs/SSH-SNMP.md`, `docs/TLS-QUIC.md`,
`docs/WEB-BACKEND.md`, `docs/BACKEND-SERVICES.md` and `docs/DATABASE.md` for exact operations,
limits and remaining scope. Full IMAP4rev2 conformance, asynchronous transfers,
broader backend/database/gateway facilities and the prior production gaps
remain explicit work. A compiled dependency or passing local test is not a
blanket protocol, language-library or production qualification claim.

[The backend quickstart](docs/BACKEND-QUICKSTART.md) contains complete runnable
programs for HTTP/HTTPS, prepared SQLite queries and transactions, forms and
JSON, cryptography and gzip, with explicit compilation and execution commands.
[The 0.8 release notes](docs/RELEASE-NOTES-0.8.md) summarize the new facilities
and ABI/ownership migration requirements.

Build the pinned third-party SDK before `make`; the source distribution includes
the dependency lock, original source archives and build recipe. The default
Make profile requires those dependencies. `CMOTIVE_NETWORK=0` builds an explicitly
unavailable-feature profile for diagnostic portability work; it does not
qualify the requested networking functionality. Changing the build profile or
compiler/linker flags invalidates the Make configuration stamp and rebuilds
the public commands.

### Independent network test peers

The optional network test-peer tools are separate from the CMotive runtime.
Their retained wheel profile is Linux x86-64 / CPython 3.12. The source package
includes the exact cached wheels, hashes and licenses; prepare them offline with:

```sh
python3 3rd_party/prepare_test_tools.py
```

If the cache is absent, `--fetch` retrieves only the pinned HTTPS wheels. The
ordinary command performs no network fetch. The two CMotive commands load the
source-built C libraries under `3rd_party/install`, and never load these Python
test-peer modules.

Resource-owning classes use `Class Name NonCopyable`: use a pointer to share an
existing owner. Copy construction, assignment and by-value calls that would
duplicate ownership are rejected before output is published. See
[the ownership contract](docs/NONCOPYABLE.md). ABI 7 requires rebuilding older
interpreted applications and libraries together.

## Unified CMake build launchers

See [BUILDING.md](BUILDING.md) for the Windows batch matrix and native Unix Bash launcher, SDK preparation, and limitations.
