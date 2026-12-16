# Evidence index

`PRODUCTION-READINESS.json` is the machine-readable promotion decision.
`evidence_fresh` means that the required executed receipts still match the
implementation, tests, command binaries, command images, runtime and three
standard libraries. `production_ready` is a separate decision: a passing Linux
profile does not establish the other required native platforms or remove a
documented compatibility or runtime-qualification gap.

## Current qualification records

| Record in `evidence/` | What it establishes |
| --- | --- |
| `native-Linux-x86_64.json` | Aggregate Linux suite, unchanged source/test/binary identities, per-suite exit codes and log hashes |
| `network-qualification.json` | Seven complete network/backend/ownership suites, typed resource/Web/Backend native contracts, SSH/SNMP sanitizer contracts, exact private SDK and independent peer-tool identities; the strict leak-check skip remains explicit |
| `native-components.json` | Ordinary and fully ASan/UBSan-instrumented native components, actual instrumented Parrot identity, independent LSan availability probes |
| `sanitized-commands.json` | Isolated instrumented compiler/VM commands, real command images, fresh aggregate libraries and end-to-end language/Sys tests |
| `race-qualification.json` | Independent TSan probes, actual instrumented native services and VM components, fresh command/library images and managed-task/Sys suites |
| `clean-build-reproducibility.json` | Two source-only offline builds of Parrot and all nine dependencies, retained source-build receipts, own-runtime/private-provider loader resolution and byte comparison of every command/library/example EXZ against the canonical build |
| `tool-bytecode-images.json` | Command-image behavior, real output artifacts, direct invocation, isolation, nested exit propagation and missing/corrupt image rejection |
| `integration-report.json` | End-to-end compile/link/run and 1,024 independent integer expectations |
| `stdlib-replay-report.json` | Original core operation vectors through actual compiled bytecode, fixture identity and exercised method set |
| `stdlib-models-report.json` | Independent stateful container/algorithm models and the remaining core method set |
| `numeric-edges.json` | Independent numeric values and required runtime traps |
| `original-language-replay.json` | Unchanged original positive QA bodies and negative cases, with only mandatory source envelopes added |
| `original-conformance.json` | Original source acceptance inventory and separate executable semantic probes; check-only acceptance is not execution proof |
| `original-examples-inventory.json` | All 165 original example bodies checked without source repair; rejected cases are classified and no example execution is claimed |
| `original-preprocessor-replay.json` | Original preprocessor QA executed with current interpreted Sys services |
| `distribution-check.json` | Final extracted runtime ZIP, complete manifest, Unicode/spaced relocation, independent EXZ verification, empty-PATH compilation and execution |
| `native-<target>-installation.json` | When present and valid: schema 2 retained native CMake build, SDK, actual artifact/host/numeric identities, CTest, installed/relocated execution and full semantic suites; absent hosts remain unqualified |
| `iteration-06-native-binding-smoke.json` | Actual Linux native-artifact manifest, codec/preprocessor fixture loading and relocation smoke; not CMake or another host's qualification |
| `qualification-preflight-06.json` | Independent current detector/tool availability probe, including denied LSan thread attachment |
| `iteration-06-scenario-catalog-validation.json` | Scenario ID uniqueness, CSV/Markdown equivalence and test-path references; no product execution claim |
| `iteration-08-scenario-catalog-validation.json` | Current 510-row Markdown/CSV equivalence, unique IDs, 27 sections and 113 actual network/backend/ownership test-method references; a catalog check rather than a passed-test count |
| `iteration-08-backend-quickstart/` | Focused execution records for the complete backend documentation examples; separate from canonical compiler/runtime qualification |
| `iteration-08-retention-review/` | Tooling-only controls for confined file-alias materialization, mutation/escape rejection and optional native-installation evidence retention |
| `iteration-08-result-consistency/` | Isolated historical counterexample, minimal verifier correction, 29 focused regression methods and checks of complete versus interrupted raw logs |
| `iteration-08-interrupted-qualification/` | Historical partial runs and correction records; explicitly excluded from final qualification claims |
| `iteration-08-http2-interrupted/` | Original HTTP/2 transfer failure and the stopped aggregate/native runs, with verbatim raw logs and manifest; partial results do not qualify the corrected test identity |
| `iteration-08-http2-fixture/` | Same-binary loopback comparison of premature server close and bounded HTTP/2/TLS shutdown, exact client diagnostics, fixture correction and complete transfer-suite replay |
| `iteration-08-docs-consistency/` | Five current-guide ABI/ownership corrections, eight actual Sys module/class inventories, unchanged example blocks and current catalog references; documentation checks only |
| `iteration-08-model-timeout-interrupted/` | Exact generated container input, recorded 90-second compiler timeout, and interrupted aggregate/native receipts; no complete qualification claim |
| `iteration-08-model-timeout-diagnostic/` | One isolated compile and one successful 598-check execution of the exact input, with wall/CPU/memory measurements and explicit causal uncertainty |
| `iteration-08-model-scheduling/` | Minimal scheduling correction and static proof that all 32 commands, model deadlines and runner behavior remain unchanged; no product executions in this check |
| `iteration-08-sanitized-relocation-interrupted/` | Original five sanitizer relocation-audit errors, interrupted aggregate and snapshot inventories; 30 preceding jobs passed but the full qualification was incomplete |
| `iteration-08-libcrypt-audit/` | Exact instrumented-Parrot dependency chain, GCC link-setting explanation, narrowly declared optional OS ABI, original failure and 38 passing audit regressions |
| `iteration-08-sanitized-relocation-replay/` | One complete 26-method tool-image replay with unchanged instrumented binaries, images, tests and SDK; only the audit helper changed, and reconstructed detector pins are explicitly identified |
| `iteration-08-sanitizer-pin-gate/` | Synthetic before/fixed receipt comparison and 33 gate regressions requiring an exact valid ASan/UBSan or TSan runtime inventory; this inventory check is distinct from actual loader observation |
| `iteration-08-fixture-cache-selection/` | Interrupted run with 22 passing sanitizer subprocesses but failed final snapshot identity; both generated cache byte streams, unchanged fixture source, narrow producer/gate/native/race/package corrections and focused regressions; no promotion of the failed run |
| `iteration-08-imap-provider-proof/` | Separate bounded public-provider API investigation: five expected connection/revision cases and one retained unexpected STARTTLS LOGIN-fallback failure on a minimal peer; no integrated strict rev2 API or provider patch |
| `canonical-08-parrot-rebuild.json` | Reconstruction of the exact paired ordinary SDK/runtime and unchanged bytes for all 12 generated EXZ files; separate from full qualification |
| `input-archive-audit.json` | Supplied archives, exact input hashes and baseline selection |

The aggregate receipt also binds the language-completion, formal-main arguments,
driver, preprocessor, Sys, STL, extended-precision, patch-chain, distribution-tool,
class-value arrays, legacy syntax, independent array models, typed formatted output,
managed formatting-library consumers and native-receipt
validation logs. The scenario-to-runner map is
`docs/TEST-SCENARIOS.md`. Numbers of scenarios, test methods, fixture cases, TAP
plans and individual assertions are distinct measures and must not be added
together as though they were one count.

## Evidence rules

Every final required suite must actually run. An accepted source, a successful
image launcher exit or an unexecuted target configuration cannot stand in for
an observed application result. Interrupted qualification writes `RUNNING` or
`FAIL`; an older `PASS` is not retained as the current result.

The release gate verifies nested ordinary/sanitized component records, required
commands, logs, retained instrumented runtime and SDK identities, retained
snapshot source/artifact bytes, two distinct fresh builds, loader ownership and
all archive comparisons. The regression suite `test_release_evidence.py` tests
these evidence rules using temporary synthetic receipts; those synthetic files
are not implementation qualification results.

The 0.8 network/backend receipt binds the complete private SDK and independent
Python peer-tool trees, the full declared test selection, raw method counts,
registered native assertion markers and exact sanitizer commands. The full
ASan/UBSan and TSan command snapshots retain those SDK, peer and locked-source
inputs. Provider shared libraries are ordinary source builds; instrumenting
CMotive's host adapters does not imply that every external provider was built
with the same sanitizer. The independent peers are test dependencies, not
embedded Python modules or runtime requirements for a CMotive application.

The portable native validator separately checks actual ELF/PE/Mach-O identities,
compiled host/numeric probes, native CMake configuration, required non-skipped
CTest and semantic results, distinct raw logs and complete retained installations.
`test_native_evidence.py` supplies explicitly synthetic regression fixtures for
that verifier. The production gate never enables synthetic receipt acceptance.
See `docs/NATIVE-EVIDENCE.md` for the exact scope and invocation.

Package construction requires fresh passing evidence for the implemented Linux
profile. A package may truthfully remain `NOT_GA`. Packaging is deterministic
and atomic and cannot change the promotion decision. Final distribution checks
are performed after packaging and report the actual ZIP hash separately.

Retained development receipts contain the original build paths and hashes.
The source package carries their logs and the reconstruction inputs, rather
than every temporary instrumented SDK and native executable. On another host,
run the qualification commands again to create local builds and fresh receipts;
copied historical receipts cannot qualify newly built binaries.

The separate qualification-evidence ZIP retains the current measured SDK/build
closure, canonical artifacts, source/test snapshots and raw logs. Its generated
manifest hashes every retained member, and its included retention script validates
the unmodified release gate before publishing the archive. The original absolute
SDK anchors remain in the receipts. Restore at the recorded original root for
revalidation of those unchanged builds, or rerun qualification after moving them;
arbitrary-directory evidence replay is not claimed. This archive supplements the
source/runtime packages and does not convert the remaining NOT_GA requirements
into passes.

## Focused runtime records and limits

`parrot-upstream-five-patch-sanitizer.json/.log` records the broad fully
instrumented upstream run before the alarm synchronization patch. The AF_UNIX environment failure, upstream skips and
TODOs are retained rather than counted as successful assertions. The focused
callback, lifecycle, offset, integer-opcode, RNG and extended-value tests are
rerun by the permanent component runner against the final patch chain. The
direct alarm regression additionally reproduces the old counter race and checks
the synchronized runtime through repeated public VM lifetimes and real events.

`parrot-task-proof.json` preserves an upstream Task.wait defect. CMotive's
managed scheduler uses a different, explicitly tested local-task path. This is
an execution-profile boundary, not a claim that every upstream scheduler path
has been repaired.

LeakSanitizer and ThreadSanitizer availability and execution are separate.
Blocked LSan probes claim zero completed leak checks. A working race-detector
probe establishes detector availability; only a separate actual instrumented
component/VM run can establish its executed race-check scope. Neither type of
sanitizer result proves behavior for every possible program or OS schedule.

## Historical diagnostics

The source archive retains development diagnostics. Names containing `before`,
`candidate`, `initial`, `temporary`, `freeze-smoke` or `test-compiler` identify
intermediate work. The older `runtime-qualification.json`,
`component-boundaries.json`, `compiler-fuzz.json`, `clean-source-rebuild.json`
and 0.4-era standalone component logs predate the current ABI 7 command images.
The final 0.7 receipts qualified ABI 6; 0.6 receipts qualified ABI 5; 0.5 receipts qualified ABI 4 with the same complete eight-patch chain;
they do not qualify the updated compiler or tests. Their historical findings do not qualify
the current binaries. Current counts and conclusions come from the records
listed above and the final `VERIFICATION.md`.

The explicitly named `race-qualification-six-patch-timeout.json` and
`sanitized-commands-six-patch-empty-string.json` retain the allocation-test
timeout and the real empty-string UBSan finding. Their original diagnostic
logs remain available under the corresponding run directory or `six-patch-`
prefix. Neither failed run is converted into a passing result. Final outcomes
come from newly executed qualification against the final patch chain.

`seven-patch-before-repro-fix-clean-build-reproducibility.json` preserves the
successful example executions but failed byte comparisons that exposed an
uninitialized final debug-array word in Parrot. The eighth patch zeroes newly
grown debug storage. Fresh matching component, full-command, race and clean-build
receipts are required for that final runtime; the retained failed build is
diagnostic evidence only.

Some reports intentionally have narrower scope: native baseline capture is not
an interpreter test; check-only acceptance is not execution; supplied QA replay
is not proof of exhaustive language parity; and a Linux run is not evidence of
Windows, macOS, ARM or cross-endian execution.

The `iteration-06-array-candidate/` logs are retained ABI 4 isolated-worktree
checks, not the canonical ABI 5 qualification. `iteration-06-review/` explicitly
distinguishes reconstructed recorded probe sources/output transcriptions from
retained original raw logs. The interrupted first integrated run is preserved in
`iteration-06-first-qualification/`: a test helper incorrectly required output
absence after a successful compilation; the compiler correctly preserved the old
archive. Fresh canonical results follow the corrected preservation assertion.


## 0.7 formatting implementation and review

The focused `iteration-07-formatted-output.log` and
`iteration-07-format-library.log` contain 44 and 26 passing execution groups.
`iteration-07-format-gateway.log` records 40 real-PBC boundary scenarios and 441
checks. The canonical component, sanitizer and TSan receipts separately repeat
that gateway against their required runtimes. The two new Python suites are
required by the Linux, full-command sanitizer, TSan and native-platform schemas.

`iteration-07-review/manifest.json` retains eight source-level review probes,
exact marked input, raw compiler/runtime output, statuses, commands and unchanged
before/after product identities. It is focused review evidence, not the aggregate
qualification receipt. The `first` and `before` formatting logs preserve a real
host/VM stdout-ordering failure and an unsigned-literal fixture correction. The
shared host flush policy fixes the ordering issue; fresh required suite results
must establish the final behavior. No failed run is relabelled as a pass.
