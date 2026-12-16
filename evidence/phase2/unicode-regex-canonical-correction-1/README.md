# Canonical Unicode and Regex suites after correction

The canonical Unicode suite passed all 22 methods in 86.439 seconds. The canonical Regex suite passed all 21 methods in 55.720 seconds. Both exited zero with no skips. The suites ran sequentially, directly from their unchanged canonical test files, against the freshly rebuilt commands and interpreted libraries. Total controller execution was 143.395420380 seconds.

The receipt records exact command argv, working directory, the complete selected environment, separate raw stdout/stderr hashes, compiler/Python identities, original child deadlines, source/test fingerprints and all recorded build-input/product file hashes. The existing aggregate qualification's 900-second outer suite bound was retained. The controller did not replace assertions or alter test fixtures/cleanup.

| Native mode observed by the canonical suite | Checks | Groups |
| --- | ---: | ---: |
| Unicode ordinary, normal | 12427 | 11 |
| Unicode ASan/UBSan, normal | 12427 | 11 |
| Unicode ordinary and ASan/UBSan, each initialization-failure mode | 25 | 1 |
| Unicode ordinary and ASan/UBSan, each concurrent-first-use mode | 16 | 1 |
| Unicode ordinary and ASan/UBSan, each explicit-root/ambient-default mode | 798 | 1 |
| Unicode disabled | 76 | 2 |
| Regex ordinary | 10177 | 14 |
| Regex ASan/UBSan | 10177 | 14 |
| Regex disabled | 94 | 3 |

The Unicode log includes the original null-locale rejection test and the additive header/header-free null-locale contract test as passing cases. The previously misparsed UTF-8 group is now included in the unchanged eleven-group native inventory.

## Identity and interpretation

- Source fingerprint: `9ba89eab017a51367376f198e369ef097ca0a06e8b335e59e69016200c0ec5ff`.
- Test fingerprint: `012d40395bf23dbaaed5937a51e0408a241dc85a7b58238c16827050c0333735`.
- Successful prerequisite build: `../product-build-20261215T105052487414Z/receipt.json`.
- Suite receipt SHA-256: `6fe2cd044a8d3eb72daf8b7ed4ab015171b55daeb1f13cbf013bb440383b178e`.

All recorded source, test, build-input, product, helper, tool and prerequisite receipt identities matched at the completion check. These observations apply to that exact run; later coordinated test changes are distinct revisions. No canonical source, tests or qualification tools were edited during this task. This is focused validation of two full suites, not a broad qualification or production-readiness claim.
