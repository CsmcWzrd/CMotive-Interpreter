# Numbered CMotive interpreter examples (001–158)

The files in this directory are sourced from
[CMotive-CFrontEnd/examples](https://github.com/CsmcWzrd/CMotive-CFrontEnd/tree/main/examples)
at commit `aa51d7e4d23a87716d6d3eb9c060412da6c0e354`. The collection mirrors
the full numbered directory listing rather than the older upstream manifest
(which ends at 153). It includes uppercase and lowercase CMOT/CMTV extensions.
The original bytes, three upstream headers, upstream manifest and Boost 1.0
license are preserved in `upstream-originals.zip`. The license applies to
these imported examples. `expectations.json` records the upstream Git blob
identities, SHA-256 identities, and expected results of all 158 files and
five installed header fixtures.

The interpreter requires exact first and last-line markers. All files have
these markers. Eleven examples also have narrowly scoped source adaptations (four detailed below):
091 constructs a concrete subclass; 103 implements a real function template;
107 exercises typed exception handling; 112–114 use allowed include roots
and verify actual declarations; 115 uses a supplied nested package header.
No include-traversal restriction is weakened.

P2-156 implements the body-defined interpreted Extern decorator; four remaining examples use the explicit P2-154 interpreted equivalents:

- 030: unchanged upstream body plus the mandatory interpreter envelope. Native foreign linkage remains forbidden; bodyless Extern declarations fail. Separate compiler semantic tests assert local calls, overloads, linkage across EXZ libraries, and invalid contexts.
- 079: typed callback rebinding, not an implicit free-function Overridable decorator.
- 089: single public inheritance plus private composition; verify dynamic dispatch and component state, not multiple inheritance.
- 096: bounded packing accessors with exhaustive 256-byte-state checks, not named bit-field declaration syntax.
- 104: signed 32-bit and 64-bit views of a defined shared integer representation, not native union aliasing.

The original frontend files are unchanged in the verified upstream ZIP. The
runner constructs separate envelope-only copies and requires all four remaining original
unsupported syntaxes to reject with the prior specific diagnostic, exit 1 and
no output EXZ. These negative probes are not counted in the 158 runnable cases.
The changes intentionally do not permit FFI or unsafe native-memory aliasing.
Full language syntax parity remains outstanding.

## Compile and execute

From the interpreter source tree, with the complete native runtime built:

```bash
bin/CMotiveBCC examples/numbered/001_hello_world.CMOT -I stdlib/include -I examples/numbered/headers -o hello.exz
bin/CMotive --verify hello.exz
bin/CMotive hello.exz
```

On Windows PowerShell, replace the commands with `.\bin\CMotiveBCC.exe`
and `.\bin\CMotive.exe`. For an installed
binary distribution, provide the actual bin and standard-library include
paths. The VM and compiler must retain their command images and DLLs.

## Test the complete corpus

```bash
python3 tests/run_numbered_examples.py --examples examples/numbered --headers examples/numbered/headers --stdlib-include stdlib/include --bin bin --out build/numbered-example-receipts --unique-output
```

On Windows use `python` instead of `python3`. Use the path of the actual
native runtime for `--bin`. CMake native builds with tests and Python
enabled register `numbered_examples`; run
`ctest --test-dir <build-dir> -C Release -R numbered_examples --output-on-failure`.
Compile-only/cross builds do not demonstrate native execution. A strict
runner validates the input identities, compiles, verifies EXZ, executes
with bounded timeouts and checks output markers plus exit status. Every
case records commands, stdout, stderr and hashes. Expected rejections
are distinct from successful compilation/execution. Some upstream cases
are only syntax/exit-code smoke tests, not comprehensive semantic proofs.
Network-provider parity and target-native Windows/ARM64 qualification are
outside the scope of this core example test.

Run artifacts must stay outside this source directory. The normal
reproducible EXZ archive inventory remains the existing top-level demo
images; the numbered corpus is executed separately and source-packaged.
