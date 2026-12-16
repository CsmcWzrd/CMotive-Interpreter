/* Bounded interpreter-only preprocessing. Boost Software License 1.0. */
#ifndef CMOTIVE_PREPROCESS_H
#define CMOTIVE_PREPROCESS_H
#include <stddef.h>
#define CM_PP_MAX_CONDITIONS 128
typedef struct CmPp CmPp;
typedef struct CmPpBranch { int kind, parent_active, active, taken, alternative; } CmPpBranch;
typedef struct CmPpFile {
    int block_comment;
    int once, guard_phase;
    char guard[129];
    size_t depth;
    CmPpBranch branches[CM_PP_MAX_CONDITIONS];
} CmPpFile;
enum { CM_PP_SKIP=0, CM_PP_EMIT=1, CM_PP_INCLUDE=2, CM_PP_PLUGIN=3 };
CmPp *cm_pp_create(char *error, size_t error_capacity);
void cm_pp_destroy(CmPp *pp);
/* Read one logical line from already envelope-validated source. Splice normal
 * backslash/newline continuations and normalize Contains { ... } literals to
 * a single quoted token, including multiline text and /{ /} // escapes.
 * The source byte count and consumed physical line count advance the caller.
 * Does not mutate the file's comment/conditional state. Caller frees *text. */
int cm_pp_logical(CmPp *pp, const CmPpFile *file, const char *path, unsigned line,
                  const char *input, size_t size, size_t *consumed,
                  unsigned *physical_lines, char **text);
/* Each source must already have passed strict UTF-8 and marker validation.
 * State is shared across includes; conditional/comment state is per file.
 * Returns 0 on success/-1 on error; caller frees *text on success.
 * INCLUDE and PLUGIN text is an untrusted relative path, checked by source.c.
 */
int cm_pp_line(CmPp *pp, CmPpFile *file, const char *path, unsigned line,
               const char *input, size_t size, int *action, char **text);
int cm_pp_end(CmPp *pp, const CmPpFile *file, const char *path);
int cm_pp_file_protected(CmPp *pp, const CmPpFile *file);
#endif
