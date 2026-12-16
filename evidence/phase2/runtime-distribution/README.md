# Development runtime distribution validation

Status: **DEVELOPMENT_RUNTIME_VALIDATION_PASS_NOT_PRODUCTION**.

The supplied runtime ZIP was verified and executed once, with no retry. All
3,547 members matched the development manifest's bytes, hashes, types and modes.
The extraction is retained under a path containing spaces and UTF-8 text.
Every packaged member still matched after execution. The archive SHA-256 is
`e3eae72dd2bd66247db12212e2fac9a2dfb2cf3dc5b565c38b70efedaccbdada`.

The actual relocated compiler and VM reported version 0.9.0-dev, EXZ format 2
and module ABI 7. The packaged backend demo produced the exact XML/regex/NFC
output and exact file/default-console log records. The packaged Apache echo
handler returned the exact response header with both empty stdin and an
8,464-byte deterministic binary body containing every byte value across the
4 KiB read boundary. Both header-free examples were copied, freshly compiled
by the relocated compiler against a copied `Sys.exz`, and passed the same
execution checks. No source include flags or original product command paths
were used.

The trusted native loader audit inspected 63 objects and executed 56 recorded
loader commands with a clean environment. It enforced the existing private
provider/system-library distinction without changing its argv or 30-second
loader deadline. The full helper completed in 13.498 seconds: 68 recorded
commands and 20 checks. The two fresh compiles took 1.321 and 1.071 seconds,
within the unchanged 60-second compile budget; example runs retained 30-second
budgets.

This is a bounded development distribution observation. It does not promote a
release gate, establish production readiness, repeat a complete product suite,
qualify an Apache server/MPM, or grant fresh provider/sanitizer/race credit.
Apache echo here is execution of the handler's stdin/stdout contract.

## Retained evidence

- `runtime-validation.json`: complete checks, command argv/environments/deadlines,
  input/program hashes, outcomes, durations and unchanged-identity assertions.
- `command logs/`: exact binary stdout/stderr for every executed command.
- `private-loader-resolution.json`: actual relocated ELF/DSO resolution.
- `private-source-inventory.json` and `private-runtime-inventory.json`: retained
  source/archive/license identities and private runtime inventory.
- `verified-runtime-members.json`: member identities verified at extraction.
- `validate_phase2_runtime.executed.py` and `native_evidence.reviewed.py`: exact
  validator and trusted helper bytes used.
- `controller-invocation.json`: explicitly labeled transcription of the
  orchestration invocation and observed exit status.
- `relocated runtime with spaces café/`: the complete extracted runtime.
- `header free inputs/`, `freshly compiled images/`, `binary fixtures/`, and
  `isolated working directory/`: retained fresh sources/library, generated
  images, exact input bytes and application file logs.
