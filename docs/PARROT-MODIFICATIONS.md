# CMotive modifications to the supplied Parrot runtime

CMotive builds the supplied Parrot 8.2.0-devel source with nine explicit,
reviewed patches. The original eight modifications are dated **2026-12-07/08**; the ninth candidate is dated **2026-12-21**. The modified Parrot
files remain under **Artistic License 2.0**, with their original copyright and
license notices preserved. The separate CMotive C frontend, archive codec,
embedding adapter, build/test helpers and language libraries retain the
project's Boost Software License 1.0 notices. The Parrot source is not
relicensed as Boost code.

## Reconstructible inputs

The original `vendor/parrot-source-8.2.0.zip` is unchanged. Its SHA-256 is:

```text
ed78ba952fcb80611c46eb83974ac4a37c7be415818344dd6dac2a43761aaa8f
```

The complete modification set is:

| Patch | Purpose | SHA-256 |
| --- | --- | --- |
| `cmotive-parrot-line-init.patch` | Deterministic string-scanner coordinates | `130b5ec309d4607f6b371156ecbbd8f34d8e7fe86da38f15a024de26e0dd9bdb` |
| `cmotive-parrot-api-state.patch` | Reentrant public embedding callout state and invalid encoding errors | `43be0ad51e4aa347280b97a9cefc860cdc2456bb6d4357691d256cf035f0a176` |
| `cmotive-parrot-runtime-correctness.patch` | Nullable contracts, defined memory/arithmetic operations, failed-compile cleanup | `264d73aa7a876196b0ea5a3a4131ea1dfb46bf5c83510d330484f891db7e81d4` |
| `cmotive-parrot-imcc-performance.patch` | Operand-based register-use analysis with existing read/write semantics | `99c7c650358941c74985d3ef711078e6ba6372e612964c235fd0ed0143b2e158` |
| `cmotive-parrot-integer-arithmetic.patch` | Defined word arithmetic in integer register opcodes | `2682754730126b86e788989aeb6c01dc1cdb5b92aa60d63e017f978bb0bd4ea2` |
| `cmotive-parrot-alarm-synchronization.patch` | One synchronized alarm-counter snapshot in the scheduler reader | `b06b2b33f47a2ac5c287a59f1a6af08239041fd5d64d0f22ccf433ea13543ee4` |
| `cmotive-parrot-empty-string-export.patch` | Guard empty-string copies while preserving allocated encoding terminators | `937f92403616289ff5b0cdefd8efa6cf384e06663ad26a5c0bf04436cf42a61b` |
| `cmotive-parrot-debug-growth.patch` | Zero newly grown debug-line storage, including the serialized unused tail | `33cd0d5474c2100438ad15bfe975ac4ebc2753c8a2fbf4b4dcfc4da383a3ca6a` |
| `cmotive-parrot-compiler-architecture.patch` | Compiler-target CPU/pointer-width probe | `5350a9a88f7a7046bb95f689fe9da6c3c8127e37590d9333f147ac32e44da583` |

`vendor/parrot-runtime-patches.json` records the exact original and patched
SHA-256 of all 32 distinct source targets. Its SHA-256 is
`958fc1bdcacfe46cc266c3dc505583f8bb10f81aec43b870de50e7013a360018`.
`tools/apply_parrot_patches.pl` pins this manifest digest in its own source.
These files plus the unchanged original ZIP reconstruct the modified runtime;
no source download or package manager is required.

## 1. Scanner coordinate initialization

The supplied IMCC scanner allocates a string-input buffer without initializing
its line and column fields. Initial line values can reach serialized PBC debug
arrays, producing differing archives across process/native-build layouts.
The patch invokes the existing `yyset_lineno(1, yyscanner)` and
`yyset_column(0, yyscanner)` immediately after `yy_scan_string` in
`imcc_setup_input`.

Both the lexer source `compilers/imcc/imcc.l` and supplied generated
`compilers/imcc/imclexer.c` are patched. This avoids requiring Flex and retains
the fix after future lexer regeneration. It changes neither the PBC format nor
the instruction set. Earlier probes of `.line`/`#line` directives did not supply
a working workaround in this parser. Their evidence and the two earlier clean
build comparisons remain in the `clean-source-*` receipts.

## 2. Public API callback state

Every public API call installs a setjmp target and sometimes establishes a C
stack root. Previously, `EMBED_API_CALLOUT` unconditionally set the interpreter's
`api_jmp_buf` to NULL, even when returning from an API call inside a native
callback made by an enclosing `Parrot_api_run_bytecode` call. A subsequent PIR
`exit` could terminate the process before C regained control. A command could
therefore appear to exit successfully without executing its staged request.

The corrected ordinary and nullable CALLIN/CALLOUT macros save the previous
jump target and original `lo_var_ptr` before installing their own frame. Both
normal return and setjmp return paths restore both saved values. The IMCC API's
corresponding macros use the same discipline. Nested API calls now restore the
enclosing API state instead of erasing it.

`Parrot_api_string_import_binary` also rejects unknown encoding names and
negative lengths with a public API exception and initialized output. This
makes an invalid encoding a recoverable API error instead of a NULL encoding
dereference.

`tests/test_parrot_callback.c` uses only public embedding interfaces and the
built-in vP NCI thunk. It exercises exit0, exit7, die and normal return after
callbacks; each is repeated with a recovered invalid-encoding API error inside
the callback. The original fixture's 113 callback checks passed with the entire
VM and test compiled under ASan/UBSan. Its current 187-check version also covers
string exports and passes the focused seventh-patch regression described below.
The CMotive command architecture still uses staged terminal requests, so it
need not run two live master interpreters recursively.

## 3. Runtime correctness and failed-compilation cleanup

The fully instrumented runtime exposed actual defects and annotation mismatches
that adapter-only instrumentation had not covered. The patch makes these
scoped changes:

- Correct nullable return annotations for existing legitimate NULL results in
  namespace lookup, packfile/context switching, lexical context creation/access,
  scheduler preemption, PMC constant creation and nullable string formatting.
  Source annotations and supplied generated declarations agree.
- Check both encoded byte lengths before hash string comparison and skip
  zero-byte comparisons when a string has no backing storage. This avoids
  different-length comparison overreads and null zero-length calls.
- Guard the relevant `Parrot_str_replace` and StringBuilder memory copies by
  their actual nonzero byte counts. Empty ByteBuffer assignment explicitly
  resets its owned buffer before keeping the empty source string.
- Perform the 48-bit RNG multiplication in unsigned arithmetic. Assemble its
  signed 32-bit result without signed left-shift overflow, on both 32-bit and
  64-bit `long` implementations.
- Perform defined word-wrapping left shifts through `UINTVAL`, updating both
  `src/ops/bit.ops` and the supplied generated core operation source.
- Assemble two-word file offsets as a high 32-bit word plus a low 32-bit word
  using unsigned 64-bit arithmetic. The original code shifted the high word by
  31 and invoked undefined behavior for negative operands.
- Free all outstanding IMCC instructions/units on parse failure and during
  compiler cleanup before dropping compiler globals. This removes measured
  failed-PIR retention of 3,767 bytes per full compile/destroy cycle.

The last item is separate from the embedding adapter's use of
`PARROT_DESTROY_FLAG` (0x200) and its unconditional draining of public result
state before destruction. Both are required for useful complete-VM cleanup.
Flags0 historically retains the master interpreter; setting destroy flags does
not by itself fix the failed-parse instruction/unit allocations.

Permanent regressions include 49 high/low file-offset combinations, 10,000
independently computed RNG samples, the public callback fixture, 36 repeats of
the entire embedding fixture, and seven individual compile/run/error paths
repeated 36 times each. Post-warmup allocation counts remain equal in the
instrumented lifecycle regressions. These counters are not a LeakSanitizer
result; the host's LSan restriction is recorded separately.

## 4. IMCC register-use analysis

The original DU-chain pass scanned every instruction separately for every
register. Large array initializers generate many temporary registers and
instructions, making that pass expensive. The patch walks the instruction's
actual register operands and register-bearing keys, while retaining the
existing `instruction_reads`/`instruction_writes` predicates as the source of
read/write semantics. Repeated operands are counted once per instruction.
PCC call instructions retain the original all-register handling because their
argument/result uses can be implicit in surrounding instructions. The existing
last-branch lifetime extension and cross-scope use weighting remain intact.

With the same snapshotted frontend and source fixtures, all four generated EXZ
archives (128, 512, 2,048 and 4,096 array elements) are byte-identical to the
baseline. Complete compilation measured 3.548685 s → 0.997312 s at 2,048 elements
and 14.772192 s → 4.681655 s at 4,096 elements on this shared host. This removes
one expensive scan; it does not imply that all remaining IMCC work is linear.
The exact source/binary identities, outputs, sizes and timings are in
`evidence/compiler-performance-{baseline,optimized}.json`.

## 5. Defined integer register arithmetic

The complete instrumented command/library path found two additional defects
not exercised by the broad upstream fixtures: subtraction at Int64 extrema and
negation of Int64 minimum invoked signed C overflow in generated VM opcodes.
They appeared in actual Sys sorting/search and generic container tests.

The fifth patch updates integer register `add`, `sub`, `mul`, `inc`, `dec`,
`neg` and `abs` operations to perform word arithmetic through `UINTVAL`, then
convert the resulting word back to `INTVAL`. The changes cover twelve op
source declarations and twenty-one generated register/constant variants in
`math.ops` and `core_ops.c`. Floating and PMC arithmetic implementations are
unchanged. The interpreted profile's word-wrapping behavior, including the
unrepresentable positive absolute value of Int64 minimum, is now implemented
without signed native overflow. Checked division remains the frontend's
separate runtime policy.

`tests/test_parrot_integer_ops.py` independently computes modular 64-bit
expectations for nine boundary values. It compiles and executes real PBC for
1,269 register/in-place/constant operand cases; all pass with full-runtime
ASan/UBSan. Repeating the formerly failing complete library suites in the same
instrumented command snapshot now passes all 21 Sys and 10 generic STL groups.
The receipt is `evidence/sanitized-command-arithmetic-rerun.json`.

The generated `core_ops.c` is intentionally touched by two patches. The exact
manifest records a digest chain: original → runtime-correctness → integer
arithmetic. The installer accepts only exact completed prefix/final states,
checks prerequisites, plans every update in memory before writing any target,
and verifies the final digest for each distinct file. It rejects a partially
applied final patch. The original first four patch files remain unchanged.

## 6. Alarm-counter synchronization

The full ThreadSanitizer managed-task run found a concrete race in the supplied
alarm implementation: its worker incremented `alarm_serial` while holding
`alarm_lock`, but `Parrot_alarm_check` read the same counter twice without that
lock. Declaring the counter volatile did not establish synchronization.

The sixth patch takes the existing portable mutex, copies the serial once to a
local `UINTVAL`, and releases the mutex. Both the comparison and acknowledgement
then use that same snapshot. The non-threaded implementation is unchanged.
Notification remains outside `alarm_lock`, and shutdown still publishes the
stop request under the lock and joins the worker before interpreter teardown.
The correction does not add native-thread interpreter reentry or change the
serialized master/cooperative-task support profile.

`tests/test_parrot_alarm.c` exercises 36 complete public-API interpreter
lifetimes and 72 actual alarms. It checks serial advancement, single
acknowledgement, successful result draining and no post-join notification. The
five-patch TSan runtime deterministically reports the original race with this
regression. The corrected fresh TSan runtime passes it; the upstream alarm
fixture also passes its seven delivery/timing/sleep assertions. The focused
before/after records are `evidence/alarm-synchronization-before.json` and
`evidence/alarm-synchronization-after.json`. These focused sixth-patch results
remain distinct from the final qualification of the complete eight-patch
runtime. The final native, sanitizer and interpreted-task suites must use current
identities and no race suppression.

## 7. Empty-string export

The six-patch full-command sanitizer run exposed a remaining zero-length memory
copy in `Parrot_str_to_encoded_cstring`, in `src/string/api.c`. An ordinary empty
Parrot string can have a null backing buffer. Passing that buffer to `memcpy`
violates its nonnull contract even when the byte count is zero; this affected
valid empty-string and empty-argument handling.

The seventh patch copies only when the actual byte length is nonzero. It retains
the allocation of `length + encoding->bytes_per_unit` and unconditionally writes
every terminator byte. Empty exports therefore remain allocated, nonnull values,
distinct from a null Parrot string. Nonempty bytes and embedded NUL bytes are
preserved. The change introduces no new encoding or conversion policy.

The public callback fixture now has 187 checks, including empty ASCII, UTF-8,
UTF-16 and UCS-4 exports, ordinary text, multibyte UTF-8 and embedded NUL bytes.
It verifies exact byte lengths, owned export storage, one-, two- and four-byte
terminators, and successful release. The configured runtime registers the
four-byte encoding as `ucs4`; these basic encodings do not require ICU.

`evidence/empty-export-before.json` preserves the six-patch UBSan reproduction.
`evidence/empty-export-encoding-fixture-failure.json` separately preserves the
initial corrected-runtime test failure caused by the unregistered name `utf32`;
that run had no sanitizer finding. After correcting the fixture to `ucs4`, the
fully instrumented runtime and test pass all 187 checks, recorded with exact
runtime/test/log hashes in `evidence/empty-export-after.json`. This focused PASS
does not replace final whole-command, race or clean-build qualification.

This patch follows the runtime-correctness patch on the same `src/string/api.c`
target, so there are still 30 distinct modified files. Its exact input digest is
`db45a1ee88b7d233881c7ddc83365da3b7dd8deb2b35a62c881ae1750064c162`,
and its final output digest is
`f454117df9378334246ad5b37c6d4b3044b126c90c0828b0b6978d6b1a9d9d36`.

## 8. Deterministic debug-array growth

Two complete seven-patch offline builds compiled and executed every shipped
example, but their core/Sys libraries and some linked application archives
differed byte-for-byte. The original failed receipt is preserved as
`evidence/seven-patch-before-repro-fix-clean-build-reproducibility.json`.
Independent payload inspection found identical compiler interfaces and
instruction data; each differing PBC contained one different byte in its last
debug-line word. For example, the two 1,688,240-byte Sys payloads differed only
at offset 1,688,200, the last word in the debug segment's 45,464-word data array.

IMCC reserves an extra debug-line word when compiling each unit. Initial debug
allocation is zeroed, but `Parrot_pf_new_debug_segment` grew an existing array
through nonzeroing reallocation. Instruction emission fills the actual line
entries, leaving the final spare word as allocator-dependent data. The ordinary
packfile serializer includes that word because it belongs to the declared
debug array. Neither XZ compression nor the EXZ container introduced the
difference.

The eighth patch retains the existing allocator and its error behavior, then
zeroes only the newly grown range when `size > debug->base.size`. Existing debug
entries remain intact; equal-size and shrinking calls perform no extra writes.
The array size, spare-word convention, source line mapping, instructions and
serialization format remain unchanged. This avoids hiding a nondeterministic
input by rewriting an already generated archive.

The patch extends the existing `src/packfile/api.c` digest chain, so the manifest
still describes 30 distinct modified source files. Its input SHA-256 is
`3e44bd0c00f23ded6938b262c1db403e5d9dc913647406aecd9f37074b961626`;
its output SHA-256 is
`e1cda3e831b9bee510f3137d24f945f600785d1196e21f663183d4cab4ac33e4`.
All seven previous patch files remain byte-identical. The permanent driver
regression compares complete outputs across independently launched compiler
processes, while final clean-build qualification must compare every shipped
command, library and example EXZ against two new source-only builds and the
rebuilt canonical artifacts. The current receipt records the complete inventory.

## Applying and validating the set

Run:

```sh
perl tools/apply_parrot_patches.pl /absolute/path/to/parrot-master
sh tools/build_parrot.sh /absolute/path/to/parrot-master
```

The first command uses core Perl (`Digest::SHA`, `JSON::PP` and filesystem
modules). It validates the original archive, manifest, every patch, and every
source target before writing any file. It implements only the pinned unified
diff form: no fuzzy context, path inference, shell commands or unlisted paths.
Known already-patched files are accepted. Unknown content, a partially applied
individual patch, missing targets, target symlinks and changed patch inputs
are rejected. Each file is staged in its own directory and atomically replaced;
a filesystem failure still returns nonzero and requires inspecting/re-extracting
an incomplete source tree before retrying.

`tools/build_parrot.sh` calls this installer and then performs the offline Linux
build. It no longer needs the external `patch` program for these changes.
The bootstrap's separate original-archive handling retains its own documented
requirements. `tests/test_parrot_patches.py` exercises pristine application,
idempotence, ZIP preservation and all listed rejection cases. The installer
suite contains 14 test groups, including upgrades from exact five-, six- and
seven-patch prefixes and rejection of read-only verification until all eight
patches are applied.
Read-only `--verify` requires the final patched source state and never applies
missing patches; CMake uses this check before accepting a native SDK.

## Qualification boundaries

The ordinary candidate's broad upstream run covered 448 files and 14,444 TAP
tests. The historical five-patch fully instrumented run covered 446 files and 14,277 TAP tests;
the upstream ASan harness already excludes two test files. Both broad runs
retain one environment failure: AF_UNIX socket creation returns EPERM, also
reproduced by an independent native probe. Counts include skips and expected
TODO failures; they are not counts of successful assertions. The full-command
integration additionally found and corrected the integer-op issues described
above. The retained five-patch broad run covers 446 files / 14,277 TAP tests
with no ASan/UBSan finding in executed cases and only that same AF_UNIX block;
see `evidence/parrot-upstream-five-patch-sanitizer.json/.log`. That receipt is
historical evidence for five patches. The sixth alarm patch has focused
delivery/lifecycle and TSan coverage; the seventh empty-export patch has the
focused 187-check ASan/UBSan result above. No broad eight-patch upstream pass is
inferred from those results. The eighth patch addresses the separate debug-array
reproducibility defect. Final native, whole-command, TSan and clean-build
qualification of the complete eight-patch profile passed for the reported Linux scope.
The current hash-bound receipts and VERIFICATION.md identify the executed scope.

An independent upstream `Task.wait` continuation/Sub cloning defect remains
reproducible and is not fixed by these patches. CMotive's tested managed tasks
use scheduler-local scheduling plus completion polling/yielding. LSan cannot
suspend this host's threads under ptrace, and no native Windows/macOS/ARM pass is
claimed. See `NATIVE-RUNTIME-QUALIFICATION.md` and `TEST-SCENARIOS.md` for exact
scope, commands, evidence and remaining acceptance work. Final release evidence
must be tied to the final distributed runtime and source hashes.

## 9. Compiler target architecture probe (candidate)

The 8.2 configuration step inherited the Perl architecture, which can be
wrong for an ARM64 Windows compiler or Apple Silicon compiler. The ninth
patch reuses the trusted GCC probe template after the architecture flags
are selected, compiles/runs it, and validates the CPU family and pointer
width. It recognizes x86, x64, ARM32 and ARM64; ARM64EC is a distinct,
unsupported ABI. Unsupported Windows/macOS targets fail rather than being
inferred from Perl. The original Parrot archive remains unchanged.

This is a configuration repair candidate, not evidence that native Windows
ARM64 or macOS runtime compilation now succeeds. Every existing SDK requires
a fresh patched source build and new evidence before integration.
