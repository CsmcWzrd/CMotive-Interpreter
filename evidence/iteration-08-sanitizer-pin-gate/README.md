# Exact sanitizer runtime inventory in release receipts

This packet fixes a narrow release-gate validation omission. It contains
synthetic integrity tests, not new compiler/VM sanitizer execution and not a
release-qualification pass. No production source, binary or actual qualification
receipt was changed by this packet.

## Counterexample and correction

Before the correction, both `sanitized_command_errors` and
`race_receipt_errors` accepted receipts whose `sanitizer_runtime_sha256` was
missing, empty or pointed at a nonexistent libcrypto.so.3 file with a plausible
SHA256 string. The six cases returned no validation error. The counterexample
changed only that receipt key; all other receipt fields and all 460 temporary
fixture files, including raw logs and artifact bytes, remained unchanged.

`before-counterexample.json` retains that result. It proves an acceptance gap
in synthetic receipt validation; it does not assert that an actual run loaded
the wrong library or that a real successful qualification was fabricated.

The corrected gate uses the existing strict native-evidence inventory helper
and requires exactly these detector sets:

| Receipt | Required SONAMEs |
| --- | --- |
| Full ASan/UBSan commands | libasan.so.8 and libubsan.so.1 |
| TSan race qualification | libtsan.so.2 |

Each pin must identify an existing canonical absolute regular file with the
recorded SHA256, a supported native target and a distinct supported detector
SONAME. Missing, malformed, extra or mixed detector maps are rejected. Private
SDK libraries cannot be declared as detector runtimes. No runtime allowance was
added to the gate.

`after-counterexample.json` shows all six mutations rejected. The corrected
fixture adds three synthetic ELF metadata files for its valid baseline; it has
463 files. Within each corrected negative case, every fixture file and every
other receipt field remains unchanged. These metadata fixtures are never loaded
or executed.

## Verification and exact scope

One complete focused run of `python3 -B tests/test_release_evidence.py` passed
33 test methods with zero skips in 3.159 seconds. The raw log is
`focused-release-evidence.log`. Four added groups cover missing and malformed
maps, hash mismatch, the wrong supported detector set, extra legitimate/mixed
pins, relative/noncanonical paths, duplicate SONAMEs, replaced runtime bytes,
another native target and a private-provider SONAME.

The complete two-file change is `minimal.patch`, with exact original/current
files in `before/` and `after/`. `result.json` binds the file hashes, focused log,
current source/test fingerprints and canonical binary inventory. Production
source remains at the same fingerprint as the native component receipt; the
ordinary Parrot runtime also matches that receipt. The full canonical binary
inventory matches the earlier retained model diagnostic. The test fingerprint
includes the separately implemented exact-libcrypt loader-policy correction.

This helper validates the recorded detector inventory. It does not independently
observe which valid runtime path the loader selected. That remains the role of
`audit_linux_runtime` during relocation qualification, including its exact
loaded-path/hash checks. Production audits still do not accept diagnostic pins
from environment variables. The incomplete full-command run is not promoted by
these synthetic tests.

## Retained commands

The historical pre-fix counterexample command was:

```sh
python3 -B evidence/iteration-08-sanitizer-pin-gate/counterexample.py
```

After the correction:

```sh
python3 -B evidence/iteration-08-sanitizer-pin-gate/counterexample.py --expect-rejected
python3 -B tests/test_release_evidence.py
```

The first command's recorded result belongs to the retained before-files. With
the corrected implementation, use the rejection expectation. No broader
qualification or repeat benchmark was run for this packet.
