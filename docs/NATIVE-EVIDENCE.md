# Retained native qualification evidence

`tools/qualify_native.py` produces schema 2 evidence for an actual native CMake
build, installed command execution, relocation, and the required language and
standard-library suites. `tools/native_evidence.py` verifies the retained files
and results. A receipt containing only a successful status cannot qualify a
platform.

This path addresses a limitation of the earlier runner: its temporary
installation disappeared after execution, so a later reviewer could not verify
the exact tested artifacts. The new runner retains its installations and test
snapshot under `build/native-<system>-<architecture>-<unique-run>/`.

## Linux system dependencies and diagnostic runtimes

The Linux loader audit permits only its explicit system ABI list. Besides the
base C/C++ runtime and `liblzma.so.5`, that list includes the optional
`libcrypt.so.1` dependency inherited by Parrot's link configuration. On the
recorded GCC 14 host, ordinary links use `--as-needed`; sanitizer links omit
that default and retain Parrot's otherwise unused `-lcrypt` dependency. The
observed system library is libxcrypt, distinct from the private OpenSSL
`libcrypto.so.3` provider.

The audit still rejects external resolution of all private protocol, crypto,
compression and database providers. It does not permit another `libcrypt`
SONAME by pattern. Diagnostic sanitizer libraries are a separate explicit input:
the compiler selects their canonical paths and the audit verifies their exact
hashes and supported SONAMEs. The ordinary production audit does not enable
that diagnostic exception from environment variables.

## Current qualification boundary

The execution host is Linux x86_64. The historical 0.6 CLI prerequisite check
produced **BLOCKED**, exit 1, because CMake/CTest were unavailable, with zero
build or product-test commands executed. That receipt remains at
`evidence/qualification-preflight-06-native-installation.json`.

The 0.8 dependency packet supplies pinned CMake/CTest tools, enabling an actual
native installation run. Its current result is recorded in
`evidence/native-Linux-x86_64-installation.json` and validated by the production
gate. A RUNNING receipt, successful configuration, or available tool is not a
completed qualification. No foreign-platform execution is inferred from the
Linux result.

The independent leak preflight is also blocked. Both a clean program and a
deliberate 123-byte leak fail LeakSanitizer thread attachment with `errno 1`.
Standalone LSan and ASan/UBSan with leak detection enabled produce the same
restriction. This path does not suppress or reclassify that limitation.

The current numeric backend requires true little-endian x87 binary80 values
in 16-byte C `long double` storage: a 64-bit significand and the x87 exponent
range. The compiled host probe checks this profile as well as pointer width,
eight-bit bytes and 64-bit Parrot integer/float storage. An unsupported MSVC or
ARM numeric layout remains a blocker. A future portable binary80 backend would
need its own implementation, semantic tests and updated qualification profile;
substituting `Double` or skipping extended-precision tests does not qualify it.

The verifier currently accepts thin ELF, PE and Mach-O object headers for
their matching target. Universal Mach-O packages need additional qualification
work; this receipt does not establish execution of every slice of a universal
binary.

## Invocation on an actual native host

First configure the project with that host's compiler, native liblzma SDK and
native Parrot SDK containing every pinned patch. The supplied CMake presets
describe the intended configurations. For example, on a native Linux host with
the prerequisites installed:

```sh
cmake --preset linux-native
python3 tools/qualify_native.py \
  --build-dir build/native/linux-native \
  --configuration Release
```

Use the corresponding native preset and build directory on Windows or macOS.
An existing cross-compilation configuration is rejected even when its binary
format is otherwise recognized. The CMake target OS, generator architecture,
processor and pointer width must agree with the running host and the separately
compiled and executed host probe.

The default receipt is:

```text
evidence/native-<system>-<architecture>-installation.json
```

The internal system identifiers are `Linux`, `Windows` and `Darwin`; normalized
architectures include `x86_64`, `aarch64`, `arm` and `x86`. User-facing release
matrix labels can map these identifiers to names such as macOS or arm64. The
mapping does not change the required execution evidence.

The mandatory release matrix covers ten targets: Linux x86, x86_64, ARM32 and
ARM64; Windows x86, x86_64, ARM32 and ARM64; macOS Intel x86_64 and Apple
Silicon ARM64. Each target needs its own retained native receipt. On Windows,
the OS architecture is measured independently via the native machine API;
the executing process must agree with it. An emulated process cannot qualify
a different native Windows host. Unix variants outside Linux and macOS remain
unqualified and are not covered by this ten-target promotion matrix.

The runner writes RUNNING atomically before checking prerequisites, then writes
PASS, FAIL or BLOCKED. It returns zero only for a completed PASS. An interrupted
or incomplete run cannot inherit an earlier successful receipt.

## What is retained

Each run preserves the following independently verifiable material:

| Material | Retained evidence |
|---|---|
| Source and test inputs | A source snapshot containing implementation files, build tools, test sources and fixtures, standard-library sources, examples, licenses and pinned vendor inputs; each input has a SHA-256 digest |
| External SDK and test peers | The complete private source-built SDK and independent protocol-peer package tree, pinned source/tool archives and build recipes, each bound to its recorded identity |
| Native build configuration | CMake cache, generated native configuration, actual native fixture manifest, CTest XML, and compile commands when the generator produces them |
| Parrot SDK proof | The configured header and every final pinned patch target, with the current patch-manifest identity |
| Execution tools | Copies and identities of the actual CMake, CTest and Python executables used by the runner |
| Host probe | Its fixed C source, compiled native binary, raw execution output and measured host/numeric metadata |
| Installations | The original installation and a separate byte-identical installation in a Unicode path |
| Native test artifacts | Actual command binaries, Parrot runtime, shared dependencies, bytecode command images, freshly compiled libraries and native EXZ/preprocessor fixtures |
| Command scenarios | Source files and outputs for suffix handling, markers, library refusal/linking and direct command-image execution |
| Image reproducibility | Two retained command-image rebuild directories, compared with the installed images |
| Execution logs | Distinct raw stdout and stderr logs for each required command, including expected-error commands |
| Suite results | Raw logs and structured results where the suite supplies them; all are bound to the required scripts and native artifact identities |

The source snapshot excludes existing binaries, generated EXZ/PBC products,
configured vendor SDK/build trees, previous test evidence, generated test
outputs and caches. Documentation that is not a build or test input is also
excluded. Those exclusions are explicit schema fields and cannot be expanded
silently in a qualifying receipt.

The runtime and libraries staged into the test snapshot come from this native
installation. Command images are rebuilt twice with the native image builder;
all three standard libraries are freshly compiled with the native compiler and
compared with their installed counterparts. Existing bytecode from another
host is not used to fill missing native artifacts.

Keep the retained build directory and receipt together. Deleting or editing a
required retained artifact invalidates the evidence; a standalone JSON receipt
is insufficient for later promotion.

## Explicit native test bindings

Tests often compute their project root from their own source path. The runner
therefore executes them from a retained source snapshot with the normal
`src`, `tests`, `tools`, `stdlib`, `bin`, `lib` and `libexec` layout.

`CMOTIVE_NATIVE_ARTIFACT_MANIFEST` names that snapshot's
`native-artifacts.json`. Its format is separate from the outer receipt:

```json
{
  "format": 1,
  "scope": "native-test-artifacts",
  "host": {
    "system": "Windows",
    "machine": "AMD64",
    "architecture": "x86_64",
    "pointer_bytes": 8
  },
  "artifacts": {
    "compiler": {
      "path": "bin/CMotiveBCC.exe",
      "sha256": "<measured SHA-256>"
    }
  }
}
```

This shortened example is illustrative and is not a valid complete manifest or
a Windows execution claim. The required roles are `compiler`, `vm`,
`image_builder`, `parrot_runtime`, `compiler_image`, `vm_image`, `stdlib_core`,
`stdlib_sys`, `stdlib_stl`, `fixture_preprocessor` and `fixture_exz`.
Additional native shared dependencies use `runtime_dependency_` roles.

All paths are normalized POSIX-relative paths inside the snapshot; the files
retain their actual `.exe`, DLL, dylib or ELF names. Native object headers must
match the declared and executing host. Each file's measured digest is verified.
Neither a renamed Linux library nor a placeholder file supplies a missing
Windows or macOS artifact.

`tests/native_tools.py` resolves these bindings and rejects conflicting command
overrides. The runner also supplies the existing `CMOTIVE_BCC`, `CMOTIVE_VM`,
`CMOTIVE_TEST_BCC`, `CMOTIVE_TEST_COMPILER` and `CMOTIVE_TEST_VM` variables with
the same actual native paths. `tests/evidence_helpers.py` records the native
manifest and actual artifact identities in each supported inner suite receipt.
It does not replace a global release-gate function or alter test assertions.

CMake supplies the actual shared fixture paths through
`native-fixtures.json`. The EXZ fixture exports its own deallocation function
so that the allocating runtime also frees returned storage. The manifest
allows the native loader to locate the recorded DLL/dylib dependencies.

## Required execution and verification

The current enabled network/backend profile requires 90 distinct command
records and all 41 required suites: 47 base commands, one command for each
required suite, and two private-provider probe commands. The verifier derives
this inventory from `BASE_COMMANDS` and `SUITES` in `tools/native_evidence.py`,
with the private-runtime commands added when the external profile is enabled.
These counts describe the current required workload; they do not claim that
it has executed or passed. Changes to the declared inventory change the
required workload rather than grandfathering an earlier receipt. It includes:

- Native configure, build, CTest and installation, plus the compiled host probe.
- Original and relocated command versions, all eight source-extension forms,
  nonzero program status, exact marker rejection and preservation of existing
  output.
- Library execution refusal, separately linked execution, inspection,
  verification, direct bytecode command images and missing/damaged image
  rejection without a fallback parser.
- Compiler semantics, preprocessor and EXZ tests, independent numeric oracles,
  original source replays and the original example inventory.
- Tool images, language completion, formal main arguments, current class-value
  arrays, legacy compatibility and independent array models.
- Typed multi-argument output and managed formatting-library suites, including
  native artifact-manifest command resolution. The required CTest set also
  includes the real-PBC `format_bridge` gateway test; skipped execution is rejected.
- The complete scalar/vector standard-library replay, stateful models, Sys,
  generic STL, compatibility and extended-precision suites.
- Pinned patch installer tests and native-evidence validator tests.
- Runtime/exception and sorting diagnostics, provider IMAP evidence and build
  receipt controls, and installed-adapter command bindings.
- HTTP/mail/Telnet, SSH/SNMP, TLS/QUIC, web helpers, crypto/compression, SQLite
  and compiler NonCopyable ownership contracts through the installed commands.
- XML, regular-expression and Unicode services through the installed commands,
  together with their native adapter contracts.

The original example inventory remains explicitly check-only. Its completed
inventory is required, but accepted source files are not counted as executed
programs or proof of runtime parity.

CTest must contain the required native component cases. A missing, disabled,
failed or skipped required case prevents a native PASS. Unittest suites must
execute their complete declared workload with no skipped or expected-failure
result; their recorded count is checked against the retained test source. The
TLS/QUIC native suite has one explicit schema-bound selection: its four ordinary,
ASan/UBSan and interpreted cases. Its separate strict LeakSanitizer case remains
a leak-qualification requirement and is not counted as passed by excluding it
from this native installation run. Other arguments that could select a partial
workload are rejected. Structured suite results must retain their required
input, source and native artifact bindings.

Consequently, a platform-specific fixture that is still unavailable remains a
blocker. For example, the current Windows run cannot count the POSIX FIFO
regression as executed merely because unittest skips it. An actual appropriate
native fixture or equivalent regression must be implemented and qualified.

The portable validator is called as follows:

```python
errors = native_evidence.native_receipt_errors(
    receipt,
    project_root,
    current_source_fingerprint,
    current_test_fingerprint,
    expected_target="Darwin-aarch64",
)
```

An empty error list means the supplied receipt passes these integrity and
completeness checks. It does not constitute remote hardware attestation or
qualify a different source revision. Release evaluation must use the current
source and test fingerprints. Those fingerprints and retained paths use
POSIX-relative spellings so identical input bytes can be compared across hosts.

The `allow_synthetic` parameter exists only for isolated validator unit tests.
The release gate uses its default rejection of synthetic fixtures.

## Independent requirements and observed validation

This native installation receipt does not replace ASan, UBSan, LeakSanitizer or
ThreadSanitizer qualification. The Linux-only component, clean-build and
distribution workflows have explicit separate scopes. Their exclusion from a
foreign-host command runner is not a pass for those requirements. The existing
complete Linux Make qualification remains a separate supported path.

The historical validator's 28 synthetic tests passed, including rejection of changed
sources, native binaries, SDK patch targets, logs, installations, compiler
arguments, probe source, partial workloads, skipped tests and unsupported
numeric profiles. Synthetic files are clearly marked and rejected by the
production validator. The development receipt is
`evidence/iteration-06-native-evidence-validator.json`.

A separate actual Linux manifest smoke test used real ELF commands and runtime
files with actual GCC-built EXZ and preprocessor shared fixtures. It passed the
8 EXZ groups, 13 preprocessor groups, command versions, relocated compile/run
producing 42, and conflicting override rejection. Its receipt is
`evidence/iteration-06-native-binding-smoke.json`. That smoke test exercises the
native manifest and fixture branches; it is **not** a CMake build receipt or a
qualification of Windows, macOS or ARM.
