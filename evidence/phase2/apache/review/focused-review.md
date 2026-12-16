# Focused Apache and diagnostics source review

**Result: no concrete actionable defect found in the assigned scope.**

Reviewer: `/root/apache_diagnostics/final_review`. Recorded: 2026-12-15T10:01:19.475350+00:00.

This was a read-only source review. No product files or SDKs were changed and no tests were executed by this reviewer.

## Scope

- Request process spawning, fd elevation/remapping, sealed body and fd 3 metadata, close-from boundary, polling, size caps, timeout and direct-child kill/reap.
- Apache immutable configuration, request body bounds, metadata JSON/UTF-8 handling, completed-response parsing, HTTP error mapping, captured diagnostic escaping.
- Compiler exception_forward/exception_text and all changed propagation sites: constructors, catches, bare Throw, return cleanup, function unwind, class disposal/arrays, global/TLS initialization and task helpers.
- Pinned Parrot public result, keep-alive, exception cache, throw/rethrow, string export and full backtrace behavior; adapter export/root release and truncation.

## Assessment

- Descriptor sources are elevated above standard descriptors before ordered child file actions; body/output/error are duplicated first, then metadata is installed as fd 3, then descriptors >=4 are closed. The generic variant closes descriptors >=3. Caller-visible mutable state is per invocation.
- Sealed memfd input prevents request-thread writes into a child pipe; output and diagnostics use nonblocking reads with one-byte excess detection. The direct child is observed with WNOWAIT, its group is terminated before normal reaping, and observed ECHILD disables subsequent signaling through that PID.
- Metadata UTF-8 validation short-circuits on a NUL before reading later continuation bytes. Valid UTF-8 is retained, invalid octets are explicitly flagged, and all appends enforce the envelope cap. Response parsing rejects framing headers and embedded controls and emits no application bytes before worker success and complete header validation.
- Pinned Parrot cm_pmc_is_null uses an allocation-free null API. keep_alive registers while GC marking is blocked, and result retains the exception before message export. The original snapshot is stored once in the exception-owned bt_strings array, which the pinned Exception mark routine traces. Ordinary throw semantics are preserved instead of switching to rethrow handler iteration.
- Text display extraction uses managed bounds checks and a 1024-byte display limit without overwriting typed payload or code. The bridge chooses the oldest saved trace segment, releases exported strings, removes the temporary root, and bounds the diagnostic copy with a truncation marker.

## Limits

- This is source review, not an independent test execution or production-readiness certification.
- Existing test source was inspected; the parent-reported ordinary/instrumented and preliminary Apache results were not re-run here.
- Provider-enabled final qualification and moved-runtime qualification remain the parent/root work and were pending at review time.
- The reviewed contract is Linux/glibc >=2.34 subprocess-per-request hosting. It is not concurrent in-process Parrot embedding, a persistent interpreter pool, an OS sandbox, or validation of every third-party Apache module combination.

The adjacent JSON record binds the inspected files to SHA-256 digests. Review artifacts are outside product source inputs.
