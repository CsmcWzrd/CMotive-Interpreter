# Compiler baseline and robustness audit

> Historical 0.4 baseline audit. Its counts and limitations describe that recorded revision. For the current 0.5 implementation use `VERIFICATION.md`, `EVIDENCE-INDEX.md`, `ORIGINAL-LANGUAGE-BOUNDARIES.md` and the current build-bound receipts.

The interpreted compiler is a new native C frontend. Its test results do not
establish full compatibility with every feature of the recovered compiled
CMotive frontend. This audit separates source acceptance from executed
semantic checks and malformed-input robustness.

## Recovered conformance sources

`tests/test_original_conformance.py` copies the recovered
`cmotive-0.3.0-selfhost` conformance sources and headers into a temporary
directory, adds the required interpreted source markers, and runs
`CMotiveBCC --check`. Original files are not modified. The source bodies are
not translated or rewritten to make unsupported features pass.

The current recorded run examined 43 sources: 10 passed the check stage and 33
were rejected. Passing `--check` establishes parsing and emission only; it is
not a runtime conformance result. Rejections include unresolved native binding
functions, templates, function pointers, virtual dispatch, exception handling,
annotations, thread storage, type overloads, and Hit/Target forms. Some original
I/O declarations also conflict with the interpreter's reserved Print intrinsic.
The first diagnostic may hide further
unsupported features in the same source. Original package-loading,
preprocessor and include fixtures now pass the check stage.

The audit also contains 15 focused semantic probes. Thirteen satisfy their
oracles: private member access is rejected; constant assignment is rejected;
Double expressions and return values work; constructor/destructor effects
and automatic scope cleanup work; inherited field access works; unsigned
64-bit shift, Int/Uint 64-bit aliases, signed narrowing, and array argument
aliasing produce the expected results. The constant-assignment rejection is
currently achieved by rejecting the unsupported Const qualifier, and does
not establish general Const support.

Two remaining probes are explicitly rejected: type-based function overloads
and Float 32-bit rounding. The supported probes have no recorded silent
semantic mismatch. They are a limited set of oracles, not an exhaustive
language specification. Exact source diagnostics, compiler/runtime hashes,
and per-probe outcomes are recorded in
`evidence/original-conformance.json`.

To repeat the audit against a recovered source tree:

```sh
python3 tests/test_original_conformance.py \
  --baseline ../recovered/frontend/cmotive-0.3.0-selfhost
```

## Malformed-input robustness

`tests/test_compiler_fuzz.c` links only the native compiler. It uses a fixed
seed to exercise 1,513 source/interface mutation and boundary cases. These
include byte/token edits, invalid class relationships, malformed literals,
array bounds, tiny or absent diagnostic buffers, nested expression/block
limits, result ownership, failure cleanup, and repeated cleanup.

The recorded AddressSanitizer/UndefinedBehaviorSanitizer run completed with
67 accepted cases, 1,446 rejected cases, and 6,298 invariant checks. Every
generated source is less than 4 KiB. Accepted arbitrary mutants are checked
for result invariants; their runtime semantics are not asserted. Parrot is
not linked or exercised by this harness. LeakSanitizer is disabled because
this execution environment is under ptrace, so the run does not constitute
a leak-check pass.

`evidence/compiler-fuzz.json` records the source and executable hashes,
compiler version, sanitizer settings and test scope. The build and execution
logs are `evidence/compiler-fuzz-build.log` and
`evidence/compiler-fuzz-sanitized.log`.

These audits improve confidence in the implemented subset. Full original
language conformance and production qualification remain separate release
gates.

## Independent numeric CLI oracles

`tests/test_numeric_edges.py` compiles marked CMotive programs into actual EXZ
archives and executes them through the native VM. Its fixed-seed corpus has
1,342 numeric cases, all passing on the final recorded Linux x86-64 native
compiler/runtime build: 248 narrowing conversions, 192 mixed-type promotion
cases, 54 unary operations, 108 shifts, 218 signed division/remainder cases,
214 unsigned division/remainder cases, 65 integer-to-Double conversions,
76 Double-to-integer conversions, 115 Double arithmetic cases, 5 subnormal
boundaries, 7 Boolean conversions, and 40 required runtime errors.

Python arbitrary-precision integer arithmetic supplies the integer oracles.
Division uses truncation toward zero, and the remainder is computed from
`a - quotient*b`; Python's floor-division behavior is not used for signed
CMotive division. Narrow operands promote to signed I32 before mixed-type
rules are applied. Signed overflow outside the defined division-error probes
is excluded from this corpus.

Double oracles use Python binary64 values, including rounding transitions
around 2^53, 2^63 and 2^64. Every finite Double result must compare exactly
equal inside the VM to its round-trip decimal oracle. Its printed result is
also checked with relative tolerance 2e-14, accounting for Parrot's shorter
diagnostic formatting. The corpus includes the smallest/largest subnormal,
the smallest normal value, and arithmetic crossing that boundary. Out-of-range,
infinite and NaN floating-to-integer conversions must produce a runtime
error. Unsupported Float32 semantics are not treated as supported cases.

The report `evidence/numeric-edges.json` records the complete outcomes,
source and executable hashes, and whether the binaries remained unchanged
throughout the run. `evidence/numeric-edges-before-literal-fix.json` preserves
the earlier findings that led to exact binary64 constant emission: Parrot's
decimal PIR literal conversion could make equal-looking boundary constants
differ, and two invalid I64 conversions escaped their range guards.

This suite establishes observed numeric behavior on the qualified host. It
does not establish absence of undefined behavior in upstream Parrot's C
implementation, nor qualification of another CPU or operating system.
