# P2-100 portable development source

Complete development source. P2-99-R1 adds certified portable log1p using the
exact dyadic numerator of 1+x, maintaining exp, log10, ln, exp2, log2
and algebra. Three clean Linux x86_64 profiles passed: 26 default-full,
27 experimental-core and 28 experimental-full CTests, plus installed
compiler/interpreter log1p smoke in both experimental profiles.
P2-99 scoped evidence: 260,189 algebra checks, 14,263 independent log1p
vectors, 65,658 signed powers-of-two inputs and 262,632 O0/O2 API checks.
Simulated ABI and ASan/UBSan (without leak detection) passed.
Full-domain proof, remaining transcendentals, non-RNE, strict target-native,
leak/race, reproducibility and cross-platform full-provider parity remain
open. Windows is still core only. Not GA; earlier status docs are historical.
