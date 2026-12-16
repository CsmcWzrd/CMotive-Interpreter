# Staged managed host null-argument correction

The candidate changes one compiler emission branch and adds three behavioral regression methods to the existing compiler-semantics suite. Canonical source, tests, providers, runtime libraries and evidence remain untouched by this work.

## Diagnosis

The retained `network-test_xml.log` records a real failure in `XMLServices.test_null_zero_negative_oversized_counts_and_valid_utf8_bom`: `Document.ParseBytes(Null,1)` reports `pointer outside managed allocation` instead of reaching the documented managed-array gateway rejection.

The public XML wrapper's `(Char*)source` cast does not emit a pointer-offset check. `src/compiler.c`'s `host_call` emission adds `offset(pointer,0)` before every `s`, `b`, `B`, `I`, or `N` host argument. The only existing null-skip exception is `cmotive_sys_string_free`. Consequently, null XML input fails in generated pointer arithmetic before `src/host_bridge.c` can execute `array_view`, which rejects null with `host service requires a bounded managed array` before calling any native adapter.

The XML documented contract and failing test already agree. Changing their expected diagnostic would leave the compiler/gateway policy inconsistency in place. No XML header, native adapter or provider change is needed.

## Minimal correction

For managed-pointer host arguments, emit the same null branch previously used by `cmotive_sys_string_free`: skip the pointer-offset preflight only for null, then marshal the argument and its type metadata as before. Every non-null pointer still runs the unchanged offset/lifetime validation. The global pointer-offset helper is unchanged; null pointer arithmetic and dereferences remain errors.

The managed gateway retains its existing null policy. Ordinary `s`, `b`, `B`, `I` and `N` values are rejected by `array_view` before native dispatch. `string_free` retains its existing separate, idempotent null behavior. No host descriptors, ABI, argument-array construction, type metadata, native dispatch or pointer representation changes.

Unicode's documented `-11005` result for a null locale is a separate wrapper contract. This compiler correction does not make the shared `s` ABI nullable. The Unicode candidate is owned and validated separately.

## Actual focused validation

The staged compiler source was compiled to an object with strict warnings, then linked into an external diagnostic `CMotiveBCC` using the retained native core archive/driver object and unchanged private SDK. The linker map confirms that the old compiler archive member was not pulled in. The existing command image was copied beside this diagnostic command. Loader resolution and command startup passed. The existing canonical VM executed the newly generated EXZ programs; the diagnostic executable is not a distribution artifact and uses explicit paths to the frozen SDK.

The original failing XML method passed unchanged. This exercises its existing zero/negative/oversized counts, null-input rejection and valid UTF-8 BOM checks.

Three added compiler methods passed, comprising twelve real programs:

- Six null argument programs cover `s`, `b`, `B`, `I`, `N` and a typed null variable. Each reaches the managed gateway and reports the required bounded-array error.
- Five rejected programs retain deleted-buffer, deleted-reference, out-of-range, null-pointer arithmetic and null-dereference protections.
- One positive program checks valid interior buffers, a one-past zero-byte range, integer/numeric reference writes and idempotent `string_free(Null)`.

The first additive-control run contained one incorrectly constructed control: `pointer + 0` uses a literal null-pointer constant under the existing compiler's operand classification and was rejected before runtime. That failure, its exact test source and all logs are preserved under `attempt1-fixture-correction/`. Only the test fixture was changed to use `delta:Int=0` before addition, so it exercises the runtime offset helper. The product/compiler candidate remained byte-identical across both runs. The corrected three-method run passed. The initial failed receipt remains failed; it was not rewritten into a pass.

`candidate-validation.json` links the successful original XML command and the second additive-control receipt. Four focused test methods passed in total. This is development candidate validation, not a full native, sanitizer, race, aggregate or production qualification. No native adapter-count or provider-check credit is added.

## Review and application

- `managed-host-null.patch`: combined compiler and additive-test diff.
- `compiler-null-preflight.patch`: compiler-only diff for review.
- `before/` and `after/`: exact preserved and staged full files.
- `original.json`: original file hashes and raw-failure identity.
- `original-failure/`: preserved XML failure and relevant contract/gateway source.
- `focused-result.json`: initial build/XML/control attempt, including its retained control-fixture failure.
- `focused-controls-attempt2.json`: corrected additive controls and actual input/output hashes.
- `candidate-validation.json`: bounded combined result without erasing the first attempt.

Apply only after checking the canonical files still match `before/` and completing root review. Rebuild native commands and regenerate the interpreted standard libraries, including `Sys.exz`, and examples: previously compiled host-call bodies retain their old preflight code. Then run the combined XML/Unicode focused checks and the planned qualification under the new identities. Provider recipes and installed SDK bytes do not require a rebuild for this change.
