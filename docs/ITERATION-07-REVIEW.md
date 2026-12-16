# Iteration 07: independent formatting and qualification review

## Scope and result

This review covers the typed formatting work in the 0.7.0-dev interpreter,
module ABI 6. It records completed source review, focused executions, the
stdout-ordering defect and its correction, and a read-only review of the
qualification wiring. The review was completed on 11 December 2026, before the
final aggregate qualification results were available.

The completed focused checks found no remaining concrete defect in the reviewed
argument-count, metadata, lifetime, collection-normalization, or evaluation-order
paths. The qualification producers and validators require the new workloads
consistently. These observations support running the full qualification. They
do not establish general production readiness, native execution on other
platforms, leak qualification, or complete original-language compatibility.

The host-service implementation and its native tests were written by the same
agent that prepared this report. The subsequent compiler/bridge review and the
qualification-wiring review examined work by other agents. The eight retained
source probes supplied separate behavioral oracles for specific remaining
lifetime and evaluation concerns; they were not another broad qualification run.

### Focused evidence available at handoff

| Workload | Observed result | Primary evidence |
|---|---|---|
| Compiler and VM formatted output | 44 unittest cases passed | [Test source](../tests/test_formatted_output.py); [retained log](../evidence/iteration-07-formatted-output.log) |
| Ordinary Sys formatting library | 26 unittest cases passed | [Test source](../tests/test_format_library.py); [retained log](../evidence/iteration-07-format-library.log) |
| Actual public gateway through generated PIR/PBC | 441 checks across 40 scenarios passed | [Native fixture](../tests/test_format_bridge.c); [retained log](../evidence/iteration-07-format-gateway.log) |
| Native host services | 35,183 checks passed in each isolated ordinary and ASan/UBSan execution | [Native test source](../tests/test_host_services.c); commands and evidence distinction below |
| Independent lifetime/evaluation probes | All eight passed; all six recorded product identities unchanged | [Retained manifest](../evidence/iteration-07-review/manifest.json) and the exact cases below |

The 44-case log contains the final output-order regressions. The 26-case library
log also reports a complete successful run against the rebuilt commands. Earlier
failure logs are retained as defect evidence; their results are not substituted
for the later successful logs.

## Relevant implementation commits

The following are local Git commit identifiers. File links refer to the reviewed
checkout; the commit IDs identify the associated changes in its history.

| Commit | Change | Files |
|---|---|---|
| `d2659ba` | Staged typed multi-argument output, bounded parsing and native tests | [host_services.c](../src/host_services.c), [host_services.h](../src/host_services.h), [host_intrinsics.def](../src/host_intrinsics.def), [test_host_services.c](../tests/test_host_services.c) |
| `cfc0e66` | Managed formatting collections and ordinary exported IO overloads | [IO.HMOT](../stdlib/include/Sys/IO.HMOT), [test_format_library.py](../tests/test_format_library.py) |
| `bc36d44` | Flush newly staged host output before returning to VM code; report flush errors | [host_services.c](../src/host_services.c), [test_host_services.c](../tests/test_host_services.c) |
| `8122b3c` | Apply ordered console completion to existing host console paths | [host_services.c](../src/host_services.c), [test_host_services.c](../tests/test_host_services.c) |
| `185836b` | Typed compiler lowering, managed collection/lifetime validation and executable regressions | [compiler.c](../src/compiler.c), [test_formatted_output.py](../tests/test_formatted_output.py) |

The independent bridge review examined [host_bridge.c](../src/host_bridge.c),
including typed-tail decoding, collection flattening, argument writeback and
error recovery. Its exact source identity during the retained probes is recorded
in the manifest, independently of the eventual integration commit.

## Reviewed formatting and gateway contract

The new native descriptors are `cmotive_sys_io_format_values` with signature
`s*` and `cmotive_sys_io_sprintf_values` with signature `Bs*`. Their variable
tails accept 0 through 32 values. The fixed prefix occupies one or two slots,
so gateway storage allows 34 slots. Ordinary fixed native services retain their
existing eight-argument limit. The shared limits and descriptor definition are
in [host_services.h](../src/host_services.h) and
[host_intrinsics.def](../src/host_intrinsics.def).

The supported tail metadata is closed: `I64`, `U64`, `Double`, `Ldouble`, and
`Char*`. Signed and unsigned integer bits remain distinct, and the extended
floating representation retains the implementation's exact long-double value.
Dynamic width and precision consume signed integer arguments from the same
32-value allowance. Negative width requests left alignment; negative precision
omits the precision. Excessive width/precision and unsafe signed negation are
checked before rendering.

The format limit is 4,096 bytes, excluding the terminating NUL. Total staged
output is bounded by the host service's 1 MiB limit. Sequential numeric,
character and string conversions, escaped `%%`, and the permitted flags and
length modifiers are parsed before a native formatting call. Positional
arguments, `%n`, `%p`, wide-character forms and native address values are not
accepted. An empty new format consumes no values. Legacy single-value APIs
retain their separate behavior, including default empty formats and existing
literal-format handling; they use their original validator.

### Fixed prefix shape and dynamic metadata are different checks

For a typed-tail request, the metadata vector must have exactly the same length
as the actual request argument vector. Every dynamic value must have one of the
accepted tail tags and a compatible managed representation. The bridge checks
the tail count before indexing its fixed-size arrays.

The fixed format/destination prefix follows the existing descriptor-driven shape
validation. It is not newly protected by exact string equality of every prefix
metadata tag. For example, actual managed character-buffer shape is checked for
the `B` destination and actual string shape for `s`. This review does not claim
that arbitrary prefix tag text is rejected when the value has the descriptor's
required shape. Existing fixed-call behavior was deliberately preserved.

The fixed collection operations `cmotive_sys_io_format_arguments` (`sa`) and
`cmotive_sys_io_sprintf_arguments` (`Bsa`) require the exact
`Sys::IO::FormatArguments*` collection metadata in the VM gateway. The bridge
checks a live collection, its one-element count cell, count 0 through 32,
complete 32-record storage at offset zero, live selected records, recognized
record tags, and one-element selected value cells. It then flattens the selected
values into the existing typed-tail native operation. The native host API has
no recursive collection value kind: a direct native invocation of an `a`
descriptor is rejected with an explicit diagnostic.

### Managed lifetime and evaluation order

Compiler-generated helpers normalize managed class pointers and check collection
and borrowed-string owners before the gateway. These helpers matter because the
public native Parrot API does not expose every private managed-owner property.
Native shape checking alone is not described as a replacement for the
compiler's lifetime checks. The raw-PBC fixture covers the public gateway's
shape/count behavior; source programs separately cover lifetime enforcement.

Argument expressions execute once in source order. All direct-call arguments
are evaluated before the gateway validates the format. In contrast, an invalid
format passed to `cout.expect(...)` can fail before the subsequent `write(...)`
arguments are evaluated. Borrowed character strings are copied at call entry,
after argument evaluation. Consequently, a later argument's valid mutation is
visible to formatting, while deletion of an earlier borrowed string is detected
before output. These distinctions are exercised by retained probes 1 through 4.

The bridge copies input values before invoking the native renderer. For the
typed-tail operations, writeback is restricted to the fixed mutable prefix;
dynamic values are never destinations. Native value cleanup spans all 34 slots,
including partially decoded requests.

## Staging guarantees and their limits

The renderer validates the complete format, value types, argument consumption,
string bounds and output size before committing output. It measures individual
conversions using correctly typed native calls, renders into one bounded staging
buffer, and only then copies to a managed destination or writes to the output
stream. A later invalid conversion or value cannot leave earlier formatted text
on stdout. Format, source-string and destination aliases use the copied inputs;
destination capacity failure preserves the destination.

These are validation and capacity guarantees. An operating-system write or flush
failure can occur after some bytes have reached the stream. Such a failure
returns `-1` and records the error; it does not retract bytes already written.
Likewise, the generic VM managed-buffer writeback path does not provide rollback
for an allocation or API failure occurring partway through that writeback. This
report does not extend the native staging guarantee into an unconditional
transaction across external I/O and every VM failure.

String width, precision and returned output counts use bytes. A precision may
split a multibyte UTF-8 sequence. That is the reviewed C-style byte-formatting
contract, rather than a display-column or Unicode-code-point guarantee.

## Stdout ordering defect and correction

Integration exposed two output systems sharing stdout: the host services used
buffered C `FILE` output, while built-in VM `Print`/`Println` used the Parrot I/O
path. A host write could remain buffered while a later VM write became visible.
The retained [initial ordering failures](../evidence/iteration-07-output-order-before.log)
show the intended `before\nmiddle:7\nafter\nlast\n` becoming
`before\nafter\nmiddle:7\nlast\n`. A no-newline interleave intended as
`ab1cd2e\n` became `ac2e\nb1d`. The separate
[legacy-path failures](../evidence/iteration-07-output-order-legacy-before.log)
established that the problem also affected existing console services.

Commit `bc36d44` first completed the new staged writes with a flush before control
returned to VM code. Commit `8122b3c` factored the common completion behavior into
`finish_console_output` and applied it to existing stream formatting, plain and
scalar printing, literal printf, Stdio forwarding, and extended-value output.
The helper reports write or flush failure as `-1` with LastError. It does not
change buffering policy on caller-owned `FILE` objects. Input, separate file I/O
and logging semantics were kept outside this console-ordering correction.

The completed 44-case suite preserves the expected source order across VM output,
new formatting and legacy formatting, with and without newlines and with an
extended floating value. The tests did not change the expected order to match
the defect. Native tests also force a buffered flush failure by closing the
underlying temporary-file descriptor while retaining its `FILE` object, checking
15 console-output operations for `-1` and `EBADF`.

## Eight retained independent probes

Every case below compiled and ran with exit status zero, produced exactly the
listed stdout, and produced empty runtime stderr. The manifest records exact
compile/run commands, source SHA-256, expected and observed output, and return
codes. Each source has adjacent `.compile.stdout`, `.compile.stderr`,
`.run.stdout` and `.run.stderr` files. These are the exact completed probes;
their results are not inferred from implementation inspection.

| Probe source | Concern resolved | Exact stdout, with newlines escaped |
|---|---|---|
| [later_argument_deletes_earlier_string.CMOT](../evidence/iteration-07-review/later_argument_deletes_earlier_string.CMOT) | A later argument deletes an earlier borrowed string. Evaluation occurs, then formatting rejects before output and the source handler recovers. | `caught-after-evaluation\n` |
| [direct_invalid_format_evaluates_arguments.CMOT](../evidence/iteration-07-review/direct_invalid_format_evaluates_arguments.CMOT) | A direct call with a later invalid conversion evaluates its two value expressions in order before rejection. | `23\n` |
| [expect_rejection_precedes_write_arguments.CMOT](../evidence/iteration-07-review/expect_rejection_precedes_write_arguments.CMOT) | Rejection in `expect` prevents the later `write` argument side effects. | `0\n` |
| [later_argument_mutates_borrowed_string.CMOT](../evidence/iteration-07-review/later_argument_mutates_borrowed_string.CMOT) | The argument list is evaluated before borrowed strings are copied; a valid later mutation is visible. | `new/7\n` |
| [returned_collection_rejects_expired_class_owner.CMOT](../evidence/iteration-07-review/returned_collection_rejects_expired_class_owner.CMOT) | A returned collection cannot render a character array borrowed from a local class whose owner has expired. | `expired-owner-rejected\n` |
| [temporary_class_owner_expires_after_add.CMOT](../evidence/iteration-07-review/temporary_class_owner_expires_after_add.CMOT) | Adding a temporary class's character array does not extend that owner's lifetime. Later rendering rejects it. | `temporary-owner-rejected\n` |
| [header_free_collection_array_pointer_offset.CMOT](../evidence/iteration-07-review/header_free_collection_array_pointer_offset.CMOT) | A consumer using the separately compiled Sys library selects the second collection through a valid array pointer offset; a one-past selection rejects. | `-7/selected\n` |
| [copied_collection_keeps_string_borrow_semantics.CMOT](../evidence/iteration-07-review/copied_collection_keeps_string_borrow_semantics.CMOT) | Copying a collection preserves captured numeric values and borrowed string identity after clearing the original; a string mutation remains visible. | `new/7\n` |

The [manifest](../evidence/iteration-07-review/manifest.json) records identical
before/after SHA-256 values for `src/compiler.c`, `src/host_services.c`,
`src/host_bridge.c`, `bin/CMotive`, `bin/CMotiveBCC`, and `stdlib/Sys.exz`, with
`product_unchanged: true`. The recorded creation timestamp is
`2026-12-11T06:11:43.447848+00:00`. These identities bind the focused executions;
the final qualification must independently bind its complete input and artifact
set.

## Native host execution detail

The isolated host runs used the following commands during implementation:

```sh
cc -std=c11 -O2 -g -Wall -Wextra -Werror -pedantic -Isrc \
  tests/test_host_services.c src/host_services.c -lm -pthread \
  -o build/iteration07-format-host/host-services
build/iteration07-format-host/host-services

cc -std=c11 -O1 -g -Wall -Wextra -Werror -pedantic \
  -fno-omit-frame-pointer -fno-pie -no-pie \
  -fsanitize=address,undefined -Isrc \
  tests/test_host_services.c src/host_services.c -lm -pthread \
  -o build/iteration07-format-host/host-services-asan
ASAN_OPTIONS=detect_leaks=0:abort_on_error=1 \
  UBSAN_OPTIONS=halt_on_error=1 \
  build/iteration07-format-host/host-services-asan
```

Both reported `managed host services: 35183 checks passed`; no sanitizer
diagnostic was observed. These isolated results were reported in the agent's
execution output. They are not presented as an independently retained aggregate
receipt. The final native component runner separately records build commands,
raw logs, binaries and identities for its own ordinary and fully instrumented
executions. Leak detection was disabled in these isolated runs, so they provide
no LeakSanitizer pass.

The native tests cover parser/output behavior, maximum tail size, malformed
managed shapes, signed/unsigned and long-double distinctions, field bounds,
locale restoration, aliases, unchanged destinations, and flush-error handling.
The generic descriptor-validation test array was enlarged to
`CM_HOST_MAX_CALL_ARGS + 1` so over-count controls do not introduce a test-harness
out-of-bounds read after the new variable-tail descriptors were added.

## Independent qualification-wiring review

This review inspected the producers and their corresponding receipt validators.
Python syntax parsing and direct comparison of the declared sets confirmed the
following counts; no new product execution was performed for this part.

| Path | Required scope after this change | Reviewed producer and consumer |
|---|---|---|
| Linux aggregate | 31 suites, including `formatted-output` and `format-library` | [qualify_linux.py](../tools/qualify_linux.py); `REQUIRED_SUITES` in [release_gate.py](../tools/release_gate.py) |
| Ordinary and ASan/UBSan native components | 16 components per mode, 32 total; `format-bridge` in both modes | [qualify_native_components.py](../tools/qualify_native_components.py); `NATIVE_COMPONENTS` and `VM_COMPONENTS` in [release_gate.py](../tools/release_gate.py) |
| Fully instrumented command suites | 15 suites, including both new Python suites | [qualify_sanitized_commands.py](../tools/qualify_sanitized_commands.py); `SANITIZED_SUITES` in [release_gate.py](../tools/release_gate.py) |
| TSan | 8 components: one host-services component and seven whole-VM components; 9 interpreted suites | [qualify_race.py](../tools/qualify_race.py); `race_receipt_errors` in [release_gate.py](../tools/release_gate.py) |
| Native CMake/install receipt | 73 required commands, 26 suites, 14 required CTest names | [qualify_native.py](../tools/qualify_native.py), [native_evidence.py](../tools/native_evidence.py), [CMakeLists.txt](../CMakeLists.txt) |

The Linux producer and consumer sets match exactly. Native component definitions
plus the separately executed integer-opcode test match their required set. The
sanitized command list plus existing `test_sys*.py` discovery matches its required
set. The TSan component/suite lists and completion totals include the new work.
The new native CTest name is `format_bridge`.

The actual retained line `PASS: 441 checks across 40 formatted gateway scenarios`
matches the TSan completion regex. That regex requires the final 40-scenario
marker and a positive check count; it does not hard-code 441. The fixture's current
source performs 441 checks. Ordinary native qualification retains its existing
successful-exit and observable-output requirements; it does not gain a different
exact-count parser through this change.

### Fixture coexistence and portable target wiring

The CMake `test_format_bridge` executable links through `cmotive_core`, inheriting
the SDK include path and transitive runtime/platform dependencies. It uses the
existing runtime staging helper for Windows DLL copies and platform-specific
runtime paths. The CTest command names the executable target and quotes the
fixture directory argument. It uses a dedicated `formatted gateway fixtures`
directory, distinct from the extended gateway and lifetime fixtures.

Ordinary and sanitized native modes create separate work directories, and TSan
uses its own retained workspace. Both new Python suites use independent temporary
directories. This avoids new fixture collisions under the aggregate runner's
two-worker execution. The CMake review establishes appropriate wiring; execution
on a foreign operating system still requires that platform's native receipt.

### Identity boundaries and final evidence

The existing test fingerprint includes the new top-level C/Python tests and all
reviewed qualification tools. CMake changes remain part of the implementation
fingerprint. The new suites are copied into sanitizer/race snapshots by the
existing source-selection rules. Native evidence derives expected unittest
counts from the retained test source and rejects missing, skipped or incomplete
workloads. The before/after source, test, snapshot and artifact checks remain in
place.

This document was added after the product, tests, tools and CMake inputs were
frozen for the aggregate run. No source, test, tool or build file was changed for
this documentation task. The final iteration report must bind the aggregate's
actual Linux, native-component, sanitizer, race, distribution and native-platform
outcomes to its recorded identities. The focused results and wiring counts above
must not be used to fill in a missing, blocked, stale or failing final receipt.
