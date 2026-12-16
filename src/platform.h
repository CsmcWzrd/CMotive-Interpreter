/* Native host utilities; Boost Software License 1.0. */
#ifndef CM_PLATFORM_H
#define CM_PLATFORM_H
#include <stddef.h>

/* Create a new private directory in the user's temporary directory.
 * Return 1 on success, 0 on failure with a bounded diagnostic.
 * The caller owns the directory and removes it with cm_rmdir(). */
int cm_temp_dir(char *path, size_t capacity, char *error, size_t error_capacity);
int cm_unlink(const char *utf8_path);
int cm_rmdir(const char *utf8_path);

/* Obtain the running executable from the OS, never from argv[0], PATH or the
 * working directory. The result is an absolute UTF-8 path on Windows. */
int cm_executable_path(char *path, size_t capacity,
                       char *error, size_t error_capacity);

/* Return an owned, NULL-terminated argument vector. Windows uses its original
 * UTF-16 command line, avoiding the lossy ANSI main() argument conversion.
 * Unix copies argc/argv. Free only vectors returned successfully by this API. */
int cm_process_arguments(int argc, char **argv, int *utf8_argc, char ***utf8_argv,
                         char *error, size_t error_capacity);
void cm_process_arguments_free(int argc, char **argv);

/* Read an entire regular file with an explicit limit. The returned allocation
 * is caller-owned, contains binary bytes, and has an extra zero terminator. */
int cm_read_file(const char *utf8_path, size_t limit,
                 unsigned char **data, size_t *size,
                 char *error, size_t error_capacity);
/* Create a previously nonexistent private file. Never follows an existing
 * path or truncates existing content. On failure, remove partial new output. */
int cm_write_file_private(const char *utf8_path, const void *data, size_t size,
                          char *error, size_t error_capacity);
#endif
