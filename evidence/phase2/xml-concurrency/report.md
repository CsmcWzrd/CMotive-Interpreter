# Independent-context XML concurrency coverage

## Current status

The source addition is complete and passes the enabled strict syntax check. Full enabled native execution is pending the coordinator's SDK **READY** announcement. No runtime, sanitizer or production qualification is claimed here.

Current `tests/test_xml.c` SHA256:

`78a2a1dd32c7be99b8d928d00939badc5a086241d34388f8a97695d6441fcf16`

## Added case

Four pthread workers rendezvous at a mutex/condition start gate. Each worker then creates its own host context and performs 16 iterations with a new reader/document pair and small counted UTF-8 XML. The fixtures contain a worker-specific namespace, attribute and text, with an iteration-specific text value.

Each iteration verifies typed handles, distinct reader/document identity, document root metadata and element count, reader event kinds/depth/names, namespace/attribute identity, text values, empty-element status, EOF and error state. It overwrites the original input after both opens to verify private input ownership. Returned snapshots are checked after cursor advance and explicit owner close. Internal typed registry lookup then verifies that neither owner remains registered.

After the 16 iterations, each worker opens one final reader/document pair, leaves a current reader event and both native owners live, and destroys its context. An independently returned string snapshot must remain readable afterward. Across the case this is 64 explicitly closed owner pairs and four live-owner context teardowns.

Workers use only local arguments, buffers, results, diagnostics and check counters. They never invoke the original helpers that mutate the shared `CHECK` counter or diagnostic buffer. The coordinator joins every thread before reading its result, merging counters and checking the eight first handle identities pairwise. The gate state is protected by its mutex. Spurious condition wakeups do not alter the successful check count.

## Preserved behavior and gates

All existing test content is preserved. A structural comparison removes only the new include, case and main call, then verifies that the original non-whitespace content is unchanged. Three pre-existing `boundary_contracts` statements needed layout-only corrections to pass the declared `-Werror` profile; their assertions and cleanup order are unchanged.

The successful output remains the single line `xml: N checks passed`. The enabled total will increase. No marker, schema, deadline or gate change is required: the Python native method and race qualifier already accept and retain a positive observed count. No observed runtime count is available yet.

## Retained checks

The first enabled syntax check failed on the three pre-existing layout warnings. Its exact source, command and raw output are preserved. The disabled syntax branch passed at that point. After the corrections, the enabled syntax check passed in 0.113278 seconds with empty stdout/stderr and unchanged source identity. Both checks used a 30-second bound and produced no objects or executables.

Files in this directory retain the original source, first checked source, complete diff, initial/final syntax receipts and streams, structural preservation check and final manifest. The earlier adapter-review report remains a historical review of its separately recorded source identity; this addition addresses its XML concurrency coverage gap at the source level only.
