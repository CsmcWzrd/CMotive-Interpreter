/* Independent integer-arithmetic oracle for Parrot's rand48 state. BSL-1.0. */
#include "parrot/parrot.h"
#include <stdint.h>
#include <stdio.h>

int main(void) {
    static const uint32_t seeds[] = {0, 1, 0x7fffffffu, 0x80000000u, 0xffffffffu};
    unsigned seed_index, sample, checks = 0;
    for (seed_index = 0; seed_index < sizeof(seeds)/sizeof(seeds[0]); ++seed_index) {
        uint64_t state = ((uint64_t)seeds[seed_index] << 16) | UINT64_C(0x330e);
        Parrot_util_srand((INTVAL)seeds[seed_index]);
        for (sample = 0; sample < 1000; ++sample) {
            uint64_t high;
            int64_t expected;
            INTVAL actual;
            state = (UINT64_C(0x5deece66d) * state + UINT64_C(11)) & UINT64_C(0xffffffffffff);
            high = state >> 16;
            expected = high & UINT64_C(0x80000000) ? (int64_t)high - INT64_C(4294967296) : (int64_t)high;
            actual = Parrot_util_int_rand(0);
            if (actual != expected) {
                fprintf(stderr, "signed rand48 oracle mismatch at seed %u sample %u\n", seed_index, sample);
                return 1;
            }
            ++checks;
        }
        state = ((uint64_t)seeds[seed_index] << 16) | UINT64_C(0x330e);
        Parrot_util_srand((INTVAL)seeds[seed_index]);
        for (sample = 0; sample < 1000; ++sample) {
            double expected;
            state = (UINT64_C(0x5deece66d) * state + UINT64_C(11)) & UINT64_C(0xffffffffffff);
            expected = (double)state / 281474976710656.0;
            if (Parrot_util_float_rand(0) != expected) {
                fprintf(stderr, "floating rand48 oracle mismatch at seed %u sample %u\n", seed_index, sample);
                return 1;
            }
            ++checks;
        }
    }
    printf("PASS: %u deterministic rand48 oracle checks\n", checks);
    return 0;
}
