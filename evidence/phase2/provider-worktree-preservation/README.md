# Provider worktree diagnostic preservation

This packet preserves 48 supplemental configure and CTest diagnostic files,
4,310,348 logical bytes, from the 25 generated provider worktree directories
listed in the unchanged `provider-disk-preflight.json`. The files under
`diagnostics/` keep their original project-relative paths, exact bytes, SHA-256
hashes, and permission modes. They are retained as data; configuration scripts
in this packet were not executed.

**Scope:** generated full worktrees and intermediate objects are omitted from
this packet. Locked archives, recipes, the installed private SDK, published
provider proof, raw command receipts and logs, and the original failure packets
remain retained elsewhere in the project. This is evidence preservation and
read-only inventory checking. It provides no new build, test, execution, or
qualification credit and does not change release readiness.

No generated directories were deleted or moved while creating this packet.
Reclamation needs a separate decision after the complete project checkpoint is
saved. The exact 25-directory candidate inventory and measured allocation totals
are retained in both the report and the manifest; this packet is not a cleanup
authorization. Preserve the ordinary paired Parrot SDK and all closed native,
instrumentation, and race evidence outside that narrow allowlist.

## Retained records

`manifest.json` binds every diagnostic copy and the four auxiliary files to its
hash, logical byte count, and mode. `verification.json` records copy readback,
comparison against the still-present originals, and a read-only SDK/input
inventory check. `capture-result.json` records the archival copy operation.
The manifest does not hash itself or the later capture/verification output.

The initial preflight used inline inspection commands. The retained
`preflight_provider_worktrees.py` is a durable equivalent for the scoped
comparisons and worktree-denied SDK inventory check, not a claimed verbatim
transcript of those original commands. `preserve_diagnostics.py` is the actual
copy helper used to create this packet; it refuses an existing manifest and
checks all 48 originals against the pinned preflight report before copying.

For a read-only packet check after extraction:

```sh
python3 -B preflight_provider_worktrees.py
```

To compare originals while they still exist and verify the installed SDK without
opening or traversing either generated worktree prefix:

```sh
python3 -B preflight_provider_worktrees.py --project /absolute/project/path --compare-originals --sdk-read-only
```

After any separately authorized cleanup, omit `--compare-originals`. The
`--sdk-read-only` option does not build or publish anything. Do not substitute
`3rd_party/relocate.py --audit-only`: that command recreates a relocation tree
and overwrites its loader-audit receipt.

Pinned archives and recipes permit fresh rebuilds. They do not guarantee
byte-identical reconstruction of deleted intermediate worktrees. All detailed
original failure logs and the provider's required published proofs remain
outside the proposed reclamation paths.
