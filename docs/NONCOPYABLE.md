# NonCopyable class ownership

CMotive interpreter module ABI 7 adds an explicit, case-sensitive class
modifier for values whose underlying resource must have one owner:

```text
Class Owner NonCopyable {
    Private { handle : Void* = Null; }
};

Class Derived NonCopyable Inherits Base {
};
```

The modifier follows the class name and precedes optional `Inherits` syntax.
It is part of the class's exported type contract. It applies to the type at all
times, including before a socket or database is opened and after it is closed.
The compiler does not inspect a handle's runtime state to permit a copy.

## Propagation and ordinary values

A class is effectively NonCopyable if it is explicitly marked, inherits an
effective NonCopyable base, or contains an effective NonCopyable class by value.
This includes fixed arrays of such values, nested containing classes, private
fields, and fields with `Block` access restrictions. Template instantiation
applies the rule to the actual substituted field types. A `Dynamic Struct`
containing an owning class value acquires the same restriction.

Pointer fields do not propagate the property. A pointer to an owner is a
reference to the existing object; copying that pointer does not create a second
owner object. A class that owns a resource *through* a pointer must declare
`NonCopyable` explicitly. A class containing only borrowed pointers can retain
ordinary value-copy behavior. The modifier does not add automatic lifetime
checking for borrowed references.

The presence of a destructor alone does not imply NonCopyable. Existing
unmarked value classes retain their ordinary copy rules. A `Const` field still
has its existing assignment restriction and does not, by itself, forbid copy
initialization of its containing class.

## Permitted construction and use

Default construction, explicit `New`, direct construction of value members and
fixed arrays, pointer access, and normal destruction remain available. A fresh
result of the exact destination class can transfer its single ownership into a
new value or a value parameter without cloning an existing owner. For example:

```text
Class Owner NonCopyable {
    Public { value : I32 = 7; }
};

Owner Create () { Return New Owner(); }
I32 Inspect owner : Owner* () { Return owner.value; }
I32 Consume owner : Owner () { Return owner.value; }

I32 main () {
    first : Owner;
    second : Owner = Create();
    result : I32 = Consume(Create());
    Return Inspect(&first) == 7 && second.value == 7 && result == 7 ? 0 : 1;
}
```

This rule covers fresh construction; it does not introduce a general move
assignment operation or permission to move an existing local owner. `New`
expressions retain their pointer type and the existing overload-resolution
rules. A fresh value factory does not make every pointer expression acceptable
to a by-value parameter.

Use pointer parameters to operate on existing owners. Container-specific
operations such as `Vector.Swap` and `Map.Swap` explicitly exchange owned storage
between objects without copying either owning wrapper; these remain available.

## Rejected copies

The compiler rejects copy initialization from an existing owner, assignment to
an owner, and self-assignment. It also rejects passing an existing owner by value
or returning an existing owner by copy. This applies to enclosing values and
fixed arrays through the propagation rule. Copying an array element, copying an
array, or filling an owner array with an existing owner is rejected.

Generated property accessors and public-data snapshots cannot bypass the rule:
an accessor or snapshot that would copy an owned value is rejected. Explicit
casts do not remove the restriction, including an opaque `Void*` round trip
back to a class value. Casting back to a typed pointer retains pointer/reference
semantics and is not a class copy.

These errors occur during bytecode compilation. Compilation does not produce an
EXZ archive on failure, and it preserves an existing output file. This matters
for the former `HTTPClient second = first` failure: two class objects previously
shared one native resource, and later close/destructor handling could halt the
VM. That source is now rejected before execution.

## Library interfaces and runtime helpers

Exported text interfaces preserve explicit and effective NonCopyable class
flags. A consumer linking a library without its source header receives the
same restriction. Dynamic-structure field metadata retains the information
needed to reconstruct propagation. Module ABI 7 requires older interpreter
modules and libraries to be recompiled together.

Generated `__clone` and `__assign` helper symbols for effective NonCopyable types
remain defined for interface consistency, but immediately halt if invoked.
They do not allocate or copy a second object. These defensive helpers supplement
normal compiler checks; this feature does not change the VM's documented trust
model for supplied bytecode or provide a sandbox for hostile programs.

## Verification and compatibility scope

`tests/test_noncopyable.py` has 16 focused groups covering direct, inherited,
composed, array, template, accessor, function, cast and header-free import paths.
It checks real HTTP and STL owners, preserves output sentinels on rejected
compilation, exercises fresh-owner destructor counts and explicit container
swaps, and checks ordinary and Const-field value-copy regressions.

The initial owner-copy failure is retained in
`evidence/iteration-08-owner-copy/result.json`; the corrected suite and exact
source/binary identities are recorded in that directory's
`noncopyable-suite/` subdirectory. The aggregate qualification report establishes
the broader release result. The new restriction intentionally rejects unsafe
owner-value copies that older builds accepted; it is not a claim of complete
compatibility with every historical CMotive language feature.
