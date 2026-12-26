# P2-98 portable development source

Complete development source. P2-97-R1 adds certified portable natural exponential
to the experimental binary80 path, preserving prior log10, ln, exp2, log2
and algebra. Three clean Linux x86_64 profiles passed: 26 default-full,
27 experimental-core and 28 experimental-full CTests, with installed
compiler/interpreter exponential smoke in both experimental profiles.
P2-97-R1 scoped evidence: 231,660 algebra checks, 11,638 independent exponential
vectors, 65,658 signed powers-of-two inputs and 262,632 O0/O2 API checks.
R1 corrects test-only isolation of sticky floating-point flags before an older log2 assertion; original failed run retained in proof.
Simulated ABI and ASan/UBSan (without leak detection) passed.
Full-domain proof, other transcendentals, non-RNE and strict native,
leak/race, reproducibility and cross-platform full-provider parity remain
open. Windows is still core only. Not GA; earlier status docs are historical.
