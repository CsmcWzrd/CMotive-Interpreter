# P2-96 portable development source

Complete development source. P2-95 adds certified portable decimal log
to the experimental binary80 path, preserving P2-93 natural log and prior
exp2, log2, hypot, sqrt and algebra. P2-96 clean Linux x86_64 CMake: 26
full-provider, 27 experimental-core and 28 experimental-full tests passed,
including installed compiler/interpreter log10l smoke in both experimental profiles. P2-95 scoped evidence: 208,381 algebra
checks, 6,189 independent decimal-log vectors, all 32,829 representable
powers of two and 131,316 O0/O2 API checks, simulated ABI tests and
ASan/UBSan without leak detection. Full-domain proof, other
transcendentals, non-RNE, current-source strict native/sanitizer/race
qualification and cross-platform provider parity remain open.

Windows:
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild
Optional --experimental-portable-ldouble remains experimental.
Windows build profile remains core-only. No actual Snapdragon or other
Windows/Unix/macOS/ARM host qualification is claimed. Not GA.
Earlier status documents are historical.
