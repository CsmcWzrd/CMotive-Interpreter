# ICU Unicode adapter

This is the API contract integrated for CMotive 0.9.0-dev. Current ICU/native/EXZ
execution and actual data-version observations are recorded in the validation
report. The original unexecuted candidate remains preserved separately.

The adapter adds a stateless, ordinarily copyable **`Sys::Unicode`** class.
It uses the private ICU79.1 common/data C ABI for strict UTF-8 validation,
NFC/NFD/NFKC/NFKD, case folding and explicit-locale lower/upper casing. It does
not introduce a second language runtime, ICU native pointers, class-owned
provider handles, full Python/PHP internationalization equivalence, collation,
calendars, title casing, transliteration, grapheme indexing or implicit locale
selection.

## Text and return-value contract

Text arguments are bounded byte buffers with explicit byte counts. Outputs
use a bounded mutable byte buffer plus the caller's requested byte capacity.
Counts include interior NUL bytes and exclude the private extra terminator.
Payloads never use `strlen`, substitution decoding or a NUL-terminated text ABI.

| Method | Proposed result |
| --- | --- |
| `ValidateUTF8(input, count)` | 0 for complete valid UTF-8; a negative error otherwise |
| `NormalizeSize(input, count, form)` | Required UTF-8 bytes within the fixed policy, or a negative error |
| `Normalize(input, count, form, output, capacity)` | Bytes committed, or a negative error with no output change |
| `NFC`, `NFD`, `NFKC`, `NFKD` | Named write conveniences with the same input/count/output/capacity arguments |
| `FoldSize(input, count, special_i)` | Required bytes for the selected folding policy |
| `Fold(input, count, special_i, output, capacity)` | Complete folded bytes or a negative error |
| `LowerSize` / `UpperSize(input, count, locale)` | Required bytes using an explicitly supplied locale |
| `Lower` / `Upper(input, count, locale, output, capacity)` | Complete cased bytes or a negative error |
| `ErrorText(code)` | Bounded static description of an adapter result code |

Normalization forms are **0 NFC, 1 NFD, 2 NFKC, 3 NFKD**; no other values are
accepted. Folding accepts **0 default** or **1 ICU
`U_FOLD_CASE_EXCLUDE_SPECIAL_I`**, the explicit special-I/Turkic mappings.
Folding is locale independent. Plain folding is not NFKC_Casefold and does not
silently remove default-ignorable characters. Lower/upper process the whole
text for contextual rules, including Greek final sigma and Lithuanian dots.

Successful empty output is zero, not failure. Validation also returns zero on
success; it is deliberately not a Boolean `IsValid` API that would confuse
provider failures with invalid input. A short write returns a capacity error;
passing output capacity zero does **not** become an implicit size query.
Use the separate `*Size` method. An empty write with capacity zero succeeds.

Size queries run the same bounded conversion/transformation/staging pipeline
and discard its final private bytes. They are exact within the policy, not
cheap upper-bound estimators, memory reservations or a promise of successful
later allocation. If the result exceeds the output/intermediate ceiling, the
query returns a limit error instead of an out-of-policy size.

Only after the full operation succeeds are the result bytes copied into the
destination. No terminator is copied. Bytes after the result remain unchanged.
Invalid text, locale, mode, bounds, allocation, provider status or capacity
leave every destination byte unchanged. Exact and partially overlapping
input/output buffers are supported by staging the original input and final
result privately; no normalization call aliases its source and destination.

The strict input conversion includes all bytes after an interior NUL. It
rejects overlong encodings, surrogate encodings, out-of-range code points,
stray continuations and truncated sequences. U+0000 and supplementary
characters remain ordinary text. All lengths are bytes at the CMotive
boundary and UTF-16 code units only inside the adapter. No character or
grapheme index is inferred from a byte count.

## Explicit locale policy

Lower/upper require the caller to pass a locale. **`""` means explicit root;
`Null` is rejected.** Production code never calls `uloc_getDefault`, sets an
ambient default, adds likely subtags, negotiates locales or retries with a
different locale.

Nonempty locale input must contain at most **255 ASCII bytes**, using only
letters, digits and hyphens. No trimming, decoding, POSIX suffixes, underscores,
`@` keywords, non-ASCII text or Accept-Language parsing is performed. The
existing bounded `s` gateway also rejects embedded NUL before dispatch.

The adapter copies the tag, calls public `uloc_forLanguageTag` and requires
complete input consumption. It then calls public `uloc_getBaseName` on that
converted ID, preserving language/script/region/variant components while
removing keyword metadata. Each conversion has a separate 1,025-byte buffer
and permits at most 1,024 result bytes with a checked terminator. Every
nonzero status, including warnings, is rejected in these locale phases.

The base-name step matters: `tr-u-ca-gregory` can convert to
`tr@calendar=gregorian`, while the pinned casing selector does not use `@` as
its language separator. Public base-name extraction supplies `tr` to casing.
No internal `ulocimp_*`, `ucase_*` or C++ helper is called by the adapter.

| Tag | Source-derived intended behavior; future tests remain unexecuted |
| --- | --- |
| `""`, `und` | Root casing with a non-null empty locale |
| `tr`, `TR`, `tr-Latn-TR` | Turkish language rules; script/region preserved through conversion |
| `tr-u-ca-gregory`, `tr-x-demo` | Fully parse, remove keyword metadata, case with Turkish base |
| `und-Latn-US` | Preserve script/region but select generic casing |
| `x-elmer`, `root` | Conversion/base-name composition reaches root |
| `bogus` | ICU-accepted unknown language spelling; generic casing rules |
| `i-default` | ICU compatibility mapping with an English base; never the ambient default |
| `i-navajo-latn-us` | ICU's retained grandfathered-prefix compatibility acceptance |
| Duplicate Unicode extension keys | ICU can fully consume these and retain the first key value; keyword metadata does not alter this casing surface |
| Duplicate variants/singletons or malformed trailing subtags | Partial parsing is rejected even if ICU returned a successful prefix |

This is **ICU79.1 full-consumption language-tag behavior**, not an independent
strict BCP47/IANA/UTS35 validator or a guarantee of locale-resource availability.
Unknown languages selecting generic rules are normal casing behavior, not use
of a process default or a tolerated `U_USING_DEFAULT_WARNING`. This limited
base-name policy must not be reused blindly for future calendar/collation APIs.

## Errors and size-preflight status

| Result | Meaning |
| --- | --- |
| -11000 | Invalid buffer/count, normalization form, folding option or destination bounds |
| -11001 | Input is not complete strict UTF-8 |
| -11002 | Intermediate/output/scratch or bounded locale-output limit |
| -11003 | Adapter or provider allocation failure |
| -11004 | Unexpected provider status, including unexpected warnings |
| -11005 | Invalid/partial locale tag or a null locale |
| -11006 | Destination capacity insufficient; no bytes committed |
| -11007 | Inconsistent provider length, termination or transformation result |

Normally returned operation errors also update host LastError; successful
validation/transform/size calls clear it. Invalid typed gateway values, unknown
intrinsics and an unavailable/failed provider initialization are **host errors**
that halt dispatch. Do not represent those as catchable negative transform
results. Malformed managed buffers can therefore halt before the adapter sees
them. The 1 MiB gateway ceiling still applies independently.

Every ICU phase starts with `U_ZERO_ERROR`. Positive-size, zero-capacity text
preflight must return `U_BUFFER_OVERFLOW_ERROR`. The exact release's
`u_terminate*` helpers return `U_STRING_NOT_TERMINATED_WARNING` when an empty
result exactly fills zero capacity. The adapter accepts that warning **only
for a zero-length text preflight**; `U_ZERO_ERROR` is also allowed for that
empty preflight. A positive length with the termination warning, any other
warning, inconsistent length, or unexpected status fails.

The real conversion/transform gets an extra checked terminator slot and must
return exact `U_ZERO_ERROR`, the preflight length and the expected terminator.
Locale conversion never uses the text-preflight exception. Its exact-fill
warning is an error, not evidence of a safely terminated locale.

## Initialization, metadata and lifetime

All availability/version/data queries and all text operations enter
`cm_unicode_initialize`, the same process-wide `pthread_once` or Windows
`InitOnce` guard. An optional early native startup call uses this identical
guard; lazy calls cannot skip it. Static `ErrorText` lookup uses no ICU API and
does not require initialization.

Inside the single initialization attempt, the adapter first applies
**`UDATA_NO_FILES`**, then calls `u_init`, verifies the source-pinned code and
Unicode versions, retrieves the actual data-version resource, obtains the four
borrowed normalizers, and runs small normalization/folding/keyTypeData/Turkish
casing readiness vectors. `u_init` alone checks only part of the data, and
successful locale conversion alone can hide missing key-type mappings; neither
is treated as a complete health check.

| Metadata method | Proposed behavior |
| --- | --- |
| `Available()` | True only after the entire initialization profile succeeds |
| `Version()` | Formatted actual `u_getVersion` result; expected code profile 79.1 |
| `UnicodeVersion()` | Formatted actual `u_getUnicodeVersion`; source profile 18.0 |
| `DataVersion()` | Formatted actual `u_getDataVersion` result; **no numeric value has yet been observed or assumed** |
| `InitializationError()` | Empty after success; bounded cached stage/status diagnostic after failure |

Failed initialization remains cached for the process lifetime. Removing an
environment condition or creating a new interpreter context does not retry it.
Version/data methods return `unavailable` while unavailable; operational calls
halt with the retained initialization diagnostic. The Windows once callback
returns `TRUE` after completing the attempt even when the provider failed;
returning `FALSE` would incorrectly permit a retry. No Windows execution is
claimed by this candidate.

This requires exclusive startup control of the private ICU instance. Public
ICU APIs do not reliably reveal or repair an earlier/concurrent foreign data
load before the no-files setting. **Foreign global reconfiguration and
`u_cleanup` are forbidden for the entire initialized adapter lifetime.** A
completed once guard cannot detect or recover foreign cleanup that invalidates
borrowed normalizers. An embedding application that cannot establish this
condition is outside the supported initialization contract.

ICU singleton normalizers are borrowed immutable process-lived objects. The
adapter never closes them, calls `u_cleanup`, substitutes global memory/mutex
functions, or destroys global ICU state when a host context ends. Per-call
scratch is freed on success and every error path. The class owns no resource,
so normal value copies are safe. Independent contexts may use the shared
initialized provider concurrently; mutation of any one host context retains
the existing caller-serialized rule. No async cancellation or fork-after-thread
contract is added.

## Resource and provider scope

| Resource | Candidate ceiling |
| --- | --- |
| Managed input bytes | 1,048,576, also bounded by the existing gateway |
| Input UTF-16 units | 1,048,576 |
| Transformed UTF-16 units | 1,048,576 |
| Output UTF-8 bytes | 1,048,576 |
| Adapter live scratch allocation requests | `6 * 1,048,576 + 16` bytes |
| Locale input | 255 ASCII bytes |
| Converted locale and base name | Separate 1,024-byte results plus terminators |

Every signed/count conversion, extra terminator, multiplication and allocation
addition is checked. The scratch counter measures only adapter heap requests;
fixed stack arrays, VM buffers, allocator metadata, ICU internal preflight
allocations and process-global caches are outside it. Normalization preflight
can allocate internally before returning a size, so post-preflight counting
is not a cap on all provider allocation. These limits are neither RSS nor
wall-clock guarantees and still require future workload qualification.

The private runtime uses real `icuuc` plus real generated `icudata`, preserving
versioned `_79` symbols. The provider recipe requires C++17, shared libraries,
real library-packaged data, tools needed to build that data, and plugins/dynamic
plugin loading disabled. There is no runtime download, plugin, filesystem data
package or system-ICU fallback. `UDATA_NO_FILES` governs ICU data lookup; the
operating system still loads the explicitly staged shared libraries normally.

When `CMOTIVE_HAVE_UNICODE` is absent or zero, availability is false, all
version/data strings are `unavailable`, and the initialization diagnostic names
the missing external profile. Operational intrinsics fail explicitly. Static
adapter error labels remain callable. The full upstream Unicode/ICU data and
third-party notices remain separately licensed; the provider is not relicensed
under Boost.

## Future header-free example

```cmotive
#####CMotive
I32 main () {
    unicode:Sys::Unicode;
    input:Uchar[3]={101,204,129};
    output:Uchar[2];
    If(!unicode.Available()) {Println(unicode.InitializationError());Return 1;}
    If(unicode.ValidateUTF8(input,3)!=0) {Return 2;}
    If(unicode.NormalizeSize(input,3,0)!=2) {Return 3;}
    result:Int=unicode.NFC(input,3,output,2);
    If(result<0) {Println(unicode.ErrorText(result));Return 4;}
    Return result==2 && output[0]==195 && output[1]==169 ? 0 : 5;
}
#####CMotive-End
```

After future integration and coherent command/library rebuild:

```sh
CMotiveBCC unicode-example.CMOT --link stdlib/Sys.exz -o unicode-example.exz
CMotive unicode-example.exz
```

The marked source and interpreted EXZ library/command rules remain unchanged.
The complete isolated packet records exact source hashes, native/EXZ scenario
declarations and the remaining acceptance steps. Primary reference APIs are
[ICU strings](https://unicode-org.github.io/icu-docs/apidoc/released/icu4c/ustring_8h.html),
[normalization](https://unicode-org.github.io/icu-docs/apidoc/released/icu4c/unorm2_8h.html),
[locales](https://unicode-org.github.io/icu-docs/apidoc/released/icu4c/uloc_8h.html)
and [initialization](https://unicode-org.github.io/icu-docs/apidoc/released/icu4c/uclean_8h.html).
Those rolling pages may change; the retained ICU79.1 files govern this draft.
