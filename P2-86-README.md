# P2-86 portable development source

This complete tree retains P2-75 Windows compiler discovery and SDK preflight,
P2-77 SSH/SNMP fixture correction, P2-79 exact portable binary80 hypot,
P2-84 certified binary80 log2, and adds P2-86 certified fractional exp2.
New source and test fingerprint; strict earlier-source credit does not transfer.
Default Linux x64 full-provider CMake passed 26 CTests; experimental core
passed 27, including interpreted and installed consumer log2/exp2 smoke.
Combined algebra suite passed 183,787 checks, including 6,105 independently
bounded log2 and 7,510 independently bounded exp2 vectors. The exp2 code
uses certified fixed-point series intervals and a single final subnormal
rounding. Both functions fail closed if the endpoints cannot certify RNE.
Full-domain exhaustiveness, non-RNE, other general transcendental functions,
native cross-platform provider parity, and strict release gates remain open.
Strict LSan is blocked; ASan/UBSan with leak detection disabled passed.

On Windows:
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild

Native Windows and other architecture execution remain unqualified. Not GA.
Prior status documents are historical.
