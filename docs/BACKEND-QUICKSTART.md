# Backend quickstart for the CMotive interpreter

This guide builds five small CMotive programs using the implemented HTTP,
SQLite, form, JSON, cryptography and compression APIs. They compile into
interpreter-only EXZ archives and run through the Parrot-backed `CMotive`
command. The examples use the current compiler-interface ABI 7.

Run the commands from an extracted runtime bundle or prepared source checkout,
where `bin/`, `lib/`, `libexec/`, `stdlib/*.exz` and the private dependency
libraries retain their relative locations. Save each example under the filename
shown. The five programs import their class interfaces directly from interpreted
EXZ libraries; they need no language headers or `Plugin` directives.
These are synchronous clients and backend building blocks; an HTTP application
server, gateway or deployment framework is a separate layer.

## Build the optional native dependency profile

A prepared distribution already contains the private shared libraries and the
two CMotive commands. For a source checkout, the dependency lock and recipes
are under `3rd_party/`.

If the pinned source archives are missing, this command retrieves and verifies
them:

```sh
python3 3rd_party/build.py --fetch-only
```

A fresh source build, with the required archives cached, uses:

```sh
sh tools/bootstrap.sh
```

The bootstrap builds Parrot, the private native SDK, the CMotive command images,
and the interpreted standard libraries. To rebuild an existing prepared
checkout's SDK and interpreter explicitly:

```sh
python3 3rd_party/build.py
make CMOTIVE_NETWORK=1 -j2 all stdlib
```

The ordinary dependency build uses the verified cache without fetching.
`--fetch` is the recipe's explicit fetch-and-build alternative. Build
prerequisites, pinned versions, licenses and platform scope are in the
[dependency README](../3rd_party/README.md). The qualified build-tool profile is
Linux x86-64; it needs Python 3.12+ and the documented C/C++/Unix build tools.
CMotive programs do not require an embedded Python or PHP runtime.

The examples below require the enabled profile for HTTP, SQLite, cryptography
and compression. `CMOTIVE_NETWORK=0` intentionally omits those providers and
reports unavailable operations. The runtime never downloads or builds a
dependency while executing an application.

## Source, compilation and arguments

Every complete source below starts with exactly `#####CMotive` and ends with
exactly `#####CMotive-End`. Both markers are case-sensitive. Preserve them when
copying a program.

The `--link` option reads the public class interfaces and interpreted code from
a library EXZ. Fully qualified class names make each dependency explicit. All
five examples link `stdlib/Sys.exz`; the form/JSON and token examples also link
`stdlib/CMotiveAndObjective.exz`. No `-I` option is required.

The compiler builds an executable EXZ containing a `main` entry point. Pass
application arguments after `--` when invoking the VM:

```sh
bin/CMotiveBCC http-fetch.CMOT --link stdlib/Sys.exz -o http-fetch.exz
bin/CMotive --verify http-fetch.exz
```

An executable archive can be passed to `CMotive`; a library archive such as
`stdlib/Sys.exz` is a compiler/linker input and is rejected as an application.
Use the current interpreter's libraries and rebuild older ABI modules together.

## 1. Fetch an HTTP response into a file

This program bounds connection time, total transfer time, response bytes and
response headers. It checks transport success separately from the HTTP status,
then writes the body using its actual byte count. The same program accepts an
HTTPS URL and an optional CA bundle path.

### http-fetch.CMOT

Save this complete program as `http-fetch.CMOT`.

```cmotive
#####CMotive
Package Quickstart;

I32 main argc : I32 argv : Char** () {
    If (argc < 3 || argc > 4) {
        Println("usage: http-fetch.exz URL OUTPUT [CA_FILE]");
        Return 1;
    }
    client : Sys::Network::HTTPClient;
    output : Sys::File::File;
    chunk : Char[4096];
    client.Limits(3000, 10000, 65536, 16384);
    client.AddHeader("Accept", "application/json");
    If (argc == 4) { client.CAFile(argv[3]); }

    If (client.Get(argv[1]) != 0) {
        Println(client.ErrorText());
        Return 2;
    }
    If (client.Status() < 200 || client.Status() >= 300) {
        Println(client.Status());
        Return 3;
    }
    If (!output.open(argv[2], "wb")) { Return 4; }
    offset : Int32 = 0;
    While (offset < client.BodySize()) {
        count : Int32 = client.ReadBody(chunk, offset, 4096);
        If (count <= 0 || output.write(chunk, count) != count) { Return 5; }
        offset += count;
    }
    If (output.close() != 0) { Return 6; }
    Println(offset);
    Return 0;
}
#####CMotive-End
```

A local demonstration can use Python's development file server. In one
terminal, prepare a small fixture directory and keep the server running:

```sh
mkdir -p quickstart-http-data
printf '%s\n' '{"hello":"CMotive"}' > quickstart-http-data/sample.json
python3 -m http.server 8080 --bind 127.0.0.1 --directory quickstart-http-data
```

In another terminal at the distribution root:

```sh
bin/CMotiveBCC http-fetch.CMOT --link stdlib/Sys.exz -o http-fetch.exz
bin/CMotive http-fetch.exz -- http://127.0.0.1:8080/sample.json downloaded.json
```

The program prints the number of bytes written. Stop the demonstration server
with Ctrl-C when finished. The source accepts a third application argument for
a deployment's CA file; HTTPS always verifies the peer chain and hostname.
An omitted CA file uses the configured normal trust paths.

`Get` returns zero for a completed transfer. A 404 is a completed HTTP
response, so the separate `Status()` check determines whether this application
will save it. Redirect following is disabled by default. This example rejects
non-2xx responses and does not open the destination for them or for a transfer
that exceeded its response limit.

Bodies are binary: `ReadBody` does not append a string terminator. The loop
therefore writes only `count` bytes and handles an empty response correctly.
A file-write failure can leave a partial destination file; applications needing
atomic file replacement should use their own temporary-file/rename policy.

See [network clients](NETWORK-CLIENTS.md) for methods, redirects, headers,
HTTP/2/3 selection, TLS policy and exact limits.

## 2. Bind SQLite values and commit a transaction

The next program creates or opens a database, inserts one unique note in an
explicit transaction, then reads notes under a 100-row application limit.
The title is bound as data. Quotes in a title do not become SQL syntax.

`InsertNote` borrows the existing connection through a pointer. Its local
statement is closed on return while the caller retains the connection.

### sqlite-notes.CMOT

Save this complete program as `sqlite-notes.CMOT`.

```cmotive
#####CMotive
Package Quickstart;

Boolean InsertNote connection : Sys::Database::SQLiteConnection* title : Char* () {
    insert : Sys::Database::SQLiteStatement;
    If (!insert.Prepare(connection, "INSERT INTO notes(title) VALUES(?1)")) {
        Return False;
    }
    If (!insert.BindText(1, title)) { Return False; }
    Return insert.Step() == 0;
}

I32 main argc : I32 argv : Char** () {
    If (argc != 3) {
        Println("usage: sqlite-notes.exz DATABASE TITLE");
        Return 1;
    }
    connection : Sys::Database::SQLiteConnection;
    query : Sys::Database::SQLiteStatement;
    If (!connection.OpenCreate(argv[1])) {
        Println(connection.ErrorMessage()); Return 2;
    }
    If (!connection.Exec("CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, title TEXT UNIQUE NOT NULL)")) {
        Println(connection.ErrorMessage()); Return 3;
    }
    If (!connection.Exec("BEGIN IMMEDIATE")) {
        Println(connection.ErrorMessage()); Return 4;
    }
    If (!InsertNote(&connection, argv[2])) {
        Println(connection.ErrorMessage());
        connection.Exec("ROLLBACK");
        Return 5;
    }
    If (!connection.Exec("COMMIT")) {
        Println(connection.ErrorMessage());
        connection.Exec("ROLLBACK");
        Return 6;
    }

    If (!query.Prepare(&connection, "SELECT id,title FROM notes ORDER BY id", 100)) {
        Println(connection.ErrorMessage()); Return 7;
    }
    state : Int = query.Step();
    While (state == 1) {
        Println(query.ColumnInt(0));
        Println(query.ColumnText(1));
        state = query.Step();
    }
    If (state != 0) { Println(query.ErrorMessage()); Return 8; }
    Return 0;
}
#####CMotive-End
```

```sh
bin/CMotiveBCC sqlite-notes.CMOT --link stdlib/Sys.exz -o sqlite-notes.exz
bin/CMotive sqlite-notes.exz -- quickstart-notes.sqlite "first note"
bin/CMotive sqlite-notes.exz -- quickstart-notes.sqlite "O'Reilly"
```

The database persists between runs. Reusing an existing title triggers its
UNIQUE constraint, prints the database error and rolls back that transaction.
The example checks the error before issuing ROLLBACK because another successful
database operation changes the connection's last operation status.

`Step()` returns 1 for a row, 0 for completion and -1 for a recoverable SQLite
error. Column values are accessible only while a current row exists.
`ColumnInt` preserves signed 64-bit integers, and `ColumnText` returns an
independent managed snapshot.

For a reused prepared statement, `Reset()` restarts evaluation while retaining
bindings; `ClearBindings()` replaces all parameters with NULL. Reset can
report an error from the preceding evaluation while still making the statement
ready for rebinding. The [Database API](DATABASE.md) explains that distinction.

Use `OpenReadOnly(path)` for an existing read-only database or
`OpenCreate(":memory:")` for a private in-memory database. The adapter accepts
one SQL statement per Prepare/Exec, rejects extension loading and ATTACH, and
has explicit SQL, value, row, work and busy-wait bounds. Its read-only PRAGMA
subset is documented in [DATABASE.md](DATABASE.md).

## 3. Preserve duplicate form fields and encode JSON text

Forms are ordered name/value pairs. Here the two `tag` fields remain separate,
and `Find(name, start)` iterates over both values.

The JSON facilities used here are the existing interpreted
`CMotiveAndObjective::JsonString` and `JsonTokens` classes. JsonString encodes
one JSON string into an explicit output buffer. JsonTokens validates/tokenizes
a complete document into type, start-offset and byte-length arrays with a
caller-supplied nesting workspace.

### form-json.CMOT

Save this complete program as `form-json.CMOT`.

```cmotive
#####CMotive
Package Quickstart;

I32 main () {
    fields : Sys::Web::FormFields;
    web : Sys::Web::Web;
    text : Sys::String::CString;
    strings : CMotiveAndObjective::JsonString;
    tokens : CMotiveAndObjective::JsonTokens;
    fields.Parse("name=Ada+%26+%22Bob%22&tag=web&tag=sqlite", 16, 4096);
    Println(fields.Encode());
    tag : Int = fields.Find("tag", 0);
    While (tag >= 0) {
        Println(fields.ValueAt(tag));
        tag = fields.Find("tag", tag + 1);
    }

    name : Char* = fields.GetFirst("name");
    If (name == Null) { Return 1; }
    Println(web.EscapeAttribute(name));
    text.Set(name);
    encoded : Uchar[256];
    length : I64 = strings.Encode((Uchar*)name, text.Length(), encoded, 255);
    If (length < 0) { Return 2; }
    encoded[length] = 0;
    Println((Char*)encoded);

    document : Char* = "{\"name\":\"CMotive\",\"count\":2}";
    text.Set(document);
    types : I32[16];
    starts : I64[16];
    lengths : I64[16];
    workspace : I32[16];
    count : I64 = tokens.Tokenize((Uchar*)document, text.Length(),
        types, starts, lengths, 16, workspace, 16);
    If (count < 0) { Return 3; }
    Println(count);
    Return 0;
}
#####CMotive-End
```

```sh
bin/CMotiveBCC form-json.CMOT --link stdlib/Sys.exz --link stdlib/CMotiveAndObjective.exz -o form-json.exz
bin/CMotive form-json.exz
```

The two tag outputs are `web` and `sqlite`, in that order. The name becomes
`Ada &amp; &quot;Bob&quot;` when escaped for an HTML attribute. Its JSON encoding
is a quoted JSON string with the inner quotes escaped. The final output is
`6`, the token count for the sample two-member object.

Form decoding treats `+` as a space and retains literal plus signs encoded as
`%2B`. The component codec is a separate API with different plus/space behavior.
Malformed percent escapes and invalid decoded UTF-8 are rejected.

The JSON encoder returns a byte count and does not add a display terminator.
The example reserves one extra byte and adds NUL before passing the buffer to
Println. Token offsets and lengths are byte offsets into the original JSON
input. Negative codec/tokenizer results mean invalid input or insufficient
capacity/workspace and must be handled.

Use the formatter appropriate to the destination: form encoding, HTML
attribute escaping, JSON string encoding and SQL parameter binding have
different contracts. The JSON API shown here provides strings and tokens; it
does not implement arbitrary CMotive object-graph serialization.
See [Web utilities](WEB-BACKEND.md). A source checkout also contains the
`JsonString.HMOT` and `JsonTokens.HMOT` interfaces under
`stdlib/include/CMotiveAndObjective/`; the runtime examples use the same public
interfaces exported by `stdlib/CMotiveAndObjective.exz`.

## 4. Generate a token, hash bytes and compute an HMAC

The token and the HMAC key below are separate random 32-byte values. Base64URL
makes the token printable without padding. Digest and HMAC methods consume
explicit binary lengths and return lowercase hexadecimal snapshots.

### crypto-tokens.CMOT

Save this complete program as `crypto-tokens.CMOT`.

```cmotive
#####CMotive
Package Quickstart;

I32 main () {
    crypto : Sys::Backend::Crypto;
    encoding : CMotiveAndObjective::Base64Url;
    If (!crypto.Available()) { Return 1; }

    token : Uchar[32];
    restored : Uchar[32];
    printable : Uchar[44];
    If (crypto.RandomBytes(token, 32) != 32) { Return 2; }
    count : I64 = encoding.Encode(token, 32, printable, 43);
    If (count != 43) { Return 3; }
    printable[count] = 0;
    If (encoding.Decode(printable, count, restored, 32) != 32) { Return 4; }
    If (!crypto.ConstantTimeEqual(token, 32, restored, 32)) { Return 5; }
    Println((Char*)printable);

    message : Uchar[3] = {97, 98, 99};
    Println(crypto.Sha256(message, 3));

    key : Uchar[32];
    If (crypto.RandomBytes(key, 32) != 32) { Return 6; }
    mac : Char* = crypto.HmacSha256(key, 32, message, 3);
    repeated : Char* = crypto.HmacSha256(key, 32, message, 3);
    If (!crypto.ConstantTimeEqual(mac, 64, repeated, 64)) { Return 7; }
    Println(mac);
    Return 0;
}
#####CMotive-End
```

```sh
bin/CMotiveBCC crypto-tokens.CMOT --link stdlib/Sys.exz --link stdlib/CMotiveAndObjective.exz -o crypto-tokens.exz
bin/CMotive crypto-tokens.exz
```

The first line is a random 43-character Base64URL token. The second line is
the SHA-256 digest of the three bytes `abc`:

`ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad`

The last line is a 64-character HMAC-SHA-256 result using the separate generated
key. The example recomputes it and uses `ConstantTimeEqual` for an equal-length
comparison. The key has this process's lifetime; an application defines how its
own keys are provisioned and retained.

`RandomBytes` checks the native secure-random provider and does not fall back to
a simulation PRNG. Equal-length content comparison uses the native constant-time
operation; the supplied lengths remain public. The [Backend services API](BACKEND-SERVICES.md)
also documents SHA-512, HMAC-SHA-512 and explicitly parameterized PBKDF2. These
primitives do not define a complete authentication or password-record format.

## 5. Compress and decode a bounded binary payload

This example deliberately includes a NUL and a non-UTF-8 byte. It writes a gzip
file with exactly the returned compressed byte count and independently checks
the decompressed bytes inside CMotive.

### gzip-roundtrip.CMOT

Save this complete program as `gzip-roundtrip.CMOT`.

```cmotive
#####CMotive
Package Quickstart;

I32 main argc : I32 argv : Char** () {
    If (argc != 2) {
        Println("usage: gzip-roundtrip.exz OUTPUT.gz");
        Return 1;
    }
    compression : Sys::Backend::Compression;
    output : Sys::File::File;
    data : Uchar[8] = {72, 101, 108, 108, 111, 0, 255, 10};
    compressed : Uchar[128];
    restored : Uchar[8];
    If (compression.GzipBound(8) > 128) { Return 2; }
    encoded : Int = compression.GzipCompress(data, 8, compressed, 6);
    decoded : Int = compression.GzipDecompress(compressed, encoded, restored, 8);
    If (decoded != 8) { Return 3; }
    For (i : Int = 0; i < 8; i++) {
        If (restored[i] != data[i]) { Return 4; }
    }
    If (!output.open(argv[1], "wb")) { Return 5; }
    If (output.write(compressed, encoded) != encoded) { Return 6; }
    If (output.close() != 0) { Return 7; }
    Println(encoded);
    Println(decoded);
    Return 0;
}
#####CMotive-End
```

```sh
bin/CMotiveBCC gzip-roundtrip.CMOT --link stdlib/Sys.exz -o gzip-roundtrip.exz
bin/CMotive gzip-roundtrip.exz -- sample.gz
```

The first printed number is the compressed file length; the second is `8`,
the original byte count. The explicit decompression limit is also eight bytes.
Use `ZlibCompress`/`ZlibDecompress` for a zlib wrapper instead of gzip.

Compression output is binary, not a NUL-terminated string. `GzipBound` and
`ZlibBound` help plan a destination capacity. A bound can exceed the managed
buffer limit for a maximum-size incompressible input; use a smaller input for
this one-shot interface.

Decompression accepts exactly one complete stream/member and requires its
integrity checks to pass. It rejects truncation, trailing data, concatenated
members and excess output. The host stages the result before committing it to
the managed destination. Streaming compression is outside this interface.
The application's gzip payload is separate from EXZ's XZ archive packaging.

## Ownership and error rules to keep in view

| Concern | Rule |
| --- | --- |
| Existing resource owners | HTTP clients, database owners, form/header collections and other owning wrappers are `NonCopyable`. Use them in place and pass pointers to existing objects. |
| Fresh objects | Fresh exact-class construction/factory-result ownership transfer follows the [NonCopyable language contract](NONCOPYABLE.md); it does not permit copying an existing owner. |
| Close and scope exit | Destructors release owned resources. Explicit Close on the same cleared owner is idempotent. SQLite connection close invalidates children and rolls back an unfinished explicit transaction. |
| Returned text snapshots | Web getters, SQLite text access and Crypto digest/HMAC strings return GC-managed snapshots. Do not call `freePtr` on those results. |
| Explicit buffers | JSON/Base64 codecs, network bodies, BLOBs and compression use byte counts and capacities. Add a terminator only when converting appropriate text to a displayed C-style string. |
| Operational errors | Check transfer result and HTTP status separately. Check SQLite Boolean/Step results and retained database error codes. |
| Caller mistakes | Invalid managed pointers, bounds, resource kinds, stale handles or invalid operation state halt with a diagnostic. |
| Concurrency | The examples perform synchronous operations. They do not establish an async event loop, connection pool or server execution model. |

The implemented facilities are CMotive APIs. The
[Python/PHP backend map](PYTHON-PHP-BACKEND-MAP.md) identifies useful overlap and
remaining work without claiming source compatibility or comprehensive standard
library equivalence. Mail and IMAP protocol details remain in their specific
documents; these examples make no broader IMAP4rev2 conformance claim.

## Optional source-header workflow

A source checkout contains `stdlib/include/`. Developers working on those
sources can use `Plugin Sys::Network;` or another package import and compile
with `-I stdlib/include`. That workflow depends on the source headers. The
runtime bundle delivers its standard libraries as EXZ archives and does not
include the language-header tree. Use the header-free `--link` commands above
with that bundle.

## Example validation

The retained verification harness is
`evidence/iteration-08-backend-quickstart/verify_examples.py` in the source
package. It requires Python and the project's documented development fixture
dependencies; those tools run the test fixtures, not the CMotive programs.
Run it from the source checkout as follows:

```sh
python3 -B evidence/iteration-08-backend-quickstart/verify_examples.py
```

The harness checks that its five retained, marked source files exactly match
this guide's five complete code blocks. It stages the two commands, their
Parrot library and command images, the three standard-library EXZs and private
shared libraries into a fresh temporary runtime. The stage contains no
language or native headers. Compilation uses only `--link` inputs, and both
commands' dynamic-library resolution is checked against the relocated stage.

Each example is compiled, verified with `CMotive --verify` and executed through
the actual Parrot-backed VM. The scenarios cover HTTP text, binary and empty
responses; rejected HTTP status/redirect/oversize responses; HTTPS with a
trusted fixture CA and rejection without that trust; SQLite prepared inserts,
quoted data and constraint rollback; duplicate form fields, HTML escaping and
JSON output/tokens; token encoding, a SHA-256 known answer and HMAC
recomputation; and gzip binary interoperability with Python's decoder.

The harness retains exact command lines, raw stdout/stderr logs, source and
runtime hashes, compiled examples and a machine-readable `validation.json` in
that evidence directory. Loopback certificates, private keys, temporary
databases and response files are generated test material and are removed with
the temporary workspace. The optional dependency/bootstrap commands were
checked against the current build recipe; the example verification does not
repeat a complete dependency source build.

This is focused documentation-example verification. Its receipt is separate
from the aggregate release qualification and makes no production-readiness
claim by itself.
