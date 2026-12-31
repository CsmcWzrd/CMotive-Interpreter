# P2-156 — interpreted Extern compatibility

P2-156 restores upstream example 030 without source rewriting beyond the required
interpreter markers. Ordinary unqualified package-scope functions with a body
may use the Extern decorator. It uses the existing typed bytecode signature,
package/interface and EXZ linker machinery; no native ABI function names or
unresolved native declarations are accepted. Main, class methods and imported
interfaces cannot use this decorator. This maintains the separation between
interpreted and native-compiled CMotive.

Numbered corpus: 158 runnable cases; four separate negative probes retain
the exact originals for the unresolved syntax cases (079, 089, 096, 104).
The runnable alternatives still verify meaningful interpreted behavior and are
not claimed to implement the original syntax. The tests for Extern cover local
calls, overload resolution, independently compiled EXZ library linkage,
duplicate definitions, invalid contexts and declaration-only foreign linkage.
Release status is a development candidate; native and provider qualification
are independently tracked per target.
