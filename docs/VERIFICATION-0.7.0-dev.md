> Historical 0.7 baseline report. Its execution identities do not qualify the later 0.8 source.

# CMotive interpreter 0.7.0-dev — verification report

**Delivery date: 2026-12-11.** Current qualification was executed against the
merged ABI 6 implementation. Historical diagnostics retain their original dates. This report describes the isolated CMotive
interpreter edition, its executable test suite and the evidence for the supplied
Linux build. It uses the complete **eight-patch Parrot 8.2 runtime** and
compiler-interface ABI 6.

## Release decision and executed scope

**Production readiness remains `NOT_GA`.** The implemented Linux profile and
production promotion are separate decisions. The release gate checks the exact
source, tests, native commands, bytecode images, libraries and runtime before
accepting a qualification receipt. Wider language compatibility, unavailable
native targets and complete leak qualification remain explicit requirements.
[Promotion rules](tools/release_gate.py), [evidence rules](docs/EVIDENCE-INDEX.md).

| Qualification | Observed outcome | Record |
| --- | --- | --- |
| Aggregate Linux profile | PASS — all 31 required jobs | [native-Linux-x86_64.json](evidence/native-Linux-x86_64.json) |
| Native and whole-runtime ASan/UBSan components | PASS — 16 ordinary + 16 instrumented results | [native-components.json](evidence/native-components.json) |
| Full-command ASan/UBSan | PASS — all 15 required suites | [sanitized-commands.json](evidence/sanitized-commands.json) |
| ThreadSanitizer | PASS — native host services, 7 VM components and 9 interpreted suites | [race-qualification.json](evidence/race-qualification.json) |
| Clean source rebuilds | PASS — both fresh builds; all 12 EXZs match each other and canonical bytes | [clean-build-reproducibility.json](evidence/clean-build-reproducibility.json) |
| Current evidence identities | PASS — source, test, binary and retained-build validation | [PRODUCTION-READINESS.json](PRODUCTION-READINESS.json) |
| Core API coverage | 227/227 public methods exercised | [stdlib-models-report.json](evidence/stdlib-models-report.json) |
| LeakSanitizer | BLOCKED — host thread suspension; zero completed leak checks | [native-components.json](evidence/native-components.json) |
| Other native hosts | NOT QUALIFIED — actual target execution remains required | [PRODUCTION-READINESS.json](PRODUCTION-READINESS.json) |
| Full production promotion | NOT_GA; production_ready is false | [PRODUCTION-READINESS.json](PRODUCTION-READINESS.json) |

The executing host is Linux x86_64. Exact compiler, runtime and source identities
are recorded below. No Windows, macOS, ARM or CMake/CTest execution follows from
providing build scripts or presets. An environment-blocked detector claims no
completed checks. [Native qualification](docs/NATIVE-RUNTIME-QUALIFICATION.md),
[CMake availability](evidence/native-cmake-availability.json).

Observed toolchain: cc (Debian 14.2.0-19) 14.2.0; glibc 2.41; Python 3.12.16.

| Executed runner | Seconds |
| --- | ---: |
| Aggregate Linux runner | 704.097 |
| Native/component runner, within the aggregate | 150.496 |
| Full-command sanitizer runner, within the aggregate | 218.165 |
| Independent complete TSan runner | 401.529 |
| Two-clean-build job, within the aggregate | 109.721 |

These are qualification-run durations on this host. Component jobs are included in the aggregate. The current TSan run rebuilt its fully instrumented runtime from the pinned original archive after the aggregate had finished; the rows must not be added as independent elapsed time or treated as application performance benchmarks.

## Changes completed in this batch

**Typed formatted output now supports multiple conversions.** The compiler
preserves I64, U64, Double, Ldouble and managed-string values through a closed
typed gateway. Formats can contain multiple sequential integer, character,
string and floating conversions, escaped percent, flags and static or dynamic
width/precision. A request accepts at most 32 total value slots, including star
operands, format text of at most 4,096 bytes excluding NUL, and a payload of at
most 1,048,575 bytes before the destination terminator. Signed and unsigned
values remain distinct, and genuine extended values are not converted
to Double for rendering. [Formatting contract](docs/FORMATTED-OUTPUT.md),
[host implementation](src/host_services.c).

The host validates the complete grammar, every argument type, exact argument
consumption and output/destination bounds before committing formatted bytes.
Each native formatting call handles one already-validated, statically typed
conversion. There is no unchecked forwarding of an arbitrary source argument
list into native varargs. The bridge snapshots the format, destination and
string inputs before invoking the service, so defined source/destination aliases
retain their intended values. Validation failures preserve output/destination;
an operating-system write or flush failure can still leave external I/O partly
committed. Generic managed-buffer writeback can also fail after validation if
allocation or a runtime API fails, so universal transactional rollback is not
claimed. [Host gateway](src/host_bridge.c),
[independent review](docs/ITERATION-07-REVIEW.md).

**FormatArguments adds a real separately compiled library API.** The managed
collection has capacity 32 and fluent Add overloads for signed/unsigned
integers, Double, Ldouble and strings. It copies numeric values and borrows
strings. Copies have independent record arrays, and Clear resets active records
and the count. The compiler validates collection lifetime, normalizes class-array
element pointers and checks captured string owners before entering the native
bridge. Deleted objects, expired string owners, invalid tags, invalid count,
wrong extent and malformed representation are rejected by the corresponding
checks. Fixed-prefix values retain descriptor-driven shape checks; closed
metadata-tag validation applies to the new typed tails and collection pointer.
This does not claim universal validation of arbitrary hostile PBC.
[Library source](stdlib/include/Sys/IO.HMOT),
[compiler integration](src/compiler.c),
[40-scenario actual-PBC gateway suite](tests/test_format_bridge.c).

The ordinary API includes Formatter.Printf/Sprintf, package IO and Stdio
forwarders, OStream.ExpectValues and WriteFormat, and collection-taking write
methods. Header-free consumers import the actual class/overload metadata from
Sys.exz; ordinary function-pointer binding also works. The shipped
[formatted-output example](examples/formatted-output.CMOT) compiles and executes
from the relocated package without installed headers. Its exact output is:

```text
CMotive | -7 | 18446744073709551615 | 1.25
buffer 0042:ok
```

**Legacy and explicit declarations retain their contracts.** Bare implicit
cout.expect(format).write(...) uses the new path for zero or multiple values.
Exactly one value retains the legacy single-value path, including its shorter
format limit and default-format behavior. An ordinary declaration wins normal
name resolution. In particular, Plugin Sys::IO supplies an actual cout object;
its multi-value API uses a FormatArguments collection through ExpectValues or
WriteFormat. The compiler does not silently create variadic overloads on an
ordinary object or intercept unrelated functions by name. Positional arguments,
unrestricted native variadics and a matching general multi-destination input
API remain outside the implemented subset. UTF-8 width/string precision count
bytes; byte truncation need not preserve a whole Unicode code point.
[Exact API distinctions](docs/FORMATTED-OUTPUT.md),
[compatibility audit](docs/ORIGINAL-LANGUAGE-BOUNDARIES.md).

**A real output-ordering defect was found and fixed.** Initial execution mixed
C FILE-backed host output and Parrot Print/Println. Host text could remain
buffered and appear after a later VM write. The shared host console completion
path now flushes actual output before returning to Parrot, while preserving the
caller's buffering settings. Legacy scalars, literal output, Ldouble output,
new typed output and builtin Print/Println have alternating order regressions.
Fifteen native console operations also exercise buffered-flush failure and
require -1 plus EBADF. The old failure logs remain available; no failing run is
rewritten as a passing result. A separate initial fixture mistake used unary
minus on an unsigned 2^63 literal; its correction declares the intended signed
value and preserves the existing type rules.
[Initial output](evidence/iteration-07-formatted-output-first.log),
[ordering failure](evidence/iteration-07-output-order-before.log),
[legacy ordering failure](evidence/iteration-07-output-order-legacy-before.log),
[final focused output](evidence/iteration-07-formatted-output.log).

**Independent review exercised lifetime and evaluation order.** Eight retained
source probes cover deleting an earlier string from a later argument, format
validation before versus after argument evaluation, borrowed-string mutation,
returned or temporary expired class owners, imported class-array element
normalization, one-past rejection and collection-copy behavior. They preserve
exact source, raw compiler/runtime stdout/stderr, commands, statuses, expected
output and before/after SHA-256 identities for the relevant product files.
All eight passed, and those identities stayed unchanged. The compiler/runtime
suite adds 44 groups and the library suite 26 groups. These focused observations
are supplemented by the final aggregate and instrumented executions reported
above. [Retained probe manifest](evidence/iteration-07-review/manifest.json),
[44-group suite](tests/test_formatted_output.py),
[26-group library suite](tests/test_format_library.py).

**The release gate now requires the new work throughout qualification.** Both
Python suites must pass the Linux aggregate, full-command ASan/UBSan, TSan and
native-platform receipt workflows. The actual-PBC format bridge is required in
ordinary, whole-runtime ASan/UBSan and whole-VM TSan components and in native
CTest. An independent wiring review checked the producer/validator sets: 31
aggregate jobs, 32 ordinary/instrumented component results, 15 instrumented
command suites, 8 TSan components and 9 interpreted TSan suites. A complete
native-platform receipt now requires 73 commands, 26 semantic suites and 14
CTest components; providing those rules is not an execution claim for another
host. [Review](docs/ITERATION-07-REVIEW.md),
[native evidence contract](docs/NATIVE-EVIDENCE.md).

**ABI 6 prevents mixing incompatible generated helpers.** Command versions,
both bytecode command images, three standard libraries, installed examples,
clean-build checks and package metadata use the new interface revision. All
previous ABI archives must be rebuilt. The outer EXZ format remains version 2.
The prior ABI 5 class-array and historical-syntax work remains part of the
regression workload, including initialized-prefix cleanup, stable destination
references, managed task cleanup and unsigned offset bounds.
[EXZ interface](docs/EXZ-FORMAT.md),
[earlier lifetime review](docs/ITERATION-06-REVIEW.md).

**Native task parallelism received an ownership audit, not an implementation
claim.** The source-backed next-packet audit examines Parrot worker interpreters,
Proxy PMCs, task roots, continuation resumption and shutdown. It identifies
conditions that must be proved before replacing cooperative scheduling. Its
proposed harness and checks remain future work; an audit does not establish
simultaneous safe callbacks or remove the parity blocker.
[Native-task ownership audit](docs/ITERATION-07-NATIVE-TASK-AUDIT.md),
[continuation plan](docs/PRODUCTION-FOLLOWUP.md).

## Delivered architecture and requested file behavior

The implementation uses the supplied Parrot 8.2 VM and produces actual Parrot
PBC 13.1. `CMotive` and `CMotiveBCC` are the two installed commands. Their native
bootstraps load mandatory `libexec/CMotive.exz` and `libexec/CMotiveBCC.exz`
command images. Those real bytecode frontends parse options and stage typed
engine requests. The frontend VM is destroyed before the requested compiler or
application engine operation runs. The lexer, type checker, code generator,
archive codec and host services remain C components; this is not a claim that
the whole compiler is self-hosted in CMotive.
[Architecture](README.md), [Parrot integration](docs/PARROT-INTEGRATION.md).

| Requirement | Implemented contract and observable result |
| --- | --- |
| Interpreter source extensions | `.CMOT`, `.CMTV`, `.HMOT` and `.HMTV`; filename extension matching is case-insensitive |
| Mandatory envelope | Exact case-sensitive first line `#####CMotive` and last line `#####CMotive-End` |
| Invalid envelope | Stop before compilation and link loading; return failure and preserve an existing output archive |
| Archive compression | One Unix XZ/LZMA2 stream with CRC64, followed only by minimal zero padding to 4096 bytes |
| Internal member padding | Headers, interface extents and bytecode extents use independently checked 4096-byte alignment and zero padding |
| Program entry | Exactly one `.EXZCMOT` member with emitted `cmotive_entry`; additional members may be `.LIBCMOT` libraries |
| Library archive | Only `.LIBCMOT` members, no executable entry; running one warns and exits nonzero before initialization |
| Separate compilation | Typed interface metadata and actual library bytecode travel together; imports, duplicate exports and dependency cycles are checked |
| Native-edition isolation | Native objects, native linker options, `NativeInclude` and foreign native symbols are rejected |
| Command image integrity | Missing or damaged command images stop execution; there is no normal-release fallback native option parser |
| Formal arguments | Zero-argument main or checked integer argc plus `Char**`; UTF-8 bytes, empty arguments, NUL termination and final Null entry preserved |

These contracts are specified in [SOURCE-CONTRACT.md](docs/SOURCE-CONTRACT.md),
[EXZ-FORMAT.md](docs/EXZ-FORMAT.md) and
[SUPPORTED-LANGUAGE.md](docs/SUPPORTED-LANGUAGE.md). The archive is **EXZ format 2 /
compiler-interface ABI 6**. Earlier ABI archives require rebuilding. Format
validation checks actual lengths, safe member names, ordering, reserved bytes,
hashes, XZ stream boundaries, padding and the supported PBC header before VM
loading. Format consistency checks do not authenticate a publisher.

Applications and both commands run without Python or a separately installed
Parrot executable. Python is a development test/oracle/packaging dependency.
The Linux runtime package still needs compatible system libraries, including
glibc/libm and `liblzma.so.5`. Its relocatable layout keeps `bin/`, `lib/`,
`libexec/` and `stdlib/` together. [Runtime usage](README.md).

## Source provenance and licensing

The project retains the original supplied Parrot archive and frontend archive,
with byte hashes and a reconstructible patch chain. The original Parrot ZIP
SHA-256 is
`ed78ba952fcb80611c46eb83974ac4a37c7be415818344dd6dac2a43761aaa8f`.
The preserved frontend ZIP SHA-256 is
`555e81bf59f4b99d80765d01cb7dbb35797ddd35507076297dfa1364843a8c0f`.
The supplied core's 43 header bodies preserve their original content apart
from the required interpreter envelopes.
[Input archive audit](evidence/input-archive-audit.json),
[core provenance](stdlib/SOURCE-PROVENANCE.json),
[original implementation audit](docs/ORIGINAL-LANGUAGE-BOUNDARIES.md).

The new interpreter work and original core retain Boost Software License 1.0
notices. The supplied frontend retains its MIT notice. Parrot and its modified
files retain Artistic License 2.0, with original source, complete patches,
modification descriptions and reconstruction instructions. This is a
distribution of separately licensed components; Parrot has not been relicensed
under Boost. The source, complete eight-patch chain and reconstruction instructions accompany
the notices. [License review](docs/LICENSE-REVIEW.md),
[third-party notices](THIRD-PARTY-NOTICES.md),
[Parrot modifications](docs/PARROT-MODIFICATIONS.md).

### Frozen build identities

| Identity | SHA-256 |
| --- | --- |
| Complete source/build fingerprint | befcbecd2ed2968a0991e0f60f18a7719bb439a1c568c8b30a9c30c7fa5fa4c9 |
| Test/qualification fingerprint | b194bf7dbe1e4ccab279bb072366661f43d1be509140aded640594eb2e3a7b3e |
| Eight-patch manifest | d0a72848b42985ab0598396585157af3272100b248661242b7eb842fa880ffe7 |
| Canonical Parrot library | 4555e0eef596830ceb833e7ad1c30a771491fd1d3f3e3ba7218615ed351ead34 |

All eight command/runtime/library/image hashes are recorded in [PRODUCTION-READINESS.json](PRODUCTION-READINESS.json).

The exact patch-manifest SHA-256 is
`d0a72848b42985ab0598396585157af3272100b248661242b7eb842fa880ffe7`.
The eight patches cover 30 distinct source targets. Later patches extend an
explicit digest chain where they touch an earlier target; the installer rejects
unknown or partly applied changes before writing any target.

## Implemented language and library scope

The current compiler handles typed overloads, defaults, canonical package/type
identity, Const qualification, Enum/Switch, explicit template specialization,
managed callbacks, classes with single public inheritance, virtual/pure methods,
generated accessors, operators, exceptions and managed object lifetime. Scope,
full-expression, constructor-failure, global and task-local cleanup have explicit
tests. Copying class values preserves the documented value/reference distinction;
resource-owning pointers do not acquire an invented deep-copy policy.
[Supported language](docs/SUPPORTED-LANGUAGE.md),
[compiler semantic tests](tests/test_compiler_semantics.py),
[completion regressions](tests/test_language_completion.py).

Recent compatibility work includes `Target`/`Hit`, `Dynamic Struct`/`Expand`,
function-local `Global`, actual per-task `Tstore`/`ThreadStore`, unevaluated
`Sizeof`, original decorator spellings, integer literal suffixes, direct
binary32 `F`/`f` literal rounding, and historical Volatile spellings. Float,
Double and Ldouble are distinct values. The qualified Ldouble profile uses a
checked canonical 16-byte little-endian x87 binary80 payload, with direct
Float conversion and normalized padding. Unsupported native long-double
formats fail explicitly. [Numeric/storage contracts](docs/SUPPORTED-LANGUAGE.md),
[extended precision tests](tests/test_sys_extended.py).

| Interpreted archive | Scope |
| --- | --- |
| `stdlib/CMotiveAndObjective.exz` | Original implemented core: 43 headers, 36 public classes, 227 public methods |
| `stdlib/Sys.exz` | Interpreted IO with typed formatted-output collections, files/filesystem, strings/wide strings, math, networking, logging, algorithms, exceptions, tasks and synchronization |
| `stdlib/SysSTL.exz` | Managed generic collections and compatible functional APIs; archived generic definitions are specialized into executable PBC by consumers |

All concrete library execution uses Parrot bytecode. Sys OS operations use a
closed typed C host gateway with owner checks, bounded buffers, checked scalar
widths and validated writebacks. Owned strings have explicit release; borrowed
parser/error strings become managed snapshots. The host registry is not an
arbitrary native function lookup facility.
[Standard-library scope](docs/STANDARD-LIBRARY-SCOPE.md),
[Sys contracts](docs/SYS-STDLIB.md).

Managed tasks cooperate on an owning interpreter. `Start`, `Join`, `Detach`,
`Current`, `Yield`, task-local storage and scheduler-aware locks are implemented;
they do not promise simultaneous native OS-thread callbacks. Blocking host IO
can block other cooperative tasks. Generic collection complexity is documented
from its actual storage: the names of original map/hash/tree facades do not
imply that every facade acquired a hash table or balanced tree.
[Task and collection contracts](docs/SYS-STDLIB.md).

The original supplied core also contained a **174-module D/Phobos porting
backlog**, not 174 completed CMotive modules. Its historical categories are
preserved verbatim: 28 partial, 87 deferred, 13 direct-port blockers, 34 upstream
support, 3 deferred OS service and 9 excluded dependency wrappers. The new Sys
services do not establish full Phobos package/API parity.
[Scope explanation](docs/STANDARD-LIBRARY-SCOPE.md),
[original inventory](docs/ORIGINAL-PHOBOS-INVENTORY.json),
[original backlog](docs/ORIGINAL-PHOBOS-BACKLOG.md).

## Extensive scenario suite

The catalog defines **382 uniquely identified scenarios in 19 sections**. Each
row states setup/action, required observable result, automation mapping and
status. This is a scenario inventory, not a claim that 382 native-platform or
detector checks have all run. Rows explicitly identify automated, manual/native,
blocked, known-defect and historical scope.
[Complete scenario catalog](docs/TEST-SCENARIOS.md),
[CSV export](docs/TEST-SCENARIOS.csv),
[catalog validation](evidence/iteration-07-scenario-catalog-validation.json).

| Scenario area | Defined scenarios |
| --- | ---: |
| Source envelope, encoding and filenames | 14 |
| Include resolution and preprocessing | 15 |
| Scalar semantics and numeric boundaries | 23 |
| Functions, overloads, defaults and qualifiers | 20 |
| Objects, arrays, control flow and destruction | 29 |
| Module interfaces and archive linking | 11 |
| EXZ, XZ and padding | 14 |
| Actual command bytecode and dispatch | 18 |
| Host service boundary and resource lifetime | 13 |
| Sys behavior and independent algorithms | 21 |
| Tasks, locks and scheduling | 18 |
| Public embedding, callbacks and VM cleanup | 18 |
| Native process, filesystem and installed layout | 12 |
| Pinned sources, packages, evidence and repeatability | 16 |
| Performance, endurance and failure recovery | 7 |
| Class-value arrays and ownership | 40 |
| Historical source-form compatibility | 14 |
| Native evidence and ABI transition | 19 |
| Typed formatted output, managed collections and gateway | 60 |
| **Total** | **382** |

The tests combine exact program stdout/status checks, rejection diagnostics and
old-output preservation, independent Python integer/encoding/container models,
original unchanged QA, compiler/preprocessor mutation corpora, independently
decoded EXZ containers, actual PBC execution, native lifetime probes and whole-VM
instrumentation. A rejected program must fail in a controlled way; a crash does
not qualify as a successful negative test. A check-only acceptance is retained
separately from an executed program result.
[Scenario definitions](docs/TEST-SCENARIOS.md), [evidence rules](docs/EVIDENCE-INDEX.md).

## Executable suites and independent reference coverage

The following inventory identifies the required workloads and their evidence
records. Their observed final outcomes are given in the qualification table
above. Scenarios, test groups, cases, TAP plans and individual assertions measure
different things and are not combined into one inflated total.

| Suite | Defined workload | Record |
| --- | --- | --- |
| End-to-end integration | 11 groups; 1,024 independent arithmetic cases | `evidence/integration-report.json` |
| Compiler semantics | 41 groups | `evidence/compiler-semantics.log` |
| Language completion | 58 groups | `evidence/language-completion.log` |
| Numeric edges | 1,342 cases, including 40 required traps | `evidence/numeric-edges.json` |
| Preprocessor behavior | 13 groups | `evidence/preprocessor.log` |
| Driver hardening | 21 groups | `evidence/driver-hardening.log` |
| Independent EXZ checks | 8 groups | `evidence/exz-independent.log` |
| Actual command images | 24 groups | `evidence/tool-images.log` |
| Formal main arguments | 11 groups, including empty and Unicode arguments | `evidence/main-arguments.log` |
| Sys | 22 groups | `evidence/sys-stdlib.log` |
| SysSTL | 10 groups | `evidence/sys-stl.log` |
| Original functional Sys compatibility | 9 groups | `evidence/sys-compatibility.log` |
| Extended precision | 8 groups | `evidence/sys-extended.log` |
| Original preprocessor QA | 24 unchanged programs; 192 original assertion markers | `evidence/original-preprocessor-replay.json` |
| Original language QA | 44 positive groups / 736 assertions; 48 negative cases | `evidence/original-language-replay.json` |
| Original conformance | 43 check-only inputs; 15 separate executable semantic probes | `evidence/original-conformance.json` |
| Core stateless replay | 1,776 cases / 169,132 assertions | `evidence/stdlib-replay-report.json` |
| Core stateful models | 13 groups / 4,461 assertions | `evidence/stdlib-models-report.json` |
| Patch installer | 14 groups, including exact five-, six- and seven-patch upgrades | `evidence/parrot-patches.log` |
| Evidence rejection rules | 20 groups | `evidence/release-evidence.log` |
| Distribution-tool regressions | 12 groups | `evidence/distribution-tools.log` |
| Class-value arrays, shutdown and offsets | 52 groups, including cross-library cases | `evidence/class-value-arrays.log` |
| Historical source forms | 18 groups, including five unchanged archived examples | `evidence/legacy-compatibility.log` |
| Independent array models | 3 groups; 720 value observations plus lifetime/task traces | `evidence/array-value-models.log` |
| Typed formatted output | 44 groups | `evidence/formatted-output.log` |
| Managed formatting library | 26 groups | `evidence/format-library.log` |
| Native evidence verifier | 28 synthetic regression groups; no foreign-host execution claim | `evidence/native-evidence.log` |

The two core suites collectively exercise all **227 public methods**. That is
API method coverage, not proof of all input combinations. Stateful models check
operation sequences, transitions and contents, rather than only successful
return codes. The historical native baseline's 1,505,040 assertions are baseline
capture evidence and are not counted as interpreter assertions.
[API baseline](stdlib/api-baseline.json),
[replay receipt](evidence/stdlib-replay-report.json),
[model receipt](evidence/stdlib-models-report.json).

The driver suite now verifies library refusal before observable initialization,
with a linked positive control proving that the initializer really runs when
appropriate. Duplicate and diamond imports must retain exactly one copy of each
module and initialize each once, before dependent globals and main. A further
regression checks complete EXZ reproducibility across separate compiler
processes and allocator patterns. All **21 driver groups passed against the
rebuilt ABI 6 canonical commands** within the complete qualification run.
[Driver regressions](tests/test_driver_hardening.py).

### Original example inventory

The separate inventory preserves all **165 original example/header bodies**,
adding only required envelopes. It records **152 accepted check-only inputs and
13 rejections; zero examples were executed by this inventory**. Rejections are
categorized as six unsupported grammar/API cases, one intentional native boundary,
three include-policy cases, two unresolved supplied fixtures and one stricter
semantic-validation case. Their original implementation assessments remain visible.
Five additional unchanged historical examples execute in the separate legacy suite.
[Inventory](docs/ORIGINAL-EXAMPLE-INVENTORY.md),
[machine-readable inventory](evidence/original-examples-inventory.json).

ABI 5 introduced, and ABI 6 retains, the audited class-value array, opaque Dynamic/Type alias, flat nested
class, untyped New() and dollar-prefixed method implementations. Finite source inventories do
not prove exhaustive language parity. Cooperative scheduling and bounded typed
formatting still differ from the original native execution profile, and documented
unsupported forms remain explicit.
[Source-boundary audit](docs/ORIGINAL-LANGUAGE-BOUNDARIES.md).

## Native and instrumented runtime validation

The component runner requires **16 ordinary plus 16 ASan/UBSan component
results**. VM-facing instrumented components use a freshly built, fully
instrumented Parrot library with pinned source/patch identities. Native
components that do not invoke a VM retain that narrower instrumentation scope.
The final executed outcomes and identities are in the qualification table and
nested receipt.
[Component receipt](evidence/native-components.json).

| Component | Workload per applicable run |
| --- | --- |
| EXZ codec | 8,896 checks |
| Platform | 43 native checks plus process-launch/relocation cases |
| Compiler boundary corpus | 1,513 cases: 71 accepted, 1,442 rejected; 6,318 checks |
| Preprocessor boundary corpus | 4,105 cases |
| Host services | 35,183 checks, including descriptor consistency and formatting; not 35,183 distinct scenarios |
| Extended host gateway | 142 checks across 14 scenarios |
| Typed formatting gateway | 441 checks across 40 real-PBC scenarios |
| Embedding | 86 checks |
| Repeated embedding lifetime | 36 complete runs / 3,096 checks |
| Isolated compile/run/error lifecycle | Seven paths, 36 complete lifetimes each; post-warmup allocation samples flat |
| Master VM lifetime | 36 complete create/use/destroy cycles |
| Public API callbacks and encoded-string exports | 187 checks |
| Alarm delivery/shutdown | 36 complete VM lifetimes and 72 real alarms; polling check count varies |
| File offsets | 49 independent two-word cases |
| RNG | 10,000 independently calculated samples |
| Integer opcodes | 1,269 modular word-arithmetic expectations |

Flat retained allocation samples help identify growth in the exercised paths.
They do not replace LeakSanitizer or prove complete absence of leaks. The
independent clean and intentionally leaking probes both failed host thread
suspension requirements, so the recorded leak status is BLOCKED and the
number of completed leak checks is zero.
[Native runtime qualification](docs/NATIVE-RUNTIME-QUALIFICATION.md),
[retained iteration-06 independent host probe](evidence/qualification-preflight-06.json).
That earlier recheck recorded denied thread attachment with TracerPid zero; it is not
evidence that a debugger was attached.

### Actual findings and corrections during qualification

Whole-VM ThreadSanitizer detected a real race in the supplied runtime's alarm
counter: its writer held `alarm_lock`, while `Parrot_alarm_check` read the same
counter without synchronization. The sixth patch snapshots the counter once
under the existing portable mutex. Notification and shutdown joining remain
outside that lock. A dedicated regression reproduces the old race, then
exercises real alarm delivery and complete shutdown against the correction.
[Before-fix evidence](evidence/alarm-synchronization-before.json),
[corrected focused evidence](evidence/alarm-synchronization-after.json),
[alarm regression](tests/test_parrot_alarm.c).

A later six-patch TSan run completed its required native/VM components but one
5,200-cycle allocation/snapshot program exceeded a 30-second harness limit.
That workload is unchanged; only its bounded allowance increased to 180 seconds.
The retained timeout remains a failure, and current results come from a new
complete run. Clean and intentionally racy independent probes verify detector
availability before actual component and interpreted-task execution.
[Retained timeout](evidence/race-qualification-six-patch-timeout.json),
[stress fixture](tests/test_sys_stdlib.py),
[full TSan runner](tools/qualify_race.py).

A historical eight-patch TSan run passed all its required executed component and interpreted
suites, but its final integrity check correctly returned FAIL: concurrent core
replay/model tests regenerated 87 `tests/generated` EXZ files after the TSan
snapshot was captured. Source, tests, canonical binaries, snapshot artifacts and
the instrumented runtime stayed unchanged. The failed receipt and diagnosis
are preserved. The current standalone qualification uses the complete
eight-patch runtime with the same integrity checks; its final outcome is
recorded separately and is not inferred from the historical suite passes.
[Retained integrity failure](evidence/race-qualification-eight-patch-concurrent-generation.json),
[generated-file diagnosis](evidence/race-concurrent-generation-diagnosis.json).

Full-command ASan/UBSan exposed a second defect in
`Parrot_str_to_encoded_cstring`: a zero-length `memcpy` received a null source
pointer. The seventh patch guards the copy by its actual length while still
allocating export storage and writing the complete encoding terminator. The
187-check public callback/export fixture covers empty ASCII, UTF-8, UTF-16 and
UCS-4 values, nonempty text and embedded NUL bytes. Its focused instrumented
pass and original failure remain separately recorded.
[Original full-command failure](evidence/sanitized-commands-six-patch-empty-string.json),
[focused corrected result](evidence/empty-export-after.json),
[permanent fixture](tests/test_parrot_callback.c).

The third finding came from two fresh seven-patch source builds. Both compiled
and executed all examples, but five of the 11 full archive comparisons failed.
Core/Sys payloads and a specialized STL application differed in one byte of
their final debug-line word; interfaces and executable instructions matched.
IMCC reserves an extra debug word, but growth of existing storage used a
nonzeroing allocator. The unused word therefore depended on prior heap contents
and was serialized into PBC.
[Preserved failed clean-build receipt](evidence/seven-patch-before-repro-fix-clean-build-reproducibility.json).

The eighth patch keeps the existing allocator and zeroes only newly grown debug
storage. Existing entries, shrinking/equal-size behavior, source mappings,
array lengths and serialization format are preserved. The regression compiles
a four-function program in separate processes with allocator patterns 17, 85,
170 and 239, fixed module identity and different output paths. It requires
identical PIR and complete EXZ bytes, stdout `20`, and exit zero for each result.
The unchanged seven-patch runtime produced four different archives and failed
only the byte-equality requirement. The historical rebuilt eight-patch command
passed the regression within its then-20-group driver run. The current ABI 6
driver suite has 21 groups, and the current clean-build receipt records the full
comparison of all 12 shipped EXZs.
[Before-fix regression](evidence/debug-growth-driver-before.json),
[patch description](docs/PARROT-MODIFICATIONS.md),
[driver fixture](tests/test_driver_hardening.py).

The broad upstream ASan/UBSan run covered 446 files and 14,277 TAP tests on the
historical five-patch runtime, with an independently reproduced AF_UNIX host
restriction and retained upstream skips/TODOs. It is historical breadth
evidence, not a final eight-patch all-suite PASS. The known upstream Task.wait
continuation problem also remains documented; CMotive uses its separately
tested cooperative path.
[Historical upstream receipt](evidence/parrot-upstream-five-patch-sanitizer.json),
[task-path proof](evidence/parrot-task-proof.json).

## Clean builds, packages and evidence integrity

The aggregate Linux runner requires 31 jobs. Its whole-command sanitizer run
consumes the pinned instrumented runtime produced by the native component
runner. The clean-build job performs two separate offline source-only builds,
checks that each command loads its own runtime, and compares **12 EXZ outputs**:
two command images, three standard libraries and seven examples. Native executable
hashes are recorded, but the intended byte-reproducibility claim concerns those
EXZ artifacts. The actual final comparisons and outcomes are recorded in the
qualification table and clean-build receipt.
[Aggregate runner](tools/qualify_linux.py),
[clean-build runner](tools/check_clean_build.py).

Each final receipt binds source, tests, binaries, command images, libraries,
runtime/configuration, executed commands and log hashes. The gate additionally
validates retained snapshot bytes and build provenance. A synthetic receipt
used to test a rejection rule is not a real implementation qualification result.
Changed inputs require fresh matching results; a `PASS` label alone is
insufficient. [Release gate](tools/release_gate.py),
[receipt regression tests](tests/test_release_evidence.py).

The distribution checker also executes the new formatted-output example both
precompiled and freshly compiled from the relocated, header-free package. It
validates the complete package manifest and independently
decodes EXZ records, then runs from a Unicode/spaced relocation with an empty
PATH and cleared loader overrides. It compiles fresh consumers, executes command
images directly, rejects all three library archives as programs, preserves old
output after a bad marker and rejects a missing compiler image. Validation under
Python optimization is a separate required check so removable Python `assert`
statements cannot silently disable validation.

Distribution checks occur **after packaging** and are recorded in the source
package's `evidence/distribution-check.json` and optimized equivalent. Each
receipt identifies the actual tested ZIP hash and observed results. A successful
build or package creation is not reported as a successful distribution check.
The source package is then refreshed with those receipts while preserving the
exact runtime ZIP bytes that were checked.
[Distribution checker](tools/check_distribution.py),
[package builder](tools/package_release.py).

## Reproduction commands

From the source-package root on a supported Linux build host:

```sh
sh tools/bootstrap.sh
sh tools/build_examples.sh
make qualify
python3 tools/qualify_race.py
python3 tools/release_gate.py --require-production
```

The last command deliberately exits nonzero while production blockers remain.
It must not be interpreted as a failure of a separately passing bounded Linux
suite. Native Windows/macOS/ARM qualification requires the actual target host,
its native dependencies and the native qualification workflow.
[Build/test instructions](README.md),
[native qualification runner](tools/qualify_native.py).

Individual failure reproductions and extended matrices are mapped by scenario
ID in [TEST-SCENARIOS.md](docs/TEST-SCENARIOS.md). Logs and JSON receipts retain exact
commands, seeds, artifact identities and observed results where applicable.

## Fifty-workstream ledger and remaining promotion work

The requested 50 iterations are represented as a **50-item implementation and
qualification ledger**. Its recorded
42 implemented/tested workstreams, 5 partial and 3 not qualified distinguish
completed bounded work from unresolved acceptance requirements.
[Ledger](ITERATIONS.json).

| Promotion blocker | Remaining requirement |
| --- | --- |
| ORIGINAL_LANGUAGE_PARITY | The identified source-form gaps are implemented and currently tested. Cooperative task execution and bounded typed formatting still differ from the original native profile; finite QA is not exhaustive parity. |
| NATIVE_PLATFORM_QUALIFICATION | Native execution remains unqualified for Windows-x86_64, Windows-arm64, macOS-x86_64, macOS-arm64, Linux-arm32, Linux-arm64. |
| LEAK_QUALIFICATION | Independent clean and intentional-leak probes both fail thread suspension/ptrace permissions. No leak checks are counted as complete. |

| Remaining scope | Concrete completion needed |
| --- | --- |
| Original-language parity | Resolve remaining task/format execution-profile differences with real implementation and independent tests; retain explicit unsupported grammar boundaries |
| Broader library scope | Complete separately scoped missing CMotive APIs and the inherited Phobos backlog where required; similar module names do not establish parity |
| Debugging | A complete source-level debugger remains unqualified |
| Upstream runtime breadth | Preserve documented path restrictions, historical scope, skips and blocked cases; qualify newly changed relevant paths |
| Leak qualification | Execute a supported leak detector on a host that permits its required thread operations |
| Native Windows | Execute VS2022 x86_64 and ARM64 build, runtime, installation and relocation tests |
| Native macOS/ARM | Execute macOS x86_64/ARM64 and Linux ARM32/ARM64 qualification with actual native SDK/number layouts |

The previously identified class-array and legacy source-form implementations
remain tested. This batch adds typed multi-argument output and managed collections. Cooperative scheduling and bounded typed formatting remain explicit
execution-profile differences. Native long-double requirements, inherited broader
library scope and source debugging also remain visible. The source-backed
[production follow-up plan](docs/PRODUCTION-FOLLOWUP.md) identifies concrete next
implementation packets, environment prerequisites and acceptance evidence.
[Language audit](docs/ORIGINAL-LANGUAGE-BOUNDARIES.md),
[library scope](docs/STANDARD-LIBRARY-SCOPE.md).

Passing finite supplied QA, counting 50 workstreams, or producing downloadable
archives does not establish missing platform, compatibility or detector
evidence. The current production decision remains tied to the explicit gate
requirements and the exact artifacts described by this report.
[Machine-readable readiness](PRODUCTION-READINESS.json),
[promotion rules](tools/release_gate.py).


## Saved continuation and evidence restoration

The complete source and Linux runtime packages are paired with a separate
qualification-evidence archive. The latter retains the measured instrumented
SDKs, snapshots, native test binaries, raw logs and source/artifact hashes needed
to inspect the executed evidence. Receipts preserve their original absolute
SDK anchors. Revalidation of that retained closure requires restoration at its
recorded original root; moving a build to another directory requires fresh
qualification. Arbitrary-path extraction replay is not claimed.

The durable continuation record identifies the exact saved source/runtime and
evidence archives by file ID, SHA-256 and version. Scheduled continuation is
configured to avoid overlapping an active work lease, preserve newer edits and
advance a concrete source packet or a newly available native qualification.
The full production goal remains open. A scheduled task is a continuation
mechanism, not a guarantee that the current process runs uninterrupted after a
session closes or that unavailable native hosts become available.
