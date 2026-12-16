# Fixture-cache selection alignment

This packet records the narrow tests/fixtures selector correction in tools/native_evidence.py and tools/qualify_race.py, plus one permanent regression in tests/test_native_evidence.py. Other source selection branches are unchanged.

The selectors exclude case-sensitive .pyc and .pyo suffixes and any file under an exact __pycache__ parent directory relative to tests/fixtures. They retain an ordinary file named __pycache__, uppercase .PYC/.PYO files, similar directory names, arbitrary binary fixture data, and fixtures whose project happens to have an outside __pycache__ ancestor.

The complete focused synthetic native-evidence helper suite ran exactly once: 39 methods PASS, no skips, raw unittest duration 6.595 seconds. It did not execute the CMotive compiler/VM or a full qualifier. The additional race-selector script evaluated only the actual AST list comprehension in two isolated fixture trees; both corrected cases PASS and the historical selector's misclassifications are recorded. It did not import or run the race qualifier.

before/, after/, changes.diff, and hash receipts retain the exact edited bytes. The new permanent test also proves that regenerated excluded cache bytes do not change selected identities while an ordinary binary fixture content change remains observable. Raw logs, commands, and actual post-edit source/test/binary identities are included. No stopped artifact tree was modified.
