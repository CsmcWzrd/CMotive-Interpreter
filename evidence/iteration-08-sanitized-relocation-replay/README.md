# Focused sanitizer relocation replay

## Result and scope

One authorized execution of the complete original `tests/test_tool_images.py` suite passed all **26 methods**, with exit code **0** and no retries. The raw unittest duration was **25.473 seconds**; subprocess wall time was **27.545 seconds**. See `test_tool_images.log` and `result.json`.

This packet is a focused before/fixed diagnostic. It does not replace the canonical aggregate, the remaining 22-suite sanitizer qualification, clean builds, race checks, or native platform qualification.

## Preserved failure and correction

The interrupted canonical sanitizer run reported five relocation-audit errors among 26 methods. Each rejected the instrumented Parrot library's existing system dependency on `libcrypt.so.1`. The original raw failure is retained in `before-test_tool_images.log`; the complete interruption packet is `../iteration-08-sanitized-relocation-interrupted/`.

A separate full copy of the original sanitized snapshot was made. Its complete initial inventory matched the original. Only `tools/native_evidence.py` was replaced with the reviewed canonical helper. The correction declares the exact platform `libcrypt.so.1` ABI; all other original tests, binaries, bytecode images, and private SDK files were preserved. The helper before/after files and `helper.diff` provide the exact change.

The original snapshot remained byte-identical. The replay's 1,274 protected test, binary, image, and private SDK files remained unchanged, as did the corrected helper. The four inventories record both original and replay trees before and after execution. Changes to the replay's generated evidence are expected and do not alter the tested artifacts.

## Sanitizer environment and pin provenance

The replay used the original recorded `ASAN_OPTIONS=detect_leaks=0:detect_stack_use_after_return=0` and `UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1`. Independent native clean and intentional-leak probes had reported a host restriction; no LeakSanitizer success is claimed.

The interrupted `sanitized-commands.json` contained only its initial RUNNING fields and had not persisted the sanitizer pin map. The exact pin selection was therefore **reconstructed**, not recovered from that incomplete receipt. The untouched original helper's `sanitizer_runtime_pins('cc')` selected the ASan/UBSan libraries. Their canonical paths and SHA-256 hashes were required to match the pre-correction loader observations in `original-loader-chain.json` before the test ran.

`CMOTIVE_TEST_SANITIZER_LIBRARIES` was deliberately set to that verified map. Unrelated CMotive and loader overrides were scrubbed. `environment-provenance.json` contains the deliberate settings and selection/verification basis, without ambient environment values or secrets.

## Reproduction and retained artifacts

`run-sanitized-relocation-diagnostic.py` is the exact diagnostic runner. It refuses to overwrite an existing diagnostic directory and records one test attempt. It is evidence of the completed execution; it is not an instruction to retry the test.

The complete original, native component, and replay trees remain at the paths in `retained-tree-references.json`. This bounded packet does not duplicate those runtime trees. Inventory hashes identify their contents but do not substitute for the retained artifact bytes.

`SHA256SUMS.json` inventories every other file in this packet. No implementation files or test assertions were edited by this diagnostic or by the curation step.
