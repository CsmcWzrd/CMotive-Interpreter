# Local parser, state and peer acceptance declarations

**UNEXECUTED. No new harness or fixture is implemented here.** These are acceptance declarations for a later authorized candidate build. Preserve the original unexpected sixth result unchanged.

## Future evidence contract

Use a private handle/cache per case, loopback peers, ephemeral ports, dummy credentials and finite I/O/connection limits. Record actual loaded private DSO and patch/source hashes. Require CURLUSESSL_ALL, verification of trust and hostname, and the explicit local CA. Use one remaining monotonic transfer budget and bounded child supervision. Diagnostics contain command names/phases, not auth payloads. Use explicit barriers for deliberate closes; no sleeps, retry-to-pass loops or external traffic.

The peer independently enforces plaintext/TLS/authenticated/selected states. Assert both client result and command order/absence. Failure is unacceptable if auth or a mailbox operation follows a rejected prerequisite. An unqueried verification sentinel is not success. Existing teardown limitations remain separate from transfer deadlines.

## Parser and state units

| ID | Input/state declaration | Expected result |
|---|---|---|
| U1 | Exact current OK/NO/BAD, including mixed case, required space and CRLF. | Exact classification; initial non-upgrade handling stays on its original path. |
| U2 | OKAY, NOPE, missing delimiter, truncation, bare LF or internal CR/NUL. | Post-upgrade parse rejection; no auth transition. |
| U3 | Human OK text includes braces and LOGINDISABLED, SASL-IR or AUTH=PLAIN words. | Text is opaque and does not alter capabilities. |
| U4 | Report contains rev1/rev2/both, mixed-case names, unknown legal atoms. | Valid report; unknown atoms ignored. |
| U5 | Missing revision, malformed recognized prefix, empty atom, repeated/trailing space, forbidden atom byte or truncated CRLF. | Reject before capability-state commit. |
| U6 | Buffer contains valid report plus later lines; nfinal ends at current report. | Only current line determines flags. |
| U7 | nfinal zero, too short or larger than available buffer in a valid-span internal fixture. | Reject without an out-of-span read. |
| U8 | Identical or changed complete valid reports before completion. | Accept each transactionally; the latest complete snapshot supplies all represented current-epoch fields. |
| U9 | Valid report then only a wrong-tag completion, followed by close/deadline. | No current completion or auth; bounded error. |
| U10 | New request epoch after a previously received report. | Old received state cannot satisfy the new gate. |
| U11 | Invalid token after some valid flags were scanned. | No partial commit; failure remains failure. |
| U12 | Initial greeting, PREAUTH, implicit TLS and other states. | Original non-upgrade parser/policy handling preserved. |

## LOGIN and failure peers

| ID | Case after verified STARTTLS unless specified | Required observation |
|---|---|---|
| L1 | Original sixth peer: old LOGINDISABLED, fresh list omits it, no SASL offers, exact OK. | Original 67 remains historical. Corrected run must LOGIN only after TLS/report/completion, then return independent operation results. This LOGIN-only peer is not fully rev2 conforming. |
| L2 | Current successful list retains LOGINDISABLED, no usable SASL. | Denial / 67; no LOGIN or operation. |
| L3 | Current list newly advertises denial. | Current denial honored. |
| L4 | Fresh implicit-TLS baseline without denial. | Existing permitted fallback remains. |
| L5 | Caller selects AUTH=PLAIN; no current PLAIN offer. | No LOGIN override of caller policy. |
| L6 | Current denial plus SASL offer, followed by a source-checked cancellation/exhaustion exchange. | No forbidden LOGIN; exact transcript needs review before implementation. |
| F1 | No report, current NO; separately BAD. | Refresh error; no auth or operation. |
| F2 | Valid list omits denial, then NO/BAD. | Error despite data; catches reset-on-data-only behavior. |
| F3 | Current OK without report; separately OKAY after report. | Missing-data / exact-token error. |
| F4 | A valid report followed by an invalid recognized report. | Error before authentication; never ignore the invalid later report or fall back to the earlier valid one. |
| F5 | Close before completion; separately hold incomplete until deadline. | Preserve transport/timeout category; no auth. |

Include fixed negative-refresh variants with the old denial absent, making the compatibility tightening visible. Do not weaken F1–F5 to accept LOGIN because entry-only Option A predicts it.

## TLS, SASL and initial responses

| ID | Declared case | Required observation |
|---|---|---|
| T1 | Required TLS; initial list omits STARTTLS, including a denial-absent variant. | Existing required-TLS error before credentials. |
| T2 | STARTTLS rejected with NO/BAD. | Required-TLS error; no plaintext fallback. |
| T3 | Untrusted issuer; separately hostname mismatch. | Verification failure before auth; never disable checks to pass. |
| P1 | Before TLS: STARTTLS LOGINDISABLED. Current valid list: IMAP4rev2 AUTH=PLAIN, no SASL-IR, exact OK. Peer implements continuation PLAIN. | TLS → fresh report/completion → AUTHENTICATE PLAIN/continuation → operation. No LOGIN or AUTH=+LOGIN workaround. Mandatory separate SASL track. |
| P2 | Same as P1 with current LOGINDISABLED retained. | PLAIN allowed by caller policy; LOGIN forbidden. |
| I1 | SASL-IR before and after TLS, PLAIN offered. | Current advertised IR behavior preserved. |
| I2 | SASL-IR absent before, re-advertised after TLS. | New advertisement enables the existing IR path. |
| I3 | SASL-IR withdrawn after TLS; CURLOPT_SASL_IR=0. | No stale initial response; continuation exchange. |
| I4 | Current SASL-IR absent, explicit CURLOPT_SASL_IR=1; peer supports the request. | Caller option preserved; capability reset does not override it. |

P1/P2 cannot prove L1, and L1 cannot establish SASL support. Even eventual passes establish only these scoped interactions, not the entire RFC or provider lifecycle.

## Eventual result retention

Record exact case definitions, one traversal order, expected/actual observations, commands, durations and provider identities. Stop on unexpected results; preserve failures without retrying to obtain a pass. Native-provider and actual CMotive integration receipts must bind the new bytes separately from the historical proof. No such result exists in this packet.

## V2 successive-snapshot declarations

These additions are ordinary parser/state and loopback declarations, all UNEXECUTED. Latest-complete-snapshot is the candidate's policy, not an explicit RFC algorithm. All reports below arrive before the current exact tagged completion.

| ID | Declared sequence | Independent acceptance |
|---|---|---|
| S1 | Two identical valid reports, then exact current OK. Include separate reads and coalesced-buffer delivery. | Both accepted; unchanged capability state, one authentication transition only after completion. |
| S2 | First valid report advertises LOGINDISABLED, SASL-IR and multiple AUTH mechanisms; later valid report withdraws denial/IR and retains only a different supported mechanism. | Complete replacement: no withdrawn LOGIN denial, no stale IR under default caller option, no withdrawn mechanisms. Parser/state assertions inspect all represented fields; peer confirms selection/order. No union. |
| S3 | Earlier valid report allows LOGIN; later valid report adds LOGINDISABLED and offers no usable caller-permitted SASL. | Current denial is honored; no LOGIN or operation despite earlier allowance. |
| S4 | Valid report, then recognized report with valid leading flags followed by an invalid atom or missing revision, followed by a buffered current OK. | Invalid later report fails before auth; no partial commit, no ignoring it, no fallback to the earlier report and no consumption of buffered OK as success. |
| S5 | Successive valid changed reports followed by current NO/BAD or malformed completion. | Failure despite latest valid data; no authentication. |

For S2 also declare the reverse changes (newly added mechanism/IR and a newly withdrawn mechanism), with caller preferences fixed. Preserve the existing explicit caller-SASL-IR override case. No new buffering, retry or deadline allowance is introduced to implement these cases.
