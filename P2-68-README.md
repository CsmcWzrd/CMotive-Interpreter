# CMotive-Interpreter P2-68 source candidate

This standalone package includes the pinned source, Windows solution,
Windows batch and Unix bash CMake entry points, plus the cumulative P2-66–68
portable binary80 integration and its scoped validation. No host SDK or
precompiled target executable is supplied.

## Build entry points

Windows: open CMotive-Interpreter.sln or use:
    build-windows.bat --platform ARM64 --configuration Release
    build-windows.bat --platform x64 --configuration Release
    build-windows.bat --platform x86 --configuration Release
    build-windows.bat --platform ARM32 --configuration Release

Linux/macOS/Unix (run on the intended native machine):
    ./build-unix.bash --arch auto --configuration Release

The Windows profile remains explicitly core-only. See BUILDING.md and
windows/README.md for matching native compilers, SDK preparation, VS 2022/2026
toolsets and checked build receipts. The supported source-build interface does
not establish that a given target has been natively qualified.

## Experimental portable binary80

Default builds preserve the previously tested native little-endian x87 path.
For an explicitly experimental direct CMake build, supply all normal native SDK
options and add -DCMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE=ON.
For the direct Makefile, CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE=1 is opt-in.
The experimental profile is not selected by the default wrapper commands.

The opt-in path provides canonical binary80 wire storage, exact bounded literal
conversion, basic arithmetic, comparison/classification, integer/Float/Double
casts, constants, and locale-independent printf-style decimal/hex formatting.
Unsupported additional math and transcendental services fail explicitly.
Non-nearest rounding is rejected; full errno and floating-exception parity is
not established. Production qualification refuses an experimental build.

## Qualification

P2-68 has scoped Linux x64 CMake and regression evidence only. The full strict
P2-59 receipt is retained as *historical proof of its exact original source*,
not proof for P2-68. The current P2-68 status supersedes older status documents.
Native Snapdragon Windows ARM64, Windows x86/x64/ARM32, Linux ARM/x86,
macOS and Unix are not qualified here. Full provider parity, strict current
source qualification, sanitizers/race/leak, reproducible builds and production
release gates remain open. See P2-68-STATUS.json and p68-validation/.
