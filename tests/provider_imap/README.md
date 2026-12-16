# IMAP capability refresh: executable test source candidate

**Uncompiled, unexecuted, and unqualified.** These files were written outside
the canonical checkout while its native qualification was running. No provider,
compiler, VM, test, socket peer, or candidate import ran during preparation.
An AST parse of the Python source checked syntax only. The 29 case declarations
are not test passes.

## Purpose

The separately saved guarded curl v2 source patch has detailed acceptance
declarations. This packet turns a bounded subset into an actual native public-API
probe and an independent local IMAP peer. It does not change curl or CMotive and
does not replace the retained original provider proof, which remains
`UNEXPECTED_STOPPED` with five expected outcomes followed by one unexpected
LOGIN-fallback result.

The probe accepts only a loopback port, local CA path, fixed authentication-policy
choice, SASL initial-response option, and TLS mode. It constructs its own
`127.0.0.1` URL. It never accepts an arbitrary destination. Each case uses one
fresh curl handle and one local connection. Credentials are fixed dummy values;
neither raw authentication lines nor decoded credentials are retained in events.

## Implemented case declarations

| Group | Count | Observable oracle |
|---|---:|---|
| PLAIN, permitted LOGIN fallback, current denial, explicit PLAIN selection | 6 | Exact selected mechanism, verified TLS before authentication, no authentication when prerequisites fail |
| Retained, newly advertised, withdrawn, and explicit SASL initial response | 4 | Inline response versus continuation is checked by the independent peer |
| Successive complete reports and replacement of denial/mechanism/IR fields | 8 | Latest complete report controls the actual authentication choice; each successful call yields exactly one message |
| Case-insensitive capability names and opaque human completion text | 2 | Exact returned body and command sequence with no accidental state changes from completion text |
| Standard negative CAPABILITY completions, with/without reports or old denial | 5 | Exact provider error, no authentication, no mailbox access, no returned body |
| Required STARTTLS unavailable or declined | 2 | Required-TLS error before authentication |
| Verified implicit-TLS baseline and hostname rejection | 2 | Positive certificate result queried on success; wrong identity produces the expected verification error and no authentication |
| **Total declarations** | **29** | **No executions yet** |

The C probe queries its transfer result, the actual TLS-verification result, and
connection identity separately. It reports bounded output, transfer time,
cleanup time, the actual libcurl object path, and loaded-object names. The Python
runner verifies the private libcurl bytes, one final result, exact body bytes,
exact successful mechanism, unique TLS/authentication/operation events, and
ordering. A process exit of zero alone is insufficient.

On a negative prerequisite result, the runner requires no AUTHENTICATE, LOGIN,
SELECT, or UID command and no message bytes. A verification value of `-1` is never
counted as verified TLS. The negative result must equal the declared provider
code and reach the case's intended protocol phase; an earlier same-code failure
does not satisfy it. Refreshed-negative cases require a completed server-side
TLS handshake and the exact current capability response. Missing/declined
STARTTLS and certificate-rejection cases require their separate prerequisite
events. A server-side completed handshake alone is not evidence that the client
accepted the certificate.

The LOGIN-only peer is intentionally a fallback fixture, not a conforming
IMAP4rev2 server. The PLAIN cases are a separate track. These tests use the
established UID FETCH subset and do not claim rev2 activation or full protocol
conformance.

## Required completed provider

Run only after the reviewed guarded v2 patch has been compiled into a private
SDK and its source-build and relocation identity checks have completed. The
runner requires the separately reviewed `curl_patch.py` implementation by its
exact SHA-256, then calls its `verify_sdk()` against the selected project. It
also checks the selected full patch hash and patched `lib/imap.c` identity in
`curl-patches.json`. An ordinary unmodified or incomplete SDK is rejected before
the native probe is compiled.

The verifier pin is deliberate. If its source is later legitimately revised,
review that change and update this test candidate; do not remove the identity
check just to make a different helper load.

The future complete project must provide:

- The reviewed patched private SDK at `3rd_party/install` and retained build
  provenance, lock, patch, modification notice, and helper files.
- A native Linux C compiler and the project's existing certificate helpers at
  `tests/network_fixtures.py`.
- The retained Python cryptography test dependency under `3rd_party/test-tools`.

The intended future invocation is:

```sh
python3 -B tests/run_capability_cases.py \
  --project /absolute/path/to/integrated-project \
  --output /absolute/path/to/new-capability-results \
  --cc /usr/bin/cc
```

Here `tests/run_capability_cases.py` is this packet's path; it may be invoked
from the packet without copying it into the project. The output directory must
not already exist. Each run compiles its own probe once, traverses the fixed
case list once, and stops on the first unexpected result. No retry-to-pass loop
or changed deadline is present. A failed invocation must be retained and
diagnosed before deciding any correction or further execution.

## Bounds and retained evidence

The curl operation has a 2500 ms transfer deadline, a 1500 ms connection limit,
and a 1500 ms server-response limit. The parent supervises each native process
for eight seconds, including cleanup. A timeout or interruption terminates its
process group and is not a pass. The supervisor installs and restores a narrow
SIGTERM handler, and peer teardown runs in `finally` for catchable interruptions.
Uncatchable SIGKILL, host loss, and repeated forced interruption of teardown are
outside this in-process cleanup guarantee. Peer reads use one eight-second conversation
deadline, a 4096-byte command bound and at most 128 event records. Body and
response-header accounting are bounded independently.

The runner retains case definitions, native compiler command/output/status,
per-case child command/output/status, redacted peer events/errors, public local
certificates, binary and input hashes, actual provider path/hash, and one final
aggregate receipt. Private test keys are temporary. Existing project source,
SDK and prior evidence are never modified by the test runner.

## Explicit remaining coverage

This packet does not implement all original acceptance declarations:

- Internal parser-span and transactional-state unit tests remain pending.
- Malformed/truncated replies, wrong-tag completion, repeated epochs, cancellation
  or exhaustion of SASL mechanisms, incomplete-response timing, PREAUTH, and
  untrusted-issuer tests remain pending.
- Separate socket writes versus coalesced writes do not prove which receive
  buffer boundaries the provider observed.
- Loaded-object names are retained, but this packet is not the complete private
  dependency loader audit; the existing build/installation audit remains required.
- Providers are ordinary builds; no provider sanitizer, race, or leak qualification
  is implied. Universal provider cleanup timing is not established by finite
  parent supervision.
- The actual CMotive RequireRev2 API and its compiled EXZ consumers need their
  separate retained candidate integration and qualification.

The full requested interpreter/compiler/backend project remains `NOT_GA`.
