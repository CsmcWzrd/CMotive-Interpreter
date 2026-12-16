# Interpreter source contract

Every source and included header must be valid UTF-8 and have this exact first
line and last line:

```text
#####CMotive
...CMotive declarations...
#####CMotive-End
```

The markers are case sensitive. LF and CRLF line endings are supported. One
final line terminator is optional. Leading whitespace, a byte-order mark,
text before the first marker, an extra trailing blank line, text after the
last marker, NUL bytes, malformed UTF-8 and isolated CR characters are rejected.
The compiler validates sources before invoking the bytecode backend or
publishing an archive. An unsuccessful compilation preserves an existing output.

`.CMOT`, `.CMTV`, `.HMOT` and `.HMTV` are accepted as top-level source inputs or
included files. Extension case is ignored; marker case is not. `--library`
selects library output explicitly. An application needs exactly one integer
`main` with no parameters; a library must not contain `main`.

Quoted/local include paths search the including file's directory and explicit
`-I` roots. Resolved files must remain within authorized source/include roots.
Absolute paths, parent traversal and escapes through symlinks are rejected.
Repeated canonical files are included once per compilation. A standard initial
`#ifndef` / `#define` guard or `#pragma once` permits guarded recursive
inclusion; an unguarded active cycle is an error. `#pragma once` must not have
trailing text. Inactive conditional includes are not opened. Every file that
is opened must carry the same source envelope. FIFO/device input is rejected
without waiting for a writer.

`Replace` and `#define` macros, `#undef`, the `#if` conditional family,
`Plugswitch` branches, and marked-source `Plugin` resolution run within the
interpreter frontend. `Contains { ... }` raw literals become one quoted token
before macros or directives inspect their contents. Raw literals preserve
spaces, UTF-8, newlines, and quotes, and decode `/{`, `/}`, and `//` as literal
braces and slash. Method calls such as `value.Contains(key)` are unaffected.
See [PREPROCESSOR.md](PREPROCESSOR.md) for the grammar, resource limits,
original-source provenance, and explicit preprocessor exclusions.

Raw `.o`, `.obj`, `.class`, `.so`, `.dll`, `.dylib`, native-link flags and
`NativeInclude` are not a path to native CMotive interoperability. Application
and library bytecode is produced as `.EXZCMOT` and `.LIBCMOT` members inside
`.exz` archives. Runtime library linking uses `--link other.exz`.

Pointers in this interpreter are managed references to typed cells, arrays or
objects. They are not host-memory addresses. Arrays are bounds checked; null
dereferences and use after explicit `Delete` produce runtime errors. The
exact supported language features and outstanding parity gaps are recorded
by the conformance report and production-readiness report.
