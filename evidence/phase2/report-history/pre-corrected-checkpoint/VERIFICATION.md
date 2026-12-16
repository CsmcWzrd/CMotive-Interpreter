# Phase-two development validation — 0.9.0-dev

This development checkpoint is **not production qualified**. The enabled
CMotive commands, bytecode images, three standard libraries and examples have
been rebuilt from the integrated phase-two sources. XML/regex/Unicode/IMAP,
file/console logging, binary streams, preserved function stacks and the Apache
backend are present. Broad current-build qualification is in progress. Historical
receipts do not qualify changed source.

## Executed phase-two work

| Work | Observed result and boundary |
| --- | --- |
| Recovery | All 8,143 baseline files verified by hash/size/mode; all 43 original iteration-43 standard-library headers preserved and audited. |
| External providers | The frozen corrected recipe freshly compiled curl, libxml2, PCRE2 and ICU, retaining the eight unchanged source-built providers from the baseline. Configured XML/PCRE2/ICU upstream checks, actual feature probes, and original/relocated private-loader audits passed. Both guarded SDK states are READY. Earlier failed attempts and upstream known-issue suppression notes are preserved. |
| Enabled product build | Canonical commands/images, all three standard libraries and all supplied examples built successfully with unchanged source/SDK identities. The linked backend example actually parsed XML, matched PCRE2, normalized UTF-8 to NFC and wrote its logs. Receipt: `evidence/phase2/product-build-20261215T101831119058Z/receipt.json`. |
| IMAP provider execution | All exact 29 public-libcurl capability cases passed against the current private libcurl; strict retained-proof and wrapper-receipt validation passed. Raw peer phases, commands, outputs, source and binary identities remain in `evidence/phase2/provider/imap-capability-results/`. |
| Receipt validation | 24 provider lifecycle fixture tests and 30 standalone IMAP evidence-validator tests passed after reviewed pin refresh. These are synthetic evidence/tooling tests, not protocol execution. |
| Runtime diagnostics | All 13 methods passed against the final canonical enabled commands. Includes original nested stack preservation, UTF-8 exception text, caught/uncaught errors, repeated forwarding, cleanup, truncation, normal Exit, file/console logging and binary stdio. |
| Native diagnostics | 151 logging/binary-I/O checks in ordinary and ASan/UBSan modes. |
| Language regression | 52 class-array tests, 58 language-completion tests, four selected thread/exception tests and all 22 Sys-library tests passed on the isolated commands. Three standard libraries and the backend demo compiled there. |
| Apache process runner | 144 checks in each ordinary and ASan/UBSan mode, including sealed metadata fd 3, descriptor/environment isolation, limits, cleanup and concurrency. |
| Apache HTTP | The complete 15-method suite passed with zero failures/errors/skips, including 13 HTTP methods and 41 loopback requests against canonical enabled CMotive. Event and worker MPMs each reached eight simultaneous interpreter processes. Binary/UTF-8 isolation, metadata absent from argv, limits, errors and graceful restart passed; all three servers exited normally without forced stops. |
| Apache relocation | Copied Apache/module/private dependencies and current enabled CMotive/Parrot served a binary request from a path containing spaces with loader overrides removed. Sources and binaries remained unchanged across final tests; 13 generated source/archive fixture pairs, compiler commands and all 69 header hashes were retained. |
| Lifetime traces | Seven paths × 36 interpreter lifetimes passed with saved original trace snapshots. Ordinary allocation counters were stubs; full instrumentation remains a separate gate. |
| XML concurrency | New four-worker/16-iteration independent-context case has passed strict enabled syntax validation. Actual native qualification remains pending. |
| Packaging/tooling | 17 distribution-tool tests passed after updating synthetic fixtures for all 12 providers. Release-evidence tests earlier passed 47; adapter command-binding tests passed six. Archive checkpoint controls reject missing payloads under --require-complete, mutation, unsafe/dangling links, wrong modes and selected-directory scan errors. |
| Runtime recovery | Fresh TSan runtime: 28 build commands passed. The original unchanged sorting oracle passed once within its original 60-second compile/30-second VM limits. The old interruption remains unexplained; this is not full race qualification. |
| Leak detector | Independent LeakSanitizer controls were blocked by host thread-suspension permissions; zero leak checks completed. |

The private provider source/build recipe, raw transcripts and standalone IMAP
harness are independently bound. Broader source/build,
installed-runtime, sanitizer, race, language-parity, Phobos and platform gates
remain explicit in the final readiness/continuation records.

The final canonical Apache/diagnostics receipt is
`evidence/phase2/apache/qualification-20261215T101934100905Z/receipt.json`; its
HTTP request and concurrency details are retained in
`evidence/phase2/apache/backend-20261215T101944703459Z/receipt.json`.

Use `docs/PHASE2-GUIDE.md` for the API contracts and `apache/README.md` for setup,
request/response framing and the process-isolation architecture. The final saved
validation report and full checkpoint supersede this progress note.
