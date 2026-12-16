# CMotive EXZ format 2

The outer file is one Unix XZ stream, using LZMA2 compression and CRC64. The
stream is followed by the minimum number of zero bytes needed to reach a
multiple of 4096 bytes. A full extra 4096-byte padding block is invalid.
Concatenated XZ streams and nonzero trailers are invalid.

The uncompressed binary container begins with a 4096-byte header. All integers
are unsigned little-endian. Unused header bytes must be zero.

| Offset | Size | Meaning |
| --- | ---: | --- |
| 0 | 8 | ASCII `CMEXZ002` |
| 8 | 4 | Version, 2 |
| 12 | 4 | Kind: 1 executable, 2 library |
| 16 | 4 | Entry count, 1–128 |
| 20 | 4 | Alignment, 4096 |
| 24 | 8 | Entire uncompressed container size |
| 32 | 32 | NUL-padded engine ID, `parrot-8.2-pbc-13.1` |
| 64 | 32 | SHA-256 of all bytes after the first 4096-byte header |
| 96 | 4000 | Reserved, zero |

Each module consists of a 4096-byte entry header, a padded metadata block,
and a padded bytecode block. Entries appear in lexical filename order.

| Entry-header offset | Size | Meaning |
| --- | ---: | --- |
| 0 | 4 | Entry kind: executable or library |
| 4 | 4 | Filename length |
| 8 | 8 | Actual bytecode length |
| 16 | 8 | Actual UTF-8 metadata length |
| 24 | 8 | Padded bytecode length |
| 32 | 8 | Padded metadata length |
| 40 | 32 | SHA-256 of actual bytecode |
| 72 | 32 | SHA-256 of actual metadata |
| 104 | Filename length | Safe ASCII basename including extension |
| Remaining | Variable | Zero |

Every metadata and bytecode block is padded individually with zero bytes to a
4096-byte boundary. Actual lengths exclude padding; checksums cover the actual
bytes. The checksum on the full container body also covers headers and padding.

## Executable and library distinction

An executable archive has exactly one `.EXZCMOT` entry and any number of
`.LIBCMOT` entries. Its executable member supplies the Parrot `:main` subroutine
`cmotive_entry`, produced from CMotive `main`. A library archive contains only
`.LIBCMOT` entries. Executing one prints a warning and returns a nonzero status
before any Parrot interpreter is created or module initializer is called.

Member data is actual Parrot bytecode. Native CMotive objects, ELF/PE/Mach-O
libraries, Java classes, and raw PIR are not accepted as member payloads.
The decoder checks the PBC header and format version before the VM loader.

## Compiler interfaces and dependencies

Each metadata block contains a compiler-interface version, pinned engine ID,
SHA-256 of validated expanded source, symbol exports and imports, and CMotive
declarations used to type-check separately compiled modules. Ordinary imported
function bodies and field/global initializer code are rejected. Generic template
definitions are retained as bounded compiler-readable metadata: a consumer
specializes those definitions for its chosen types and emits actual Parrot
bytecode. An uninstantiated template is not represented as a fabricated machine
code object. This lets `SysSTL.exz` supply generic APIs without a source-header
installation.

The current compiler-interface line is `// CMOTIVE-MODULE 6`. This code-generation
ABI includes canonical parameter-type overload symbols, typed class interfaces,
generic template definitions, class-value array ownership, managed lifetime helpers,
and typed multi-argument formatting with checked managed collections. Earlier internal
development ABI revisions are rejected and must be rebuilt. The binary EXZ
container remains format 2; the interface revision does not change its layout.

The command images `libexec/CMotive.exz` and `libexec/CMotiveBCC.exz` use the same
executable container and real `.EXZCMOT` payloads as applications. Their bytecode
parses command arguments and requests typed C engine services through the VM
host gateway. They are mandatory parts of the installed command implementation.

The linker rejects conflicting member names, duplicate exports, unresolved
executable imports, and multiple entry points. Repeating the same byte-identical
module is idempotent. Readiness follows a topological dependency order rather
than filename order. A multi-module dependency cycle is rejected explicitly;
recursion within one module remains supported.

Metadata and checksums are consistency checks. They are not signatures, and
Parrot is not a security sandbox for hostile bytecode.

## Limits and compatibility

The decoder enforces 128 entries, 64 MiB of uncompressed container data, 1 MiB
of interface metadata per member, and a 128 MiB XZ decoder memory budget. It
checks arithmetic, reserved bytes, member names, canonical ordering, exact
lengths, hashes, padding, and the single-stream envelope before execution.

Format 1 development archives are intentionally rejected with a rebuild
diagnostic. Recompile their CMotive source with this compiler. CPU/OS execution
portability of Parrot's PBC has not been qualified beyond the reported hosts.
