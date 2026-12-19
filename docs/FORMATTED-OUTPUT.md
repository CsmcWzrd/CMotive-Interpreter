# Typed formatted output in CMotive interpreter 0.9

This document describes the 0.9.1-dev / module ABI 7 output interface,
introduced in 0.7 / ABI 6 and extended with numbered typed operands. It covers the
implicit console syntax, ordinary `Sys::IO` classes, exported library overloads,
and the checked compiler/VM boundary. It does not
claim complete native variadic compatibility or production promotion. The
current decision and executed scope remain in
[PRODUCTION-READINESS.json](../PRODUCTION-READINESS.json) and
[VERIFICATION.md](../VERIFICATION.md).

## Choose the source form

| Source form | Intended use | Formatting contract |
| --- | --- | --- |
| Implicit `cout.expect(format).write(a, b, ...)` | Historical console convenience when no ordinary declaration binds `cout` | Zero or multiple values use the new typed request; exactly one value retains the legacy behavior described below. |
| `Formatter.Printf(format, &values)` | Ordinary object-oriented formatted output | A bounded `FormatArguments` collection with exact argument consumption. |
| `Formatter.Sprintf(destination, format, &values)` | Format into a managed character buffer | The same typed contract plus checked destination capacity and a final NUL. |
| `stream.ExpectValues(format); stream.write(&values)` | Reuse a format on one ordinary `OStream` | Checked multi-value syntax and per-object format state. |
| `stream.WriteFormat(format, &values)` | One formatted write without changing stream state | Returns the byte count; `writeFormat` is the fluent variant. |
| `Sys::IO::Printf` / `Sprintf` and lowercase aliases | Package-level compatibility APIs | Ordinary exported overloads with the same collection parameter. |
| `Sys::Stdio::printf` / `sprintf` | Original qualified Stdio namespace | Ordinary forwarding overloads to the typed IO API. |

These are implemented in [IO.HMOT](../stdlib/include/Sys/IO.HMOT) and
[Stdio.HMOT](../stdlib/include/Sys/Stdio.HMOT). The package overloads and class
methods carry real interface metadata; the compiler does not replace arbitrary
user functions based only on the names `Printf` or `Sprintf`.

## Implicit console example

This complete source does not import or declare an ordinary `cout` object:

```text
#####CMotive
I32 main () {
    cout.expect("count=%d label=%s\n").write(7, "ready");
    Return 0;
}
#####CMotive-End
```

Its output is `count=7 label=ready` followed by a newline. The format expression
and value expressions are evaluated once in source order. Uppercase
`Expect`/`Write`/`Flush` spellings and multiline chaining are also accepted.
`cout.expect("100%%\n").write()` prints a literal percent using no value slots.
[Compiler execution tests](../tests/test_formatted_output.py).

An explicit declaration controls name resolution. In particular, importing
`Sys::IO` introduces the ordinary declared `cout : OStream`. That object uses
the class's actual overloads. Use the collection API for its multi-value writes;
calling an ordinary stream's `write` with several separate values does not
create a variadic method. User-defined objects or functions named `cout` retain
their normal meanings. [Compiler resolution](../src/compiler.c),
[declaration-binding regressions](../tests/test_formatted_output.py).

## Ordinary managed collection example

```text
#####CMotive
Plugin Sys::IO;
I32 main () {
    values : FormatArguments;
    values.Add((Int)7).Add("ready");

    formatter : Formatter;
    buffer : Char[64];
    If (formatter.Sprintf(buffer, "%d:%s", &values) != 7) { Return 1; }
    formatter.Printf("%d:%s\n", &values);

    stream : OStream;
    stream.ExpectValues("[%d:%s]\n");
    stream.write(&values);
    Return 0;
}
#####CMotive-End
```

This prints `7:ready` and `[7:ready]` on separate lines. `FormatArguments.Add`
returns the same collection pointer, allowing fluent chaining. `Count()` gives
the occupied slot count, `Capacity()` returns 32, `Empty()` tests for zero
slots, and `Clear()` drops all captured values. A 33rd addition fails before
changing the existing collection. [Managed library tests](../tests/test_format_library.py).

### Captures, copies, Const and lifetimes

Signed integers, unsigned integers, Double and Ldouble values are captured when
`Add` runs. Smaller integer types follow their signedness through ordinary
overload conversion. Float values retain their binary32 rounding when converted
to Double. Exact Ldouble values retain their managed extended representation;
they are never stored through a Double substitute.

String arguments are borrowed managed character pointers. The characters are
read when formatting occurs, so mutations to a still-live source buffer are
visible at that time. `Clear()` releases the collection's references without
deleting the caller's string storage. It can discard a reference whose owner
has already expired. Attempting to render such a reference fails before the
format operation writes output. Both a deleted heap string and a character
field whose owning object has been destroyed are rejected.

Copy initialization and assignment produce independent managed record arrays.
Numeric captures are copied by value; the copies still borrow the same string
storage. Clearing or adding values to one collection does not alter the slots
of another. There is no shared disposable native builder handle.

Output overloads take `Const FormatArguments*`. They accept ordinary or Const
collections and do not mutate their slots. Const on the collection does not
freeze character storage owned and mutated through another reference. The
compiler requires the exact `Sys::IO::FormatArguments*` type at the host
boundary; an unrelated same-named class, raw `Void*`, whole class array, or
derived-class pointer is not an inferred replacement. A checked pointer to a
particular element in a `FormatArguments` class array is supported.
[Capture/copy/lifetime tests](../tests/test_format_library.py),
[pointer-boundary tests](../tests/test_formatted_output.py).

## Supported format conversions

| Conversion | Required managed value | Notes |
| --- | --- | --- |
| `%d`, `%i` | Signed integer | Preserves the signed 64-bit value. |
| `%u`, `%o`, `%x`, `%X` | Unsigned integer | Preserves every U64 bit, including values above `INT64_MAX`. |
| `%f`, `%F`, `%e`, `%E`, `%g`, `%G`, `%a`, `%A` | Float/Double or Ldouble | The actual managed value selects binary64 or exact extended rendering. |
| `%s` | Bounded, NUL-terminated managed character string | Width and precision are byte-oriented; a precision can cut inside a multibyte UTF-8 sequence. |
| `%c` | Signed or unsigned integer from 0 through 255 | Produces one byte, including an embedded zero byte. It is not a Unicode code-point conversion. |
| `%%` | No value | Produces a literal percent byte. |

The checked flags are `-`, `+`, space, `#` and `0`, only for conversions where
they have defined supported meaning. A string or character permits left
alignment; signed flags require signed-decimal or floating conversion;
alternate form applies to octal, hexadecimal or floating conversion. Unsupported
flag/conversion combinations fail explicitly.

Compatible numeric length spellings are parsed and normalized. An integer
format such as `%hhd`, `%ld` or `%jd` does not truncate a managed Int to a native
`char`, `long` or other ABI-specific width. It renders the checked managed
integer. Floating `l`/`L` spellings do not coerce the value into another
precision: an Ldouble remains extended even with `%f`, and a Double remains
binary64 with `%Lf`. String/character wide modifiers and nonsensical numeric
modifiers are rejected. This normalization is deliberate managed behavior and
remains different from native variadic argument promotion and narrowing.
[Parser and renderer](../src/host_services.c),
[native formatting checks](../tests/test_host_services.c).

### Dynamic width and precision

Each `*` consumes a separate signed integer slot before the conversion value.
For example, `%*.*f` consumes width, precision and floating value, in that order:

```text
#####CMotive
Plugin Sys::IO;
I32 main () {
    values : FormatArguments;
    values.Add((Int)8).Add((Int)2).Add(1.25);
    Printf("[%*.*f]\n", &values);
    Return 0;
}
#####CMotive-End
```

The result is `[    1.25]` followed by a newline. A negative width requests left
alignment. A negative dynamic precision is omitted; zero precision remains an
explicit precision. Unsigned or floating width/precision arguments are rejected.
Even a negative dynamic precision does not make an otherwise unsupported
character precision valid. [Dynamic-field tests](../tests/test_formatted_output.py),
[native edge tests](../tests/test_host_services.c).

## Numbered typed operands

Typed requests can select an argument by its one-based position, using `%n$`
before the flags and conversion. `%2$s:%1$d:%1$d` with the values `7, "ready"`
produces `ready:7:7`. A selected value can be reused; its source expression is
still evaluated only once in the normal source order. `%%` consumes no value.

Dynamic fields use `*n$`. For example, `%3$*1$.*2$f` with `8, 2, 1.25` produces
four spaces followed by `1.25`. A negative numbered width and a negative
numbered precision retain the same behavior as sequential dynamic fields.
`%1$*1$d` can use the same signed integer as width and value. Every use must
satisfy its own conversion's type requirement: one value cannot satisfy both
`%1$d` and `%1$u`, or a floating conversion and an integer width.

When a request uses numbered operands, every value conversion and every star
field in that request must be numbered. Mixing `%1$d` with `%d`, or `%1$*d`
with an unnumbered width, is a checked error. Positions must be from 1 through
32. Every supplied slot must be referenced at least once, with no gaps through
the highest referenced position; `%2$d` alone is therefore rejected even when
two values are available. Syntax validation at `ExpectValues` enforces selector
ranges, numbering mode and gaps. It also rejects inherently incompatible uses
of one slot, such as `%1$d/%1$s` or `%1$*1$f`, before storing the format. A
character conversion can share a signed or unsigned integer slot when its
other uses have a compatible kind. Rendering rechecks those rules and
additionally verifies the actual slot count, kinds and value ranges.

This selection syntax applies to typed intrinsics, `FormatArguments`, package
and class formatting overloads, `ExpectValues`/`WriteFormat`, and header-free
consumers of `Sys.exz`. The exactly-one-value implicit `cout` route and the
legacy scalar stream overloads retain their existing formats and do not gain
numbered-operand support.

The selection form is described in the
[GNU C Library output-conversion syntax](https://sourceware.org/glibc/manual/latest/html_node/Output-Conversion-Syntax.html).
CMotive keeps its own bounded values, checked types and exact-used-slot rules;
no numbered format or user argument list is forwarded as native varargs.
[Native cases](../tests/test_host_services.c),
[interpreted cases](../tests/test_formatted_output.py), and
[compiled-library cases](../tests/test_format_library.py) cover reordering,
reuse, field selection, type errors, failure atomicity and the existing limits.

## Bounds and complete-request validation

The new typed request has these limits:

| Item | Bound |
| --- | --- |
| Format text | At most **4096 bytes**, excluding its terminating NUL. |
| Typed values | At most **32 slots total**, including dynamic width and precision slots. The format and destination parameters are not value slots. |
| Conversions | At most 32, including repeated numbered conversions. Star operands use typed slots; numbered operands may reuse a slot. |
| Rendered payload | Less than **1 MiB**: at most 1,048,575 bytes, with one additional byte available for the staging terminator. |
| Destination | Must contain the complete payload and final NUL within its remaining managed capacity. |

Static width/precision and the magnitude of a dynamic width are checked against
the managed bound before rendering. The final payload bound still applies to
the sum of every literal and conversion. A field width of 1,048,576 therefore
cannot produce a successful output. A destination subview uses the capacity
remaining after its offset. An exact fit succeeds; bytes after the written
terminator remain unchanged. [Bounds](../src/host_services.h),
[boundary tests](../tests/test_host_services.c).

The entire format and exact consumption of the value slots are validated before
the operation publishes output. Missing or extra values, signedness/type
mismatches, unsupported conversions, stale strings, unterminated strings,
invalid widths/precisions and insufficient destination capacity fail without
emitting a formatted prefix or changing the destination. In particular, empty
format text with nonempty values is an error in the new typed API. Literal-only
text, `%%` and empty text work with an empty collection or zero-value request.

The bridge snapshots the format and string inputs into bounded native storage,
then the renderer stages the complete result. The destination may alias a
captured input string or the format text: successful rendering uses those input
snapshots. The return value counts output bytes, excluding the final destination
NUL. An embedded `%c` zero still counts as a payload byte and does not discard
subsequent output bytes. [VM bridge](../src/host_bridge.c),
[aliasing and atomic-failure tests](../tests/test_format_library.py),
[direct gateway fixtures](../tests/test_format_bridge.c).

These guarantees apply to the formatting operation. Side effects in the user's
argument expressions happen during normal evaluation and are not rolled back
if later validation fails. An OS write or flush failure can occur after some
external bytes have already been transferred. Such failures use the documented
failure result and host error state; no file/terminal rollback is promised.

Calls through host output services and VM `Print`/`Println` must retain source
order, including calls without newline characters. The alternating-output
regressions were added after a real 0.7 candidate buffering failure. They are
required qualification checks for the corrected host output path, independently
of formatting validation. [Output-order regressions](../tests/test_formatted_output.py),
[write/flush failure controls](../tests/test_host_services.c).

## Stream state and legacy APIs

An ordinary `OStream` retains its own format reference. `ExpectValues` validates
the new syntax before storing the reference; a failed call leaves the prior
format intact. Mutating the underlying format buffer later does not bypass
validation: the complete format is checked again at write time. Two streams can
use different formats independently.

`WriteFormat(format, &values)` returns the byte count without changing the
stream's stored format. Its fluent counterpart `writeFormat` returns the stream
pointer. `write(&values)` also returns that pointer, while `ExpectValues` is
Void and `expectValues` is fluent. [Stream API](../stdlib/include/Sys/IO.HMOT),
[stream-state tests](../tests/test_format_library.py).

Existing interfaces retain their previous semantics:

- `Printf(format)` and `Sprintf(destination, format)` with no collection accept
  literal text and `%%`; they do not infer missing conversion values.
- Ordinary `OStream.Expect`/`expect` keeps the legacy single-value format
  validator. Use `ExpectValues` for a multi-value collection.
- Implicit `cout.write(value)` with exactly one value retains the legacy
  single-value route, including default formatting for an empty format and its
  **less-than-240-byte** format bound. Literal-only formats retain their old
  behavior of consuming no conversion while ignoring that single value.
- The new zero/multiple-value implicit console route, direct typed requests,
  and collection overloads use the 4096-byte format bound and exact slot
  consumption. For one value with that new contract, use a one-slot collection
  or the direct typed operation.
- Bare `cout.write(a, b)` without a matching format does not guess how to join
  its values. It fails the new exact-consumption check.

This compatibility split was introduced in 0.7 and remains in 0.8. It does not
make ordinary declared methods variadic. [Compiler routing](../src/compiler.c),
[legacy compatibility controls](../tests/test_formatted_output.py),
[ordinary Sys tests](../tests/test_sys_stdlib.py).

## Header-free linkage and function pointers

Compile the shipped Sys library, then link its interface and bytecode into a
consumer. The consumer need not include the original header bodies:

```sh
CMotiveBCC stdlib/Sys.CMOT -I stdlib/include --library --module Sys -o stdlib/Sys.exz
CMotiveBCC consumer.CMOT --link stdlib/Sys.exz -o consumer.exz
CMotive consumer.exz
```

```text
#####CMotive
Package Consumer;
Fptr Int32 Output format : Char* values : Const Sys::IO::FormatArguments* ();
I32 main () {
    values : Sys::IO::FormatArguments;
    values.Add((Int)42).Add("linked");
    output : Output = Sys::IO::Printf;
    Return output("%d:%s\n", &values) == 10 ? 0 : 1;
}
#####CMotive-End
```

This prints `42:linked` followed by a newline. Overload selection follows the
declared Fptr signature, including the Const collection parameter. Imported
Formatter/OStream methods and qualified Stdio forwarding overloads are also
tested without source headers. The current tool images, libraries and their
consumers must use ABI 7. Rebuild ABI 6 and earlier archives together; older
module ABIs are rejected. EXZ container format 2 remains unchanged.
[Header-free execution](../tests/test_format_library.py),
[ABI contract](EXZ-FORMAT.md).

## Boundaries still excluded

The output parser rejects `%n`, `%p`, native wide-string/character conversions,
mixed numbered/sequential forms, invalid or skipped argument positions, locale
grouping flags, unknown extensions and malformed/unterminated conversions.
Non-string pointers, callbacks, opaque
handles and arbitrary class values cannot become typed scalar output arguments.
The new API does not accept or expose native addresses, a native `va_list`, or
unvalidated C varargs.

Input formatting remains separately bounded. This work does not add arbitrary
multi-destination `scanf`/`cin.read` parsing or change its partial-input semantics.
Native ABI argument promotions/truncation, simultaneous native task callbacks,
unsupported numeric hosts, broader library scope and production qualification
remain explicit obligations. The runtime continues to target trusted
compiler-generated bytecode rather than acting as a hostile-code sandbox.
[Language boundaries](ORIGINAL-LANGUAGE-BOUNDARIES.md),
[follow-up work](PRODUCTION-FOLLOWUP.md).

## Verification status

The checked-in suites are [test_formatted_output.py](../tests/test_formatted_output.py),
[test_format_library.py](../tests/test_format_library.py),
[test_format_bridge.c](../tests/test_format_bridge.c) and
[test_host_services.c](../tests/test_host_services.c). Candidate focused runs
are diagnostic evidence; final integrated execution must use the current
compiler, VM, host services, command images, libraries and test identities.
The source-order regression introduced during the historical 0.7 batch remains
part of current qualification. Consult the current verification/readiness reports
for the executed aggregate, sanitizer, race, distribution and native-platform
decisions. This API document itself is not a successful qualification receipt.
