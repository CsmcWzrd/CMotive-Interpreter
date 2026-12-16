# Shipped runtime system ABI observation

The saved Linux x86_64 development runtime has observed symbol-version needs
through **GLIBC_2.38, GLIBCXX_3.4.30, CXXABI_1.3.9 and GCC_3.0**. These are
requirements of the measured ELF files. They do not establish compatibility with
every distribution satisfying those version labels and do not qualify a release.

The completed machine-readable observation is
`runtime-system-abi-completed.json`. It retains the full original object records
and commands and explicitly references the unchanged, partially failed first
observation, `runtime-system-abi.json`.

## Input and scope

The runtime ZIP is
`CMotive-Interpreter-0.9.0-dev-Linux-x86_64-development-runtime.zip`,
273,125,526 bytes, SHA-256
`e3eae72dd2bd66247db12212e2fac9a2dfb2cf3dc5b565c38b70efedaccbdada`.
Its 3,547-member manifest is retained as
`DEVELOPMENT-CHECKPOINT.observed.json`, SHA-256
`404e3612516e973faeea0167782ba766b68a0ec7289b4485cf783d6009625456`.

The collector selected ELF files from the pinned runtime manifest, independently
hashed the matching canonical files and deduplicated metadata inspection only
after establishing byte identity. It inspected 122 paths representing 75 unique
contents. `shipped-elf-alias-map.json` preserves every alias-to-content mapping;
`shipped-elf-identity-closure.json` verifies all 122 canonical paths again after
collection. Their hashes, sizes and modes remained unchanged.

| Runtime area | ELF paths | Highest required GLIBC version |
| --- | ---: | --- |
| `bin/` | 3 | `GLIBC_2.38` |
| `lib/` | 1 | `GLIBC_2.38` |
| `3rd_party/install/` | 87 | `GLIBC_2.38` |
| `3rd_party/apache/install/` | 30 | `GLIBC_2.38` |
| `apache/mod_cmotive.so` | 1 | `GLIBC_2.38` |

Each unique content was inspected once with the exact argv shape
`/usr/bin/readelf --wide --version-info --dynamic <canonical-object>`.
The report records every concrete argv, working directory, environment, 15-second
deadline, exit status, input and tool hashes, elapsed time, and raw stdout/stderr
hashes. The raw files are retained under `logs/`. Requirements were parsed only
from the version-needs section, separately from exported version definitions;
declared record counts were checked. The numeric maxima including and excluding
weak requirements are identical. No nonnumeric GLIBC, GLIBCXX, CXXABI or GCC
requirements were present in these shipped files.

## C++ and GCC runtime dependency

The three byte-identical aliases `3rd_party/install/lib/libicuuc.so`,
`libicuuc.so.79` and `libicuuc.so.79.1` have SHA-256
`9c8b76ab08f6dcf8d12c6a047e426163161256702c13085190d19a697ff445f8`.
They are the only distinct shipped content with direct `DT_NEEDED` dependencies
on both `libstdc++.so.6` and `libgcc_s.so.1`. Their required maxima are:

| Dependency | Highest required symbol-version namespace |
| --- | --- |
| `libstdc++.so.6` | `GLIBCXX_3.4.30` and `CXXABI_1.3.9` |
| `libgcc_s.so.1` | `GCC_3.0` |

Both `bin/CMotive` and `bin/CMotiveBCC` directly need `libicuuc.so.79`, so their
runtime dependency graphs also include these system libraries. The earlier
retained development runtime loader audit,
`../runtime-distribution/private-loader-resolution.json`, observed both libraries
as system dependencies during relocated execution with loader overrides removed.
This metadata task did not repeat that execution or loader audit.

Documentation should therefore explicitly name the system `libstdc++.so.6` and
`libgcc_s.so.1` dependencies in addition to the documented libc and other system
runtime dependencies. The namespace numbers are not minimum compiler versions.
No compiler needs to be installed solely to supply a compatible C++ runtime.

## Actual inspection host

The retained `/etc/os-release` content identifies Debian GNU/Linux 13 (trixie).
The existing host compiler banners report GCC and G++ 14.2.0, Debian build
14.2.0-19. `getconf GNU_LIBC_VERSION` reports glibc 2.41. GNU readelf reports
Binutils for Debian 2.44.

| Host runtime file | Highest exported numeric versions |
| --- | --- |
| `/usr/lib/x86_64-linux-gnu/libc.so.6` | `GLIBC_2.41` |
| `/usr/lib/x86_64-linux-gnu/libstdc++.so.6.0.33` | `GLIBCXX_3.4.33`, `CXXABI_1.3.15` |
| `/usr/lib/x86_64-linux-gnu/libgcc_s.so.1` | `GCC_14.0.0` |

The completed report contains their full hashes, sizes, resolved paths, parsed
definitions and exact raw readelf outputs. Compiler `-print-file-name` queries
resolved the C++ and GCC runtime paths. The listed exported maxima describe these
host files, not general guarantees about any file carrying the same SONAME.

## Retained failure and continuation

The original collector completed all 75 shipped-object inspections and compiler
and libc banner queries, then stopped when `dpkg-query` reported no packages
matching `libc6:amd64`, `libstdc++6:amd64`, `libgcc-s1:amd64`,
`gcc-14-base:amd64` or `binutils`. No package-manager versions are inferred.
The failed command, stderr, traceback and original report remain unchanged.

`complete_host_observation.py` verifies the original report and all 160 retained
stdout/stderr files, reparses the 75 successful object outputs, and performs only
the five previously missing host commands: two compiler runtime-path queries and
three runtime readelf inspections. It then verifies all shipped canonical file
identities. No original command was repeated. Across both observations the report
contains 85 exact commands: 84 successful metadata commands and the one retained
failed package query.

The final status is
`METADATA_INVENTORY_COMPLETE_PACKAGE_METADATA_UNAVAILABLE_NO_COMPATIBILITY_QUALIFICATION`.
Both helpers, both reports, the full raw logs, the archive manifest, alias map and
final identity closure are retained in this evidence directory. No shipped ELF
was executed, and no source, tests, qualification tools or product documentation
were modified by this task. This is an ABI observation for a development snapshot;
it gives no production-ready or formal release-gate credit.
