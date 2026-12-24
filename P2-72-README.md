# CMotive-Interpreter P2-72 standalone development source

This latest source contains the Windows VS solution, universal Windows batch
and Unix bash CMake entry points, and opt-in portable binary80 implementation.
It supersedes older P2-68 status documents. Native SDK/compilers required;
this is not a prebuilt distribution or a production release.

Windows (each architecture needs matching native or cross-target SDK):
    build-windows.bat --platform ARM64 --configuration Release
    build-windows.bat --platform x86 --configuration Release
    build-windows.bat --platform x64 --configuration Release
    build-windows.bat --platform ARM32 --configuration Release

Opt-in only, still incomplete:
    build-windows.bat --platform ARM64 --configuration Release --experimental-portable-ldouble
    ./build-unix.bash --arch auto --profile core --configuration Release --experimental-portable-ldouble

For the Visual Studio solution, set local MSBuild property CMotivePortableLdouble=true.
See BUILDING.md and windows/README.md for VS 2022/2026 prerequisites and SDK setup.
Without the opt-in option, platform default behavior remains unchanged.

P2-72 native Linux x64 default full-provider direct CMake and native core
launcher plus install smoke passed. Experimental native Linux x64 core
launcher, required CTests and installed binary80 consumer passed. Windows
metadata matrix tests are not native builds. Native Windows Snapdragon ARM64,
Windows x86/x64/ARM32, Linux ARM/x86, macOS and other Unix platforms remain
unqualified. Full provider parity, general transcendental functions, non-RNE,
strict native qualification and release gates remain open.

Portable cbrt is integer-based correctly rounded RNE; exp2 supports exact
integer finite inputs, log2 supports positive powers of two, plus explicit
special values. Other finite inputs fail, not a binary64 approximation.
The experimental profile is not eligible for strict production qualification.

P2-72-STATUS.json and p72-validation/ record exact scoped test evidence.
