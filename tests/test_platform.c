/* Native platform-boundary tests; Boost Software License 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifndef _WIN32
#include <unistd.h>
#endif
static unsigned checks;
static void expect(int ok, const char *message) {
    ++checks;
    if (!ok) { fprintf(stderr, "FAIL: %s\n", message); exit(1); }
}
int main(int argc, char **argv) {
    char dir[4096], second[4096], path[8192], err[1024], tiny[2];
    const unsigned char payload[] = {0, 1, 127, 128, 255};
    unsigned char *bytes = NULL;
    size_t size = 0;
    {
        int owned_count = 0;
        char **owned = NULL;
        expect(cm_process_arguments(argc, argv, &owned_count, &owned, err, sizeof(err)), err);
        expect(owned_count >= 1 && owned && owned[owned_count] == NULL, "owned argument vector and terminator");
        expect(cm_executable_path(path, sizeof(path), err, sizeof(err)), err);
        expect(strlen(path) > 1, "nonempty executable path");
        if (owned_count > 1 && !strcmp(owned[1], "--report-process")) {
            int i;
            puts(path);
            for (i = 2; i < owned_count; ++i) {
                const unsigned char *p = (const unsigned char *)owned[i];
                for (; *p; ++p) printf("%02x", (unsigned)*p);
                putchar('\n');
            }
            cm_process_arguments_free(owned_count, owned);
            return 0;
        }
        cm_process_arguments_free(owned_count, owned);
        expect(!cm_executable_path(tiny, sizeof(tiny), err, sizeof(err)) && tiny[0] == 0,
               "truncated executable path is refused and cleared");
        expect(!cm_executable_path(NULL, 0, err, sizeof(err)), "missing executable buffer is refused");
        expect(!cm_process_arguments(argc, argv, NULL, &owned, err, sizeof(err)), "missing argument count output is refused");
#ifndef _WIN32
        {
            char *sample[] = {"launcher", "", "a b", "\xce\xbc-\xf0\x9f\x98\x80", "\"quoted\\path\"", NULL};
            size_t k;
            expect(cm_process_arguments(5, sample, &owned_count, &owned, err, sizeof(err)), err);
            expect(owned_count == 5 && owned[5] == NULL, "copied argument count");
            for (k = 0; k < 5; ++k)
                expect(owned[k] != sample[k] && !strcmp(owned[k], sample[k]), "arguments preserve exact bytes in owned storage");
            cm_process_arguments_free(owned_count, owned);
            expect(!cm_process_arguments(-1, sample, &owned_count, &owned, err, sizeof(err)) && !owned && owned_count == 0,
                   "invalid argument count resets outputs");
            expect(!cm_process_arguments(1, NULL, &owned_count, &owned, err, sizeof(err)), "missing input arguments refused");
        }
#endif
    }
    expect(cm_temp_dir(dir, sizeof(dir), err, sizeof(err)), err);
    expect(cm_temp_dir(second, sizeof(second), err, sizeof(err)), err);
    expect(strcmp(dir, second) != 0, "temporary directories are unique");
    expect(!cm_temp_dir(tiny, sizeof(tiny), err, sizeof(err)), "small directory buffer rejected");
    snprintf(path, sizeof(path), "%s/test-file.bin", dir);
    expect(cm_write_file_private(path, payload, sizeof(payload), err, sizeof(err)), err);
    expect(!cm_write_file_private(path, "bad", 3, err, sizeof(err)), "cannot overwrite an existing private file");
    expect(cm_read_file(path, sizeof(payload), &bytes, &size, err, sizeof(err)), err);
    expect(size == sizeof(payload) && !memcmp(bytes, payload, size), "binary file roundtrip");
    expect(bytes[size] == 0, "convenience terminator"); free(bytes);
    expect(!cm_read_file(path, sizeof(payload) - 1, &bytes, &size, err, sizeof(err)), "file size limit enforced");
    expect(!cm_read_file(dir, 1024, &bytes, &size, err, sizeof(err)), "directory input rejected");
#ifndef _WIN32
    {
        struct stat st;
        char link[8192], fifo[8192];
        expect(stat(dir, &st) == 0 && (st.st_mode & 0777) == 0700, "private directory mode");
        expect(stat(path, &st) == 0 && (st.st_mode & 0777) == 0600, "private file mode");
        snprintf(link, sizeof(link), "%s/symlink", dir);
        expect(symlink(path, link) == 0, "create symlink fixture");
        expect(!cm_write_file_private(link, payload, sizeof(payload), err, sizeof(err)), "exclusive output refuses symlink");
        expect(cm_unlink(link) == 0, "remove symlink fixture");
        snprintf(fifo, sizeof(fifo), "%s/fifo", dir);
        expect(mkfifo(fifo, 0600) == 0, "create FIFO fixture");
        expect(!cm_read_file(fifo, 1024, &bytes, &size, err, sizeof(err)), "FIFO rejected without blocking");
        expect(cm_unlink(fifo) == 0, "remove FIFO fixture");
    }
#endif
    expect(cm_unlink(path) == 0, "remove test file");
    expect(cm_write_file_private(path, NULL, 0, err, sizeof(err)), err);
    expect(cm_read_file(path, 1, &bytes, &size, err, sizeof(err)) && size == 0,
            "empty file supported"); free(bytes);
    expect(cm_unlink(path) == 0, "remove empty file");
    snprintf(path, sizeof(path), "%s/unicode-\xce\xbc-\xf0\x9f\x98\x80.bin", dir);
    expect(cm_write_file_private(path, payload, sizeof(payload), err, sizeof(err)), "UTF-8 filename write");
    expect(cm_read_file(path, sizeof(payload), &bytes, &size, err, sizeof(err)) &&
            size == sizeof(payload) && !memcmp(bytes, payload, size), "UTF-8 filename read");
    free(bytes);
    expect(cm_unlink(path) == 0, "UTF-8 filename unlink");
    expect(cm_rmdir(dir) == 0 && cm_rmdir(second) == 0, "remove temporary directories");
    printf("PASS: %u native platform checks\n", checks);
    return 0;
}
