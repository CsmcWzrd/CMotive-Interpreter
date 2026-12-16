# External backend build integration

This design was recovered from the source-only integration candidate and is now
integrated into the 0.9.0-dev phase-two tree. Executable recipes and test
registrations describe the required work; the current validation report records
the builds and tests actually completed. No inventory in this document implies
that a qualification run passed. Prior 0.8 results apply to their own frozen
inputs. The module ABI remains 7 and production readiness remains separately
gated.

## What is composed

The private SDK recipe preserves the existing nine dependency profiles and
adds libxml2 2.15.4, PCRE2 10.49 and ICU79.1. The original archive pins and
acquisition records are retained. The external libraries remain shared
libraries; runtime code never fetches, compiles or selects a host replacement.
CMotive's own adapter and build code remains Boost-licensed, while all external
licenses and per-file notices remain intact.

The earlier reviewed curl IMAP capability-refresh patch is applied to a fresh
verified curl source tree before its existing source build. The separately
composed `IMAPClient.RequireRev2` API and that provider patch have different
responsibilities. The provider refresh controls authentication after STARTTLS;
the opt-in API negotiates/guards its later authenticated rev2 operation. Their
presence is not full RFC9051 conformance.

Make and CMake include `host_xml.c`, `host_regex.c` and `host_unicode.c` once.
An enabled external profile defines `CMOTIVE_HAVE_XML`, `CMOTIVE_HAVE_REGEX` and
`CMOTIVE_HAVE_UNICODE` and links private `xml2`, `pcre2-8`, `icuuc` and `icudata`
alongside the existing network/database libraries. Disabling the external
profile leaves explicit unavailable stubs. The ordinary core-only shell
fixture links those stubs so every registered dispatcher resolves.

## Intended build sequence

Run these commands from the complete phase-two source tree. The recovered
candidate was applied only after its exact recorded preimages were verified.
Historical isolated `after/` directories are partial overlays and must not be
used as standalone runnable checkouts.

```sh
python3 3rd_party/build.py --fetch-only
python3 3rd_party/build.py
make CMOTIVE_NETWORK=1 all stdlib
sh tools/build_examples.sh
```

`--fetch-only` permits only the locked missing HTTPS artifacts. With the
retained archives present, the ordinary build is offline. An archive mismatch
halts; it does not select another mirror or version. The new profile requires
Python3.12+, a C compiler, a C++17 compiler, GNU make, the pinned CMake/CTest and
patchelf tools, and the existing source-build prerequisites. The implemented
recipe targets Linux x86-64. Another target needs a real separately built and
qualified provider profile.

ICU is built, checked and fully installed into a private intermediate prefix
before only its common/data runtime is staged. This avoids shipping its
intermediate stub data. Its whole `include/unicode` tree is a header superset;
the supported link set remains common/data. `icu-uc.pc` uses relative prefix,
exec_prefix, libdir and includedir assignments. No i18n/tool pkg-config or
build Makefile paths are advertised as installed capabilities.

Both current source-build identity guards must pass before commands are linked:

```sh
python3 3rd_party/curl_patch.py --verify-sdk 3rd_party/install
python3 3rd_party/backend_providers.py --verify-sdk 3rd_party/install
```

These checks bind current source/recipe/notice identities to retained completed
commands, selected artifacts and prior original/moved-prefix observations.
They do not execute providers and are not conformance tests. The actual build
must first execute the feature probe and strict loader audit. The ICU probe
observes `DataVersion`; it does not infer it from the library version. Unknown
external loader dependencies fail under the existing exact platform baseline.

## Required execution and evidence after integration

Run the unchanged existing qualification entry points against the new frozen
inputs. Schedule expensive source builds, native CMake and race work serially;
do not treat an old receipt or an interrupted subset as a current pass.

| Entry point | Proposed registered scope | What remains to observe |
|---|---|---|
| `tools/qualify_network.py` | Ten complete Python suite files, including XML/regex/Unicode and the expanded existing transfer suite | Actual methods, strict raw terminal result, existing native/protocol contracts, complete SDK and peer identity |
| `tools/qualify_native_components.py` | Nineteen components in each ordinary and ASan/UBSan mode | Thirty-eight completed component results, real assertion counts and unchanged independent leak-detector classification |
| `tools/qualify_sanitized_commands.py` | Twenty-six complete suite files using rebuilt instrumented commands/images/libraries | Real whole-command results and exact ASan/UBSan runtime pins |
| `tools/qualify_native.py` | Forty-one suite files in the independent native CMake flow | Actual configure/build/install/relocation and native-suite results |
| `tools/qualify_race.py` | Eleven components: four native adapter/service contracts plus seven whole-VM contracts; nineteen managed suite files | Real TSan availability/oracles, adapter results, separate four-thread first-use initialization, actual private-loader audit |
| `tools/check_clean_build.py` | Two fresh offline builds | Complete provider proof/artifact inventory, fifteen required private library families, unchanged interpreted EXZ equality contract |
| `tools/check_distribution.py` | Header-free interpreted consumption from an extracted runtime package | Actual XML/regex/Unicode availability, bounded behavior, versions and private library resolution |

These are inventories, not passed tests. The XML/regex/Unicode C harnesses
include their own adapter exactly once; shared extension lists filter that
adapter out. Their final assertion totals are read from successful raw output,
not guessed. The race build instruments first-party adapters, registry and
helpers. Its external provider DSOs are ordinary private source builds, so no
provider-internal TSan/ASan claim follows. The Unicode concurrency case starts
four threads at a barrier in a fresh process and asserts one initialization
attempt; a nonzero exit or timeout fails normally.

The release gate requires the new suite/component inventories, retained adapter
and test sources, final native count markers, exact Unicode first-use command,
and complete current SDK identities. It rechecks the three new TSan adapter
executables' loader resolution against the exact retained detector pins.
Source selectors include local patches and acquisition evidence. Existing
strict-LSan skip classification and protocol boundaries remain unchanged.

The separate **29-case public-libcurl capability-refresh harness** must also be
integrated into the future qualification flow or retained and validated as its
own required provider/input-bound result. Its cases are not unittest methods
and are not automatically executed by any of the counts above. Curl SDK READY
means source-build/relocation identity only. The original five-expected-case
then unexpected LOGIN-fallback proof remains historical; these recipes do not
convert it into a passing provider conformance result. Malformed/internal
provider-parser cases and wider IMAP behavior identified by that harness's
review remain separately scoped follow-up work.

## Packaging and decision boundary

The source and runtime packages keep exact external archives, recipes, local
patch/notice, acquisition records and licenses. The SDK keeps the completed
backend source/probe/loader proof used by reuse checks. CMake installs equivalent
source/notice context and private DSOs. Standard libraries continue to ship as
interpreted `.exz` libraries; the runtime smoke uses linked EXZ exports without
requiring standard-library headers.

Actual provider builds, enabled/disabled native contracts, the new managed
scenarios, source reproducibility, relocation, distribution checks and required
negative receipt regressions remain pending. No source-only comparison or
receipt schema can establish those execution results. Existing leak, platform,
async/cancellation and broader protocol production requirements remain in
force; this candidate does not waive them.
