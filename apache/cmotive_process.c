/* Isolated CMotive request worker. Boost Software License 1.0. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "cmotive_process.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#if !defined(__linux__) || !defined(__GLIBC__) || !__GLIBC_PREREQ(2, 34)
#error The Apache request-process adapter currently requires Linux with glibc 2.34 or newer.
#endif

#define CM_PROCESS_MAX_BODY (16u * 1024u * 1024u)

static int set_error(cm_process_result *result, cm_process_status status,
                     int system_error, const char *message)
{
    result->status = status;
    result->system_error = system_error;
    (void)snprintf(result->error, sizeof(result->error), "%s", message);
    return 0;
}

static int64_t milliseconds(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static void close_fd(int *fd)
{
    if (*fd >= 0) {
        /* Never retry close after EINTR: the descriptor may already be free. */
        (void)close(*fd);
        *fd = -1;
    }
}

static int elevate_fd(int *fd)
{
    int copy;
    if (*fd >= 3) return 1;
    copy = fcntl(*fd, F_DUPFD_CLOEXEC, 3);
    if (copy < 0) return 0;
    close_fd(fd);
    *fd = copy;
    return 1;
}

static int sealed_file(const char *name, const unsigned char *bytes, size_t size, int *fd)
{
    size_t sent = 0;
    *fd = memfd_create(name, MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (*fd < 0 || !elevate_fd(fd)) return 0;
    while (sent < size) {
        ssize_t count = write(*fd, bytes + sent, size - sent);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return 0;
        sent += (size_t)count;
    }
    return lseek(*fd, 0, SEEK_SET) >= 0 &&
        fcntl(*fd, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL) >= 0;
}

static int read_pipe(int *fd, unsigned char *output, size_t *size,
                     size_t limit, cm_process_result *result)
{
    unsigned char buffer[8192];
    for (;;) {
        size_t available = limit - *size;
        size_t requested = available < sizeof(buffer) ? available + 1 : sizeof(buffer);
        ssize_t count = read(*fd, buffer, requested);
        if (count > 0) {
            if ((size_t)count > available)
                return set_error(result, CM_PROCESS_OUTPUT_LIMIT, 0,
                                 "interpreter output or diagnostics exceeded the configured limit");
            memcpy(output + *size, buffer, (size_t)count);
            *size += (size_t)count;
            output[*size] = 0;
        } else if (count == 0) {
            close_fd(fd);
            return 1;
        } else if (errno == EINTR) {
            continue;
        } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
            return 1;
        } else {
            return set_error(result, CM_PROCESS_IO, errno, "cannot read interpreter output");
        }
    }
}

void cm_process_clear(cm_process_result *result)
{
    if (!result) return;
    free(result->output);
    free(result->diagnostics);
    memset(result, 0, sizeof(*result));
}

const char *cm_process_status_name(cm_process_status status)
{
    static const char *names[] = {"ok", "invalid", "spawn", "timeout", "output-limit",
                                 "io", "exit", "signal"};
    return (unsigned)status < sizeof(names)/sizeof(names[0]) ? names[status] : "unknown";
}

static int run_process(const char *executable, const char *const *argv,
                       const unsigned char *input, size_t input_size,
                       const unsigned char *metadata, size_t metadata_size,
                       const cm_process_limits *limits, cm_process_result *result)
{
    int input_fd = -1, metadata_fd = -1, output_pipe[2] = {-1, -1}, diagnostic_pipe[2] = {-1, -1};
    int actions_ready = 0, attributes_ready = 0, child_status = 0, reaped = 0, ok = 0, rc;
    size_t argument_count;
    pid_t pid = -1;
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attributes;
    sigset_t empty, defaults;
    int64_t started, deadline;
    char *const environment[] = {"LANG=C.UTF-8", "LC_ALL=C.UTF-8", "TZ=UTC", NULL};
    if (!result) return 0;
    memset(result, 0, sizeof(*result));
    if (!executable || executable[0] != '/' || !argv || !argv[0] ||
        !limits || (input_size && !input) || input_size > CM_PROCESS_MAX_BODY ||
        (metadata_size && !metadata) || metadata_size > 65535 ||
        limits->timeout_ms < 1 || limits->timeout_ms > 300000 ||
        limits->output_bytes < 1 || limits->output_bytes > CM_PROCESS_MAX_BODY ||
        limits->diagnostic_bytes < 1 || limits->diagnostic_bytes > 1048576)
        return set_error(result, CM_PROCESS_INVALID, EINVAL, "invalid interpreter process request");
    for (argument_count = 0; argument_count < 128 && argv[argument_count]; ++argument_count)
        if (strlen(argv[argument_count]) > 65536)
            return set_error(result, CM_PROCESS_INVALID, E2BIG, "interpreter argument exceeds the limit");
    if (argument_count == 128)
        return set_error(result, CM_PROCESS_INVALID, E2BIG, "too many interpreter arguments");
    started = milliseconds();
    if (started < 0)
        return set_error(result, CM_PROCESS_IO, errno, "cannot read monotonic clock");
    deadline = started + limits->timeout_ms;
    result->output = calloc(limits->output_bytes + 1, 1);
    result->diagnostics = calloc(limits->diagnostic_bytes + 1, 1);
    if (!result->output || !result->diagnostics) {
        set_error(result, CM_PROCESS_IO, ENOMEM, "cannot allocate interpreter output buffers");
        goto done;
    }
    /* An immutable anonymous file removes the parent-write SIGPIPE race and
     * permits simultaneous output/diagnostic draining without pipe deadlock. */
    if (!sealed_file("cmotive-request-body", input, input_size, &input_fd) ||
        (metadata && !sealed_file("cmotive-request-metadata", metadata, metadata_size, &metadata_fd)) ||
        pipe2(output_pipe, O_CLOEXEC) || pipe2(diagnostic_pipe, O_CLOEXEC)) goto system_failure;
    if (!elevate_fd(&output_pipe[0]) || !elevate_fd(&output_pipe[1]) ||
        !elevate_fd(&diagnostic_pipe[0]) || !elevate_fd(&diagnostic_pipe[1])) goto system_failure;
    rc = posix_spawn_file_actions_init(&actions);
    if (rc) { errno = rc; goto system_failure; }
    actions_ready = 1;
    if ((rc = posix_spawn_file_actions_adddup2(&actions, input_fd, STDIN_FILENO)) ||
        (rc = posix_spawn_file_actions_adddup2(&actions, output_pipe[1], STDOUT_FILENO)) ||
        (rc = posix_spawn_file_actions_adddup2(&actions, diagnostic_pipe[1], STDERR_FILENO)) ||
        (metadata_fd >= 0 && (rc = posix_spawn_file_actions_adddup2(&actions, metadata_fd, 3))) ||
        (rc = posix_spawn_file_actions_addclosefrom_np(&actions, metadata_fd >= 0 ? 4 : 3))) {
        errno = rc; goto system_failure;
    }
    rc = posix_spawnattr_init(&attributes);
    if (rc) { errno = rc; goto system_failure; }
    attributes_ready = 1;
    sigemptyset(&empty); sigemptyset(&defaults);
    sigaddset(&defaults, SIGTERM); sigaddset(&defaults, SIGINT); sigaddset(&defaults, SIGPIPE);
    if ((rc = posix_spawnattr_setsigmask(&attributes, &empty)) ||
        (rc = posix_spawnattr_setsigdefault(&attributes, &defaults)) ||
        (rc = posix_spawnattr_setpgroup(&attributes, 0)) ||
        (rc = posix_spawnattr_setflags(&attributes, POSIX_SPAWN_SETSIGMASK |
             POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETPGROUP))) {
        errno = rc; goto system_failure;
    }
    rc = posix_spawn(&pid, executable, &actions, &attributes, (char *const *)argv, environment);
    if (rc) {
        pid = -1;
        set_error(result, CM_PROCESS_SPAWN, rc, "cannot start the configured interpreter");
        goto done;
    }
    result->worker_pid = (long)pid;
    close_fd(&input_fd); close_fd(&metadata_fd); close_fd(&output_pipe[1]); close_fd(&diagnostic_pipe[1]);
    if (fcntl(output_pipe[0], F_SETFL, O_NONBLOCK) < 0 ||
        fcntl(diagnostic_pipe[0], F_SETFL, O_NONBLOCK) < 0) goto system_failure;
    for (;;) {
        struct pollfd polling[2];
        int64_t now = milliseconds(), remaining;
        if (now < 0) goto system_failure;
        remaining = deadline - now;
        if (remaining <= 0) {
            set_error(result, CM_PROCESS_TIMEOUT, 0, "interpreter deadline exceeded");
            goto done;
        }
        if (output_pipe[0] < 0 && diagnostic_pipe[0] < 0) {
            siginfo_t info;
            memset(&info, 0, sizeof(info));
            if (waitid(P_PID, (id_t)pid, &info, WEXITED | WNOHANG | WNOWAIT) < 0) {
                if (errno == EINTR) continue;
                /* If another process owner reaped this child, its PID may be
                 * reused. Never signal a process/group we no longer own. */
                if (errno == ECHILD) pid = -1;
                goto system_failure;
            }
            if (info.si_pid == pid) break;
        }
        polling[0].fd = output_pipe[0]; polling[0].events = POLLIN; polling[0].revents = 0;
        polling[1].fd = diagnostic_pipe[0]; polling[1].events = POLLIN; polling[1].revents = 0;
        rc = poll(polling, 2, remaining > 50 ? 50 : (int)remaining);
        if (rc < 0) { if (errno == EINTR) continue; goto system_failure; }
        if (polling[0].revents & POLLNVAL || polling[1].revents & POLLNVAL) {
            errno = EBADF; goto system_failure;
        }
        if (output_pipe[0] >= 0 && polling[0].revents &&
            !read_pipe(&output_pipe[0], result->output, &result->output_size,
                       limits->output_bytes, result)) goto done;
        if (diagnostic_pipe[0] >= 0 && polling[1].revents &&
            !read_pipe(&diagnostic_pipe[0], result->diagnostics, &result->diagnostic_size,
                       limits->diagnostic_bytes, result)) goto done;
    }
    /* Retain the child as a waitable zombie until its entire process group has
     * been terminated, preventing PID reuse while cleaning up descendants. */
    (void)kill(-pid, SIGKILL);
    do { rc = (int)waitpid(pid, &child_status, 0); } while (rc < 0 && errno == EINTR);
    if (rc != pid) {
        if (errno == ECHILD) pid = -1;
        goto system_failure;
    }
    reaped = 1;
    if (WIFSIGNALED(child_status)) {
        result->signal_number = WTERMSIG(child_status);
        set_error(result, CM_PROCESS_SIGNAL, 0, "interpreter terminated by a signal");
    } else if (!WIFEXITED(child_status) || WEXITSTATUS(child_status) != 0) {
        result->exit_code = WIFEXITED(child_status) ? WEXITSTATUS(child_status) : -1;
        set_error(result, CM_PROCESS_EXIT, 0, "interpreter returned a failure status");
    } else {
        result->status = CM_PROCESS_OK;
        ok = 1;
    }
    goto done;
system_failure:
    set_error(result, CM_PROCESS_IO, errno ? errno : EIO, "interpreter process I/O or lifecycle failure");
done:
    if (pid > 0 && !reaped) {
        int saved_errno = errno;
        (void)kill(-pid, SIGKILL);
        (void)kill(pid, SIGKILL);
        do { rc = (int)waitpid(pid, &child_status, 0); } while (rc < 0 && errno == EINTR);
        errno = saved_errno;
    }
    close_fd(&input_fd);
    close_fd(&metadata_fd);
    close_fd(&output_pipe[0]); close_fd(&output_pipe[1]);
    close_fd(&diagnostic_pipe[0]); close_fd(&diagnostic_pipe[1]);
    if (actions_ready) (void)posix_spawn_file_actions_destroy(&actions);
    if (attributes_ready) (void)posix_spawnattr_destroy(&attributes);
    return ok;
}

int cm_process_run(const char *executable, const char *const *argv,
                   const unsigned char *input, size_t input_size,
                   const cm_process_limits *limits, cm_process_result *result)
{
    return run_process(executable, argv, input, input_size, NULL, 0, limits, result);
}

int cm_process_run_request(const char *executable, const char *const *argv,
                           const unsigned char *input, size_t input_size,
                           const unsigned char *metadata, size_t metadata_size,
                           const cm_process_limits *limits, cm_process_result *result)
{
    if (!metadata) {
        if (!result) return 0;
        memset(result, 0, sizeof(*result));
        return set_error(result, CM_PROCESS_INVALID, EINVAL, "request metadata is required");
    }
    return run_process(executable, argv, input, input_size, metadata, metadata_size, limits, result);
}
