# Scheduling the large stateful model suite

The aggregate originally ran `stdlib-models` in the same two-worker pool as
native instrumentation work. Its generated ArrayVectorI64 compilation hit the
unchanged 90-second deadline during a run that also overlapped a separate native
CMake qualification. The exact failure remains in
`../iteration-08-model-timeout-interrupted/`.

One isolated compilation of the same input and canonical binaries succeeded in
44.924042 seconds. Its one VM execution passed all 598 checks. The diagnostic
packet is `../iteration-08-model-timeout-diagnostic/`. Contention is plausible;
the failed process lacks the telemetry needed to prove that cause.

The minimal orchestration correction runs the complete model suite after the
worker pool finishes and before the existing sanitizer-command and clean-build
stages. The model compilation and execution deadlines remain 90 seconds each.
All 32 suite names and arguments, outer deadlines, environment filtering, failure
handling and final identity checks remain unchanged. This removes competition
between the large model and native instrumentation within this runner. The
aggregate, separate native CMake qualification and race qualification will also
be run one after another.

`validate_schedule.py` compares the before/after AST inventories and runner,
checks the required release-gate inventory and unchanged model deadlines, and
records the unchanged implementation and binary hashes. Its PASS is a static
orchestration check, with zero product executions. The scheduling file is a test
input, so full qualification must run against the new test fingerprint; the
earlier passing and interrupted receipts do not replace that run.
