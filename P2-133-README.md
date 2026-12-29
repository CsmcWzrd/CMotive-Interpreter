# P2-133 portable error-function development candidate

Cumulative P2-129 source plus portable binary80 error function, with outward
Gaussian series bounds and independently verified 2/sqrt(pi) constant.
Positive/negative sums retain separate bounds, final RNE rounds once, finite
inexactness is certified by separation, and unresolved cases fail closed.
Signed zeros, quiet NaNs, infinities, saturation and subnormal range flags
are covered. P2-134 independently sweeps all signed power-of-two exponents.

Full-provider default (29) and experimental (31) Linux x86_64 CTests and
relocated private provider/runtime audits executed using the exact retained
P125 SDK. No strict or cross-platform claim. Native/ABI simulation and scoped
sanitizer results are in STATUS and separately sealed evidence. Strict native
P2-132 is a qualification of P2-129, not this changed source. Remaining
portable operations: erfc, tgamma, lgamma; non-RNE, complete domain proof,
native Windows/ARM/macOS/Unix, provider parity, leaks/races and distribution
gates remain open. Existing Windows solution and CMake wrappers preserved.
