# Iteration 06: independent compiler and lifetime review

## Scope and result

Four concrete defects found during independent review were closed in focused
candidate-worktree executions: terminal cleanup propagation, unsigned offsets,
uncaught-main cleanup, and recovery after a canceled `Return`. This report records
those observations; it does not declare the canonical build production ready.

The review covered the class-value-array compiler changes and their focused test
implementation. Source inspection checked initialized-element counts, cloning and
assignment, identity, Const and layout-cycle traversal, owner/offset references,
Delete base identity, globals and task-local cleanup. Private programs were run
only to resolve specific concerns. No broad suite was independently rerun here.

The final candidate was `fdbfa7d1eb5c5589a6b60c4fedd16ec8a99ad6d8` in
`worktrees/class_arrays`, with compiler source SHA-256
`4e237dd7caba48c87d4718418144b27cb2b346278276c4282c4d292341a5a418`.
The canonical final-fix cherry-pick is
`82c4a98ba68712ee0dbfe11bed9dff95d47943ca`. Candidate commands reported ABI 4;
canonical integration uses ABI 5. The candidate observations below do not qualify
that separately rebuilt command/image/library set. Canonical qualification was
separate work at this handoff.

## Findings and observed closure

| Finding | Observed defect | Focused closure |
|---|---|---|
| Terminal propagation | A worker's second destructor failure produced terminal exit 70, but broad task handlers deferred it until Join. Main printed a continuation marker first. Later, broader lifetime handlers also ran an earlier destructor after terminal failure and could print the terminal diagnostic twice. | Worker-local and task-local array probes stopped after `2\n1\n`, with exit 70 and exactly one diagnostic. Local, global, main-TLS and outer-function probes likewise omitted all continuation markers. The final candidate retained this behavior after Return recovery was added. |
| High-U64 offsets | `(U64)-1` was passed to signed VM indexing as negative one. Class and primitive interior pointers read the previous element and printed `42`. | Reads, stores, address-taking, addition, subtraction and compound addition rejected the oversized unsigned offset before access, with exit 1 and the explicit managed-allocation diagnostic. Signed negative offsets and small unsigned offsets remained valid. |
| Uncaught-main cleanup | An ordinary exception escaping main skipped global and main-task-local owners. Both probes exited 1 without their destructors running. | Globals and main TLS each destroyed both elements. A combined local/TLS/global probe produced `6\n5\n4\n3\n2\n1\n`. A pending task error did not replace the original identifiable main error. Cleanup failure remained terminal. |
| Canceled-Return recovery | New shutdown closure remained set when a destructor exception canceled Return and a user Catch recovered. Starting a new task then failed as though teardown were still active. | The final candidate recovered the typed exception, retained live global/TLS values, started and joined a new task, and later destroyed those owners once: exit 0, `recovered\nwork ran\n11\n7\n`. A control still blocked task creation during actual successful-exit cleanup. |

The unsigned-offset and uncaught-main defects also affected behavior predating
class arrays; the primitive control and ordinary main handler made that scope
clear. The canceled-Return issue was introduced during the shutdown correction
and was fixed before the final candidate handoff.

## Implementation review

Task handlers first excluded Parrot `CONTROL_EXIT` (type 65543) in `2bb3e74`.
The final shutdown change extended ordinary-only exception filtering to generated
user and lifetime handlers, including recursive unwind and clone/constructor
cleanup. This prevents terminal control from being converted into a catchable
source exception or triggering additional owner cleanup after fail-stop.

The offset change in `b79f603` validates unsigned 64-bit indices and deltas before
lowering them into the VM's signed offset domain, including before subtraction
negates a delta. This review demonstrated the semantic bounds error; it did not
demonstrate access outside an allocation.

The final main-shutdown implementation closes new task starts, unwinds locals,
drains outstanding tasks while preserving the original main exception, and
finishes main TLS then global owners through guarded phases. Normal Return saves
the previous closure state around local cleanup. An ordinary cleanup error
restores that state before rethrowing, allowing an enclosing source Catch to
recover; terminal control bypasses rollback. If the error escapes main, main's
ordinary-error path closes shutdown again.

Inspection found no additional concrete defect in completed-element registration,
independent value cloning, assignment retaining destination identity, Const/layout
traversal, or tagged ownership after the reported fixes. That is a bounded review
finding, not exhaustive proof of those mechanisms.

## Evidence and limitations

[The evidence bundle](../evidence/iteration-06-review/README.md) contains the saved
source cases, [structured observations](../evidence/iteration-06-review/observations.json),
[a readable output transcription](../evidence/iteration-06-review/observed-output.txt),
and [final candidate hashes](../evidence/iteration-06-review/candidate-identity.json).
The private temporary directories had already been removed. Sources were
reconstructed from recorded tool-call inputs and outputs transcribed from captured
results; these are explicitly not retained original raw logs. No new execution
was performed merely to write this report.

Earlier intermediate snapshots lack contemporaneous binary hashes. Only the final
recovery, actual-cleanup guard and terminal-control observations are bound to the
complete final candidate identity. Before/after programs are preserved separately
where formatting or probe checks differ. These programs did not link supplied
stdlib archives, so they do not establish library ABI compatibility or distribution
qualification. Canonical receipts remain authoritative for the integrated build,
sanitizers, platform scope, reproducibility and release readiness.
