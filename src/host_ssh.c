/* SSHv2 client adapter. Boost Software License 1.0.
 * libssh is an independently licensed, dynamically linked dependency.
 * No native pointer, descriptor, automatic credential or shell subprocess
 * crosses this interface. All calls enter after typed registry validation. */
#define _POSIX_C_SOURCE 200809L
#include "host_extensions.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>

#if defined(CMOTIVE_HAVE_NETWORK) && CMOTIVE_HAVE_NETWORK && !defined(_WIN32)
#include <libssh/libssh.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define CM_SSH_TIMEOUT_MAX 60000
#define CM_SSH_KEY_LIMIT 65536u
#define CM_SSH_KNOWN_HOSTS_LIMIT 1048576u
#define CM_SSH_TEXT_LIMIT 4096u
#define CM_SSH_SECRET_LIMIT 1024u
static const char session_tag[] = "cmotive.ssh.session.v1";
static const char channel_tag[] = "cmotive.ssh.channel.v1";

typedef struct cm_ssh_session {
    ssh_session native;
    unsigned references;
    int closed;
    int authenticated;
    int timeout_ms;
} cm_ssh_session;
typedef struct cm_ssh_channel {
    ssh_channel native;
    cm_ssh_session *session;
    int command_started;
} cm_ssh_channel;

static pthread_once_t ssh_once = PTHREAD_ONCE_INIT;
static int ssh_initialization = SSH_ERROR;
static void initialize_ssh(void) { ssh_initialization = ssh_init(); }
static const char *text_arg(const cm_host_value *v) {
    return v->data ? (const char *)v->data : "";
}
static int timeout_arg(int64_t value, char *error, size_t capacity) {
    if (value < 1 || value > CM_SSH_TIMEOUT_MAX)
        return cm_host_fail(error, capacity, "SSH timeout must be 1..60000 milliseconds");
    return 1;
}
static int bounded_text(const cm_host_value *v, size_t limit, int allow_empty,
                        const char *name, char *error, size_t capacity) {
    if (v->size > limit || (!allow_empty && !v->size))
        return cm_host_fail(error, capacity, "SSH %s is empty or exceeds its length limit", name);
    return 1;
}
static int64_t monotonic_ms(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}
static void disconnect_session(cm_ssh_session *session) {
    if (!session->closed) {
        /* libssh frees every native channel here. Surviving managed channels
         * must never dereference or free their former native pointers. */
        session->closed = 1;
        session->authenticated = 0;
        ssh_disconnect(session->native);
    }
}
static void release_session(cm_ssh_session *session) {
    if (--session->references == 0) {
        disconnect_session(session);
        ssh_free(session->native);
        free(session);
    }
}
static void destroy_session(void *object) {
    cm_ssh_session *session = (cm_ssh_session *)object;
    disconnect_session(session);
    release_session(session);
}
static void destroy_channel(void *object) {
    cm_ssh_channel *channel = (cm_ssh_channel *)object;
    if (!channel->session->closed && channel->native)
        ssh_channel_free(channel->native);
    release_session(channel->session);
    free(channel);
}
static cm_ssh_session *get_session(cm_host_context *context, int64_t id,
                                  char *error, size_t capacity) {
    cm_ssh_session *session = cm_host_resource_get(context, id, session_tag, error, capacity);
    if (session && session->closed) {
        cm_host_fail(error, capacity, "SSH session is closed after disconnect or timeout");
        return NULL;
    }
    return session;
}
static cm_ssh_channel *get_channel(cm_host_context *context, int64_t id,
                                  char *error, size_t capacity) {
    cm_ssh_channel *channel = cm_host_resource_get(context, id, channel_tag, error, capacity);
    if (channel && channel->session->closed) {
        cm_host_fail(error, capacity, "SSH channel's parent session is closed");
        return NULL;
    }
    return channel;
}
/* Poll only this session. Every retry invokes a nonblocking libssh operation
 * to process ready packets. A timeout invalidates pending protocol state. */
static int wait_session(cm_host_context *context, cm_ssh_session *session,
                        int64_t deadline) {
    struct pollfd descriptor;
    int flags, wait, rc;
    int64_t now;
    for (;;) {
        now = monotonic_ms();
        if (now < 0) { cm_host_set_error(context, EIO); disconnect_session(session); return 0; }
        if (now >= deadline) { cm_host_set_error(context, ETIMEDOUT); disconnect_session(session); return 0; }
        descriptor.fd = ssh_get_fd(session->native);
        if (descriptor.fd < 0) { cm_host_set_error(context, ENOTCONN); disconnect_session(session); return 0; }
        flags = ssh_get_poll_flags(session->native);
        descriptor.events = POLLIN;
        if (flags & SSH_WRITE_PENDING) descriptor.events |= POLLOUT;
        descriptor.revents = 0;
        wait = (int)(deadline - now);
        rc = poll(&descriptor, 1, wait);
        if (rc < 0 && errno == EINTR) continue;
        if (rc == 0) { cm_host_set_error(context, ETIMEDOUT); disconnect_session(session); return 0; }
        if (rc < 0 || (descriptor.revents & POLLNVAL)) {
            cm_host_set_error(context, rc < 0 ? errno : EBADF);
            disconnect_session(session);
            return 0;
        }
        /* Let libssh consume EOF/error so it can finish protocol processing. */
        return 1;
    }
}
static int64_t deadline_after(cm_host_context *context, int milliseconds) {
    int64_t now = monotonic_ms();
    if (now < 0) cm_host_set_error(context, EIO);
    return now < 0 ? -1 : now + milliseconds;
}
static int operation_failure(cm_host_context *context, cm_host_value *result, int code) {
    result->integer = result->kind == CM_HOST_HANDLE ? 0 : -1;
    cm_host_set_error(context, code);
    return 1;
}
static int numeric_host(const char *host) {
    unsigned char address[sizeof(struct in6_addr)];
    return inet_pton(AF_INET, host, address) == 1 ||
           inet_pton(AF_INET6, host, address) == 1;
}
static int connect_call(cm_host_context *context, cm_host_value *a,
                        cm_host_value *r, char *error, size_t capacity) {
    cm_ssh_session *session;
    int port, disabled = 0, enabled = 1, rc;
    int64_t deadline;
    struct stat trust_status;
    if (!numeric_host(text_arg(&a[0])))
        return cm_host_fail(error, capacity, "SSH endpoint must be a numeric IPv4 or IPv6 address; DNS resolution is not implemented");
    if (a[1].integer < 1 || a[1].integer > 65535)
        return cm_host_fail(error, capacity, "SSH port must be 1..65535");
    if (!bounded_text(&a[2], 255, 0, "username", error, capacity) ||
        !bounded_text(&a[3], CM_SSH_TEXT_LIMIT, 0, "known-hosts path", error, capacity) ||
        !timeout_arg(a[4].integer, error, capacity)) return 0;
    /* The explicit trust database is local configuration. Reject special
     * files and unexpectedly large databases before libssh opens it. */
    if (stat(text_arg(&a[3]), &trust_status) != 0 ||
        !S_ISREG(trust_status.st_mode) || trust_status.st_size <= 0 ||
        (uint64_t)trust_status.st_size > CM_SSH_KNOWN_HOSTS_LIMIT)
        return operation_failure(context, r, EACCES);
    pthread_once(&ssh_once, initialize_ssh);
    if (ssh_initialization != SSH_OK) return operation_failure(context, r, EIO);
    session = calloc(1, sizeof(*session));
    if (!session) return cm_host_fail(error, capacity, "out of memory creating SSH session");
    session->references = 1;
    session->timeout_ms = (int)a[4].integer;
    session->native = ssh_new();
    if (!session->native) { free(session); return cm_host_fail(error, capacity, "out of memory creating native SSH session"); }
    port = (int)a[1].integer;
    /* Do not consult user/system SSH configuration, agents, ProxyCommand,
     * default identity files, or unrelated global known-host entries. */
    if (ssh_options_set(session->native, SSH_OPTIONS_PROCESS_CONFIG, &disabled) != SSH_OK ||
        ssh_options_set(session->native, SSH_OPTIONS_HOST, text_arg(&a[0])) != SSH_OK ||
        ssh_options_set(session->native, SSH_OPTIONS_PORT, &port) != SSH_OK ||
        ssh_options_set(session->native, SSH_OPTIONS_USER, text_arg(&a[2])) != SSH_OK ||
        ssh_options_set(session->native, SSH_OPTIONS_KNOWNHOSTS, text_arg(&a[3])) != SSH_OK ||
        ssh_options_set(session->native, SSH_OPTIONS_GLOBAL_KNOWNHOSTS, "/dev/null") != SSH_OK ||
        ssh_options_set(session->native, SSH_OPTIONS_STRICTHOSTKEYCHECK, &enabled) != SSH_OK ||
        ssh_options_set(session->native, SSH_OPTIONS_NODELAY, &enabled) != SSH_OK) {
        destroy_session(session);
        return operation_failure(context, r, EINVAL);
    }
    ssh_set_blocking(session->native, 0);
    deadline = deadline_after(context, session->timeout_ms);
    if (deadline < 0) { destroy_session(session); return operation_failure(context, r, EIO); }
    do {
        rc = ssh_connect(session->native);
        if (rc == SSH_AGAIN && !wait_session(context, session, deadline)) {
            destroy_session(session);
            return 1;
        }
    } while (rc == SSH_AGAIN);
    if (rc != SSH_OK) { destroy_session(session); return operation_failure(context, r, ECONNREFUSED); }
    if (ssh_session_is_known_server(session->native) != SSH_KNOWN_HOSTS_OK) {
        destroy_session(session);
        return operation_failure(context, r, EACCES);
    }
    r->integer = cm_host_resource_add(context, session_tag, session, destroy_session, error, capacity);
    if (!r->integer) { destroy_session(session); return 0; }
    return 1;
}
/* Read private keys from a bounded regular file without a terminal callback.
 * O_NONBLOCK prevents named pipes/devices from making open() wait indefinitely. */
static int load_private_key(cm_host_context *context, const char *path,
                            const char *passphrase, ssh_key *key) {
    int descriptor, rc;
    struct stat status;
    size_t size, offset = 0;
    char *contents;
    ssize_t count;
    descriptor = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (descriptor < 0) { cm_host_set_error(context, errno); return 0; }
    if (fstat(descriptor, &status) != 0 || !S_ISREG(status.st_mode) ||
        status.st_size <= 0 || (uint64_t)status.st_size > CM_SSH_KEY_LIMIT) {
        close(descriptor); cm_host_set_error(context, EINVAL); return 0;
    }
    size = (size_t)status.st_size;
    contents = malloc(size + 1);
    if (!contents) { close(descriptor); cm_host_set_error(context, ENOMEM); return 0; }
    while (offset < size) {
        count = read(descriptor, contents + offset, size - offset);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) {
            memset(contents, 0, size); free(contents); close(descriptor);
            cm_host_set_error(context, EIO); return 0;
        }
        offset += (size_t)count;
    }
    close(descriptor);
    contents[size] = 0;
    if (memchr(contents, 0, size)) rc = SSH_ERROR;
    /* An explicit empty passphrase must stay non-NULL: libssh's PEM
     * fallback otherwise selects OpenSSL's interactive terminal callback. */
    else rc = ssh_pki_import_privkey_base64(contents, passphrase, NULL, NULL, key);
    /* A volatile wipe prevents optimized removal of this credential cleanup. */
    { volatile unsigned char *p = (volatile unsigned char *)contents; size_t n = size + 1; while (n--) *p++ = 0; }
    free(contents);
    if (rc != SSH_OK) { cm_host_set_error(context, EACCES); return 0; }
    return 1;
}
static int auth_call(cm_host_context *context, int key_auth, cm_host_value *a,
                     cm_host_value *r, char *error, size_t capacity) {
    cm_ssh_session *session = get_session(context, a[0].integer, error, capacity);
    ssh_key key = NULL;
    int rc;
    int64_t deadline;
    if (!session) return 0;
    if (!bounded_text(&a[1], key_auth ? CM_SSH_TEXT_LIMIT : CM_SSH_SECRET_LIMIT,
                      0, key_auth ? "key path" : "password", error, capacity)) return 0;
    if (key_auth && !bounded_text(&a[2], CM_SSH_SECRET_LIMIT, 1, "key passphrase", error, capacity)) return 0;
    if (session->authenticated) return cm_host_fail(error, capacity, "SSH session is already authenticated");
    r->integer = -1;
    if (key_auth && !load_private_key(context, text_arg(&a[1]), text_arg(&a[2]), &key)) return 1;
    deadline = deadline_after(context, session->timeout_ms);
    if (deadline < 0) { ssh_key_free(key); return 1; }
    do {
        rc = key_auth ? ssh_userauth_publickey(session->native, NULL, key)
                      : ssh_userauth_password(session->native, NULL, text_arg(&a[1]));
        if (rc == SSH_AUTH_AGAIN && !wait_session(context, session, deadline)) {
            ssh_key_free(key); return 1;
        }
    } while (rc == SSH_AUTH_AGAIN);
    ssh_key_free(key);
    if (rc != SSH_AUTH_SUCCESS) return operation_failure(context, r, EACCES);
    session->authenticated = 1;
    r->integer = 0;
    return 1;
}
static int open_channel_call(cm_host_context *context, cm_host_value *a,
                             cm_host_value *r, char *error, size_t capacity) {
    cm_ssh_session *session = get_session(context, a[0].integer, error, capacity);
    cm_ssh_channel *channel;
    int rc;
    int64_t deadline;
    if (!session || !timeout_arg(a[1].integer, error, capacity)) return 0;
    if (!session->authenticated) return cm_host_fail(error, capacity, "SSH channel requires authenticated session");
    channel = calloc(1, sizeof(*channel));
    if (!channel) return cm_host_fail(error, capacity, "out of memory creating SSH channel");
    channel->session = session;
    session->references++;
    channel->native = ssh_channel_new(session->native);
    if (!channel->native) { destroy_channel(channel); return cm_host_fail(error, capacity, "out of memory creating native SSH channel"); }
    deadline = deadline_after(context, (int)a[1].integer);
    if (deadline < 0) { destroy_channel(channel); return 1; }
    do {
        rc = ssh_channel_open_session(channel->native);
        if (rc == SSH_AGAIN && !wait_session(context, session, deadline)) {
            destroy_channel(channel); return 1;
        }
    } while (rc == SSH_AGAIN);
    if (rc != SSH_OK) { destroy_channel(channel); return operation_failure(context, r, EIO); }
    r->integer = cm_host_resource_add(context, channel_tag, channel, destroy_channel, error, capacity);
    if (!r->integer) { destroy_channel(channel); return 0; }
    return 1;
}
static int channel_call(cm_host_context *context, const char *operation,
                        cm_host_value *a, cm_host_value *r,
                        char *error, size_t capacity) {
    cm_ssh_channel *channel = get_channel(context, a[0].integer, error, capacity);
    cm_ssh_session *session;
    int rc, timeout = 0;
    size_t amount = 0;
    int64_t deadline;
    if (!channel) return 0;
    session = channel->session;
    if (!strcmp(operation, "eof")) { r->integer = ssh_channel_is_eof(channel->native); return 1; }
    if (!strcmp(operation, "exit_status")) {
        uint32_t status = 0;
        char *signal_name = NULL;
        rc = ssh_channel_get_exit_state(channel->native, &status, &signal_name, NULL);
        if (rc != SSH_OK) return operation_failure(context, r, rc == SSH_AGAIN ? EAGAIN : EIO);
        /* A remote exit-signal is not a successful numeric exit status. */
        if (signal_name) {
            ssh_string_free_char(signal_name);
            return operation_failure(context, r, EINTR);
        }
        r->integer = (int64_t)status; return 1;
    }
    if (!strcmp(operation, "exec")) {
        if (!bounded_text(&a[1], CM_SSH_TEXT_LIMIT, 0, "command", error, capacity) ||
            !timeout_arg(a[2].integer, error, capacity)) return 0;
        if (channel->command_started) return cm_host_fail(error, capacity, "SSH channel already has a command request");
        timeout = (int)a[2].integer;
    } else if (!strcmp(operation, "read") || !strcmp(operation, "write")) {
        if (a[2].integer < 0 || (uint64_t)a[2].integer > a[1].capacity ||
            (uint64_t)a[2].integer > CM_HOST_MAX_BUFFER)
            return cm_host_fail(error, capacity, "SSH byte count exceeds managed buffer bounds");
        amount = (size_t)a[2].integer;
        if (!strcmp(operation, "read")) {
            if (a[3].integer != 0 && a[3].integer != 1)
                return cm_host_fail(error, capacity, "SSH read stream must be stdout=0 or stderr=1");
            if (!timeout_arg(a[4].integer, error, capacity)) return 0;
            timeout = (int)a[4].integer;
        } else {
            if (!timeout_arg(a[3].integer, error, capacity)) return 0;
            timeout = (int)a[3].integer;
        }
        if (!amount) { r->integer = 0; return 1; }
    } else if (!strcmp(operation, "send_eof")) {
        if (!timeout_arg(a[1].integer, error, capacity)) return 0;
        timeout = (int)a[1].integer;
    } else return cm_host_fail(error, capacity, "unknown SSH channel operation");
    r->integer = -1;
    deadline = deadline_after(context, timeout);
    if (deadline < 0) return 1;
    for (;;) {
        if (!strcmp(operation, "exec")) rc = ssh_channel_request_exec(channel->native, text_arg(&a[1]));
        else if (!strcmp(operation, "send_eof")) rc = ssh_channel_send_eof(channel->native);
        else if (!strcmp(operation, "write")) rc = ssh_channel_write(channel->native, a[1].data, (uint32_t)amount);
        else {
            rc = ssh_channel_read_nonblocking(channel->native, a[1].data, (uint32_t)amount, (int)a[3].integer);
            if (rc == SSH_EOF || (rc == 0 && ssh_channel_is_eof(channel->native))) {
                a[1].size = 0; r->integer = 0; return 1;
            }
        }
        if (rc == SSH_ERROR) return operation_failure(context, r, EIO);
        if ((!strcmp(operation, "read") || !strcmp(operation, "write")) ? rc > 0 : rc == SSH_OK) {
            if (!strcmp(operation, "read")) a[1].size = (size_t)rc;
            if (!strcmp(operation, "exec")) channel->command_started = 1;
            r->integer = rc; return 1;
        }
        if (!wait_session(context, session, deadline)) return 1;
    }
}
#endif

int cm_ssh_call(cm_host_context *context, const char *operation,
                cm_host_value *a, cm_host_value *r, char *error, size_t capacity) {
    /* Empty owners must remain destructible even in a capability-disabled
     * build, including during unwinding of a failed network operation. */
    if ((!strcmp(operation, "close") || !strcmp(operation, "close_channel")) &&
        a[0].integer == 0) { r->integer = 0; return 1; }
#if defined(CMOTIVE_HAVE_NETWORK) && CMOTIVE_HAVE_NETWORK && !defined(_WIN32)
    if (!strcmp(operation, "available")) { r->integer = 1; return 1; }
    if (!strcmp(operation, "version")) {
        const char *version = ssh_version(0);
        return cm_host_return_string(r, version, strlen(version), error, capacity);
    }
    if (!strcmp(operation, "connect")) return connect_call(context, a, r, error, capacity);
    if (!strcmp(operation, "auth_password")) return auth_call(context, 0, a, r, error, capacity);
    if (!strcmp(operation, "auth_key")) return auth_call(context, 1, a, r, error, capacity);
    if (!strcmp(operation, "open_channel")) return open_channel_call(context, a, r, error, capacity);
    if (!strcmp(operation, "close")) {
        r->integer = 0;
        return cm_host_resource_close(context, a[0].integer, session_tag, error, capacity);
    }
    if (!strcmp(operation, "close_channel")) {
        r->integer = 0;
        return cm_host_resource_close(context, a[0].integer, channel_tag, error, capacity);
    }
    return channel_call(context, operation, a, r, error, capacity);
#else
    (void)context; (void)a;
    if (!strcmp(operation, "available")) { r->integer = 0; return 1; }
    return cm_host_fail(error, capacity, "SSH requires the compiled network dependency profile");
#endif
}
