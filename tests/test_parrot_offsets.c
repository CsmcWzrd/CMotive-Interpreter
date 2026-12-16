/* Regression for Parrot's two-word file-offset assembly. BSL-1.0. */
#include "parrot/parrot.h"
#include "parrot/io.h"
#include <stdint.h>
#include <stdio.h>

int main(void) {
    static const uint32_t words[] = {0, 1, 2, 0x7fffffffu, 0x80000000u, 0xfffffffeu, 0xffffffffu};
    unsigned i, j, checks = 0;
    if (sizeof(PIOOFF_T) != 8 || sizeof(INTVAL) != 8) {
        fputs("This runtime profile requires 64-bit offsets and integers\n", stderr);
        return 1;
    }
    for (i = 0; i < sizeof(words)/sizeof(words[0]); ++i)
        for (j = 0; j < sizeof(words)/sizeof(words[0]); ++j) {
            uint64_t expected = (uint64_t)words[i] * UINT64_C(4294967296) + words[j];
            INTVAL high = (INTVAL)(int32_t)words[i];
            INTVAL low = (INTVAL)(int32_t)words[j];
            uint64_t actual = (uint64_t)Parrot_io_make_offset32(high, low);
            if (actual != expected) {
                fprintf(stderr, "offset word assembly failed at %u,%u\n", i, j);
                return 1;
            }
            ++checks;
        }
    printf("PASS: %u two-word file offset checks\n", checks);
    return 0;
}
