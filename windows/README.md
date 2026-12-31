# CMotive-Interpreter — Visual Studio 2022 / 2026 (Windows core-build candidate)

Open **CMotive-Interpreter.sln** in Visual Studio 2022 or 2026. It is a checked-in
C++ Makefile/NMake project that invokes the existing CMake target graph, not a second
copy of the compiler source list. CMake generates a conventional
`CMotiveInterpreter.sln` (or `.slnx` when supported by CMake) per architecture/configuration. The outer solution
shows sources, headers, intrinsic tables and build recipes.

| VS platform | Machine | Target pointer width |
|---|---|---|
| Win32 | x86 (I386) | 32 |
| x64 | AMD64 | 64 |
| ARM | ARM32 (ARMNT/Thumb-2) | 32 |
| ARM64 | AArch64 | 64 |

Debug, Release, RelWithDebInfo and MinSizeRel are available for every platform.
Install Desktop development with C++, the Windows 10/11 SDK and the matching target compiler components. VS 2022 uses v143 (MSVC 14.30–14.44); VS 2026 uses v145 (MSVC 14.50+ in the supported 14.5x range). ARM and ARM64 tools are optional components. For VS 2026, install CMake/CTest 4.2 or newer; VS 2022 requires 3.21 or newer. The launcher checks generator capabilities before attempting a source build. The interpreter uses C11 atomics; use a sufficiently recent VS
2022 update that supports `/experimental:c11atomics`, or the optional
`ClangCL` toolset. Python 3.10+, compatible CMake/CTest and Windows Perl are required.

## Diagnose compiler discovery (P2-75)

If the batch launcher reports no matching ARM64 compiler despite locating Visual
Studio 2022/2026, first run from a fresh PowerShell in this new source tree:

```powershell
.\build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
.\build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild
```

The diagnostic action initializes the compiler and runs a small CMake C
compile/link probe against the Windows SDK, verifies the resulting PE machine,
and stops before loading or provisioning the CMotive SDK. It is not a native
qualification or an interpreter build. The rebuild action runs the same preflight
before provisioning/loading the real SDK. VS initialization now uses native cmd
quoting, tries VsDevCmd and vcvarsall, and records each instance, host, selector,
exit status, and rejection reason in the run's `toolchain-discovery.json`.
A failed candidate can fall back to a different installed toolset/VS instance
with compatible CMake. In auto mode the compiler must be discovered, not assumed
from the VS version. Explicit v143 or v145 does not silently switch families.

Read the path printed as "Toolchain diagnostics" even when no compiler matches.

The discovery wrapper also cross-checks the actual selected cl.exe location against
the installation, compiler version, host and target. Missing metadata from either
VsDevCmd or vcvarsall can be recovered only from the canonical selected compiler
path; contradictory metadata is rejected and other candidates are tried. This is
not a substitute for the Windows SDK compile/link and PE-machine probe.
If all candidate initializers say the target tools are absent, modify the
identified VS installation to include Desktop development with C++, the ARM64
C++ build tools, and a Windows SDK. If the generator check fails, update CMake
and CTest; if the compile/link probe fails, check its configure/link output.
With a valid ARM64 developer command prompt, rerun the same batch command;
the launcher verifies that prompt rather than trusting its name. On Snapdragon,
it prefers native ARM64-host tools, then supported x64/x86-host alternatives.
Use `--toolset v143` to pin VS 2022-family tools, or `--toolset v145` for VS 2026-family
tools. No Visual Studio component installation is attempted automatically.
The diagnostic log contains local paths and compiler errors; review it before
sharing. A successful probe does not certify the Parrot SDK or interpreter.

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

### Surface Laptop / Snapdragon X Plus (ARM64)

**Visual Studio 2026 version-18 discovery fix (P2-38).** The previous error
`VS 2022 target compiler component ...ARM64 not found` was also emitted
when VS 2026 was installed, because discovery was restricted to version 17.
The driver now enumerates VS 17.x and 18.x, checks the initialized target
compiler and selects the matching CMake generator and MSVC version. It
does not install or elevate Visual Studio components. For VS 2026 Community:
1. Open Visual Studio Installer → Modify → Desktop development with C++.
2. Under Individual components select MSVC Build Tools for ARM64/ARM64EC (Latest),
   Windows 11 SDK and C++ CMake tools for Windows. Update CMake to 4.2+ if needed.
3. Ensure `python --version` and `perl -v` work in a fresh PowerShell.
4. Open the updated solution or run
   `build-windows.bat --platform ARM64 --configuration Release --toolset auto`.

Explicit v143 requires its installed ARM64 compatibility component
`Microsoft.VisualStudio.Component.VC.14.44.17.14.ARM64` (or another supported
installed 14.3x/14.4x version); use `--toolset v143`. Explicit v145 is available
for version 18. If an older configured CMake tree exists, rename that tree
and rebuild; the wrapper refuses incompatible toolchain/SDK reuse. The
Windows core-only and native Release restrictions still apply.


An MSBuild message such as `MSB3073 ... exited with code 1` is only the
wrapper's exit status. The actual diagnostic appears earlier in the Build
Output pane; the driver now prints the receipt and run-log paths on failure.
A missing ARM64 Release manifest now triggers an automatic **native**
source preparation attempt when running the driver in auto/native/runnable
mode with an installed MSVC toolset (auto, v143, or v145). From a fresh PowerShell, run:

```powershell
.\build-windows.bat --platform ARM64 --configuration Release
```

The driver may initialize the installed VS 2022 or VS 2026 target environment and
download the pinned XZ 5.8.5 release; Perl and the VS C++ components must be
installed already. Use `--offline` with a verified local archive
(`vendor/xz-5.8.5.tar.bz2`), or `--no-auto-sdk` to require an existing
manifest. See [BUILDING.md](../BUILDING.md) for its URL and digest.
An SDK is registered after the actual build and structural checks, not by
fabricating a manifest. In an already initialized but wrong-architecture
VS prompt, start a fresh PowerShell instead.

Alternatively, when the matching SDK has already been built, open
PowerShell in the project root:

```powershell
python tools/prepare_windows_sdk.py register --platform ARM64 --configuration Release `
  --parrot-source C:/CMotiveSDK/ARM64/parrot-master `
  --parrot-library C:/CMotiveSDK/ARM64/parrot-master/libparrot.lib `
  --parrot-runtime C:/CMotiveSDK/ARM64/parrot-master/libparrot.dll `
  --lzma-include C:/CMotiveSDK/ARM64/xz/include `
  --lzma-library C:/CMotiveSDK/ARM64/xz/lib/liblzma.lib
python tools/prepare_windows_sdk.py check --platform ARM64 --configuration Release
```

On the preceding command, the paths are **examples**; use the real configured
Parrot source and liblzma installation. Omit `--lzma-runtime` only if the
library is static; otherwise supply the matching DLL. Successful registration
writes `windows/sdk/ARM64/Release.json` after validation. It rejects mixed
architectures and does not replace a different manifest. For a foreign target,
use `--mode compile-only` during registration and checks; that does not
establish runtime compatibility. All 16 platform/configuration pairs can
register existing correctly configured SDKs.

### Native Release source-build candidate

If no matching SDK exists, the helper can attempt to build both dependencies
from source in a new isolated directory. This is an **unexecuted Windows
build recipe**, not a claim the legacy Parrot source already compiles on
ARM64. Use a VS 2022/2026 Developer Command Prompt with ARM64 selected and the corresponding MSVC tools, compatible CMake/CTest, Python and Windows Perl available. Obtain a trusted XZ Utils
source release archive (ZIP or tar) from its official project and independently
verify the release archive's SHA-256. This explicit helper never downloads
anything; only the automatic driver bootstrap fetches the fixed pinned release.

```bat
python tools\prepare_windows_sdk.py build --platform ARM64 --configuration Release --sdk-root C:\CMotiveSDK\ARM64-Release --xz-archive "C:\Downloads\xz-source.tar.xz" --xz-sha256 VERIFIED_SHA256
```

Replace the archive path and digest with real values. The SDK work directory
must not already exist or contain spaces. This avoids legacy Parrot path
handling issues even when the CMotive repository itself contains spaces.
The helper verifies the bundled Parrot archive, verifies the supplied XZ
digest, compiles and runs an actual MSVC machine probe, applies the pinned
Parrot patches, configures and invokes NMake, then builds and installs static
liblzma using CMake. It publishes the platform manifest only if all of these
steps succeed and PE/COFF checks pass. Keep its numbered logs and
`sdk-preparation-receipt.json` on failure. No manifest is manufactured from
a failed build. The source recipe is intentionally native Release only;
Debug and other configurations need separately prepared SDKs, and foreign
architecture SDKs require compatible hardware or an independently validated
cross-build workflow. For failed attempts use a fresh SDK root; existing
SDKs and files will not be overwritten.

After SDK preparation succeeds, choose ARM64 / Release in Visual Studio
or run:

```powershell
python tools/windows_vs2022.py --platform ARM64 --configuration Release --action rebuild
```

The most recent receipt is at
`build/windows-vs2022/ARM64/Release/auto/windows-build-receipt.json`.
An architecture-checked SDK by itself is not proof that the interpreter
compiles, links, runs or passes tests.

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
accepts `--manifest` and `--toolset auto|v143|v145|ClangCL`. The build directory is
`build/windows-vs2022/<VS platform>/<configuration>/<requested mode>/`;
its generated solution is `CMotiveInterpreter.sln` or `.slnx`. Separate modes and
configurations prevent accidental EXZ image or DLL mixing. If the bound SDK,
Visual Studio instance, toolset or host mode changes, retain/move the old tree aside and use a fresh
one. The runner prepares an SDK from pinned sources on eligible native
Release/MSVC builds if its manifest is missing; it never downloads a prebuilt SDK.

CMake presets are also available for both IDE generations and all 16 platform/configuration pairs,
with a runnable/core preset and a compile-only/core preset for each. They are
lower-level tools: explicitly set the architecture-matched environment
variables `CMOTIVE_PARROT_SOURCE`, `CMOTIVE_PARROT_LIBRARY`,
`CMOTIVE_PARROT_RUNTIME`, `CMOTIVE_LZMA_INCLUDE`,
`CMOTIVE_LZMA_LIBRARY`, `CMOTIVE_LZMA_RUNTIME`, and
`CMOTIVE_LZMA_STATIC`. Use the driver for PE/COFF checks and host verification.
Example: `cmake --preset windows-vs2022-arm64-debug-compile-only`, then
`cmake --build --preset windows-vs2022-arm64-debug-compile-only`.
For VS 2026 (CMake 4.2+), use `windows-vs2026-arm64-debug-compile-only` instead; these explicit presets request v145 and require its matching architecture component. Use the launcher or explicit v143 if only legacy ARM tools are available. Preset build trees are restricted to their chosen configuration.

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

### Experimental binary80 (opt-in, not production-qualified)

Use `build-windows.bat --platform ARM64 --configuration Release --experimental-portable-ldouble`
or set the local MSBuild property `CMotivePortableLdouble=true` for the
solution. The separate `portable-binary80` build directory records the
effective CMake profile, requires the host/VM experimental tests for runnable
builds, and cannot be confused with the default profile. All matching native
compiler and SDK prerequisites still apply; compile-only targets are not
runnable. See BUILDING.md for supported and intentionally unsupported math.


## P2-162 Windows runtime initialization and socket candidate

Every target-native Windows CMake installation includes **the same checked-in**
`windows/runtime/initialize-runtime.bat`, `run-sample.bat`, and
`test-numbered-examples.bat`, the target image builder, sample sources and
optional runtime DLLs. The native build driver executes the installed
initializer and sample and checks their exit status/contents before completing.
The initializer uses Windows PowerShell and ordinal whole-line equality, not
FINDSTR line-ending interpretation; a failed stage never publishes a success
stamp. In the installed (receipt stage) directory run:

    .\initialize-runtime.bat
    .\run-sample.bat
    .\test-numbered-examples.bat

The last command uses Python. The initializer needs only Windows PowerShell
and the target runtime. No Visual Studio is required merely to initialize an
already-built distribution.

The managed socket host service now implements Windows TCP/UDP IPv4/IPv6
via Winsock2 (ordinary OS permissions still apply to raw/ICMP). This is
independent of the private protocol provider profile. Socket errors return
the operating-system Winsock error code via LastError, not a Unix errno.
The native socket regression uses actual local peers and is mandatory on
Windows and Unix. Windows-native qualification is still outstanding.

MSVC and Windows ARM64 do not supply the qualified little-endian native x87
binary80 ABI. For the numbered `017_floating_types.CMOT` case, use the
explicit experimental canonical binary80 profile:

    .\build-windows-portable-binary80.bat --platform ARM64 --configuration Release --toolset auto --action rebuild

or `--experimental-portable-ldouble` with build-windows.bat. The standard
platform-default build remains unchanged; neither experimental precision nor
this development socket candidate is promoted as production-qualified. The
full private provider profile remains unavailable on Windows.
