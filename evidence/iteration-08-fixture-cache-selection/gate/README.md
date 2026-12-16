# Fixture-cache exclusion: release-gate correction

This is a focused qualification-infrastructure correction. Only
`tools/release_gate.py` and `tests/test_release_evidence.py` were changed by this
agent. The matching producer selector was independently changed by the protocol
agent. No compiler, VM, native provider, standard-library source or existing
execution receipt was modified. No product runs were performed.

## Problem reproduced

`before-counterexample.json` records a real `py_compile` operation under a
temporary synthetic ROOT. The Python source remained unchanged, but adding
`tests/fixtures/__pycache__/snmp_loopback_values.cpython-312.pyc` changed the
pre-fix test fingerprint. Editing only those generated cache bytes changed it
again. The before gate/test files are retained exactly in `before/`.

## Narrow selection rule

The fixture traversal now excludes only:

- A file whose case-sensitive suffix is `.pyc` or `.pyo`.
- A file beneath a directory component exactly named `__pycache__`, relative to
  `tests/fixtures`.

The parent-component check deliberately preserves an ordinary data file named
`__pycache__`. Uppercase `.PYC`, similarly named directories, arbitrary binary
data and every other fixture source/data path retain their previous identity
semantics. The rest of the fingerprint inputs and all detector/verifier rules
are unchanged. This rule matches the sanitizer producer's selector.

`minimal.patch` contains the exact two-file diff. `after/` retains the exact
versions tested, and `identities.json` records both owned-file identities, the
unchanged implementation identity, the combined new test identity and current
binary identities.

## Permanent regression and focused result

The new permanent regression runs only against its existing temporary synthetic
ROOT. It generates an actual Python cache, adds legacy `.pyc`/`.pyo` and nested
cache-directory files, changes their bytes and removes them. None changes test
identity after the correction. It separately edits and restores nine preserved
fixture source/data examples; every edit invalidates the fingerprint.

The entire release-evidence suite ran exactly once:

```text
python3 -B tests/test_release_evidence.py
Ran 34 tests in 3.778s
OK
```

Exit status was 0, with zero skips. `focused-release-evidence.log` is the raw
merged output; `focused-result.json` retains command, environment override,
timing and hashes. This focused result does not replace the interrupted full
sanitizer or aggregate qualification receipts.

## Final identities

```text
Source: 98a6647dfeb06336483407203172a99eee3038c787c0e49b55a15f1f4921f29a (unchanged)
Tests:  7c941e6fd1c36761e1dcad54e5eea1a240775d9d413101549236f91ffe414b4a
Gate:   a9d8ed8a3ce73607f96770081880dab9b16005289845dfb6adf2668677e75607
Tests file: 82345f5398774bff1aef0317998cdbd8ab3c611d59666a5969a026aa939038ae
Producer: 5c0b45d15cb4c6397ef0a0f701742eabe67739c164c6c0f784f11d21a5eed0d5
Diff: cc57d631181ab72c5c01173efcd90d6e0d46b2b3279873ae54d9e3bdc41b4779
```

The earlier IMAP design proof is separate and unchanged. No result from that
investigation is part of this correction or its focused test count.
