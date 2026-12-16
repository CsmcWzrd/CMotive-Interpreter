/* Native host utilities; Boost Software License 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "platform.h"
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <fcntl.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <bcrypt.h>
#include <direct.h>
#include <io.h>
#ifdef _MSC_VER
#pragma comment(lib, "bcrypt.lib")
#pragma comment(lib, "shell32.lib")
#endif
#else
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
#endif

static int fail(char *error, size_t capacity, const char *message)
{
    if (error && capacity) (void)snprintf(error, capacity, "%s", message);
    return 0;
}

int cm_executable_path(char *path, size_t capacity,
                       char *error, size_t error_capacity)
{
    if (!path || !capacity)
        return fail(error, error_capacity, "Missing executable path buffer");
    path[0] = 0;
#ifdef _WIN32
    {
        /* Win32 extended-length paths are bounded by 32,767 UTF-16 units. */
        const DWORD wide_capacity = 32768;
        wchar_t *wide = (wchar_t *)malloc((size_t)wide_capacity * sizeof(*wide));
        DWORD count;
        int needed;
        if (!wide) return fail(error, error_capacity, "Out of memory locating executable");
        count = GetModuleFileNameW(NULL, wide, wide_capacity);
        if (!count || count >= wide_capacity) {
            free(wide);
            return fail(error, error_capacity, "Cannot obtain complete Windows executable path");
        }
        wide[count] = 0;
        needed = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide, -1,
                                    NULL, 0, NULL, NULL);
        if (needed <= 0 || (size_t)needed > capacity ||
            !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide, -1,
                                 path, needed, NULL, NULL)) {
            free(wide); path[0] = 0;
            return fail(error, error_capacity, "Executable path is invalid or exceeds output buffer");
        }
        free(wide);
        return 1;
    }
#elif defined(__APPLE__)
    {
        uint32_t needed = 0;
        char *raw, *resolved;
        (void)_NSGetExecutablePath(NULL, &needed);
        if (!needed || needed > 1024u * 1024u)
            return fail(error, error_capacity, "Cannot determine macOS executable path size");
        raw = (char *)malloc(needed);
        if (!raw) return fail(error, error_capacity, "Out of memory locating executable");
        if (_NSGetExecutablePath(raw, &needed)) {
            free(raw);
            return fail(error, error_capacity, "Cannot obtain complete macOS executable path");
        }
        resolved = realpath(raw, NULL);
        free(raw);
        if (!resolved) return fail(error, error_capacity, "Cannot resolve macOS executable path");
        needed = (uint32_t)strlen(resolved) + 1;
        if ((size_t)needed > capacity) {
            free(resolved);
            return fail(error, error_capacity, "Executable path exceeds output buffer");
        }
        memcpy(path, resolved, needed); free(resolved);
        return 1;
    }
#elif defined(__linux__)
    {
        ssize_t n;
        if (capacity < 2 || capacity > (size_t)SSIZE_MAX)
            return fail(error, error_capacity, "Executable path buffer has invalid capacity");
        n = readlink("/proc/self/exe", path, capacity);
        if (n < 0 || (size_t)n >= capacity) {
            path[0] = 0;
            return fail(error, error_capacity, "Cannot obtain complete Linux executable path");
        }
        path[n] = 0;
        if (path[0] != '/') {
            path[0] = 0;
            return fail(error, error_capacity, "OS returned a nonabsolute executable path");
        }
        return 1;
    }
#else
    return fail(error, error_capacity, "Executable location is unsupported on this host");
#endif
}

void cm_process_arguments_free(int argc, char **argv)
{
    int i;
    if (!argv) return;
    for (i = 0; i < argc; ++i) free(argv[i]);
    free(argv);
}

int cm_process_arguments(int argc, char **argv, int *utf8_argc, char ***utf8_argv,
                         char *error, size_t error_capacity)
{
    char **out = NULL;
    int count = argc, i;
#ifdef _WIN32
    wchar_t **wide = NULL;
    (void)argv;
#endif
    if (!utf8_argc || !utf8_argv)
        return fail(error, error_capacity, "Missing argument output storage");
    *utf8_argc = 0; *utf8_argv = NULL;
#ifdef _WIN32
    wide = CommandLineToArgvW(GetCommandLineW(), &count);
    if (!wide) return fail(error, error_capacity, "Cannot decode Windows command line");
#endif
    if (count < 0 || count > 65536) goto invalid;
#ifndef _WIN32
    if (count && !argv) goto invalid;
#endif
    out = (char **)calloc((size_t)count + 1, sizeof(*out));
    if (!out) goto invalid;
    for (i = 0; i < count; ++i) {
#ifdef _WIN32
        int needed = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide[i], -1,
                                        NULL, 0, NULL, NULL);
        if (needed <= 0) goto invalid;
        out[i] = (char *)malloc((size_t)needed);
        if (!out[i] || !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide[i], -1,
                                           out[i], needed, NULL, NULL)) goto invalid;
#else
        size_t size;
        if (!argv[i]) goto invalid;
        size = strlen(argv[i]);
        if (size >= 1024u * 1024u) goto invalid;
        out[i] = (char *)malloc(size + 1);
        if (!out[i]) goto invalid;
        memcpy(out[i], argv[i], size + 1);
#endif
    }
#ifdef _WIN32
    LocalFree(wide);
#endif
    *utf8_argc = count; *utf8_argv = out;
    return 1;
invalid:
#ifdef _WIN32
    if (wide) LocalFree(wide);
#endif
    if (out) cm_process_arguments_free(count, out);
    return fail(error, error_capacity, "Cannot obtain complete UTF-8 process arguments");
}

#ifdef _WIN32
static wchar_t *wide_path(const char *path)
{
    int n;
    wchar_t *out;
    if (!path) { errno = EINVAL; return NULL; }
    n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, NULL, 0);
    if (!n) { errno = EINVAL; return NULL; }
    out = (wchar_t *)malloc((size_t)n * sizeof(*out));
    if (!out) { errno = ENOMEM; return NULL; }
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, out, n)) {
        free(out); errno = EINVAL; return NULL;
    }
    return out;
}
int cm_unlink(const char *path)
{
    wchar_t *w = wide_path(path);
    int rc;
    if (!w) return -1;
    rc = _wunlink(w); free(w); return rc;
}
int cm_rmdir(const char *path)
{
    wchar_t *w = wide_path(path);
    int rc;
    if (!w) return -1;
    rc = _wrmdir(w); free(w); return rc;
}
#else
int cm_unlink(const char *path) { return unlink(path); }
int cm_rmdir(const char *path) { return rmdir(path); }
#endif

int cm_temp_dir(char *path, size_t capacity, char *error, size_t error_capacity)
{
    if (!path || !capacity) return fail(error, error_capacity, "Missing temporary path buffer");
    path[0] = 0;
#ifdef _WIN32
    {
        wchar_t base[MAX_PATH + 1], full[MAX_PATH + 64];
        DWORD n = GetTempPathW(MAX_PATH, base);
        unsigned char random_bytes[16];
        unsigned attempt;
        if (!n || n >= MAX_PATH) return fail(error, error_capacity, "Windows temporary directory is unavailable");
        for (attempt = 0; attempt < 32; ++attempt) {
            size_t at = (size_t)n, i;
            const wchar_t hex[] = L"0123456789abcdef";
            if (BCryptGenRandom(NULL, random_bytes, sizeof(random_bytes), BCRYPT_USE_SYSTEM_PREFERRED_RNG) != 0)
                return fail(error, error_capacity, "Windows random source failed");
            memcpy(full, base, at * sizeof(wchar_t));
            memcpy(full + at, L"cmotive-", 8 * sizeof(wchar_t)); at += 8;
            for (i = 0; i < sizeof(random_bytes); ++i) {
                full[at++] = hex[random_bytes[i] >> 4];
                full[at++] = hex[random_bytes[i] & 15];
            }
            full[at] = 0;
            if (CreateDirectoryW(full, NULL)) {
                int needed = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, full, -1, NULL, 0, NULL, NULL);
                if (needed <= 0 || (size_t)needed > capacity || capacity > INT_MAX ||
                    !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, full, -1, path, (int)capacity, NULL, NULL)) {
                    RemoveDirectoryW(full);
                    return fail(error, error_capacity, "Temporary directory path exceeds output buffer");
                }
                return 1;
            }
            if (GetLastError() != ERROR_ALREADY_EXISTS)
                return fail(error, error_capacity, "Cannot create private Windows temporary directory");
        }
        return fail(error, error_capacity, "Could not allocate a unique temporary directory");
    }
#else
    {
        const char *base = getenv("TMPDIR");
        int n;
        if (!base || base[0] != '/') base = "/tmp";
        n = snprintf(path, capacity, "%s/cmotive-XXXXXX", base);
        if (n < 0 || (size_t)n >= capacity) {
            path[0] = 0;
            return fail(error, error_capacity, "Temporary directory path exceeds output buffer");
        }
        if (!mkdtemp(path)) {
            path[0] = 0;
            return fail(error, error_capacity, "Cannot create private temporary directory");
        }
        return 1;
    }
#endif
}

int cm_read_file(const char *path, size_t limit, unsigned char **data, size_t *size,
                 char *error, size_t error_capacity)
{
    FILE *file;
    unsigned char *bytes = NULL;
    size_t used = 0, allocated = 0;
    int bad = 0;
    if (!path || !data || !size || !limit || limit == SIZE_MAX)
        return fail(error, error_capacity, "Invalid bounded file read");
    *data = NULL; *size = 0;
#ifdef _WIN32
    {
        int fd;
        struct _stat64 st;
        wchar_t *w = wide_path(path);
        if (!w) return fail(error, error_capacity, "Invalid UTF-8 file path");
        fd = _wopen(w, _O_RDONLY | _O_BINARY | _O_NOINHERIT); free(w);
        if (fd < 0) return fail(error, error_capacity, "Cannot open input file");
        if (_fstat64(fd, &st) || (st.st_mode & _S_IFMT) != _S_IFREG) {
            _close(fd);
            return fail(error, error_capacity, "Input must be a regular file");
        }
        file = _fdopen(fd, "rb");
        if (!file) _close(fd);
    }
#else
    {
        int fd = open(path, O_RDONLY | O_NONBLOCK);
        struct stat st;
        if (fd < 0) return fail(error, error_capacity, "Cannot open input file");
        if (fstat(fd, &st) || !S_ISREG(st.st_mode)) {
            close(fd);
            return fail(error, error_capacity, "Input must be a regular file");
        }
        (void)fcntl(fd, F_SETFD, FD_CLOEXEC);
        file = fdopen(fd, "rb");
        if (!file) close(fd);
    }
#endif
    if (!file) return fail(error, error_capacity, "Cannot open input file");
    while (!bad) {
        size_t n, available;
        if (used == allocated) {
            size_t next = allocated ? allocated * 2 : 4096;
            unsigned char *p;
            if (next < allocated || next > limit) next = limit;
            if (used == limit) {
                if (fgetc(file) != EOF || ferror(file)) bad = 1;
                break;
            }
            p = (unsigned char *)realloc(bytes, next + 1);
            if (!p) { bad = 2; break; }
            bytes = p; allocated = next;
        }
        available = allocated - used;
        n = fread(bytes + used, 1, available, file); used += n;
        if (n < available) {
            if (ferror(file)) bad = 3;
            break;
        }
    }
    if (fclose(file)) bad = 3;
    if (bad) {
        free(bytes);
        return fail(error, error_capacity, bad == 1 ? "Input file exceeds size limit" :
            bad == 2 ? "Out of memory reading file" : "Cannot read input file");
    }
    bytes[used] = 0; *data = bytes; *size = used; return 1;
}

int cm_write_file_private(const char *path, const void *data, size_t size,
                          char *error, size_t error_capacity)
{
    const unsigned char *bytes = (const unsigned char *)data;
    size_t done = 0;
    int fd, bad = 0;
    if (!path || (!data && size)) return fail(error, error_capacity, "Invalid private file write");
#ifdef _WIN32
    {
        wchar_t *w = wide_path(path);
        if (!w) return fail(error, error_capacity, "Invalid UTF-8 file path");
        fd = _wopen(w, _O_CREAT | _O_EXCL | _O_WRONLY | _O_BINARY | _O_NOINHERIT, _S_IREAD | _S_IWRITE);
        free(w);
    }
#else
    fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    if (fd >= 0) (void)fcntl(fd, F_SETFD, FD_CLOEXEC);
#endif
    if (fd < 0) return fail(error, error_capacity, "Cannot create exclusive private file");
    while (done < size) {
        size_t chunk = size - done;
        if (chunk > INT_MAX) chunk = INT_MAX;
#ifdef _WIN32
        int n = _write(fd, bytes + done, (unsigned int)chunk);
#else
        ssize_t n = write(fd, bytes + done, chunk);
#endif
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { bad = 1; break; }
        done += (size_t)n;
    }
#ifdef _WIN32
    if (_close(fd)) bad = 1;
#else
    if (close(fd)) bad = 1;
#endif
    if (bad) {
        (void)cm_unlink(path);
        return fail(error, error_capacity, "Cannot finish private file write");
    }
    return 1;
}
