# Staged clean-build version correction

This directory is external to the active project. No canonical source, SDK, evidence, or build recipe was edited. Apply only after the active native qualification boundary.

The old runner checked whether `0.8.0` appeared anywhere in each rebuilt command's version output. Current source declares `0.9.0-dev`, so the old check would reject a successful first clean bootstrap.

The staged runner reads one literal version from the already captured `src/version.h` bytes. It rejects missing, duplicate, malformed, continued, or undefined version definitions; comments are ignored while quoted strings are preserved. The expected value is recorded as `expected_command_version` alongside the snapshot hashes. Each observed command output must be one complete line with its exact `CMotive` or `CMotiveBCC` name, the exact captured version, a structured Parrot/PBC identification, EXZ format 2, and a positive module ABI. Extra version suffixes, command prefixes, additional output, and duplicate lines fail.

## Files

- `check_clean_build.before.py`: preserved canonical input.
- `original.json`: original file and version-header hashes.
- `check_clean_build.py`: full updated runner to apply later.
- `clean-version.patch`: minimal unified diff against the preserved original.
- `controls.py`: bounded helper control script; it extracts only the staged helper definitions and invokes the two existing command binaries with `--version`.
- `controls-result.json`: raw command outputs, binary/input hashes, and control outcomes.
- `manifest.json`: staged file hashes.

## Validation

`python3 -B recovery/clean-version-correction/controls.py` completed with exit 0. Four positive controls passed (current header, commented decoy plus current header, and both actual command outputs). Thirty negative controls were correctly rejected, covering old/extended versions, wrong/extended command names, malformed runtime lines, extra/duplicate output, and malformed/duplicate version definitions. The full staged Python file also passed syntax compilation in memory.

No bootstrap, clean build, full suite, or product qualification was executed. These controls receive no product qualification credit. The script verified the canonical runner still matched its preserved original hash at completion.
