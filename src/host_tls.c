/* Verified TLS client/server transport. Boost Software License 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "tls_quic_internal.h"

#if defined(CMOTIVE_HAVE_NETWORK) && CMOTIVE_HAVE_NETWORK && !defined(_WIN32)
static const char cm_tls_connection_tag[] = "cmotive.tls.connection";
static const char cm_tls_listener_tag[] = "cmotive.tls.listener";

typedef struct cm_tls_connection {
    SSL *ssl;
    cm_sec_config *config;
    int fd;
} cm_tls_connection;
typedef struct cm_tls_listener {
    cm_sec_config *config;
    int fd;
} cm_tls_listener;

static void cm_tls_connection_free(void *pointer) {
    cm_tls_connection *connection = (cm_tls_connection *)pointer;
    if (!connection) return;
    SSL_free(connection->ssl);
    if (connection->fd >= 0) close(connection->fd);
    cm_sec_config_release(connection->config);
    free(connection);
}
static void cm_tls_listener_free(void *pointer) {
    cm_tls_listener *listener = (cm_tls_listener *)pointer;
    if (!listener) return;
    if (listener->fd >= 0) close(listener->fd);
    cm_sec_config_release(listener->config);
    free(listener);
}

static int cm_tls_retry(cm_tls_connection *connection, int status, int64_t deadline) {
    int saved_errno = errno;
    int reason = SSL_get_error(connection->ssl, status);
    if (reason == SSL_ERROR_WANT_READ) return cm_sec_wait(connection->fd, POLLIN, deadline);
    if (reason == SSL_ERROR_WANT_WRITE) return cm_sec_wait(connection->fd, POLLOUT, deadline);
    if (reason == SSL_ERROR_ZERO_RETURN) { errno = 0; return 0; }
    errno = SSL_get_verify_result(connection->ssl) != X509_V_OK ? EACCES :
        reason == SSL_ERROR_SYSCALL && saved_errno ? saved_errno : EPROTO;
    return 0;
}
static int cm_tls_handshake(cm_tls_connection *connection, int64_t deadline) {
    int status;
    cm_sec_sigpipe_guard guard;
    for (;;) {
        ERR_clear_error(); errno = 0;
        if (!cm_sec_sigpipe_begin(&guard)) return 0;
        status = SSL_do_handshake(connection->ssl);
        cm_sec_sigpipe_end(&guard);
        if (status == 1) return cm_sec_check_alpn(connection->ssl, connection->config);
        if (!cm_tls_retry(connection, status, deadline)) return 0;
    }
}

static int cm_tls_add(cm_host_context *context, cm_tls_connection *connection,
                       cm_host_value *result, char *error, size_t cap) {
    result->kind = CM_HOST_HANDLE;
    result->integer = cm_host_resource_add(context, cm_tls_connection_tag, connection,
                                            cm_tls_connection_free, error, cap);
    if (!result->integer) { cm_tls_connection_free(connection); return 0; }
    return 1;
}

int cm_tls_call(cm_host_context *context, const char *operation, cm_host_value *a,
                cm_host_value *result, char *error, size_t cap) {
    cm_tls_connection *connection;
    cm_tls_listener *listener;
    struct sockaddr_storage address = {0};
    socklen_t address_length = 0;
    int64_t deadline = 0;
    int saved, status;
    size_t count;
    cm_sec_sigpipe_guard guard;
    cm_host_set_error(context, 0);
    result->kind = CM_HOST_INTEGER;
    result->integer = 0;
    if (!strcmp(operation, "connect")) {
        if (!cm_sec_address((const char *)a[0].data, a[1].integer, 0, &address, &address_length, error, cap) ||
            !cm_sec_deadline(a[5].integer, &deadline, error, cap)) return 0;
        connection = (cm_tls_connection *)calloc(1, sizeof(*connection));
        if (!connection) return cm_host_fail(error, cap, "TLS connection allocation failed");
        connection->fd = -1;
        connection->config = cm_sec_config_new(0, 0, (const char *)a[3].data, NULL, (const char *)a[4].data);
        if (!connection->config) goto connect_failure;
        connection->ssl = SSL_new(connection->config->ssl);
        if (!connection->ssl || !cm_sec_peer_name(connection->ssl, (const char *)a[2].data)) goto connect_failure;
        connection->fd = cm_sec_socket(address.ss_family, SOCK_STREAM);
        if (connection->fd < 0) goto connect_failure;
        status = connect(connection->fd, (struct sockaddr *)&address, address_length);
        if (status < 0) {
            int socket_error;
            socklen_t socket_error_length = sizeof(socket_error);
            if (errno != EINPROGRESS || !cm_sec_wait(connection->fd, POLLOUT, deadline) ||
                getsockopt(connection->fd, SOL_SOCKET, SO_ERROR, &socket_error, &socket_error_length) < 0)
                goto connect_failure;
            if (socket_error) { errno = socket_error; goto connect_failure; }
        }
        if (SSL_set_fd(connection->ssl, connection->fd) != 1) { errno = EIO; goto connect_failure; }
        SSL_set_connect_state(connection->ssl);
        if (!cm_tls_handshake(connection, deadline)) goto connect_failure;
        return cm_tls_add(context, connection, result, error, cap);
connect_failure:
        saved = errno; cm_tls_connection_free(connection);
        return cm_sec_io_failure(context, result, 1, saved);
    }
    if (!strcmp(operation, "listen")) {
        int reuse = 1;
        if (!cm_sec_address((const char *)a[0].data, a[1].integer, 1, &address, &address_length, error, cap)) return 0;
        listener = (cm_tls_listener *)calloc(1, sizeof(*listener));
        if (!listener) return cm_host_fail(error, cap, "TLS listener allocation failed");
        listener->fd = -1;
        listener->config = cm_sec_config_new(1, 0, (const char *)a[2].data, (const char *)a[3].data, (const char *)a[4].data);
        if (!listener->config) goto listen_failure;
        listener->fd = cm_sec_socket(address.ss_family, SOCK_STREAM);
        if (listener->fd < 0) goto listen_failure;
        (void)setsockopt(listener->fd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));
        if (bind(listener->fd, (struct sockaddr *)&address, address_length) < 0 || listen(listener->fd, 64) < 0)
            goto listen_failure;
        result->kind = CM_HOST_HANDLE;
        result->integer = cm_host_resource_add(context, cm_tls_listener_tag, listener, cm_tls_listener_free, error, cap);
        if (!result->integer) { cm_tls_listener_free(listener); return 0; }
        return 1;
listen_failure:
        saved = errno; cm_tls_listener_free(listener);
        return cm_sec_io_failure(context, result, 1, saved);
    }
    if (!strcmp(operation, "listener_close"))
        return cm_host_resource_close(context, a[0].integer, cm_tls_listener_tag, error, cap);
    if (!strcmp(operation, "close"))
        return cm_host_resource_close(context, a[0].integer, cm_tls_connection_tag, error, cap);
    if (!strcmp(operation, "local_port") || !strcmp(operation, "accept")) {
        listener = (cm_tls_listener *)cm_host_resource_get(context, a[0].integer, cm_tls_listener_tag, error, cap);
        if (!listener) return 0;
        if (!strcmp(operation, "local_port")) {
            result->integer = cm_sec_port(listener->fd);
            if (result->integer < 0) cm_host_set_error(context, errno);
            return 1;
        }
        if (!cm_sec_deadline(a[1].integer, &deadline, error, cap)) return 0;
        connection = (cm_tls_connection *)calloc(1, sizeof(*connection));
        if (!connection) return cm_host_fail(error, cap, "TLS accepted connection allocation failed");
        connection->fd = -1;
        for (;;) {
            connection->fd = accept(listener->fd, NULL, NULL);
            if (connection->fd >= 0) break;
            if (errno == EINTR) continue;
            if ((errno != EAGAIN && errno != EWOULDBLOCK) || !cm_sec_wait(listener->fd, POLLIN, deadline))
                goto accept_failure;
        }
        status = fcntl(connection->fd, F_GETFL, 0);
        if (status < 0 || fcntl(connection->fd, F_SETFL, status | O_NONBLOCK) < 0 ||
            fcntl(connection->fd, F_SETFD, FD_CLOEXEC) < 0) goto accept_failure;
        connection->config = listener->config;
        connection->config->references++;
        connection->ssl = SSL_new(connection->config->ssl);
        if (!connection->ssl || SSL_set_fd(connection->ssl, connection->fd) != 1) { errno = EIO; goto accept_failure; }
        SSL_set_accept_state(connection->ssl);
        if (!cm_tls_handshake(connection, deadline)) goto accept_failure;
        return cm_tls_add(context, connection, result, error, cap);
accept_failure:
        saved = errno; cm_tls_connection_free(connection);
        return cm_sec_io_failure(context, result, 1, saved);
    }
    connection = (cm_tls_connection *)cm_host_resource_get(context, a[0].integer, cm_tls_connection_tag, error, cap);
    if (!connection) return 0;
    if (!strcmp(operation, "version")) {
        const char *version = SSL_get_version(connection->ssl);
        return cm_host_return_string(result, version, strlen(version), error, cap);
    }
    if (!strcmp(operation, "alpn")) return cm_sec_return_alpn(connection->ssl, result, error, cap);
    if (!strcmp(operation, "shutdown")) {
        if (!cm_sec_deadline(a[1].integer, &deadline, error, cap)) return 0;
        for (;;) {
            ERR_clear_error(); errno = 0;
            if (!cm_sec_sigpipe_begin(&guard)) break;
            status = SSL_shutdown(connection->ssl);
            cm_sec_sigpipe_end(&guard);
            if (status == 1) { result->integer = 1; return 1; }
            if (!status) {
                if (!cm_sec_wait(connection->fd, POLLIN, deadline)) break;
            } else if (!cm_tls_retry(connection, status, deadline)) break;
        }
        return cm_sec_io_failure(context, result, 0, errno);
    }
    if (strcmp(operation, "read") && strcmp(operation, "write"))
        return cm_host_fail(error, cap, "unknown TLS operation");
    if (!cm_sec_buffer(&a[1], a[2].integer, error, cap) ||
        !cm_sec_deadline(a[3].integer, &deadline, error, cap)) return 0;
    if (!a[2].integer) return 1;
    for (;;) {
        ERR_clear_error(); errno = 0; count = 0;
        if (!cm_sec_sigpipe_begin(&guard)) return cm_sec_io_failure(context, result, 0, errno);
        status = !strcmp(operation, "read")
            ? SSL_read_ex(connection->ssl, a[1].data, (size_t)a[2].integer, &count)
            : SSL_write_ex(connection->ssl, a[1].data, (size_t)a[2].integer, &count);
        cm_sec_sigpipe_end(&guard);
        if (status == 1) { result->integer = (int64_t)count; return 1; }
        if (!cm_tls_retry(connection, status, deadline)) {
            if (!errno && !strcmp(operation, "read")) return 1;
            return cm_sec_io_failure(context, result, 0, errno);
        }
    }
}
#else
int cm_tls_call(cm_host_context *context, const char *operation, cm_host_value *a,
                cm_host_value *result, char *error, size_t cap) {
    (void)context; (void)operation; (void)a; (void)result;
    return cm_host_fail(error, cap, "TLS transport is unavailable in this build/platform");
}
#endif
