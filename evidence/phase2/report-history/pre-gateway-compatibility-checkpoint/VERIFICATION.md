# Phase-two development validation — 0.9.0-dev

The corrected compiler, runtime commands, bytecode images, three standard
libraries and supplied examples have been built. Scoped validation passes for
compiler semantics, XML, Unicode, regular expressions, logging, exception traces
and Apache. **This is a development checkpoint, not a production release.**
Fresh full qualification of the corrected inputs is the next required gate.

## Current focused execution

| Scope | Observed result |
| --- | --- |
| Enabled build | Native commands, bytecode images, all three standard libraries and all examples passed their build stages. The backend example actually parsed XML, matched PCRE2, normalized UTF-8 to NFC and wrote logs. |
| Compiler semantics | 44 methods passed, including new null-host-argument, stale-pointer and bounds regressions. |
| XML | All 24 methods passed against the rebuilt canonical commands. |
| Unicode | All 22 methods passed, zero skips. Ordinary and ASan/UBSan normal modes each reported all 11 groups and 12,427 checks; initialization, concurrent first use, ambient defaults and disabled-provider modes also passed. |
| Regular expressions | All 21 methods passed, zero skips. Ordinary and ASan/UBSan modes each reported 14 groups and 10,177 checks; disabled mode reported three groups and 94 checks. |
| Runtime diagnostics | All 13 methods passed on the corrected commands, including binary stdio, file/console logs, bounded nested failure traces, UTF-8 exceptions and normal Exit. Native logging/I/O modes each passed 151 checks. |
| Apache | All 15 methods passed with zero failures/errors/skips. 41 loopback HTTP requests, event/worker concurrent request isolation, metadata secrecy, body/output limits, deadlines, error handling, graceful restart and relocation were exercised. Native process modes each passed 144 checks. |
| Provider execution | The frozen corrected recipes compiled curl, libxml2, PCRE2 and ICU; eight unchanged source-built providers were retained from the recovered baseline. Configured upstream checks, actual feature probes and original/relocated private-loader audits passed. All 29 standalone public-libcurl capability cases passed. This is not full IMAP conformance. |

The compiler/XML receipt is
`evidence/phase2/backend-canonical-validation-20261215T105238849715Z/receipt.json`.
Unicode/regex proof is in
`evidence/phase2/unicode-regex-canonical-correction-1/`.
The current Apache receipt is `evidence/phase2/apache/backend-20261215T110403477679Z/receipt.json`.
Diagnostics is the passing command in
`evidence/phase2/apache/qualification-20261215T105947078049Z/receipt.json`;
that receipt's failed Apache command remains failed. Its successor is identified
above. These focused suites predate or follow a test-only Apache observer change;
they ran against the same unchanged product binaries. Their own recorded global
test identities remain intact. They are not rebound as full current qualification.

## Defects found and corrected

1. The compiler's managed-pointer preflight intercepted null host arguments
   before the gateway could produce its specified diagnostic. Null values now
   reach the checked gateway; nonnull lifetime and bounds validation remains.
2. Unicode null locales now reach the native invalid-locale contract without
   bypassing error-state updates, input/provider precedence or output preservation.
   The test receipt parser now recognizes the existing `utf8_validation` group.
3. The restored Parrot build frontend contained an absolute RUNPATH from the
   previous workspace. Its path was repaired to `$ORIGIN/blib/lib`; the paired
   Parrot shared library was unchanged.
4. The clean-build checker still expected version 0.8.0. It now obtains the
   single literal version from the captured source and strictly validates the
   complete command banner. Positive and malformed-banner controls are retained.
5. The Apache observer reread `/proc` after identifying a worker and could see
   its normal exited state. It now validates the same captured argument snapshot.
   Four real owned-child controls reproduce the exit and retain rejection of a
   wrong descriptor and both metadata-leak sentinels. Request/privacy assertions
   and time limits were not weakened.

Guarded before/after source, patches, exact commands and raw outputs are preserved
under `evidence/phase2/backend-corrections/`, `apache-observer-correction/`,
`clean-version-correction/` and `native-sdk-tool-repair-20261215T102621224246Z/`.

## Earlier qualification remains historical

The first broad run reported 34 passing pooled jobs and one failed network/backend
job before it was stopped for the XML/Unicode corrections. It did not complete
the aggregate. Its exact root receipts/logs are retained in
`evidence/phase2/aggregate-attempt1-interrupted/`.

Native attempt 1 failed on the recovered frontend RUNPATH. Attempt 2 was stopped
for the stale version assertion. Attempt 3 completed its build, all 14 CTest cases,
installation/relocation and 19 of 41 suites before it was stopped for the actual
XML/Unicode corrections. None of these attempts is a current native qualification
pass. Their failed/interrupted states and original bytes remain preserved.

A separate fresh TSan runtime diagnostic built through 28 successful commands
and passed the original sorting oracle once: 11 algorithms, 32 cases and 5,962
comparisons within the original compiler/VM deadlines. The historical interrupted
race run's cause remains undetermined. This diagnostic is not full race qualification.

## Preservation and portability

All 8,143 recovered baseline files were verified by hash, size and mode. The
iteration-43 standard library retains 43 headers, 36 public classes and 227 public
methods; the three owning-container annotations are recorded in its provenance.
The private SDK contains the actual built dependencies and corresponding sources.
Provider worktree preservation retains the additional 48 configure/CTest files;
generated intermediate objects are separate from the reproducible source inputs.

The initial enabled development runtime ZIP passed actual extraction into a path
with spaces, member verification, command execution, fresh example compilation,
binary echo and private-loader validation. That archive predates the later
compiler/Unicode correction and is historical. The updated archive must receive
its own validation. Its observed system ABI requirements must likewise be bound
to its actual ELF contents; the prior artifact required GLIBC 2.38, GLIBCXX 3.4.30,
CXXABI 1.3.9 and GCC 3.0. No other OS or architecture execution is implied.

## Open production work

The complete 38-suite aggregate, 41-suite native installation profile,
26-suite full-command sanitizer profile, 19-suite managed race profile with
11 component groups, and two fresh source builds must finish on the corrected
inputs. LeakSanitizer controls are blocked by host thread-suspension permissions;
zero completed leak checks are claimed. Native Windows/macOS/ARM qualification,
complete IMAP interoperability, native simultaneous task semantics, broader
Phobos/library coverage and source-level debugging remain explicit requirements.

Source fingerprint: `9ba89eab017a51367376f198e369ef097ca0a06e8b335e59e69016200c0ec5ff`.  
Current test fingerprint: `7e737b63fb8934b55d1bae9abb86fe867d0edee25dd7bd6ba81fdb097e792a6e`.  
Updated UTC: `2026-12-15T11:04:50.975602+00:00`.

See `docs/PHASE2-GUIDE.md`, `apache/README.md`,
`docs/PYTHON-PHP-BACKEND-MAP.md` and `docs/PRODUCTION-FOLLOWUP.md` for the actual
API contracts, setup and remaining work. The unchanged production gate decides
readiness after execution; neither iteration counts nor archive integrity
promote the release.
