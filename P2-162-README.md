# P2-162 — Windows runtime integration candidate

- Canonical initialization and sample/test scripts in `windows/runtime` are installed by CMake, checked byte-for-byte by the Windows driver, and exercised during native Windows staging. Smoke checks use ordinal exact-line comparisons accepting CRLF, LF and final lines without terminators. Diagnostic logs and failure guards remain.
- Windows Winsock host resource implementation replaces the previous unavailable-backend stub. Native Windows execution is not verified in this environment; Linux native loopback tests exercise shared socket behavior.
- Explicit portable binary80 is required to exercise Ldouble on Windows ARM64 and on Windows toolchains without a qualified native x87 layout. Use `build-windows-portable-binary80.bat` with usual options. Experimental, not a production qualification; no silent narrowing to double.
- Private full protocol providers on Windows remain disabled. P2-154 binary hotfixes update scripts only, keeping the original binaries and their known limitations.
- Exact original P2-154 Windows binaries can be repacked using `tools/repair_windows_runtime_package.py`. The tool verifies the original pinned archive, all payloads, and unchanged executable/DLL bytes.
- Native Linux x64 portable qualification of the current implementation: all 158 examples, including 017, 143 and 155, and 248 socket loopback assertions passed. Native Windows and Linux ARM64 P2-162 builds are outstanding.
