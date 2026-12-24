# P2-79 portable development source

This complete development tree incorporates P2-75 Windows compiler discovery
and SDK preflight, P2-77 SSH/SNMP fixture correction, and P2-79 portable binary80
hypot (round-to-nearest-even). P2-79 has a new implementation and test identity.

The default full-provider Linux x64 CMake build passed 26 CTests; experimental
core passed 27, with installed compiler/interpreter smoke. The portable
binary80 algebra tests passed 90,893 checks with 3,287 exact hypot vectors.
The existing P2-77 strict qualification does NOT transfer to this version.
The strict LeakSanitizer run could not execute owing to tracing restrictions.

On Windows:
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
  build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild

Native Windows and other architectures remain unqualified. The portable
extended precision implementation remains experimental. This is not GA.
Prior status documents in this archive are historical.
