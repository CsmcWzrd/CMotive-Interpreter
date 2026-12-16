# Useful Python 3.15 / PHP 8.2 backend facilities

This is an API capability map, not a claim of Python or PHP source compatibility.
CMotive programs remain CMotive source compiled to interpreter-only EXZ/PBC.
The Python and PHP runtimes are not embedded. Python is used by the test suite
for independent oracles and controlled protocol peers.

The reference versions requested by the user are Python 3.15.0 and PHP 8.2.0.
Current documentation may describe newer patch releases or later features;
features introduced after the requested API baseline are not silently attributed
to that baseline. For example, PHP `json_validate()` is not an 8.2 API, and
Python's removed `cgi`/`telnetlib` modules are not presented as 3.15 facilities.

| Backend use | Python reference family | PHP reference family | CMotive implementation and boundary |
|---|---|---|---|
| HTTP/HTTPS clients | `urllib.request`, `http.client` | cURL extension | `Sys::Network::HTTPClient`, with explicit methods, headers, binary bodies, limits, verification, and negotiated HTTP1/2/3. Synchronous client API. |
| Mail protocols | `smtplib`, `poplib`, `imaplib` | Mail/IMAP extensions and cURL | SMTP/POP3/IMAP client classes. Tested operations are enumerated; full MIME composition and IMAP4rev2 conformance remain work. |
| TLS and general QUIC | `ssl` supplies TLS; QUIC is not claimed as a matching stdlib API | OpenSSL extension supplies TLS | `Sys::TLS` and `Sys::QUIC` use the separately source-built OpenSSL provider and expose distinct connection/stream classes. |
| SSH | Separate Python packages, not the standard library | SSH2 is an external extension | `Sys::SSH` direct sessions/channels. No blanket equivalence to every SSH2 extension function. |
| SNMP | Separate Python packages | SNMP extension | `Sys::SNMP` typed v1/v2c/v3 client operations using Net-SNMP. Trap receiver/agent APIs remain work. |
| URL/form encoding | `urllib.parse` | `rawurlencode`, `urlencode`, `http_build_query` | `Sys::Web::Web` strict UTF-8 codecs and ordered `FormFields`. Duplicate fields preserved; no PHP nested-key/coercion emulation. |
| HTML output escaping | `html.escape` | `htmlspecialchars` | HTML text and attribute escaping. Not JavaScript, CSS, SQL or arbitrary-template escaping. |
| Headers and cookies | `http`, `http.cookies` | `header`, `setcookie` | Ordered `HttpHeaders`, checked cookie field construction, status helpers. No direct server response emission or PHP global-request state. |
| MIME extension lookup | `mimetypes` | Fileinfo has broader content inspection | Deterministic extension lookup. Does not inspect file contents or claim Fileinfo equivalence. |
| JSON text/tokens | `json` | JSON extension | Existing `CMotiveAndObjective::JsonString` and `JsonTokens` classes. Their documented parsing/token scope remains unchanged; arbitrary object graph serialization is not inferred. |
| CSV | `csv` | CSV file/string helpers | Existing interpreted `Csv` class, with bounded buffer-oriented API. |
| Unicode and byte codecs | String codecs, `unicodedata`, `base64`, `binascii` | String/encoding and intl extensions | Existing UTF8/UTF16/UTF32, Base64/Base64Url/Hex, Bytes, ByteStrings, Endian, VarInt classes plus `Sys::Unicode` validation, normalization, folding and explicit-locale casing. Collation remains separate scope. |
| XML | `xml.etree.ElementTree`, XML parsers | XMLReader and XML/DOM extensions | `Sys::XML::Reader` and `Document` support bounded UTF-8 memory input, namespace-aware reading and immutable root metadata. DTD/external resolution is disabled; no full DOM/XPath/serialization parity. |
| Regular expressions | `re` | PCRE extension | `Sys::Regex::RegexPattern` and `RegexMatch` use PCRE2 with bounded match resources, explicit Unicode/binary modes and capture snapshots. Python `re` syntax is not a compatibility promise. |
| Logging and diagnostics | `logging`, `traceback` | Error handling/logging | Context-owned file/stdout/stderr logging, flush/write-error reporting and runtime call stacks for unhandled exceptions. Original source-line debugging remains separate. |
| Apache request execution | Web gateway integrations | Apache module SAPI | The CMotive Apache module supports parallel threaded-MPM requests using a separate CMotive child per request. It does not share an in-process interpreter or emulate PHP globals. |
| Hashes and message authentication | `hashlib`, `hmac` | Hash extension | Existing interpreted SHA256 plus source-built provider-backed SHA256/SHA512/HMAC operations in `Sys::Backend::Crypto`. |
| Cryptographic random bytes | `secrets`, `os.urandom` | `random_bytes` | Checked provider-backed random bytes. Existing Pcg32 is a separate deterministic noncryptographic generator. |
| Key derivation and comparison | `hashlib.pbkdf2_hmac`, `hmac.compare_digest` | `hash_pbkdf2`, `hash_equals` | Explicit bounded PBKDF2-HMAC-SHA256 and constant-time content comparison. These primitives do not by themselves define a password storage format or an authentication/session system. |
| Compression | `zlib`, `gzip` | zlib extension functions | `Sys::Backend::Compression` zlib/gzip operations with explicit output bounds, complete-stream validation and transactional output. |
| Embedded SQL database | `sqlite3` | SQLite3 and PDO_SQLITE extensions | `Sys::Database::SQLiteConnection` and `SQLiteStatement`: explicit open modes, one SQL statement, typed bindings, transactions, bounded rows/BLOB access and explicit errors. No DB-API or PDO compatibility layer. |
| Dates, collections and algorithms | `datetime`, `collections`, `heapq`, `bisect` | Date/time, arrays and SPL families | Existing interpreted Date, checked integer/container/STL classes; use their actual API contracts, not blanket Python/PHP semantics. |

## Resource ownership boundary

Owning client, connection, listener, stream, response, collection and database
wrappers each manage a native resource through an opaque handle. They are single
owners. Passing a pointer/reference to the existing wrapper preserves that
ownership; copying an open wrapper by value does not duplicate the native
resource or transfer its ownership. The language's ordinary class-value copying
copies pointer fields as references, as described in
[SUPPORTED-LANGUAGE.md](SUPPORTED-LANGUAGE.md).

These owning classes now declare `NonCopyable`. Interpreter module ABI 7
preserves that property in linked library interfaces. The compiler rejects
copying or assigning an existing owner, copying enclosing values or arrays of
owners, and existing-owner by-value argument/return copies. These rules apply
even to an unopened owner. Fresh construction and exact-class fresh result
transfer remain available; existing owners should be passed through pointers.
Ordinary unmarked value-class copying is unchanged. See
[NonCopyable semantics](NONCOPYABLE.md) for propagation, constructor/factory,
container, accessor and header-free import behavior. `Close` is idempotent on
the original owner that clears its own handle; native resources are never
implicitly duplicated by copying a wrapper.

## Implemented embedded database packet

`Sys::Database` uses the separately source-built SQLite 3.55.0 shared library.
Connections explicitly open an existing read-only file, a read/write file with
creation, or `:memory:`. Prepared statements accept one SQL statement and bind
signed 64-bit integers, finite floating-point values, UTF-8 text, binary BLOBs
and NULL by parameter index. Stepping distinguishes row, done and error states;
reset retains bindings, while clearing bindings is a separate operation.

Column access requires a current row. Text results are managed snapshots and
BLOB slices check source and destination bounds before copying. Transactions
use SQL statements. Closing a connection finalizes its children and rolls back
an unfinished explicit transaction; surviving statement wrappers remain safely
closeable. Busy waits, SQL size, values, columns, parameters, result rows and
per-call SQL work have explicit bounds. The adapter permits a documented set
of read-only PRAGMA operations and rejects extension loading and ATTACH/DETACH.

This packet includes native, sanitizer and actual interpreted EXZ tests. The
individual result receipts and aggregate qualification identify the executions
that passed for a particular source/build. The implementation is a CMotive API,
not Python DB-API, PHP PDO, or the unrestricted SQLite command-line interface.
[DATABASE.md](DATABASE.md) defines the complete API, limits, errors and lifetime
contract.

## Remaining backend implementation packets

The broad backend request remains open for useful additions beyond this tested
packet. Concrete next packets are network database drivers for PostgreSQL and
MySQL/MariaDB, connection pooling, asynchronous database work, backup/restore
and broader SQLite facilities; XML XPath/serialization and Unicode collation;
persistent/direct-embedding gateway execution; multipart/MIME composition; authentication/session storage helpers;
and asynchronous cancellation/event-loop integration for network clients.
Each external provider must be pinned, fetched, compiled, dynamically used,
licensed, packaged and tested through real CMotive bytecode before it is counted.

## Reference sources

- [Python 3.15.0 release baseline](https://www.python.org/downloads/release/python-3150/)
- [Python URL parsing](https://docs.python.org/3.15/library/urllib.parse.html)
- [Python HTML escaping](https://docs.python.org/3.15/library/html.html)
- [Python cryptographic hashes](https://docs.python.org/3.15/library/hashlib.html)
- [Python compression](https://docs.python.org/3.15/library/compression.html)
- [Python SQLite DB-API module](https://docs.python.org/3.15/library/sqlite3.html)
- [Python removed modules](https://docs.python.org/3.15/library/removed.html)
- [PHP extension membership](https://www.php.net/manual/en/extensions.membership.php)
- [PHP cookie parameters](https://www.php.net/manual/en/function.setcookie.php)
- [PHP SQLite3 extension](https://www.php.net/manual/en/book.sqlite3.php)
- [PHP SQLite PDO driver](https://www.php.net/manual/en/ref.pdo-sqlite.php)
- [PHP `json_validate` version availability](https://www.php.net/manual/en/function.json-validate.php)

Individual implementation documents state CMotive-specific limits, rejection
rules and licensing. The current qualification report, not this comparison
map, establishes which scenarios have executed successfully for a particular
source and binary identity.
