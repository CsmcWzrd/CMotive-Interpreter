# ABI 7 guide and scenario-catalog consistency review

This is focused documentation evidence. It does not execute the compiler, VM,
native contracts or product test suites and does not qualify a release.

## Authorized changes

Four live guides now identify interpreter 0.8.0-dev / module ABI 7:

- `docs/STANDARD-LIBRARY-SCOPE.md`
- `docs/SUPPORTED-LANGUAGE.md`
- `docs/FORMATTED-OUTPUT.md`
- `docs/SYS-STDLIB.md`

The corrections explain that older interpreter module ABIs must be rebuilt
together and cannot be mixed with ABI 7. EXZ container format 2, XZ compression
and member-padding rules remain unchanged. Copying descriptions distinguish
ordinary copyable values from ABI 7 NonCopyable resource owners and link the
ownership contract, including permitted fresh exact-class transfers.

The Sys module inventory also adds concise rows for the actual Network, SSH,
SNMP, TLS, QUIC, Web, Backend and Database namespaces, with current class names,
links to their detailed guides and explicit IMAP/SQLite scope limits. The host
registry description identifies its included extension descriptor files.

A separately authorized correction to `docs/SSH-SNMP.md` replaces the obsolete
convention-only owner-copy warning with the actual ABI 7 NonCopyable rule,
while retaining raw-capability validation and snapshot/buffer semantics.
Ownership passages in the Network, TLS/QUIC, Web, Backend, Database, quickstart
and Python/PHP mapping guides were reviewed; no additional contradiction needing
an edit was found in those passages.

The ABI 6 formatting origin, the actual 0.7 candidate output-order failure and
its historical regression remain explicit. Adjacent verification descriptions
still defer execution results to the build-bound reports; no historical pass
counts have been relabeled as new 0.8 execution. The core's 43-header, 36-class,
227-method figures describe the supplied API baseline, not a new test total.
Historical iteration-07 and 0.7 verification documents were left unchanged.

`before/` and `after/` retain the exact five document versions.
`docs-only.patch` is their complete unified diff. `before.json` and `result.json`
record the unchanged source/test fingerprints and hashes of protected build,
gate and catalog files. Every fenced example block in the five guides is
byte-for-byte unchanged; this packet does not re-execute those examples.

## Scenario catalog

The existing `evidence/iteration-08-scenario-catalog-validation.json` still
matches both catalog files after the HTTP/2 fixture repair. That receipt was
not rewritten. The new read-only check is retained separately as
`evidence/iteration-08-scenario-catalog-current-check.py`, with raw JSON output
in the matching `.log` file. It confirms 510 unique scenarios in 27 sections,
exact Markdown/CSV row equivalence, unchanged status counts and all 113 actual
declared test-method references across the seven network/backend/ownership
suites. Those method declarations are inspected with Python's AST; they are
not run by this validation.

The existing catalog generator rewrites the catalog, so it was not executed
during frozen qualification. The read-only check applies its existing ordered
AST method-mapping contract and verifies that its input bytes remain unchanged.
The HTTP/2 repair changed the assertions and fixture lifecycle, not the test
method names or scenario rows.

## Commands and scope

From the project root:

```sh
python3 -B evidence/iteration-08-scenario-catalog-current-check.py > evidence/iteration-08-scenario-catalog-current-check.log 2>&1
python3 -B evidence/iteration-08-docs-consistency/validate_docs.py > evidence/iteration-08-docs-consistency/validation.log 2>&1
```

`validation.log` is the raw output of the second command. The validation checks
document edition/ABI rules, inventory class names against the actual headers,
preserved example blocks and historical qualifiers, then retains the exact diff
and protected identities. No runtime, source, test,
gate or build recipe was edited in this packet. Canonical qualification remains
the responsibility of the aggregate and native receipts for the frozen build.
