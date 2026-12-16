# Backend quickstart example verification

This directory contains **focused documentation-example verification** for
`docs/BACKEND-QUICKSTART.md`. It is separate from canonical release qualification
and does not establish production readiness by itself.

## Reproduce

From a prepared source checkout with the enabled native-provider profile:

```sh
python3 -B evidence/iteration-08-backend-quickstart/verify_examples.py
```

The Python harness uses its standard library plus `cryptography` to generate
temporary loopback TLS certificates. It needs `ldd` to inspect the relocated
commands. These are development-test dependencies; the five CMotive programs
do not invoke or embed Python.

The harness copies the commands, Parrot DSO, command EXZs, three interpreted
standard libraries and private shared libraries into a new temporary runtime.
It deliberately omits all language and native headers. All five examples
compile against EXZ exports, using `--link stdlib/Sys.exz`; two also link
`stdlib/CMotiveAndObjective.exz`. It checks dynamic-library resolution after
relocation, with runtime/library override variables removed.

## Retained evidence

| Path | Contents |
| --- | --- |
| `sources/` | The five exact marked source files; the harness requires byte-for-byte equality with the guide's code blocks. |
| `verify_examples.py` | Staging, command execution, loopback fixtures and independent output checks. |
| `validation.json` | Last execution status, scope, counts, checks, source/document/harness hashes and runtime identities. |
| `runtime-manifest.json` | Staged file paths, SHA-256 values and sizes. |
| `commands.json` | Exact command arguments, working directories, expected/actual exits, durations and raw-log hashes. |
| `logs/` | Unmodified stdout and stderr from each compiler, archive verifier, loader inspection and interpreted execution. |
| `archives/` | The five executable EXZs produced by that run. |

A successful complete run has five compilations, five archive checks, eighteen
behavioral scenario checks and three source/staging/loader isolation checks.
The twenty-six recorded checks do not count a compilation as an additional
behavioral assertion.

Runtime tests use only loopback HTTP/TLS fixtures and new local SQLite/files.
Certificate/private-key material is generated for each run inside the temporary
workspace and is deleted with it. Raw example stdout includes a newly generated
test token and a test HMAC, neither of which is a user credential. Random-token
shape and round-trip checks are not a statistical entropy certification.

The optional dependency build/bootstrap commands in the guide are checked
against the build recipe; this focused run does not repeat dependency builds.
Its exact runtime hashes determine which binary freeze the result covers.
