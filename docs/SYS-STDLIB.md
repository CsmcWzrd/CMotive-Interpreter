# Interpreted Sys standard library

## Scope and distribution

`stdlib/Sys.CMOT` compiles the system classes into the independent library
`stdlib/Sys.exz`. `stdlib/SysSTL.CMOT` compiles generic STL declarations, concrete
compatibility classes and helper bytecode into `stdlib/SysSTL.exz`; the compiler
instantiates requested types when importing that library. CMotive library
functions compile to Parrot bytecode. The native interpreter implements a closed,
typed host-service registry for operating-system access; this does not link the
native CMotive frontend/runtime or expose an arbitrary native foreign-function
interface.

Both libraries have library-kind EXZ metadata and `.LIBCMOT` bytecode members.
They have no executable `.EXZCMOT` main member. Running a library as an application
is rejected before its initialization code executes. EXZ uses XZ compression and
the same 4096-byte padding and verification rules as the core library.

This API description follows 0.9.0-dev / module ABI 7. Tool images, libraries and
consumer archives must be rebuilt together; ABI 6 and earlier modules cannot be
mixed with this runtime. EXZ container format 2 remains unchanged. The current
build's qualification outcomes belong to [VERIFICATION.md](../VERIFICATION.md)
and its receipts, not to this API description.

The existing 43 core headers, 36 core classes and 227-method API baseline are
retained separately in `CMotiveAndObjective.exz`. The Sys work adds actual
interpreted implementations of the supplied frontend's system library; it does
not turn the separately inventoried deferred Phobos modules into completed APIs.

For a program importing the compiled interface, no source headers are needed:

```sh
CMotiveBCC stdlib/Sys.CMOT --library --module Sys -I stdlib/include -o stdlib/Sys.exz
CMotiveBCC examples/sys-library-demo.CMOT --link stdlib/Sys.exz -o sample-example.exz
CMotive sample-example.exz
```

The example prints `linked Sys 42` after two managed tasks coordinate through a
mutex. It also calls the imported Math and IO classes. The compiler consumes the
interface metadata from the library and embeds/verifies the required bytecode
modules in the application archive.

Source-based single-unit compilation can use `Plugin Sys::IO`, etc., with
`-I stdlib/include`. New Sys headers use scoped `Package` blocks so their imports
do not change the caller's package. Every interpreted source/header has the exact
case-sensitive `#####CMotive` and `#####CMotive-End` envelope.

## Implemented modules

| Module | Public classes and behavior |
|---|---|
| `Sys::IO` | `OStream`, `IStream`, `Formatter`, `FormatArguments`, `FormatValue`, `HostError`; bounded typed formatted output, input, counted binary `ReadBytes`/`WriteBytes`, fluent `cout`/`cin`, error details |
| `Sys::File` | `File`; binary open/read/write/seek/tell/eof/flush/close with opaque managed handles |
| `Sys::Filesystem` | `Path`, `Filesystem`; stat-based existence/kind/size, directory creation, rename, remove, current directory |
| `Sys::String` | `CString`, `Memory`, `Character`, `StringParser`; checked byte-string algorithms, numeric conversions, parsing, bounded memory operations |
| `Sys::Wide` | `Wide16String`, `Wide32String`; checked 16/32-bit code-unit length, comparison, copy, concatenate and search |
| `Sys::Math` | `Math`, `MathExtended` and original functional APIs; Double math, Float32 variants, exact Ldouble math, classification, checked integer helpers, reference outputs |
| `Sys::Net` | `Socket`, `Net`; TCP/UDP, IPv4/IPv6, raw/ICMP creation, managed send/receive, bind/connect/listen/accept, timeouts and nonblocking mode |
| `Sys::Network` | `Network`, `HTTPClient`, `SMTPClient`, `POP3Client`, `IMAPClient`, `TelnetClient`; bounded HTTP/1.x, HTTP/2 and HTTP/3 transfers, mail clients and Telnet exchange. IMAP covers selected retrieval/command operations, not complete IMAP4rev2 conformance. [API and limits](NETWORK-CLIENTS.md). |
| `Sys::SSH` | `Session`, `Channel`; SSHv2 server verification, password/key authentication and bounded channel I/O. [API and limits](SSH-SNMP.md#sshv2-api). |
| `Sys::SNMP` | `Client`, `Response`; numeric-OID SNMPv1/v2c and v3 SHA-256/AES-128 authPriv requests, typed values and retained responses. [API and limits](SSH-SNMP.md#snmp-api). |
| `Sys::TLS` | `TLSConnection`, `TLSListener`; verified TLS 1.2/1.3 connections, server listeners and bounded binary I/O; obsolete SSL is excluded. [Transport contract](TLS-QUIC.md). |
| `Sys::QUIC` | `QUICConnection`, `QUICListener`, `QUICStream`; native QUIC connections/listeners and explicit bidirectional or unidirectional streams, separate from HTTP/3 framing. [Transport contract](TLS-QUIC.md#quic-streams). |
| `Sys::Web` | `Web`, `FormFields`, `HttpHeaders`; strict URL/form codecs, ordered duplicate fields, HTML escaping, validated headers, cookies and deterministic MIME/status helpers. [API and limits](WEB-BACKEND.md). |
| `Sys::Backend` | `Crypto`, `Compression`; secure random bytes, SHA-256/SHA-512, HMAC, PBKDF2-HMAC-SHA256, constant-time equality and bounded zlib/gzip compression. [API and limits](BACKEND-SERVICES.md). |
| `Sys::Database` | `SQLiteConnection`, `SQLiteStatement`; bounded embedded-SQLite subset with one prepared SQL statement, typed bindings, row access and explicit SQL transactions; native extension loading is unavailable. [API and limits](DATABASE.md). |
| `Sys::Thread` | `Thread`, `Threading`; managed callback start/join/detach/current/yield, plus OS sleep services |
| `Sys::Locks` | `Mutex`, `RecursiveMutex`, `RwLock`, `SpinLock`, `ConditionVariable`, `Semaphore`; scheduler-aware synchronization and timed waits |
| `Sys::Logging` | `Logger` and original functional APIs; level filtering, context-owned file/console destinations, flush and checked I/O results |
| `Sys::XML` | Bounded UTF-8 XML reader/document metadata with DTD and external-resource resolution disabled |
| `Sys::Regex` | Counted Unicode/binary PCRE2 matching and independent capture snapshots with resource limits |
| `Sys::Unicode` | Strict UTF-8, NFC/NFD/NFKC/NFKD, case folding and explicit-locale casing through ICU |
| `Sys::Exception` | `Exception`, `throwText`, `throwCode`, `lastCode`; managed exceptions and per-VM exception-code state |
| `Sys::Algorithms` | `Algorithms`; 11 actual sort algorithms, 5 search algorithms, sortedness, reverse, rotation, adjacent uniqueness and comparisons |
| `Sys::STL` | 12 generic collection families described below; typed storage and method specialization without native integer bit reinterpretation |

The original compatible functional wrappers remain available. IO also provides
lowercase qualified `Sys::IO::print`, `println`, `printf`, `sprintf` and `scanf`
aliases used by the supplied QA fixtures. `Sys::Stdio` imports IO for compatibility.
The original bootstrap compiler's qualified compatibility names are ordinary
interpreted functions: `MinI64`/`MaxI64`/`CompareI32`, `SocketTcpIPv4`/
`SocketUdpIPv4`/`SocketClose`, capitalized Thread calls, Stdio calls, and both
Logging spellings. The thirteen concrete STL handle functions (`VectorCreate`,
`DictPutI64`, etc.) use managed typed objects. Their original Null, fallback and
duplicate-insertion return conventions are retained; wrong-kind or destroyed
handles raise a diagnostic.

## Managed host boundary

`src/host_intrinsics.def` is the shared compiler/runtime descriptor registry. It
includes the Web, transfer, SSH, SNMP, TLS, QUIC, Backend, Database, XML, Regex and Unicode extension
descriptor files. `src/host_services.h` defines the VM-independent C boundary;
`src/host_extensions.h` supplies the shared context-bound resource, returned-string
and error helpers used by those extension dispatchers. The compiler checks
arguments before emitting a call to the registered Parrot bridge, which validates
the runtime values again.

Scalar arguments are signed 64-bit integers, binary64 numbers, or exact extended
precision values carried by the `l` descriptor. Existing fixed operations can
also carry a Uint64 bit pattern in the integer carrier when the descriptor's
operation explicitly requires unsigned interpretation. The typed formatting
tail introduced in ABI 6 distinguishes signed and unsigned values with explicit
`I64` and `U64` tags; it does not reinterpret a high unsigned value as negative.
Strings are bounded, NUL-terminated managed Char arrays.
Byte buffers are snapshots of managed Char/Uchar allocations, with write-back only
for explicitly mutable parameters. Reference outputs address one checked managed
numeric cell. Native handles are registry identifiers inside tagged managed
objects; sockets also use registry identifiers rather than OS file descriptors.

The native service limit is 1048576 bytes per buffer and 4096 live host resources.
The bridge separately caps explicitly owned returned strings by count and total
bytes. Bounds/type errors, use of a closed or wrong-kind handle, unavailable
services, unsupported formatting and allocation-limit violations return a
nonempty diagnostic and raise a VM error. Normal OS failures retain the API's
`-1`/Null convention and set `HostError.Code()` / `cmotive_sys_error_last()`.

Host calls cannot reinterpret an object record or a Double array as native bytes.
`Memory` operates on byte buffers. A Void* parameter preserves a managed reference;
it never carries a native memory address. A socket identifier is usable only in
the interpreter context that created it.

Resource-owning classes use ABI 7's `NonCopyable` contract. Existing owners cannot
be copied, assigned, passed by value or returned by copy; use typed pointers to
borrow them. Fresh exact-class construction and factory-result ownership transfer
remain available. The restriction propagates through owning value fields, arrays
and bases; see [NONCOPYABLE.md](NONCOPYABLE.md). Ordinary copyable values, including
`FormatArguments`, retain their documented value-copy behavior.

### String ownership

`CString.Duplicate`, `Trim`, `ToUpper`, `ToLower` and the corresponding allocating
functional APIs return explicitly owned managed arrays. `freePtr` releases only
a registered owned allocation at its original base. Null is allowed; interior
pointers, local arrays, already-freed allocations and arbitrary references are
rejected. All aliases share the backing array, so later access through an alias
fails after release.

`StringParser.At`, `strerror`, and `HostError.Message` return GC-managed snapshots.
They do not consume an explicit-allocation registry entry and must not be passed
to `freePtr`. A parser-cell snapshot remains valid after `StringParser.Clear`.
The parser's opaque table resource is released by Clear/destruction, independently
of snapshots already returned to the program. This keeps repeated reads usable
without requiring callers to free borrowed-cell results.

### Formatting and input

ABI 6 introduced ordinary managed collection overloads alongside the original API;
ABI 7 retains them.
`FormatArguments` captures up to 32 values through `Add(Int)`, `Add(Uint)`,
`Add(Double)`, `Add(Ldouble)` and `Add(Char*)`. `Add` returns the collection
pointer for chaining. `Count`, `Capacity`, `Empty` and `Clear` expose its bounded
state; a 33rd addition fails without changing its existing values. The collection
stores numeric values by value and borrows managed character strings. It reads
those characters at rendering time and rejects references whose allocation or
owning class has expired. `Clear` drops references without freeing borrowed
storage. Copies have independent value records while retaining the same borrowed
string references. Narrow integers and Float use ordinary overload conversions,
preserving integer signedness and previously rounded binary32 values.

| Ordinary API | Behavior |
| --- | --- |
| `Formatter.Printf(format, &values)` | Returns the output byte count after a checked typed request. |
| `Formatter.Sprintf(destination, format, &values)` | Formats into the remaining managed destination capacity, including a final NUL. |
| `OStream.ExpectValues(format)` / `expectValues(format)` | Validates and retains the new format on that stream; the lowercase form returns the stream pointer. |
| `OStream.write(&values)` | Renders a collection using that stream's retained format and returns the stream pointer. |
| `OStream.WriteFormat(format, &values)` / `writeFormat(format, &values)` | Writes without changing the retained format; the uppercase form returns the count and the lowercase form is fluent. |
| `Sys::IO::Printf` / `Sprintf`, lowercase `printf` / `sprintf` | Exported ordinary function overloads with the collection parameter. |
| `Sys::Stdio::printf` / `sprintf` | Ordinary forwarding overloads to the same IO implementation. |

These overloads accept `Const FormatArguments*`. Their class layouts, methods
and overload identities are exported through the Sys library interface and work
without source headers, including typed function-pointer selection. The compiler
requires the canonical `Sys::IO::FormatArguments*` type at the collection host
boundary; arbitrary class values, derived-class substitutes and raw `Void*`
references are not accepted. A pointer to a live element of a class-value array
is valid. [Implementation](../stdlib/include/Sys/IO.HMOT) and
[library execution checks](../tests/test_format_library.py).

The new request supports sequential signed/unsigned integer, floating, string
and byte-character conversions, plus `%%`. Signed dynamic width and precision
operands consume slots before the corresponding value. Negative width requests
left alignment; negative precision is omitted. All consumed slots, including
those controls, must match the format exactly. The limits are 32 slots, 4096
format bytes excluding NUL, and at most 1,048,575 rendered payload bytes before
the final destination NUL. Empty format text consumes zero slots. Integer length
modifiers normalize to the managed value width; actual Double or Ldouble values
select their respective precision. `%n`, `%p`, positional conversions, native
wide-string formats and arbitrary native varargs remain unavailable.

The bridge snapshots the format and string inputs, and the formatter validates
and stages the whole result before output or destination write-back. A bad
conversion, missing or excess value, stale string, type mismatch or insufficient
capacity produces no formatted prefix and does not change the destination.
Aliasing the destination with a format or input string is supported through
those snapshots. The operation does not roll back side effects in the caller's
argument expressions. An OS write/flush failure can occur after partial external
output; it follows the normal failure-result and host-error convention. Host
console output is flushed before returning to the VM to preserve ordering with
`Print`/`Println` calls, including calls without newlines.

The original no-collection `Formatter.Printf(format)` and
`Sprintf(destination, format)` overloads still accept literal text and `%%` only.
The original ordinary `OStream.Expect`/`expect` and scalar/string `write(value)`
methods retain their one-conversion contract, fixed width/precision and
less-than-240-byte format bound. They do not accept dynamic `*` fields or multiple
conversions. A literal-only legacy format may ignore the supplied value; the new
collection API instead enforces exact consumption. `WriteInt`, `WriteDouble` and
`WriteLdouble` retain their plain typed output.

Implicit `cout.expect(format).write(a, b, ...)` is available when no ordinary
declaration binds `cout`: zero or multiple values use the new strict request,
while exactly one value retains the legacy route. `Plugin Sys::IO` introduces
an ordinary global `cout`, so its declared methods take precedence. Use
`cout.expectValues(format).write(&values)` for that object's multi-value output.
Importing IO does not turn an ordinary declared `write` method into a variadic
method. The detailed grammar, complete examples, signedness rules and edge cases
are in [FORMATTED-OUTPUT.md](FORMATTED-OUTPUT.md).

Input methods retain format state per stream and operate on bounded
whitespace-delimited tokens. ReadInt and
ReadDouble reject a malformed or out-of-range whole token rather than writing a
partial or overflowing value. ReadString cannot write past its managed allocation;
an oversized token is consumed and reports failure. Input `Expect` accepts the
supported string/integer/floating conversion selectors; it cannot authorize an
unbounded native format operation. This interface does not add native variadic
Scanf or arbitrary multi-destination input. Character case/classification helpers
use portable ASCII rules; Wide methods operate on code units rather than Unicode
normalization or locale collation.

### Extended precision

Ldouble uses the qualified little-endian x87 binary80 profile: a 64-bit
significand and 15-bit exponent in a 16-byte host representation. The six padding
bytes are always zero. The VM keeps the representation in an immutable managed
value tagged with its owning interpreter; callers cannot use it as a native
pointer. Canonical decoding rejects malformed pseudo encodings, signaling NaNs,
incorrect byte counts and nonzero padding. Unsupported host profiles fail
explicitly instead of substituting Double.

Decimal literals and `ParseLdouble` use C-locale `strtold` directly. Arithmetic,
comparisons and math functions use the native long-double operations, without an
intermediate Double conversion. Float32 conversion rounds directly from extended
precision, avoiding the double-rounding error near halfway values. Integer
conversions truncate and then check the exact signed or unsigned range. Division
by either signed zero raises the same class of diagnostic as other CMotive
numeric division; math-domain results retain IEEE NaN/Infinity behavior.

`Plugin Sys::Math` includes the marked `MathExtended` header. The original
`sinl`, `cosl`, `tanl`, `sqrtl` and `powl` functions are retained, alongside the
broader extended math functions and `MathExtended` class. `Print`/`Println`,
`OStream.WriteLdouble` and the fluent Ldouble `write` overload print enough digits
to round-trip the qualified representation. Generic STL storage and ordered keys
also preserve Ldouble precision, including distinctions beyond 2^53.

## Managed tasks and synchronization

Thread callbacks execute as cooperative tasks on the owning Parrot interpreter.
They share actual managed objects; no isolated interpreter receives a copied
substitute for the shared argument. This is concurrency with explicit scheduler
yielding, not an assertion of native CPU parallelism.

The callback signature is `Void*(Void*)`. A named free function or matching Fptr
can be passed as the opaque entry value. Start validates its signature and callable
identity. Join and Detach consume the handle's join right; invalid handles,
double join, join after detach and self join are rejected. Callback exceptions are
captured and rethrown by Join; errors in detached callbacks are reported while
normal main return drains outstanding tasks. An ordinary uncaught main exception
unwinds local owners, drains already-started tasks while retaining that original
exception, and cleans main-task storage and globals. New task creation is blocked
during committed teardown. If an ordinary local-destructor exception cancels a
Return and is caught inside main, the prior task-start state is restored. Explicit
process exit and terminal destructor failure propagate immediately; language
handlers do not continue tasks or invoke further user destructors after that
terminal control event.

The implementation uses `schedule_local` and scheduler `pass`. It deliberately
avoids the supplied Parrot `wait` path: the upstream code can attempt to migrate a
waiting continuation as though it were a Sub. The minimal upstream reproducer and
runtime evidence are retained separately; this is not hidden by the CMotive layer.

Public `Sys::Locks` objects are implemented in CMotive. They yield the scheduler
when blocked instead of taking a blocking native mutex on the interpreter's OS
thread. Mutex ownership is a task identity, recursive mutexes maintain depth,
reader/writer locks track reader ownership, and condition waits release and
reacquire their mutex. Signaling wakes one queued condition waiter; broadcast
wakes all current waiters. Semaphores count permits. Destruction while held or
waited on is rejected. SpinLock uses the same cooperative acquisition discipline;
it does not burn an OS CPU in a native spin loop.

`lockFor` and `waitFor` durations are milliseconds measured with the host monotonic
nanosecond clock. Zero means an immediate attempt. Timed condition waits reacquire
the supplied mutex before returning. Managed lock return codes are 0 for success,
1 for busy/timeout/resource-count exhaustion, 2 for incorrect ownership, and 3 for a
nonrecursive self-lock/read-to-write upgrade that would deadlock. Wrong handle
kinds and invalid resource lifetimes raise diagnostics rather than masquerading
as successful operations.

OS file/socket/stdin operations and the Sleep methods may block the owning OS
thread. The library does not promise an asynchronous I/O reactor. Cooperative
callbacks should yield or use nonblocking socket operations when that distinction
matters.

## Generic STL: retained behavior and actual complexity

The supplied `Sys/STL.HMOT` uses native type-erased wrappers. Its `runtime.c`
implements List and Dlist with vector storage, all map/hash-name families with an
array of entries, and all tree-name families with a sorted unique vector. These
names did not supply independent generic linked-list, hash-table or B-tree engines.
The interpreted migration retains the API families while using real typed managed
arrays; it does not invent new hash/B-tree performance claims.

| Family | Interpreted storage and complexity |
|---|---|
| `Vector<T>`, `List<T>`, `Dlist<T>` | Contiguous managed array; amortized O(1) append, O(1) indexed access, O(n) insertion/erase/resize-copy; heap sort O(n log n), stable merge sort O(n log n) with O(n) workspace |
| `Map<K,V>`, `Dict<K,V>`, `HashDict<K,V>` | Sorted arrays of keys and values; O(log n) lookup/bounds, O(n) insertion/erase, O(1) indexed entry access; HashDict is an API facade, not an open-addressing/hash-table implementation |
| `MultiDict<K,V>`, `MultiHashDict<K,V>` | Same representation, retaining duplicate keys and insertion order among equal keys; Erase removes one matching entry, as in the supplied source |
| `BinaryTree<T>`, `BinarySearchTree<T>`, `BTree<T>`, `BPlusTree<T>` | Sorted unique sequence; O(log n) lookup, O(n) insertion/erase; Height retains the source facade's idealized ceil(log2(size+1)) result rather than reporting a physical B-tree depth |

The separate original core `HashMapI64`, `HashSetI64` and `RedBlackTreeI64` remain
available for their concrete data-structure implementations. No generic facade is
used to replace them.

Numeric specializations retain their actual widths and signedness. Float and
Double values are not stored by reading an Int64 from their native address. String
keys are copied into independently owned managed arrays, so mutation of the caller's
buffer cannot change a map's key. Numeric keys use value ordering; NaN is rejected
as an unordered container value. Char* keys use byte-string lexicographic ordering.
Nontrivial by-value class storage/copying is subject to the compiler's explicit
class-value restrictions; it is not silently implemented by native byte copying.

Data and forward Begin/End use managed element references, including a valid
one-past end reference. Reallocation and destruction invalidate old references.
Reverse traversal uses RBegin, RNext and the Null REnd sentinel, avoiding a pointer
before the start of an allocation. Map cursors reference the corresponding value
slot; KeyAt/ValueAt expose ordered entries. EqualRange returns the lower endpoint;
UpperBound provides the other endpoint. These managed representations cannot be
interchanged with pointers from the compiled CMotive mode.

## Algorithms

Sys algorithms include three-way quicksort with bounded recursive partition choice,
heapsort, stable bottom-up mergesort, insertion/selection/bubble/shell/comb/gnome
sorts, signed 64-bit radix partitioning, and counting sort. Counting sort uses a
bounded counter array for a small value range and falls back to heapsort for a
range that would exceed the managed-allocation limit. This fallback handles the
full Int64 range without overflow or unbounded bucket allocation.

Binary, linear, jump, exponential and interpolation search are implemented as
separate algorithms. Interpolation search falls back to binary search when
binary64 cannot distinguish its endpoint values, preserving correctness near
Int64 extremes. All accesses still use the VM's managed bounds checks.

## Verification

- `tests/test_sys_stdlib.py` executes class APIs, actual host I/O, independent sort
  fixtures, extreme-value searches, managed concurrency, synchronization, string
  ownership and header-free Sys imports through real `.exz` commands.
- `tests/test_sys_stl.py` checks concrete generic specializations, copied-key
  ownership, all collection families, sorted/unique invariants, independent Python
  list/dictionary mutation oracles, invalid iterator lifetimes and archive imports.
- `tests/test_host_services.c` verifies the C boundary independently, including
  binary file I/O, loopback TCP/UDP, descriptor/type/bounds rejection, resource
  lifetime, numeric operations, parser behavior, monotonic timing and independent
  native long-double arithmetic/libm oracles.
- `tests/test_sys_compatibility.py` executes four unchanged historical conformance
  programs from the vendored frontend archive, then checks concrete handle return
  conventions, lifetimes, qualified aliases and header-free functional imports.
- `tests/test_sys_extended.py` verifies extended literals, arithmetic, callbacks,
  arrays, fields, IEEE comparisons, exact integer boundaries, direct Float32
  rounding, streams, generic collections and header-free Ldouble exports.
- `tests/test_formatted_output.py` covers implicit and direct typed calls,
  signedness, dynamic fields, strict argument counts, collection-pointer checks,
  failure atomicity and interleaved host/VM output order.
- `tests/test_format_library.py` covers ordinary overloads, stream state,
  collection capture/copy/borrow lifetimes, capacity boundaries, aliasing,
  header-free imports and typed function pointers.
- `tests/test_format_bridge.c` exercises the real PBC gateway with valid and
  malformed managed request shapes and recovery after rejected calls. The native
  host suite separately verifies format parsing, staging and OS write failures.
- `tools/test_host_services.sh` builds the native boundary tests. Set
  `CMOTIVE_HOST_SANITIZE=1` to enable AddressSanitizer and UBSan. LeakSanitizer may
  require a host permitting its thread-attachment/suspension mechanism; a blocked
  run with zero completed checks is not a passing leak receipt.

The release gate's receipts, binary identities and platform qualification remain
the authority for the exact build tested. This document does not claim unexecuted
Windows/macOS/ARM coverage. The Windows socket/synchronization host backends report
an explicit unavailable-service diagnostic in this profile; public cooperative
Locks are independent of those internal native lock services. Extended precision
is qualified for the exact x87 profile described above; different long-double
ABIs require their own representation adapter and executed qualification.
