# Iteration 08: CMake Release warning review

## Scope and conclusion

This is a **static source review**, performed after the CMake Release build
reported `-Wmaybe-uninitialized` diagnostics. It is not execution proof, a new
sanitizer result, or a general memory-safety certification. No source was
changed, no warning was suppressed, and the warnings remain in the raw Release
build log.

For the reviewed helper/caller paths, the current source initializes every
reported output pointer or length before any successful continuation uses it.
The failure paths return zero through `cm_host_fail`; callers stop when the
helper returns zero. In particular, the MIME loop in `web_dispatch` has no
reachable use of uninitialized `text` or `n` under those current return
contracts.

The inferred cause is that callers are compiled in separate translation units
from `cm_host_fail`. Its header declares an ordinary `int` return type and does
not encode its always-zero implementation. A compiler treating that external
return as potentially nonzero can consider a failed helper to have succeeded,
without initializing its output parameters. This explanation follows the
source control flow; compiler internal representations were not inspected.

## Inspected build evidence

The original log is
`build/native-Linux-x86_64-z56h6pmf/logs/native-build.stderr.log`.
A byte-for-byte retained copy is
[iteration-08-cmake-warning-review.stderr.log](iteration-08-cmake-warning-review.stderr.log).
The examined diagnostics are from the reported Release/O3 build. Counting
`warning: ... may be used uninitialized` lines gives **26 Web,
8 Backend and 9 SQLite diagnostics** in this log.
Those counts describe compiler messages, not distinct defects.

Exact examples from that log:

```text
/workspace/scratch/59e80f5ccddf/cmotive-interpreter/src/host_web.c:159:21: warning: ‘length’ may be used uninitialized [-Wmaybe-uninitialized]
  159 |         out=(char *)malloc(length+1);
      |                     ^~~~~~~~~~~~~~~~

/workspace/scratch/59e80f5ccddf/cmotive-interpreter/src/host_web.c:513:21: warning: ‘text’ may be used uninitialized [-Wmaybe-uninitialized]
  513 |             if (text[i]=='/' || text[i]=='\\') dot=n;
      |                 ~~~~^~~

/workspace/scratch/59e80f5ccddf/cmotive-interpreter/src/host_web.c:512:19: warning: ‘n’ may be used uninitialized [-Wmaybe-uninitialized]
  512 |         for (i=0;i<n;++i) {
      |                  ~^~

/workspace/scratch/59e80f5ccddf/cmotive-interpreter/src/host_backend.c:69:9: warning: ‘input’ may be used uninitialized [-Wmaybe-uninitialized]
   69 |     if(!EVP_Q_digest(NULL,sha512?"SHA512":"SHA256",NULL,input,n,digest,&length) || length!=(sha512?64u:32u)) {
      |         ^~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

/workspace/scratch/59e80f5ccddf/cmotive-interpreter/src/host_database.c:222:8: warning: ‘sql’ may be used uninitialized [-Wmaybe-uninitialized]
  222 |     rc=sqlite3_prepare_v3(connection->native,sql,(int)length+1,SQLITE_PREPARE_PERSISTENT,&statement,&tail);
      |        ^~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
```

## Web helper/caller review

`text_argument` in `src/host_web.c` (starting at line 66) has two outcomes:

1. Invalid input returns `cm_host_fail(...)` before setting its outputs.
2. Valid input assigns `*text = (const char *)value->data` and
   `*length = value->size`, then returns 1.

`cm_host_fail` in `src/host_services.c` (starting at line 73) optionally formats
a diagnostic and unconditionally returns 0. Its declaration is in
`src/host_extensions.h`, line 19. Therefore the first outcome is a false result,
not an uninitialized successful return.

In the `mime_type` branch of `web_dispatch` (`src/host_web.c`, lines 509 onward),
`if (!text_argument(..., &text, &n, ...)) return 0;` dominates `dot = n`, the
`i < n` loop and every `text[i]` access. An empty valid string sets `n` to zero
and skips the loop; it does not bypass output initialization. The related
`header_name_valid` and `header_value_valid` branch uses the same guard.

`encoded_size` (starting at line 99) accumulates its result into an initialized
local `total`. It either returns `cm_host_fail(...)` on its size limit or assigns
`*length = total` and returns 1. Callers check its return before consuming the
length. The encoding side of `codec` therefore initializes `length` before
allocation. The decoding side obtains `length` from `decode_new`, which sets it
before returning a non-NULL buffer; `codec` rejects NULL before using it.

The other Web diagnostic sites follow these same contracts:

| Caller | Reported values | Guard / initialization |
| --- | --- | --- |
| `codec` | `text`, `n`, `length` | Checked `text_argument`, then checked `encoded_size` or non-NULL `decode_new`. |
| `html_escape` | `text`, `n` | Checked `text_argument` before its sizing and rendering loops. |
| `query_parse` | `text`, `n` | Checked `text_argument` before input-length checks and scanning. |
| `fields_encode` | `nn`, `vn` | Header branch assigns lengths directly; form branch checks both `encoded_size` calls. |
| `fields_call` | `name`, `value`, `nn`, `vn` | Mutation and lookup branches check the relevant `text_argument` calls before use. |
| `cookie_build` | Name/value/path/domain/SameSite pointers and lengths; `encoded` | All five `text_argument` calls are checked, followed by a checked `encoded_size` call. |
| `web_dispatch` | `text`, `n` | Checked `text_argument` before MIME/header processing. |

## Backend and SQLite diagnostics in the same log

`backend_error` in `src/host_backend.c` (line 21) sets the context error and
returns `cm_host_fail(...)`, hence zero. `input_bytes` (line 41) rejects an
invalid buffer/count with a false return. On success it sets both output length
and data pointer before returning 1; zero-length input receives the static
`empty_byte` address. The reviewed `digest_call`, `hmac_call`, `compress_call`
and `decompress_call` paths check the helper before using those outputs. Their
reported uninitialized input/length paths have the same external-return
analysis limitation.

`db_invalid` in `src/host_database.c` (line 18) similarly returns
`cm_host_fail(...)`, hence zero. `db_text` (line 66) assigns its text and length
outputs before returning 1. `db_bytes` (line 73) assigns both data and count
outputs, using `empty_blob` for a zero-byte value, before returning 1.
`open_connection`, `prepare_one`, `bind_statement` and the BLOB-copy branch of
`column_value` stop on a false helper return. The `prepare_one` caller uses its
own -1 invalid-input status after that guard; it still never consumes an
uninitialized helper output. The SQLite warning sites therefore follow the
same initialized-success / false-failure contract.

## Limits and follow-up

This review assumes the linked definitions correspond to the inspected source
hashes and that native callers obey the existing managed-value/pointer
contract. It does not establish behavior under arbitrary memory corruption,
substituted symbol implementations or unrelated API misuse.

A future diagnostic-focused change could make the failure return contract
locally explicit: call `cm_host_fail` to record the diagnostic, then use an
explicit `return 0` in the relevant helper/error wrappers. That would let the
compiler see the invariant without blanket output initialization or warning
suppression. Such a change was **not made** during this frozen qualification.
Any later source change should be reviewed and qualified on its own merits.

## SHA-256 identities at review

| Inspected file | SHA-256 |
| --- | --- |
| `src/host_web.c` | `5864b560a443ae35de37825c2abe498b4c46dede210abb2f015ef385f3719c99` |
| `src/host_backend.c` | `ae886cae2f08681cec7add6bff724f36e70ae0132c329659139d3dc76623d5a5` |
| `src/host_database.c` | `53be5aa8a0c3fca1a63c7ea2705455f4ad3c77af99bcfb3636173fefd1504753` |
| `src/host_services.c` | `ac15f480e6c88b1b549964d6a62e8ea524bb7b25225ad90e7410397e68e5b638` |
| `src/host_extensions.h` | `d70ec6a350285e583d23ad6da1ea6defb55762b2efaf41decdb2fc0b89839e9e` |
| `build/native-Linux-x86_64-z56h6pmf/logs/native-build.stderr.log` | `bc028432c0a54fc305748df7e5514db17c96d527e62fe03cf41c397962e41da6` |

The retained stderr copy has the same SHA-256 as the original log above.
