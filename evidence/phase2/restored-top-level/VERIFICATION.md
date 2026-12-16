# CMotive interpreter 0.8.0-dev — qualification in progress

Date: 2026-12-13. Module ABI: **7**. Outer EXZ format: **2**.

**Production readiness remains NOT_GA.** This is an active development checkpoint.
The nine-dependency network/backend packet and compiler ownership protection have
passed focused tests. The frozen-source aggregate, instrumented command and race
runs, two complete source rebuilds, native CMake execution, and final distribution
qualification are being refreshed. Historical 0.7 receipts do not qualify the
new source or binaries; consult the generated PRODUCTION-READINESS.json.

## Implemented work

- Class-based HTTP/1.1, HTTP/2 and HTTP/3 clients; SMTP, POP3, explicit IMAP UID/search operations, and Telnet.
- SSHv2, SNMPv1/v2c/v3 authPriv, verified TLS client/listener connections, and QUIC connections/listeners/streams.
- Strict web encodings, ordered forms/headers, HTML escaping, validated cookies, MIME/status helpers.
- OpenSSL cryptography and bounded zlib/gzip compression.
- SQLite connections, prepared statements, typed bindings/columns, transactions, busy/work/row limits and owned cleanup.
- A shared typed resource registry with cross-context unique 64-bit opaque IDs.
- Compiler-enforced NonCopyable ownership, exported through ABI 7 library metadata.
- Nine private dynamically linked dependencies compiled from exact pinned source archives.

The existing source markers, four input suffixes, 4096-byte archive member padding,
XZ/CRC64 compression, executable/library distinction, and native/interpreted
isolation remain regression obligations. Both actual bytecode command images and
all three aggregate standard-library EXZs are rebuilt for ABI 7.

## Focused development results

These are development observations, not a substitute for the pending complete
hash-bound qualification. Raw failures and corrections remain retained.

| Packet | Observed focused result |
|---|---|
| Web native | 26714 registered checks, ordinary and ASan/UBSan |
| Crypto/compression native | 1890 checks per enabled profile; 13 disabled-profile checks |
| SSH/SNMP native | 825 ordinary and 825 ASan/UBSan checks; 5 interpreted programs |
| TLS/QUIC native | 382 ordinary and 382 ASan/UBSan checks; 2 interpreted programs |
| SQLite | 86906 ordinary and 86906 ASan/UBSan checks; 19 disabled checks; 9 interpreted methods |
| NonCopyable compiler policy | 16 focused groups, including header-free imports and real owning STL/client classes |
| Existing Sys regression | 22 methods passed |
| Existing class-value array regression | 52 methods passed |
| Dependency SDK | 9 source builds, feature probe and loader relocation audit passed |
| SQLite dependency configuration | 519 bounded checks passed |
| Runtime relocation | Actual nine-library interpreted probe and missing-private-library rejection passed |
| Backend quickstart | Five complete programs compiled and executed from a relocated runtime with no headers; 26 recorded checks passed |
| Release-evidence verifier | 34 methods passed, including contradictory raw results, exact detector inventories, ambiguous summaries, generated fixture-cache exclusion and the exact permitted TLS leak-check skip |
| Corrected transfer fixture | All 48 methods passed on the single post-fix replay, zero skips; strict HTTP/2 result, control-frame and TLS shutdown assertions |
| Linux loader audit | 39 regression methods passed, retaining private-provider isolation, exact diagnostic pin checks and narrow fixture-cache selection |
| Corrected sanitizer relocation | All 26 tool-image methods passed once using the same instrumented binaries; only the audit helper changed |
| Fixture snapshot selector | 19 bounded checks passed with a real fixture import and explicit bytecode recompile; seven source/data mutation cases remained protected |
| Source-package fixture selection | 17 distribution-tool methods passed once, including identical packages after cache-only changes and changed packages for all seven retained fixture types |

## Corrections found during qualification

The native CMake SDK probe now defines `PARROT_IN_CORE` only inside its probe
translation unit, preserving its version, pointer, integer and floating-width
assertions. A later native-component preflight exposed that the recovered
ordinary SDK and deployed Parrot library came from different retained builds.
The canonical SDK/runtime were rebuilt together from the pinned source and all
eight patches. Their deployed/build-tree library hashes now match. Both command
launchers were rebuilt, and all 12 command/library/example EXZ files remained
byte-identical. The evidence-retention helper now includes that exact configured
ordinary SDK so a future recovery can preserve the measured pair.

An isolated synthetic verifier test also exposed acceptance of a retained
`FAILED` unittest summary when its network/backend JSON row claimed success.
That part of the release gate now requires one complete, matching terminal
success summary and binds the sole permitted skip to the actual strict-LSan method. The execution runner already
recorded subprocess exit codes; this correction strengthens independent
validation of saved results. Prior partial runs remain interrupted diagnostics
and are not substituted for the restarted aggregate.

A later aggregate exposed a local HTTP/2 fixture shutdown race: the peer closed
its TLS socket immediately after sending the response, before draining pending
HTTP/2 control frames. The same diagnostic EXZ and frozen binaries reproduced
curl receive error 56 on the second original-fixture execution; all six bounded
drain comparisons completed the exact response and observed SETTINGS
acknowledgement plus normal GOAWAY. The fixture now drains until orderly client
termination within a fixed time/byte bound and completes TLS shutdown. The test
retains exact protocol, status and body requirements and adds failure diagnostics.
Only the two fixture/test files changed; compiler, adapter and runtime binaries
did not. Failed and interrupted records remain in
`evidence/iteration-08-http2-interrupted/`; the causal comparison and focused
replay are in `evidence/iteration-08-http2-fixture/`. The single complete post-fix
transfer run passed all 48 methods with zero skips. A fresh aggregate and native
qualification must still establish the changed test identity.

The large generated ArrayVectorI64 model subsequently hit its 90-second compile
deadline while aggregate and native qualification overlapped. The exact input
compiled successfully once in isolation in 44.924042 seconds, and its one VM
execution passed all 598 checks. The failed run lacks CPU/resource telemetry,
so contention remains a plausible explanation rather than an established cause.
The aggregate now runs the full stateful model suite after native instrumentation
work has finished. All 32 commands, assertions and original deadlines remain;
the separate aggregate, native CMake and race runs are also serialized. This is
an orchestration correction with a new test fingerprint, and it requires fresh
complete receipts. The original timeout and partial runs remain retained.

The next serialized run completed all 13 model groups and 4,461 assertions
with the original deadlines, then found five relocation-audit errors in the
full sanitizer tool-image suite. The instrumented Parrot library directly
retains the system `libcrypt.so.1` dependency inherited from Perl's link settings.
This GCC driver enables ordinary `--as-needed` linking only when sanitizer flags
are absent; the ordinary Parrot library therefore omits that unused dependency.
No private provider introduced it. The audit now permits the exact optional
OS ABI while continuing to reject other `libcrypt` names and every private
provider resolving outside the installation. All 38 audit regression methods
passed in one focused run, including the existing strict sanitizer path/hash
checks. The failed sanitizer run and original snapshots remain preserved;
this tooling correction requires fresh complete qualification.

The single complete tool-image replay then passed all 26 methods. Its original
snapshot, binaries, images, tests and private SDK remained unchanged. Because
the interrupted runner had not yet saved its detector pin map, the diagnostic
reconstructed that map using the original helper and compiler and checked it
against the preserved loader observations; the receipt labels this explicitly.

A separate synthetic comparison showed that the saved-result gate ignored a
missing or malformed diagnostic runtime pin map even while all other receipt
fields and 460 fixture files remained unchanged. Both sanitizer and race receipt
validators now require the exact supported detector set, canonical regular-file
paths, matching hashes and native ABI. All 33 gate regression methods passed.
That independent inventory validation does not repeat loader observation; actual
loaded-path matching remains enforced by the relocation audit. No original
failed or incomplete run is promoted by either correction.

The subsequent serialized run passed all 29 pooled jobs, all 13 model groups,
and all 22 full-command sanitizer suite subprocesses. Its final sanitizer receipt
still failed: the snapshot had included a generated Python bytecode cache for
the SNMP fixture, and that cache regenerated under the copied path. The fixture
source, all built artifacts and all 51 canonical binary identities remained
unchanged. The aggregate was stopped while the first clean bootstrap was only
validating Parrot inputs; no complete clean-build result is claimed.

Fixture selection now excludes only case-sensitive `.pyc`/`.pyo` files and files
below an exact `__pycache__` parent directory. Actual sources and arbitrary data,
including uppercase `.PYC`, similarly named directories and an ordinary data
file named `__pycache__`, remain protected. The producer, independent gate,
native/race snapshots and source package use the same rule. Permanent gate and
package regressions and a bounded real-import/recompile check preserve those
distinctions. Both original cache byte streams and the unchanged fixture source,
all raw passing suite logs, the final failed receipt and the interrupted build
inventories are retained under `evidence/iteration-08-fixture-cache-selection/`.
The original run remains failed; fresh complete qualification is required.

Provider shared libraries are ordinary builds; host instrumentation is not a claim
that every dependency is sanitizer-instrumented. Strict LeakSanitizer remains
blocked by this environment and has completed zero leak checks.

## Scope and remaining acceptance work

The implemented IMAP subset is not full RFC9051 conformance. Transfers are
synchronous. Broader server/gateway APIs, asynchronous scheduler integration,
XML/Unicode/regex engines, additional database drivers and exhaustive Python/PHP
API parity are not claimed. See docs/PYTHON-PHP-BACKEND-MAP.md and the per-module
API documents for precise limits.

A separate bounded provider investigation demonstrated connection-ID guarding
for a prospective multi-stage rev2 operation in five expected cases. Its sixth
STARTTLS case stopped unexpectedly: curl retained the pre-TLS `LOGINDISABLED`
capability and rejected the post-TLS LOGIN fallback before authentication.
That intentionally minimal peer has no SASL mechanisms and is not a complete
conforming rev2 server; the result does not establish failure for every conforming
server. Neither the proposed strict rev2 operation nor a provider correction is
integrated. The exact proof and failed case remain in
`evidence/iteration-08-imap-provider-proof/` and the follow-up document.

Other native OS/CPU targets, full leak qualification, remaining original-language
execution-profile differences and the wider inherited library work retain their
existing release requirements. The compiler/VM executes trusted compiler-generated
bytecode and is not a hostile-code sandbox.

The 50-item ledger records implementation/qualification workstreams. Repeating an
iteration number cannot satisfy an unexecuted release gate. The expanded scenario
catalog contains 510 unique rows across 27 sections; a scenario row is not a passed
assertion or a native-platform qualification.

## Build and verification entry points

```sh
python3 3rd_party/build.py --fetch  # fetch pinned sources if missing, compile private SDK
make CMOTIVE_NETWORK=1 -j2 stdlib
python3 3rd_party/prepare_test_tools.py  # offline retained Linux/CPython 3.12 peer wheels
make qualify
python3 -B tools/qualify_race.py
python3 -B tools/release_gate.py --require-production
```

The ordinary dependency build is offline when `--fetch` is omitted. Final packages
are created only after current evidence satisfies the development packaging gate;
a NOT_GA package does not claim production promotion.
