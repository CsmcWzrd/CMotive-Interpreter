/* CMotive interpreted archive v2. Boost Software License 1.0. */
#ifndef CMOTIVE_EXZ_H
#define CMOTIVE_EXZ_H
#include <stddef.h>
#include <stdint.h>

#define CM_EXZ_ALIGNMENT 4096u
#define CM_EXZ_MAX_ENTRIES 128u
#define CM_EXZ_MAX_RAW (64u * 1024u * 1024u)
#define CM_EXZ_MAX_INTERFACE (1024u * 1024u)
#define CM_EXZ_ENGINE "parrot-8.2-pbc-13.1"
#define CM_EXZ_EXECUTABLE 1
#define CM_EXZ_LIBRARY 2

typedef struct CmExzEntry {
    char *name;                    /* safe basename; exact upper-case suffix */
    unsigned char *data;           /* unpadded Parrot PBC */
    size_t size;
    char *interface_text;          /* UTF-8 NUL-terminated compiler metadata */
} CmExzEntry;

typedef struct CmExzArchive {
    int kind;                     /* CM_EXZ_EXECUTABLE or CM_EXZ_LIBRARY */
    size_t count;
    CmExzEntry *entries;
} CmExzArchive;

/* Return 0 on success, -1 on failure. err may be NULL only if errcap is 0.
 * encode borrows all input. decode owns allocations, released by exz_free.
 * No routine executes bytecode. The PBC header check is not a sandbox. */
int exz_encode(const CmExzArchive *archive, unsigned char **out, size_t *out_size,
               char *err, size_t errcap);
int exz_decode(const unsigned char *bytes, size_t size, CmExzArchive *archive,
               char *err, size_t errcap);
int exz_read(const char *path, CmExzArchive *archive, char *err, size_t errcap);
/* Atomic replacement in destination directory; errors preserve prior file. */
int exz_write(const char *path, const CmExzArchive *archive, char *err, size_t errcap);
int exz_require_executable(const CmExzArchive *archive, char *err, size_t errcap);
void exz_free(CmExzArchive *archive);
/* Used by source provenance and deterministic build reports. */
void exz_sha256(const void *data, size_t size, unsigned char digest[32]);
void exz_sha256_hex(const void *data, size_t size, char hex[65]);
#endif
