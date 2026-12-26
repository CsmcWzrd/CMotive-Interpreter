# P2-105 portable development source

Complete development source. P2-104 adds bounded certified RNE expm1
by subtracting one from unrounded interval endpoints, preserving signed
tiny values and negative saturation. Prior exp, log1p, log10 and provider
hardening remain integrated. Three clean Linux x86_64 profiles passed:
26 default-full, 27 experimental-core and 28 experimental-full CTests
plus both installed expm1 compiler/interpreter smokes. Scoped independent
evidence: 13,856 expm1 vectors, 287,904 algebra checks, 262,632 signed
power API checks and 1,080 incremental host checks. Full-domain, non-RNE,
strict native current-source and other native platforms remain open; Windows
is still core only. Not GA.
