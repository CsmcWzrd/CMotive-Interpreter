# P2-154 — runnable numbered corpus and priority binary candidates

All 158 examples are now specified as runnable. P2-154 adds five explicitly
portable implementations with nontrivial assertions. The original unsupported
syntax inputs are preserved and checked separately for their exact rejection.
This is an adaptation of examples, not implementation of unsupported native
FFI, free-function Overridable, multiple inheritance, bit member syntax or
Blend syntax. See examples/numbered/README.md.

The native build gates, binary archive smoke tests, and full-provider qualification
are separate. A Linux x64 core candidate does not qualify other architectures or
full provider/extended-precision parity. Native Windows ARM64/x64, Linux ARM64,
other required targets and final GA gates remain to be completed.
