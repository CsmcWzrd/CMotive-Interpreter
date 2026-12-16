# Interrupted sanitizer relocation qualification

Historical diagnostic evidence, not a completed qualification. The aggregate
was stopped with exit 130 after its full-command sanitizer tool-image suite
reported five loader-audit errors for the system libcrypt.so.1 dependency.
Thirty preceding aggregate jobs passed, including all 13 stateful models
(4,461 assertions) and all 16 ordinary plus 16 ASan/UBSan native components.
Clean source builds had not started. The later integration and compiler
semantic sanitizer suites passed before the stop.

The exact original tool-image failure, partial receipts, raw logs, unchanged
input identities, loader trace, and inventories of the untouched diagnostic
build trees are retained here. Those build trees remain under their original
paths; their full contents are not duplicated in this packet. Failed results
remain failures. Any correction requires new execution and current receipts.
