# Sys::Database: bounded SQLite connections and statements

`Plugin Sys::Database;` provides the `SQLiteConnection` and `SQLiteStatement`
classes for interpreted CMotive programs. The implementation uses the separately
source-built SQLite dependency in `3rd_party/install`. The qualified dependency
for this packet is SQLite 3.55.0; `SQLiteConnection.Version()` reports the
actually loaded version.

The public interface is `stdlib/include/Sys/Database.HMOT`. It retains the exact
case-sensitive CMotive source envelope and compiles through the normal EXZ
pipeline. The 35 fixed typed native operations are registered in
`src/database_intrinsics.def` and implemented in `src/host_database.c`.

SQLite parses and executes SQL inside the dependency. Neither a SQLite command
line executable nor a Python interpreter executes database operations on behalf
of CMotive. Native database and prepared-statement pointers never leave the host
adapter. The public `Handle()` needed by the statement wrapper returns a tagged
VM resource capability, not an address, descriptor or unrestricted FFI pointer.

## Ownership and close behavior

Each connection and statement has one owning CMotive object. Both classes are
declared `NonCopyable`: the compiler rejects copying an existing owner,
assignment and returning an existing owner by copy, including copying an
enclosing value that contains an owner. Fresh construction and a fresh factory
result can transfer ownership without copying an existing owner. These
restrictions apply to the class type even before a database is opened.
Use the objects in place and pass their addresses to helpers.
`SQLiteStatement.Prepare` accepts `SQLiteConnection*`, for example
`statement.Prepare(&connection, sql)`. A native database connection and a
statement's execution state are never implicitly duplicated. Linked library
interfaces preserve the NonCopyable declaration in interpreter module ABI 7.
See [NonCopyable semantics](NONCOPYABLE.md) for the language-level contract.

Both destructors call `Close()`, with a guard for a Null handle. Close returns
1 when that owner releases a resource and 0 when it is already empty. A second
Close on the same emptied owner is harmless.

Connection close finalizes every still-open child statement before closing the
SQLite database. It invalidates their execution state immediately and rolls
back an explicit transaction that remains open. A child object may outlive its
connection: `IsOpen()` then returns False, and its `Close()` still releases its
own managed resource slot. Other statement operations reject the closed owner.
This also makes either registry/destructor order safe during context teardown.

The native registry rejects stale, foreign-context and wrong-type handles.
Resource IDs are opaque positive 64-bit values; programs must not truncate or
manufacture them. Each host context has the shared 4,096-resource ceiling.

Close is cleanup, not a commit-result API. Check the result of `Step`, `Exec`
and, when ending an unfinished evaluation, `Reset`. SQLite can report an
evaluation error during reset/finalization. Closing does not undo writes that
already committed in autocommit mode.

## Connection API

| Method | Contract |
| --- | --- |
| `Available()` | Boolean build capability. Works on an unused owner. |
| `Version()` | GC-managed loaded SQLite version string. |
| `Open(path, mode)` | Open this unused/native-unopened owner; mode 0 is existing read-only, mode 1 is read/write with creation. |
| `OpenReadOnly(path)` | Convenience form of mode 0. |
| `OpenCreate(path)` | Convenience form of mode 1. |
| `IsOpen()` | Whether this owner currently has an open database. |
| `Close()` | Release this connection and invalidate its child statements. |
| `ErrorCode()` | Last recoverable SQLite result code for this connection. |
| `ErrorMessage()` | GC-managed generic diagnostic for that result, without SQL/key/value interpolation. |
| `BusyTimeout(milliseconds)` | Configure SQLite's busy wait budget, 0..60,000 milliseconds. |
| `Exec(sql)` | Execute exactly one statement that has no result columns; return Boolean success. |
| `Changes()` | SQLite's signed 64-bit count for the most recently completed INSERT/UPDATE/DELETE on this connection. |
| `LastInsertRowId()` | SQLite's signed 64-bit last inserted rowid on this connection. |
| `AutoCommit()` | SQLite's current autocommit state. |
| `Handle()` | Opaque capability used when associating a statement with its owner. |

Open returns False for recoverable SQLite errors, such as a missing read-only
file. The object retains its error code/message, and a failed Open may be
retried on that object. Reopening an already-open connection is a caller error;
close it explicitly first. Mode 1 also verifies that SQLite actually opened a
writable database, rather than accepting a read-only fallback.

Paths are nonempty UTF-8 strings of at most 4,095 bytes. An explicit filesystem
path or `:memory:` is accepted; `:memory:` requires mode 1. Empty temporary-file
names and `file:` URI names are rejected. Paths are interpreted under the
process's ordinary filesystem permissions, as with the existing file library.

Connections request SQLite's serialized native mode and a private cache. The
busy timeout defaults to 1,000 milliseconds. SQLite may return SQLITE_BUSY
earlier when retrying cannot resolve a lock situation; the setting does not
promise that every operation waits for its entire budget.

An omitted dependency profile reports Available=False and rejects operations
that require SQLite with an explicit unsupported diagnostic. This is a build
capability query, not a runtime schema/connectivity test. The adapter also
refuses to open a substituted SQLite library without the required thread-safe
and extension-loading-omitted build properties.

### SQL execution and transaction policy

Use `Exec` for statements such as CREATE TABLE, INSERT without RETURNING,
BEGIN, COMMIT, ROLLBACK, SAVEPOINT, ROLLBACK TO and RELEASE. Use prepared
statements for queries and statements that expose RETURNING columns. Exec
rejects a statement with result columns before stepping it.

Both Prepare and Exec accept exactly one SQL statement. SQLite determines the
first statement's boundary, so a quoted semicolon or the statements within a
CREATE TRIGGER body do not incorrectly split the input. After that boundary,
only ASCII whitespace, empty semicolon statements, line comments and closed
block comments are accepted. Another SQL token or an unterminated trailing
block comment is rejected. The rejected tail is never prepared or executed.
Empty input or input containing only comments is not a statement.

Each connection enables foreign-key enforcement, defensive mode and untrusted
schema mode. Double-quoted string literal compatibility is disabled. SQLite is
source-built with extension loading omitted, and the adapter exposes no native
extension-loading API. Its SQL authorizer also rejects extension loading and
ATTACH/DETACH.

This packet permits a bounded set of read-only PRAGMA uses:

- Metadata/inspection: `table_info`, `table_xinfo`, `index_list`, `index_info`,
  `index_xinfo`, `foreign_key_list`, `foreign_key_check`, `integrity_check`,
  `quick_check`, `database_list`, `compile_options`, `collation_list`,
  `function_list`, and `module_list`.
- Read-only values, with no assigned argument: `user_version`, `application_id`,
  `journal_mode`, `synchronous`, `foreign_keys`, `encoding`, `query_only`,
  `data_version`, `schema_version`, `freelist_count`, `page_count`, and
  `page_size`.

Other PRAGMA operations are rejected, including changing foreign-key,
trusted-schema, writable-schema and journal settings. This prevents SQL from
silently undoing the adapter's configuration. It is a documented SQL subset,
not the unrestricted SQLite command-line interface.

## Statement API and state

| Method | Contract |
| --- | --- |
| `Prepare(connection, sql)` | Prepare one statement with a 10,000-row result limit. |
| `Prepare(connection, sql, max_rows)` | Explicit row limit, 1..100,000. |
| `IsOpen()` / `Close()` | Statement lifetime, including a closed connection's child tombstone. |
| `ErrorCode()` / `ErrorMessage()` | This statement's last recoverable SQLite result. |
| `ParameterCount()` | SQLite parameter index upper bound. |
| `ColumnCount()` | Current result-column count. Available before Step. |
| `ColumnName(column)` | Column-name snapshot; zero-based index. |
| `BindNull(parameter)` | Bind SQL NULL. |
| `BindInt(parameter, value)` | Bind an exact signed 64-bit integer. |
| `BindDouble(parameter, value)` | Bind a finite Double. |
| `BindText(parameter, value)` | Bind a NUL-terminated UTF-8 string. |
| `BindBlob(parameter, value, count)` | Bind exactly count binary bytes from a managed buffer. |
| `Step()` | 1 for a current row; 0 for done; -1 for a recoverable SQLite error. |
| `Reset()` | Reset evaluation and row count, retaining parameter bindings. |
| `ClearBindings()` | Replace all bindings with SQL NULL; requires initial/reset state. |
| `ColumnType(column)` | Original current-row type: 1 INTEGER, 2 FLOAT, 3 TEXT, 4 BLOB, 5 NULL. |
| `ColumnInt(column)` | Exact signed 64-bit INTEGER; other types are rejected. |
| `ColumnDouble(column)` | FLOAT or explicit INTEGER-to-Double conversion. |
| `ColumnText(column)` | TEXT snapshot, or Null for SQL NULL; other types are rejected. |
| `ColumnBytes(column)` | Byte length for TEXT/BLOB, or 0 for NULL. |
| `CopyBlob(column, offset, destination, count)` | Copy exactly a bounded BLOB slice into the destination prefix; return count. |

Prepare returns False when SQLite rejects SQL or the single-statement policy.
The connection retains that error. A failed replacement Prepare leaves an
already-owned statement intact. On success, the wrapper closes the previous
statement and adopts the new one. Invalid pointer/string/row-limit arguments
halt the call rather than returning a partially initialized owner.

Bindings use one-based indices. `?` and `?NNN` positional placeholders are
supported by SQLite; the largest allowed index is 128. SQLite also recognizes
its named placeholder syntax, but this packet does not expose name lookup;
binding remains by numeric index. ParameterCount follows SQLite's index-upper-
bound rule, including gaps in explicit numbered parameters. Unbound parameters
are NULL.

Text and BLOB bindings use SQLite's transient-copy ownership. A caller may
change or release its input buffer after the bind returns successfully. Text
uses the managed string contract: valid UTF-8 without embedded NUL. Arbitrary
bytes, including NUL and invalid UTF-8 sequences, belong in BLOB parameters with
an explicit count. A zero-length BLOB is distinct from SQL NULL and empty TEXT.

Binding and ClearBindings require initial/reset state. After Step returns a row
or done, call Reset before changing bindings. Step after done returns done
again; it never silently restarts an INSERT. Step after an error requires Reset.
Reset preserves bindings, and ClearBindings is a separate operation.

Reset's Boolean reports SQLite's reset result, including an error from the
previous evaluation. Thus, Reset after a constraint failure can return False
while still placing the statement into the initial state for binding/retry.
Applications should inspect and preserve the error before retrying. An error
can also arise when ending an unfinished evaluation; do not assume that
receiving an earlier RETURNING row proved a write committed.

Value access requires a current row from Step=1. It is rejected before the first
row, after done/error, or after Reset. ColumnType preserves the original type
captured when the row became current, including after an explicit numeric
conversion. Numeric-to-text coercion, text-to-number parsing and silent BLOB-to-
text conversion are not performed by these accessors.

Column names and text results are GC-managed `Char*` snapshots. They remain
valid after Reset, statement close and connection close. Do not call `freePtr`
on them. Text retrieved from an independently created database is checked for
valid UTF-8, embedded NUL and the managed string size limit before returning it.
ColumnBytes describes bytes, not Unicode characters.

CopyBlob checks the type, column, source offset/count and managed destination
capacity before copying anything. A rejected slice leaves destination bytes
and copy-back length unchanged. A successful call replaces only the requested
prefix and preserves the suffix. A zero-length copy at the end of a valid BLOB
is allowed; a NULL column is not a BLOB.

## Bounds and error reporting

| Limit | Current contract |
| --- | --- |
| SQL text | 65,536 bytes of valid UTF-8. |
| Managed binary buffer / SQLite value or row length | At most 1,048,576 bytes; SQLite row encoding overhead can reduce the usable combined payload. |
| Managed text snapshot | At most 1,048,575 content bytes plus terminator. |
| Columns and parameter index | 128 each. |
| Expression depth | 64. |
| Compound SELECT terms | 32. |
| LIKE pattern length | 4,096 bytes. |
| Trigger depth | 16. |
| Attached databases | 0. |
| Returned rows per evaluation | Default 10,000; configurable 1..100,000. |
| Prepare/Exec/Step work | Approximately 10 million SQLite VM instructions per native call through the progress handler. |
| Busy timeout | Default 1,000 ms; configurable 0..60,000 ms. |

SQLite's progress callback is invoked approximately every 1,000 VM
instructions. The adapter interrupts a call after its finite callback budget;
this is a work bound, not an exact wall-clock deadline or a process-wide
memory/disk quota. Preparing a complex statement also uses that callback.
Filesystem activity and provider internals are governed by SQLite and the
operating system.

If a further result row would exceed the configured row count, Step returns -1
with SQLITE_TOOBIG and resets/cancels that evaluation. Rows already delivered
remain delivered. An interrupted expensive evaluation reports SQLITE_INTERRUPT.
After recovery/reset, the connection can execute another statement. SQLite
determines whether an error rolls back the current statement or transaction;
use AutoCommit and an explicit transaction policy where atomic writes matter.

Recoverable SQLite errors return False from Open/Exec/bind/reset, False from the
statement Prepare wrapper, or -1 from Step. ErrorCode retains the SQLite result,
including extended constraint codes. ErrorMessage gives a bounded generic
description. These object errors persist across error inspection.

Host LastError is zero on a successful host call and the SQLite result code
when an operation returns a recoverable database failure. Invalid arguments,
state misuse and invalid resource capabilities halt with a diagnostic and set
EINVAL; observed adapter allocation failure uses ENOMEM. A missing native
dependency profile uses ENOSYS. SQLite result codes are not POSIX errno values;
use the database object's ErrorCode/ErrorMessage to interpret database failures.

## Example

```text
#####CMotive
Plugin Sys::Database;

I32 main () {
    connection : SQLiteConnection;
    statement : SQLiteStatement;
    If (!connection.OpenCreate(":memory:")) {
        Println(connection.ErrorMessage()); Return 1;
    }
    If (!connection.Exec("CREATE TABLE item(id INTEGER PRIMARY KEY, name TEXT)")) {
        Println(connection.ErrorMessage()); Return 2;
    }
    If (!statement.Prepare(&connection, "INSERT INTO item VALUES(?1, ?2)")) {
        Println(connection.ErrorMessage()); Return 3;
    }
    If (!statement.BindInt(1, 42) || !statement.BindText(2, "CMotive")) { Return 4; }
    If (statement.Step() != 0) { Println(statement.ErrorMessage()); Return 5; }

    If (!statement.Prepare(&connection, "SELECT id, name FROM item")) { Return 6; }
    If (statement.Step() != 1) { Return 7; }
    Println(statement.ColumnInt(0));
    Println(statement.ColumnText(1));
    Return 0;
}
#####CMotive-End
```

## Tests and qualification scope

`tests/test_database.c` exercises the registered typed host dispatcher. It
covers signed 64-bit extremes, finite Double binding, Unicode text and arbitrary
BLOBs, transient binding copies, snapshots, NULL versus empty values, strict
column/state rules, reset/rebinding, constraints, foreign keys, transactions,
busy and read-only results, missing-file recovery, row/work/value limits,
single-statement parsing, trigger-body semicolons, configuration policy,
invalid/foreign/wrong-type handles and teardown ordering. It reaches the shared
4,096-resource capacity and performs 4,100 repeated owner lifetimes. It also has
an explicit profile-disabled branch.

`tests/test_database.py` runs those native contracts in ordinary, ASan/UBSan and
disabled configurations, then compiles and executes real CMotive EXZ programs.
An independent Python sqlite3 runtime creates files that CMotive reads and
checks rows written back by CMotive. Additional scenarios cover lock contention,
explicit rollback on connection close, state/type/count diagnostics, returned
snapshot lifetimes and 4,100 scoped CMotive connection/statement lifetimes.

Run the complete packet after building the dependency-enabled compiler/runtime:

```sh
python3 tests/test_database.py
```

The suite honors `CMOTIVE_TEST_COMPILER` and `CMOTIVE_TEST_VM` and does not skip
missing SQLite support. Native builds use `-Wall -Wextra -Wpedantic -Werror`.
ASan/UBSan runs instrument the host sources; the source-built SQLite and other
external dependency libraries are not thereby rebuilt with instrumentation.
LeakSanitizer is disabled for these host checks because the qualified
environment blocks its thread-inspection mechanism. That does not constitute
a completed leak check or satisfy the separate production leak gate.

The packet is a defined embedded-SQLite backend subset. It does not provide
Python DB-API or PHP PDO compatibility, network database drivers, incremental
BLOB streams, backups, user-defined SQL functions, connection pooling, async
queries, native extension loading or all SQLite configuration options.

## Primary references

- [SQLite open flags and URI behavior](https://www.sqlite.org/c3ref/open.html)
- [SQLite prepare and statement boundaries](https://www.sqlite.org/c3ref/prepare.html)
- [SQLite parameter binding and ownership](https://www.sqlite.org/c3ref/bind_blob.html)
- [SQLite current-row column access](https://www.sqlite.org/c3ref/column_blob.html)
- [SQLite reset and previous evaluation errors](https://www.sqlite.org/c3ref/reset.html)
- [SQLite close and outstanding statement behavior](https://www.sqlite.org/c3ref/close.html)
- [SQLite connection configuration](https://www.sqlite.org/c3ref/c_dbconfig_defensive.html)
- [SQLite progress callbacks](https://www.sqlite.org/c3ref/progress_handler.html)
- [SQLite runtime limits](https://www.sqlite.org/c3ref/limit.html)
- [SQLite result codes](https://www.sqlite.org/rescode.html)
- [Python sqlite3 interface](https://docs.python.org/3.15/library/sqlite3.html)
- [PHP SQLite3 interface](https://www.php.net/manual/en/book.sqlite3.php)
