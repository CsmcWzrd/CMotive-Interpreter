# Implemented interpreter language and explicit boundaries

This document describes the 0.8.0-dev interpreter compiler and module ABI 7.
Support means that the compiler emits executable Parrot bytecode for a construct;
it does not mean that every program accepted by the historical native frontend
is accepted. The original-source replay, compiler semantic tests and
standard-library tests provide separate evidence for that compatibility claim.
Current executed results and qualification decisions belong to
[VERIFICATION.md](../VERIFICATION.md) and its build-bound receipts. This language
description does not itself qualify the current build.

## Inputs and compilation

The command frontend validates the case-sensitive first and last marker lines,
`#####CMotive` and `#####CMotive-End`, before compiling source. Marked CMOT,
CMTV, HMOT and HMTV inputs use this interpreter pipeline. Source inclusion expands
marked headers. `--link` instead supplies the interface and actual bytecode of a
separately compiled interpreter library. Native objects and the native CMotive ABI
are not interpreter inputs.

The compiler is implemented in C and emits Parrot PIR. Embedded Parrot compiles
that PIR into real PBC. The interpreter does not invoke the old native C-generation
backend. The executable module is `.EXZCMOT`; library modules are `.LIBCMOT` within
XZ-compressed EXZ packages. The entry symbol is `cmotive_entry`. The command images
and archive validation rules are described in the EXZ format and integration
specifications.

## Supported grammar

| Area | Implemented behavior |
|---|---|
| Declarations | Functions, prototypes, classes, fields, globals, locals, `Global` declaration blocks, function-local Global hoisting, task-local storage and package declarations |
| Packages | `Package Name;`, historical declarations without a semicolon, scoped `Package Name { ... }`, qualified function definitions and calls; a scoped package restores the caller's package |
| Function syntax | CMotive parameters before `()`, and comma-separated `name : Type` parameters inside parentheses |
| Historical function decoration | `Static`, `Inline`, `Register`, `Tstore` and `ThreadStore` before an ordinary function or method preserve the supplied frontend's ordinary-function behavior; they do not add native storage/linkage, force inlining/register allocation, or create function-level task-local storage |
| Calls | Typed overloads, trailing default arguments, forward declarations, recursion, imported calls and typed managed callbacks |
| Integer types | I8/I16/I32/I64, U8/U16/U32/U64 and original aliases; `Int` and `Uint` are 64-bit |
| Characters | Char/Uchar, Char16 and Char32 with declared-width integer storage |
| Boolean | Boolean/Bool, True/False and short-circuit logical operators |
| Floating point | Binary64 Double, explicitly rounded IEEE binary32 Float, and true x87 binary80 Ldouble through the managed host boundary |
| Qualifiers | Const values, const pointees and const pointer levels, including prevention of unsafe multilevel qualifier conversions; historical Volatile source spelling preserves ordinary checked cell accesses |
| Operators | Numeric arithmetic, checked shifts, 64-bit rotates `<<<`/`>>>`, comparisons, logical and bitwise operators, assignment and compound assignment, increment/decrement, casts and conditional expressions |
| Class operators | Binary `Operation` methods for arithmetic, comparisons, bitwise operations and shifts; normal typed overload selection and access checks |
| Control flow | If/Elif/Else, While, Do/While, For, Switch/Case/Default, Break, Continue and Return |
| Enumerations | Named Enum types, explicit integral constant values, implicit successors and qualified enumerators |
| Classes | Construction, overloaded constructors, fields, methods, destructors, Public/Private/Protected access and managed class values; historical nested declarations enter the enclosing package's flat class table |
| Inheritance | Public single inheritance in both `Inherits Base Public` and `: Public Base` forms; base construction and destruction |
| Virtual methods | Overridable methods, inherited overrides, pure virtual declarations, abstract-construction checks and dynamic dispatch across linked archives |
| Dynamic records | Dynamic Struct declarations and Expand field additions, elaborated into one checked managed layout before execution |
| Dispatch tags | Hit declarations and Target dispatch with direct, sender-tagged and object receiver forms; typed argument/access checks and virtual dispatch |
| Task-local values | Tstore/ThreadStore globals and locals, initialized once per cooperative task with retry after failure and task-end destruction |
| Layout queries | Sizeof types or unevaluated expressions using the documented CMotive value-layout contract |
| Automatic data | Get@field, Set@field, Getall and Setall for public fields not marked Block; generated public-data classes |
| Arrays | Fixed extents 1–1,048,576, value initializer lists, Char/Uchar string initializers, checked indexing, and owned arrays of class values in local, field, global and task-local storage |
| Allocation | Managed `New T[count]` for primitive, reference and class-value arrays, scalar primitive allocation, class allocation and historical untyped `New()`; checked Delete ownership and lifetime |
| References | Addressable scalar cells, bounded array references and offsets, class references, Null, dereference and address-of, including `&This` |
| Callbacks | Typed Fptr declarations, overloaded function references resolved by signature, indirect invocation and checked legacy Void* callback handles |
| Templates | Explicit type-argument instantiation of class and function templates, multiple parameters, nested specializations and generic metadata imported from libraries |
| Exceptions | Throw values, Try, typed Catch with either historical or parenthesized syntax, Catchall, rethrow and class cleanup while unwinding |
| Cooperative tasks | Managed callback Start/Join/Detach/Current/Yield intrinsics used by the interpreted Thread library; scheduler-local tasks, not OS-parallel threads |
| Zero | Constructor- and initializer-bypassing zero initialization while retaining managed object metadata |
| Host services | A closed, typed intrinsic registry for interpreted Sys libraries; no arbitrary native symbol lookup |
| Formatted output | Bounded typed multi-value output through an implicit console chain or ordinary managed `FormatArguments` overloads; legacy one-value stream behavior retained |

`Dynamic` and `Type` are historical aliases for managed `Void*`. They work in
parameters, returns, templates, callback signatures, casts and imported metadata;
they do not expose native machine addresses. `Dynamic Struct` retains its separate
record-declaration meaning. Untyped `New()` allocates one owned, zeroed managed
byte, matching the original allocation extent; Delete uses the ordinary checked
ownership path.

The historical `$Class ReturnType Method ... { ... }` spelling defines a method
for a class declared in the same compilation unit. A package-qualified owner is
allowed. An earlier declaration retains its visibility, defaults and dispatch
properties. Unknown or imported owners, conflicting signatures/defaults, duplicate
bodies, definitions of pure methods and bodyless dollar declarations are rejected.
Nested class declarations have flat package identity: `Outer::Inner` lookup and
implicit access to an enclosing object's private state are not introduced.

An executable defines exactly one integer-returning `main`. It takes either no
parameters or a 32/64-bit integer argument count followed by `Char**` arguments,
for example `I32 main argc:I32 argv:Char** ()`. A library cannot define `main`.
The formal argument count includes `argv[0]`, the archive path supplied by the
launcher. Subsequent arguments preserve their UTF-8 bytes, including empty
strings and option-like text. Every string has a NUL terminator and `argv[argc]`
is Null. Storage is mutable through managed aliases and bounds checked; it is not
an allocation that the program may Delete. Falling through a non-Void function raises a runtime
error instead of manufacturing a return value.

### Numeric rules

Integer stores enforce declared widths. Narrow arithmetic promotes operands;
normal shifts check the promoted left operand's width. Rotates use the original
frontend's unsigned 64-bit semantics and normalize the count modulo 64. Integer
zero division, signed minimum divided by minus one and invalid pointer/array
access raise errors. Unsigned 64-bit division, remainder, comparison and decimal
printing preserve values above the signed register maximum.
Managed indexing and pointer offsets reject unsigned values above I64's maximum
before offset arithmetic. A high-bit U64 value cannot become a negative signed
index; a genuinely signed negative offset is valid only within the same live
allocation.

Integer literals accept case-sensitive C spellings of `U`/`u`, `L`/`l`, and
`LL`/`ll`, including unsigned-long combinations in either order. A bare unsigned
suffix selects U32 when the value fits, otherwise U64. L and LL both select a
64-bit integer in this profile; unsigned combinations select U64. Decimal signed
L/LL overflow, values beyond U64, repeated/malformed suffixes and invalid digits
produce diagnostics. Hexadecimal/octal signed-long literals may select U64 when
their high bit is set. Unsuffixed literals retain the documented I32/I64/U64
value-based selection. Suffixes also work in enum constants, extents and cases.

Floating-to-integer conversion truncates toward zero and then checks the target
range. NaN, infinity and an unrepresentable result raise errors. Boolean
conversion compares the original numeric value with zero. Float stores,
parameters, returns and arithmetic round to binary32 with ties to even; signed
zero, subnormal values, overflow to infinity and NaN propagation are supported.
Integer-to-Float conversion rounds directly from integer bits, avoiding a second
rounding through Double. Double literals are parsed as binary64 and emitted using
an exact mantissa and binary scale so Parrot's decimal parser cannot alter their
value. F/f literals parse directly from their decimal or hexadecimal source to
binary32, including ties, subnormals and underflow to signed zero; they do not
round through Double first. Floating literals that overflow are rejected.
Nonzero unsuffixed Double/Ldouble literals that underflow all the way to zero
are rejected. Arithmetic may produce infinity or NaN.

Volatile is accepted before/after the base type and at pointer levels for source
compatibility with the original self-hosted frontend, which discarded it. Managed
reads and writes still operate through checked cells. This spelling does not
promise native memory ordering, atomic access, device-memory behavior or parallel
thread synchronization; Const restrictions continue to apply independently.

Enum types retain their identity for overload resolution. Arithmetic promotes
an enum to an integer. Case labels and declared extents use the bounded integral
constant-expression evaluator. Switch evaluates its selector once, supports
fallthrough, and rejects duplicate normalized case values. Declarations directly
under a Case require a braced scope, so a branch cannot skip their initialization.

### Overloads, default arguments and callbacks

Function identity uses canonical parameter types, not just arity. Numeric aliases
represent the same type. Overloads are selected by per-argument conversion ranks;
when no candidate is at least as good in every argument and better in one,
compilation fails as ambiguous. Constructors and inherited methods use the same
selection. A return type alone does not distinguish an overload. Integral promotion and
Float-to-Double promotion precede ordinary conversions. Same-signedness integer
widening precedes signedness changes or integer-to-floating conversion; floating
widening precedes narrowing. These ranks resolve a typed output overload for an
I32 value while preserving genuine cross-argument ambiguity. Declared class,
Enum and callback identities retain their declaring package even when the caller
has another type with the same short name.

Default arguments are trailing parameters and are evaluated in the declaring
function's package context, after supplied argument expressions. Imported
interfaces preserve their token expressions. A Fptr has a complete argument and
return signature. Function references use that signature to choose an overload;
a null callback fails on invocation. Legacy Void* callback handles remain managed
Sub objects, and converting such a handle to Fptr checks its signature at runtime.
They are not numeric machine addresses. Bound instance-method callbacks are not
implemented.

### Objects, copying and lifetime

Class objects are managed records with addressable field cells. Primitive arrays
use a shared bounded backing allocation and an offset. Pointer conversions cannot
manufacture numeric addresses, reinterpret primitive element widths or discard
Const. Public derived-to-base pointer conversion is allowed. Aliases of a deleted
compiler-owned allocation fail on subsequent access, and Delete rejects interior
pointers or storage not returned by the matching managed allocator. Host-owned
strings use their host-service release operation and are not compiler-owned New
allocations.

For copyable classes, value initialization and by-value arguments copy values.
Scalar fields and fixed arrays receive independent storage; embedded class values
are copied recursively. Pointer fields retain their referenced object/allocation. Assignment
copies into the existing destination object, so an existing reference to that
object remains valid. An explicit base value receives the base portion of a
derived value. Default copying does not invent a deep-copy policy for resources
held behind pointer fields. Resource-owning library classes use `NonCopyable`.
A type with immutable fields cannot be assigned through the generated mutable
assignment operation.

ABI 7's `NonCopyable` class modifier rejects copying an existing owner,
assignment, passing an existing owner by value and returning it by copy. The
restriction propagates through base classes, value fields and class-value arrays.
Fresh exact-class construction and fresh factory-result ownership transfer remain
available. Borrow an existing owner through a typed pointer; see
[NONCOPYABLE.md](NONCOPYABLE.md) for the full contract and exported-interface rules.

Normal scope exit, Return, Break and Continue destroy initialized automatic class
values in reverse order. Exceptions destroy values whose scopes are exited.
A constructor that fails does not run that incomplete object's own destructor;
completed fields and a completed base are destroyed. Failure in a base constructor
cleans the base's completed fields without calling the incomplete base destructor.
The original exception is preserved through a successful cleanup and rethrow.
A destructor that throws during exception unwinding terminates with status 70 and
an explicit diagnostic. Virtual dispatch uses the class whose constructor or
destructor phase is currently active.

Class-valued temporaries have a separate full-expression ownership stack. A
successful initialization, function return or by-value call transfers ownership
only after the necessary conversions and checks succeed. If a later argument
expression or conversion throws, already-created argument temporaries are
released. Discarded return values and temporary method receivers are released at
the expression boundary; condition and loop-increment temporaries are cleaned
before their branch or next iteration.

A throwing destructor still releases its unprocessed fields and base, and the
remaining automatic objects are unwound once. Recursive destruction of the same
object is diagnosed. Explicitly deleted managed subobjects are not destroyed a
second time during parent cleanup. Ordinary global class values are destroyed in
reverse completed initialization order after main's local and task-local values.
A failed global initialization also releases earlier completed globals. Starting
a new task during lifetime teardown is rejected.

An ordinary exception escaping main closes new task creation, unwinds its local
and temporary owners, drains already-started tasks while preserving that original
exception, and destroys main-task storage and globals. Teardown phases prevent
repeat or recursive cleanup. An ordinary task error during this drain does not
replace the escaping main error. Normal Return drains tasks before local cleanup;
if a local destructor throws and main catches that error, the canceled return
restores the previous task-start state. A later successful return performs final
teardown. Explicit process exit and terminal destructor failure propagate directly:
they bypass language Catch/Catchall and do not run additional user destructors.

Getall produces a managed public-data value. Fixed arrays in that value have
independent storage, while pointer members preserve pointer semantics. Block and
access restrictions are checked for generated accessors and survive library
interface serialization.

### Class-value arrays

Fixed class-value arrays construct elements in ascending index order and destroy
completed elements in reverse order. An element becomes part of the initialized
prefix only after its construction succeeds. If a later constructor throws,
cleanup destroys that completed prefix and the incomplete element's completed
members without calling the incomplete element's own destructor. Local, embedded,
global and task-local arrays share this ownership rule. Zero bypasses user
constructors and field initializers while preserving the metadata needed for
checked access and eventual destruction.

For copyable element classes, copy initialization, by-value arguments and returns,
and Getall snapshots clone each element into independent storage. Assignment and
Setall write into the existing destination elements, so references to an element,
its fields and its embedded buffers continue to refer to the assigned destination. Pointer members
still preserve pointer semantics. A failing assignment provides a basic exception
guarantee: completed updates remain valid, but assignment is not transactional.
Const validation and recursive class-layout checks include class-array elements.
NonCopyable restrictions also include these elements; an operation requiring a
copy of an existing owner is rejected.

An array decays to a bounded `T*`; indexing, signed offsets, dereference, element
address-of, base-class views and virtual calls use the same live element identity.
`New T[n]` default-constructs an owned array for an extent from 1 through 1,048,576.
Delete accepts the allocation's base reference, including its supported first
element aliases, and destroys elements once in reverse order. It rejects interior
references, fixed-array storage and unowned element values. References retained
after deletion fail checked element, field and embedded-buffer access.

Whole-array address-of `&array` and multidimensional or pointer-to-array grammar
are not implemented; use array decay or `&array[0]`. An array is not a by-value
Throw/Catch payload. Dynamic class arrays use default construction, not per-element
constructor argument lists. These restrictions are diagnosed rather than lowered
to an incompatible representation. The focused class-array suite and independent
Python state model exercise in-unit and separately compiled class helpers.

### Templates and ABI 7 metadata

A template declaration retains its type-parameter names, package and generic token
body. Each explicit specialization receives a canonical type key and a stable
specialized symbol, then goes through ordinary declaration/type checking and PBC
compilation. Specializations may inherit another specialized class and use other
specializations as fields. The current bound is 256 specializations per compilation;
normal token, allocation and nesting limits also apply. Implicit template argument
deduction is not implemented.

ABI 7 interfaces include typed overload identity, canonical Const/Enum/Fptr type
information, virtual declarations, Block fields, default argument expressions,
Operation and Hit declarations, Dynamic record identity, task-local global
storage, class-value array layout/lifetime helpers, generic template bodies and
explicit/effective NonCopyable class flags.
An imported generic body is instantiated by the consuming compiler; executed
concrete code remains PBC. If an archive already exports the same concrete
specialization, the consumer reuses
that declaration and bytecode instead of generating a duplicate class. A
library containing only uninstantiated templates has a harmless bytecode anchor and
its generic interface. ABI 6 introduced the typed formatting tags and generated
collection lifetime helpers retained by the current compiler, bridge and Sys API.
ABI 6 and earlier interfaces, and native interfaces, are not interchangeable with
these modules. The runtime rejects older module ABIs. Rebuild the tool images,
libraries and consumer archives together for ABI 7; the EXZ container format
remains version 2.

### Dynamic records, storage and dispatch

`Dynamic Struct Name { Type field; ... };` declares a managed record. `Name Expand
{ Type additional; ... };` extends that record's compilation-unit layout. All
instances use the completed layout, including an instance declared textually
before an Expand directive. Duplicate fields and extension of a non-Dynamic type
are errors. A separately compiled record cannot be expanded by a consumer because
its allocator bytecode already has a fixed layout.

Function-local `Global name:Type = expression;` and `name:Global Type` declare one
module-global object, initialized once with other globals. Their initializer runs
in the package context and cannot capture automatic local variables. Global names
remain unique within a package. Tstore/ThreadStore instead denotes lazy storage
keyed by actual managed Task identity. A task-local local persists across calls
within that task, and another task receives its own initializer and cell.
Recursive initialization is rejected, a failed initializer may be retried, and
completed class values are destroyed in reverse order at task completion.

Hit associates an ordinary function or method with a case-sensitive sender tag
and integer dispatch ID. Target resolves the matching direct or receiver-bound
handler, checks argument compatibility and visibility, and honors virtual dispatch.
A missing or multiply applicable handler is an error; a malformed Target never
turns into an ignored statement. Hit metadata survives separate compilation.

Sizeof does not evaluate its operand or create a link dependency for an otherwise
unused function call. Its value-layout profile has 1/2/4/8-byte declared integers,
4-byte Float, 8-byte Double, 16-byte Ldouble and 8-byte managed references/Fptrs.
Arrays multiply element size by their fixed extent. Records align fields to their
value-type alignment and include their base layout; an empty record has size one.
These are language value-layout sizes, not the memory consumption of Parrot PMCs
and not permission to reinterpret a managed object as a native C struct.

### Extended precision

Ldouble is an immutable managed extended number with a canonical 16-byte payload,
not a Double alias. The qualified profile uses little-endian x87 binary80 with a
64-bit significand. Parsing, arithmetic, comparisons, checked integer conversion,
formatting and extended math use the closed host-operation registry. The gateway
checks the value's owner and representation. Padding bytes are normalized.
Unsupported host long-double formats fail explicitly.

A decimal suffix `L`, for example `1.0000000000000000001L`, requests direct
extended-precision parsing. An unsuffixed decimal remains a Double value and
converting that value to Ldouble preserves its already-rounded value. Conversion
from U64 preserves all bits. Conversion to Float rounds directly to binary32,
avoiding an intervening binary64 rounding. NaN comparisons, Boolean conversion,
signed zero and infinities follow the extended host arithmetic contract. Division
by either signed zero is rejected consistently with the other numeric types.

### Tasks, exceptions and host calls

Cooperative tasks use the Parrot local scheduler. Join waits with scheduler yields,
checks task ownership/state, rejects self/double joins and propagates a callback
exception. Detach and Join are mutually exclusive. Normal main return drains
outstanding callbacks before destroying main's automatic objects; an unobserved
detached failure is reported. This supplies cooperative concurrency and does not
promise execution on multiple OS threads. The implementation avoids Parrot's
unsafe task-wait migration path in the supplied historical VM.

Host calls are limited to the explicit descriptor registry. The compiler validates
arity, scalar/handle/string/buffer/reference kinds and Const write restrictions.
The formatting descriptors additionally permit a bounded typed tail or an exact
managed collection reference. The gateway receives managed arguments and declared
type tags, checks bounds and output widths, and validates writebacks before
committing them. Arbitrary native functions, raw function addresses and native
object linkage are not available. The Sys library's own documentation and tests
describe its service-level contracts.

### Typed formatted output and console name resolution

The historical unqualified `cout.expect(format).write(a, b, ...)` and corresponding
cin chains are available without a Plugin declaration. Explicit local, field,
global or function declarations with those names take precedence. An implicit
output chain evaluates its format and values once in source order and retains
the format pointer. Zero or multiple values use the strict typed formatter
introduced in ABI 6.
Exactly one value retains the legacy one-conversion path: default output for an
empty format, literal prefix/suffix, escaped percent, fixed width/precision and
a format shorter than 240 bytes. A literal-only legacy format may ignore that
value. The new formatter instead requires exact argument consumption, including
zero values for an empty format.

The new typed tail accepts signed and unsigned integers, Float/Double, Ldouble
and bounded Char strings. Float is promoted after binary32 rounding; U64 and
Ldouble preserve their complete managed values. Sequential conversions and
signed dynamic `*` width/precision operands are supported. Width/precision slots
count toward the 32-value total. Formats may contain at most 4096 bytes excluding
NUL, and rendered payloads at most 1,048,575 bytes before a destination terminator.
Integer length modifiers normalize to managed width and floating values retain
their actual precision. They do not authorize native narrowing or untyped native
argument access. Non-string pointers, class values, callbacks and opaque handles
are not scalar formatting arguments.

`Plugin Sys::IO` introduces an ordinary global `cout : OStream`, which therefore
uses the declared class overloads. For multiple values, build a `FormatArguments`
collection and use `cout.expectValues(format).write(&values)` or
`cout.WriteFormat(format, &values)`. Ordinary Formatter, package IO and Stdio
overloads use the same collection contract. These are real library declarations,
available through imported interface metadata and ordinary overload selection;
there is no general variadic method/function feature or name-based substitution
for user-defined `Printf`, `Sprintf` or `write` functions.

The collection boundary requires `Sys::IO::FormatArguments*`, with Const allowed.
The generated helper checks collection and record liveness and every captured
string's owner before native marshaling; the bridge also validates the count,
shape and kind tags. A checked pointer to a class-array element is supported;
a whole array or unrelated/derived class is not implicitly substituted. Values
are captured numerically by value, while strings are borrowed and read at render
time. Copies own independent slot records and continue to borrow their strings.

Full format/type/count/capacity validation and result staging precede formatted
output or destination mutation. Argument-expression side effects remain ordinary
language effects, and an OS write/flush failure can still follow a partial
external transfer. `%n`, native `%p`, positional conversions, native wide-string
formats and arbitrary native varargs remain excluded. Input retains its existing
bounded token/reference semantics; this extension does not add native variadic
Scanf or arbitrary multi-destination parsing. See
[FORMATTED-OUTPUT.md](FORMATTED-OUTPUT.md) for exact conversions, limits and
examples, and [SYS-STDLIB.md](SYS-STDLIB.md) for ownership and stream APIs.

## Explicit remaining boundaries

The compiler does not silently ignore these constructs:

- Blend/Union and native-layout reinterpretation.
- Arrays of Void, multidimensional/pointer-to-array grammar, whole-array
  address-of and array Throw/Catch payloads. Class-value and nullable
  class-reference arrays follow their distinct documented ownership rules.
- Multiple inheritance and non-public inheritance.
- Implicit template argument deduction and native ABI template interoperation.
- General unary/index/call/assignment Operation overloads, bound method callbacks,
  and automatic deep-copy policies for native/resource handles.
- Lexically nested Outer::Inner type identities and out-of-class redefinition of
  imported classes. Historical nested declarations are flat package types;
  dollar-prefixed method bodies require a locally declared owner.
- NativeInclude, native Extern calls, inline assembly and native object linkage.
- Arbitrary native or untyped variadic calls, native pointer/positional output
  formats and native variadic input. Bounded typed output is the separate
  supported contract described above.

The supplied 36-class CMotiveAndObjective core, broader interpreted Sys services and
managed generic Sys STL are distinct qualification suites. Passing one suite does
not establish every API or every original frontend feature. Source diagnostics,
original positive/negative replay and actual execution are all release evidence.
The original implementation audit in `ORIGINAL-LANGUAGE-BOUNDARIES.md` separates
unimplemented historical grammar from actual source and execution-profile
differences. Complete supplied-test replay is not exhaustive language parity.
The output extension introduced in ABI 6 does not remove the
`ORIGINAL_LANGUAGE_PARITY` release blocker: bounded managed output/input and
cooperative task scheduling still differ from the historical native profile.

## Platform and security boundaries

The execution profile under qualification is the tested Linux x86-64 Parrot build.
EXZ packaging alone does not make PBC portable across arbitrary Parrot versions or
processor word sizes. Managed checks are not a hostile-bytecode sandbox or a
security audit of the complete historical Parrot runtime. Package checksums verify
consistency and corruption; they do not authenticate a publisher.
