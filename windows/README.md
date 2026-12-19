# CMotive-Interpreter — Visual Studio 2022 (Windows core-build candidate)

Open **CMotive-Interpreter.sln** in Visual Studio 2022. It is a checked-in
C++ Makefile/NMake project that invokes the existing CMake target graph, not a second
copy of the compiler source list. CMake generates a conventional
`CMotiveInterpreter.sln` per architecture/configuration. The outer solution
shows sources, headers, intrinsic tables and build recipes.

| VS platform | Machine | Target pointer width |
|---|---|---|
| Win32 | x86 (I386) | 32 |
| x64 | AMD64 | 64 |
| ARM | ARM32 (ARMNT/Thumb-2) | 32 |
| ARM64 | AArch64 | 64 |

Debug, Release, RelWithDebInfo and MinSizeRel are available for every platform.
Install Desktop development with C++, the Windows 10/11 SDK and the **v143**
compiler components for each target. ARM and ARM64 toolsets are optional
components. The interpreter uses C11 atomics; use a sufficiently recent VS
2022 update that supports `/experimental:c11atomics`, or the optional
`ClangCL` toolset. Python 3.10+, CMake/CTest 3.21+ and Perl must be on PATH.

## Prepare a matching SDK

Each platform/configuration needs its own **configured, patched Parrot 8.2
SDK** with 64-bit INTVAL, binary64 FLOATVAL and target-sized pointers, and
matching liblzma headers, COFF library and (unless static) DLL. Do **not** use
the Linux configured SDK, Linux .so files, another configuration's CRT, or
an x64 import library for ARM. Use the supplied untouched
`vendor/parrot-source-8.2.0.zip`, apply the pinned modifications with
`perl tools/apply_parrot_patches.pl <extracted-parrot>`, and configure/build
Parrot with its Windows toolchain (see the upstream README_win32.pod).
Configure with `--intval="long long" --floatval=double`, disable optional
integrations as in `tools/build_parrot.sh`, and provide corresponding sources
and licenses for all redistributable dependencies. Parrot's configuration
executes probes: a foreign-architecture SDK must be prepared on a compatible
target or by a separately validated cross-SDK workflow. This candidate does
not claim that the old patched Parrot sources already build with every VS
toolset/ARM target. The CMake configure step verifies the pinned source
patches and configured SDK ABI. The runner additionally checks PE and COFF
machine values before configuring. These checks do not prove SDK provenance
or CRT compatibility; the user must use a consistent target SDK, including
Parrot's own dependent runtime DLLs and any required VC redistributable.

Copy `windows/sdk/SDK.template.json` to e.g.
`windows/sdk/x64/Release.json`, adjusting all paths for that SDK, and the
platform/configuration values for the selected build. Relative paths are
relative to the manifest. A static liblzma SDK uses `"lzma_static": true`
and `"lzma_runtime": null`. Local SDK manifests are intentionally excluded
from source releases, evidence fingerprints and source control. Repeat for
the other configurations/platforms when their SDKs become available.

## Build in the IDE or at the command line

In the solution toolbar choose the configuration and platform, then Build.
Default mode is **auto**: only a matching native Windows OS architecture
runs target-generated images and CTest; other targets compile/link only.
Do not press F5 on a compile-only or unsupported target. Build receipts
show what was actually executed.

```powershell
# Generate the ordinary CMake Visual Studio solution without building:
python tools/windows_vs2022.py --platform x64 --configuration Release --action configure

# Native core build, test and stage:
python tools/windows_vs2022.py --platform x64 --configuration Release --mode native
# Explicit cross compile/link (requires target SDK, no target execution):
python tools/windows_vs2022.py --platform ARM64 --configuration Release --mode compile-only
# Explicit compatibility/emulation run, e.g. Win32 on x64 Windows:
python tools/windows_vs2022.py --platform Win32 --configuration Release --mode runnable

# PowerShell wrapper, also accepts legacy explicit SDK parameters:
.\tools\build_native.ps1 -Platform x64 -Configuration Release -Mode native

# From Developer Command Prompt, same checked-in solution:
msbuild CMotive-Interpreter.sln /m /p:Configuration=Release /p:Platform=Win32
# Use a custom SDK manifest/mode or toolset through MSBuild properties:
msbuild CMotive-Interpreter.sln /p:Configuration=Release /p:Platform=ARM64 /p:CMotiveWindowsMode=compile-only
```

The checked-in project defaults to `python.exe`. You can set the MSBuild
properties `CMotivePythonExecutable`, `CMotiveWindowsSdkManifest`,
`CMotiveWindowsMode` and `CMotiveWindowsToolset` before building. The CLI
accepts `--manifest` and `--toolset ClangCL`. The build directory is
`build/windows-vs2022/<VS platform>/<configuration>/<requested mode>/`;
its generated solution is `CMotiveInterpreter.sln`. Separate modes and
configurations prevent accidental EXZ image or DLL mixing. If the bound SDK,
toolset or host mode changes, retain/move the old tree aside and use a fresh
one. The SDK is not downloaded by the runner.

CMake presets are also available for all 16 platform/configuration pairs,
with a runnable/core preset and a compile-only/core preset for each. They are
lower-level tools: explicitly set the architecture-matched environment
variables `CMOTIVE_PARROT_SOURCE`, `CMOTIVE_PARROT_LIBRARY`,
`CMOTIVE_PARROT_RUNTIME`, `CMOTIVE_LZMA_INCLUDE`,
`CMOTIVE_LZMA_LIBRARY`, `CMOTIVE_LZMA_RUNTIME`, and
`CMOTIVE_LZMA_STATIC`. Use the driver for PE/COFF checks and host verification.
Example: `cmake --preset windows-vs2022-arm64-debug-compile-only`, then
`cmake --build --preset windows-vs2022-arm64-debug-compile-only`.
Preset build trees are restricted to their chosen configuration.

## Evidence and limits

Runnable mode creates the mandatory command EXZ images and three standard
library images, builds C tests, runs CTest, launches both command versions
and stages the install in a new per-run directory. The driver retains
command logs, machine IDs, SDK identity, CTest XML, executable hashes, and
a JSON receipt. A skipped CTest is recorded separately from passes.
A compile-only build compiles/links CMotive, CMotiveBCC and the image-builder
but intentionally does not run them, create EXZ files or install a broken
distribution. A successful cross-build is **not** a native qualification.

This iteration intentionally builds the **limited core profile**:
`CMOTIVE_ENABLE_NETWORK=OFF`. The pinned provider build and verification
recipes currently assume Linux ELF/DSOs, and Windows adapters for some
network protocols are not implemented. They remain in the source tree and
are not claimed as Windows-ready. Do not turn them on with Linux SDK paths.
The canonical extended-precision Ldouble profile also needs implementation/
qualification beyond MSVC's binary64 long double. Full Windows execution
on every architecture, true Ldouble, all native/managed/network tests,
installed relocation, race/leak qualifications, package ABI and all
remaining production gates are still required.

No Windows executable was compiled or executed in the Linux authoring
environment. The checked-in layout, SDK validation and CMake candidate are
not a Windows PASS. Use `tools/qualify_native.py` and the existing strict
release gate only when all native prerequisites and the full platform
profile are available. `tools/windows_vs2022.py` never sets production or
native qualification to true.
