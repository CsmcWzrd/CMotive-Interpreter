# XML, regex and Unicode adapter review

## Outcome

Two concrete findings were corrected with coordinator approval: an XML strict-build failure and incomplete command/provider binding in the regex and Unicode test harnesses. No further runtime correctness, ownership or race defect was confirmed by this source review. This is a bounded review and unit-check result, not functional, sanitizer, leak, race or production qualification.

The review covered the three adapters, `host_extensions.h`, the shared resource/gateway contracts, their HMOT owners, and native/managed test contracts. Relevant assumptions were checked against the retained libxml2 2.15.4, PCRE2 10.49 and ICU79.1 sources. Initial identities are in `review-input-identities.json`.

## Corrected findings

### XML fails its declared strict compiler profile

GCC 14.2.0 reported four `-Werror=misleading-indentation` failures in `cmx_declaration`, `cmx_resolve_entity`, `cmx_string_copy` and `cmx_document_release`. The initial exact command, exit 1 and transcribed tool output are retained alongside the original source. Four statement-layout changes separate conditional statements from following unconditional statements. No non-whitespace source content changed; this is checked in `change-preservation.json`.

The exact 30-second syntax command was run once after correction and returned 0 in 0.064913 seconds, with empty stdout/stderr. `syntax-after.json` binds the command to unchanged source SHA256 `cfd04f4e3be1e4a2656ec057c287794bb95a24a97fcd08f0b226662f2dff042e`. `host_xml-layout.patch` contains the complete correction.

### Regex and Unicode tests bypass verified command selection

Their former module-level BCC/VM path expressions ignored `CMOTIVE_NATIVE_ARTIFACT_MANIFEST` and the `CMOTIVE_TEST_BCC` alias. They also inherited dynamic-loader override variables. This could make a local test run use commands or providers different from the supplied binding. It does not establish that any prior canonical qualification was contaminated; the race runner already removes its named loader overrides.

Both harnesses now use the existing `native_tools.command_path` at call time and `clean_loader_environment` for compiler, VM and native-test subprocesses. Explicit ICU data/locale inputs and sanitizer settings remain forwarded. Native ASan/UBSan options retain their previous explicit values. All 21 existing test-method bodies in each file remain AST-identical, and every original subprocess deadline is unchanged: managed compile 90 seconds, regex VM 45 seconds, Unicode VM 60 seconds, native build 180 seconds, native run 90 seconds.

`test_adapter_bindings.py` supplies six focused synthetic tests using the existing native/EXZ metadata fixtures. Every attempted child process is intercepted. The tests check authoritative manifest selection, changed-artifact rejection, conflicting override rejection, all existing command aliases, explicit Unicode environment preservation, and the original native sanitizer/deadline policy. All six passed in 0.142 seconds. They execute no compiler, VM, native adapter or provider. Exact unit command, source identities and raw output are retained in `binding-unit.json`, `binding-unit.stdout` and `binding-unit.stderr`.

## Source-review conclusions

**XML:** The pinned public parser reset preserves the per-context SAX/private/error/resource hooks used by the preflight and guarded DOM passes. SAX callback user data is the parser context when no custom user data is supplied. Reader event strings and attribute snapshots own their bytes before cursor advance. Partial-event failures clear all staged fields and release native/input ownership. DOM root snapshots survive parser-context teardown. No global resource loader is changed. These conclusions rely on the existing typed gateway and serialized ownership of each context.

**Regex:** Charged allocations retain the per-context budget independently of its registry slot. Pattern-embedded allocator state stays alive until all provider code/context allocations are freed; match data and match contexts do not escape an operation. Result snapshots own copied subjects and remain independent of the pattern. The pinned PCRE2 success path initializes trailing unused capture entries. Its `(*ACCEPT)` path also enforces ENDANCHORED, so that suspected FullMatch inconsistency was ruled out by source inspection. The busy flag is a state guard, not a lock; shared-context concurrent mutation remains unsupported as documented.

**Unicode:** Initialization and cached failure pass through the same once guard. Borrowed normalizers remain process-lived, and the adapter never cleans up global ICU state. Counted text, explicit locales and staged output preserve embedded NUL and transactional destination writes. Per-call scratch is freed across reviewed failure paths. The documented exclusive private-ICU startup/cleanup condition remains necessary; this review does not extend support to foreign concurrent initialization or cleanup.

## Validation boundary and remaining work

| Check | Observed result | Scope |
| --- | --- | --- |
| XML strict syntax before correction | FAIL, four diagnostics | Preserved; no qualification credit |
| XML exact syntax after correction | PASS | Parser source only |
| Regex strict syntax | PASS | Source and installed private PCRE2 headers only |
| Unicode strict syntax | PASS | Exact retained ICU source headers, not an installed/link-tested SDK |
| Binding regression tests | 6 PASS | Synthetic/intercepted policy checks only |
| Original test bodies/deadlines | Unchanged | 42 existing methods checked structurally |

Provider rebuild, linked functional tests and qualified runtime checks remain with the coordinator after SDK readiness and source freeze. No broad product suite was run here. Adapter-only instrumentation cannot qualify ordinary external provider DSOs, and the separate LeakSanitizer blocker remains unchanged.

If later evidence calls for a focused concurrency expansion, the XML native harness currently has no separate-context parallel case comparable to regex and Unicode. A bounded four-thread test over independent host contexts, small valid documents, copied values and explicit destruction would fill that coverage gap without implying shared-owner concurrency. Per-owner XML ceilings and the registry slot limit also remain distinct from a process/request memory budget; source review supplies no RSS or wall-time qualification.

The original interrupted sorting/race failure is not explained or closed by any result in this directory.
