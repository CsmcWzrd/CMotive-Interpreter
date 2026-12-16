# IMAP rev2 provider prerequisite: supported public APIs and bounded proof

This packet records a future-design investigation, not a change to CMotive 0.8, a current-API conformance receipt, or full IMAP4rev2 qualification. The current compiler, runtime, provider, build recipes and tests were not changed. One isolated C harness was compiled against the exact private libcurl, then six deterministic loopback cases ran once. Execution stopped at the first unexpected result, as authorized.

## Conclusion

**A provider patch is not required merely to place ENABLE before a mailbox operation on the same connection.** The supported public-API composition below passed the five non-TLS design cases, including both forced-reconnect rejections. There is no single IMAP pre-command injection option, but `CURLOPT_PREREQFUNCTION` can guard successive ordinary transfers using `CURLINFO_CONN_ID`.

The sixth, verified-STARTTLS/authentication case failed before authentication/PREREQ. Its exact trace and pinned-source review identify stale `LOGINDISABLED` capability state in the LOGIN-fallback path. The result remains `UNEXPECTED_STOPPED`; this packet must not be described as a six-case pass or a completed TLS/rev2 integration. No correction or rerun was attempted.

## Evaluated public mechanisms

| Mechanism | Exact pinned behavior and suitability |
|---|---|
| [CURLOPT_QUOTE](https://curl.se/libcurl/c/CURLOPT_QUOTE.html), PREQUOTE/POSTQUOTE | FTP/SFTP facilities. No IMAP quote handling exists in the reviewed provider. They cannot insert ENABLE. |
| [CURLOPT_LOGIN_OPTIONS](https://curl.se/libcurl/c/CURLOPT_LOGIN_OPTIONS.html) | `imap_parse_url_options()` recognizes AUTH settings, including AUTH=+LOGIN, and rejects other options. It is not a general command or revision option. Different login-option strings do not by themselves isolate connection reuse. |
| [CURLOPT_PREREQFUNCTION](https://curl.se/libcurl/c/CURLOPT_PREREQFUNCTION.html) | Public allow/abort callback after IMAP authentication and before the operation. It cannot itself run an extra transfer safely; it can reject a connection that has not completed the prerequisite stages. |
| [CURLINFO_CONN_ID](https://curl.se/libcurl/c/CURLINFO_CONN_ID.html) | Connection identity within one connection cache. The pinned implementation updates it when attaching the actual connection, before PREREQ. `curl_easy_getinfo` is explicitly marked reentrant/read-only in `lib/api.c`. This is the only libcurl API called inside the proof's PREREQ callback. |
| [CURLOPT_CONNECT_ONLY](https://curl.se/libcurl/c/CURLOPT_CONNECT_ONLY.html) | Handoff for application-managed traffic, not an authenticated IMAP command-insertion/resume facility. Connect-only connections are not reusable by normal transfers; value 2 has no defined IMAP behavior. No raw-socket/send/recv workaround was used. |
| [CURLOPT_CUSTOMREQUEST](https://curl.se/libcurl/c/CURLOPT_CUSTOMREQUEST.html) plus [HEADERFUNCTION](https://curl.se/libcurl/c/CURLOPT_HEADERFUNCTION.html) | Root-URL CAPABILITY/ENABLE are ordinary sequential custom requests. Every mail response line reaches HEADERFUNCTION before the provider's response filter. ENABLED can therefore be verified even though the custom ENABLE body filter does not match the different ENABLED token. |

## Exact state/lifetime reasoning

Source inspected: `network-dependency-work/sources/curl-8.24.0/lib/`.

- `Curl_attach_connection()` in `multi.c` assigns `data->conn` and `state.last_conn_id`; `getinfo.c` returns that field for CONN_ID.
- `multistate_protoconnect()` / `multistate_protoconnecting()` reach `MSTATE_DO` after protocol authentication, including the reused-connection branch. `multistate_do()` calls PREREQ before `multi_do()`.
- `multi_do()` invokes the IMAP `do_it` handler, `imap_do()`. Only then does IMAP parse the operation URL/custom request and run `imap_perform()`, which can SELECT/fetch. Thus an aborting PREREQ precedes those commands.
- Both reviewed generic reconnect/retry routes, in `multistate_do()` and `multistate_performing()`, restart through `MSTATE_SETUP`; they return to protocol-connect/DO and the guard. The IMAP implementation has no local replacement-connection path that bypasses that entry. `Curl_multi_add_perform()` is a separate push-transfer path, not used by the reviewed IMAP handler.
- `easy_perform()` retains its private `multi_easy` between completed calls. [curl_easy_reset](https://curl.se/libcurl/c/curl_easy_reset.html) retains connection caches, but resets options and the remembered ID; the proof deliberately does **not** reset/recreate the easy handle between stages. Cleanup ends the private cache/ID domain.
- The callback makes no network or file I/O calls, calls no perform/reset/setopt/send/recv functions, and records observations in bounded memory. Output is emitted after `curl_easy_perform()` returns.

This is a source-supported state-path assessment. The two forced-close executions specifically prove reconnect rejection between stages; they do not independently exercise every possible transport retry timing.

## Recommended future implementation shape

Use a fresh private easy handle/cache for each strict logical operation. Within that one lifetime:

1. Apply the existing TLS/credential/CA/allowlist policy and bounded callbacks. At the first post-authentication PREREQ, record its nonnegative connection ID.
2. Issue a custom CAPABILITY request against the same server's root URL, after authentication, and parse the returned capabilities with an explicit response bound.
3. For dual-advertising servers, issue ENABLE IMAP4rev2 against the root URL. Require successful command completion and the enabling confirmation. The guard allows only the pinned connection ID.
4. Set the caller's original operation URL/command and perform it with the same guard. A different connection ID aborts before SELECT/fetch. Fail this logical operation; do not transparently repeat arbitrary user commands.
5. Publish only the operation's results and close the private handle. Intermediate negotiation data and errors require explicit internal ownership and clearing rules.

Use one monotonic operation deadline, passing only the remaining budget to each stage; do not multiply the public timeout by the number of transfers. Preserve an aggregate negotiation/response byte budget, bounded phase count, ownership cleanup and a precise reconnect diagnostic. Do not compare connection IDs from different easy/cache lifetimes. Existing default Fetch/Command behavior remains unchanged.

This approach requires no new dependency, public curl option, or private curl ENABLE state-machine patch. It also does not implement the rest of RFC9051.

## Executed cases

Raw outputs, native callback records, exact command arguments, controlled environment, expected outcomes and complete loopback wire events are retained in the case JSON/log files.

| Case | Expected/actual result | Observed callback IDs | Outcome |
|---|---|---|---|
| stable-dual | Exit 0; post-auth CAPABILITY → ENABLE → SELECT → UID FETCH; exact 12-byte body | 0, 0, 0 | PASS |
| rev2-only | Exit 0; no unnecessary dual-revision ENABLE; exact body | 0, 0 | PASS |
| missing-enabled-confirmation | Semantic exit 41 despite tagged OK; no SELECT/fetch | 0, 0 | PASS |
| reconnect-after-capability | Exit 42 / CURLE_ABORTED_BY_CALLBACK; no ENABLE/SELECT/fetch on the new connection | 0, 1 | PASS |
| reconnect-after-enable | Exit 42; no SELECT/fetch on the new connection | 0, 0, 1 | PASS |
| verified-starttls-auth-order | Expected 0, actual 67 / CURLE_LOGIN_DENIED before LOGIN/PREREQ | None | UNEXPECTED; stopped |

The reconnect fixtures use a process barrier: after a completed stage, the native harness waits outside all callbacks, the fixture closes the first connection, and the driver explicitly releases the harness. No sleep, repeated test, external traffic, or client raw-socket path was used.

One native compile succeeded with `-Wall -Wextra -Werror` and empty compiler stdout/stderr. The complete compile/certificate/case execution took **2.471538745 seconds**. Each C logical operation had a shared 5,000 ms deadline; the driver limited each child to seven seconds and the whole proof to 120 seconds. Exact argv/environment and measured per-case timings are in `result.json` and case receipts.

Observed loaded private provider:

```text
/workspace/scratch/59e80f5ccddf/cmotive-interpreter/3rd_party/install/lib/libcurl.so.4
SHA256 d39246bfa28b4f7c77fe152b69ba913397ed08d1be41924a074b5de79e4eccc9
```

The receipt also hashes every observed loaded file and the inspected canonical/provider inputs before and after execution. Those inputs remained unchanged. Public test certificates are retained; generated private keys were temporary local fixture material and were removed. No external credentials were involved.

## Unexpected STARTTLS result: precise diagnosis and limits

The fixture advertised `IMAP4rev1 IMAP4rev2 STARTTLS LOGINDISABLED` before TLS. The provider performed STARTTLS, established TLSv1.3, and sent another CAPABILITY command. The reply omitted LOGINDISABLED. No LOGIN command followed; the transfer returned 67 before PREREQ.

In the pinned `imap.c`, `imap_perform_capability()` clears `tls_supported` and SASL mechanism fields but does not clear `login_disabled`. `imap_state_capability_resp()` sets `login_disabled` true when seen; no later assignment clears it. `imap_perform_authentication()` then suppresses LOGIN and calls `Curl_sasl_is_blocked()`, which returns CURLE_LOGIN_DENIED. This matches the retained wire trace and return code. [RFC9051 §6.2.1](https://www.rfc-editor.org/rfc/rfc9051.html#section-6.2.1) requires discarding cached server capabilities after TLS.

**Scope limit:** these deliberately small fixtures offer LOGIN fallback without advertising SASL mechanisms. RFC9051 also requires AUTH=PLAIN support, so this fixture is not a complete conforming rev2 server. The result is evidence of stale-capability behavior in the pinned provider's LOGIN-fallback path; it is not a full-server interoperability result, and the intended TLS/auth-order positive case has not passed. The server's subsequent ragged-EOF exception is retained as a consequence of the aborted connection, not suppressed or substituted for the earlier client result.

A separately authorized follow-up can distinguish the LOGIN-fallback defect from the rev2 activation proof using an independent SASL-PLAIN fixture. It should retain this negative trace and preserve the before/after-TLS capability transition. No such follow-up ran here.

## If a capability-reset patch is later authorized

This is distinct from the now-unnecessary ENABLE integration patch. The narrow candidate would clear the old LOGIN-disabled state at the start of a new capability snapshot in `imap_perform_capability()`, then test both removal and continued advertisement of that flag. `ir_supported` has a similar lifetime pattern and warrants a separate explicit test before extending the change. Do not add unrelated authentication behavior.

A real provider patch would require all of the following; none was performed:

- Preserve the upstream archive hash; retain a named patch and a manifest of patch hash, target preimage/postimage hashes and application order. Apply it before configure in `3rd_party/build_native.py`, verify exact input/output identities, and retain its build/test logs and notice.
- Update source inputs deliberately: `tools/release_gate.py:source_fingerprint()` and `tools/network_build.py:source_inputs()` currently do not traverse a new `3rd_party/patches/` directory. `tools/native_evidence.py:dependency_sources()` also needs a validated patch inventory carried into stable dependency identity.
- Include the patch/manifest in both package variants and native installations. Current `tools/package_release.py` recurses only selected third-party subdirectories; `CMakeLists.txt` installs an explicit recipe list. A new patches directory is not automatically retained by either path.
- Rebuild/relocate the actual private library, retain exact SDK/source/provenance identities, rerun relevant independent protocol cases plus required integration/loader qualification, and bind the changed provider in fresh receipts. A changed DSO must not inherit the old receipt or merely retain the same version string.

## Reproduction boundary

The authorized invocation was `python3 -B run_proof.py` in this directory. It performed one compile and one ordered traversal of the six cases and returned exit 1. Re-running it would be a new execution requiring authorization while the canonical freeze is active. The retained C and Python files are exact as executed; they have not been corrected after the unexpected result.
