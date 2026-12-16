/* CMotive interpreter source reader. Boost Software License 1.0. */
#ifndef CMOTIVE_SOURCE_H
#define CMOTIVE_SOURCE_H
#include <stddef.h>
typedef struct {
    char *text;
    char **dependencies;
    size_t dependency_count;
} CmSource;
int cm_source_read(const char *path, const char *const *include_dirs,
                   size_t include_count, CmSource *result,
                   char *error, size_t error_size);
void cm_source_free(CmSource *source);
int cm_source_extension(const char *name);
#endif
