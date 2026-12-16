# Iteration 08: retained unittest-result consistency

This packet records a bounded release-gate review, its minimal fix and focused
regression evidence. It does not rerun or promote compiler/VM qualification.

## Finding and correction

The previous network/backend receipt validator compared a retained log's
`Ran N` count and skip count with JSON metadata, but did not require its final
unittest success result. In an isolated synthetic receipt, a matching-hash log
ending in `FAILED (failures=1)` was accepted when its JSON row still reported
PASS and exit 0.

That counterexample concerns inconsistent receipt validation. It is not
evidence that the actual qualification runner misreported a failing process:
the runner records the real subprocess exit code. The aggregate run was
stopped while the independent gate was corrected; its interrupted logs remain
diagnostics and cannot count as successful completed suites.

The shared validator now requires one complete nonzero count summary and one
exact terminal success summary, rejects failure/error diagnostics and ambiguous
or unfinished output, and checks all seven suite rows plus the SSH/SNMP native
sanitizer row. The single allowed TLS skip must name
`__main__.TLSQUIC.test_native_strict_leak_sanitizer` and its exact documented
reason. An interpreted TLS/QUIC skip cannot substitute for it.

## Evidence inventory

| File | Meaning |
| --- | --- |
| `counterexample-before-fix.json` | Historical result observed in the original isolated tool execution, retained from that transcript after the fix. It is explicitly labeled historical. |
| `counterexample-after-fix.json` | The same contradictory metadata/log combination is now rejected by the corrected validator in a temporary mocked ROOT. |
| `minimal.patch` | The exact two-file change for this finding, excluding unrelated earlier work. |
| `changed-file-identities.json` | SHA-256 identities of the minimal patch's before/after file contents. |
| `minimal-diff-check.json` | Successful read-only reverse-application check against the current files; no source file was changed by the check. |
| `focused-tests.log` | Exact merged stdout/stderr from the retained 29-method regression run. |
| `focused-result.json` | Command, real exit, raw-log hash, method count and terminal-result assessment for that run. |
| `real-log-assessment.json` | Read-only assessment of eight existing raw logs: six complete results accepted, two interrupted results rejected. |
| `real-logs/` | Exact copies of the eight assessed logs, including interrupted Web and Backend logs, so the assessment survives a later qualification restart. |
| `fingerprints.json` | Current implementation/test fingerprints and changed-file hashes, unchanged during focused retention. |
| `retain_verification.py` | Harness that retains the focused run, corrected counterexample, log assessment, minimal-diff check and fingerprints. |

The first focused run passed 29 methods in 4.655 seconds and was visible in the
tool transcript. Because that initial raw output was not already retained as a
file, only the same focused regression suite was repeated for this packet.
`focused-result.json` and `focused-tests.log` contain the exact timing and
output of the retained repetition. No broader qualification suite was run.

## Reproduce this focused packet

From the same prepared source snapshot:

```sh
python3 -B evidence/iteration-08-result-consistency/retain_verification.py
```

This command uses temporary synthetic receipt files, reads the current
network/backend logs, and overwrites this packet's focused evidence. It does
not alter canonical source, tests or qualification receipts. If a later
qualification changes those raw logs, a new assessment will naturally differ
from this retained snapshot.

The historical pre-fix JSON is never generated or overwritten by that harness.
Its corrected replay is stored separately to avoid presenting an old accepted
counterexample as current behavior.
