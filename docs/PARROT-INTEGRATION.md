# Parrot integration and command images

## Runtime architecture

CMotive uses the actual supplied Parrot 8.2.0-devel source and PBC 13.1 engine.
The C embedding adapter calls public Parrot APIs. It does not launch an external
Parrot process, invoke Python, or load the native CMotive toolchain.

The installed native commands load `libexec/CMotive.exz` or
`libexec/CMotiveBCC.exz` from their own executable directory. Those images are
real Parrot bytecode programs that parse arguments, issue help/version output
and request compiler/runtime actions through a typed gateway. The C compiler,
archive decoder and VM adapter are engine services. The command images do not
pretend that those C algorithms have become self-hosted CMotive code.

An engine request is copied into a bounded task object, then executed only after
the command-image VM finishes and is destroyed. This prevents nested active
Parrot master interpreters. Failure after queuing a request cancels it; successful
queuing alone is not treated as a successful compilation. Actual engine/program
status propagates back to the caller. Nested image dispatch has an explicit
limit. A missing or corrupt image stops the command without a native parser
fallback.

## Compilation and serialization

`cm_parrot_compile` obtains the PIR compiler with `imcc_get_pir_compreg_api`,
invokes compilation through the public PMC API, and serializes using
`Parrot_api_serialize_bytecode_pmc`. UTF-8 PIR uses a stable virtual filename and
hash seed. Scanner line/column initialization is patched so allocator state
does not enter PBC debug metadata.

Serialization preserves the explicit byte length. A checked, exclusive private
output file avoids the upstream file writer's nontruncating/short-write behavior.
The driver validates source markers before this stage and atomically publishes
EXZ only after compilation and packaging succeed. Previous output survives a
failed compilation.

The IMCC performance patch replaces a register-by-instruction search with an
operand-driven analysis. The pinned patch and recorded comparisons preserve
bytecode output; the improvement does not remove type, lifetime or archive
validation.

## Execution and host services

`cm_parrot_run_host` checks every PBC member's header and basic architecture
profile, copies it into aligned memory, loads all modules, retains GC roots,
initializes libraries in dependency order, and invokes the executable's `:main`
subroutine. The frontend names that entry `cmotive_entry`. UUID type and size
must be zero, matching compiler output and excluding an unused upstream UUID
reader path. Execution needs no temporary PBC files.

A managed host gateway uses Parrot's existing public `vP` NCI thunk. There is no
new libffi dependency. Requests name a registered operation and carry typed
managed values; the bridge checks arity, type, bounds, null state, ownership and
numeric range before passing copied buffers or opaque handles to C services.
It does not reinterpret a CMotive integer or managed pointer as an arbitrary
native address. Handles are owned by the current interpreter. Host-returned
strings distinguish owned buffers from copied borrowed snapshots, and invalid
release or alias access is diagnosed.

The API-state patch preserves the previous `api_jmp_buf` and stack marker when a
host callback reenters a public Parrot API. Otherwise a callback could erase the
outer return boundary and a subsequent Parrot exit could terminate the process
before a staged compiler action ran. Regression tests check observable file
creation and C return control after normal return, exit zero, nonzero exit and
runtime error.

The seventh patch guards the zero-byte copy when exporting an empty Parrot
string. Export still allocates storage and writes the full encoding terminator;
nonnull empty values remain distinct from null strings. The public callback
fixture checks exact empty/nonempty export bytes and one-, two- and four-byte
terminators, together with callback return/error behavior. Its focused
187-check full-runtime ASan/UBSan PASS is in `evidence/empty-export-after.json`.

## Destruction and diagnostics

Every interpreter is created with Parrot's full-destruction flag. The adapter
retrieves and drains retained result/exception state on both successful and
failed paths before teardown, preserving the first diagnostic. Host resources
are then closed and managed roots released. The IMCC cleanup patch also frees
partial compilation units after parse failures.

Repeated valid/invalid compile, successful run, exit and exception paths are
measured against post-warmup allocator baselines. Runtime qualification records
which binaries and full Parrot builds were instrumented. Allocator accounting
and ASan/UBSan results do not establish LSan or TSan results; those require their
own detector probes and executed receipts.
See `docs/NATIVE-RUNTIME-QUALIFICATION.md` and the corresponding receipts.

CMotive tasks use the local cooperative scheduler and explicit `Yield`/`Join`
logic. They avoid the upstream `Task.wait` path that deadlocked in the recorded
embedding probe. Scheduler-aware public locks yield instead of blocking the
only VM executor. No arbitrary native thread calls into a live interpreter.

Full-runtime ThreadSanitizer testing found an alarm-counter race even in this
cooperative profile: the alarm worker wrote the serial under a mutex, while the
scheduler read it without that mutex. The sixth patch takes one snapshot under
the existing lock and uses that snapshot for comparison and acknowledgement.
It introduces no new lock ordering and leaves notification and thread join
outside the alarm mutex. A persistent public-API regression reproduces the old
race and exercises real alarm delivery across 36 complete VM lifetimes. The
formerly failing managed-lock suite is also rerun under the instrumented VM;
no race suppression is used.

## Offline build and provenance

The original ZIP is preserved, with all eight complete Artistic-2.0 patches and
`vendor/parrot-runtime-patches.json`. The core-Perl installer validates the base
archive, patch contents and every original/patched target digest before any
write. It accepts an already fully patched tree, upgrades exact completed five-,
six- and seven-patch prefixes, and rejects unknown or partially applied patch
states. The manifest still covers 30 distinct targets: the seventh and eighth
patches follow earlier modifications to `src/string/api.c` and
`src/packfile/api.c` respectively.

```sh
perl tools/apply_parrot_patches.pl /path/to/parrot-master
sh tools/build_parrot.sh /path/to/parrot-master
make PARROT_SRC=/path/to/parrot-master
make PARROT_SRC=/path/to/parrot-master stdlib
```

`tools/bootstrap.sh` extracts and builds from the included ZIP without network
access. The qualified Make configuration disables optional GMP, libffi, ICU,
gettext, OpenGL, readline, PCRE and zlib integrations. On Linux, native commands
use a relative `$ORIGIN/../lib` runtime search path. The host supplies libc,
libm and liblzma; a separate Parrot installation is unnecessary.

CMake/CTest and native presets require a Parrot SDK built for the selected OS,
architecture, compiler and C runtime. The current profile requires 64-bit
Parrot integers, binary64 Parrot numbers, and SDK headers matching the native
pointer width. Other host layouts must be executed and verified with
`tools/qualify_native.py`; supplying a configuration file alone does not qualify
a platform. Do not reuse Linux-generated Parrot headers on Windows or macOS.

## Compatibility limits

PBC is interpreted code, not native CMotive object code. Pinning PBC 13.1 and
validating its outer header do not constitute a full hostile-bytecode verifier.
EXZ checksums detect corruption; they do not authenticate a publisher.

The included runtime evidence states its exact native host and remaining
platform, endianness, leak/race and OS restrictions. Historical 0.4 clean-build
receipts remain historical; current-version reproducibility must use current
source and patch identities. Broad five-patch upstream execution, the focused
sixth-patch alarm correction and the focused seventh-patch empty-string result
have separate scopes. The eighth patch corrects newly grown debug-line storage
after a failed seven-patch clean-build comparison. Final qualification of the
complete eight-patch runtime requires matching receipts; none of those earlier
results substitutes for its current native,
whole-command, race or clean-build receipts. Parrot keeps its Artistic License 2.0. Newly
written adapter code is under Boost Software License 1.0, with original MIT
frontend provenance retained separately.
