# P2-135 portable complementary error function

Cumulative exact P2-133 plus bounded certified binary80 erfc: central
unrounded Gaussian intervals and relative positive-tail bounds from
integration by parts, exact dyadic squares and residual exponential.
No host double fallback or rounded erf subtraction. Explicit statuses
and subnormal rounding. Fail closed on unresolved cases. P2-136 probes
every signed power-of-two exponent plus 2050 adjacent input values around
the independently located normal/subnormal and subnormal/zero boundaries.

Executed exact-source default (30) and experimental (32) full-provider
Linux x86_64 CTests, relocated provider audits and interpreted smoke, erf
regression and detector/ABI simulations as documented in STATUS.
Not GA or strict native qualification; P2-132 refers to exact P2-129 only.
Native Windows/ARM/macOS/Unix, full provider and whole-domain/non-RNE
parity, tgamma and lgamma, leak/race/reproducibility/signing remain open.
