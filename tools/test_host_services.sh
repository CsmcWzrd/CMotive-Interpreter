#!/bin/sh
# Native boundary qualification; no Parrot/native CMotive frontend is used.
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/host-services
if [ "${CMOTIVE_HOST_SANITIZE:-0}" = 1 ]; then
    ${CC:-cc} -std=c11 -O1 -g -Wall -Wextra -Werror -pedantic \
        -fsanitize=address,undefined -fno-omit-frame-pointer -Isrc \
        tests/test_host_services.c src/host_services.c src/host_extended.c src/extended80.c src/extended80_parse.c src/extended80_decimal.c src/extended80_hex.c src/host_web.c src/host_transfer.c src/host_ssh.c src/host_snmp.c src/host_tls.c src/host_quic.c src/host_backend.c src/host_database.c src/host_xml.c src/host_regex.c src/host_unicode.c \
        -o build/host-services/test-host-services -lm -pthread
else
    ${CC:-cc} -std=c11 -O2 -g -Wall -Wextra -Werror -pedantic -Isrc \
        tests/test_host_services.c src/host_services.c src/host_extended.c src/extended80.c src/extended80_parse.c src/extended80_decimal.c src/extended80_hex.c src/host_web.c src/host_transfer.c src/host_ssh.c src/host_snmp.c src/host_tls.c src/host_quic.c src/host_backend.c src/host_database.c src/host_xml.c src/host_regex.c src/host_unicode.c \
        -o build/host-services/test-host-services -lm -pthread
fi
build/host-services/test-host-services
