# Original language evidence and interpreter boundaries

This audit compares executable implementation paths in the supplied native
frontend with the interpreter. It does not treat a keyword in a language document,
a parser accepting a declaration, or a test that never exercises an operation as
proof that the operation worked. The supplied self-hosted compiler and its older
Python bootstrap are considered separately because their capabilities differ.

**Complete replay of the supplied tests is a bounded compatibility result, not
exhaustive language parity.** The original-language suites cover 44 supplied
positive groups (736 assertions), 48 negative cases and 43 conformance inputs.
Separate executable conformance probes check observable semantics. Release
receipts bind their executed outcomes to a particular build; this source audit
does not itself qualify the current implementation. None of these finite
inventories covers every accepted source form.

The original source audit was completed on 2026-12-08; the interpreter capability
assessment was updated on 2026-12-16 for 0.9.1-dev / module ABI 7. This document is
a source audit, not a claim that a historical native executable was independently
rebuilt and tested for every row.

## Immutable source provenance

The project preserves the original compiler archive at
`vendor/cmotive-frontend-0.3.0-source.zip`. Its SHA-256 is
`555e81bf59f4b99d80765d01cb7dbb35797ddd35507076297dfa1364843a8c0f`.
It is byte-identical to `toolchain/CMotive-v0.3.0-source.zip` in the supplied
`CMotiveAndObjective-1.0.0-core 2.zip`. That outer supplied archive has SHA-256
`ccd813f52374efb561589572ff059dc229dd9e7b2673499dd3c7a460c445fada`.

All member paths below have the prefix `cmotive-0.3.0-selfhost/` inside the
preserved compiler archive. Line references refer to those unchanged members.
The short identifiers in the subsequent tables are defined here.

| ID | Archive member after the prefix | SHA-256 |
|---|---|---|
| S | `src/frontend/selfhost/CMotiveFrontend.CMOT` | `4b4ab7e0644176c35d8f07494abf82243fa227d6757508cd16131d409d095f6b` |
| H | `src/frontend/selfhost/cmotive_frontend_support.h` | `14d2097e8f6a0cb41a63e70476bf5a66c0c62c6fafa673f26a1803d38e95c7f0` |
| P | `legacy/python-bootstrap/src/cmotive/codegen.py` | `f83ce7685f5042f786d0678c4ad220eda4d3b219994fd2f68ff4b80325576844` |
| PP | `legacy/python-bootstrap/src/cmotive/parser.py` | `b19b8dab17fdf7703843d8491baf928678ab8a39ddd2f41b0985fe92e30b0d14` |
| PS | `legacy/python-bootstrap/src/cmotive/semantic.py` | `c5294eb4abf03ef25e22d82794239621aea81df644e4fb9b4ac749dff4e815c0` |
| R | `lib/Sys/runtime.c` | `0581383e4e0d8192be5c2cbe2d1e6ea7054f27512972e89109ff88d46e85b235` |
| E28 | `examples/028_static_function_decorator.CMOT` | `20df297633f6927eccf892c81b45b8d4a38d2bcbd7ffcc23ce0fc1fb03d0948f` |

The recovered files used for inspection were checked against these archive-member
hashes. The archive, rather than a reconstructed implementation, is the evidence
source. Current behavior and test mappings are documented in
`SUPPORTED-LANGUAGE.md` and `TEST-SCENARIOS.md`.

## Confirmed differences from working or accepted original source

| Feature | Original implementation evidence | Interpreter classification |
|---|---|---|
| Fixed arrays of class values | S:1104 extracts a fixed array extent; S:1141-1156 emits a native C array of the declared class and zeroes it with `memset`. This branch precedes scalar class construction and never registers per-element constructors/destructors. Basic zeroed/POD class arrays are therefore emitted, even though full array lifetime semantics were absent. | **Implemented in ABI 5.** Fixed local/field/global/task-local class-value arrays and owned dynamic arrays use initialized-prefix ownership, element copy/assignment and checked references. Zero preserves the basic zeroed/POD source case. The interpreter adds per-element lifetime behavior absent from the historical native branch; the complete contract and restrictions are explicit in SUPPORTED-LANGUAGE.md. |
| Integer and Float literal suffixes | Original expression lowering preserves C literal tokens; examples 015/016/017 use LL/U/ULL/F and examples 046/047 use ULL before a rotate. | **Implemented compatibility.** Integer widths/signedness are selected explicitly with malformed/overflowing literals rejected. F/f parses directly to binary32. Rational-arithmetic rounding oracles and all five unchanged examples execute through the VM. |
| Volatile spelling | S:635 strips Volatile during native type conversion and S:1057 strips the local qualifier. The older Python P:1009 emits C volatile, so the two historical backends differ. | **Source spelling accepted with an explicit managed contract.** Reads/writes continue through checked cells; Const remains enforced. The interpreter does not claim native memory ordering, device-memory semantics or synchronization. The original example and independent alias/read/write regression execute. |
| Dynamic/Type opaque aliases | S:681 maps both to `void*`; examples 025 and 026 initialize Dynamic storage with Null. | **Implemented compatibility.** Dynamic and Type are canonical managed Void* aliases, including nullable storage, typed calls, templates, callbacks and imported metadata. Dynamic Struct/Expand retains its record-declaration meaning; the aliases do not expose native addresses. |
| Nested class declarations | S:446 recursively invokes parse_class; S:430 records the result in the flat class table. Example 092 constructs only its outer class. | **Implemented declaration compatibility.** Nested Class declarations enter the flat package class table, matching the supplied implementation. This does not add Outer::Inner lexical identity or enclosing-object private access. |
| Untyped New() | S:838-840 lowers it to CMotive_New(1). Example 094 allocates and deletes that generic storage. | **Implemented compatibility.** New() allocates one owned zeroed managed byte; the ordinary checked Delete path releases it. Typed managed allocation remains available. |
| `$Class` out-of-class methods | S:543 parses the dollar-prefixed owner and attaches the function to the named class. Example 097 exercises this declaration form. | **Implemented compatibility.** A dollar-prefixed class or package-qualified class owner attaches a method body to a local class. Earlier visibility/default/dispatch declarations are preserved; unknown/imported owners and conflicting or duplicate bodies are rejected. |
| `Static` function decoration | E28:3 uses it on `HelperStatic`. S:354 recognizes the decorator; S:447 and S:542 discard it. P:1131 emits the same ordinary signature as an undecorated function. | **Implemented compatibility.** Ordinary free functions and methods accept `Static`; it does not add internal linkage or static storage, matching the actual original behavior. The language-completion regression executes a method with an instance field, a free function and an imported function, and rejects applying this compatibility decorator to variables or constructors. |
| Other historical function decorators | S:354 also recognizes `Inline` and `Register`; S:632-637 strips storage/decorator words during type conversion. `examples/127_thread_local_tstore_syntax.CMOT` decorates a function with `Tstore` without defining a task-local variable. | **Implemented compatibility.** Inline/Register/Tstore/ThreadStore decoration on ordinary functions and methods preserves ordinary behavior; no native inlining, register allocation or function-level TLS is invented. Actual Tstore/ThreadStore variables retain their implemented per-task storage semantics. Executable regressions cover each spelling, combined decoration and imported functions. |
| Native OS threads | R:406 calls `CreateThread`; R:412 calls `pthread_create`. R:413-416 use native join/detach/current/yield. | **Intentionally changed execution profile.** Interpreted callbacks use the Parrot local cooperative scheduler. Start/Join/Detach, shared managed state, error propagation and task-local variables are implemented, but simultaneous OS-thread execution is not promised. A blocking host call can block cooperative progress. |
| Variadic native stream formatting | S:1193-1230 rewrites the bare console chain to native `printf` or `scanf` with the source format and argument list. S:1652 also emits a variadic output stream wrapper; R:302-305 supplies native variadic helpers. | **Bounded typed output extended in 0.9.1 / ABI 7.** Implicit console calls with zero or multiple arguments and ordinary `FormatArguments` overloads support sequential or numbered conversions, reused numbered values, and signed dynamic width/precision. Every supplied slot must be referenced; numbering gaps, mixed modes and incompatible kinds are rejected. The one-value implicit path and original ordinary stream overloads retain their legacy behavior. The 32-slot, 32-conversion and 4,096-byte format bounds remain. `%n`, raw/native pointers, untyped argument forwarding and native variadic input remain outside the profile. See [FORMATTED-OUTPUT.md](FORMATTED-OUTPUT.md). |
| Native includes and native object linkage | S:542 collects NativeInclude paths; S:1651 emits headers. S:2084 invokes the C compiler with objects, library paths, libraries and native flags. | **Deliberately excluded by the interpreter separation requirement.** NativeInclude, native objects, arbitrary foreign symbols and mixed native/interpreter linkage are not enabled. A closed typed host-service registry provides the supported system boundary. |
| Native layout and pointer reinterpretation | Original expressions are emitted as C, casts are lowered in S:798 and Sizeof becomes C sizeof in S:796. Arrays use C storage in S:1153. | **Defined managed replacement.** Sizeof reports the documented CMotive logical value layout; it does not expose Parrot allocation size or authorize native ABI access. References are checked managed cells/arrays/objects, not numeric machine addresses. Native reinterpretation and raw pointer arithmetic across object representations are outside the profile. |

These distinctions must remain visible in a release decision. Native linkage is
excluded by the requested interpreter design; cooperative scheduling and bounded
typed formatting remain explicit execution-profile differences. The previously
identified class-value array, opaque alias, nested declaration, untyped allocation and
dollar-prefixed method gaps are implemented in ABI 5 and have focused execution
tests. The audited function decorators, numeric suffixes and Volatile spelling
remain accepted. Passing finite test inventories does not erase the documented
profile differences or establish exhaustive language parity. ABI 6's additional
formatted-output coverage does not remove the `ORIGINAL_LANGUAGE_PARITY` blocker:
native task parallelism, remaining formatting/input differences and the explicit
managed limits still require an honest acceptance decision.

### What ABI 6 adds to historical formatted output

The strongest archived evidence for a source argument list is the bare
`cout.expect(format).write(a, b, ...)` rewrite. The original
`lib/Sys/IO.HMOT` declarations of `Printf(fmt)`, `Sprintf(dst, fmt)` and
`Scanf(fmt)` have fixed arity and pass only those declared parameters. New
`Printf`/`Sprintf` overloads accepting a managed `FormatArguments` collection are
an ordinary typed library extension, not evidence that those original CMotive
declarations already supported arbitrary source varargs.

The current compiler preserves explicit declaration precedence. `Plugin Sys::IO`
introduces an ordinary global `cout`; its methods are resolved normally. That
object uses `ExpectValues(format)` / `write(&values)` or
`WriteFormat(format, &values)` for multiple values. The implicit source argument
list applies only when no ordinary declaration binds `cout`. No arbitrary user
function named `Printf`, `Sprintf` or `write` is replaced by compiler magic.

The new request permits at most 32 consumed values, including dynamic width and
precision arguments; formats are bounded to 4096 bytes excluding NUL and results
to 1,048,575 bytes before a final destination NUL. Signedness, string lifetime and exact
Ldouble values are checked. Integer length modifiers select no native storage
layout: rendering uses the managed value's actual width. Validation precedes a
staged output or destination copy, while normal operating-system write failures
retain their error-result convention. Input and the one-value legacy output
contract remain separately documented in [SYS-STDLIB.md](SYS-STDLIB.md).

`ORIGINAL-EXAMPLE-INVENTORY.md` records a separate systematic check of all 165
original example inputs. The current inventory accepts 152 and rejects 13, with
each rejection categorized and its original implementation reviewed. It does not
claim those 152 programs were executed. The language-completion suite separately
executes the eleven unchanged suffix/qualifier/decorator examples covered by the
earlier compatibility closure described above. The legacy-compatibility suite
additionally executes the five unchanged opaque-alias, nested-declaration,
untyped-allocation and dollar-method examples now supported in ABI 5.

## Historical grammar that was not implemented as the claimed semantics

| Area | Concrete original evidence | Classification |
|---|---|---|
| Blend / Union | S:542 consumes each declaration through its closing brace and continues, with no model or emitted layout. P imports BlendDecl, but its executable generation has no union/Blend emission path. | **Not originally implemented.** Current explicit rejection is not the removal of a working native union implementation. Native C reinterpretation was a separate capability. |
| Multiple inheritance | H:85 contains one `Class.base`; S:426 takes one name and S:428 skips remaining base text until `{`. Lookup follows that one base at S:324,333,339. PS:40-41 explicitly rejects multiple bases in the older Python backend. | **Not originally implemented.** Accepting and discarding extra base text was not multiple-base layout or dispatch. |
| Private/protected inheritance behavior | S:427 consumes visibility without storing it; H:84 retains no inheritance-access mode. S:441 also discards class-member visibility. PP:370,373 retains spelling, but P:827 emits the single base and PS:39 does not enforce inheritance access. | **Access semantics not originally implemented.** The interpreter enforces member visibility but restricts inheritance to public single inheritance. Previously accepted non-public inheritance spelling is a stricter syntax boundary, not a regression of working private-base access checks. |
| General unary/index/call/assignment Operation | S:404 maps the small operator set; S:810 dispatches only identifier/binary-operator/identifier forms for `+ - * / % ==`. PP:575 parses broader names, but P:48 and P:1539 only lower binary expressions. | **Those general dispatch forms were not implemented.** Current binary Operation supports typed overloads and more operators, including comparisons, shifts and bitwise operations. |
| Bound instance-method callbacks | S:530 models Fptr as a package-level signature; S:1777 emits a plain C function-pointer typedef. S:880 lowers an immediate method call with its receiver. P:1126 likewise emits a plain function-pointer typedef; P:1565,1577,1584 lower calls, not bound closures. | **Bound closures not originally implemented.** Typed managed free-function callbacks, overload selection, invocation and archive metadata are implemented here. |
| Implicit template deduction | S:503,513,521 skips template bodies; S:836 special-cases Identity and S:872 substitutes generic allocation fallback. The older Python backend really instantiates templates, but P:331 requires explicit `<...>` and P:363,371 substitutes those supplied arguments. | **Deduction not originally implemented.** Explicit typed function/class monomorphization, nested types, inheritance and imported template metadata are implemented here. |
| Typed exception matching | S:1323 skips Catch's specification; S:1337 executes its body. S:1651 emits a `const char *` throw path. P:1307 uses an unconditional catch and P:1437 turns a numeric literal into a fixed text message. | **Typed matching not originally implemented.** Interpreter payload typing, binding, matching, rethrow and object cleanup are real added semantics. The original typed-catch example never throws, so its success alone is not evidence for matching. |

## Genuine older capabilities now addressed

The historical Python bootstrap implemented some behavior the later self-hosted
frontend lost. This audit does not use the narrower self-hosted implementation to
avoid those compatibility obligations.

- **Function-local Global declarations:** P:231 collects them recursively;
  P:897 emits globals and P:1324 suppresses their local emission. S:1631 instead
  ignores its parsed flag. The interpreter implements package-wide hoisting,
  duplicate checks and initializer capture restrictions.
- **Thread-local values:** P:1005 and P:1025 emit static `_Thread_local` storage;
  S:632-633 and S:1054-1055 discard the qualifier. The interpreter implements
  actual storage keyed to the cooperative task, including lazy initialization,
  failure retry, cross-archive metadata and task-end destruction. Task identity
  is the declared managed replacement for native OS-thread identity.
- **Explicit templates:** the older Python implementation discovers explicit
  applications and substitutes their parameters. The interpreter now compiles
  genuine specializations rather than relying on the self-hosted compiler's
  Identity and fixed Sys-container substitutions.

## Class-value array implementation and remaining boundaries

ABI 5 connects bounded array storage with class construction, initialized-prefix
abort, cloning, assignment and scope/global/task cleanup ownership. Element
references retain their allocation owner and offset. The focused tests exercise
construction and destruction order, partial failures, independent copies,
identity-preserving assignment, generated accessors, inheritance/virtual dispatch,
recursive Const/layout checks, owned New arrays, Delete aliases and stale access.
An independent Python list model compares observable state across in-unit and
separately compiled classes rather than deriving expected values from PIR.

Whole-array address-of, multidimensional/pointer-to-array declarations, array
Throw/Catch payloads and per-element constructor arguments for New arrays remain
explicitly unsupported forms. These are documented profile boundaries; they are
not evidence that those semantics worked in the supplied native implementation.
The original native class-array branch established only the zeroed fixed/POD
capability described above. See `SUPPORTED-LANGUAGE.md` for the actual lifetime,
reference and exception guarantees, and current hash-bound qualification receipts
for executed coverage.
