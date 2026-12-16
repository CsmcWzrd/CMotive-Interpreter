# Phase-two runtime failure diagnostics

## Implemented change

`tools/diagnose_sorting.py` runs the preserved sorting-oracle method once and
retains its generated CMotive source, EXZ output, exact compiler/VM command
arguments, stdout, stderr, exit status and elapsed time. It preserves the
existing **60-second compilation and 30-second VM limits**. A module-local
subprocess recorder forwards the original calls without changing their
arguments. An immediate unittest result handler writes and flushes an error
traceback before cleanup, and the fixture is always retained. This closes the
diagnostic-observability problem that hid the previous failure's traceback.

The harness refuses to reuse an existing output directory or run additional
commands after its expected compile/VM pair. It compares source and executable
input identities before and after execution. It does not retry a failure or
produce a release-qualification pass.

## Executed checks on 2026-12-15

| Check | Observed outcome | Scope |
| --- | --- | --- |
| Diagnostic harness regression tests | Five passed; no skips | Actual nonzero exit and binary stdout/stderr retention; actual subprocess timeout and partial output; immediate traceback before cleanup and fail-fast behavior; changed-deadline rejection before launch; failed-case fixture retained end to end |
| Current-host TSan controls | Clean control passed; intentional native race detected | One invocation per independent control, inherited flags and 30-second execution limits |
| Fresh isolated instrumented build | All 28 recorded commands passed | Exact pinned Parrot source/eight patches, fully TSan-instrumented Parrot and CMotive objects; existing private provider DSOs remain ordinary |
| Preserved sorting oracle with new instrumented tools | One test passed; zero errors, failures or skips | 11 algorithms, 32 deterministic input cases and 5,962 element comparisons; unchanged compilation and VM limits |
| Current-host LeakSanitizer controls | Both blocked by detector thread-suspension errors | Zero completed leak-control or product leak checks; no retry and no host permission changes |

The instrumented Parrot build took 203.056186 seconds within its existing
900-second build limit. The sorting program compiled in 1.034891 seconds and
ran in 19.029018 seconds. Both child exits were zero, both stderr streams were
empty, and all recorded diagnostic input identities remained unchanged. These
are measurements of this single diagnostic on this host, not performance or
race-freedom guarantees.

The retained fixture is 4,848 bytes of CMotive source and a 28,672-byte EXZ
archive. Its source SHA-256 is
`590bf1087cbd7c098460437fbe90158df77d9ba95bfe1091a1ebce74ad832d65`;
its EXZ SHA-256 is
`e7fa5f55a268a4133fe67c842dc705e1c491d22042e372edc4e6b9e4d9fd6bfd`.
The newly built instrumented runtime SHA-256 is
`a6685080851e0ec8345d285c258a8e423e9f1e3d069f775d46fa359478e03a72`.
The loader check selected that exact private runtime and the compiler's TSan
runtime.

## Original failure remains unresolved

The previous full race run printed an `ERROR` for the sorting test and was
interrupted before unittest printed the deferred traceback. Its original
failed temporary fixture had already been removed. The original partial
receipts and logs remain unchanged and are retained with this phase's evidence.
The original configured TSan worktree was not in the recovered development
checkpoint; this phase therefore built and recorded a new isolated runtime.

The preserved test's bytes match the original interrupted-run snapshot. A
successful run with a new runtime does **not** establish why the older run
failed, clear its historical error or qualify the complete new source tree.
No full race-suite retry was performed as part of this diagnostic packet.

Both new LeakSanitizer controls printed `Could not attach to thread` with
`errno 1` and `Failed suspending threads`. The process reported `TracerPid: 0`.
The detector's generic ptrace hint does not establish that a debugger was
attached. Leak qualification remains blocked, and the measured control count
is zero.

## Evidence and continuation

The separate `CMotive-Phase2-Runtime-Diagnostic-Evidence.zip` retains the full
new configured runtime build tree, SDK, instrumented command snapshot, provider
DSOs and their identities, generated fixture, original failure packet, build
and detector logs, harness regression output and per-member checksums/modes.
The original runtime source archive, patches, licenses and notices are retained
alongside it. Provider DSOs are exact reuse from the preserved development
checkpoint; their corresponding source archives remain in that checkpoint and
the complete phase-two source distribution.

The diagnostic build receipt deliberately differs from the qualification
receipt schema. It cannot be passed unchanged to
`tools/qualify_race.py --reuse-runtime-receipt`: the diagnostic worktree/logs
are outside the qualifier's required `build`/`evidence` anchors and its field
names do not claim whole-suite qualification. Do not rewrite a receipt or
invent missing fields to make it pass that validator. A new canonical
qualification after the phase-two source freeze remains required.

The evidence archive includes instructions for recovering the retained files
and running a separately recorded diagnostic. Any future run receives a new
output directory and fresh outcome; this packet never authorizes replacing a
failed observation with a successful one.
