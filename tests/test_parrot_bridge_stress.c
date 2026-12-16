/* Repeated compile/link/run/error/destruction regression. BSL-1.0.
 * Uses the complete existing embedding fixture on every iteration. */
#define main cm_embedding_case_main
#include "test_parrot_bridge.c"
#undef main
#ifdef CM_SANITIZER_ALLOCATION_COUNTERS
extern size_t __sanitizer_get_current_allocated_bytes(void);
#endif
int main(int argc, char **argv) {
    int round;
    size_t after_four = 0, after_twenty = 0, after_thirty_six = 0;
    for (round = 0; round < 36; ++round) {
        if (cm_embedding_case_main(argc, argv)) return 1;
#ifdef CM_SANITIZER_ALLOCATION_COUNTERS
        if (round == 3) after_four = __sanitizer_get_current_allocated_bytes();
        if (round == 19) after_twenty = __sanitizer_get_current_allocated_bytes();
        if (round == 35) after_thirty_six = __sanitizer_get_current_allocated_bytes();
#endif
    }
    printf("LIFETIME {\"iterations\":36,\"checks\":%u,\"live_after_4\":%zu,"
           "\"live_after_20\":%zu,\"live_after_36\":%zu}\n",
           checks, after_four, after_twenty, after_thirty_six);
#ifdef CM_SANITIZER_ALLOCATION_COUNTERS
    if (after_four != after_twenty || after_twenty != after_thirty_six) {
        fputs("FAIL: live allocations grow across repeated complete VM lifetimes\n", stderr);
        return 1;
    }
#endif
    return 0;
}
