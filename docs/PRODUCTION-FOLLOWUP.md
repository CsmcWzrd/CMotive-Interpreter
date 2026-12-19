# Production follow-up: concrete continuation work

## Current 0.9.1 development iteration — 2026-12-16

The recovered fixed base and guarded loader-validator correction are retained
as history. The current source integrates checked direct array access and a
safe fast path for unsigned division, plus numbered typed format operands.
The command tools, images and all three standard libraries have been rebuilt;
complete current qualification is still in progress. See `VERIFICATION.md` for
observed results. Existing 0.9.0 receipts do not qualify changed source or tests.

The full thread-sanitizer run must retain the original 240-mutation map oracle
and its compiler/VM deadlines. A detector control or partial suite pass cannot
close the race gate. Current LeakSanitizer startup remains blocked; separately
validated Memcheck diagnostics provide additional information without replacing
the specified leak gate. Native Windows/macOS/ARM work also requires both
implementation completion and actual matching hosts.


This is a work plan, not an execution receipt. Writing it did not implement or
run any of the proposed changes. The current decision is always the generated
[PRODUCTION-READINESS.json](../PRODUCTION-READINESS.json), evaluated by
[tools/release_gate.py](../tools/release_gate.py). Existing requirements remain
in force; a successful finite test inventory does not establish full parity.

Use the workstream numbers in [ITERATIONS.json](../ITERATIONS.json) as stable
references. Reconcile older ledger descriptions with the current source audit
and final receipts before updating their status. Class-value arrays and the
legacy opaque-alias/nested-class/New()/dollar-method forms are now implemented;
they are regression obligations, not future implementation tasks. The current
gate still records cooperative scheduling and bounded formatting as original
execution-profile differences. See
[ORIGINAL-LANGUAGE-BOUNDARIES.md](ORIGINAL-LANGUAGE-BOUNDARIES.md) and
[ITERATION-06-REVIEW.md](ITERATION-06-REVIEW.md).


## Current phase-two state: 0.9.0-dev

The phase-two source integrates the former XML, PCRE2, ICU and IMAP candidates.
The pinned curl, libxml2, PCRE2 and ICU providers have been compiled and used;
the eight other source-built provider libraries are retained from the recovered
interpreter checkpoint. Current commands, bytecode images, the three standard
libraries and the supplied examples have been rebuilt. The Apache module uses
one interpreter process per request under the event and worker MPMs. File and
console logging, binary streams and bounded original runtime call stacks are
implemented. See [PHASE2-GUIDE.md](PHASE2-GUIDE.md) for the current interfaces.

`IMAPClient.RequireRev2(True)` and its connection-bound capability/activation
path are now integrated. The curl capability-reset correction is also integrated
and its separate 29-case provider fixture has passed. These results supersede
the implementation-status statements in the historical 0.8 section below; the
original six-case investigation and its unexpected failure remain unchanged
historical evidence. Complete RFC 9051 conformance is still outstanding.

The active work is qualification of the integrated build. A first broad run
exposed XML null-argument diagnostics and Unicode null-locale/parser defects.
Their guarded corrections and original failures are retained under
`evidence/phase2/backend-corrections/` and
`evidence/phase2/aggregate-attempt1-interrupted/`. Qualification also exposed a
two-read process-observation race in the Apache test, with its separate retained
correction packet. Current results belong in `VERIFICATION.md` and the generated
readiness report; this work plan does not grant qualification credit.

After that qualification and a saved checkpoint, remaining source work includes
broader typed IMAP/MIME operations and interoperability, asynchronous
cancellation, network database drivers and pooling, XML XPath/serialization,
Unicode collation, and broader library completion. Native simultaneous task
execution, original-source debugging and the existing language/platform
requirements remain separate. Actual missing OS/CPU runs and a usable leak
detector require suitable execution hosts; repeating the same Linux run cannot
satisfy them.

## Historical 0.8 network/backend packet and priority

The following packet and isolated provider investigation describe the earlier
0.8 state. Statements that a candidate is unintegrated apply to that historical
state, not the current phase-two implementation described above.

The requested network/backend work takes priority for this continuation. It adds
HTTP/1.1, HTTP/2, HTTP/3, SMTP, POP3, an explicit IMAP UID/search subset, Telnet,
SSHv2, SNMPv1/v2c/v3, verified TLS, QUIC streams, Web helpers, cryptography,
compression and SQLite through nine source-built private shared-library dependencies.
The implementation uses module ABI 7 so the compiler-enforced `NonCopyable`
resource-owner contract survives separately compiled libraries. The original
50-item ledger remains historical; an iteration count never promotes production.

Read the generated [readiness report](../PRODUCTION-READINESS.json), the current
[verification report](../VERIFICATION.md), and the exact
[backend scope](PYTHON-PHP-BACKEND-MAP.md) before selecting more work.
Full IMAP4rev2 conformance, an asynchronous scheduler integration, server/gateway
APIs, broader database drivers and XML/Unicode/regex facilities remain explicit
follow-up work. The existing native-platform, leak-detector, language-parity,
source-debugging and complete-standard-library requirements remain in force.

A recovered older receipt is diagnostic history until the source, test, SDK and
executable identities have been rechecked against this packet. Recompile all
command images, libraries and applications for ABI 7; reject mixed ABI archives.

### Next bounded IMAP packet

After the active qualification freeze, address rev2 activation on the connection
that performs each read operation. The current API is `IMAPClient.Fetch` and
`IMAPClient.Command` with raw response accessors; it has no typed `Search` method.
The preserved [provider prerequisite review and isolated proof](../evidence/iteration-08-imap-provider-proof/REVIEW.md)
demonstrates a possible integration design; it does not add an API, change the
current documented subset, or establish full protocol conformance.

[RFC 9051 Appendix A](https://www.rfc-editor.org/rfc/rfc9051.html#appendix-A)
requires explicit activation when a client chooses rev2 on a server advertising
both revisions. [RFC 5161 section 3.1](https://www.rfc-editor.org/rfc/rfc5161.html#section-3.1)
makes enabled features last for that connection. A separate custom-command call
does not establish the state of a later reconnected transfer. The proof keeps one
fresh private libcurl easy handle/cache across post-authentication CAPABILITY,
optional ENABLE, and the requested read. Its `CURLOPT_PREREQFUNCTION` callback
uses only `curl_easy_getinfo(CURLINFO_CONN_ID)` and aborts if the connection
changes before the operation. No callback performs I/O or reenters a transfer.
This public-API composition is demonstrated in an isolated native harness but
is **not integrated into CMotive**. No provider patch or new interpreter API has
been implemented for it.

The [exact execution receipt](../evidence/iteration-08-imap-provider-proof/result.json)
retains one native compile and six loopback cases, with no repeats:

| Case | Preserved outcome |
|---|---|
| Stable dual-revision connection | Expected pass: one connection, activation before SELECT/UID FETCH, exact body. |
| Rev2-only peer | Expected pass: successful read without dual-revision activation. |
| Tagged OK without enabling confirmation | Expected pass: semantic rejection before mailbox access. |
| Reconnect after CAPABILITY | Expected pass: changed connection ID rejected before ENABLE/mailbox access. |
| Reconnect after ENABLE | Expected pass: changed connection ID rejected before SELECT/fetch. |
| STARTTLS/authentication ordering | Unexpected exit 67 (`CURLE_LOGIN_DENIED`) before LOGIN/PREREQ; execution stopped. |

The overall receipt remains **`UNEXPECTED_STOPPED`**, not a six-case pass. The
first five cases use explicit local plaintext fixtures. In the sixth case, the
peer advertised LOGINDISABLED before TLS and removed it afterward. The provider
completed TLSv1.3 and refreshed CAPABILITY, then exited before LOGIN. Static
review shows that `imap_perform_capability()` does not clear `login_disabled`,
consistent with stale capability state in this trace. This is a concrete finding
in the pinned provider's LOGIN-fallback path, with no correction or rerun in this
packet.

The peer deliberately offers only LOGIN fallback and lacks the mandatory
AUTH=PLAIN support specified in
[RFC9051 section 7.2.2](https://www.rfc-editor.org/rfc/rfc9051.html#section-7.2.2).
It is not a complete conforming rev2 server; the failure is **not evidence that
all conforming rev2 servers fail**. A future SASL-PLAIN/authentication fixture and
a separate capability-reset investigation must retain that distinction. The
[retained manifest](../evidence/iteration-08-imap-provider-proof/SHA256SUMS.json)
binds the exact harnesses, logs, wire events, callback IDs and provider identity;
the copied packet preserves the original receipts unchanged.

The prospective files are `src/host_transfer.c`, `src/transfer_intrinsics.def`,
`stdlib/include/Sys/Network.HMOT`, and the existing network fixture/test files.
Acceptance needs strict and dual-revision peers, activation before mailbox use,
capability changes, reconnects, rejected activation, exact returned data, response
bounds, and header-free EXZ consumers. Verify exact ESEARCH bytes and preserve one
overall operation deadline across negotiation and the read. Preserve existing
default behavior and ownership tests. Typed UID-search convenience is separate
work and does not establish full protocol conformance. These remaining acceptance
steps are a continuation plan; the isolated native proof does not count as
integrated product qualification.

## Continuation order and decision points

| Work packet | Work possible in source | External prerequisite | Completion evidence |
|---|---|---|---|
| F0: preserve qualified integrations | Review results and preserve current source/test/artifact identities | Complete the next batch’s canonical jobs before publishing it | Fresh integrated receipts, followed by the unchanged production gate |
| F1: native task semantics | Runtime ownership investigation, a bounded native harness, then implementation if the ownership protocol is proved | Native runtime and detector execution on each supported platform | Actual simultaneous execution plus shared-state, lifetime and detector results |
| F2: managed formatting compatibility | Typed argument representation, format parser, compiler/library integration | Native platform runs for platform-dependent formatting behavior | Exact output and checked-input oracles; current rejections retained where still required |
| F3: portable extended precision | Numeric backend abstraction, canonical binary80 implementation and independent vectors | Each target's compiler/SDK and actual native execution | Full extended arithmetic/library/ABI qualification, without a Double substitute |
| F4: native target qualification | Windows blocking-input fixture; missing target configurations and loader fixes | Actual requested OS/CPU hosts, CMake/CTest and native SDKs | Valid retained installation receipts for every required target |
| F5: leak and upstream-runtime qualification | Reproducers and narrowly justified fixes after a real failure | A host allowing normal detector thread suspension and required OS facilities | Detector controls plus full product qualification; upstream failures separately resolved |
| F6: broader library completion | Explicit generic range/API contracts and module-by-module interpreted implementations | Only the OS services needed by each selected module | Per-API independent models, compiled-library consumers and provenance |
| F7: source debugging | Source-origin mapping, runtime frames and a bounded debugger interface | Native runs for supported debugger backends | Exact source locations, stepping/inspection and deterministic debug artifacts |

The first F2 output packet is implemented in 0.7; its remaining compatibility
audit and F3, F6 and F7 can continue as isolated work after the active freeze ends.
F1 needs a demonstrated runtime ownership protocol before callback parallelism is
enabled. F4 and F5 cannot be completed by more iterations on an unchanged,
unsuitable host. F3 is also a prerequisite for a target whose native numeric
profile fails the present extended-precision contract.

The historical **0.7.0-dev / ABI 6** canonical qualification completed: 31 Linux jobs,
32 ordinary/instrumented component results, 15 full-command sanitizer suites,
8 TSan components and 9 interpreted TSan suites. Two clean source builds produce
12 EXZs byte-identical to each other and to the canonical artifacts. The current
gate remains NOT_GA for remaining task/format profile differences, missing native
targets and blocked leak qualification. The inherited broader-library and source
debugger work also remains explicit. See [VERIFICATION.md](../VERIFICATION.md).
F0 below remains the freeze-and-evidence procedure for every further batch.

## F0 — finish each integration before starting another batch

Preserve the active canonical results. Do not edit build/test inputs or start
another qualifying run in that checkout while its snapshots are being measured.
Review the aggregate, sanitizer, race and clean-build receipts against the actual
required sets in [tools/release_gate.py](../tools/release_gate.py), not remembered
suite totals. Any newly discovered failure gets a minimal reproducer and a
before/fixed comparison; after a fix, refresh every affected fingerprint-bound
receipt. Candidate-worktree observations do not replace canonical qualification.

On a frozen future batch, run the existing workflows sequentially:

```sh
make qualify
python3 tools/qualify_race.py
python3 tools/release_gate.py --require-production
```

`make qualify` runs the Linux aggregate through
[tools/qualify_linux.py](../tools/qualify_linux.py); it does not run TSan.
The race runner's `--native-only` option is a reduced investigation scope, not
the full production result. Current validated SDK reuse may be used only through
the runner's checked receipt mechanism. Exit 3 from the final command is the
expected refusal while production blockers remain. Packaging and final extracted
distribution validation remain separate obligations in
[tools/package_release.py](../tools/package_release.py) and
[tools/check_distribution.py](../tools/check_distribution.py).

## F1 — simultaneous native tasks without unsafe VM reentry

**Current implementation:** [src/compiler.c](../src/compiler.c) emits
`_task_start`, `_task_worker`, Join/drain and task-local cleanup helpers. Start
uses `schedule_local`; callbacks share actual managed values on the owning
interpreter. [Thread.HMOT](../stdlib/include/Sys/Thread.HMOT) and
[Locks.HMOT](../stdlib/include/Sys/Locks.HMOT) expose that cooperative contract.
The historical unsafe Task.wait migration path is documented in
[NATIVE-RUNTIME-QUALIFICATION.md](NATIVE-RUNTIME-QUALIFICATION.md). A blocking host
operation can prevent other cooperative callbacks from progressing.

The 0.7 [source ownership audit](ITERATION-07-NATIVE-TASK-AUDIT.md) records the
existing worker-interpreter/Proxy mechanism and unresolved owner-write, rooting,
identity, continuation and orderly worker-shutdown obligations. No native task
implementation or harness execution is claimed. The next deliverable is the
audit's isolated F1-P0/P1 finite two-worker lifecycle harness, beginning with
baselines and repeated embedding before any runtime lifecycle patch. Retain the
exact source, identities, commands, raw output and failure classification. Establish which
supported runtime mechanism can execute callbacks simultaneously without moving
a live continuation onto an unrelated thread. **Do not invoke a live Parrot VM
from arbitrary native worker threads or share its PMCs across interpreters by
passing raw pointers.** Separate interpreters with copied inputs do not preserve
the present shared-reference semantics; process workers likewise do not close
the original native-thread parity requirement.

Only after that proof, implement explicit ownership transfer/synchronization,
shared managed-state access, task-local identity, error delivery and shutdown.
Native workers performing isolated blocking OS work and returning results to the
owning scheduler are a useful separately scoped feature, but do not establish
parallel CMotive callback execution.

**Required validation:** a synchronized rendezvous showing distinct native worker
identities and overlapping callback progress without source-level Yield; shared
array/object mutations under real synchronization; GC pressure; nested task
creation; Join/Detach/self-join rules; task-local construction/destruction;
ordinary exceptions; terminal exit 70; and main's drain/cleanup/recovery behavior.
Retain the exact lifecycle regressions in
[tests/test_class_value_arrays.py](../tests/test_class_value_arrays.py), existing
task/lock cases in [tests/test_sys_stdlib.py](../tests/test_sys_stdlib.py), and
independent array models in
[tests/test_array_value_models.py](../tests/test_array_value_models.py).
Run full-runtime ASan/UBSan/TSan and leak checks with working controls. A timing
speedup or a TSan clean probe alone does not meet this gate. Until proved, retain
the cooperative profile and its parity blocker. This addresses ledger 20/45.

## F2 — typed output implemented; remaining compatibility work stays explicit

The first output packet is implemented in **0.7.0-dev / module ABI 6**. The
compiler lowers implicit zero/multiple-value console writes into a typed tail.
The new `Sys::IO::FormatArguments` class supports ordinary stream and
Printf/Sprintf overloads through separately compiled Sys library metadata.
[FORMATTED-OUTPUT.md](FORMATTED-OUTPUT.md) is the current source/API contract.

The host validates sequential signed/unsigned, byte character, managed string,
Double and Ldouble conversions, including dynamic width/precision. Format input
is bounded to 4,096 bytes and 32 total value slots, including star operands.
The VM gateway snapshots typed inputs, preserves unsigned values, checks managed
collection shape/lifetime and validates destination capacity. Complete validation
precedes staged output; an OS write or flush failure may still leave external
output partially committed. Host console calls flush before returning to Parrot,
so mixing them with VM Print/Println preserves source order. Borrowed strings
retain their documented evaluation/lifetime semantics.

The focused implementation evidence is 44 compiler/runtime groups, 26 library
groups, 40 real-PBC gateway scenarios (441 checks), and eight independently
retained source probes. These focused results do not replace the current
aggregate, full-command sanitizer, TSan and clean-rebuild receipts. The final
release verification report must identify which current qualification actually
completed. Source and raw independent review records are retained under
[evidence/iteration-07-review](../evidence/iteration-07-review/).

**Remaining work:** retain the archived native source-form matrix and determine
which additional input/output forms have a useful managed contract. Exactly one
implicit value and the ordinary legacy stream path retain their original rules;
positional formatting, unrestricted native variadics and a corresponding general
multi-destination input API remain unimplemented. Do not infer full native
variadic parity from the new output subset or silently replace fixed-arity legacy
APIs. Native addresses, `%n` and native ABI linkage remain outside the interpreter
design. Choose any next compatibility packet from a concrete preserved source
example, define typed ownership and failure semantics first, and preserve the
original positive and negative outcomes in regression tests.

Further implementation requires exact bytes and counts, signed/unsigned and
extended-precision oracles, malformed/count/type rejection, buffer capacities,
partial-input semantics where applicable, stream-state isolation, header-free
imports and sanitizer/race execution. Preserve the current tests in
[tests/test_formatted_output.py](../tests/test_formatted_output.py),
[tests/test_format_library.py](../tests/test_format_library.py),
[tests/test_format_bridge.c](../tests/test_format_bridge.c), and
[tests/test_host_services.c](../tests/test_host_services.c). This addresses ledger
20/21 but does not close their complete parity or broader-library obligations.

## F3 — preserve binary80 semantics on other native numeric layouts

**Current prerequisite:** `cm_host_ldouble_supported` in
[src/host_services.c](../src/host_services.c) requires little-endian x87 binary80
in 16-byte `long double` storage, with 64 significand bits and the x87 exponent
range. `cm_host_value.extended` itself is a C `long double` in
[src/host_services.h](../src/host_services.h); replacing only pack/unpack would
leave arithmetic, parsing and math dependent on the host's layout. The native
probe and verifier enforce this in
[tools/qualify_native.py](../tools/qualify_native.py) and the `NUMERIC_PROFILE` in
[tools/native_evidence.py](../tools/native_evidence.py).

For an unsupported target, introduce a complete extended-number backend behind
the existing typed descriptor, with canonical sign/exponent/significand storage,
normalized padding, decimal conversion, rounding, special values and checked
integer conversions. Cover **every existing extended operation** in the registry,
including the math functions and printing used by
[MathExtended.HMOT](../stdlib/include/Sys/MathExtended.HMOT). Review provenance and
license obligations before adding an external implementation. Preserve the
existing managed owner tags and invalid-representation checks.

**Required validation:** independently generated canonical-value vectors for
normal/subnormal boundaries, signed zero, NaNs/infinities, halfway rounding,
U64/I64 limits and direct Float32 conversion; numerical contracts for the full
math surface; round-trip text; arrays/fields/Fptr/generics; imported metadata;
and malformed-value rejection. Extend
[tests/test_host_services.c](../tests/test_host_services.c),
[tests/test_extended_bridge.c](../tests/test_extended_bridge.c), and
[tests/test_sys_extended.py](../tests/test_sys_extended.py). A same-host arithmetic
oracle alone cannot qualify a replacement backend. A new backend needs a measured
profile and versioned compatibility decision; changing the host predicate or
substituting Double does not meet the requirement. Native PBC portability still
requires its own target/version/word-size evidence. This precedes affected
ledger 46/48 qualifications.

## F4 — actual Windows, macOS and ARM acceptance

The target list is authoritative in `NATIVE_TARGETS` in
[tools/release_gate.py](../tools/release_gate.py): Linux x86_64, Windows x86_64 and
ARM64, macOS x86_64 and ARM64, and Linux ARM32/ARM64. The
[retained native-evidence contract](NATIVE-EVIDENCE.md) requires the target's own
execution. Cross compilation, synthetic native-header tests and the Linux
manifest smoke cannot qualify a foreign host.

The immediate environment prerequisites are CMake/CTest, Python, the target's C
toolchain, native liblzma and the exact patched Parrot SDK with matching generated
headers, runtime and compiler/CRT ABI. Even ARM32 needs 64-bit Parrot integer and
floating storage. The historical preflight
[qualification-preflight-06-native-installation.json](../evidence/qualification-preflight-06-native-installation.json)
was blocked before build/product execution because CMake/CTest were unavailable.
The 0.8 dependency packet now provides pinned CMake/CTest tools on Linux x86_64.
The current `native-Linux-x86_64-installation.json` receipt, when complete and
accepted by the validator, establishes the actual CMake installation result;
tool availability alone does not qualify it or any other native host.

Concrete source/environment follow-ups are:

- **Windows:** preserve real `.exe`, `.dll` and import-library paths and matching
  CRTs; execute UTF-16 command-line/UTF-8 argument and Unicode-path cases. Implement
  a real Windows equivalent of the non-regular/blocking-input regression currently
  skipped when `os.mkfifo` is absent in
  [tests/test_driver_hardening.py](../tests/test_driver_hardening.py). The strict
  runner rejects the skip. Retain same-runtime fixture allocation/free through
  [tests/native_codec_fixture.c](../tests/native_codec_fixture.c). The existing
  [PowerShell wrapper](../tools/build_native.ps1) and
  [presets](../CMakePresets.json) cover VS2022 x64; a native ARM64 configuration
  and actual execution still need qualification. An incompatible long-double
  layout remains an independent F3 blocker.
- **macOS:** qualify executable discovery and actual dylib dependencies/install
  names after Unicode relocation. The verifier currently accepts thin Mach-O;
  a universal package needs explicit per-slice inspection and execution evidence,
  not a renamed thin binary. Test x86_64 and ARM64 separately.
- **Linux ARM:** supply native SDKs and actual ARM32/ARM64 execution. Preserve
  width/profile checks and test loader resolution, numeric behavior and runtime
  teardown on each CPU. Synthetic ELF parsing is only validator coverage.

Once the host prerequisites and numeric backend qualify, configure the matching
native preset and run:

```sh
python3 tools/qualify_native.py --build-dir <native-build> --configuration Release
```

The required retained evidence includes the actual native probe, configured
build/CTest results, original and Unicode-relocated installations, actual native
artifact/fixture manifest, freshly generated command images and three libraries,
complete unskipped suites, raw logs and matching source/test/artifact hashes.
Validate with `native_receipt_errors` using the actual expected target and its
default rejection of synthetic fixtures. See
[tests/native_tools.py](../tests/native_tools.py) and
[tests/test_native_evidence.py](../tests/test_native_evidence.py). Native
installation acceptance does not replace detector or reproducible-build gates.

## F5 — leak detection and remaining upstream-runtime scope

The independent [current detector preflight](../evidence/qualification-preflight-06.json)
records both clean and intentional-leak programs failing thread attachment with
`errno 1`, for standalone LSan and ASan/UBSan with leak detection enabled.
`TracerPid` was zero; the detector's generic ptrace hint does not prove a debugger
was attached. These runs establish a host restriction, not a product leak pass.

Move this qualification to an authorized host where the detector's normal thread
suspension is available; do not bypass the host restriction or suppress the
detector. Rerun [tools/qualification_preflight.py](../tools/qualification_preflight.py)
with a new output/work directory. Require the clean control to exit zero and the
deliberate 123-byte leak to be diagnosed with its configured nonzero leak status.
Only then run the full instrumented Parrot/component/command lifetime paths with
leak detection enabled. Retain raw logs and confirm that qualification tools do
not silently apply `detect_leaks=0` on the capable host. Allocation plateaus and
ASan/UBSan/TSan successes remain distinct evidence.

Ledger 44 also retains broader upstream regressions, AF_UNIX environment limits
and upstream skips/TODOs. Reproduce those on a host providing the needed facility,
run the applicable upstream workload against the **current pinned patch chain**,
and separate upstream defects from environment exclusions. Historical five-patch
broad results do not qualify later runtime changes. Fix confirmed product defects
with a narrow pinned patch and before/after regression, then refresh affected
receipts. Sources and exact scope are in
[NATIVE-RUNTIME-QUALIFICATION.md](NATIVE-RUNTIME-QUALIFICATION.md),
[tools/qualify_native_components.py](../tools/qualify_native_components.py), and
[vendor/parrot-runtime-patches.json](../vendor/parrot-runtime-patches.json).

## F6 — broader library work remains a per-API implementation obligation

Ledger 21 distinguishes the implemented core/Sys/SysSTL from the inherited
174-module Phobos inventory. The preserved
[inventory](ORIGINAL-PHOBOS-INVENTORY.json) and
[backlog](ORIGINAL-PHOBOS-BACKLOG.md) are historical records, not proof that similarly
named Sys classes cover upstream APIs. Keep the original inventory immutable and
maintain a separate current API-to-implementation/test mapping.

A concrete first source packet is an explicit typed range contract, followed by
ordered set operations from the deferred `std.algorithm.setops` scope. Specify
ownership, element copy/lifetime, iteration invalidation, empty ranges and
ordering before implementing against the existing generic storage in
[STL.HMOT](../stdlib/include/Sys/STL.HMOT). Use current explicit template
specialization; do not assume missing D delegate, allocator or type-introspection
semantics exist. Give each selected module a marked interpreted source, exported
signature inventory, real library bytecode and independent model tests.

Completion requires observable results for scalar and class-value elements,
mutation/copy/failure cases, linked header-free consumers and existing core
regressions. Keep the core baseline in
[stdlib/api-baseline.json](../stdlib/api-baseline.json) intact and add separate
coverage for new APIs. Review each later module's dependencies before scheduling
it; runtime-dependent modules need a genuine managed design. Existing excluded
external-dependency wrappers do not become completed merely by being outside the
first packet. The whole backlog stays open until individually accounted for.

## F7 — source-level debugging beyond emitted PIR

Ledger 40 currently provides diagnostics and `--emit-pir`, not a qualified
source-level debugger. Start with source-origin preservation across includes,
macros and templates: [src/source.h](../src/source.h) currently carries flattened
text/dependencies, [src/preprocess.c](../src/preprocess.c) tracks physical input
locations while preprocessing, and compiler tokens in
[src/compiler.c](../src/compiler.c) retain line/column values. Define a stable
mapping from original file/span to generated instruction and exported function.

Then add runtime exception frames and a bounded inspection interface before
stepping/breakpoints. Resolve imported-library, template-specialization and task
identity explicitly. Keep generated paths deterministic and preserve library
non-execution during inspection. Any EXZ debug-member or module-ABI extension
needs versioned validation and old/new-version rejection, not an undocumented
extra member.

Required scenarios include nested includes, macro expansion, instantiated and
imported methods, ordinary versus terminal exceptions, task switching, missing
or mismatched source, stepping without changing results, and corrupt debug
metadata. Preserve the allocator-pattern/PIR/EXZ reproducibility regression in
[tests/test_driver_hardening.py](../tests/test_driver_hardening.py) and the two
independent clean builds in [tools/check_clean_build.py](../tools/check_clean_build.py).

## Handoff rule for every scheduled continuation

Start by reading current receipts and the previous packet's failing reproducer.
Choose one bounded source packet whose prerequisites are present, or execute one
newly available native qualification. Save its exact source/test identities,
commands, outputs, remaining gaps and next runnable step. Do not repeatedly
rerun an unchanged unavailable-host check and count those attempts as progress.
Keep the production gate closed for unresolved profile, native-platform, leak or
evidence requirements. Update a gate's recognition logic only after the missing
behavior and its independent evidence exist; never remove a blocker merely to
obtain a ready flag.
