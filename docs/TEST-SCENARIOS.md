# CMotive interpreter and bytecode compiler: test scenarios

## Purpose and interpretation

This is the executable-test map and release qualification plan for the isolated
CMotive interpreted profile. It covers the C frontend, actual bytecode command
images, Parrot execution, `.exz` libraries, native host services, and installed
layout. Scenario identifiers describe behavior to verify; they are not a count
of development iterations or an assertion that every platform has passed.

**Every positive execution test must observe a result:** expected program output,
exit status, produced archive, mutated buffer, file, socket transfer, or shared
task state. A successful process exit alone cannot establish that a staged
bytecode command actually performed its requested work. Every rejection test
must check a nonzero result, a useful diagnostic, and relevant side-effect
preservation. Existing output files must retain their original bytes when
compilation fails. These are acceptance criteria: a specific diagnostic or side
effect is established only where its mapped fixture asserts it. Some runtime
negative fixtures currently check status/output alone; universal diagnostic
qualification remains additional acceptance work.

The status column uses these meanings:

| Status | Meaning |
| --- | --- |
| Automated | The referenced checked-in test implements the scenario. Consult its current hash-bound receipt for the result of a particular build. |
| Manual/native | Defined acceptance test requiring an actual target host or tool not available in this session. It is not a recorded pass. |
| Blocked | Attempted or independently probed; an explicit host restriction prevents completion. |
| Known defect | A reproducible upstream path fails. It is not silently included in a passing result; the supported adapter avoids this path. |

Several tests intentionally have many fixtures in one test method: widths,
seeds, malformed encodings, source suffixes, overload combinations, and model
operations. The tables identify coverage groups, not individual assertions.
The current release gate must rerun the applicable suites after the last
implementation, patch, test, command-image or standard-library change. Older
successful logs remain diagnostic history and do not qualify new binaries.

## Required test environments and fixtures

Use a clean directory with a C11 compiler, Perl, make, the supplied pinned
Parrot archive and reviewed patches, and a native liblzma runtime/SDK. Python
3.12 is used for the retained Linux network-peer test profile; the two
user commands, compiler engine, VM adapter and archive codec are C/Parrot
components. The original ZIP must remain unchanged. Apply patches with
`perl tools/apply_parrot_patches.pl /path/to/parrot-master`.

The current VM profile requires Parrot 8.2, 64-bit `Parrot_Int`, binary64
`Parrot_Float`, and generated headers matching the native pointer width. A
Windows x64 SDK must have been built with the selected native compiler and
compatible C runtime. Copying Linux generated headers or supplying an unrelated
Parrot import library is an invalid test setup. Native macOS relocation needs
bundled dylibs with relative install names or an explicitly selected static
liblzma SDK.

The true `Ldouble` execution profile additionally requires little-endian x87
binary80 with a 64-bit significand, the x87 exponent range and 16-byte C storage.
Its managed representation carries ten value bytes and six zero padding bytes.
The checked native host predicates reject unsupported profiles. A CTest skip
for this profile-specific gateway fixture is not extended-arithmetic evidence;
the Linux release component runner requires the fixture to execute successfully.

A normal valid source fixture is:

```text
#####CMotive
I32 main () { Println(42); Return 7; }
#####CMotive-End
```

Compile it with `CMotiveBCC sample.CMOT -o sample.exz`; execution with
`CMotive sample.exz` must print `42` and return status 7. Test both the installed
launcher and direct execution of the corresponding `libexec/*.exz` image.
Library fixtures omit `main` and use `--library`. All included interpreted
source files carry their own exact marker lines.

Use separate temporary directories per suite, bounded command timeouts, and a
sentinel output file for failure-preservation scenarios. Local TCP/UDP fixtures
bind loopback and ephemeral ports. Filesystem fixtures remain inside the suite's
temporary directory. Dynamic task fixtures pass managed shared values and run
through the VM scheduler; they never enter a live interpreter from an arbitrary
native thread.

## Automation index

Paths below are relative to the project root. C components can be built by
CMake/CTest; exact sanitizer commands are also preserved in the runtime receipts.

| Code | Test or runner | Scope |
| --- | --- | --- |
| DRIVER | `tests/test_driver_hardening.py` | Source envelope, include paths, CLI, linking, metadata, failure preservation |
| ARGS | `tests/test_main_arguments.py` | Formal main, mutable UTF-8 argv storage, null sentinel, bounds and nested command images |
| PP | `tests/test_preprocessor.py` | Independent preprocessing behavior and malformed inputs |
| PPC | `tests/test_preprocessor_native.c` | Native preprocessor boundaries and sanitizer exercises |
| SEM | `tests/test_compiler_semantics.py` | Types, scopes, lifecycle, arrays, references and diagnostics |
| LANG | `tests/test_language_completion.py` | Overloads, defaults, Float32, qualifiers, virtuals, Enum, Switch, Fptr, managed tasks |
| ARR | `tests/test_class_value_arrays.py` | Class-value array ownership, construction/copy failure, alias lifetime and task cleanup |
| ARRMODEL | `tests/test_array_value_models.py` | Independent Python state model and observable construction/destruction traces |
| LEGACY | `tests/test_legacy_compatibility.py` | Historical opaque aliases, flat nested classes, untyped allocation and dollar-prefixed methods |
| NATIVEPROOF | `tests/test_native_evidence.py`, `tools/native_evidence.py` | Strict retained native receipt, actual object/archive identities and execution-proof validation |
| NUM | `tests/test_numeric_edges.py` | Independent numeric edge and runtime-trap oracles |
| INT | `tests/test_integration.py` | End-to-end compile/link/run and independent integer expectations |
| FUZZ | `tests/test_compiler_fuzz.c` | Bounded deterministic malformed compiler input corpus |
| EXZC | `tests/test_exz.c` | Native archive codec checks |
| EXZ | `tests/test_exz.py` | Independent Python XZ/layout/hash oracle and recomputed malformed archives |
| TOOLS | `tests/test_tool_images.py` | Actual bytecode command-image behavior and no fallback |
| HOST | `tests/test_host_services.c` | Typed host boundary, real IO/network/synchronization and handle lifetimes |
| FMT | `tests/test_formatted_output.py` | Typed console/direct requests, compiler boundaries, collection lifetime and output order |
| FMTLIB | `tests/test_format_library.py` | Managed FormatArguments, ordinary IO/Stdio overloads, aliases, copies and header-free metadata |
| FMTBR | `tests/test_format_bridge.c` | Real-PBC typed gateway shape validation, destination preservation and recovery |
| SYS | `tests/test_sys_stdlib.py` | Actual compiled Sys methods and scheduler-aware Thread/Locks |
| REPLAY | `tests/test_stdlib_replay.py` | Original core operation vectors executed through compiled bytecode |
| MODEL | `tests/test_stdlib_models.py` | Independent sequence/container/search model comparisons |
| ORIGINAL | `tests/test_original_conformance.py`, `tests/replay_original_language.py`, `tests/replay_original_preprocessor.py` | Original-source compatibility inventory and replay |
| INVENTORY | `tests/inventory_original_examples.py` | Classification of original source examples by check-only acceptance; no execution assertions are credited |
| EMB | `tests/test_parrot_bridge.c` | Public embedding adapter, separate PBC modules and errors |
| CALLBACK | `tests/test_parrot_callback.c` and `tests/fixtures/parrot_callback/` | Reentrant API callout state, C return control and empty/encoded string export |
| LIFE | `tests/test_parrot_bridge_stress.c`, `tests/test_parrot_lifetime_paths.c`, `tests/test_parrot_lifetime.c` | Complete VM lifecycle repetition and retained-allocation checks |
| OFFSET | `tests/test_parrot_offsets.c` | Independent high/low word file-offset assembly |
| RANDOM | `tests/test_parrot_random.c` | Integer oracle for 48-bit RNG state and signed/float outputs |
| WORD | `tests/test_parrot_integer_ops.py` | 1,269 independent modular integer-opcode expectations |
| ALARM | `tests/test_parrot_alarm.c` | Alarm-thread serial synchronization, real delivery and repeated public VM start/stop |
| STL | `tests/test_sys_stl.py` | Generic sequence/map/tree APIs and independent stateful template models |
| COMPAT | `tests/test_sys_compatibility.py` | Four unchanged original package-level conformance bodies and typed legacy handle behavior |
| EXT | `tests/test_sys_extended.py` | True binary80 arithmetic, exact conversion, precise streams, generic storage and header-free linkage |
| EXTBR | `tests/test_extended_bridge.c` | Exact extended values and malformed managed representations through real PBC, including recovery and terminal status |
| FULLSAN | `tools/qualify_sanitized_commands.py` | Complete instrumented commands, command images, fresh libraries and selected end-to-end suites |
| RACE | `tools/qualify_race.py` | Independent race-detector probes, instrumented native services, complete TSan VM/adapters and managed-task command suites |
| PLATFORM | `tests/test_platform.c`, `tests/test_native_launch.py` | Native filesystem, executable location and process argv |
| PATCH | `tests/test_parrot_patches.py` | Exact patch inputs, idempotence and rejection before writes |
| DIST | `tests/test_distribution_tools.py` | Package manifest, safe extraction, deterministic packaging and evidence validity |
| CLEAN | `tools/check_clean_build.py` | Two source-only offline rebuilds, own-runtime loader resolution and byte comparison of all generated EXZs |
| RECEIPT | `tests/test_release_evidence.py` | Required component/suite evidence, instrumented-runtime identity, clean-build proof and malformed or stale receipt rejection |
| NATIVE | `tools/qualify_native.py`, CMake/CTest | Actual native build, installed layout and relocated CLI scenarios |
| LINUX | `tools/qualify_linux.py` | Full Linux implementation-scope suite with stable input/binary identities |

## 1. Source envelope, encodings and filenames

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| SRC-001 | Compile valid marked sources under all four uppercase suffixes: CMOT, CMTV, HMOT, HMTV. | Correct observable program result for every suffix. | DRIVER, TOOLS, NATIVE | Automated |
| SRC-002 | Repeat with lowercase suffixes. | Extension matching follows the accepted case-insensitive suffix contract. | DRIVER, TOOLS, NATIVE | Automated |
| SRC-003 | Remove the first marker, then separately remove the final marker. | Stop before bytecode generation; preserve old output. | DRIVER, NATIVE | Automated |
| SRC-004 | Change marker capitalization independently at either end. | Reject exact case mismatch. | DRIVER, NATIVE | Automated |
| SRC-005 | Add spaces before/after marker text or extra text on its line. | Reject the invalid boundary. | DRIVER | Automated |
| SRC-006 | Add a blank line or comment after the end marker. | Reject the nonfinal end marker. | DRIVER | Automated |
| SRC-007 | Omit the final newline while keeping the final marker intact. | Accept the documented final-line form. | DRIVER | Automated |
| SRC-008 | Prefix a UTF-8 BOM. | Reject; the exact first line is no longer the required marker. | DRIVER | Automated |
| SRC-009 | Insert invalid, overlong, surrogate or above-U+10FFFF UTF-8 sequences. | Reject malformed UTF-8 before compilation. | DRIVER | Automated |
| SRC-010 | Insert embedded NUL, lone CR, or a misplaced extra boundary line. | Reject instead of truncating or accepting a different program. | DRIVER | Automated |
| SRC-011 | Supply a malformed envelope together with a missing linked archive. | Report source-boundary failure before attempting to read the link. | DRIVER, TOOLS, NATIVE | Automated |
| SRC-012 | Compile `.c`, `.o`, `.class`, native flags or multiple unexpected inputs. | Refuse unsupported compiled-profile input/options. | DRIVER, TOOLS | Automated |
| SRC-013 | Use filenames/directories containing spaces, μ, supplementary Unicode and CJK. | Open, compile, produce and run the intended files. | PLATFORM, TOOLS, NATIVE | Automated |
| SRC-014 | Use a FIFO as source, archive or include. | Reject promptly; never wait indefinitely for an unbounded stream. | DRIVER, PLATFORM | Automated; FIFO support required |

## 2. Include resolution and preprocessing

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| PRE-001 | Include valid marked files using each interpreted extension. | Definitions are available and execute correctly. | DRIVER, PP | Automated |
| PRE-002 | Include a file lacking its own markers. | Reject the included source; preserve prior output. | DRIVER, PP | Automated |
| PRE-003 | Form a two-file include cycle. | Bounded cycle diagnostic; no recursion hang. | DRIVER, PP | Automated |
| PRE-004 | Include the same guarded file repeatedly. | Declarations occur once according to include policy. | DRIVER, PP | Automated |
| PRE-005 | Attempt absolute, parent-directory or symlink escape outside allowed include roots. | Reject escaped reads. | DRIVER | Automated; symlink portion requires host support |
| PRE-006 | Put include-like text in strings, comments or inactive conditional branches. | Do not read the named files. | DRIVER, PP | Automated |
| PRE-007 | Supply separated `-I directory` and joined `-Idirectory`, including Unicode roots. | Resolve the same permitted header. | TOOLS | Automated |
| PRE-008 | Exceed the bytecode CLI's include-option limit. | Reject without calling the compiler engine with a partial request. | TOOLS | Automated |
| PRE-009 | Expand Replace/Define/object macros recursively and at token boundaries. | Match independent expected expansion; preserve strings/comments. | PP, ORIGINAL | Automated |
| PRE-010 | Expand function-like macros with nested calls and quoted commas. | Parse arguments and expansion boundaries correctly. | PP, ORIGINAL | Automated |
| PRE-011 | Exercise `defined`, precedence, short circuit and conditional expressions. | Select the expected branch; inactive invalid operands are not evaluated. | PP, PPC | Automated |
| PRE-012 | Nest conditional branches and platform Plugcase selections. | Exactly the selected active body remains. | PP, ORIGINAL | Automated |
| PRE-013 | Exercise line continuation and Contains raw/multiline contents. | Preserve intended characters and original text through execution. | PP, SEM | Automated |
| PRE-014 | Resolve Plugin inputs to marked source files. | Reject unmarked or forbidden inputs, accept supported marked files. | PP | Automated |
| PRE-015 | Give malformed conditionals, unsupported macro forms, excessive recursion or expression depth. | Clear bounded rejection, no partial result or stack exhaustion. | PP, PPC, DRIVER | Automated |

## 3. Scalar semantics and numeric boundaries

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| NUM-001 | Evaluate signed/unsigned arithmetic across narrow and 64-bit widths. | Match independent integer oracles and defined wrapping/conversion behavior. | NUM, INT | Automated |
| NUM-002 | Exercise unary promotion, mixed-width binary operations and conditional common types. | Apply correct promoted/common type before narrowing. | SEM, NUM | Automated |
| NUM-003 | Divide and take remainders for negative signed operands and high-bit unsigned values. | C-style truncation/remainder sign and correct unsigned quotient. | SEM, NUM | Automated |
| NUM-004 | Print zero, signed extrema and UInt64 values above INT64_MAX. | Correct full decimal text, including UInt64 maximum. | SEM, NUM | Automated |
| NUM-005 | Assign/read native integer aliases. | Interpreter aliases retain their specified 64-bit semantics. | SEM | Automated |
| NUM-006 | Cast finite fractional values to integer and Boolean. | Truncate/convert according to type semantics; nonzero fractions remain true. | SEM, NUM | Automated |
| NUM-007 | Convert Double↔UInt64 near high-bit and representability boundaries. | Match independent expectations; reject out-of-range conversion. | SEM, NUM | Automated |
| NUM-008 | Feed NaN, infinity and too-large floating values to integer casts. | Runtime error rather than undefined native conversion. | SEM, NUM, LANG | Automated |
| NUM-009 | Round binary32 conversion vectors, including midpoints/subnormals. | Match Python struct's binary32 oracle. | LANG | Automated |
| NUM-010 | Convert large UInt64 integers directly to Float32 near rounding ties. | Match exact-integer oracle; no intermediate-double rounding error. | LANG | Automated |
| NUM-011 | Perform Float32 arithmetic, function arguments and returns. | Binary32 rounding occurs at specified operation/type boundaries. | LANG | Automated |
| NUM-012 | Exercise Float32 signed zero, infinity, NaN and underflow. | Preserve documented special-value semantics. | LANG | Automated |
| NUM-013 | Divide by zero, index outside arrays, or use invalid shift counts. | Deterministic runtime trap before an invalid native operation. | NUM, INT | Automated |
| NUM-014 | Exercise short circuit and ternary branches with observable side effects. | Evaluate only the selected operands/branch. | SEM, INT | Automated |
| NUM-015 | Mutate signed/unsigned reference aliases holding identical bits. | Preserve the referenced storage bits and declared view semantics. | SEM | Automated |
| NUM-016 | Compile and calculate Ldouble literals above the exact-integer range of Double. | Preserve 9,007,199,254,740,993 and finer-than-binary64 differences through actual binary80 arithmetic. | EXT, HOST | Automated |
| NUM-017 | Move Ldouble values through fields, arrays, function pointers and aggregate-library calls. | Preserve the extended type and exact value at every boundary. | EXT | Automated |
| NUM-018 | Compare extended NaN/infinity/signed zero and convert them to Boolean. | Correct unordered comparisons, classification, sign behavior and truth values. | EXT, HOST | Automated |
| NUM-019 | Convert extended values near signed and unsigned integer boundaries and a Float32 double-rounding counterexample. | Match independent native extended oracles and direct-rounding expectations; out-of-range casts fail. | EXT, HOST | Automated |
| NUM-020 | Parse exact extended decimal strings and print through Sys streams and intrinsic Print. | Retain precision beyond Double; no hidden conversion through binary64. | EXT, HOST | Automated |
| NUM-021 | Default-initialize extended locals, globals, fields and partial/dynamic arrays, then copy and mutate selected values. | Correct zero initialization, independent value copies and unchanged unrelated elements. | EXT | Automated |
| NUM-022 | Compile decimal/hex integers with U, L, LL and unsigned combinations, then malformed or overflowing suffix forms. | Correct explicit signedness/width and overload behavior; invalid literals reject before publishing output. | LANG | Automated |
| NUM-023 | Compile F/f decimal and hexadecimal literals at exact binary32 midpoint, subnormal and underflow boundaries. | Match an independent exact-rational oracle with direct rounding; no intermediate Double rounding. | LANG | Automated |

## 4. Functions, overloads, defaults and qualifiers

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| LNG-001 | Execute recursion, multiple parameters, returns and scalar references. | Correct outputs and shared reference mutations. | SEM, INT | Automated |
| LNG-002 | Select overloads by integer/float/pointer static type. | Choose the unique best permitted conversion candidate. | LANG | Automated |
| LNG-003 | Declare aliases resolving to duplicate signatures. | Reject duplicate overload instead of silently replacing it. | LANG | Automated |
| LNG-004 | Give cross-argument conversion advantages with no dominant candidate. | Report ambiguity; never pick by declaration order. | LANG | Automated |
| LNG-005 | Exercise method and constructor overload sets. | Select matching bodies and correct object state. | LANG | Automated |
| LNG-006 | Omit trailing defaulted arguments and shadow a default's referenced name in caller scope. | Evaluate the default using the declaration/callee context. | LANG | Automated |
| LNG-007 | Export/import overloaded functions with defaults across an archive. | Preserve signatures/default meaning through interface metadata. | LANG | Automated |
| LNG-008 | Assign through a Const value or discard pointer target qualifiers. | Reject forbidden mutation/qualification loss. | LANG | Automated |
| LNG-009 | Exercise multilevel pointer Const rules and default function calls. | Enforce each qualifier level and bind calls correctly. | LANG | Automated |
| LNG-010 | Use void as a value, unknown calls/types, duplicate globals, reserved symbols or mangled collisions. | Diagnose before bytecode generation. | SEM, DRIVER | Automated |
| LNG-011 | Take function references, select overloads, pass/return Fptr and invoke indirectly. | Call the selected signature with correct values/references. | LANG | Automated |
| LNG-012 | Invoke null Fptr or assign incompatible signatures. | Reject or raise the intended checked runtime error. | LANG | Automated |
| LNG-013 | Carry Fptr through arrays, opaque round trips and separately compiled archives. | Preserve identity/signature and invocation behavior. | LANG | Automated |
| LNG-014 | Exercise statement/parser nesting limits and deterministic malformed corpus. | Bounded diagnostics; no crash, UB or unbounded growth. | FUZZ, SEM, DRIVER | Automated |
| LNG-015 | Execute original Static/Inline/Register/Tstore/ThreadStore ordinary function and method declarations, including imported calls. | Preserve the supplied frontend's ordinary-function behavior; real task-local variables retain their separate semantics. | LANG | Automated |
| LNG-016 | Use Volatile around base types and pointer levels with shared managed aliases and Const. | Observe cell mutations and enforce Const; no native memory-ordering semantics are claimed. | LANG | Automated |
| LNG-017 | Dispatch Target to direct, sender-tagged, object and virtual Hit declarations, including imported metadata. | Invoke the compatible accessible handler; reject missing or ambiguous handlers. | LANG | Automated |
| LNG-018 | Declare Global storage inside functions, call repeatedly, then declare conflicting names or invalid local-dependent initialization. | Maintain one global cell; diagnose duplicate or invalid initialization. | LANG | Automated |
| LNG-019 | Apply Sizeof to primitive/class/array values, side-effecting expressions and declared-only function calls. | Match the declared layout without evaluating operands; reject incomplete Void values. | LANG | Automated |
| LNG-020 | Reuse class and Fptr short names in distinct packages and cast through qualified names within one source unit. | Preserve declaration-package identity through fields, calls and casts. | LANG | Automated |

## 5. Objects, arrays, control flow and destruction

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| OBJ-001 | Define fields, embedded objects, methods, initializers and globals. | Correct object state and global-before-use initialization. | SEM, INT | Automated |
| OBJ-002 | Exercise original inheritance grammar and base/derived construction. | Correct constructor/destructor sequence and inherited members. | SEM | Automated |
| OBJ-003 | Read/call private fields or methods outside allowed context. | Reject; imported metadata retains privacy. | SEM | Automated |
| OBJ-004 | Form inheritance or by-value embedded-object cycles. | Reject recursive layout/type dependency. | SEM, DRIVER | Automated |
| OBJ-005 | Assign unrelated object pointers or mismatched scalar element widths. | Type error, not an unsafe reinterpretation. | SEM | Automated |
| OBJ-006 | Take object address, dereference it, and use pointer-to-pointer mutation. | Shared identity and expected referent changes. | SEM | Automated |
| OBJ-007 | Apply Zero initialization. | Bypass the documented field/constructor initialization path. | SEM | Automated |
| OBJ-008 | Return/break/continue across scopes containing destructible objects. | Destroy each live object exactly once at the correct boundary. | SEM, LANG | Automated |
| OBJ-009 | Dispatch virtual methods through a base pointer. | Execute the dynamic override, including separately linked modules. | LANG | Automated |
| OBJ-010 | Instantiate an abstract class or omit a pure override. | Reject incomplete concrete types. | LANG | Automated |
| OBJ-011 | Delete a derived object through a base view. | Execute dynamic destructor chain once. | LANG | Automated |
| OBJ-012 | Invoke virtuals during construction and destruction phases. | Dispatch according to the active lifecycle phase. | LANG | Automated |
| OBJ-013 | Initialize character arrays with UTF-8, escapes and embedded NUL. | Correct bytes, terminator/capacity accounting and zero fill. | SEM | Automated |
| OBJ-014 | Initialize global/field character arrays and Contains text. | Same byte semantics as local arrays. | SEM | Automated |
| OBJ-015 | Allocate managed scalar arrays with New and retain aliases. | Correct typed storage, bounds, shared mutations and disposal checks. | LANG | Automated |
| OBJ-016 | Request invalid void arrays or unsupported class-array forms. | Explicit checked rejection; never fake success. | SEM, ARR | Automated |
| OBJ-017 | Exercise Enum constants, constant array extents and overloaded Enum identities. | Correct constant values/type identity and exported metadata. | LANG | Automated |
| OBJ-018 | Execute Switch fallthrough, default, nested loop Continue and scoped destruction. | Correct branch order and cleanup. | LANG | Automated |
| OBJ-019 | Duplicate a Switch label or use a nonconstant case expression. | Reject before execution. | LANG | Automated |
| OBJ-020 | Generate automatic getters/setters and block/public-access variants. | Enforce intended access and preserve imported accessor metadata. | LANG | Automated |
| OBJ-021 | Fail constructors in an own body, base, or later field after earlier subobjects complete. | Destroy exactly completed subobjects in reverse order and propagate/rethrow the exception. | LANG | Automated |
| OBJ-022 | Throw from a destructor while already unwinding an exception. | Terminal exit 70 with the documented diagnostic, not resumed execution. | LANG | Automated |
| OBJ-023 | Copy class values and invoke Operation overloads. | Independent value storage and correct operator dispatch. | LANG, SEM | Automated |
| OBJ-024 | Instantiate nested template classes/functions and export/import template metadata. | Correct specialization, values and archive interface behavior. | LANG, STL | Automated |
| OBJ-025 | Expand a declared Dynamic Struct, access added fields and import its exported layout. | Preserve expanded fields and values; reject duplicate fields and expansion of an ordinary class. | LANG | Automated |
| OBJ-026 | Create argument and full-expression class temporaries, transfer return values and fail a later argument conversion. | Keep required temporaries alive through the call; clean each completed temporary on success or exception. | LANG | Automated |
| OBJ-027 | Throw from a destructor body or field destructor while other fields/base/scope values remain alive. | Continue required cleanup in reverse order and preserve the intended exception. | LANG | Automated |
| OBJ-028 | Initialize multiple global objects, fail a later global constructor and finish main with a local object. | Destroy completed objects in the expected order; do not destroy an incompletely constructed object or start tasks during teardown. | LANG | Automated |
| OBJ-029 | Delete an embedded subobject early or attempt recursive deletion from its own destructor. | Avoid repeated subobject destruction and reject recursive destruction with a checked diagnostic. | LANG | Automated |

## 6. Module interfaces and archive linking

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| MOD-001 | Compile a library and a separate main using its exported function. | Linked executable contains the modules and executes the export. | INT, TOOLS, NATIVE | Automated |
| MOD-002 | Import a class, methods, private members and global storage. | Preserve layout, visibility, global identity and initialization. | SEM, INT | Automated |
| MOD-003 | Initialize dependent libraries in reverse input order. | Dependencies initialize before their users. | DRIVER | Automated |
| MOD-004 | Form dependency cycles or conflicting module identities. | Reject before any module initializer runs. | DRIVER | Automated |
| MOD-005 | Corrupt interface ABI/version/fields while recomputing archive hashes. | Schema/ABI validation still rejects malformed metadata. | DRIVER, EXZ | Automated |
| MOD-006 | Substitute executable kind where a library is required, or collide metadata symbols. | Reject kind/symbol misuse. | DRIVER | Automated |
| MOD-007 | Export overloads, defaults, virtuals, Enum and qualified pointers under the current ABI. | Preserve each declaration's semantic contract across compilation. | LANG | Automated |
| MOD-008 | Link repeated direct imports, a diamond dependency and reversed/repeated diamond inputs with observable global initializers. | Exactly one copy of each module; common dependency initializes first, every initializer runs once and main observes the expected values. | DRIVER | Automated |
| MOD-009 | Import aggregate Sys/SysSTL APIs without textual implementation inclusion. | Resolve exported methods/templates against fresh archives and run representative operations. | SYS, STL | Automated |
| MOD-010 | Import an older/incompatible compiled/native artifact. | Explicit refusal; no mixed native/interpreted linking. | DRIVER, EXZ, TOOLS | Automated |
| MOD-011 | Link 64 individually valid near-1-MiB interfaces whose separating newlines and NUL exceed the 64-MiB aggregate cap by one byte. | Reject the aggregate before interface parsing; preserve existing output. | DRIVER | Automated |

## 7. EXZ container, XZ compression and byte padding

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| EXZ-001 | Decompress a fresh compiler-produced executable independently. | One XZ stream with required checksum and the EXZ2 logical header. | EXZ, TOOLS, NATIVE | Automated |
| EXZ-002 | Inspect physical archive length, each member header, metadata extent and bytecode extent. | Every required extent is a multiple of 4096; padding bytes are zero. | EXZ, EXZC, TOOLS | Automated |
| EXZ-003 | Inspect main/library role and member suffixes. | Main is `.EXZCMOT`; libraries are `.LIBCMOT`; role and suffix agree. | EXZ, TOOLS, NATIVE | Automated |
| EXZ-004 | Compare member and container digests with independent SHA-256. | Exact match on unpadded logical content and specified digest ranges. | EXZ | Automated |
| EXZ-005 | Flip compressed bytes, truncate XZ, use the wrong checksum or concatenate streams. | Reject malformed/unsupported envelope. | EXZ, DIST | Automated |
| EXZ-006 | Append nonzero trailing bytes or alter any required zero padding. | Reject even when member content still decompresses. | EXZ, DIST | Automated |
| EXZ-007 | Recompute hashes after altering counts, offsets, lengths, alignment or reserved header bytes. | Structural validation rejects invalid dimensions and reserved fields. | EXZ, DRIVER, DIST | Automated |
| EXZ-008 | Recompute hashes after corrupting role, metadata, UTF-8, name length or member path. | Reject malformed schema/name/role independently of hash validity. | EXZ, DRIVER, DIST | Automated |
| EXZ-009 | Exceed archive/member/metadata limits or request integer-overflow dimensions. | Reject before overflow or unbounded allocation. | EXZC, EXZ, DRIVER | Automated |
| EXZ-010 | Supply plain PBC, ZIP, native object or unrelated compressed input as EXZ. | Refuse format mixing. | EXZ, DRIVER | Automated |
| EXZ-011 | Supply unsupported PBC version, profile, UUID section or malformed header. | Reject before entering unsupported Parrot reader paths. | EXZ, EMB | Automated |
| EXZ-012 | Provide an unaligned PBC buffer to the embedding adapter. | Safe adapter staging and correct execution or bounded validation failure. | EMB | Automated |
| EXZ-013 | Reject an invalid archive kind/suffix or failed compilation while a previous output exists; inject package input-read or ZIP-verification failure. | Preserve the previous output after the tested validation/rejection failures. Actual output-system-call failure and disk exhaustion remain PERF-006 acceptance work. | EXZ, DRIVER, DIST | Automated |
| EXZ-014 | Build identical inputs twice, including diagnostic PIR at differing safe filenames; compile a multi-function program under four allocator fill patterns. | Byte-identical PIR and EXZ, correct executed output and reproducible debug metadata; newly grown debug storage cannot contribute allocator-dependent bytes. | INT, EMB, TOOLS, DRIVER | Automated; allocator-fill portion requires glibc |

## 8. Actual command bytecode and terminal dispatch

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| CMD-001 | Independently open `libexec/CMotive.exz` and `CMotiveBCC.exz`. | Valid padded executable containers with real Parrot bytecode. | TOOLS, NATIVE | Automated |
| CMD-002 | Run both launchers' help/version and direct command images. | Correct output and exit status through bytecode parsing. | TOOLS, NATIVE | Automated |
| CMD-003 | Compile an actual program through the bytecode BCC image. | Create the requested valid archive; verify output/status by running it. | TOOLS | Automated |
| CMD-004 | Queue compile/run work, let command image return, then execute the terminal request. | Native C regains control; queued engine runs exactly once; final status survives. | TOOLS, CALLBACK | Automated |
| CMD-005 | Trigger runtime error after a host callback. | Return a useful diagnostic to the caller instead of terminating early. | TOOLS, CALLBACK | Automated |
| CMD-006 | Execute libraries through command and image launch paths; directly execute a library with an observable initializer, then link that same library as a positive control. | Refusal warns on stderr, exits nonzero and emits no application output; the direct initializer remains unexecuted, while the linked positive control proves it runs before main. | TOOLS, DRIVER, NATIVE | Automated |
| CMD-007 | Inspect/verify a program with observable main side effects. | Report metadata/validity without executing main. | TOOLS, NATIVE | Automated |
| CMD-008 | Use check/preprocess without requesting an archive. | Correct result and no unintended archive. | TOOLS | Automated |
| CMD-009 | Request diagnostic PIR and test existing/aliased paths. | Write only the explicitly requested permitted path; preserve protected files. | TOOLS, DRIVER | Automated; symlink portion requires host support |
| CMD-010 | Omit option values, provide unknown options or extra inputs. | Bytecode CLI rejects with a bounded error. | TOOLS | Automated |
| CMD-011 | Relocate installation and clear PATH/loader search overrides. | Commands locate their own command images and native runtime. | TOOLS, NATIVE | Automated with verified native artifact roles; each native target needs its own run |
| CMD-012 | Remove or corrupt the command image. | Fail before a terminal request; no C parser fallback. | TOOLS, NATIVE | Automated with verified native artifact roles; each native target needs its own run |
| CMD-013 | Nest command-image execution beyond the supported request limit. | Bounded diagnostic and return to host, no runaway recursion. | TOOLS | Automated |
| CMD-014 | Regenerate command images with the same compiler/runtime. | Byte-identical images. | TOOLS | Automated |
| CMD-015 | Invoke integer-returning main with count and Char** vector, including empty/Unicode/quoted/option-like arguments. | Exact UTF-8 bytes, application archive at argv0 and a null pointer at argv[argc]. | ARGS | Automated |
| CMD-016 | Mutate argument characters and pointer aliases; then attempt out-of-bounds access or Delete on launch storage. | Valid shared mutations persist; invalid bounds and allocation-kind operations fail. | ARGS | Automated |
| CMD-017 | Run through a nested CMotive.exz command image, pass 1,024 empty arguments and a 65,536-byte argument, and use every source suffix. | Preserve application argv0, exact contents, count and status through each launch path. | ARGS | Automated |
| CMD-018 | Declare invalid main return/parameter types while an output archive already exists. | Reject the signature and preserve the output bytes. | ARGS | Automated |

## 9. Host service boundary and native resource lifetime

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| HST-001 | Invoke unknown operations, wrong argument counts and wrong value kinds. | Reject before native side effects. | HOST | Automated |
| HST-002 | Supply negative/oversized buffer spans, missing terminators and embedded path NUL. | Bounds/representation diagnostic; no out-of-range native access. | HOST, SYS | Automated |
| HST-003 | Pass stale, duplicate, closed or wrong-kind handles. | Reject invalid ownership/type; preserve valid handles. | HOST, SYS | Automated |
| HST-004 | Repeatedly allocate handles beyond small initial table sizes. | Unique live descriptors and correct table growth/reuse. | HOST | Automated |
| HST-005 | Close/free resources explicitly, then destroy the host context. | No double free; remaining owned resources are reclaimed. | HOST | Automated |
| HST-006 | Mutate a managed array through native buffer operations. | Bounds are honored and mutations return to the VM-visible array. | HOST, SYS | Automated |
| HST-007 | Exercise partial IO, EOF, invalid numeric input and capacity-limited reads. | Correct return count/state; no hidden overflow or unbounded read. | HOST, SYS | Automated |
| HST-008 | Format unsupported specifiers or inconsistent argument types. | Defined formatting error, not arbitrary native varargs access. | HOST | Automated |
| HST-009 | Repeat gateway calls while creating/destroying complete VM instances. | Correct callout context and flat post-warmup retained allocations. | CALLBACK, LIFE | Automated |
| HST-010 | Execute all native host boundary fixtures under ASan/UBSan. | No sanitizer findings in the actually instrumented host sources. | HOST | Automated |
| HST-011 | Pass a foreign-owner, null, Integer, absent-byte-storage or wrong-length value as Ldouble through a real PBC gateway call. | Reject the malformed value, retain a useful diagnostic and accept a subsequent exact-value request. | EXTBR | Automated |
| HST-012 | Supply extended byte values outside 0..255, nonzero padding, unnormal encodings or signaling NaNs. | Reject before native arithmetic; canonical successful results retain six zero padding bytes. | EXTBR, HOST | Automated |
| HST-013 | Recover from a nested PMC API failure, then exit0, exit7 or throw a new exception. | A stale nested API exception cannot override the new program result or diagnostic. | EXTBR | Automated |

## 10. Sys library behavior and independent algorithms

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| SYS-001 | Exercise Console/stream printing, fluent calls and bounded reads. | Expected text/value results through actual compiled Sys methods. | SYS, HOST | Automated |
| SYS-002 | Create, write, read, seek, close, rename and remove files/directories. | Exact binary data and metadata; correct errors/lifetime. | SYS, HOST | Automated |
| SYS-003 | Exercise CString/Memory/Character aliases, substring/compare and copy spans. | Independent expected bytes/values and checked capacities. | SYS, HOST | Automated |
| SYS-004 | Parse escaped strings, empty cells and overflowing numbers. | Correct parse values or explicit range/format errors. | SYS, HOST | Automated |
| SYS-005 | Exercise UTF-16/UTF-32 code-unit APIs on supplementary and ordinary characters. | Correct code units/lengths for the specified API, without confusing bytes and scalar values. | SYS | Automated |
| SYS-006 | Run Math methods, including reference output parameters. | Match numeric expectations and observable reference mutations. | SYS, HOST | Automated |
| SYS-007 | Connect loopback TCP peers and send/receive real payloads. | Actual bytes transfer; counts/status match. | SYS, HOST | Automated |
| SYS-008 | Exercise connected UDP, a nonblocking empty receive and receive-timeout option configuration. | Connected transfer succeeds; nonblocking empty receive returns the expected error; timeout configuration succeeds. Actual timeout expiry and failed connection timing require separate acceptance work. | HOST | Automated |
| SYS-009 | Run Logger methods against a captured sink. | Correct emitted level/content and output destination. | SYS | Automated |
| SYS-010 | Run all eleven sorting algorithms on independently generated fixture arrays. | Exact equality to Python-sorted expected values, including duplicates and extrema. | SYS | Automated |
| SYS-011 | Run five search algorithms plus rotation/unique operations near Int64 extrema. | Match independent position/count expectations; avoid interpolation overflow. | SYS | Automated |
| SYS-012 | Execute interpreted original-core operations against recorded, previously native-validated baseline vectors; run independent models separately. | Every comparison matches the recorded expectation; current replay does not execute the native CMotive library. | REPLAY, MODEL | Automated |
| SYS-013 | Exercise independent stateful models for arrays, lists, stacks, queues, maps, sets and heaps. | Correct state after operation sequences, including empty/duplicate/removal cases. | MODEL | Automated |
| SYS-014 | Instantiate supported SysSTL templates from aggregate archive exports. | Fresh specialized methods execute correctly and preserve template argument types. | STL | Automated |
| SYS-015 | Execute 500 vector mutations and 240 dictionary mutations with independent Python state models. | Every stored value, size, ordering and removal matches the oracle. | STL | Automated |
| SYS-016 | Insert unordered NaN keys into empty and populated ordered maps/trees. | Reject before changing container contents. | STL | Automated |
| SYS-017 | Repeat 5,200 snapshot/owned string allocation/free cycles and exercise alias invalidation. | Reuse succeeds without exhausting live slots; invalid/interior/double-free requests are rejected. | SYS | Automated |
| SYS-018 | Execute unchanged original Algorithms/Net/STL/Thread fixture bodies under only the mandatory source envelope. | Original package-level APIs produce expected behavior through interpreted libraries. | COMPAT | Automated |
| SYS-019 | Pass null, wrong-kind and stale legacy container handles; mutate copied map keys; import header-free exports. | Preserve specified return values, key ownership and lifetime checks. | COMPAT | Automated |
| SYS-020 | Store/order extended values in generic vector, map and search-tree instances and import extended functions without source headers. | Preserve exact binary80 values, ordering and archived type metadata. | EXT | Automated |
| SYS-021 | Use original implicit cout/cin chains, then shadow cout with a user object or function. | Correct formatted IO and explicit declaration binding; the implicit convenience name does not override user declarations. | LANG | Automated |

## 11. Tasks, locks and scheduling

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| THR-001 | Start two managed callbacks that yield and mutate shared data. | Observable interleaving and common storage identity. | LANG, SYS | Automated |
| THR-002 | Join running/completed tasks and observe shared callback side effects. | Correct callback completion, zero successful Join status and expected shared state; no callback return-payload retrieval is claimed. | LANG, SYS | Automated |
| THR-003 | Join twice, join self, use a bad callback/signature or stale task. | Checked lifecycle/type error. | LANG, SYS | Automated |
| THR-004 | Detach a managed task and return normally from main. | Defined shutdown drain; callback side effects complete. | LANG, SYS | Automated |
| THR-005 | Raise an error inside a task callback. | Propagate the intended callback/join error and clean up task state. | LANG, SYS | Automated |
| THR-006 | Coordinate producer/consumer tasks with mutex and condition variable. | Correct shared state and wake-up ordering without blocking the VM scheduler. | SYS | Automated |
| THR-007 | Exercise recursive mutex, rwlock, spin lock and semaphore contracts. | Proper ownership/counting/try operations and cleanup. | HOST, SYS | Automated |
| THR-008 | Check timed operations on an empty semaphore and an immediate condition wait, plus uncontended immediate locking. | Match the expected operation return codes; these fixtures do not measure elapsed timeout bounds or competing-task progress during the wait. | SYS, HOST | Automated |
| THR-009 | Destroy a held managed lock. | Explicit refusal instead of dangling synchronization state. | SYS | Automated |
| THR-010 | Run upstream Task.wait on a suspended continuation. | Known supplied-runtime continuation/Sub cloning defect; retain reproduction and do not use this path in CMotive adaptation. | `evidence/parrot-task-proof.json` | Known defect |
| THR-011 | Run concurrent native-thread interpreter reentry stress/TSan. | Requires a separately designed safe embedding model and real race qualification; current cooperative tests do not imply this result. | Separate native qualification | Manual/native |
| THR-012 | Run independent synchronized and intentionally racy pthread probes under TSan. | The clean counter completes correctly; the deliberate race produces the expected report and exit66. Startup failure is not a successful detector check. | RACE | Automated |
| THR-013 | Execute the actual native host-service harness under TSan. | Real thread/lock/IO/resource operations complete with no unexplained race finding. | RACE, HOST | Automated |
| THR-014 | Build the pinned patched Parrot source with TSan and run embedding, callback, lifecycle and extended gateway components. | Verify instrumentation symbols and exact runtime identity; every required component executes without an unexplained race report. | RACE | Automated |
| THR-015 | Rebuild command images and all three libraries with instrumented commands, then execute Sys/STL/task suites. | Actual shared-state/task outcomes pass; canonical and snapshot inputs remain unchanged and no test escapes to an uninstrumented command. | RACE | Automated |
| THR-016 | Repeat public VM creation, real timer delivery, result draining and full shutdown under ordinary, ASan/UBSan and TSan runtimes. | Each armed event becomes observable once; serial reads share the writer mutex; no race, duplicate acknowledgement or post-shutdown notification. | ALARM, RACE | Automated; threaded SDK required |
| THR-017 | Mutate Tstore and function-local ThreadStore variables in two yielding tasks and the owning main task, including imported storage. | Separate task-local cells persist within each task while shared ordinary storage retains its identity. | LANG | Automated |
| THR-018 | Fail a task-local initializer once, retry it, trigger recursive initialization and complete tasks with task-local class values. | Retry the failed initialization, reject recursion and destroy completed task-local values at the specified lifetime boundary. | LANG | Automated |

## 12. Public embedding, callbacks and VM cleanup

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| VM-001 | Compile valid PIR through public embedding APIs and execute saved PBC. | Correct observable output/status. | EMB | Automated |
| VM-002 | Link separately compiled PBC functions/classes and shared PMC array references. | Correct calls, method state and shared mutation. | EMB | Automated |
| VM-003 | Compile invalid PIR, refuse existing output, or load invalid PBC. | Error returns to C; no clobber; full cleanup. | EMB, LIFE | Automated |
| VM-004 | In an NCI callback call public string/PMC/compiler APIs, then PIR exits0. | Restore the enclosing API jump target and return normally to C. | CALLBACK | Automated |
| VM-005 | Repeat callback followed by exit7, die and normal sub return. | Preserve status/exception; C always regains control. | CALLBACK | Automated |
| VM-006 | Recover from nested invalid-encoding API error in a callback before each terminal behavior. | Inner error recovery does not erase outer jump target or stack root. | CALLBACK | Automated |
| VM-007 | Create/use/destroy master interpreters with explicit destroy flag. | Reclaim interpreter state; compare with the diagnostic flags0 behavior. | LIFE | Automated |
| VM-008 | Drain public API result state on normal, exit and error paths before destruction. | Do not retain the final exception or bypass full destruction. | EMB, LIFE | Automated |
| VM-009 | Repeat the full embedding fixture36 times, sampling live allocations after 4, 20, 36. | All functional assertions pass and sampled live bytes remain equal after warmup. | LIFE | Automated |
| VM-010 | Independently repeat valid compile, invalid compile, existing-output rejection, exit0, exit7, return and runtime error36 times each. | Each path has zero post-warmup retained-allocation growth. | LIFE | Automated |
| VM-011 | Assemble signed 64-bit file offsets from boundary high/low 32-bit words. | Match independent unsigned-word oracle with no signed-shift UB. | OFFSET | Automated |
| VM-012 | Seed RNG with five boundary seeds and compare 1,000 signed + 1,000 floating samples each. | Match independent 48-bit integer recurrence; no signed multiply/shift UB. | RANDOM | Automated |
| VM-013 | Exercise empty string exports and upstream empty ByteBuffer/StringBuilder/hash/string operations. | Exports remain allocated and correctly terminated without null-source memory calls; upstream storage assertions use their own recorded execution scope. | CALLBACK; upstream `t/pmc/bytebuffer*.t`, `t/pmc/stringbuilder.t`, `t/pmc/hash.t`, `t/op/string*.t` | Automated current export regression; broad upstream execution is historical |
| VM-014 | Exercise legitimate nullable namespace/context/packfile/scheduler results. | Correct nullable annotations; no false nonnull contract violation in the recorded upstream execution. | Upstream `t/pmc/namespace*.t`, `t/pmc/context.t`, `t/pmc/packfile*.t`, `t/pmc/schedulermessage.t` | Automated upstream; execution scope determined by matching receipt |
| VM-015 | Run LeakSanitizer on an independent clean malloc/free probe and intentional-leak probe. | Host must permit thread suspension before any leak result can be claimed. Current host returns ptrace/permission errors for both. | `evidence/sanitizer-host-probe.json` | Blocked |
| VM-016 | Run the full supplied upstream suite under ASan+UBSan. | No finding in executed tests; record all skips, TODOs, blocked cases and the exact patch profile verbatim. | `evidence/parrot-upstream-five-patch-sanitizer.*` | Historical five-patch run; AF_UNIX subcase blocked |
| VM-017 | Execute all integer register/in-place/constant add/sub/mul/neg/abs/inc/dec variants on nine boundary values. | Match 1,269 independent modular-word expectations with no signed C overflow. | WORD | Automated |
| VM-018 | Build complete sanitized commands, actual command images and fresh libraries; run selected end-to-end suites. | Observable results and no whole-path sanitizer findings; require current snapshot hash match for final qualification. | FULLSAN | Automated |

Retained-allocation counters are deliberately not labeled “LeakSanitizer pass.”
They demonstrate bounded live allocation behavior for these repeated paths.
They cannot prove that every reachable allocation is necessary or that every
possible upstream VM path is leak-free. Conservative Parrot stack scanning also
requires `detect_stack_use_after_return=0`; this is distinct from disabling leak
checks because of the host's ptrace restriction.

## 13. Native process, filesystem and installed layout

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| NAT-001 | Build with the host compiler and execute CTest components. | Native SDK width/version checks pass; every executed component passes. | NATIVE, CMake/CTest | Automated; final native receipt required |
| NAT-002 | Install under Unicode/spaces path and run from a different cwd with cleared search overrides. | Executable-relative command images and runtime libraries resolve correctly. | PLATFORM, TOOLS, NATIVE | Automated |
| NAT-003 | Pass empty args, quotes, spaces, trailing backslashes and non-BMP Unicode. | UTF-8 argument values exactly match the caller's intended vector. | PLATFORM | Automated; native Windows still required |
| NAT-004 | Forge argv0 and launch through a symlink on Unix. | OS executable-location API identifies the actual executable. | PLATFORM | Automated |
| NAT-005 | Use Windows GetCommandLineW and CommandLineToArgvW conversion. | Strict UTF-16→UTF-8 conversion and ownership cleanup; no ANSI-codepage loss. | PLATFORM on Windows | Manual/native |
| NAT-006 | Use native macOS executable resolution and relative dylib install names. | Realpath/relocation works without development paths. | NATIVE on macOS | Manual/native |
| NAT-007 | Create private temp directories/files, colliding names and exclusive outputs. | Correct modes, uniqueness and atomic replacement/preservation. | PLATFORM | Automated |
| NAT-008 | Reject nonregular input and over-limit reads. | No FIFO blocking, silent truncation or unbounded allocation. | PLATFORM, DRIVER | Automated |
| NAT-009 | Configure mismatched Parrot version, pointer width, integer width or Float width. | Configure fails before linking an incompatible SDK. | CMake configure test on target | Manual/native |
| NAT-010 | Build Windows using VS2022x64 .lib+.dll and native liblzma SDK. | Correct DLL names, CRT, Unicode process behavior and relocated installation. | `tools/build_native.ps1`, NATIVE | Manual/native |
| NAT-011 | Build/run native Linux ARM64 or macOS ARM64. | Record actual CPU/compiler/SDK/command hashes and all native suite results. | Native presets, NATIVE | Manual/native |
| NAT-012 | Feed a cross-compiling or different-host CMake config to the native runner. | Refuse native qualification; never convert cross-build success into a native pass. | NATIVE preflight | Automated check in runner; target execution pending |

## 14. Pinned sources, packages, evidence and repeatability

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| REL-001 | Apply all reviewed patches to pristine extracted source. | Every target reaches its pinned hash; original ZIP unchanged. | PATCH | Automated |
| REL-002 | Apply to an already fully patched tree. | Idempotent success; no source-byte changes. | PATCH | Automated |
| REL-003 | Modify manifest, patch bytes or original ZIP. | Refuse before changing any source file. | PATCH | Automated |
| REL-004 | Modify a late source target, remove it, or mix patched/original files within a patch. | Refuse entire operation before any writes. | PATCH | Automated |
| REL-005 | Replace a source target with a symlink outside the tree. | Reject; outside file remains unchanged. | PATCH | Automated |
| REL-006 | Perform two fresh offline source builds using only declared inputs, without an existing SDK or binaries. | Rebuilt commands resolve their own Parrot libraries; both command images, three aggregate libraries and all example EXZs match each other and canonical bytes. | CLEAN | Automated; final receipt requires the frozen inputs |
| REL-007 | Package/extract and verify complete manifest entries. | Exact source/library/image inventory, hashes, kinds and safe paths. | DIST | Automated |
| REL-008 | Add unsafe, duplicate, conflicting, missing or nonregular package members. | Reject before writing unsafe output. | DIST | Automated |
| REL-009 | Fail late while replacing an existing package file. | Preserve existing package atomically. | DIST | Automated |
| REL-010 | Package twice from unchanged inputs. | Deterministic archive content and unchanged source inputs. | DIST | Automated |
| REL-011 | Change a binary, suite log, source, test, required suite or receipt host identity. | Release gate rejects stale/mismatched evidence. | DIST, RECEIPT, LINUX | Automated |
| REL-012 | Run distribution validation with Python optimization enabled. | Validation remains active; no reliance on removable assert statements. | DIST | Automated |
| REL-013 | Check modified Parrot notices and complete reconstructible patch/source inventory. | Artistic2.0 remains attached to modified Parrot; separate CMotive BSL1.0 notices retained. | Source manifest/license review | Manual release review |
| REL-014 | Remove or change nested native-component, full-command instrumentation or clean-build provenance, required execution logs, or archive-comparison evidence. | Release validation returns a defined rejection; incomplete or inconsistent proof cannot qualify the build. | RECEIPT | Automated |
| REL-015 | Replace a full TSan receipt with native-only scope, omit VM/task tests, alter retained runtime/snapshot bytes or retain a race warning under a PASS label. | Reject the inconsistent result; an expected intentional-race probe cannot hide an actual component race. | RECEIPT, RACE | Automated |
| REL-016 | Classify every original example by compiler check-only acceptance and retain rejected categories separately. | Record the complete inventory without counting accepted source files as executed semantic assertions. | INVENTORY | Automated |

## 15. Performance, endurance and failure recovery

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| PERF-001 | Compile 128, 512, 2,048, 4,096-element initializer/checksum programs with fixed frontend/runtime identities. | Record frontend/PIR/archive/run timings, sizes, checksums and actual stdout. | `evidence/compiler-performance-baseline.json` | Executed measurement |
| PERF-002 | Repeat with register-use optimization and identical frontend/source. | All archives remain byte-identical and programs return the same checksum. | `evidence/compiler-performance-optimized.json` | Executed measurement |
| PERF-003 | Compare larger-function scaling and identify the remaining allocation/emission cost. | Publish measured limits; do not infer linear scaling from a partial optimization. | Profile follow-up when a concrete limit is encountered | Manual/native |
| PERF-004 | Run repeated full VM lifetimes and failed compilations. | Flat retained allocations after warmup and no functional drift. | LIFE | Automated |
| PERF-005 | Run bounded parser/archive mutation corpora under ASan+UBSan. | Expected rejection or valid output, no native memory/UB finding. | FUZZ, PPC, EXZC | Automated |
| PERF-006 | Interrupt or exhaust disk during output replacement on each target OS. | Previous output remains readable; incomplete temp files are bounded/cleanable. | Failure-injection native filesystem test | Manual/native |
| PERF-007 | Repeat host/task lifecycle stress under a supported race detector. | No unexplained race finding; preserve exact runtime instrumentation scope. | RACE | Automated |

Timing receipts are descriptive measurements on a shared host. They are not
latency guarantees. The observed 4,096-element case improved from 14.772192 s to
4.681655 s for complete compilation with the snapshotted frontend; 2,048 elements
improved from 3.548685 s to 0.997312 s. All four compared EXZ files are byte-identical.
The change removes one register-by-instruction scan; other IMCC work remains.

## 16. Class-value arrays and ownership

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| CVA-001 | Construct a fixed array of zeroed POD class values and query Sizeof. | Independent zeroed elements and the documented logical class-array extent. | ARR | Automated |
| CVA-002 | Construct a local array with observable constructors and leave its scope. | Ascending construction and exactly one reverse-order destruction per completed element. | ARR | Automated |
| CVA-003 | Fully initialize an array whose class has no default constructor. | Copy supplied values without requiring a nonexistent unused default constructor. | ARR | Automated |
| CVA-004 | Partially initialize an array with a value list. | Copy supplied elements independently and default-construct only the remaining elements. | ARR | Automated |
| CVA-005 | Copy and assign arrays while retaining element and field references. | Copies have independent objects; assignment preserves the destination reference identities. | ARR, ARRMODEL | Automated |
| CVA-006 | Copy nested objects containing class arrays and primitive buffers. | Embedded value storage is independent while pointer fields retain reference semantics. | ARR | Automated |
| CVA-007 | Apply Zero to a class array with constructors and initialized fields. | Bypass those initializers and constructors while preserving checked metadata and eventual destruction. | ARR | Automated |
| CVA-008 | Use Get@field, Set@field, Getall and Setall with class-array fields. | Independent snapshots and element-wise assignment; Block/access restrictions remain enforced. | ARR | Automated |
| CVA-009 | Throw while constructing a later array element. | Destroy only the completed prefix, in reverse order. | ARR, ARRMODEL | Automated |
| CVA-010 | Throw after a failing element has completed one of its own members. | Destroy that member before prior complete elements; never call the incomplete element destructor. | ARR | Automated |
| CVA-011 | Throw from a containing constructor after its class-array field completes. | Destroy the field array and all earlier completed fields once. | ARR, ARRMODEL | Automated |
| CVA-012 | Fail a later element clone during array value copying. | Release completed clones and completed members of the failed clone without damaging the source. | ARR | Automated |
| CVA-013 | Throw once during array destruction. | Clean the remaining elements and propagate the ordinary error. | ARR | Automated |
| CVA-014 | Throw again while unwinding a destructor failure. | Exit 70 immediately; Catchall cannot resume user execution. | ARR | Automated |
| CVA-015 | Trigger terminal destruction failure inside a managed worker. | Exit 70 reaches the process; main does not continue after Join or task draining. | ARR | Automated |
| CVA-016 | Trigger terminal destruction failure in worker task-local array cleanup. | Exit 70 bypasses task error deferral and main Catchall. | ARR | Automated |
| CVA-017 | Produce one ordinary worker or task-local cleanup error. | Join receives the ordinary task exception; terminal-exit rules do not swallow valid error propagation. | ARR | Automated |
| CVA-018 | Initialize local/global arrays normally and fail a later global array constructor. | Reverse completed lifetime order and exactly-once cleanup of earlier global elements. | ARR | Automated |
| CVA-019 | Use independent task-local arrays and retry a failed task-local initializer. | Values belong to the correct task; failed initialization does not become permanently initialized storage. | ARR, ARRMODEL | Automated |
| CVA-020 | Allocate an owned class array, index it and move a reference within its bounds. | Default construction, checked element access and reverse destruction on Delete. | ARR | Automated |
| CVA-021 | Fail partway through New class-array construction. | Destroy the completed dynamic prefix and propagate the construction error. | ARR | Automated |
| CVA-022 | Call element Self(), convert derived array references to base views and call virtual methods. | Retain the element owner and offset and dispatch using the live dynamic element. | ARR | Automated |
| CVA-023 | Exit array scopes through Return, Break or Continue. | Destroy each exited initialized array once in the required order. | ARR | Automated |
| CVA-024 | Use U64_MAX or 2^63 as index, address index, pointer delta or subtraction delta. | Reject before signed conversion or negation; never wrap into an apparently valid negative offset. | ARR | Automated |
| CVA-025 | Use genuinely signed negative offsets and ordinary small unsigned deltas. | Allow valid movement within the same live allocation and reject out-of-bounds results. | ARR | Automated |
| CVA-026 | Delete an owned array through a compatible Void* base reference. | Recover the allocation owner and destroy all elements once. | ARR | Automated |
| CVA-027 | Delete through supported aliases of the first element, including its self-reference. | Treat equivalent allocation-base aliases consistently. | ARR | Automated |
| CVA-028 | Delete a fixed array, interior reference or unowned element value. | Reject without freeing unrelated or borrowed storage. | ARR | Automated |
| CVA-029 | Access retained element, field or embedded-buffer aliases after deletion or scope expiry. | Checked lifetime failure; stale aliases do not access another allocation. | ARR | Automated |
| CVA-030 | Hide Const or a recursive by-value layout behind a class-array field. | Recursive immutability and cycle checks include array elements; reference cycles remain legal. | ARR | Automated |
| CVA-031 | Compile class arrays in a library and use them without textual headers. | ABI5 metadata and helper identities preserve values, references, construction and cleanup across modules. | ARR | Automated |
| CVA-032 | Compare 80 operations on three banks of five values with a Python list model, in-unit and cross-library. | All 720 observed values match the independent model, including snapshots, returns and retained aliases. | ARRMODEL | Automated |
| CVA-033 | Observe partial constructors, containing-object destruction and two task-local owners independently. | Exact observable order; eight task-local elements constructed and zero left alive after both tasks finish. | ARRMODEL | Automated |

| CVA-034 | Unwind an ordinary uncaught main error with local, main-task and global arrays, including imported owners. | Destroy locals, drain tasks, then destroy main-task storage and globals exactly once; preserve the original error. | ARR | Automated |
| CVA-035 | Let a pending task fail ordinarily while main already has an escaping error. | Drain task ownership without replacing the original main error. | ARR | Automated |
| CVA-036 | Fail a destructor during normal main-task/global teardown or during main error cleanup. | Complete required ordinary cleanup once; a second unwinding failure is immediately terminal. | ARR | Automated |
| CVA-037 | Catch a destructor error that cancels a Return inside main, then start and join a task. | Restore the previous task-start state; keep global/main-task values alive until a later successful teardown. | ARR | Automated |
| CVA-038 | Start a task from actual final destruction or create child tasks in reused task-registry slots. | Reject new starts during committed teardown; drain all previously started tasks before their owners disappear. | ARR | Automated |
| CVA-039 | Propagate terminal exit through outer functions, fields, constructors, initializers and clone abort guards. | Stop further user cleanup, preserve terminal status and emit exactly one terminal diagnostic. | ARR | Automated |
| CVA-040 | Reenter shutdown or fail while cleaning an already advanced teardown phase. | Do not repeat destruction of completed local, task-local or global owners. | ARR | Automated |

## 17. Historical source-form compatibility

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| LEG-001 | Compile and execute original examples 025, 026, 092, 094 and 097 with only mandatory marker lines added. | Exact expected stdout and status; original source bodies remain unchanged. | LEGACY | Automated |
| LEG-002 | Use Dynamic and Type aliases in locals, parameters, returns, casts, Sizeof and callbacks. | Canonical managed Void* identity and correct referenced values. | LEGACY | Automated |
| LEG-003 | Use alias spellings in overloads and explicit templates. | Equivalent spellings cannot create duplicate distinct signatures or specializations. | LEGACY | Automated |
| LEG-004 | Attempt numeric native-address casts or Const-discarding alias conversions. | Reject unsupported address construction and qualifier removal. | LEGACY | Automated |
| LEG-005 | Combine opaque aliases with Dynamic Struct and Expand. | Preserve both historical alias and dynamic-record meanings. | LEGACY | Automated |
| LEG-006 | Instantiate nested class declarations and observe their independent lifetimes. | Flat package type declarations construct and destroy correctly. | LEGACY | Automated |
| LEG-007 | Attempt Outer::Inner lookup, enclosing private access or conflicting flat type names. | Do not invent lexical nesting privileges or silently overwrite a package type. | LEGACY | Automated |
| LEG-008 | Allocate with New(), inspect its byte and mutate it through a typed view. | Exactly one zeroed owned byte with checked bounds. | LEGACY | Automated |
| LEG-009 | Pass arguments to New(), double-delete it or access a released alias. | Explicit source/ownership/lifetime failures. | LEGACY | Automated |
| LEG-010 | Define dollar-prefixed methods using instance fields and overloads. | Attach executable methods to the intended locally declared class. | LEGACY | Automated |
| LEG-011 | Supply earlier method declarations with visibility and defaults. | Definitions preserve access and default expressions; conflicts are rejected. | LEGACY | Automated |
| LEG-012 | Define qualified owner methods and virtual overrides. | Correct dynamic dispatch and restoration of the surrounding package for following declarations. | LEGACY | Automated |
| LEG-013 | Use unknown/imported owners, duplicate bodies, pure declarations or missing bodies. | Reject each unsupported definition without replacing an existing output. | LEGACY | Automated |
| LEG-014 | Export/import aliases, nested declarations and dollar-defined methods. | Canonical typed metadata executes without original headers; imported classes cannot be redefined. | LEGACY | Automated |

## 18. Native evidence and ABI transition

NATIVEPROOF cases use deliberately synthetic receipts, logs and object-header
fixtures to test the verifier. They establish rejection/validation behavior,
not execution on Windows, macOS or ARM. Test-only synthetic acceptance is never
enabled by the production gate. NATIVE denotes the separate runner that requires
actual native build and execution; PP/EXZ/TOOLS also exercise actual Linux
artifacts in the current environment.

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| NVE-001 | Inspect synthetic ELF, PE and Mach-O parser fixtures, including ARM32/ARM64 widths. | Derive and validate the encoded OS, architecture and pointer width; parsing a header does not establish native execution. | NATIVEPROOF | Automated |
| NVE-002 | Supply absent, old, synthetic or status-only native receipts. | Production validation rejects them; synthetic schema acceptance requires explicit test-only opt-in. | NATIVEPROOF, RECEIPT | Automated |
| NVE-003 | Change source, tests, declared target or stability flags after a native run. | Reject mismatched execution identities. | NATIVEPROOF | Automated |
| NVE-004 | Modify a retained source snapshot or canonical input without consistent execution. | Reject changed or missing source/test content. | NATIVEPROOF | Automated |
| NVE-005 | Modify artifacts, reuse one path for distinct roles or substitute library/executable kinds. | Reject bytes, identity and role inconsistencies. | NATIVEPROOF | Automated |
| NVE-006 | Delete or modify the retained installation. | A receipt cannot qualify artifacts that are no longer inspectable. | NATIVEPROOF | Automated |
| NVE-007 | Omit relocated files or point relocation at the original installation. | Require distinct complete trees with matching measured artifacts. | NATIVEPROOF | Automated |
| NVE-008 | Alter a patched SDK target and recompute an enclosing manifest. | Compare against the pinned patch output identity, not merely the changed outer hash. | NATIVEPROOF | Automated |
| NVE-009 | Drop/duplicate suites, reuse raw logs or change recorded output. | Reject incomplete or ambiguous execution evidence. | NATIVEPROOF | Automated |
| NVE-010 | Provide zero-test unittest logs, skipped groups or skipped/missing/failed CTest cases. | No skipped required test or empty run becomes a pass. | NATIVEPROOF | Automated |
| NVE-011 | Use a cross-compilation CMake configuration while claiming native execution. | Reject target/host/configuration disagreement. | NATIVEPROOF | Automated |
| NVE-012 | Use a host probe with a different long-double or Parrot scalar profile. | Preserve the required numeric profile; no reduced-profile pass. | NATIVEPROOF | Automated |
| NVE-013 | Substitute the wrong executable, script, manifest path or partial workload command arguments. | Bind each retained command to the required artifact, full suite and configuration. | NATIVEPROOF | Automated |
| NVE-014 | Replace the compiled host-probe source with hard-coded JSON output. | Reject the altered probe source even when stdout looks valid. | NATIVEPROOF | Automated |
| NVE-015 | Change ABI metadata to the previous or next version and recompute valid EXZ hashes. | Verify, run and link reject before initialization; source ABI, command versions and images agree. | TOOLS, DRIVER | Automated |
| NVE-016 | Free native codec allocations through the fixture that allocated them. | Use the correct host C runtime; preserve independent Python XZ/layout/hash checks. | EXZ | Automated |
| NVE-017 | Load actual native fixtures through the verified artifact manifest and relocate actual host commands. | Real shared libraries load and both relocated commands compile/run the expected program without loader-path overrides. | PP, EXZ, NATIVE | Automated |
| NVE-018 | Feed the production gate a label-only receipt for each requested host. | Every host remains unqualified until its strict receipt validator accepts actual evidence. | RECEIPT | Automated |
| NVE-019 | Compute source identity from differently ordered path inputs on native hosts. | Hash canonical POSIX relative names and bytes in stable case-sensitive order, independent of host separators. | RECEIPT | Automated |

## 19. Typed multi-argument formatted output

These cases describe the implemented 0.7 output extension. The exact API,
compatibility split, value/format/output bounds, borrowed-string lifetimes and
failure guarantees are documented in [FORMATTED-OUTPUT.md](FORMATTED-OUTPUT.md).
The 322 earlier scenario IDs remain unchanged; this section adds 60 scenarios,
bringing that historical baseline to **382 scenarios across 19 sections**. Sections 20–27 extend the current catalog.

**Historical integration baseline:** the final 0.7 / ABI 6 Linux aggregate,
full-command ASan/UBSan, native gateway and TSan receipts passed for that
revision. They do not qualify 0.8 / ABI 7. The required 44 compiler/runtime and
26 library formatting groups remain part of the ordinary and instrumented
command profiles; the 40-scenario native gateway remains required against
ordinary, ASan/UBSan and TSan runtimes. The host/VM output ordering regression
is included. An Automated row means an implemented test, not qualification on
every native platform. The current verification/readiness reports establish
which runs completed against the current source and retain NOT_GA requirements.

| ID | Setup and action | Required result | Automation | Status |
| --- | --- | --- | --- | --- |
| FMT-001 | Compile an implicit cout chain with mixed signed, unsigned, Float, Double, exact Ldouble, string and character values. | Observe the complete independently specified output with preserved U64 bits and extended precision. | FMT, HOST | Automated |
| FMT-002 | Use uppercase Expect/Write/Flush, multiline chaining and a zero-value literal write. | Execute the same checked console contract; escaped percent consumes no value. | FMT | Automated |
| FMT-003 | Give the format expression and each value expression observable evaluation counters. | Evaluate each expression exactly once in source order before formatting. | FMT | Automated |
| FMT-004 | Declare an ordinary object or function named cout, including the imported Sys::IO cout. | Normal declaration and overload resolution controls the name; no implicit variadic method is invented. | FMT, FMTLIB | Automated |
| FMT-005 | Exercise existing one-value console writes with empty, literal-only and scalar formats. | Retain legacy default/literal behavior and its single-value format restrictions. | FMT, SYS | Automated |
| FMT-006 | Call the new typed operation with zero values and empty or literal-percent format text. | Return the exact byte count, including zero, and terminate a destination correctly. | FMT, FMTLIB, HOST | Automated |
| FMT-007 | Provide too few or too many values, including nonempty values with an empty or literal-only format. | Reject exact-consumption mismatch before formatted output or destination mutation. | FMT, FMTLIB, HOST | Automated |
| FMT-008 | Format signed extrema and U64 values above INT64_MAX with matching and mismatched signedness. | Preserve the entire integer value; reject incompatible conversion kinds. | FMT, HOST, FMTBR | Automated |
| FMT-009 | Format a Float-rounded value, binary64 value and an extended integer beyond binary64 exactness. | Retain their distinct numeric values without converting Ldouble through Double. | FMT, FMTLIB, HOST | Automated |
| FMT-010 | Use accepted integer and floating length spellings with typed managed values. | Normalize to the checked managed type; do not apply native ABI integer truncation or floating reinterpretation. | HOST | Automated |
| FMT-011 | Format character zero between nonzero bytes and inspect stdout and destination bytes. | Count the embedded zero as payload; retain following bytes and write a separate final destination NUL. | FMT, FMTLIB, HOST | Automated |
| FMT-012 | Request character output from negative, greater-than-255 or noninteger values. | Reject the invalid byte conversion before any formatted prefix is emitted. | FMT, HOST | Automated |
| FMT-013 | Exercise supported flags and invalid flag/conversion combinations. | Produce exact allowed padding/prefix behavior or a controlled validation error. | FMT, HOST | Automated |
| FMT-014 | Supply positive, zero, negative and out-of-range dynamic widths of signed and unsigned kinds. | Use signed width slots, normalize negative width to left alignment, and reject wrong types or bounds. | FMT, HOST, FMTBR | Automated |
| FMT-015 | Supply zero, positive and negative dynamic precision, including an attempted precision on a character. | Zero remains explicit, negative precision is omitted only for supported conversions, and invalid types/forms fail. | FMT, HOST | Automated |
| FMT-016 | Construct formats whose dynamic width and precision operands exhaust the typed slot budget. | Each star consumes a slot; reject a format needing more than 32 total operands. | HOST | Automated |
| FMT-017 | Use exactly 4096 format bytes, then append one additional byte. | The new typed path accepts the boundary and rejects 4097 bytes before output. | FMT, HOST | Automated |
| FMT-018 | Render a payload of 1048575 bytes, then one more byte and a sum of individually bounded fields exceeding the total. | Accept the maximum payload with its terminator; reject total output of 1 MiB or more before publication. | FMT, HOST | Automated |
| FMT-019 | Pass managed string subviews and UTF-8 text through formatted output. | Read from the checked byte offset and report the actual UTF-8 byte count. | FMT | Automated |
| FMT-020 | Pass a missing terminator, out-of-bounds string view or invalid string shape after earlier valid values. | Marshal and validate the entire request before external output; reject rather than truncate or crash. | FMT, HOST, FMTBR | Automated |
| FMT-021 | Attempt to format non-string pointers, objects, callbacks or opaque handles as scalar output. | Compilation or gateway type validation rejects unsupported value kinds. | FMT, HOST, FMTBR | Automated |
| FMT-022 | Use Const output storage or incorrect destination/format prefix types. | Reject incompatible writable-buffer or string parameters before running the operation. | FMT | Automated |
| FMT-023 | Compare a legacy one-value route with the new typed route for empty formats and exact value consumption. | Preserve the documented compatibility split; collection/direct typed calls retain strict consumption. | FMT, FMTLIB | Automated |
| FMT-024 | Place an invalid conversion or type mismatch after a valid literal and first conversion. | No formatted prefix appears; a destination retains its complete prior contents. | FMT, FMTLIB, HOST, FMTBR | Automated |
| FMT-025 | Format into an exact-fit destination and inspect bytes beyond the final terminator. | Write payload and one NUL within capacity; preserve the unused suffix. | FMT, FMTLIB, HOST | Automated |
| FMT-026 | Format through a destination subview with both sufficient and insufficient remaining capacity. | Respect the subview offset and bounds without changing surrounding bytes on failure. | FMT | Automated |
| FMT-027 | Alias the destination with the format text or a captured input string. | Use snapshots of all input bytes before committing the successful result. | FMT, FMTLIB, HOST, FMTBR | Automated |
| FMT-028 | Invoke implicit cout.write with multiple values and no matching format. | Reject instead of guessing a joining or conversion policy. | FMT | Automated |
| FMT-029 | Export a module that uses typed host requests and implicit console chains, then link a header-free consumer. | The imported bytecode retains its generated formatting helpers and produces the specified result. | FMT | Automated |
| FMT-030 | Mutate a format buffer after it has been accepted by a stream. | Revalidate its actual bytes at write time and reject newly invalid syntax without output. | FMT, FMTLIB | Automated |
| FMT-031 | Inspect returns from direct typed operations and all ordinary output aliases. | Return payload byte counts independently of character count; destination NUL is excluded. | FMT, FMTLIB, HOST | Automated |
| FMT-032 | Pass exactly 32 typed output operands and then 33, with and without a destination prefix. | Accept 32; reject 33 at the compiler or host boundary. Format/destination prefixes do not consume tail slots. | FMT, HOST, FMTBR | Automated |
| FMT-033 | Create an empty FormatArguments object and exercise Count, Capacity, Empty and fluent Add. | Capacity is 32, counts track captures and Add returns the same collection pointer. | FMTLIB | Automated |
| FMT-034 | Change numeric source variables after adding them to a collection. | Render the numeric values captured at Add time. | FMTLIB | Automated |
| FMT-035 | Add smaller signed/unsigned integers and Float through ordinary overload resolution. | Preserve signedness and Float rounding through the selected numeric capture overload. | FMTLIB | Automated |
| FMT-036 | Copy-initialize and assign populated collections, then clear or refill one copy. | Copies own independent record arrays; mutations to one collection leave the others intact. | FMTLIB | Automated |
| FMT-037 | Mutate a live character buffer after its pointer has been added or copied in a collection. | All still-live borrowed references observe the current characters when rendered. | FMTLIB | Automated |
| FMT-038 | Clear populated, empty and expired-string collections, then reuse them with different value types. | Drop captured references without deleting caller storage or dereferencing expired strings; permit subsequent reuse. | FMTLIB | Automated |
| FMT-039 | Fill a collection to 32 slots, catch a 33rd Add failure and render the prior values. | Overflow leaves the original count and values unchanged. | FMTLIB | Automated |
| FMT-040 | Format through a Const collection or Const collection pointer. | Read-only overloads and the typed bridge accept the collection without mutating its contents. | FMTLIB, FMT | Automated |
| FMT-041 | Render a collection borrowing a deleted heap string or a character field of a destroyed owner. | Reject stale managed ownership before the host output operation. | FMTLIB, FMT | Automated |
| FMT-042 | Exercise Formatter methods and uppercase/lowercase Sys::IO collection overloads. | Ordinary exported functions produce identical typed behavior and checked return counts. | FMTLIB | Automated |
| FMT-043 | Call Sys::Stdio printf/sprintf collection forwarding overloads. | Preserve the qualified compatibility namespace and forward to the checked IO implementation. | FMTLIB | Automated |
| FMT-044 | Use different ExpectValues formats on two streams and invoke WriteFormat/writeFormat on one. | Keep stream state independent; stateless formatted calls do not replace the stored format. | FMTLIB | Automated |
| FMT-045 | Reject a malformed ExpectValues call after installing a valid format. | Leave the previous format reference available for the next successful write. | FMTLIB | Automated |
| FMT-046 | Compile Sys.exz and run a consumer without header source, including an overloaded Fptr binding. | Use real exported collection, class-method and alias metadata; select the Const collection overload by signature. | FMTLIB | Automated |
| FMT-047 | Pass a checked pointer to a specific FormatArguments class-array element. | Normalize the selected element and render its own values without confusing the array owner. | FMT | Automated |
| FMT-048 | Supply null/deleted collections, unrelated same-named classes, raw pointers, whole class arrays or derived pointers. | Reject invalid liveness or exact-type mismatches; no shape guessing from a source name. | FMT, FMTLIB, FMTBR | Automated |
| FMT-049 | Send raw PBC requests with missing, short, extra or unknown explicit type metadata. | The gateway rejects inconsistent metadata with a diagnostic and preserves destination contents. | FMTBR | Automated |
| FMT-050 | Send raw PBC values with wrong signedness, floating/integer tags, foreign Ldouble representation or invalid string bounds. | Validate selected scalar/string representations before rendering and reject malformed requests. | FMTBR | Automated |
| FMT-051 | Corrupt collection count cells, fixed-array extent or array offset in a raw PBC fixture. | Reject negative/excessive counts and malformed collection storage before selecting records. | FMTBR | Automated |
| FMT-052 | Corrupt a collection record tag, selected field, field-cell extent or deletion state. | Reject the record without accepting a partial typed collection or changing the destination. | FMTBR | Automated |
| FMT-053 | Follow every malformed direct gateway request with a valid formatted request in the same VM fixture. | Report the error, preserve prior destination bytes and recover to produce the subsequent expected result. | FMTBR | Automated |
| FMT-054 | Pass malformed native cm_host_value descriptors, null arrays or excessive counts to the host service. | Return a defined rejection without out-of-bounds argument access or destination changes. | HOST | Automated |
| FMT-055 | Change the caller thread numeric locale object, then perform successful and rejected typed formatting. | Use the service numeric format and restore the previous thread locale on both paths. | HOST | Automated |
| FMT-056 | Force an OS-level buffered output or flush failure with a controlled native fixture. | Return the documented failure value and host error state; no rollback of already transferred external bytes is claimed. | HOST | Automated |
| FMT-057 | Alternate VM Print/Println with new typed formatted output, both with and without newlines. | Observable stdout follows source order across host and VM buffering paths. | FMT | Automated |
| FMT-058 | Alternate VM output with legacy one-value stream, literal Printf, ordinary Print/Println and Ldouble host output. | Keep source order for the preserved legacy services as well as the new typed path. | FMT, HOST | Automated |
| FMT-059 | Re-execute the bounded input services after extending output formatting. | Preserve single-destination input-format restrictions and existing partial-input behavior; no variadic input parser is introduced. | SYS, HOST | Automated |
| FMT-060 | Qualify formatting compiler, library and native gateway workloads under current aggregate and instrumented runners. | Required current suite/component receipts exist; missing, stale, reduced or label-only evidence cannot qualify the integration. | LINUX, FULLSAN, RACE, RECEIPT | Automated |



<!-- NETWORK-BACKEND-SCENARIOS -->

## Network/backend and ownership additions

The retained catalog now defines **510 uniquely identified scenarios across 27 sections**. The original 382 scenario IDs and acceptance contracts are preserved; their qualification notes follow current tool availability. The following rows map every current network/backend and NonCopyable test method, plus build/dependency acceptance work. Automated means that a runnable fixture exists; the generated readiness and hash-bound receipts determine whether the current build passed.

The exact assertions in each named fixture are the acceptance oracle. Native checks, interpreted test methods and scenario rows are separate counts. Strict LSan is explicitly blocked in this environment; provider libraries are not uniformly instrumented. All protocol exchanges bind controlled loopback peers. No test sends mail or management requests to an external service.

## 20. HTTP, mail and Telnet clients

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| NET08-001 | Private libcurl capabilities. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_private_libcurl_capabilities | Automated |
| NET08-002 | Http get binary and duplicate headers. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_http_get_binary_and_duplicate_headers | Automated |
| NET08-003 | Binary post upload. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_binary_post_upload | Automated |
| NET08-004 | Explicit empty request header. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_explicit_empty_request_header | Automated |
| NET08-005 | Redirect method and body semantics. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_redirect_method_and_body_semantics | Automated |
| NET08-006 | Http error status is not transport failure. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_http_error_status_is_not_transport_failure | Automated |
| NET08-007 | Head has no body. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_head_has_no_body | Automated |
| NET08-008 | Redirects disabled by default. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_redirects_disabled_by_default | Automated |
| NET08-009 | Redirect protocol allowlist. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_redirect_protocol_allowlist | Automated |
| NET08-010 | Http follow redirect and effective url. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_http_follow_redirect_and_effective_url | Automated |
| NET08-011 | Response body limit discards partial output. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_response_body_limit_discards_partial_output | Automated |
| NET08-012 | Response header limit. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_response_header_limit | Automated |
| NET08-013 | Operation timeout. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_operation_timeout | Automated |
| NET08-014 | Verified https. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_verified_https | Automated |
| NET08-015 | Untrusted certificate rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_untrusted_certificate_rejected | Automated |
| NET08-016 | Wrong hostname rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_wrong_hostname_rejected | Automated |
| NET08-017 | Expired certificate rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_expired_certificate_rejected | Automated |
| NET08-018 | Http2 negotiated without fallback. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_http2_negotiated_without_fallback | Automated |
| NET08-019 | Http3 negotiated without fallback. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_http3_negotiated_without_fallback | Automated |
| NET08-020 | Smtp explicit plaintext local delivery. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_smtp_explicit_plaintext_local_delivery | Automated |
| NET08-021 | Smtp implicit tls. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_smtp_implicit_tls | Automated |
| NET08-022 | Smtp mandatory starttls. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_smtp_mandatory_starttls | Automated |
| NET08-023 | Smtp starttls unavailable fails closed. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_smtp_starttls_unavailable_fails_closed | Automated |
| NET08-024 | Smtp recipient rejection. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_smtp_recipient_rejection | Automated |
| NET08-025 | Pop3 explicit plaintext retrieval. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_pop3_explicit_plaintext_retrieval | Automated |
| NET08-026 | Pop3 implicit tls. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_pop3_implicit_tls | Automated |
| NET08-027 | Pop3 mandatory starttls. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_pop3_mandatory_starttls | Automated |
| NET08-028 | Pop3 wrong password. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_pop3_wrong_password | Automated |
| NET08-029 | Imap uid retrieval. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_imap_uid_retrieval | Automated |
| NET08-030 | Imap implicit tls. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_imap_implicit_tls | Automated |
| NET08-031 | Imap mandatory starttls. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_imap_mandatory_starttls | Automated |
| NET08-032 | Imap rev2 advertised uid operation. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_imap_rev2_advertised_uid_operation | Automated |
| NET08-033 | Imap custom search command. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_imap_custom_search_command | Automated |
| NET08-034 | Telnet real negotiation and byte exchange. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_telnet_real_negotiation_and_byte_exchange | Automated |
| NET08-035 | Header free stdlib client. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_header_free_stdlib_client | Automated |
| NET08-036 | Close is idempotent. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_close_is_idempotent | Automated |
| NET08-037 | Closed resource halts. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_closed_resource_halts | Automated |
| NET08-038 | Wrong resource type halts. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_wrong_resource_type_halts | Automated |
| NET08-039 | Wrong scheme halts before transfer. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_wrong_scheme_halts_before_transfer | Automated |
| NET08-040 | Url credentials rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_url_credentials_rejected | Automated |
| NET08-041 | Header newline rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_header_newline_rejected | Automated |
| NET08-042 | Header name rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_header_name_rejected | Automated |
| NET08-043 | Invalid limits rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_invalid_limits_rejected | Automated |
| NET08-044 | Upload bounds rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_upload_bounds_rejected | Automated |
| NET08-045 | Mail command newline rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_mail_command_newline_rejected | Automated |
| NET08-046 | Missing smtp envelope rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_missing_smtp_envelope_rejected | Automated |
| NET08-047 | Smtp envelope control rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_smtp_envelope_control_rejected | Automated |
| NET08-048 | Response read bounds. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_network_transfer.py::NetworkTransfer.test_response_read_bounds | Automated |

## 21. SSH and SNMP clients

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| SSN08-001 | Disabled profile empty owner cleanup. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::NativeProtocolTests.test_disabled_profile_empty_owner_cleanup | Automated |
| SSN08-002 | Ssh transport credentials buffers and lifetime. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::NativeProtocolTests.test_ssh_transport_credentials_buffers_and_lifetime | Automated |
| SSN08-003 | Snmp versions usm isolation values and lifetime. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::NativeProtocolTests.test_snmp_versions_usm_isolation_values_and_lifetime | Automated |
| SSN08-004 | Snmp exact scalar boundaries and typed set encoding. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::NativeProtocolTests.test_snmp_exact_scalar_boundaries_and_typed_set_encoding | Automated |
| SSN08-005 | Ssh classes binary streams and close. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::InterpretedProtocolTests.test_ssh_classes_binary_streams_and_close | Automated |
| SSN08-006 | Ssh parent close invalidates channel. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::InterpretedProtocolTests.test_ssh_parent_close_invalidates_channel | Automated |
| SSN08-007 | Snmp classes v2c and response lifetime. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::InterpretedProtocolTests.test_snmp_classes_v2c_and_response_lifetime | Automated |
| SSN08-008 | Snmp classes v3 authpriv. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::InterpretedProtocolTests.test_snmp_classes_v3_authpriv | Automated |
| SSN08-009 | Snmp invalid oid halts before request. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_ssh_snmp.py::InterpretedProtocolTests.test_snmp_invalid_oid_halts_before_request | Automated |

## 22. TLS connections and QUIC streams

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| TLS08-001 | Native binary streams lifetimes and rejections. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_tls_quic.py::TLSQUIC.test_native_binary_streams_lifetimes_and_rejections | Automated |
| TLS08-002 | Native address and undefined sanitizers. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_tls_quic.py::TLSQUIC.test_native_address_and_undefined_sanitizers | Automated |
| TLS08-003 | Native strict leak sanitizer. | An operating strict leak detector completes; the current environment refusal stays blocked and counts as zero completed leak checks. | tests/test_tls_quic.py::TLSQUIC.test_native_strict_leak_sanitizer | Blocked |
| TLS08-004 | Interpreted tls classes. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_tls_quic.py::TLSQUIC.test_interpreted_tls_classes | Automated |
| TLS08-005 | Interpreted quic classes. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_tls_quic.py::TLSQUIC.test_interpreted_quic_classes | Automated |

## 23. Web encoding, forms, headers and cookies

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| WEB08-001 | Codecs and html against independent stdlib. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_codecs_and_html_against_independent_stdlib | Automated |
| WEB08-002 | Decoders distinguish plus and decode once. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_decoders_distinguish_plus_and_decode_once | Automated |
| WEB08-003 | Malformed percent nul and utf8 stop the call. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_malformed_percent_nul_and_utf8_stop_the_call | Automated |
| WEB08-004 | Invalid native text and null rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_invalid_native_text_and_null_rejected | Automated |
| WEB08-005 | Ordered form pairs and snapshot lifetime. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_ordered_form_pairs_and_snapshot_lifetime | Automated |
| WEB08-006 | Query pair overlap against independent parser. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_query_pair_overlap_against_independent_parser | Automated |
| WEB08-007 | Query limits indexes and malformed tail. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_query_limits_indexes_and_malformed_tail | Automated |
| WEB08-008 | Headers keep set cookie duplicates and case. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_headers_keep_set_cookie_duplicates_and_case | Automated |
| WEB08-009 | Invalid header fields halt before output. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_invalid_header_fields_halt_before_output | Automated |
| WEB08-010 | Cookie options and explicit empty values. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_cookie_options_and_explicit_empty_values | Automated |
| WEB08-011 | Cookie invalid policy and characters. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_cookie_invalid_policy_and_characters | Automated |
| WEB08-012 | Status and deterministic mime helpers. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_status_and_deterministic_mime_helpers | Automated |
| WEB08-013 | Typed resources stale handles and snapshot ownership. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_typed_resources_stale_handles_and_snapshot_ownership | Automated |
| WEB08-014 | Scope cleanup passes shared handle capacity. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_web_backend.py::WebBackend.test_scope_cleanup_passes_shared_handle_capacity | Automated |

## 24. Provider cryptography and bounded compression

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| CRY08-001 | Dependency profile and loaded versions. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_dependency_profile_and_loaded_versions | Automated |
| CRY08-002 | Binary digest and hmac against independent runtime. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_binary_digest_and_hmac_against_independent_runtime | Automated |
| CRY08-003 | Pbkdf2 binary salt password and multiple blocks. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_pbkdf2_binary_salt_password_and_multiple_blocks | Automated |
| CRY08-004 | Pbkdf2 invalid bounds stop before output. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_pbkdf2_invalid_bounds_stop_before_output | Automated |
| CRY08-005 | Secure random prefix copyback and comparison. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_secure_random_prefix_copyback_and_comparison | Automated |
| CRY08-006 | Zlib and gzip interoperate both directions. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_zlib_and_gzip_interoperate_both_directions | Automated |
| CRY08-007 | Decompression requires one complete bounded stream. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_decompression_requires_one_complete_bounded_stream | Automated |
| CRY08-008 | Explicit compression levels and bounds. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_explicit_compression_levels_and_bounds | Automated |
| CRY08-009 | Managed byte bounds and result ownership. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_backend_services.py::BackendServices.test_managed_byte_bounds_and_result_ownership | Automated |

## 25. SQLite prepared statements and ownership

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| SQL08-001 | Available version and unused owner destructors. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_available_version_and_unused_owner_destructors | Automated |
| SQL08-002 | Database file interoperates with python both directions. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_database_file_interoperates_with_python_both_directions | Automated |
| SQL08-003 | Transactions constraints and statement recovery. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_transactions_constraints_and_statement_recovery | Automated |
| SQL08-004 | Read only failed open and busy recovery. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_read_only_failed_open_and_busy_recovery | Automated |
| SQL08-005 | Bindings snapshot lifetime reset and empty values. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_bindings_snapshot_lifetime_reset_and_empty_values | Automated |
| SQL08-006 | Single statement and configuration policy. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_single_statement_and_configuration_policy | Automated |
| SQL08-007 | Row and progress limits are recoverable. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_row_and_progress_limits_are_recoverable | Automated |
| SQL08-008 | Invalid states types bounds and handles halt. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_invalid_states_types_bounds_and_handles_halt | Automated |
| SQL08-009 | Connection close rolls back and scoped owners recycle. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_connection_close_rolls_back_and_scoped_owners_recycle | Automated |
| SQL08-010 | Native ordinary. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_native_ordinary | Automated |
| SQL08-011 | Native asan ubsan. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_native_asan_ubsan | Automated |
| SQL08-012 | Native disabled. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_database.py::DatabaseServices.test_native_disabled | Automated |

## 26. Compiler-enforced resource ownership

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| NCP08-001 | Fresh construction arrays factories and pointer lifetimes. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_fresh_construction_arrays_factories_and_pointer_lifetimes | Automated |
| NCP08-002 | Fresh value argument transfers one owner. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_fresh_value_argument_transfers_one_owner | Automated |
| NCP08-003 | Scalar copy assignment self assignment and casts rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_scalar_copy_assignment_self_assignment_and_casts_rejected | Automated |
| NCP08-004 | Existing value arguments and return copy rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_existing_value_arguments_and_return_copy_rejected | Automated |
| NCP08-005 | Class array copy assignment elements and value parameters rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_class_array_copy_assignment_elements_and_value_parameters_rejected | Automated |
| NCP08-006 | Inheritance composition nested arrays and dynamic fields propagate. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_inheritance_composition_nested_arrays_and_dynamic_fields_propagate | Automated |
| NCP08-007 | Public snapshot and setters cannot copy owned fields. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_public_snapshot_and_setters_cannot_copy_owned_fields | Automated |
| NCP08-008 | Pointer fields remain copyable borrowed references. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_pointer_fields_remain_copyable_borrowed_references | Automated |
| NCP08-009 | Default construction of containing and derived values allowed. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_default_construction_of_containing_and_derived_values_allowed | Automated |
| NCP08-010 | Template value containers and noncopyable templates. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_template_value_containers_and_noncopyable_templates | Automated |
| NCP08-011 | Ordinary value copy and const copy initialization unchanged. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_ordinary_value_copy_and_const_copy_initialization_unchanged | Automated |
| NCP08-012 | Header free export import preserves explicit and effective flags. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_header_free_export_import_preserves_explicit_and_effective_flags | Automated |
| NCP08-013 | Actual http owner copy rejected without overwriting output. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_actual_http_owner_copy_rejected_without_overwriting_output | Automated |
| NCP08-014 | Header free sys http owner copy rejected. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_header_free_sys_http_owner_copy_rejected | Automated |
| NCP08-015 | Actual stl owning containers reject value copy. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_actual_stl_owning_containers_reject_value_copy | Automated |
| NCP08-016 | Actual stl explicit swap retains single owners. | All explicit output, error, state, buffer and lifetime assertions in this fixture pass; the current receipt binds source, tests and executable/provider identities. | tests/test_noncopyable.py::NonCopyable.test_actual_stl_explicit_swap_retains_single_owners | Automated |

## 27. Dependency builds and combined qualification

| ID | Setup and action | Required result | Executable fixture | Status |
|---|---|---|---|---|
| DEP08-001 | Verify all nine dependency archives and pinned build tools before extraction/build. | A digest mismatch halts without accepting a replacement artifact. | 3rd_party/build.py; 3rd_party/lock.json | Automated |
| DEP08-002 | Rebuild Parrot, all nine private dependencies and the two commands in two source-only directories. | Both source-build receipts are current; every command resolves its rebuilt private SDK and all shipped EXZ outputs match canonical bytes. | tools/check_clean_build.py | Automated |
| DEP08-003 | Relocate the full runtime without PATH or loader/provider environment overrides. | Actual interpreted version, digest, compression and SQLite operations use the pinned private providers. | tests/test_tool_images.py; tools/check_distribution.py | Automated |
| DEP08-004 | Remove a required private dependency from a staged installation. | The package qualification fails even if the host has a same-named system library. | tests/test_tool_images.py; tools/check_distribution.py | Automated |
| DEP08-005 | Reinstall independent HTTP/2/HTTP/3 peers from the retained wheel cache. | All 13 wheels match pinned hashes and install offline into a separate directory; CMotive never loads them as runtime libraries. | 3rd_party/prepare_test_tools.py; evidence/test-peer-offline-install.log | Automated |
| DEP08-006 | Fill resource tables and exercise stale, wrong-type and populated foreign-context handles. | All 6146 destructor checks finish exactly once with deterministic quota rejection and no ID reuse. | tests/test_extension_resources.c; tools/qualify_network.py | Automated |
| DEP08-007 | Create and destroy resources concurrently in eight independent contexts under TSan. | Opaque extension identifiers remain unique and no race is reported. | tests/test_extension_resources.c; tools/qualify_network.py | Automated |
| DEP08-008 | Run Web native contracts through the registered typed gateway in ordinary and ASan/UBSan profiles. | All 26714 checks complete in each profile; invalid encodings, fields, quotas and lifetime cases retain their explicit errors. | tests/test_web_backend.c; tools/qualify_network.py | Automated |
| DEP08-009 | Run crypto/compression native contracts and a disabled-provider profile. | 1890 checks complete in each enabled profile and 13 unavailable-profile checks complete; failures preserve destination bytes. | tests/test_backend_services.c; tools/qualify_network.py | Automated |
| DEP08-010 | Run SSH/SNMP native adapter contracts under ASan/UBSan. | All four native groups finish, totaling 825 checks, with no sanitizer diagnostics; zero leak checks are claimed. | tests/test_ssh_snmp.py::NativeProtocolTests; tools/qualify_network.py | Automated |
| DEP08-011 | Replace a dependency manifest entry, native executable, test log, test count or qualification identity. | The release gate rejects stale or incomplete network/backend evidence and blocks packaging. | tests/test_release_evidence.py | Automated |
| DEP08-012 | Exercise the complete IMAP4rev2 behavior across independent production servers. | UTF-8 mailboxes, literals, flags/store/copy/move, unsolicited responses and cancellation conform to the chosen RFC9051 scope. | docs/NETWORK-CLIENTS.md | Manual/native |
| DEP08-013 | Run asynchronous transfer cancellation and many simultaneous backend requests. | Scheduler integration, shutdown, cancellation and bounded resource use pass a defined sustained-load profile. | docs/PRODUCTION-FOLLOWUP.md | Manual/native |
| DEP08-014 | Run the added dependency and network profile on each promised native OS/CPU. | Real target builds and executions pass with the target private SDK; Linux success does not substitute for these results. | tools/qualify_native.py; docs/NATIVE-RUNTIME-QUALIFICATION.md | Manual/native |
| DEP08-015 | Instrument the external providers and complete native leak qualification on a capable host. | Actual detector execution covers the providers and host adapters; blocked/skipped tests remain visible until completed. | docs/PRODUCTION-FOLLOWUP.md | Manual/native |

<!-- END-NETWORK-BACKEND-SCENARIOS -->

## Execution order and release decision

1. Validate the original source and all pinned patch inputs; apply patches to a
   fresh source tree. Build the native runtime and C engines.
2. Generate the two command `.exz` images with that runtime. Compile all shipped
   library `.exz` archives from the current interpreted sources using the newly
   built bytecode compiler image.
3. Run source/preprocessor/compiler/numeric/archive/command-image tests, then
   the complete original-core replay, independent models, Sys and template
   aggregate tests. Retain all stdout/stderr and timed command results.
4. Build the entire Parrot runtime with ASan+UBSan, link equally instrumented
   CMotive adapters and host services, and run the embedding/callback/lifetime
   regressions plus the broad upstream suite. Preserve every skipped, TODO,
   permission-blocked and known-defect result separately.
5. Qualify the installed distribution on each actual supported OS/CPU/compiler,
   including Unicode process creation, relocation and fresh native stdlib
   images. Run `python3 tools/qualify_native.py --build-dir <native-build>` after
   CMake configuration; unavailable tools produce BLOCKED rather than PASS.
6. Freeze inputs. Run the final hash-bound full suite and package checks. A
   source/test/binary change after qualification requires a new receipt.
7. Approve only the support profile established by those receipts. Native
   Windows/macOS/ARM, LSan, general upstream Task.wait and race qualification
   cannot be inferred from Linux component success.

## Observed scope and unresolved acceptance work

The current workstream has actual Linux execution evidence for the source,
compiler, archive, command-image, host process, core/Sys and runtime regression
families. Historical five-patch fully instrumented Parrot execution covered 446 upstream files and
14,277 TAP tests, with only the Unix-domain socket permission case preventing an
aggregate harness PASS. The ordinary build covered 448 files / 14,444 TAP tests with
that same environmental failure. These counts include upstream skips and
expected TODO failures; they are not counts of successful assertions.

The sixth alarm-synchronization patch has a focused before/after TSan
regression: the old runtime reproduces the race, while the corrected runtime
passes 36 complete public VM lifetimes, 72 actual alarms, the seven-assertion
upstream alarm fixture and the previously failing 22-group Sys suite. The
current final native, whole-command and race receipts must still match the
current pinned runtime patch profile. Historical broad results are not
relabeled as execution evidence for later patches.

The seventh empty-string export patch preserves allocated, terminated empty
strings while avoiding a null-source zero-length copy. Its public API regression
checks empty ASCII/UTF-8/UTF-16/UCS-4 exports, nonempty UTF-8 and embedded NUL
bytes. Formal-main argument tests include empty arguments through the real
command images. Current receipts determine the final execution result.

The eighth patch zeroes newly grown Parrot debug-line storage. A seven-patch
clean-build failure exposed one unused serialized debug word that varied across
processes while PIR, metadata and program results remained identical. The
focused allocator-pattern regression and two-clean-build comparison require
actual byte identity after the correction. Original failure logs and diagnostic
payloads are retained in `evidence/seven-patch-reproducibility-failure.zip`.

`evidence/sanitizer-host-probe.json` records that both a clean independent
program and an intentional-leak program fail LeakSanitizer thread suspension.
The current independent recheck in `evidence/qualification-preflight-06.json`
records denied thread attachment with no tracer attached; it does not establish
that a debugger is present. `evidence/socket-host-probe.json` records
AF_UNIX EPERM independently of Parrot. `evidence/parrot-task-proof.json` retains
the upstream Task.wait defect; scheduler-aware CMotive tasks use the tested
local scheduling/completion polling adaptation instead. Historical native-target availability and CMake preflight receipts record the
then-unavailable hosts/tools. Pinned CMake/CTest is now available on Linux
x86_64; the current native installation receipt determines its executed
qualification, and other hosts still require their own native runs.

Final production acceptance must use the release report's current identities
and explicit support scope. This document supplies the full scenario plan and
automation map; it does not convert unavailable checks or historical receipts
into a universal production-ready claim.
