# P2-153 — Numbered example integration

This full-source development checkpoint includes the P2-152 provider recipe
changes and the complete 001–158 numbered corpus from CMotive-CFrontEnd
commit aa51d7e4d23a87716d6d3eb9c060412da6c0e354.

- All 158 original sources are retained byte-for-byte in the upstream ZIP.
- All 158 interpreter-format sources and the four test headers are in
  examples/numbered. The expectation manifest binds exact content and provenance.
- The fresh Linux x64 Release core runtime compiled, verified and executed
  153 examples, and produced the specified compiler diagnostic without an EXZ
  for the five explicitly unsupported cases. No unexpected outcome occurred.
- Only seven examples required source adaptations beyond the mandatory markers.
- The native CMake test and Unix example script now exercise the entire corpus.
  Release source/runtime packaging includes the numbered sources and the clean
  build gate distinguishes them from canonical precompiled demo artifacts.

This is a development source checkpoint, not a production release. No new
native Windows/ARM64, Linux ARM64, other host, full provider or binary80 parity
qualification is asserted. Prior historical receipts apply only to their
recorded source, test and binary identities. See examples/numbered/README.md.
