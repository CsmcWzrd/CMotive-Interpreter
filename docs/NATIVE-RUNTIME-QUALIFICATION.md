# Runtime and native-host qualification

## Established execution scope

Actual execution in this workstream is on Linux x86-64. The supplied Parrot
8.2.0-devel archive is built with eight pinned patches described in
`PARROT-MODIFICATIONS.md`. Optional GMP, libffi, ICU, gettext, OpenGL, readline,
PCRE and zlib integrations are disabled. The normal runtime is separate from
a full ASan/UBSan runtime built from the same pinned sources.

The complete eight-patch Linux profile has current passing aggregate, full-command
ASan/UBSan, standalone TSan and two-clean-build receipts. Their exact identities
and executed scope are recorded in `VERIFICATION.md`. The focused empty-export
and alarm regressions retain their own scope; historical five-patch broad results
do not qualify the final runtime.

The C public embedding fixture checks compilation, separate-module function and
class calls, shared PMC arrays, output preservation, unaligned PBC inputs,
header/profile/version rejection, invalid PIR, runtime exceptions, return and
nonzero exit propagation. The runtime adapter creates complete master VMs with
`PARROT_DESTROY_FLAG` and drains public result state before destruction.

The public-API callback fixture has 187 checks: callback API calls followed
by exit0, exit7, die or normal return, each with ordinary and recovered nested
API-error cases, plus exact empty/nonempty encoded-string exports. It checks
owned export storage, byte preservation and complete encoding terminators, as
well as C return control and correct status/error. The focused seventh-patch
ASan/UBSan PASS is recorded in `evidence/empty-export-after.json`. Command parsing
lives in the actual `.exz` command image; engine work is staged until that image's
VM returns and is destroyed. The embedding design does not depend on recursively
running multiple master VMs.

The extended-number gateway adds 142 checks across 14 real-PBC scenarios.
It preserves the exact value 9,007,199,254,740,993, rejects foreign-owned or
malformed managed values, then verifies successful recovery, exit7 and a new
exception. A recovered nested API error is drained before publishing the
gateway response so it cannot override the enclosing program's later result.

True `Ldouble` currently requires little-endian x87 binary80: an eight-bit byte,
a 64-bit significand, the x87 exponent range, and a 16-byte C `long double`
storage representation. The gateway stores ten value bytes and six zero padding
bytes. Unsupported hosts reject extended operations; they do not alias them to
Double. CTest reports the x87 gateway test as skipped on an unsupported host.
The Linux component runner requires actual successful execution of this test.

The process/path utilities have 43 native checks and four real Unix process
launch cases, covering executable relocation, spaces and Unicode, empty args,
quotes, trailing backslashes, differing cwd, symlink launches and forged argv0.
Windows support uses `GetCommandLineW`/`CommandLineToArgvW` and strict UTF-8
conversion, plus `GetModuleFileNameW` for actual executable location. macOS uses
`_NSGetExecutablePath` and realpath. These implementations still require their
own actual native-host results.

## Whole-runtime instrumentation and lifetime

The instrumented Parrot configuration uses:

```text
-O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined
-fno-sanitize-recover=all
```

These flags apply to the VM, IMCC, shared library and linked C test adapters,
not merely the CMotive boundary. For this conservative-stack VM,
`ASAN_OPTIONS=detect_stack_use_after_return=0` retains real stack roots. In this
execution environment only, `detect_leaks=0` is additionally necessary because
independent LeakSanitizer probes cannot suspend threads under ptrace.
`UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1` makes a finding fail the run.

The permanent lifecycle tests include:

| Regression | Required observation |
| --- | --- |
| `test_parrot_lifetime.c` | 36 create/import/export/destroy cycles; destroy-flag samples after 4/20/36 are equal under allocation counters |
| `test_parrot_bridge_stress.c` | 36 full embedding fixtures, 3,096 checks; post-warmup retained bytes remain equal |
| `test_parrot_lifetime_paths.c` | Valid compile, invalid compile, existing-output failure, exit0, exit7, return and runtime error each repeated 36 times without retained growth |
| `test_parrot_offsets.c` | 49 independent high/low word file-offset checks |
| `test_parrot_random.c` | 10,000 independent RNG checks across boundary seeds and signed/floating outputs |
| `test_parrot_callback.c` | 187 callback/state/error/terminal-return and encoded-string export checks |
| `test_parrot_integer_ops.py` | 1,269 independent modular arithmetic checks across register/in-place/constant variants |
| `test_extended_bridge.c` | 142 checks across 14 exact-number, malformed-value, recovery and subsequent-terminal-result scenarios |
| `test_parrot_alarm.c` | 36 complete public VM lifetimes and 72 actual timer events, single acknowledgement and joined shutdown |

Initial probes demonstrated about 1.13 MB retained per flags0 master VM. Explicit
full destruction alone left 3,767 bytes per invalid PIR compilation until the
IMCC error-path cleanup patch was added. After both corrections, the current
repeated-path fixtures have zero post-warmup growth. This is measured retained
allocation behavior, not a proof of universal leak freedom.

Both independent clean and intentionally leaking probes fail LSan's thread
suspension here. See `evidence/sanitizer-host-probe.json` and the current native
component receipt's probe logs. A leak-check pass is not claimed. The durable
component runner enables LSan for its instrumented component processes on a
host where the clean/intentional-leak probe pair establishes that it works.

## Durable component runner

After building the canonical runtime, run:

```sh
python3 tools/qualify_native_components.py
```

The default run extracts the original ZIP to a fresh build directory, applies
all exact patches, builds the entire Parrot runtime with ASan/UBSan, and builds
and executes ordinary plus instrumented versions of these components:

- EXZ codec and native platform/process utilities.
- Deterministic compiler and preprocessor mutation corpora.
- Real native host-service IO, filesystem, network and synchronization tests.
- Public embedding, complete-lifetime, per-path-lifetime, master-lifetime,
  callback, extended-number gateway, alarm lifecycle, file-offset, RNG and independent integer-opcode fixtures.

`evidence/native-components.json` records the source/test fingerprints, ordinary
and instrumented runtime hashes, compiler commands, logs, binary hashes and
30 component results. The two platform components also run real argv/process
checks. A source/test/runtime change during execution fails the receipt.
A prior PASS is atomically replaced with RUNNING before work starts so an
interrupted run cannot leave an old success in the active receipt slot.

For diagnosis, a previously built instrumented tree can be selected explicitly:

```sh
python3 tools/qualify_native_components.py \
  --sanitizer-parrot build/runtime-qualification-20261208/asan/parrot-master
```

Reuse verifies every patched source hash, recorded sanitizer flags and dynamic
ASan/UBSan symbols; the receipt distinguishes it from a fresh full build.
The ordinary/final aggregate release gate still uses the final frozen project
and command/library artifact identities.

## Complete command/image/library instrumentation

Run `python3 tools/qualify_sanitized_commands.py` after native component
qualification. It reuses that fully instrumented SDK, snapshots all required
sources/tests/examples, compiles every C command, host gateway and engine with
ASan/UBSan, generates both actual bytecode command images and three fresh
stdlib archives, and runs the complete command-image, integration, baseline
compiler, language-completion, formal-main arguments and driver-hardening
suites. Every checked-in `test_sys*.py` suite is included: Sys services,
generic STL, original functional compatibility and true extended arithmetic.
Canonical binaries, images and libraries are never replaced.

The receipt `evidence/sanitized-commands.json` records the full snapshot input
and produced-artifact hashes, per-suite log hashes, runtime identity and
`canonical_inputs_match_snapshot`. A final release gate must require both PASS
and a matching current snapshot; diagnostic success from an earlier snapshot
cannot qualify subsequent source changes. The native component runner must
finish first because it creates the instrumented SDK used by this step.

The first full-path run exposed actual signed-overflow VM arithmetic in Sys
Int64-extreme tests. The fifth runtime patch fixes those operations; the same
instrumented snapshot then passes all 21 Sys and 10 generic STL groups.
The new integer-opcode oracle is also included in both ordinary and full-VM
sanitizer component execution.

## Empty-string sanitizer correction

The later six-patch command run exposed a null-buffer zero-byte `memcpy` in
`Parrot_str_to_encoded_cstring`. The seventh patch guards that copy by the actual
byte length and preserves allocation plus every encoding terminator byte. An
empty value still exports to owned, nonnull storage. The failure remains in
`evidence/sanitized-commands-six-patch-empty-string.json`, with a focused old-VM
reproduction in `evidence/empty-export-before.json`.

The extended public callback fixture checks empty `ascii`, `utf8`, `utf16` and
`ucs4` strings, ordinary ASCII text, multibyte UTF-8 and embedded NUL bytes.
Its first corrected-runtime run used the unsupported name `utf32`; that separate
fixture failure, without a sanitizer finding, is retained as
`evidence/empty-export-encoding-fixture-failure.json`. These encodings are built
into the pinned runtime even with ICU disabled; the registered four-byte name is
`ucs4`.

With that fixture spelling corrected, all 187 checks pass against the fully
ASan/UBSan-instrumented runtime. `evidence/empty-export-after.json` records the
exact runtime, fixture and log hashes. This focused result preserves the earlier
failure evidence and does not substitute for the separate final component,
whole-command, TSan or two-clean-build receipts.

## Debug-array reproducibility correction

The seven-patch clean-build comparison executed all examples successfully but
rejected five of the 11 archive comparisons. Core/Sys payloads and a specialized
STL consumer differed in one byte of their final debug-line word; interface
metadata and executable instruction bytes matched. The preserved failure is
`evidence/seven-patch-before-repro-fix-clean-build-reproducibility.json`.

IMCC reserves one unused debug-line word beyond emitted instructions. Initial
allocation is zeroed, but growth of existing debug storage was not. The eighth
patch zeroes only the newly allocated range after the existing checked allocator
returns. It preserves initialized entries, shrink/equal-size behavior, array
lengths, source mappings and the packfile format. The driver regression repeats
actual compiler processes and compares complete archives; the two clean builds
below establish final reproducibility using fresh eight-patch artifacts.
No previously failed comparison is rewritten as a successful result.

## Two clean offline builds

After the final canonical build and examples are complete, run:

`python3 tools/check_clean_build.py`

The runner copies only C/frontend sources, interpreted standard-library and
example sources, the Makefile, necessary build scripts, and the pinned original
Parrot archive with its exact patches. Both isolated directories start without
an extracted/configured SDK, native binaries, command images or generated EXZs.
Each independently executes the offline bootstrap and the example build/run
script. Loader records must resolve every new command and the new Parrot tool
to that directory's own rebuilt runtime.

The receipt `evidence/clean-build-reproducibility.json` records input, executable,
runtime and log hashes, then compares actual archive bytes across both new
builds and the canonical build. Its scope is both command images, all three
aggregate libraries and all example archives. Native ELF/debug binaries are
identified but are not claimed byte-identical across differing build paths.
Every copied source, canonical artifact and qualification input must remain
unchanged. A RUNNING receipt atomically replaces a prior result before work
starts; an interrupted or failed rebuild cannot leave an old PASS active.

This is an offline build workflow using local archives and system tools. It
does not claim a network-isolated execution environment or results on another
host. Run it only after the final source/test freeze so its identities can be
checked by the release gate.

`tests/test_release_evidence.py` checks the nested component, full-command and
clean-build receipt contracts, including required execution records, matching
runtime identities and rejection of stale or malformed evidence. These checks
validate the evidence rules; the real build and execution receipts remain
necessary to establish that the implementation passed.

## ThreadSanitizer and the alarm correction

The independent synchronized and intentionally racy pthread probes establish
that ThreadSanitizer works on this host: the clean counter completes and the
deliberate race produces a race report with exit66. This availability result is
separate from LeakSanitizer's thread-suspension restriction.

The first complete managed-task TSan run found an actual Parrot alarm-counter
race. The worker wrote `alarm_serial` under `alarm_lock`, while the scheduler's
reader accessed it without synchronization. The retained failure is
`evidence/race-qualification-alarm-before-fix.json`; its complete stack trace
remains in the referenced execution log. The sixth pinned patch reads one
mutex-protected snapshot and uses it consistently for comparison and
acknowledgement. Notification and thread joining remain outside the alarm lock.

The permanent alarm regression reproduces the original race on the five-patch
runtime and passes a fresh corrected TSan runtime over 36 complete interpreter
lifetimes and 72 real alarms. The upstream alarm fixture passes all seven
delivery/timing/sleep assertions. These focused before/after results do not
replace the final full instrumented command and managed-task qualification.

`python3 tools/qualify_race.py` builds the complete pinned runtime with TSan,
verifies its instrumentation, and executes one native host-service component,
six VM components, then instrumented command-image and Sys/STL/task suites.
Run it separately: the aggregate `make qualify` target does not run TSan.
The current `evidence/race-qualification.json` must match the final source,
test, runtime and artifact identities. An intentional-race probe cannot hide
an unexpected component race; findings stop qualification, and no suppression
is used. A passing executed scope is not a proof of universal race freedom or
support for arbitrary native-thread interpreter reentry.

## Broad upstream results and known limits

The ordinary candidate's broad run covered 448 files / 14,444 TAP tests. The retained
five-patch fully instrumented run covered 446 files / 14,277 TAP tests. Both have one environment
failure: the Unix-domain socket case cannot create AF_UNIX sockets (EPERM).
An independent host probe reproduces that restriction. The instrumented run
contains no ASan/UBSan finding in executed tests. The supplied upstream harness
excludes two files under ASan and reports numerous skips/expected TODOs. Those
counts are not successful-assertion counts, and the aggregate harness exit
remains failure because of the blocked socket case. These broad receipts are
historical; no eight-patch broad-suite pass is inferred from them.

A separate minimized upstream Task.wait program reproduces a continuation/Sub
cloning defect. It remains in `evidence/parrot-task-proof.json`. CMotive's
managed tasks avoid that path and use tested scheduler-local scheduling plus
completion polling/yielding. The Sys tests verify interleaving, shared state,
join/detach, callback errors and scheduler-aware locks. They do not establish
arbitrary native-thread interpreter reentry or race freedom. Actual TSan evidence
for the supported owning-interpreter/cooperative-task paths is recorded
separately by the race-qualification runner described above.

Key runtime evidence is in:

| Receipt | Content |
| --- | --- |
| `parrot-upstream-five-patch-sanitizer.json/.log` | Historical five-patch broad instrumented runtime, exact flags/hash and remaining environment failure |
| `parrot-upstream-release-final.json/.log` | Ordinary broad candidate run; later RNG arithmetic fix separately checked by deterministic oracle |
| `parrot-final-runtime-regressions.json` | Instrumented embedding/lifetime/offset/callback regression development run |
| `native-components.json` | Current durable ordinary and full-runtime sanitizer component qualification |
| `extended-gateway-sanitizer.json` | Focused ordinary and fully instrumented 142-check extended-value gateway regression |
| `clean-build-reproducibility.json` | Two fresh source-only rebuilds, own-runtime loader paths and byte-identical EXZ comparison against canonical |
| `seven-patch-before-repro-fix-clean-build-reproducibility.json` | Preserved failed comparison that exposed the uninitialized trailing debug word |
| `race-qualification.json` | Current full TSan detector/component/command/task qualification with exact identities |
| `race-qualification-alarm-before-fix.json` | Preserved five-patch managed-task alarm race with original trace |
| `alarm-synchronization-before.json`, `alarm-synchronization-after.json` | Focused old-runtime race reproduction and corrected alarm/lifecycle/managed-service execution |
| `sanitized-commands-six-patch-empty-string.json`, `empty-export-before.json` | Preserved six-patch command failure and focused null-buffer export reproduction |
| `empty-export-encoding-fixture-failure.json` | Separate unsupported `utf32` fixture-name failure without a sanitizer finding |
| `empty-export-after.json` | Focused seventh-patch ASan/UBSan PASS: 187 public callback and encoded-string export checks using registered `ucs4` |
| `compiler-performance-baseline.json`, `compiler-performance-optimized.json` | Measured array-initializer compilation and byte-identical outputs |
| `parrot-patch-installer.json` | Exact patch installation and rejection tests |
| `native-platform-availability.json`, `native-cmake-availability.json` | Actual available tools and blocked native targets |

## Native Windows, macOS and ARM acceptance

No native pass is recorded for these targets in this environment. CMake and
CTest are also absent here, so the CMake configuration itself has not been
executed locally. Checked-in presets and the Windows script supply concrete
build/test workflows, but a generated project is not execution evidence.

Native CMake builds require the target's own configured Parrot headers and
shared/import library. Configuration read-only verifies all final pinned source targets and rejects a mismatched Parrot version,
pointer width, integer width or Float width. On Windows supply both the actual
`.lib` and `.dll`, a native liblzma SDK/DLL (or explicit static SDK), and the
VS 2022 x64 developer environment. On macOS supply the native dylib and liblzma
SDK; shared dylibs are staged with relative install IDs/RPATH. CMake compiles
fresh command images and all three aggregate stdlib archives using the just-
built bytecode compiler instead of copying possibly stale source-tree EXZs.

Example native commands are:

```sh
cmake --preset linux-native
cmake --build --preset linux-native
ctest --preset linux-native
python3 tools/qualify_native.py --build-dir build/native/linux-native
```

Use `macos-native` or `windows-vs2022-x64` on the corresponding actual host,
setting the documented SDK environment variables in `CMakePresets.json`.
`tools/build_native.ps1` provides the explicit VS 2022 x64 build wrapper. When
configuring a Windows Parrot SDK, use a 64-bit INTVAL type such as supported
`long long`/`__int64` and binary64 Float; the CMake width check is authoritative
rather than assuming Windows `long` is 64 bits.

`tools/qualify_native.py` builds, runs CTest, installs to a temporary Unicode
path and executes all interpreted suffixes, library refusal/linking, marker
rejection before link access, nonzero program status, direct command images,
inspection and missing-image refusal. It clears search-path overrides and runs
from a different cwd. It refuses cross/other-host configurations and writes a
BLOCKED/FAIL result when prerequisites are unavailable, never a fabricated
native pass. The full language/stdlib suites and host-specific loader/dependency
inspection remain required for release promotion.

See `TEST-SCENARIOS.md` for the extensive setup/action/expected-result matrix.
All final claims must use the current receipt hashes and explicit tested
support profile; earlier successful checkpoints do not automatically qualify
new patches or rebuilt binaries.
