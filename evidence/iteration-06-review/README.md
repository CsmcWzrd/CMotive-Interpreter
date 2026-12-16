# Iteration 06 independent review evidence

This bundle preserves focused independent review observations from the isolated
`worktrees/class_arrays` candidate. It is **not a canonical release qualification
receipt** and makes no production-readiness decision.

## Provenance

The original private probes used temporary directories that were automatically
removed after execution. The `.CMOT` files here were reconstructed from the exact
source-body literals recorded in tool calls, using their recorded mandatory-marker
wrapper. Execution status, stdout and stderr were transcribed from captured tool
results. They are not retained original raw log files. Compiler stdout was not
printed by those harnesses and is deliberately recorded as unknown. No original
run timestamps or missing early binary hashes have been invented.

`observations.json` is the structured record; `observed-output.txt` is its readable
transcription. Source hashes identify the reconstructed files saved in this bundle.
Some before/after programs differ in whitespace or additional checks; the record
does not claim every comparison used byte-identical input.

`candidate-identity.json` identifies the final candidate after the last recovery
and terminal-control probes. Earlier task, offset and shutdown probes identify the
known implementation stage but lack full contemporaneous binary hashes. Those
records must not be represented as reruns against the final artifact set.

## Execution scope

Every recorded program was compiled and executed by the candidate's actual
`bin/CMotiveBCC` and `bin/CMotive` commands. The commands reported module ABI 4;
the canonical integration uses ABI 5 and has its own rebuild and qualification.
No supplied standard-library archive was linked into these private probes.
Writing this bundle did not execute the probes again.

The final candidate commit is `fdbfa7d1eb5c5589a6b60c4fedd16ec8a99ad6d8`.
Its final fix was cherry-picked into the canonical tree as
`82c4a98ba68712ee0dbfe11bed9dff95d47943ca`. Canonical qualification was still
separate work at this review handoff; consult the resulting canonical receipts
for release conclusions. The focused review does not establish full source
parity, native operating-system coverage or the absence of further defects.

The report is [ITERATION-06-REVIEW.md](../../docs/ITERATION-06-REVIEW.md).
