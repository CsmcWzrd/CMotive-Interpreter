# P2-84 portable development source

This complete tree retains P2-75 Windows compiler discovery and SDK preflight,
P2-77 SSH/SNMP fixture correction, P2-79 exact portable binary80 hypot,
and adds P2-84 certified portable binary80 log2. New source and test identities.
Default full-provider Linux x64 CMake passed 26 CTests; experimental core
passed 27, including interpreted and installed consumer log2 smoke.
The independent bounded atanh oracle verified 6,105 log2 vectors and the
combined algebra suite passed 135,935 checks. Every returned non-power result
has matching nearest-even interval endpoints; unresolved intervals fail closed.
Full-domain exhaustiveness, non-RNE, general exp2 and other transcendental
parity are not established. Strict native qualification of P79 (P83)
does not transfer to P84. Strict leak detection remains blocked.

On Windows:
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild

Actual native Windows and other architectures remain unqualified. This is not GA.
Previous status documents are historical.
