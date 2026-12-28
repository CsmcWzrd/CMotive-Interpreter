# P2-127 development source candidate

Exact P2-124 source plus P2-126/P2-127 portable binary80 sine, cosine and
tangent. The integer range reducer uses a certified 18,432-bit reciprocal
of pi/2 and refuses uncertain quadrants. The alternating series enclose the
unrounded values; tangent encloses the ratio before binary80 RNE. The
independent integer oracle instead divides by an independently enclosed
pi/2 and evaluates monotone endpoint series. The results include max finite,
minimum subnormal, signed zero, quiet NaN, infinity, near quadrant and pole
neighbors, and deterministic random exponents. Results are not based on
the host's long-double implementation.

Only the opt-in experimental portable Ldouble path is enabled by this
change. Sixteen-bit/foreign-architecture or emulated execution is not native
qualification. P2-127 is a development candidate, not GA. The full target
matrix, provider parity, remaining pow/erf/erfc/tgamma/lgamma operations,
bounded-refinement coverage over the entire domain and alternate rounding
modes, strict sanitizers, races, reproducibility, and distribution signing
remain open. Earlier P2-124 and P2-118 reports describe those exact historical
source/test identities only; no native credit transfers to P2-127.
