# ABI metadata bound to the corrected runtime ZIP

This observation binds the ELF symbol-version inventory to corrected runtime ZIP SHA-256 `2f785a37b71ecb089e8e98299439b95c4c9bbca0ba77d8378c20b7dea7d3fffc` and manifest SHA-256 `5e671425de276a9f6e5b249a7fdd206e6d8b088f4ea7a704fb1f65587bf41392`. The fresh distribution-validation report must pass before this collector accepts the input. Prior archive-wide hashes are not applied to the new archive.

The collector independently verified all 122 selected archived/extracted/canonical ELF paths before deduplicating their 75 unique contents. The complete per-path mapping is retained in `shipped-elf-alias-map.json`.

## Fresh inspection and exact reuse

Three shipped ELF contents changed: `bin/CMotive`, `bin/CMotiveBCC` and `bin/build-tool-images`. Each received fresh `readelf --wide --version-info --dynamic` inspection from the relocated extraction. The unchanged core `lib/libparrot.so.8.2.0` was also inspected freshly.

Only the other 71 byte-identical private-provider/Apache contents reused earlier metadata. Every reuse record includes the prior object identifier, aliases and exact readelf command, hashes the unchanged prior raw stdout/stderr, reparses them with the pinned parser, and retains copies of those raw outputs. The prior completed report is also retained. SHA-256 identity of each current archive/extraction/canonical alias is the basis for reuse; historical filenames alone are insufficient.

The prior report SHA-256 is `2d8dd2fd99b0a971d1602a05653f0583b52b66a76831a8f730d74e86dbec06fd`, associated with the explicitly different v0 archive SHA-256 `e3eae72dd2bd66247db12212e2fac9a2dfb2cf3dc5b565c38b70efedaccbdada`. That report and the prior raw records remain unchanged. The collector does not open the old archive's reused local filename as though it still contained v0.

## Observed requirements

| Namespace | Highest required version in the corrected shipped files | Highest exported version in the freshly inspected host runtime |
| --- | --- | --- |
| GLIBC | `GLIBC_2.38` | `GLIBC_2.41` |
| GLIBCXX | `GLIBCXX_3.4.30` | `GLIBCXX_3.4.33` |
| CXXABI | `CXXABI_1.3.9` | `CXXABI_1.3.15` |
| GCC | `GCC_3.0` | `GCC_14.0.0` |

The three byte-identical ICU common aliases remain the direct dependencies on `libstdc++.so.6` and `libgcc_s.so.1`; CMotive and CMotiveBCC load them through ICU. The current host again reports glibc 2.41 and GCC/G++ 14.2.0. Host libc, libstdc++ and libgcc ELF metadata was inspected freshly. The historical unavailable dpkg-query metadata is preserved without an unchanged retry and is not used to infer current package-manager versions.

Eleven new metadata commands completed successfully in this observation; no shipped ELF was executed by this collector. Actual relocated execution is recorded separately under `../runtime-distribution-corrected/`. The new ABI report SHA-256 is `dd0276335141fcae0646e8538f64e975d07164be5ec8dac14a5359afe56dcd43`.

All archive, extracted and canonical ELF identities remained unchanged at closure. Version-need maxima are observed lower bounds for these exact bytes, not a minimum compiler version, arbitrary-distribution compatibility proof or formal release qualification. No source, tests, SDK, product documentation or qualification outputs were changed by this metadata task.
