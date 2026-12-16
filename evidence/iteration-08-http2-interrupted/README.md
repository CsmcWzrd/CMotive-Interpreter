# Interrupted HTTP/2 qualification

These files preserve the failed and interrupted runs before the HTTP/2 fixture correction. The aggregate recorded 26 passing jobs and a failing network job, then exited 130 on explicit interruption. The separate native CMake run had 57 completed commands and eight completed suites before its exit 130. RUNNING receipts and partial logs are incomplete evidence. These files do not qualify the corrected source/test identity. Original build trees remain untouched; only receipts and raw logs are copied here.

The before/fixed causal diagnosis and focused correction are retained separately in `../iteration-08-http2-fixture/`.
