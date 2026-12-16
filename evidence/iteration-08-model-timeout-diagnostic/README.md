# Isolated ArrayVectorI64 compiler-timeout diagnosis

This packet preserves one failed aggregate compilation, one isolated diagnostic
compilation of the exact same source, and one execution of the resulting model.
It is not a full model-suite or release-qualification pass. The original failure
receipt remains unchanged and retains its interrupted RUNNING state and recorded
90-second compiler timeout.

## Result

The exact 46,763-byte source compiled successfully after the concurrent aggregate
and native qualification jobs were stopped. The canonical compiler, command
images, linked library, Parrot runtime and private shared-library identities match
the failed run. No source, tests or timeout policy changed.

| Stage | Result | Wall seconds | User CPU seconds | System CPU seconds | Peak RSS, KiB |
| --- | --- | ---: | ---: | ---: | ---: |
| Original aggregate compilation | Timeout, exit 124 | At least the 90-second budget; no process CPU/RSS telemetry retained | Unavailable | Unavailable | Unavailable |
| One isolated compilation | Exit 0, no diagnostic | 44.924042 | 43.759457 | 1.003644 | 111760 |
| One canonical VM execution | Exit 0; all 598 generated model checks reached without failure | 0.219134 | 0.085429 | 0.079086 | 31556 |

Both diagnostic commands produced empty stdout and stderr. The compiled EXZ is
233,472 bytes. Its source and archive hashes are bound in both result files.
The source contains 598 consecutively numbered failure checks; successful normal
completion returns zero. The execution ran the unchanged generated program and
did not replace its independent model expectations.

The isolated compilation used a hard 180-second diagnostic ceiling. It finished
well within the model runner's unchanged 90-second contract. The VM execution
used the existing 90-second bound. There were no retries, extra compiler-phase
runs, direct native-engine bypasses or repeated benchmarks.

## Interpretation and minimal proposal

The isolated process spent 44.763101 CPU seconds in 44.924042 wall seconds. Its
10-second samples show a running single thread, and its maps identify the
canonical private Parrot library. This run was CPU-bound and did not reproduce
a deterministic compiler failure. It does not identify which compiler phase
accounts for that work.

Contention from the earlier overlapping qualification jobs is plausible, but
not proved: the failed process has no retained CPU/RSS or throttling telemetry.
Visible affinity was CPUs 0 through 8. The standard cgroup CPU/memory quota paths
were unavailable; that is not evidence of unlimited resources. The successful
isolated result must not be substituted for the interrupted aggregate receipt.

The minimal next step is to serialize expensive aggregate, native CMake and race
qualification while retaining the existing timeout policy. No compiler or test
change is supported by this diagnostic result.

## Static NonCopyable review

The current `src/compiler.c` uses `visit_class` with the existing shared visited
state array. A completed class returns immediately at state 2; state 1 diagnoses
a cycle, and nesting remains depth-bounded. NonCopyable propagation sets a flag
during that existing base/value-field traversal. `require_class_copy` is a flag
test; `convert` uses class lookup and the effective flag. Class lookup is linear
in declaration count. No newly unbounded propagation recursion was found.
This is static source review, not a profiling result or proof of all compiler
complexity bounds. The exact reviewed compiler-source hash is in assessment.json.

## Retained artifacts

The top-level ArrayVectorI64.CMOT, test_stdlib_models.py, stdlib-models.log and
stdlib-models-report.json are the exact original failure material. `isolated/`
contains the exact input copy, resulting EXZ, both command harnesses, compilation
and execution result JSON, raw stdout/stderr, runner logs, process samples and
assessment. Both actual commands use the public canonical CMotiveBCC/CMotive
entry points and their normal command-image rules.

The harnesses preserve the original absolute project and command paths for
provenance. The compile harness expects the retained failure material in its
parent directory. Their existing-output guards prevent accidentally overwriting
the retained diagnostic results. They are historical command records, not an
instruction to rerun benchmarks during qualification.

Source fingerprint remains
`98a6647dfeb06336483407203172a99eee3038c787c0e49b55a15f1f4921f29a`.
Test fingerprint remains
`eae378863f73398234392d1aea0550bb9091af1e3e45b48a02c3fbb661e54571`.
The source/test identities were recomputed read-only after compilation; the VM
execution also checked the exact source, EXZ and canonical binary hashes.
