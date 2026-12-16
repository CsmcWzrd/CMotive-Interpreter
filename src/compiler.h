#ifndef CMOTIVE_INTERPRETER_COMPILER_H
#define CMOTIVE_INTERPRETER_COMPILER_H
#include <stddef.h>
typedef struct CmCompileResult {
    char *pir;
    char *interface_text;
    char **exports;
    size_t export_count;
    char **imports;
    size_t import_count;
    int has_main;
} CmCompileResult;
/* Returns zero on success. Source is marker-validated and preprocessed by driver.
 * interfaces is a concatenation of compiler-produced interface_text strings.
 * Error includes source location. Result ownership is released by cm_compile_free.
 */
int cm_compile(const char *source, const char *filename, const char *interfaces,
               int library, CmCompileResult *result, char *error, size_t error_size);
void cm_compile_free(CmCompileResult *result);
#endif
