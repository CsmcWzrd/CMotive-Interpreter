# Iteration 08: exact OS libcrypt ABI audit correction

## Outcome and scope

The focused native-evidence suite passed **38 of 38 tests**, with **zero skips**, in **5.028 seconds** after the scoped correction. The suite ran once with `python3 -B tests/test_native_evidence.py`; the process exited 0. Its unmodified combined output is [native-evidence.log](native-evidence.log).

This packet records a loader-policy correction and its focused verification. It does not qualify a full aggregate, sanitizer profile, native installation, race profile, or production release. The interrupted aggregate's failure remains retained. A separately authorized full tool-image replay is owned by the dependency agent and is outside this packet.

## Original failure

The original full-command sanitizer tool-image suite ran **26 methods** in **26.751 seconds** and reported **five errors**. All five relocation preflights stopped at:

```text
Private SDK dependency fell back outside its installation: libcrypt.so.1
```

The unchanged [original failure log](original-sanitized-tool-images-failure.log) records each traceback and the final `FAILED (errors=5)` summary. The failed snapshot was `build/sanitized-commands-dfbpdoc9/project`.

The original failure and read-only diagnosis used source fingerprint `98a6647dfeb06336483407203172a99eee3038c787c0e49b55a15f1f4921f29a` and test fingerprint `2601905b6e49f3e8d1f32d23c636e99eb451c021ff1a34c15b5eac6610541dcf`. The validator/test correction changes the test identity. These old hashes identify the diagnosed failure, not a later qualification freeze.

## Dependency ownership and retention mechanism

The measured dependency chain is:

```text
sanitized CMotive/CMotiveBCC -> instrumented libparrot.so.8.2.0 -> OS libcrypt.so.1
```

Both ordinary and instrumented Parrot Makefiles inherit `-ldl -lm -lpthread -lcrypt -lrt` from Perl's configuration. Parrot's `config/init/defaults.pm` initializes its library list from `$Config{libs}`. The local GCC 14 driver's own link specification contains `%{!fsanitize=*:--as-needed}`: ordinary linking enables removal of unused libraries; sanitizer linking omits that default. As a result, only the instrumented Parrot ELF retains `libcrypt.so.1` in `DT_NEEDED`. Neither Parrot DSO has a crypt import or export in its dynamic-symbol listing.

The resolved OS file is `/usr/lib/x86_64-linux-gnu/libcrypt.so.1.1.0`, SONAME `libcrypt.so.1`, SHA256 `436788729ab71d794a66954d62e930c723e624587f39beb2f4f86ff1000b1d29`. Its only direct dependency is `libc.so.6`. The local `/usr/share/doc/libcrypt1/copyright` identifies Debian's libxcrypt package. The package database did not identify an installed release version, so this packet makes no version claim.

Neither the compiler-selected ASan/UBSan DSOs nor any private SDK DSO introduces libcrypt. Actual loader queries for the ordinary VM and both instrumented commands showed all private SDK providers resolving inside their installation. [provenance.json](provenance.json) retains ELF metadata and hashes, linker settings, GCC's conditional, the OS notice identity, and loader observations with ASLR addresses removed. The queries used the operating-system loader's `--list` mode with loader overrides cleared and an empty PATH; they did not execute program entrypoints.

## Exact correction

Only `tools/native_evidence.py` and `tests/test_native_evidence.py` changed in this correction. The validator adds the exact optional SONAME **`libcrypt.so.1`** to the documented operating-system ABI baseline. It introduces no wildcard rule, SDK-provider exception, or sanitizer reclassification. Private OpenSSL `libcrypto.so.3` remains subject to the private-installation rule.

Two focused regression methods establish that the exact OS ABI is accepted with and without explicitly pinned sanitizer runtimes, and is not required when absent. They reject `libcrypt.so`, `libcrypt.so.2`, and all 15 current private-provider SONAMEs when resolved outside the installation, in both ordinary and diagnostic audit modes. The existing exact sanitizer path/hash and production-rejection tests also passed.

The exact patch is [change.patch](change.patch). `before/` and `after/` retain both complete files as reviewed; [changes.json](changes.json) records their before/after SHA256 values. `git diff --check` passed. No product source, binary, or SDK changes were needed for this correction.

## Packet integrity

[manifest.json](manifest.json) records the size, SHA256, and retention origin of every other regular file in this bounded packet. Each copied artifact was byte-compared with its recovery original during curation. The raw logs and original provenance were copied unchanged. No tests, rebuilds, or canonical code edits were performed during curation.
