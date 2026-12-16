# Final 0.6 scenario-catalog audit

Scope: read-only comparison of the final scenario catalog and supported-language documentation with the current test sources; CSV extraction and structural validation only. No compiler, runtime or test code was changed, and this audit did not execute product/native qualification.

## Deliverable and checks

- `docs/TEST-SCENARIOS.csv` contains 322 unique scenario records across 18 sections, with exactly the requested six columns: section,id,setup_action,required_result,automation,status.
- Every CSV field round-trips exactly to the final Markdown table cell. IDs are unique; no empty scenario cells or malformed row widths were found.
- All 49 automation-index paths and 14 inline upstream/evidence references resolve. Manual/native descriptors remain acceptance work; path existence does not establish test execution.
- New section counts are 40 class-array, 14 legacy-form and 19 native-evidence/ABI scenarios. The prior 15 sections contain 249 scenarios.
- The 720-value independent array-model count is correct: 20 checkpoints x3 banks x6 observations x2 compilation modes. Each mode executes 80 modeled operations.

## Findings resolved in the final Markdown

The two stale unsupported-feature bullets were corrected: class-value arrays and historical aliases, flat nested declarations, untyped New() and dollar-prefixed methods are no longer described as unimplemented. Remaining limitations retain their explicit scope. NVE-001 now names synthetic parser fixtures; section18 distinguishes synthetic receipt verification from native command execution. CVA-034 through CVA-040 map to existing focused shutdown/recovery methods.

## Final editorial resolution

OBJ-016 now maps both SEM and ARR, so its supported/rejected array behaviors point to the appropriate suites. CMD-011/012 now describe automation through actual native artifact roles while retaining the requirement for each target host to execute its own qualification. No unresolved count, path or wording discrepancy remains from this bounded review.

## Evidence scope

The native verifier suite has 28 synthetic fixture groups. Its deliberate synthetic receipt/header acceptance is test-only and cannot qualify a real target. NVE-018/019 test gate/fingerprint behavior. Actual Linux manifest/ctypes/relocation smoke has its own retained receipt; unavailable CMake/native target execution remains blocked. The catalog status Automated means implemented test coverage, not a current release PASS.

Source inspection counted 52 class-array methods, 18 legacy methods, 3 independent array-model methods and 28 native-verifier methods. These counts describe checked-in test definitions, not newly executed assertions.

## Bound files

- Markdown SHA256: 98283ca38e4aff3a4f4eb43aea25468c7836fa40cc75af5936598e70fb1832e5
- Supported-language SHA256: e3625c2023f01564927117f64393ecae253e36dd106f62f267c5adff0e3efe8e
- CSV SHA256: 6587ec2f3334d7cb8ac355de8056e1dca937a75b9d7de321e4329a595303fd1a
- Detailed structure/mapping record: `evidence/iteration-06-scenario-catalog-validation.json`.
