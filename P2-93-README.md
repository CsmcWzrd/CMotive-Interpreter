# P2-93 portable development source

Complete development source. P2-92 adds certified portable natural log to
the experimental binary80 path, preserving P2-86 exp2, log2 and hypot.
P2-93 clean Linux x86_64 CMake: 26 full-provider and 27 experimental-core
tests passed, including installed compiler/interpreter logl smoke.
P2-92 scoped evidence: 196,000 binary80 algebra checks, 6,105 independent ln
vectors, 32,829 powers of two and 131,316 API checks across O0/O2;
393 experimental host checks. Simulated long-double ABI tests and
ASan/UBSan without leak detection passed. Full-domain proof, other
transcendentals, non-RNE, strict current-source native and sanitizer/race
qualification and cross-platform provider parity remain open.

Windows:
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild
Optional --experimental-portable-ldouble remains experimental.
Windows build profile remains core-only. No actual Snapdragon or other
Windows/Unix/macOS/ARM host qualification is claimed. Not GA.
Earlier status documents are historical.
