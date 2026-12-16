# Development checkpoint packager review

This is a bounded, independent review of `recovery/package_phase2.py`. It is
outside the product release tooling. These checks grant no production,
provider, interpreter, Apache, sanitizer, or release qualification credit.
No CMotive executable or provider was executed by the synthetic controls.
The reviewer did not edit the root-owned packager.

## Outcome

The reviewed final revision is SHA-256
`d3782b083ed474a37b5da422fc20e5e6e8a5e9f969904ec9d78829b4ef93a369`.
Its hash was unchanged before and after both final control runs. The completed
controls are retained in `checks-3/`, including a frozen copy of that revision,
the exact harness, synthetic inputs, generated archives, raw controller streams,
argv, durations, and per-case results.

The full synthetic run returned zero in 0.229377 seconds. Nine positive/rejection
controls passed; the two formerly observed omission cases were rejected. The
documentation-only runtime fixture is deliberately allowed as an explicitly
partial snapshot without `--require-complete`: its manifest reports
`complete_for_profile: false`, 22 missing payload requirements, and
`qualification_implied: false`. With `--require-complete`, the same fixture
returned one in 0.079992 seconds and did not create an output archive. Both
controller deadlines were 30 seconds.

| Check | Evidence/result |
| --- | --- |
| UTF-8 member names, executable/ordinary file modes, relative file/directory symlinks | ZIP and TAR.GZ accepted and verified |
| Repeated archives from the same input root and bytes | ZIP and TAR.GZ byte-identical |
| Symlink target omitted by profile | Both formats rejected; no output |
| Selected symlink routed through an omitted intermediate alias | Both formats rejected; no output |
| Reserved manifest permissions changed to 0600 | Both format verifiers rejected the changed mode |
| Link traverses an omitted directory before `..` | Rejected before publication |
| Selected directory scan raises `PermissionError` | Error propagated; no partial publication |
| Source file changes after it was read | Rejected; existing output sentinel preserved; staging file removed |
| Documentation-only runtime, default mode | Partial snapshot with explicit missing-payload inventory |
| Same incomplete runtime with `--require-complete` | Rejected; no output |

## Findings and corrections

The original reviewed revision
`8ebe8468645a0898f68b2bde361279589794d66705a6e89bf9d249fe29eee85d`
did not require a selected symlink's intermediate archive target to be retained
and did not validate the reserved manifest member's archive type/mode. Root
corrected both issues. The first corrected revision,
`6bd72a8b68a8011c899051fb414f18631b3655dfb3ebf657b6d1c85104ef1eca`,
passed those focused controls in `checks-1/`. That run also recorded two
additional concrete gaps: lexically collapsing `..` could erase a directory
that is still required when traversing the restored link, and a directory scan
error could be silently omitted by `os.walk`. The final revision validates
traversed directories before collapse, prunes excluded trees explicitly, and
raises selected-directory scan errors. Root also added the explicit
payload-completeness inventory and final-publication flag.

The unchanged harness initially stopped in `checks-2/` on diagnostic wording:
the packager correctly rejected the fixture with “unretained” while the
harness expected “not retained.” The original harness, actual rejection
record, and a clearly labeled transcription of that controller failure are
preserved. Only that accepted wording was broadened before `checks-3/`;
rejection, no-output, byte, and preservation assertions were unchanged.

## Payload and publication review

The selection rules include the ordinary runtime commands, Parrot runtime,
compiled standard library, installed providers, ICU data library, Apache
module and SDK for runtime snapshots. Corresponding source archives, build
recipes, project sources where appropriate, provider/Apache source licenses,
third-party notices, and vendor patch inputs are selected in their stated
profiles. Presence is distinct from a validated executable product. The
required-payload list is an explicit presence checklist, not a substitute for
complete build provenance, smoke tests, qualification gates, or release approval.

The checkpoint excludes configured provider worktrees and instrumented build
trees and states that separate evidence archives are needed. It retains the
ordinary paired Parrot SDK. Source/runtime profiles do not retain every raw
`3rd_party/provenance` or `3rd_party/logs` file; those belong in the checkpoint
and separate evidence as needed. Installed SDK proof files are separately
retained by runtime selection. No unsupported offline-rebuild failure is
inferred from the raw-log exclusion.

The packager records per-member bytes, SHA-256, type and mode; verifies archive
members before replacement; checks input identities again after staging; and
preserves an existing output if staging fails. Determinism here means the same
root path and input bytes: the manifest intentionally records the absolute
original project root, so relocated inputs are not claimed to produce identical
archives. The controls do not establish crash durability or resistance to an
actively malicious concurrent filesystem writer.

The already-saved `CMotive-Phase2-Source-Progress-Checkpoint.zip` was separately
inspected: 512 members, 511 manifest file rows, zero symlink members/rows, and a
regular reserved manifest with Unix mode 0100644. Its recorded archive SHA-256
is `856f61ddfa0b776819ebb587b4ac84e435fcff291400f5537d96e707de6f3f9b`.
The two first-review gaps do not affect those observed entries. Parent retains
the publication/validation record; this review does not promote that snapshot
to a release.

## Records

- `checks-1/review-results.json`: preserved findings against the first correction.
- `checks-2/controller-failure.transcribed.json`: preserved wording-only stop.
- `checks-3/review-results.json`: complete final synthetic controls.
- `checks-3/controller.json`: exact argv, deadline, elapsed time and before/after identity.
- `checks-3/require-complete.json`: explicit final-publication refusal control.
- `checks-3/package_phase2.reviewed.py`: exact packager bytes used.
- `checks-3/review_checks.used.py`: exact corrected-wording harness used.

No remaining concrete failure was observed in this bounded review. Broader
product qualification remains the parent's separate task.
