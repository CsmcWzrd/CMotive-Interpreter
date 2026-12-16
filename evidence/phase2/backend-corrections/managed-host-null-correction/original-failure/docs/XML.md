# Bounded XML Reader and Document

This is the API contract integrated for CMotive 0.9.0-dev. It requires the
private libxml2 2.15.4 provider. Actual provider, native, EXZ and package results
are recorded in the current validation report; the original source-only
candidate and its unexecuted history remain preserved separately.

## Data contract

`OpenBytes` and `ParseBytes` take an existing managed byte array and an explicit
byte count through the `b` gateway. They copy exactly that range before provider
entry; bytes outside the range have no XML meaning. The complete copy must be
valid UTF-8 without embedded U+0000, then must be a well-formed XML 1.0 document.
XML character/name/namespace rules are separately checked by the parser. A
UTF-8 BOM is allowed; an absent encoding declaration or a case-insensitive
exact `UTF-8` declaration is allowed. Alternate declared encodings, malformed
UTF-8 and XML 1.1 are outside the profile. No string ABI is added: the existing
`s` ABI remains NUL-free, and XML itself forbids U+0000.

The input is parsed twice. A no-tree SAX preflight enforces the syntax/profile,
rejects a DOCTYPE before declarations are processed and checks bounded counters.
Only that successful immutable input can reach the Reader constructor or the
guarded DOM second pass. Every context/reader uses a per-context deny-all
resource loader; catalogs and optional I/O-producing processors must be absent
from the private provider build. The application never installs or chains a
global resource loader.

The fixed options are `XML_PARSE_NO_XXE | XML_PARSE_NONET |
XML_PARSE_NO_SYS_CATALOG`. There are no caller-supplied parser flags. `NONET`
alone is not treated as a local-file or general no-I/O guarantee. The exact
source composition, denial callback, rejected DTDs and restricted API surface
are all parts of the policy. Namespace URIs, stylesheet instructions,
schema-location attributes and XInclude-looking elements are ordinary data in
this packet. The five predefined entities and legal numeric character
references retain normal XML meaning.

`xmlCtxtReadMemory` is the public parser entry point, with a checked `int`
length, null base URL and explicit `UTF-8`. The parser's original DOM callbacks
retain parser-context user data; guards are retrieved through its public private
data accessor. The no-tree pass checks status/completion rather than requiring
a non-null DOM. The candidate does not include any provider private header.
See the exact source rationale and original/corrected review identities in
`notes/PUBLIC-API-CORRECTION.md`.

## Owner and result semantics

Both interpreted classes allocate a host owner lazily and contain only a tagged
managed handle, never a native address. First-party type tags are
`cmotive.xml.reader.v1` and `cmotive.xml.document.v1`. The shared registry checks
interpreter ownership, exact type and stale/closed state. Copying these owning
classes is rejected by the existing `NonCopyable` compiler policy.

| Operation/state | Proposed behavior |
| --- | --- |
| `Available()` / `Version()` | Check the exact runtime version and required/forbidden feature subset; return false/`unavailable` without the provider |
| First `OpenBytes` / `ParseBytes` | Return true only after the complete respective operation succeeds |
| Invalid XML/profile/adapter allocation | Return false, retain a bounded first diagnostic on the empty owner, expose no cursor/tree |
| Reopening an attempted owner | Host error until explicit `Close`; there is no implicit reuse of failed/active native state |
| `Close()` | Clear the class handle, destroy its native state once, return 1 for an existing owner; return 0 when the class has no handle |
| Reader `Read()` | 1 publishes a copied current event; 0 is EOF; -1 is a recorded parser/policy failure |
| Repeated Reader EOF/failure | Repeated 0/-1 respectively; no prior current event remains readable |
| Getter before current event / after EOF/failure | Host error; it does not return stale text |
| Document after successful parse | Own an immutable DOM and copied root local name, prefix and namespace URI; report element count |
| Wrong-kind, stale, foreign or invalid handle | Reject through the shared registry/VM gateway with a diagnostic |
| Missing provider | Only availability/version are usable; operational calls report explicit unsupported behavior |

`ErrorCode`/`ErrorText` return 0/empty for a class that never allocated an owner.
The line, column and provider-code getters require an allocated owner; they
report zero where that information is unavailable. Parser failures retain the
first specific adapter/provider diagnostic. Messages contain bounded fixed
text plus numeric domain/code/location, never raw provider messages, input
content, entity identifiers or local filenames. `CMX_MEMORY` denotes adapter
allocation failures; provider failures retain their numeric provider code.

Adapter error values are 0 success, 1 input range, 2 UTF-8/NUL, 3 declared
encoding, 4 XML version, 5 DOCTYPE, 6 resource denial, 7 limit, 8 parser failure,
10 adapter allocation and 11 provider/profile mismatch. Value 9 is reserved;
invalid call state is currently a host error rather than a returned XML parse
error. Native `Close(0)` follows the shared registry's idempotent behavior; the
class handles its own empty case before entering that native operation.

Reader names, namespace URIs, values and attributes are copied before the native
cursor advances. Returned `Char*` values are independent GC-managed snapshots
that remain valid after subsequent reads, owner close or scope exit. Attribute
snapshots include namespace declarations, exposed with an explicit flag; their
provider order is not a semantic ordering guarantee. An empty element produces
its provider Reader event and empty-element flag, not a synthesized end event.

`CopyValue` and `CopyAttributeValue` use the existing mutable `B` gateway. They
write the complete UTF-8 value without a terminator, or fail before any write
when the requested/actual capacity is insufficient. Their sizes and capacities
are bytes, not character indices. Successful zero-byte copies do not change
destination bytes. Null interpreted buffers are rejected by the existing
managed-array gateway before the XML adapter; a zero/negative/oversized count
on a real bounded array is an XML input failure.

The Reader constructor has one additional source-reviewed coexistence check:
it rejects an inherited deprecated no-blanks setting through a fresh public
parser-context options probe. It does not silently drop whitespace or mutate
global settings. The DOM/preflight paths replace callbacks after creation and
use exact options. The probe validates observed state; it does not synchronize
with external code. Simultaneous native mutation of deprecated settings during
an operation is outside the embedding contract. Per-owner operations are
synchronous and serialized; no process-global cleanup is called on close.

## Bounds and what they do not establish

| Quantity | Candidate limit |
| --- | ---: |
| Input bytes | 1 through 1,048,576 |
| Name, prefix or namespace URI | 4,096 UTF-8 bytes each |
| Element nesting | 128 |
| Attributes plus namespace declarations | 256 per element |
| Elements | 50,000 |
| Attributes plus namespace declarations | 100,000 total |
| SAX callback events / Reader events | 200,000 per operation |
| Decoded text/attribute/comment/PI payload | 1,048,576 bytes per pass |
| Copied current-event aggregate bytes | 1,048,576 |
| Bounded error message storage | 256 bytes, including terminator |

Checked counters prevent overflow; guarded callbacks stop parsing at the first
failure. A temporary event/tree is not published until all checks succeed. The
provider can still allocate temporary storage for a start tag before its SAX
callback. Callback counts depend on chunking and are an operational limit,
not an XML semantic node count. The provider's normal parser limits and
amplification factor 5 remain additional constraints; no smaller persistent
dictionary budget is claimed because the pinned parser can reset it.

These are not a whole-process allocation cap, a wall-clock deadline, a general
cancellation mechanism or proof of memory safety. The copied input, provider
state, DOM and snapshots have separate allocations. Only actual ordinary,
instrumented and external-provider qualification can supply execution evidence.

## Header-free interpreted example (not executed)

After the combined Sys library is actually rebuilt and qualified, this
example is intended to use only its exported EXZ interface:

```cmotive
#####CMotive
Int32 main () {
    document : Sys::XML::Document;
    If (!document.ParseBytes("<root/>", 7)) { Return 1; }
    If (document.ElementCount() != 1) { Return 2; }
    Println(document.RootLocalName());
    document.Close();
    Return 0;
}
#####CMotive-End
```

```text
CMotiveBCC sample-xml.CMOT --link stdlib/Sys.exz -o sample-xml.exz
CMotive sample-xml.exz
```

The independently specified expected output is `root` followed by a newline.
This example is a declaration, not an observed result; the current runtime
has not gained these exports. An acceptance run must use a staged runtime
with no `stdlib/include` tree and the exact private provider.

## Integration and qualification boundary

The source proposal declares 43 typed operations, two NonCopyable owners,
21 managed EXZ scenarios and three native profile methods. None have run.
The native harness includes host_xml.c once; other adapters must link as
explicit disabled stubs in that focused profile. Private source/build,
license, loader, missing-provider, receipt and package checks remain separate.
Adapter ASan/UBSan with leak detection disabled is not strict leak evidence.

XPath, serialization, schemas, XSLT, HTML recovery, custom resolvers and
file/URL parsing remain outside this API. Provider notices remain separate
from first-party Boost Software License 1.0. Do not claim Python/PHP parity,
whole-process memory/time guarantees or production readiness from this guide.
