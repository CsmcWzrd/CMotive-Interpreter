# Interpreter preprocessing and raw strings

The interpreter frontend processes marked CMotive source directly in C. It does
not invoke a C preprocessor, native compiler, shell command, or native library
adapter while handling a source file. Every file actually read must pass the
case-sensitive `#####CMotive` / `#####CMotive-End` envelope, source-extension,
regular-file, UTF-8, and include-root checks before its contents are processed.

## Supported directives

`Replace NAME value;` and `#define NAME value` define object macros. Direct
function macros such as `Replace SUM(x,y) ((x)+(y));` and
`#define INC(x) ((x)+1)` accept bounded, balanced arguments. Expansion respects
identifier boundaries, protects quoted strings and characters, and recursively
expands ordinary macro values and arguments. Empty definitions evaluate as `1`,
matching the original CMotive frontend's guard convention. `#undef` removes a
definition. Definitions are shared with included files in source order.

The frontend supports `#if`, `#ifdef`, `#ifndef`, `#elif`, `#else`, and `#endif`.
Conditional expressions use checked signed 64-bit integer arithmetic,
comparisons, bitwise operators, logical operators, shifts, parentheses, the
conditional `?:` operator, and `defined(NAME)` or `defined NAME`. Undefined
identifiers evaluate to zero. `True` evaluates to one and `False` to zero.
Logical and conditional operators short-circuit evaluated arithmetic; a
selected division by zero or signed overflow produces a diagnostic. The
built-in macros are `__CMOTIVE_INTERPRETER__ = 1` and
`__CMOTIVE_EXZ_VERSION__ = 2`.

`Plugswitch`, `Plugcase`, `Plugdefault`, and `Plugend` select the first matching
branch. `Plugcase DEFINED: expression` uses the conditional evaluator. The
`OS`, `PROCESSOR`, and `ENDIAN` selectors accept comma-separated platform names.
Selectors refer to the machine for which the interpreter binary was built;
they are not a cross-compilation target option. Nested directive blocks must
balance within each source file. Unknown active directives fail explicitly.

`#include "file.HMOT"` and bracketed filenames, including a macro that expands
to either form, resolve within the source directory and explicit `-I` roots.
`Plugin package::Module;` resolves a real marked `.HMOT`, `.HMTV`, `.CMOT`, or
`.CMTV` source in those roots. There is no special native `Sys` forwarding.
Inactive includes are not opened. A canonical file is incorporated once per
compilation. Standard initial `#ifndef` / `#define` guards and strict
`#pragma once` permit guarded recursive inclusion; unguarded cycles fail.
Trailing text after `#pragma once` fails.

## `Contains` string literals

`Contains { ... }` becomes one ordinary quoted string token before directives
or macros can inspect its contents. Leading and trailing spaces, UTF-8 bytes,
quotes, backslashes, and embedded line feeds are preserved. Balanced unescaped
braces form part of the text. The three defined slash escapes are:

| Input within the raw literal | Resulting text |
|---|---|
| `/{` | `{` |
| `/}` | `}` |
| `//` | `/` |

For example:

```text
Println(Contains { leading "quoted" {json} /} and /{ braces // slash });
```

prints the preserved leading and trailing spaces around
`leading "quoted" {json} } and { braces / slash`.

The text `#include`, `Replace`, quoted filenames, or comment markers inside
the raw literal is string data. `object.Contains(argument)` remains a method
call. Backslash/newline continuations outside raw literals are joined;
backslashes and line feeds inside raw literals remain string content. Source
CRLF line endings have already been normalized to LF by the source reader.

### Original-source provenance

These behaviors were checked against the recovered, user-supplied
`cmotive-0.3.0-selfhost` source, bundled as
`vendor/cmotive-frontend-0.3.0-source.zip`:

- `docs/CMotive-v1-LanguageDefinition.md`: the `Contains` keyword describes
  preserved beginning/end spaces and slash escapes for braces and slash.
- `bootstrap/c/cmotive_bootstrap.c`: `contains_literal` and the `Contains`
  lexer branch demonstrate nested braces and preserved multiline strings.
- `quality-assurance/cases/features/21_io_string_wide_math.CMOT`: the `raw`
  and `multiline` examples require the escaped-brace string and `first\nsecond`.
- `tests/conformance/cmotive_preprocessor.CMOT`: the `Replace X 12;` /
  `Plugcase DEFINED: (X>=10)&&(X<=100)` example.
- `quality-assurance/cases/preprocessor/pp_01.CMOT` through `pp_22.CMOT`:
  176 original `QA-TEST: PP-` assertion markers covering macros, include
  files, expressions, and platform switches.

The interpreter implementation is independently written under Boost Software
License 1.0. It does not copy the original frontend's replacement/evaluator
implementation. Original source attribution and licenses remain with the
bundled reference archive.

## Limits and explicit exclusions

This is the CMotive interpreter preprocessor, not a complete ISO C
preprocessor. Stringification, token pasting, variadic macros, native headers,
and native built-in Plugin adapters are rejected. Macro expansion does not
implement ISO C token hide sets or rescanning across a replacement and an
adjacent function-call suffix; use direct function macro names. A macro cannot
synthesize a new `Contains` lexical delimiter. These exclusions do not imply
that all original CMotive language features outside preprocessing are
implemented.

Limits include 4,096 macro names, 32 function parameters, 64 recursive macro
expansion levels, 128 conditional levels, 256 raw-brace levels, 1 MiB per
normalized/expanded logical line, 8 MiB cumulative macro definition storage,
and 64 MiB cumulative expansion work. The source reader separately limits
aggregate expanded source to 16 MiB, include depth to 64, and files to 1,024.
Exceeded limits produce an error before bytecode output is replaced.

`tests/test_preprocessor.py` checks semantics and the actual native
compiler/VM's exact output for a multiline UTF-8 raw string containing
directive-looking text. `tests/test_preprocessor_native.c` provides a bounded
4,105-case parser stress corpus suitable for ASan and UBSan. Neither test is
an exhaustive proof or a hostile-bytecode sandbox qualification.
