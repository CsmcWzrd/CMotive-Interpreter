# P2-129 development source candidate

Cumulative exact P2-127 plus portable binary80 `pow` with exact odd-integer
and power-of-two factorization, exact rational dyadic roots, and a direct
up-to-128-bit odd-power path (including exact halfway cases). Other
supported finite arguments use certified outward binary-log intervals,
multiply by the exact exponent without a rounded intermediate, and
evaluate the residual exponential before final RNE. Unresolved enclosures
fail closed. IEEE-style canonical quiet NaNs, negative-base integer parity,
signed zero, infinity, domain and range status are explicit.

The independent oracle uses rational atanh interval evaluation for the
logarithm, exact integer roots and arbitrary-size rational dyadic powers,
and a separate outward exponential series. This remains a bounded opt-in
experimental portable RNE candidate, not full all-input/rounding-mode or
other-native-target parity. The default native binary80 implementation is
unchanged. Four declared portable transcendental functions remain:
erf, erfc, tgamma, lgamma.

P2-127 and P2-128 source/proof records are historical; P2-129 must receive
new strict qualification. P2-125 strict P2-124 proof does not transfer.
Full provider and platform matrix, strict LSan/TSan, races, reproducibility,
distribution signing and production deployment gates remain open.
