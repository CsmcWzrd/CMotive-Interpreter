/* Repeated public-API interpreter lifetime probe. Boost Software License 1.0.
 * Allocation counters measure live allocations; they do not replace LSan. */
#include "parrot/api.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef CM_SANITIZER_ALLOCATION_COUNTERS
extern size_t __sanitizer_get_current_allocated_bytes(void);
#endif
static size_t allocated(void) {
#ifdef CM_SANITIZER_ALLOCATION_COUNTERS
    return __sanitizer_get_current_allocated_bytes();
#else
    return 0;
#endif
}
static int cycle(int flags) {
    Parrot_Init_Args init;
    Parrot_PMC interp = NULL;
    Parrot_String value = NULL;
    char *exported = NULL;
    memset(&init, 0, sizeof(init));
    init.stacktop = &init;
    if (!Parrot_api_make_interpreter(NULL, flags, &init, &interp)) return 0;
    if (!Parrot_api_string_import_ascii(interp, "CMotive lifetime \"roundtrip\"", &value) ||
        !Parrot_api_string_export_ascii(interp, value, &exported)) return 0;
    if (!exported || strcmp(exported, "CMotive lifetime \"roundtrip\"")) return 0;
    if (!Parrot_api_string_free_exported_ascii(interp, exported)) return 0;
    return Parrot_api_destroy_interpreter(interp) != 0;
}
int main(int argc, char **argv) {
    const int flags = argc > 1 ? atoi(argv[1]) : 512;
    int i;
    size_t before, middle, after;
    for (i = 0; i < 4; ++i) if (!cycle(flags)) return 1;
    before = allocated();
    for (i = 0; i < 16; ++i) if (!cycle(flags)) return 1;
    middle = allocated();
    for (i = 0; i < 16; ++i) if (!cycle(flags)) return 1;
    after = allocated();
    printf("{\"cycles\":36,\"flags\":%d,\"live_bytes_after_4\":%zu,"
           "\"live_bytes_after_20\":%zu,\"live_bytes_after_36\":%zu}\n",
           flags, before, middle, after);
#ifdef CM_SANITIZER_ALLOCATION_COUNTERS
    if (flags == 512 && (before != middle || middle != after)) {
        fputs("FAIL: full interpreter destruction retains allocations across cycles\n", stderr);
        return 1;
    }
#endif
    return 0;
}
