# Standard-library migration scope

The 0.9.0-dev interpreter distributes three real bytecode libraries under module
ABI 7:

| Archive | Migrated CMotive source and executed role |
| --- | --- |
| `CMotiveAndObjective.exz` | The supplied iteration-43 class-based core: 43 original headers, 36 public classes and 227 public methods |
| `Sys.exz` | Interpreted system classes and original compatible functional APIs: IO with managed typed formatted-output collections, files, filesystem, strings, wide strings, math, networking, tasks, synchronization, logging, exceptions and algorithms |
| `SysSTL.exz` | Interpreted generic collection declarations, concrete compatibility functions and helper bytecode; consumers instantiate explicit typed specializations |

All executable library methods are Parrot bytecode. Operating-system services
use the documented closed, typed C gateway. Template interface metadata retains
generic declaration bodies for specialization by a consumer compiler; a generic
body is not claimed to be executable before specialization. None of these
archives links the native CMotive edition, and executing a library as a program
warns and stops before its initialization code can run.

Tool images, all three libraries and their consumers must use the same module
ABI. Rebuild ABI 6 and earlier archives for ABI 7; older module ABIs are rejected.
This does not change EXZ container format 2, XZ compression or the required
4096-byte member padding.

The complete core public API is exercised by the combined stateless replay and
stateful model suites. Sys and SysSTL have independent execution, boundary,
network/IO, synchronization, generic-storage and compatibility suites. Exact
counts and current results belong to `VERIFICATION.md` and its build-bound
receipts. Method coverage does not establish every input combination or every
possible generic type.

## Typed formatted output

The typed output interface introduced in ABI 6 remains available in ABI 7.

`Sys::IO::FormatArguments` is an ordinary managed class with a fixed collection
of typed records, exported class metadata and actual library bytecode. It
captures signed integers, unsigned integers, Double and Ldouble by value, while
character strings remain borrowed references checked at rendering time. Copies
own independent records and retain the same borrowed string references. The
new Formatter, OStream, IO package and Stdio forwarding overloads consume a
Const collection pointer; header-free imports and typed function pointers use
normal interface metadata and overload resolution.

The collection API and implicit zero/multiple-value console calls support
sequential conversions and signed dynamic width/precision. Requests are bounded
to 32 consumed value slots, 4096 format bytes excluding NUL and 1,048,575 rendered
payload bytes before a destination terminator. Complete-request validation and
staging precede output or destination mutation. This does not promise rollback
of argument-expression side effects or external bytes after an OS write failure.

Original one-value stream overloads and no-collection literal Printf/Sprintf
overloads retain their legacy behavior. An explicit `cout` declaration takes
precedence over the compiler's implicit console syntax. In particular,
`Plugin Sys::IO` supplies an ordinary global stream: use its `ExpectValues` /
`write(&values)` or `WriteFormat` methods for multiple values. This extension
does not add arbitrary native varargs or variadic input, and it does not close
the original-language parity blocker or the deferred Phobos scope. The exact
API, grammar, lifetime rules and test mapping are documented in
[FORMATTED-OUTPUT.md](FORMATTED-OUTPUT.md).

## What the supplied baseline had not implemented

The supplied core archive also contains an upstream D/Phobos reference and a
174-module porting inventory. It explicitly describes an incomplete typed port.
That reference archive is not a set of already implemented CMotive libraries
which can simply be bytecode-compiled.

`ORIGINAL-PHOBOS-INVENTORY.json` and `ORIGINAL-PHOBOS-BACKLOG.md` preserve the
original inventory and backlog verbatim from the supplied core archive. They
are historical scope records, not a newly verified status for the Sys modules
introduced by this interpreter. The original inventory contains 28 partial,
87 deferred, 13 direct-port blockers, 34 upstream-support modules, 3 deferred OS
service modules and 9 excluded external-dependency wrappers. Those categories
sum to 174 modules; they are not counts of newly completed interpreter modules.

The core migration preserves all supplied implemented CMotive algorithms. The
new Sys services add working managed APIs. Neither fact establishes complete
Phobos package/API parity: generic ranges and allocator protocols, the broad D
runtime-dependent APIs and the remaining deferred modules still require their
own CMotive design, implementation and tests. Similar names such as a Sys file
or math class are not asserted to implement all upstream `std.file` or
`std.math` signatures.

The original inventory comes from `docs/phobos-inventory.json` inside
`CMotiveAndObjective-1.0.0-core 2.zip`, whose SHA-256 is
`ccd813f52374efb561589572ff059dc229dd9e7b2673499dd3c7a460c445fada`.
Original core-header provenance is recorded separately in
`stdlib/SOURCE-PROVENANCE.json`.

## Other explicit compatibility boundaries

Generic containers preserve the supplied family APIs and document their actual
storage and complexity in `SYS-STDLIB.md`. A HashDict or BTree name is not a claim
that the supplied native implementation had a distinct hash-table or B-tree
engine. The interpreter implements typed storage rather than the original
native integer-address reinterpretation.

The language's supported class-value, array and callback forms determine valid
generic arguments. Owned class-value arrays introduced in ABI 5 remain available
in ABI 7 with explicit construction and destruction semantics. Cloning and
assignment require copyable values; the ABI 7
[NonCopyable ownership contract](NONCOPYABLE.md) also applies to containing classes
and class-value arrays. Whole-array address-of, multidimensional declarations and
array exception payloads remain outside the
profile. Managed tasks preserve shared state and lifecycle APIs with
cooperative scheduling, which differs from simultaneous native OS-thread
callbacks. Extended precision requires the explicitly qualified binary80 host
profile. These boundaries are documented and tested; they are not hidden behind
empty wrapper functions or success returns.
