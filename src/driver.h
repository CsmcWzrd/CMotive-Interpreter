/* C compilation and execution engines used by the bytecode command images.
 * Boost Software License 1.0. */
#ifndef CMOTIVE_DRIVER_H
#define CMOTIVE_DRIVER_H
#include <stddef.h>
#define CM_DRIVER_MAX_OPTIONS 128u
typedef struct CmCompileOptions {
    const char *source, *output, *module, *emit_pir;
    const char *const *includes, *const *links;
    size_t include_count, link_count;
    int library, check, preprocess;
} CmCompileOptions;
typedef struct CmRunOptions {
    const char *path;
    int inspect, verify;
    int argc;
    const char *const *argv;
} CmRunOptions;
int cm_driver_compile(const CmCompileOptions *options);
int cm_driver_run(const CmRunOptions *options);
int cm_driver_launch(const char *image, int argc, const char *const *argv);
#endif
