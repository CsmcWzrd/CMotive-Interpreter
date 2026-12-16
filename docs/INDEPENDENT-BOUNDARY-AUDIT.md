# Independent boundary audit

> Historical 0.4 baseline audit. Its counts and limitations describe that recorded revision. For the current 0.5 implementation use `VERIFICATION.md`, `EVIDENCE-INDEX.md`, `ORIGINAL-LANGUAGE-BOUNDARIES.md` and the current build-bound receipts.

This audit covers the native EXZ codec and the command-line source, linking,
and package boundaries. It is a component audit, not a complete language or
platform qualification.

## Executed checks

`tests/test_exz.c` exercises native transport APIs, SHA-256 standard vectors,
alignment boundaries, truncation, corruption, package kinds, name validation,
and metadata encoding. Its payloads are synthetic Parrot headers and are never
executed. The recorded run passed 8,896 checks. An AddressSanitizer and
UndefinedBehaviorSanitizer run also passed with leak detection disabled;
LeakSanitizer cannot run under the test host's ptrace arrangement.

`tests/test_exz.py` independently checks the binary layout using Python's
`struct`, `hashlib`, and XZ decoder, and checks ordinary `xz --test`
compatibility. It deliberately reconstructs valid XZ checksums and the outer
directory digest after corrupting member metadata. This reaches the inner
checks instead of stopping at a superficial compression checksum error.
The current eight Python groups also repair both member and directory hashes
to test rejection of the unsupported Parrot UUID-header profile.

`tests/test_driver_hardening.py` invokes the actual native executables. It
checks the four source/header extensions, LF/CRLF boundaries, invalid marker
case, BOM/NUL/invalid UTF-8, include envelopes, cycle and directory escape
rejection, preservation of previous outputs, diagnostic-file aliases,
libraries supplied as executables, native input rejection, metadata and
symbol validation, regular-file enforcement, parser depth, and dependency
initialization order. It executes only programs produced by the compiler.
Use its current test output as the result for the current binary revision.

`tests/test_preprocessor.py` checks the marked-source reader, macro and
conditional semantics, guarded inclusion, directive rejection, raw string
protection, and exact output through the native compiler and VM. The current
13 groups passed. `tests/test_preprocessor_native.c` passed 4,105 parser stress
cases under ASan/UBSan, with the same LeakSanitizer limitation described above.

## Defects identified during review

The audit identified blocking reads of FIFO inputs, diagnostic output aliases
that could overwrite existing files, acceptance of recursive class layouts,
and filename-dependent library initialization. Their regression cases remain
in the test suite. A release must pass these tests after the final rebuild;
passing an older binary does not qualify a later source revision.

## Limits of these checks

SHA-256 and XZ checksums detect accidental corruption. They do not authenticate
the author, and an attacker can recompute them. Interface metadata is a
compiler contract and is not a proof that arbitrary bytecode implements the
declared interface. Recognizing a Parrot header does not verify every opcode,
constant, object, or possible native runtime action.

The integrated Parrot runtime must therefore be used with trusted code. This
audit does not claim a hostile-bytecode sandbox, complete fuzzing coverage,
absence of all memory leaks, or native qualification on Windows, macOS or
ARM. Those are separate production release gates.

Transport v2 rejects older prototype EXZ archives explicitly. Rebuild those
archives from their marked CMotive sources; renaming an old member cannot
upgrade its bytecode or interface contract.
