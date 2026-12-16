# License review for this distribution

Each component retains its applicable license. Parrot is not relicensed under
Boost.

The supplied Parrot source uses Artistic License 2.0. Its sections 4 and 7
provide the relevant modified-source and aggregation permissions. This
package includes the original archive, all eight complete dated patches,
their pinned manifest, build instructions and original notices. The modified Parrot files
remain Artistic-2.0, and recipients may redistribute their source under that
license as described by section 4(c)(i). The modification is identified in
PARROT-MODIFICATIONS.md.

New interpreter code uses Boost Software License 1.0, with the required notice.
The original core Boost notices and frontend MIT notice are retained. Host
liblzma is dynamically linked and is not redistributed here. This is a
multi-license distribution, not a claim that Artistic and Boost are
interchangeable.

Primary references checked on 2026-12-07:

- [Artistic License 2.0, Perl and Raku Foundation](https://perlfoundation.org/artistic-license-20.html)
- [Boost Software License 1.0, official Boost repository](https://github.com/boostorg/boost/blob/master/LICENSE_1_0.txt)

THIRD-PARTY-NOTICES.md and evidence/input-archive-audit.json record the exact
input sources and distribution choices. The governing license texts accompany
both distributions.

## Network and database dependency addition, 2026-12-13

The source-built extension SDK now adds OpenSSL 3.5.10, curl 8.24.0,
nghttp2 1.71.0, nghttp3 1.18.0, ngtcp2 1.26.0, libssh 0.12.2,
Net-SNMP 5.9.5.2, zlib 1.4, and SQLite 3.55.0. Their exact archives,
hashes, individual notices and source-build recipes are retained under
`3rd_party/`; the original Parrot, frontend and core terms above are preserved.

The expanded [third-party inventory](../THIRD-PARTY-NOTICES.md) identifies each
upstream notice, the included sources, offline rebuilding, and the shared-library
replacement mechanism for LGPL libssh. It also identifies the separately
licensed CMake and patchelf build tools, including patchelf's corresponding
source. The full distribution remains subject to these separate component
terms. This source-and-notice review records the distribution choices and
upstream texts; it does not grant a new license or certify a legal outcome.
