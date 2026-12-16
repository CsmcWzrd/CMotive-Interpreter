# Bounded PCRE2 regular expressions

This is the API contract integrated for CMotive 0.9.0-dev. Current provider,
native and EXZ execution results are recorded separately in the validation
report. The original unexecuted candidate remains preserved as history.

The adapter adds `Sys::Regex::RegexPattern` and `Sys::Regex::RegexMatch`, both
`NonCopyable`, backed by a private, dynamically linked PCRE2 10.49 8-bit library.
It offers one search/anchored match and copied capture access. It does not claim
Python `re` or PHP regex compatibility, JIT, global replacement, iteration,
named-capture lookup, partial matching, callable user callbacks, or portable
serialization of native compiled patterns.

## Modes and syntax

`CompileUTF8(buffer, byte_count[, flags])` selects strict UTF-8 and UCP with
PCRE2's Unicode 17.0.0 data. `CompileBinary(buffer, byte_count[, flags])` treats
bytes as bytes, including NUL and invalid UTF-8. The common
`Compile(buffer, byte_count, mode, flags)` accepts only mode 0 (Unicode) and
mode 1 (binary). Both inputs are bounded byte buffers; they are not implicit
NUL-terminated strings. Ordinary string literals can supply a buffer when the
caller gives an explicit count, but embedded NUL should use an array/file.

| Flag | Meaning |
| --- | --- |
| 1 | Case-insensitive matching |
| 2 | Multiline anchors |
| 4 | Dot matches LF as well |
| 8 | Extended pattern syntax |

Flags may be combined; all other bits and negative values are rejected.
`Flags()` reports the caller's four flag bits, not an expansion of inline
pattern directives. The syntax remains the documented PCRE2 profile; pattern
directives can modify options within that profile.

The adapter always sets `PCRE2_NEVER_BACKSLASH_C`, and the selected private
provider is also built with `PCRE2_NEVER_BACKSLASH_C=ON`. Thus `\C` is rejected
in **both** modes. Binary mode additionally sets the public `PCRE2_NEVER_UTF`
and `PCRE2_NEVER_UCP` options; omitting UTF/UCP alone would not prevent
`(*UTF)` or `(*UCP)` from changing the mode. Those contradictory directives
must fail at compilation. Unicode mode enables both UTF and UCP.

Newline is fixed to LF and `\R` to `ANYCRLF`. Compile-context settings are
checked again on the compiled pattern, so contradictory `(*CR)` or
`(*BSR_UNICODE)` directives fail with a profile error. `\R` can match CR, LF
or CRLF, not vertical tab under this profile. The provider's default character
tables are used; the adapter installs no locale-specific tables. This does not
imply Unicode classification or case folding in binary mode.

The whole Unicode pattern and whole Unicode subject are independently checked
as strict UTF-8, including bytes before a nonzero start offset. Overlong,
surrogate, out-of-range and truncated encodings fail without replacement.
U+0000 is valid. The start must be a code-point boundary or the end of the
subject; provider UTF checking remains enabled as a second check. No
`PCRE2_NO_UTF_CHECK` or invalid-UTF matching mode is exposed.

## Pattern, query and capture contracts

`Compile*` returns a Boolean. A successful compile installs a new immutable
pattern and resets its error code/offset. Failure publishes no new pattern
handle and preserves any previous compiled pattern. `IsOpen()`, `Mode()`,
`Flags()` and `GroupCount()` describe that retained successful pattern.
`ErrorCode()`, `ErrorByteOffset()` and `ErrorText()` describe the latest compile
attempt. A closed pattern has mode -1 and group count 0.

| RegexMatch operation | Result |
| --- | --- |
| `Search(&pattern, subject, count, start)` | One unanchored search from the byte offset |
| `MatchAt(&pattern, subject, count, start)` | One anchored attempt at that byte offset |
| `FullMatch(&pattern, subject, count)` | Anchored and end-anchored attempt starting at byte zero |
| Query return value | 1 matched, 0 ordinary no-match, -1 recorded compile-independent match error |
| `HasResult()` | True for a successful match **or no-match** snapshot |
| `Matched()` | True only for a successful match |
| `GroupCount()` | Full compiled inventory, including group zero, on any successful query |
| `GroupMatched(index)` | False for UNSET; true for an empty participating capture |
| `StartByte(index)`, `EndByte(index)` | Half-open byte offsets; -1 for UNSET |
| `GroupBytes(index)` | Byte count, 0 for participating empty, -1 for UNSET |
| `CopyGroup(index, destination, capacity)` | Complete byte copy without NUL terminator; -1 and no change for UNSET |

An out-of-range group on a valid result is a host error. When the wrapper has
no current result, its accessors return `False`, 0 or -1 as above without
examining a previous native snapshot. A failed new query sets `HasResult()`
false before dispatch: old bytes are never exposed as the latest result. Its
old allocation is retained privately until a replacement succeeds or `Close()`
runs, so temporary replacement requires space for both allocations. A no-match
snapshot carries the group inventory and UNSET spans but retains no subject.

Every matched snapshot owns one copy of the entire bounded subject plus an
offset vector. Captures are not duplicated for every nested group. The result
remains readable after the original buffer changes, another query runs, or
the pattern closes. `CopyGroup` validates the requested destination capacity
before writing; a short destination halts without a partial write. Zero-length
copies do not touch destination bytes.

Offsets are bytes, never character/grapheme indices. PCRE2's positive return
value is one beyond the highest participating capture, not the inventory size.
The pinned API and success implementation initialize unused trailing groups
to `PCRE2_UNSET`; the adapter reads only the compiled inventory after success.
After no-match it reads no ovector entries. A provider return of zero is an
inconsistent/insufficient vector, not no-match. Ordinary `a\Kb` may fully
consume `ab` while group zero reports only `b`; `FullMatch` does not promise
group zero begins at byte zero. The special lookaround-`\K` option is disabled.

## Returned errors versus host errors

| Failure class | Proposed observable behavior |
| --- | --- |
| Pattern syntax, invalid UTF-8, unsupported mode/flag/count/start, adapter allocation quota, capture ceiling, provider work/depth/heap errors | Native dispatch completes with a null new handle and a nonzero output error; wrapper returns `False` or -1 and stores that error. No partial snapshot is published. |
| Pattern reentry during a match | Match returns `CMR_STATE`; the busy flag is a defensive state guard, not a lock. |
| Wrong typed argument, wrong-kind/foreign/stale/closed handle, unavailable or mismatched provider profile, registry slot exhaustion, failure to establish unique internal context state | Host dispatch fails with a bounded diagnostic; the VM halts the call. Typed output cells are not guaranteed to be committed. |
| Closing an owner currently in use | Host dispatch fails; concurrent close is not supported. |
| Group index or copy destination contract error | Host dispatch fails; destination remains unchanged. |

The host-error distinction is essential: neither class error accessor should
be represented as catching a host-dispatch failure. Registry exhaustion may
set native out-cell fields before failing, but the VM bridge does not commit
those fields on the failed call. No native pointer is returned to CMotive.
`RegexPattern.Handle()` is an opaque managed capability for passing the owner
to `RegexMatch`; it is not an address, does not transfer ownership, and cannot
make arbitrary integers into valid handles.

Positive compile errors retain the provider's code and checked byte offset.
Adapter failures have offset -1. Provider negative match errors retain their
code; `PCRE2_ERROR_NOMATCH` is consumed as the ordinary no-match outcome.
Adapter errors are:

| Code | Name |
| --- | --- |
| -10000 | Argument/mode/flag/byte-offset contract |
| -10001 | Strict UTF-8 or boundary failure |
| -10002 | Adapter source/allocation quota |
| -10003 | Allocation failure |
| -10004 | Pattern contradicts fixed provider profile |
| -10005 | Capture-group ceiling |
| -10006 | Owner already in use |
| -10007 | Provider result/contract inconsistency |

Error text is a bounded static/provider diagnostic, never an echo of the
pattern or subject. A matching error updates host LastError as well; successful
compile/match/copy/close clears it. Metadata/group getters are not a promise
to clear an unrelated previous LastError.

## Proposed resource policy and exact accounting boundary

| Resource | Candidate ceiling |
| --- | --- |
| Pattern bytes | 65,536 |
| Subject bytes | 1,048,576 |
| User captures | 128, plus group zero |
| Compiled pattern | 1,048,576 bytes; provider link-size limits may be tighter |
| Parenthesis nesting | 128 |
| Variable lookbehind | 255 code units as the provider defines it |
| Match work limit | 100,000, **per possible starting position** for an unanchored search |
| Match depth | 512 |
| Backtracking-frame heap | 256 KiB |
| Provider allocation account for one pattern and its transient work | 8 MiB requested bytes plus adapter allocation headers |
| Regex allocations per host context | 32 MiB requested bytes plus adapter allocation headers and private budget object |
| Managed resources | Existing 4,096-slot registry; the private budget consumes one slot |

Every provider setter is checked. Pattern-local `(*LIMIT_...)` directives can
lower provider work/depth/heap limits, not raise the caller ceiling. The tests
declare independent lower-limit cases to verify error propagation; they do not
assert that unmeasured production values have been performance-qualified.

The 8 MiB account covers provider requests through the custom allocator. The
32 MiB account additionally covers adapter pattern objects, owned copies and
snapshots, with checked additions. The budget excludes VM input/bridge buffers,
the general host registry, provider shared read-only tables, allocator metadata
outside the adapter header, fragmentation and thread stacks. It is **not** an
RSS, process-allocation or wall-time cap. Multiple contexts have independent
quotas; the proposal adds no global process quota. An unanchored work limit
resets at each start position, so it is not one whole-search instruction or
time budget. Async execution/cancellation requires separate future work.

## Ownership and teardown

`RegexPattern` and `RegexMatch` are `NonCopyable`; pass existing owners by
reference. Existing-owner copies, assignments and returns by copy are rejected
by the compiler. Existing fresh-construction/temporary-transfer rules remain
those in `NONCOPYABLE.md`. `Close()` nulls the class field first and is
idempotent; destructors call it. Closing a pattern does not close its snapshots.

The internal `cm_host_resource_find_unique` helper locates exactly one typed
private budget, never exports its pointer or ID, and does not add a registry
kind or bypass the existing slot cap. One host context remains caller-serialized;
concurrent mutation, match and close on that context are unsupported. The
declared parallel test uses four separate contexts, not a shared owner.

Each charged allocation retains the budget independently of the singleton
registry entry. Therefore the registry may destroy the budget's slot before
pattern or snapshot slots without freeing allocator state early. Provider
allocator userdata lives inside the pattern; code, general contexts, compile
contexts and ephemeral match data/contexts are freed while that storage is
still alive. Match data is freed before any borrowed subject/code disappears.
Snapshots contain no provider pointers and need only their independently
retained budget. No JIT stack, process-global allocation map or user callback
is added.

## Disabled provider

`CMOTIVE_HAVE_REGEX` is an independent optional build switch. When absent or
zero, `Available()` returns false and Version/UnicodeVersion return
`unavailable`. Static adapter error labels remain available. Every operational
intrinsic fails with an explicit unsupported-service diagnostic. It never
fetches code at runtime or falls back to a system regex implementation.

The enabled adapter also refuses a loaded provider whose runtime configuration
does not match version 10.49, Unicode 17.0.0, 8-bit-only widths, JIT off and
permanent `\C` prohibition. These API checks supplement, and do not replace,
future file-hash, SONAME and actual dynamic-loader resolution evidence.

## Future example, not yet runnable in the frozen release

```cmotive
#####CMotive
I32 main () {
    pattern:Sys::Regex::RegexPattern;
    result:Sys::Regex::RegexMatch;
    expression:Uchar[3]={40,97,41};
    subject:Uchar[2]={120,97};
    output:Uchar[1];
    If(!pattern.CompileUTF8(expression,3)) {Return 1;}
    If(result.Search(&pattern,subject,2,0)!=1) {Return 2;}
    pattern.Close();
    If(result.StartByte(1)!=1 || result.CopyGroup(1,output,1)!=1) {Return 3;}
    Return output[0]==97 ? 0 : 4;
}
#####CMotive-End
```

After future integration, a rebuilt interpreted Sys library would allow:

```sh
CMotiveBCC regex-example.CMOT --link stdlib/Sys.exz -o regex-example.exz
CMotive regex-example.exz
```

The command and library archives remain the project's marked, padded,
XZ-compressed EXZ format. PCRE2 is a native external shared dependency, not
another language runtime or a substitute executable archive.

## Evidence and references

The isolated packet retains the exact PCRE2 10.49 header, API/limits manual,
allocator context implementation and match-success implementation with hashes.
Relevant primary documentation is [PCRE2's API manual](https://www.pcre.org/current/doc/html/pcre2api.html)
and the [official PCRE2 source release](https://github.com/PCRE2Project/pcre2/releases/tag/pcre2-10.49).
Online current manuals can change; the retained release-specific context is the
basis for this candidate. Exact anchors, test declarations and the unexecuted
acceptance sequence are recorded in the packet's `STATIC-REVIEW.md` and
`INTEGRATION.md`. No count of passing tests is supplied because none was run.
