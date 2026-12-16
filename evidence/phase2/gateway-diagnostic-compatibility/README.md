# Shared host gateway diagnostic compatibility

Staged proposal only. The canonical source, tests, SDK and documentation are unchanged.

The reviewed compiler fix deliberately allows a null managed host argument to reach the host gateway, which still rejects it before native dispatch. The existing Web null test searches for `managed allocation`, while XML and the added compiler controls search for `bounded managed array`. The gateway currently contains only the second phrase.

The one-line candidate clarifies the existing error as `host service requires a bounded managed array from a live managed allocation`. It preserves both diagnostic expectations without changing a test or accepting a previously rejected argument. All gateway conditions, compiler lifetime and bounds checks, null-free behavior, type tags, argument arrays, return values and ABI remain untouched. The 76-byte message fits the existing 2,048-byte host error buffer.

`review.json` binds exact before/after bytes and unchanged relevant tests. `gateway-diagnostic.patch` contains the only proposed canonical change. No compiler, provider or test command has been executed for this proposal. After coordinator review, validate the original failing Web method, the original XML null/BOM method and all three retained compiler null/lifetime/valid-range controls against a binary containing this candidate.

The interrupted aggregate failure and all 610 raw root JSON/log records are preserved under `evidence/phase2/aggregate-launch-attempt2/`; interruption is not full qualification.
