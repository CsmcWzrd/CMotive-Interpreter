# P2-141 — native Linux ARM64 provider source-build candidate

This is the complete P2-135 source with a dual-native-target Linux SDK recipe.
The previously retained exact P2-135 / P2-137 qualification remains valid only
for P2-135. This candidate does not inherit it. Its native ARM64 execution is
not yet qualified; no Windows or Linux ARM64 binary is included here.

## Native ARM64 Linux (including Snapdragon X hardware with a compatible Linux installation)

Use an actual AArch64 OS and native Python, C/C++ toolchain, CMake + adjacent CTest,
make, Perl, pkg-config, readelf, and the pinned offline archives already in this
source. Extract the P2-142 native binary build kit for the matching XZ source and
packaging helper.

```bash
./build-unix.bash --arch arm64 --configuration Release --profile full \
  --native-provider-build-tools --offline --jobs 4 \
  --xz-archive /absolute/path/xz-5.8.5.tar.bz2 \
  --xz-sha256 68510a9bfaf7ab6b76d2020dcbe1500d8d242b2f5fcb1402e18d31e3b8b58273
```

The native launcher first compiles and runs a matching C probe, builds XZ and
Parrot, stages a private dependency source checkout, checks the native C/C++
compiler outputs, prepares native CMake/CTest and builds pinned patchelf from
source. It then builds every pinned provider and performs the provider tests
and before/after relocation probes. The actual ELF class, machine, byte order
and loader profile must match the host at SDK publication and verification.
An x64 SDK or changed-source SDK is rejected; the x64 wheel is not executed on
AArch64. A source-build failure is fatal, not an implicit core fallback.

Linux x64 default source preparation still uses the locked x64 wheels. The
explicit native-tools option can be used on x64 too. Because recipe hashes have
changed, earlier SDK recovery archives cannot be reused with this candidate.

Native Windows x64/ARM64 continues to use the existing Windows .sln and .bat
files; the Windows profile remains core only. The P2-142 kit automates native
Release packaging and verifies machine headers, installed execution and static
Windows imports or Linux loader closure. The unsupported older ARM32 Linux
full source recipe and cross-platform strict peer tooling remain separate gates.
