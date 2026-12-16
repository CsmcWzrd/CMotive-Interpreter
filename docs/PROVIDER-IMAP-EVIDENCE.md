# Retained IMAP capability provider evidence

The patched private libcurl provider has a separate, bounded public-API
qualification fixture in `tests/provider_imap/`. Its preserved candidate
manifest and preparation history are included unchanged. They describe the
candidate's preparation, not the result of a later execution. A successful
execution is represented only by that run's `result.json` and retained native
process, peer, compilation, provider and input records.

The active runner's explicit guarded-helper SHA pin is updated after the
reviewed provider receipt corrections. Its protocol cases, native client,
timeouts, outcome checks and fail-closed helper check remain unchanged.
`tests/provider_imap/REVIEWED-IDENTITY-UPDATE.json` records the previous and
current identities and the single-line runner change. The original preparation
manifest remains a historical preparation manifest; it does not describe the
post-integration runner bytes. Preserved previous helper and harness versions
are retained with the phase-two provider evidence.

## Scope

The 29 local cases exercise capability replacement after STARTTLS, PLAIN and
permitted LOGIN fallback selection, SASL initial-response behavior, repeated
and case-insensitive capability reports, opaque response text, rejected or
incomplete capability responses, required-TLS refusal and certificate hostname
rejection. They use a private loopback peer and test credentials. The native
client loads the actual private shared libcurl and records the loaded object.

This proves only the declared public-libcurl fixture behavior. It does not
establish full IMAP4rev2 conformance, internal receive-buffer boundaries,
complete parser-state coverage, provider sanitizer/leak qualification, or
universal cleanup timing. CMotive API tests and backend qualification remain
separate. The 29 provider cases do not increase the reported VM unittest-method
count, and the provider runner always reports `production_ready: false`.

## Reproduction

First build and verify the locked private SDK using `3rd_party/build.py`.
Then run the preserved fixture from the project directory, using absolute
project and output paths and an output path that does not yet exist:

```sh
python3 -B tests/provider_imap/tests/run_capability_cases.py \
  --project /absolute/path/to/cmotive \
  --output /absolute/path/to/cmotive/evidence/provider-imap-run/results \
  --cc /usr/bin/cc
```

The runner limits native compilation to 60 seconds and each native case to
8 seconds. Each native transfer has its own shorter connection and transfer
limits. It stops after an unexpected outcome and retains partial results.
Never overwrite or retry inside an existing result directory. Preserve an
unsuccessful attempt, diagnose the cause, and use a new directory for any
subsequent, justified execution.

`tools/qualify_network.py` runs this fixture with an additional 420-second
supervisor deadline and a unique evidence directory. It validates the retained
proof before including a `provider_imap` row in network qualification.

## Validation contract

`tools/provider_imap_evidence.py` validates retained proof without executing
the subject's code. It imports only the trusted checkout's hash-pinned
candidate fixture and guarded provider verifier. The subject supplies data and
artifacts. Validation checks:

- The exact 29 definitions in their declared order, successful compilation,
  successful bounded native exits, matching process launch records, and
  matching raw stdout/stderr hashes.
- The reviewed runner, native client, guarded provider verifier, patch
  manifest, lock file, local peer helpers, native compiler, current SDK state,
  and actually loaded libcurl bytes.
- Independent peer phase ordering, TLS before authentication and mailbox
  operations, the intended authentication form, expected capability response
  phase, exact native error outcomes, and the independent message-body oracle.
- Complete retained file inventory, the runner's terminal result, unchanged
  inputs, valid finite typed result fields, and bounded timing/output sizes.
- Rejection of failed, partial, duplicate or reordered results; changed
  providers or inputs; missing phases; nonzero exits; timeouts; symlinked or
  escaping proof paths; duplicate JSON fields; and inconsistent aggregate
  metadata.

The public gate entry point is:

```python
errors = provider_imap_evidence.receipt_errors(project_root,
                                               network_report.get("provider_imap"))
```

An empty list means the retained proof satisfies this contract. Missing or
invalid proof produces error strings. `validate_result(project_root,
result_path, compiler="/usr/bin/cc")` returns measured case, provider and file
identities or raises an error; it is used by the qualifier before publication.

The wrapper row contains `name`, `status`, `exit`, `command`, `log`,
`log_sha256`, `result`, `result_sha256`, `cases`, and `evidence_sha256`.
`evidence_sha256` covers every regular file under the unique result directory.
The result and log paths are relative to the project. The recorded invocation
uses the absolute project, output and compiler paths used for that execution.

## Tests of the validator

```sh
python3 -B tests/test_provider_imap_evidence.py
```

These are synthetic control and adversarial receipt tests. They mock only
private SDK verification and do not claim to execute native providers or
protocol transfers. Release-gate fixture tests may mock the standalone
`receipt_errors` boundary; the actual qualification path must call it normally.

## Provider build receipt regression tests

```sh
python3 -B tests/test_provider_build_records.py
```

This separate suite exercises source extraction, private staging, raw command
receipts, completed-build summaries, relocation orchestration, publication and
startup/replay against temporary synthetic fixtures. External compiler,
upstream-test and native-loader results are simulated. These tests qualify the
metadata logic only and provide no native-build or protocol execution credit.

Each backend command keeps its own `backend-<provider>-<phase>.json` record.
The aggregate is `backend-<provider>-source-build.json`, so the `build` command
record cannot be overwritten by the summary. Curl's raw patch-command receipt
and `*-application.json` summary are also distinct. Publication binds the raw
patch record/log, source preimage and postimage, fresh extraction, and all four
curl build steps before allowing a new READY state.

The tests reject missing or changed records, failed phases, invalid probe or
loader observations, missing SDK artifacts and retained proof, stale recipes,
incomplete startup, and attempts to relabel reused source or unrelated
inherited providers as freshly built backend providers. They also check that
the completed SDK can replay its identity after relocation without requiring
the original build-directory or raw-log tree.

## Dependency build provenance

The phase-two incremental development SDK freshly compiles four selected
providers: patched curl, libxml2, PCRE2 and ICU. The unchanged OpenSSL, libssh,
Net-SNMP, ngtcp2, nghttp3, nghttp2, zlib and SQLite artifacts originate in the
restored source-built checkpoint. Their historical build records remain
historical. Running the new recipes, probes and relocation audit for the four
selected providers does not make the other eight freshly rebuilt. A complete
clean-source SDK build and the release qualification gates are separate
requirements.
