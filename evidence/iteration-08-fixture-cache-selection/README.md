# Fixture-cache selection correction

The canonical aggregate with test identity `180b1719dc727387f1607676cbd6cc0e122744ca2a5c54fe5a29379662b00e2c` passed its 29 pooled jobs, 13 model groups (4,461 assertions), and all 22 complete sanitizer suite subprocesses. Its final sanitizer receipt failed because one generated fixture cache changed in a copied source snapshot. The source fixture, canonical source and all 51 canonical binaries remained unchanged. The run was stopped during the initial clean-build bootstrap, before provider compilation. This is an interrupted failure, not a complete qualification pass.

`interrupted/` preserves raw logs, receipts, both cache streams, unchanged fixture source, pre-fix selection helpers, and inventories of the untouched component/sanitizer/partial-clean trees. The producer, saved-result gate, native/race snapshot selectors and source package now apply one narrow rule under `tests/fixtures`: exclude case-sensitive `.pyc`/`.pyo` files and files below exact `__pycache__` parent directories. Sources, arbitrary data, uppercase suffixes, similar names and ordinary files named `__pycache__` remain included.

## Focused validation

| Packet | Observed result |
|---|---|
| producer | 19 bounded checks, actual import/recompile, seven protected source/data mutations; no product execution |
| gate | 34 complete release-evidence methods passed once, no skips |
| native-race | 39 complete native-evidence methods passed once, no skips; actual race-selector AST passed two isolated layouts |
| package | 17 complete distribution-tool methods passed once, no skips; cache-only ZIP stability and seven protected fixture types |

These focused checks do not replace the required new aggregate, full sanitizer, native CMake, race or clean-build receipts. Source identity remains `98a6647dfeb06336483407203172a99eee3038c787c0e49b55a15f1f4921f29a`. New frozen test identity is `849bd2b5a5ce8801bbb03414ece57e1175044a317fb7ef258f5515880e4691ae`. All 51 binary and 12 canonical EXZ identities remain unchanged. See `freeze.json` and each packet's original logs and result metadata.
