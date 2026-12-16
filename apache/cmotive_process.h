/* Isolated CMotive request worker. Boost Software License 1.0. */
#ifndef CMOTIVE_APACHE_PROCESS_H
#define CMOTIVE_APACHE_PROCESS_H
#include <stddef.h>

typedef enum cm_process_status {
    CM_PROCESS_OK = 0,
    CM_PROCESS_INVALID,
    CM_PROCESS_SPAWN,
    CM_PROCESS_TIMEOUT,
    CM_PROCESS_OUTPUT_LIMIT,
    CM_PROCESS_IO,
    CM_PROCESS_EXIT,
    CM_PROCESS_SIGNAL
} cm_process_status;

typedef struct cm_process_limits {
    unsigned timeout_ms;
    size_t output_bytes;
    size_t diagnostic_bytes;
} cm_process_limits;

typedef struct cm_process_result {
    cm_process_status status;
    unsigned char *output, *diagnostics;
    size_t output_size, diagnostic_size;
    int exit_code, signal_number, system_error;
    long worker_pid;
    char error[192];
} cm_process_result;

/* argv includes executable as argv[0] and a terminating NULL. The caller
 * must own all buffers for the duration of this synchronous invocation.
 * Each invocation owns its process group and all file descriptors. No shell,
 * process-global environment, signal handler, cwd or stdio is modified.
 * Always call cm_process_clear, including after failure.
 * This implementation is Linux/glibc >= 2.34. Deadline enforcement uses
 * SIGKILL plus waitpid; kernel-uninterruptible tasks cannot be given an
 * absolute teardown-time guarantee by an ordinary userspace process.
 */
int cm_process_run(const char *executable, const char *const *argv,
                   const unsigned char *input, size_t input_size,
                   const cm_process_limits *limits, cm_process_result *result);
/* The Apache variant supplies at most 65,535 metadata bytes in a second
 * sealed anonymous file, inherited only as descriptor 3. Sensitive request
 * metadata must never be placed in argv. All descriptors above 3 are closed. */
int cm_process_run_request(const char *executable, const char *const *argv,
                           const unsigned char *input, size_t input_size,
                           const unsigned char *metadata, size_t metadata_size,
                           const cm_process_limits *limits, cm_process_result *result);
void cm_process_clear(cm_process_result *result);
const char *cm_process_status_name(cm_process_status status);
#endif
