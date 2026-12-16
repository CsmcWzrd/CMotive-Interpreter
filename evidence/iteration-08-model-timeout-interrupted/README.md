# Preserved model compiler timeout

The canonical stateful model runner recorded a 90-second ArrayVectorI64 compilation timeout, exit 124, without a compiler diagnostic. Its exact generated source and original records are preserved here. The aggregate was stopped with 29 completed jobs passing, including all 32 ordinary and ASan/UBSan native components. The separate native run was stopped after 65 completed commands and 16 passed suites; all 14 CTest cases had passed. Both outer sessions exited 130. Full build trees remain intact in the original workspace; only receipts, raw logs and exact diagnostic inputs are copied into this packet. Partial/RUNNING/INTERRUPTED records do not qualify a complete build.

The timeout cause is being diagnosed separately. No timeout allowance, source, tests or binaries were changed when these files were captured.
