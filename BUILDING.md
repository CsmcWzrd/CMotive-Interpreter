# CMotive-Interpreter: CMake build launchers

These are the native build entry points for the development source package.
No global install or silent SDK substitution is performed. A missing native
Windows Release SDK triggers private source preparation, downloading only the
pinned XZ release when needed (opt out with --offline or --no-auto-sdk). Unix
launchers also prepare a private static liblzma SDK from the same pin by default.
Builds and receipts do not establish production qualification.

## Windows (Intel/AMD and Snapdragon)

Install VS 2022 or VS 2026 Desktop development with C++ and the Windows SDK. Select the target compiler components (Win32, x64, ARM, ARM64), Python 3.10+, CMake/CTest (3.21+ for VS 2022; 4.2+ for VS 2026) and Windows Perl. Auto toolset selection uses the confirmed installed MSVC family, normally v143 on VS 2022 and v145 on VS 2026. Explicit v143 on VS 2026 requires its installed compatibility tools. A matching VS Developer Command Prompt is
recommended; the native SDK bootstrap also attempts to initialize an installed
VS 2022 or VS 2026 from a fresh PowerShell. It also discovers the complete bundled CMake/CTest pair in an initialized VS developer prompt when present; a runnable build checks both tools before building. The batch file uses
the same checked CMake build driver as the solution; it detects the **native
Windows OS architecture**, not the Python process architecture.

```bat
build-windows.bat
build-windows.bat --platform ARM64 --configuration Release
build-windows.bat --platform x86 --configuration Debug
build-windows.bat --platform x64 --configuration Release --mode runnable
build-windows.bat --platform ARM32 --configuration Release --mode compile-only
build-windows.bat --platform all --configuration Release
build-windows.bat --platform all --configuration all
```

Default configuration is Release, platform is auto (native OS architecture).
In auto mode only a native target is run, tested and staged. Foreign targets
compile/link only; their required command images and standard libraries are
not generated, and no runnable distribution is installed. Explicit runnable
mode may attempt supported emulation; actual execution and the SDK are required.
The matrix attempts every requested pair and returns nonzero if any fails.
`--action configure|build|rebuild|clean`, `--toolset auto|v143|v145|ClangCL`, `--jobs N`
and single-target `--manifest PATH` are also available.
The launcher is **core-only on Windows**. `--profile full` fails rather than
silently disabling unfinished network/provider capabilities.

### First build on a fresh Windows ARM64 (or native x86/x64) system

Use the same command without manually creating a manifest:

```powershell
.\build-windows.bat --platform ARM64 --configuration Release
```

If the SDK manifest is missing and the target is native Release/MSVC, the
driver initializes matching VS tools when needed, checks Perl/CMake/CTest,
obtains XZ Utils 5.8.5 from its fixed official release URL, verifies its SHA-256,
and builds patched Parrot plus static liblzma in a fresh user-local SDK
directory. It registers the manifest only after actual PE/COFF and architecture
checks. Existing manifests are never silently replaced. Logs are printed and
retained; a failed initial build can be retried in a fresh SDK directory.
Windows ARM64 native compilation remains untested in the authoring environment.

For offline preparation download the official release file
[xz-5.8.5.tar.bz2](https://github.com/tukaani-project/xz/releases/download/v5.8.5/xz-5.8.5.tar.bz2)
and place it in `vendor/` (or the downloaded-source cache under
`build/windows-sdk-downloads/`), preserving the filename. The pinned SHA-256 is
`68510a9bfaf7ab6b76d2020dcbe1500d8d242b2f5fcb1402e18d31e3b8b58273`.

```powershell
.\build-windows.bat --platform ARM64 --configuration Release --offline
```

Use `--no-auto-sdk` to require a previously registered manifest. For a
user-specified XZ release and SDK root, retain the explicit recipe in the
matching VS Developer Command Prompt:

```bat
build-windows.bat --platform ARM64 --configuration Release --prepare-sdk --sdk-root C:\CMotiveSDK\ARM64-Release --xz-archive "C:\Downloads\xz-5.8.5.tar.bz2" --xz-sha256 68510a9bfaf7ab6b76d2020dcbe1500d8d242b2f5fcb1402e18d31e3b8b58273
```

The root must be fresh, writable and without spaces. Register matching SDKs
for other configurations or foreign targets; the automatic build is native
Release/MSVC only. The existing core-only and compile-only scope is unchanged.
Matrix logs: `build/unified-windows/run-*/build-receipt.json`.
Individual builds: `build/windows-vs2022/<platform>/<configuration>/<mode>/` (historical path name retained for both IDE releases). The receipt records the actual generator, installation, MSVC and toolset. Move an incompatible existing configured tree aside without deleting its receipts.

## Linux, Unix and macOS (native shell / native compiler)

Install Bash, Python 3.12+ for the full offline provider build (3.10+ for the
launcher and existing SDKs), CMake 3.21+/CTest, a C11 compiler and native
make/Perl. Linux x86-64 full builds additionally
need the pinned provider prerequisites listed in `3rd_party/README.md`.
Use a native terminal, not a translated macOS shell for a different target.

```bash
./build-unix.bash
./build-unix.bash --arch x64 --configuration Release
./build-unix.bash --arch arm64 --profile core
./build-unix.bash --arch arm32 --profile core
./build-unix.bash --arch x86 --profile core
./build-unix.bash --profile full --jobs 4
```

The native compiler executes an architecture/pointer-width probe before any
dependencies. A foreign target is refused rather than cross-executed. The
launcher accepts x86/i686, x64/amd64/x86_64, arm32/armv7l and arm64/aarch64.
Automatic full mode is Linux x64, or Linux with an explicitly supplied full
SDK. On other Unix-like hosts the default is explicitly announced **core**.
An explicit full request is never downgraded. The pinned provider source
recipe is currently Linux x64-specific; Linux ARM/x86 needs a separately built
and verified network SDK for a full request. macOS/BSD/Solaris core attempts
require actual native SDKs and have not been verified here.

By default Parrot is extracted from the SHA-pinned archive, patched, configured
with a 64-bit integer and binary64 float, and built in a fresh private run folder.
To reuse a configured SDK, specify both the source/header tree and shared library:

```bash
./build-unix.bash --profile full \
  --parrot-source /path/to/configured/parrot-master \
  --parrot-library /path/to/libparrot.so.8.2.0 \
  --network-prefix /path/to/verified/private/network/sdk
```

The default Unix build obtains XZ Utils 5.8.5 from the same fixed source URL
and SHA-256 specified above, then builds a private static liblzma using the
selected native compiler and CMake. It compiles and executes a version/ABI
probe to verify the built library and headers before starting Parrot. The
receipt records the archive and static-library digests and observed library
version. No global changes or prebuilt binaries are needed for XZ. A failed
download, hash check, build or probe does not fall back to another SDK.

For an offline build put the verified archive under `vendor/` or the Unix
cache `build/unix-sdk-downloads/` and use:

```bash
./build-unix.bash --offline --arch arm64 --profile core
```

For macOS use the default private static SDK, an explicit static SDK or the
matched dylib with `--lzma-runtime`. On any supported Unix architecture an
independently verified XZ source archive can be provided instead:

```bash
./build-unix.bash --arch arm64 --profile core \
  --xz-archive /path/to/xz-source.tar.xz --xz-sha256 VERIFIED_SHA256
```

Alternatively use `--lzma-include DIR --lzma-library FILE --lzma-static` for a
native static archive. To use previously installed liblzma development headers
and library on Linux/other non-macOS Unix hosts rather than fetching the pinned
source, explicitly pass `--system-lzma`. This cannot be combined with explicit
SDK inputs or the diagnostic shim. `--allow-linux-lzma-abi-shim` explicitly opts
into the existing diagnostic ABI shim (not production SDK qualification). The
portable native qualification producer and independent evidence validator reject
builds with this option enabled, an effective shim enabled, or missing shim
state. Configure a real liblzma SDK with the option OFF before qualification.
This rejection rule does not itself establish pinned XZ source provenance. Use
`--cc clang`, `--make gmake` or `--generator Ninja` as needed.

The automatic Unix XZ path is candidate functionality; native macOS, BSD and
ARM qualification and the real pinned upstream source build must still be
performed. The full provider limitation above is unchanged.

For a fresh Linux x64 full build including the independently built Apache
server and module, use `./build-unix.bash --profile full --with-apache`.
For an experimental fresh Linux x64 full provider build using native
CMake/CTest and source-built patchelf rather than locked x64 build-tool wheels,
add `--native-provider-build-tools`. See `3rd_party/README.md` for standalone
native tool preparation. Apache retains its separate x64 tool recipe; no
non-x64 full-provider qualification is implied.

That additional pinned-source recipe requires its own prerequisites and is
not executed on other operating systems or with a prebuilt network prefix.
It produces a stage under the same run directory; see `apache/README.md` for
configuration and integration testing.

A fresh Unix run builds the compiler, VM, both command images, all three
standard library EXZ archives, native component tests and a private install
tree. It runs CTest with no-tests=error and verifies staged artifact presence
and both installed commands, then compiles an installed-library example and checks the exact VM output. Logs, receipts, CMake cache, and stage are under
`build/unified-unix/<OS>/<arch>/<configuration>/<profile>/run-*/`.
This is deliberately different from full native relocation qualification.

### Extended precision native storage (P2-46 candidate)

The managed extended-number payload remains exactly 16 bytes: ten little-endian x87 binary80 encoding bytes and six zero padding bytes. A native compiler with the same real binary80 representation can use a 12-byte i386 ABI or a 16-byte ABI. The runtime and native host probe check the mantissa/exponent characteristics, endian order, and actual object bytes for one and negative zero. Neither binary64 (e.g. MSVC long double) nor binary128 qualifies. This candidate does not establish native Windows, ARM, Unix, or macOS execution, and does not implement the software binary80 backend needed on other numeric profiles.

### P2-48 secure transport portability candidate

TLS/QUIC uses per-socket SO_NOSIGPIPE on systems exposing it, including Darwin; the socket must be configured before passing it to OpenSSL. Linux retains the thread-local signal guard. Monotonic clock failures and unrepresentable event timer durations fail closed. This does not enable an unverified provider SDK on macOS, Unix or Windows; those native builds, loader closure, controlled peer tests and full provider parity remain release gates.

### Indexed IMCC compiler candidate (P2-59)

The pinned Parrot patch chain now includes the indexed set_addr label and PCC register-use paths. Existing Parrot SDKs with the older patch chain must be rebuilt; the patch verifier rejects incomplete or mixed source states. The mandatory model test timeout is unchanged. This candidate is not a release qualification.

## Experimental portable binary80 (P2-72)

Native tools and compiler/SDK installation requirements remain unchanged.
Opt in explicitly; the default build retains the platform-default Ldouble
implementation. No build with the experimental option is production-qualified.

```bat
build-windows.bat --platform ARM64 --configuration Release --experimental-portable-ldouble
build-windows.bat --platform all --configuration Release --experimental-portable-ldouble
```

```bash
./build-unix.bash --arch auto --profile core --configuration Release --experimental-portable-ldouble
```

For Visual Studio solution builds set `CMotivePortableLdouble=true` as a
local MSBuild property (for example in a local Directory.Build.props or
`msbuild CMotive-Interpreter.sln /p:Platform=ARM64 /p:Configuration=Release /p:CMotivePortableLdouble=true`).
The default remains false. Experimental build, IDE output and receipt paths
are isolated under `portable-binary80`. The driver records the actual
CMake profile and requires the experimental host and VM tests plus installed
consumer smoke when target execution is possible. Cross-target compile-only
is still not runnable qualification.

Portable arithmetic, formatting, exact sqrt/cbrt/hypot, fused operations, rounding,
remainder and adjacent values are available in the experimental path.
`exp2l` handles integer arguments and special values and now certifies general
fractional RNE results by outward-rounded fixed-point exponential-series
intervals, a certified 1024-bit ln(2) constant, and final direct subnormal
rounding. A fractional result raises inexact; a tiny inexact result raises
underflow/range, and overflow raises range. Unresolved intervals fail closed.
`log2l` handles exact
powers of two and special values, and now computes certified round-to-nearest-even
results for non-powers by outward-rounded integer squaring intervals, refining
160/256/512/1024 fractional bits. An unresolved interval fails explicitly,
never returning an uncertified approximation. Full-domain exhaustiveness and
other transcendental functions remain unqualified. Non-RNE is rejected.
Candidate portable `logl` multiplies the unrounded magnitude interval for
log2 by outward bounds on ln(2), and certifies one final RNE binary80
rounding. One is exact; other positive finite arguments raise inexact;
signed zeros map to divide-by-zero/range, negatives to invalid/domain.
Bounded refinement fails closed. This candidate has standalone algebra,
host incremental relink and interpreted smoke evidence; full CMake and
native qualification are separate, outstanding gates.
Candidate portable `log10l` uses an unrounded log2 magnitude interval and
certified outward bounds on log10(2), with one final RNE rounding. It
recognizes every exactly representable positive power of 10 (10^0 through
10^27); other positive finite arguments raise inexact. Signed zeros,
negative arguments, NaNs and infinity follow the same contract as logl.
Unresolved bounded intervals fail closed; this isolated candidate requires
full CMake and native integration before promotion.
Candidate portable `expl` certifies the exponent floor using outward
bounds on log2(e), subtracts k*ln(2) from the original exact dyadic input,
and evaluates a positive residual interval with a single final rounding
including the subnormal boundary. Finite nonzero input always raises
inexact; overflow/underflow map to range. This bounded development
candidate fails closed and requires clean integration.
Candidate portable `log1pl` forms the full exact dyadic numerator of
1+x (not a rounded binary80 addition), generates outward normalized
mantissa bounds and uses certified single-RNE logarithm rounding. Tiny
inputs use an analytically proven nearest interval, preserving signed zero
and subnormals plus explicit inexact/underflow. Invalid domain and pole
status follow log(1+x). Clean integration and full-domain resolution
remain mandatory; bounded inability to resolve fails closed.
Portable `hypotl` uses an exact integer squared sum and one nearest-even
rounding, preserves infinity precedence over quiet NaNs, and reports inexact,
overflow or tininess-after-rounding underflow without intermediate range loss.
The software status contract uses tininess after rounding, canonical generated
quiet NaNs, deterministic signed-zero min/max, sticky host exception flags,
and explicit domain/range mapping for supported math; full libc parity and
provider/native target qualification remain open. 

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


Candidate portable expm1l subtracts one from certified unrounded residual exponential bounds, not from a rounded binary80 exp result. Tiny inputs preserve signed values with inexact and after-rounding underflow, and finite negative saturation to -1 raises only inexact. Bounded 160/256/512/1024-bit RNE certification fails closed. Full-domain resolution, non-RNE and native platform qualification remain outstanding.

Candidate portable `tanhl` forms an outward interval for `(exp(2|x|)-1)/(exp(2|x|)+1)` without rounding its exponential or ratio until final binary80 RNE. Tiny signed inputs and finite saturation are handled analytically with after-rounding underflow; the 160/256/512/1024-bit refinement fails closed if undecidable. Other rounding modes, full-domain certification and native ABI qualification remain outstanding.

Candidate portable `sinhl`/`coshl` evaluate the unrounded exponential and its outward reciprocal correction at a common scale before final binary80 RNE, retaining the additional valid exponent when exp itself would overflow. Signed tiny sinh, cosh near one, signed infinity and after-rounding underflow/overflow statuses are analytic; bounded refinement fails closed. Full-domain/non-RNE/native parity remains outstanding.

### Experimental portable inverse hyperbolic tangent

Bounded integer-interval RNE atanh uses exact dyadic 1+|x| and 1-|x| numerators, unrounded log2 magnitude intervals and a single final rounding after multiplication by ln(2)/2. It fails closed on unresolved intervals; full-domain resolution, other rounding modes, ABI parity and native platform qualification remain incomplete.
The language-level Sys::MathExtended wrapper and host-intrinsic registry expose atanhl and MathExtended.atanh; the native binary80 path uses atanhl from libc.

### Experimental portable inverse tangent

Bounded RNE atan uses exact dyadic argument reduction, outward alternating series and a certified 1024-bit pi/4 constant independently verified from two identities. Signed zero, NaN payloads, infinities, tiny/subnormal values, midpoint behavior and quadrant reduction are covered by the interval oracle. Fail closed if unresolved; no full-domain, non-RNE or native platform qualification is claimed.

### Experimental portable two-argument inverse tangent

Bounded RNE atan2(y,x) preserves exact dyadic ratios, including signed zero, infinities, NaN payloads, all quadrants and subnormal rounding with strict open endpoints. The interval series avoids a rounded division or atan intermediate. No full-domain, non-RNE or native platform qualification is claimed; unresolved enclosures fail closed.

### Experimental portable asin and acos

Bounded RNE asin/acos use outward integer-restoring square-root intervals for 1-x*x, exact dyadic inputs and interval inverse tangent; no rounded division or binary80 square root precedes the final rounding. Domain errors, endpoints, NaN, signed zero, subnormals and the 1/sqrt(2) switching boundary have independent rational vectors. No full-domain, non-RNE or native platform qualification is claimed; unresolved enclosures fail closed.

### Experimental portable circular trigonometry (P2-127 candidate)

The opt-in portable binary80 implementation now includes bounded RNE
`sinl`, `cosl` and `tanl` using certified large-argument reduction, outward
fixed-point intervals and a single final binary80 rounding. Unsupported
or uncertain arguments fail closed; no host `double` fallback is permitted.
Run `python3 tests/generate_extended80_trig.py --check` to independently
certify the embedded reciprocal table and replay the exact wire oracles.
See P2-127-README.md and P2-127-STATUS.json for executed scope and remaining
qualification requirements. Native Windows/ARM/Unix/macOS and full provider
qualification remain separate gates.

### Experimental portable power (P2-129 candidate)

`powl` now uses a certified bounded portable binary80 RNE implementation.
Exact dyadic roots, powers and rounding boundaries use integer
factorization; other supported cases multiply unrounded logarithm
intervals by the exact exponent before an outward residual exponential.
Uncertain arguments fail closed rather than substituting host double or a
rounded intermediate. Replay the independent references using
`python3 tests/generate_extended80_pow.py --check`. See
P2-129-README.md and P2-129-STATUS.json for actual executed scope.

### Experimental portable error function (P2-133 candidate)

`erfl` computes outward fixed-point bounds on the integrated Gaussian
series using exact dyadic inputs and a certified reciprocal-square-root
constant. Signed zeros and infinities are exact; finite saturation
requires a proven tail bound. Subnormal results round once, and finite
inexactness is proved by separation from the encoded result. The bounded
160/256/512/1024-bit RNE path fails closed on unresolved cases. Replay the
independent integer reference: `python3 tests/generate_extended80_erf.py --check`.
`erfcl`, `tgammal`, and `lgammal`, non-RNE and complete native platform
qualification remain outstanding. This is a development candidate.

### Experimental portable complementary error function (P2-135 candidate)

`erfcl` uses the shared unrounded central Gaussian interval for |x|<8;
the large positive tail uses exact dyadic x*x, certified unrounded residual
exponential bounds, and integration-by-parts bounds on the relative positive
Gaussian tail. Negative saturation, tiny inputs, special values, subnormal
rounding and underflow are handled explicitly. Both endpoints must round
to the same binary80 result; finite inexactness is certified. No host-double
fallback is used. The finite precision and asymptotic truncation may fail
closed on undecidable inputs. Replay:
`python3 tests/generate_extended80_erfc.py --check`. Non-RNE and full-domain
proof remain pending, as do `tgammal`, `lgammal` and native parity.


### Windows P2-162 numbered-example compatibility candidate

Use `build-windows-portable-binary80.bat` with the ordinary Windows options to
explicitly select experimental exact portable binary80 instead of mapping
Ldouble to binary64. Windows low-level Winsock TCP/UDP services are separate
from the disabled private provider profile. Installed Windows runtime
initialization scripts come from `windows/runtime/` and are tested by the
native build driver. See `windows/README.md` for the complete procedure.
