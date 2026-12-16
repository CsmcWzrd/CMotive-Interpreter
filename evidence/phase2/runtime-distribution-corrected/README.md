# Corrected development runtime distribution validation

The updated runtime ZIP passed complete member validation and the bounded relocated runtime/exemplar checks. This is DEVELOPMENT distribution validation, not a formal release-gate pass or production-readiness claim.

## Exact archive

- File: `CMotive-Interpreter-0.9.0-dev-Linux-x86_64-development-runtime.zip`.
- SHA-256: `2f785a37b71ecb089e8e98299439b95c4c9bbca0ba77d8378c20b7dea7d3fffc`.
- Bytes: 273,129,046.
- Verified members: 3,547.
- Embedded manifest SHA-256: `5e671425de276a9f6e5b249a7fdd206e6d8b088f4ea7a704fb1f65587bf41392`.

The unchanged reviewed development packager ran with `--profile runtime --require-complete`. Its report, exact invocation/environment and helper identities are retained under `package-controller/`. Source/test fingerprints remained equal to root's corrected publication identities during packaging. The prior local ZIP filename was intentionally replaced only after new member verification; root retained the prior archive in Library.

## Actual relocated execution

The unchanged reviewed validator extracted the archive into a new path containing spaces and UTF-8 characters. It verified all member hashes, types and modes, executed the relocated VM/compiler version commands, ran the prebuilt backend demo and Apache echo, then freshly compiled both header-free examples against a copied `Sys.exz` and executed them. The echo checks used both an empty body and 8,464 arbitrary binary bytes spanning 4 KiB boundaries. Backend console output, file output and log files were checked. The private loader audit observed 63 objects using 56 recorded loader commands under a clean loader environment.

All 68 recorded commands and all 20 checks passed. Validator execution took 13.254189204 seconds. The ZIP, extracted files and trusted helpers remained unchanged. Compile/VM/loader deadlines remain those of the unchanged validator. No provider, sanitizer, race, Apache HTTP/MPM or full-product suite was inferred from these example checks.

The exact report is `runtime-validation.json`, SHA-256 `4d9759e0a4b2383827cff8fc98080a051ea887ad48ba594a4b618a67198499fd`. The exact executed validator, trusted helper, controller, raw stdout/stderr, loader inventory, binary inputs, newly compiled images and produced application logs are preserved here.

## Preservation and scope

`PRESERVATION-MAP.json` maps all 162 retained source evidence files (1,505,790 bytes) to their original paths, with hashes and modes. Reports retain their original absolute observed paths. The roughly 465 MB extracted input tree remains outside the project and is not duplicated here; it is reproducible from the exact pinned ZIP. The map itself has SHA-256 `f5bcdb1e711ee3fb04d8b50c7e3ab0c8dda65eee804afff62ce36cee70d4b282`.

All 154 payloads in the original v0 validation preservation map were independently rehashed and remain unchanged. This new report is distinct from v0. New archive-specific ELF identities and explicitly limited prior metadata reuse are recorded separately in `../runtime-system-abi-corrected/runtime-system-abi.json`.
