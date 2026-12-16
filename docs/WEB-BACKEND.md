# Sys::Web: managed web data utilities

`Plugin Sys::Web;` provides UTF-8 URL/form codecs, HTML escaping, ordered form
fields, ordered HTTP headers, cookie serialization, HTTP status metadata and a
deterministic filename-to-media-type table. The implementation performs no
network, filesystem or process actions and needs no additional native library.

The interpreted interface is `stdlib/include/Sys/Web.HMOT`. It carries the
case-sensitive CMotive source envelope and is compiled into the interpreter's
bytecode library/application archives by the existing EXZ pipeline. Its typed
host operations are registered in `src/web_intrinsics.def`; opaque resources
belong to the VM host context and expose no native address. This packet does not
add another source execution path or a native CMotive linkage mechanism.

This is a defined CMotive API informed by useful Python and PHP facilities. It
does not execute Python/PHP code or promise those languages' coercions, exception
types, optional extensions, complete standard libraries or permissive parsing.

## Example

```text
#####CMotive
Plugin Sys::Web;

I32 main () {
    web : Web;
    fields : FormFields;
    fields.Parse("tag=one&tag=two&empty=");
    fields.Add("message", "hello world");
    Println(fields.Encode());

    headers : HttpHeaders;
    headers.Add("Content-Type", "application/json");
    headers.Add("Set-Cookie",
        web.Cookie("__Host-session", "example-value", "/", "",
                   -1, True, True, "Lax"));
    Println(web.EscapeHtml("<example>"));
    Return 0;
}
#####CMotive-End
```

Compile with `CMotiveBCC example.CMOT -I stdlib/include -o example.exz` and run
with `CMotive example.exz`. `HttpHeaders.Encode()` returns fields ending in CRLF;
it does not produce a status line, a final blank line or an HTTP response body.

## Common contracts

Text arguments must be non-Null, bounded NUL-terminated strings containing valid
UTF-8. The native boundary validates overlong encodings, surrogate encodings,
out-of-range Unicode scalars and truncated sequences. Empty strings are valid
where the individual operation permits them. No Unicode normalization or
locale-specific conversion is performed.

Native result strings are **GC-managed snapshots**. The caller may retain and
mutate a snapshot independently of a collection, including after the collection
is closed. Do not pass these strings to `freePtr`. The native bridge copies the
result into managed storage and releases its temporary native allocation.

Malformed input, wrong resource kind, stale handles, invalid indexes, allocation
failure and resource limits produce a diagnostic and halt the host call. No
partial result is published. Invalid collection additions leave the existing
collection intact; parsing stages a new collection before registering it.
Successful web operations set host LastError to zero. Rejected web operations
set EINVAL; the diagnostic is the detailed error contract. Callers must not use
LastError to distinguish allocation, encoding and limit failures.

`FormFields` and `HttpHeaders` own their handles. Their destructors close those
handles. Explicit `Close()` is idempotent at the class surface because it clears
the stored handle; native close of a nonzero stale ID is rejected. `Clear()`
creates a fresh collection. Both owning classes are declared `NonCopyable`:
the compiler rejects copying an existing owner, assignment and returning an
existing owner by copy, including copying an enclosing value that contains an
owner. Fresh construction and a fresh factory result can transfer ownership
without copying an existing owner. Use collections in place or pass pointers to
helpers. Linked interfaces preserve this restriction in interpreter module ABI
7; see [NonCopyable semantics](NONCOPYABLE.md). The context also frees resources
still open when the VM exits.

## Web methods

| Method | Result and behavior |
| --- | --- |
| `EncodeComponent(text)` | Percent-encode UTF-8 bytes; retain ASCII letters, digits and `-._~`. Use `%20` for spaces. |
| `DecodeComponent(text)` | Decode one percent-encoding layer; literal `+` remains `+`. |
| `EncodeForm(text)` | Component encoding with space encoded as `+`. A literal plus becomes `%2B`. |
| `DecodeForm(text)` | Decode one layer and convert literal `+` to space. |
| `EscapeHtml(text)` | Escape `&`, `<` and `>` for HTML text content. |
| `EscapeAttribute(text)` | Also escape `"` and `'`, for quoted HTML attribute content. |
| `HeaderNameValid(text)` | Boolean: nonempty ASCII token, at most 256 bytes. |
| `HeaderValueValid(text)` | Boolean: at most 8192 bytes; permit HTAB, visible characters and valid UTF-8; reject other C0 controls and DEL. |
| `Cookie(name,value,path,domain,max_age,secure,http_only,same_site)` | Serialize one cookie field value; options are described below. |
| `StatusReason(code)` | Fixed English phrase, or Null for an unlisted code in 100..599. |
| `StatusClass(code)` | Integer 1..5 for code 100..599. |
| `MimeType(filename)` | Deterministic fixed-table extension lookup; fallback `application/octet-stream`. |

All methods above return `Char*` except the validation methods (`Boolean`) and
`StatusClass` (`Int`). Malformed UTF-8 or Null text is an invalid argument even
to a validation method; a valid text string containing a prohibited HTTP
character returns False from that validator.

### Codec and HTML details

Percent encoding emits uppercase hexadecimal. Decoding accepts either case.
`%`, `%0`, `%Q0`, decoded NUL (`%00`) and invalid decoded UTF-8 are errors. The
codec never silently truncates a result or replaces invalid text. Its strict
decoding is deliberately narrower than Python/PHP helpers that preserve or
replace some malformed inputs.

Examples:

| Input | Component encoding | Form encoding |
| --- | --- | --- |
| `a b+c/d` | `a%20b%2Bc%2Fd` | `a+b%2Bc%2Fd` |
| `München` | `M%C3%BCnchen` | `M%C3%BCnchen` |
| `~._-` | `~._-` | `~._-` |

`DecodeComponent("%252F")` returns `%2F`, not `/`. These functions operate on
individual components; they do not validate an entire URL, resolve a relative
URL, normalize a path or determine whether a network destination is allowed.

HTML output always escapes an ampersand, so `&amp;` becomes `&amp;amp;`.
`EscapeAttribute` emits `&quot;` and `&#x27;` for quotes. HTML escaping does not
provide JavaScript, CSS or URL-context encoding and does not sanitize HTML
markup. Unicode text is preserved without normalization.

Text input and output are bounded by the existing managed allocation limit:
1,048,575 content bytes plus one terminator. Expansion is checked before
allocation, so a large input can be accepted by a form codec yet exceed the
component codec's output limit.

## FormFields

`FormFields` is an ordered sequence of name/value strings. Duplicates, empty
names and empty values are preserved; names are case sensitive.

| Method | Contract |
| --- | --- |
| `Parse(text)` | Replace the collection using defaults of 4096 segments and 1,048,575 input/content bytes; return the resulting count. |
| `Parse(text,max_fields,max_bytes)` | Explicit bounds: fields 1..4096; bytes 1..1,048,575. |
| `Add(name,value)` | Append one pair and return the new count. |
| `Count()` | Number of stored pairs. |
| `NameAt(index)`, `ValueAt(index)` | Snapshot at zero-based index; out-of-range indexes are errors. |
| `Find(name,start)` | First matching index at or after start, or -1. Start must be in 0..Count(). |
| `GetFirst(name)` | First value snapshot, or Null when absent. |
| `Encode()` | Join encoded pairs with `&`, each spelled `name=value`. |
| `Clear()` | Replace with an empty collection using default limits. |
| `Close()` | Release the handle and set it to Null; return zero. |

Parsing splits on `&` only, then on the first `=` within each nonempty segment.
A segment without `=` has an empty value. Empty segments are ignored in the
result but count toward the segment limit, including a trailing segment after
`&`. Empty input has zero segments. Semicolons, dots and bracket characters are
literal data; PHP-style nested arrays and key rewriting are not performed.

For example, `tag=one&tag=two&empty=&=blank&flag` gives five pairs and encodes as
`tag=one&tag=two&empty=&=blank&flag=`. `a=b=c` is one pair with value `b=c`.

The byte limit bounds encoded parse input and the aggregate decoded name/value
bytes retained by the collection. Later Add operations share the retained-byte
budget. Terminators and collection bookkeeping are additionally bounded by the
field limit. Serialization obeys the global result-text limit; it can be longer
than the original input or the configured retained-byte budget.

Use `Find(name,index+1)` to iterate duplicates. There is no automatic comma
joining, deduplication, scalar coercion or nested object creation.

## HttpHeaders

`HttpHeaders` has `Add`, `Count`, `NameAt`, `ValueAt`, `Find`, `GetFirst`, `Encode`,
`Clear` and `Close` with the same collection conventions as FormFields.
Header-name lookup is ASCII case insensitive, while original spelling, order
and duplicates are preserved. `Set-Cookie` remains a sequence of separate
fields. Header values are not trimmed, folded or comma-joined.

An Add operation validates both arguments before modifying the collection.
Names must match the ASCII HTTP token character set. Values may contain HTAB
but not CR, LF, other C0 controls or DEL. This initial text interface requires
valid UTF-8 for non-ASCII field values; it does not represent arbitrary
non-UTF-8 `obs-text` bytes.

Limits are 256 bytes per name, 8192 bytes per value, 1024 fields and 65,536 bytes
for all serialized fields including `: ` and CRLF. Each emitted field is
`name: value\r\n`. An empty collection serializes to the empty string. There is
no status line or terminating blank line, and no request framing/parser API is
implied by the existence of this collection.

## Cookie serialization

`Web.Cookie` returns a **field value**, suitable for `headers.Add("Set-Cookie",
value)`. It never sends a response by itself.

- Name: nonempty token, up to 256 ASCII bytes.
- Value: valid UTF-8, encoded with the component codec. Spaces become `%20`,
  and an empty value remains empty rather than implicitly deleting a cookie.
- Path: empty to omit, otherwise an absolute ASCII path starting with `/`.
  Whitespace, controls, non-ASCII characters, comma and semicolon are rejected.
- Domain: empty to omit, otherwise ASCII DNS-style labels, optionally preceded
  by one dot. Label and total-length bounds are enforced. No DNS or public
  suffix lookup is performed; no relationship to the response host is inferred.
- Max-Age: -1 omits the attribute; 0 requests immediate expiration; other
  nonnegative signed 64-bit values are serialized as decimal seconds.
- Secure and HttpOnly: Boolean flags; native intrinsic values must be 0 or 1.
- SameSite: `""`, `"Lax"`, `"Strict"` or `"None"`, case sensitive. None requires
  Secure. Empty omits the attribute.

Names beginning `__Secure-` require Secure. Names beginning `__Host-` require
Secure, `Path=/` and an omitted Domain. The entire field value must fit in 4096
bytes. Attribute order is Path, Domain, Max-Age, Secure, HttpOnly, SameSite.
There is no Expires date, Partitioned attribute, request-cookie parser, browser
cookie jar or automatic session persistence in this packet.

These rules are an explicit serializer contract. Cookie scope still depends on
the response origin and user agent; successful serialization does not mean a
browser accepted or stored the cookie.

## Status and MIME metadata

Status codes outside 100..599 are rejected. The source contains a fixed phrase
table for common registered/historical statuses; unlisted valid codes return
Null. It is not a dynamically updated IANA registry. No semantics such as
response-body suppression or retry behavior are implemented by the lookup.

MimeType accepts a **filename/path**, not a URL. It uses the final extension
after the last `/` or `\`, compares ASCII case insensitively and consults a
shipped table for common web text, image, font, media and archive extensions.
It does not strip URL query/fragment text, inspect file contents, read the host
MIME database or infer a Content-Encoding header. A name such as `file.js?q=1`
therefore yields `application/octet-stream`.

## Test scenarios and execution

`tests/test_web_backend.c` exercises the real host implementation and shared
resource registry. It covers golden vectors, all non-NUL ASCII round trips,
malformed percent sequences, UTF-8 boundary classes, expansion limits,
duplicate/empty query fields, transactional rejection, snapshots surviving
resource close, stale/wrong-kind handles, resource exhaustion, header count and
exact serialized-byte boundaries, cookie policy and exact size limits, status
classes, and deterministic MIME lookup.

`tests/test_web_backend.py` compiles programs with CMotiveBCC, loads the produced
EXZ files with CMotive and executes the actual Parrot host bridge. It checks all
public class families, deterministic differential codec/HTML/query cases
against Python standard-library results for their documented overlap, failure
propagation, snapshot ownership and enough scoped resource lifetimes to exceed
the shared handle limit if cleanup is missing. It honors
`CMOTIVE_TEST_COMPILER` and `CMOTIVE_TEST_VM` for qualified runtime builds.

Run the integration suite after rebuilding the interpreter and stdlib:

```sh
python3 tests/test_web_backend.py
```

The native suite should be linked with the same host extension sources and
dependency flags as `host_services.c`, then run in ordinary and ASan/UBSan
builds. `CM_WEB_TEST_DIRECT` exists for isolated development before central
registry integration; the normal test path exercises the registered typed
dispatch. A LeakSanitizer environment restriction must be recorded as blocked;
disabling leak detection is not evidence that a leak test passed.

## Research baseline and follow-up scope

Python 3.15.0 and PHP 8.2.0 inform API coverage, not runtime compatibility.
Live Python `/3.15/` docs and the PHP manual include later patches/releases, so
version-added and changelog entries matter. Useful references are:

- [Python URL/form APIs](https://docs.python.org/3.15/library/urllib.parse.html)
- [Python HTML utilities](https://docs.python.org/3.15/library/html.html)
- [Python HTTP status metadata](https://docs.python.org/3.15/library/http.html)
- [Python media-type lookup](https://docs.python.org/3.15/library/mimetypes.html)
- [PHP form encoding](https://www.php.net/manual/en/function.http-build-query.php)
- [PHP HTML escaping](https://www.php.net/manual/en/function.htmlspecialchars.php)
- [PHP cookie options and changelog](https://www.php.net/manual/en/function.setcookie.php)
- [PHP extension categories](https://www.php.net/manual/en/extensions.membership.php)

JSON, dates, hash/HMAC/secure randomness, password hashing, compression, SQLite,
XML, Unicode/regex, streaming MIME/multipart and a server/gateway lifecycle are
separate packets. Reuse existing CMotive functionality when it already provides
the intended contract, and qualify each native dependency and bridge. Python's
removed `cgi`/`telnetlib` modules and PHP's deprecated `utf8_encode`/`utf8_decode`
should not be counted as new compatibility targets. PHP's `json_validate`
(8.3+) and cookie Partitioned option (8.5+) are beyond the requested 8.2 baseline.

Passing this packet's tests establishes these web data operations on the tested
build. It does not establish full language, network protocol, web-server,
cross-platform or production qualification for the entire interpreter.
