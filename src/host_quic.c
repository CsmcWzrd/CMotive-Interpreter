/* Native QUIC connections and streams. Boost Software License 1.0. */
#define _POSIX_C_SOURCE 200809L
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE 1
#endif
#include "tls_quic_internal.h"

#if defined(CMOTIVE_HAVE_NETWORK) && CMOTIVE_HAVE_NETWORK && !defined(_WIN32)
static const char cm_quic_listener_tag[] = "cmotive.quic.listener";
static const char cm_quic_connection_tag[] = "cmotive.quic.connection";
static const char cm_quic_stream_tag[] = "cmotive.quic.stream";

typedef struct cm_quic_object {
    SSL *ssl;
    cm_sec_config *config;
    struct cm_quic_object *parent;
    unsigned references;
    int fd;
    int kind; /* 1 listener, 2 connection, 3 stream */
} cm_quic_object;

static void cm_quic_release(void *pointer) {
    cm_quic_object *object = (cm_quic_object *)pointer;
    if (!object || --object->references) return;
    /* Descendants retain their parent; SSL streams are freed first, as the
     * OpenSSL ownership contract requires. Registry close order is arbitrary. */
    SSL_free(object->ssl);
    if (object->fd >= 0) close(object->fd);
    cm_sec_config_release(object->config);
    cm_quic_release(object->parent);
    free(object);
}

static cm_quic_object *cm_quic_allocate(int kind) {
    cm_quic_object *object = (cm_quic_object *)calloc(1, sizeof(*object));
    if (object) { object->references = 1; object->fd = -1; object->kind = kind; }
    else errno = ENOMEM;
    return object;
}

static int cm_quic_add(cm_host_context *context, cm_quic_object *object,
                        cm_host_value *result, char *error, size_t cap) {
    const char *tag = object->kind == 1 ? cm_quic_listener_tag :
        object->kind == 2 ? cm_quic_connection_tag : cm_quic_stream_tag;
    result->kind = CM_HOST_HANDLE;
    result->integer = cm_host_resource_add(context, tag, object, cm_quic_release, error, cap);
    if (!result->integer) { cm_quic_release(object); return 0; }
    return 1;
}

static SSL *cm_quic_network_ssl(cm_quic_object *object) {
    return object->kind == 3 ? object->parent->ssl : object->ssl;
}
static int cm_quic_network_fd(cm_quic_object *object) {
    while (object && object->fd < 0) object = object->parent;
    return object ? object->fd : -1;
}

/* Called only after an operation reported that it cannot progress. OpenSSL
 * controls the UDP readiness and retransmission timer; the application imposes
 * an additional finite monotonic deadline. No SSL call here is blocking. */
static int cm_quic_wait(cm_quic_object *object, int64_t deadline) {
    SSL *ssl = cm_quic_network_ssl(object);
    struct timeval timer;
    struct pollfd item;
    int infinite, status;
    int64_t left, timeout, tick;
    item.fd = cm_quic_network_fd(object);
    if (item.fd < 0) { errno = EBADF; return 0; }
    for (;;) {
        left = cm_sec_remaining(deadline);
        if (left <= 0) return 0;
        item.events = 0; item.revents = 0;
        if (SSL_net_read_desired(ssl)) item.events |= POLLIN;
        if (SSL_net_write_desired(ssl)) item.events |= POLLOUT;
        if (!SSL_get_event_timeout(ssl, &timer, &infinite)) { errno = EIO; return 0; }
        timeout = left;
        if (!infinite) {
            if (timer.tv_sec < 0 || timer.tv_usec < 0 || timer.tv_usec >= 1000000) {
                errno = EPROTO; return 0;
            }
            /* Bound before multiplication; OpenSSL's timer cannot expand the
             * application's finite deadline or overflow signed milliseconds. */
            if ((uint64_t)timer.tv_sec <= (uint64_t)left / 1000) {
                tick = (int64_t)timer.tv_sec * 1000;
                if (tick <= left - (timer.tv_usec + 999) / 1000)
                    timeout = tick + (timer.tv_usec + 999) / 1000;
            }
        }
        if (timeout < 0) timeout = 0;
        status = poll(&item, 1, (int)(timeout > INT_MAX ? INT_MAX : timeout));
        if (status < 0) { if (errno == EINTR) continue; return 0; }
        if (item.revents & POLLNVAL) { errno = EBADF; return 0; }
        if (cm_sec_remaining(deadline) <= 0) return 0;
        if (!SSL_handle_events(ssl)) { errno = EIO; return 0; }
        return 1;
    }
}

static int cm_quic_retry(cm_quic_object *object, int status, int64_t deadline) {
    int saved_errno = errno;
    int reason = SSL_get_error(object->ssl, status);
    if (reason == SSL_ERROR_WANT_READ || reason == SSL_ERROR_WANT_WRITE)
        return cm_quic_wait(object, deadline);
    if (reason == SSL_ERROR_ZERO_RETURN) { errno = 0; return 0; }
    errno = SSL_get_verify_result(cm_quic_network_ssl(object)) != X509_V_OK ? EACCES :
        reason == SSL_ERROR_SYSCALL && saved_errno ? saved_errno : EPROTO;
    return 0;
}

static int cm_quic_configure_connection(cm_quic_object *object) {
    if (!SSL_set_blocking_mode(object->ssl, 0) ||
        !SSL_set_default_stream_mode(object->ssl, SSL_DEFAULT_STREAM_MODE_NONE) ||
        !SSL_set_incoming_stream_policy(object->ssl, SSL_INCOMING_STREAM_POLICY_ACCEPT, 0)) {
        errno = EIO; return 0;
    }
    return 1;
}

static int cm_quic_handshake(cm_quic_object *object, int64_t deadline) {
    int status;
    for (;;) {
        ERR_clear_error(); errno = 0;
        status = SSL_do_handshake(object->ssl);
        if (status == 1) return cm_sec_check_alpn(object->ssl, object->config);
        if (!cm_quic_retry(object, status, deadline)) return 0;
    }
}

static int cm_quic_set_peer(SSL *ssl, const struct sockaddr_storage *address) {
    BIO_ADDR *peer = BIO_ADDR_new();
    int status = 0;
    if (!peer) { errno = ENOMEM; return 0; }
    if (address->ss_family == AF_INET) {
        const struct sockaddr_in *v4 = (const struct sockaddr_in *)address;
        status = BIO_ADDR_rawmake(peer, AF_INET, &v4->sin_addr, sizeof(v4->sin_addr), v4->sin_port);
    } else {
        const struct sockaddr_in6 *v6 = (const struct sockaddr_in6 *)address;
        status = BIO_ADDR_rawmake(peer, AF_INET6, &v6->sin6_addr, sizeof(v6->sin6_addr), v6->sin6_port);
    }
    if (status) status = SSL_set1_initial_peer_addr(ssl, peer);
    BIO_ADDR_free(peer);
    if (!status) errno = EIO;
    return status;
}

int cm_quic_call(cm_host_context *context, const char *operation, cm_host_value *a,
                 cm_host_value *result, char *error, size_t cap) {
    cm_quic_object *object, *child;
    struct sockaddr_storage address = {0};
    socklen_t address_length = 0;
    int64_t deadline = 0;
    int saved, status;
    size_t count;
    cm_host_set_error(context, 0);
    result->kind = CM_HOST_INTEGER; result->integer = 0;
    if (!strcmp(operation, "connect") || !strcmp(operation, "listen")) {
        int server = !strcmp(operation, "listen");
        if (!cm_sec_address((const char *)a[0].data, a[1].integer, server, &address, &address_length, error, cap)) return 0;
        if (!server && !cm_sec_deadline(a[5].integer, &deadline, error, cap)) return 0;
        object = cm_quic_allocate(server ? 1 : 2);
        if (!object) return cm_host_fail(error, cap, "QUIC object allocation failed");
        object->config = cm_sec_config_new(server, 1, (const char *)a[server ? 2 : 3].data,
                                            server ? (const char *)a[3].data : NULL,
                                            (const char *)a[4].data);
        if (!object->config) goto creation_failure;
        object->ssl = server ? SSL_new_listener(object->config->ssl, 0) : SSL_new(object->config->ssl);
        if (!object->ssl) { errno = EIO; goto creation_failure; }
        if (!server && !cm_sec_peer_name(object->ssl, (const char *)a[2].data)) goto creation_failure;
        object->fd = cm_sec_socket(address.ss_family, SOCK_DGRAM);
        if (object->fd < 0) goto creation_failure;
        if (server) {
            if (bind(object->fd, (struct sockaddr *)&address, address_length) < 0) goto creation_failure;
        } else if (connect(object->fd, (struct sockaddr *)&address, address_length) < 0) goto creation_failure;
        if (!SSL_set_fd(object->ssl, object->fd) || !SSL_set_blocking_mode(object->ssl, 0)) {
            errno = EIO; goto creation_failure;
        }
        if (server) {
            if (!SSL_listen(object->ssl)) { errno = EIO; goto creation_failure; }
        } else {
            if (!cm_quic_set_peer(object->ssl, &address) || !cm_quic_configure_connection(object)) goto creation_failure;
            SSL_set_connect_state(object->ssl);
            if (!cm_quic_handshake(object, deadline)) goto creation_failure;
        }
        return cm_quic_add(context, object, result, error, cap);
creation_failure:
        saved = errno; cm_quic_release(object);
        return cm_sec_io_failure(context, result, 1, saved);
    }
    if (!strcmp(operation, "listener_close"))
        return cm_host_resource_close(context, a[0].integer, cm_quic_listener_tag, error, cap);
    if (!strcmp(operation, "close"))
        return cm_host_resource_close(context, a[0].integer, cm_quic_connection_tag, error, cap);
    if (!strcmp(operation, "stream_close"))
        return cm_host_resource_close(context, a[0].integer, cm_quic_stream_tag, error, cap);
    if (!strcmp(operation, "local_port") || !strcmp(operation, "accept")) {
        object = (cm_quic_object *)cm_host_resource_get(context, a[0].integer, cm_quic_listener_tag, error, cap);
        if (!object) return 0;
        if (!strcmp(operation, "local_port")) {
            result->integer = cm_sec_port(object->fd);
            if (result->integer < 0) cm_host_set_error(context, errno);
            return 1;
        }
        if (!cm_sec_deadline(a[1].integer, &deadline, error, cap)) return 0;
        child = cm_quic_allocate(2);
        if (!child) return cm_host_fail(error, cap, "QUIC connection allocation failed");
        child->parent = object; object->references++;
        child->config = object->config; child->config->references++;
        for (;;) {
            ERR_clear_error(); errno = 0;
            child->ssl = SSL_accept_connection(object->ssl, SSL_ACCEPT_CONNECTION_NO_BLOCK);
            if (child->ssl) break;
            if (ERR_peek_error()) { errno = EPROTO; goto accept_failure; }
            if (!cm_quic_wait(object, deadline)) goto accept_failure;
        }
        if (!cm_quic_configure_connection(child) || !cm_quic_handshake(child, deadline)) goto accept_failure;
        return cm_quic_add(context, child, result, error, cap);
accept_failure:
        saved = errno; cm_quic_release(child);
        return cm_sec_io_failure(context, result, 1, saved);
    }
    if (!strcmp(operation, "read") || !strcmp(operation, "write") ||
        !strcmp(operation, "stream_finish") || !strcmp(operation, "stream_id")) {
        object = (cm_quic_object *)cm_host_resource_get(context, a[0].integer, cm_quic_stream_tag, error, cap);
        if (!object) return 0;
        if (!strcmp(operation, "stream_id")) { result->integer = (int64_t)SSL_get_stream_id(object->ssl); return 1; }
        if (!strcmp(operation, "stream_finish")) {
            ERR_clear_error();
            if (!SSL_stream_conclude(object->ssl, 0) || !SSL_handle_events(cm_quic_network_ssl(object)))
                return cm_sec_io_failure(context, result, 0, EPROTO);
            result->integer = 1; return 1;
        }
        if (!cm_sec_buffer(&a[1], a[2].integer, error, cap) ||
            !cm_sec_deadline(a[3].integer, &deadline, error, cap)) return 0;
        if (!a[2].integer) return 1;
        for (;;) {
            ERR_clear_error(); errno = 0; count = 0;
            status = !strcmp(operation, "read")
                ? SSL_read_ex(object->ssl, a[1].data, (size_t)a[2].integer, &count)
                : SSL_write_ex(object->ssl, a[1].data, (size_t)a[2].integer, &count);
            if (status == 1) { result->integer = (int64_t)count; return 1; }
            if (!cm_quic_retry(object, status, deadline)) {
                if (!errno && !strcmp(operation, "read")) return 1;
                return cm_sec_io_failure(context, result, 0, errno);
            }
        }
    }
    object = (cm_quic_object *)cm_host_resource_get(context, a[0].integer, cm_quic_connection_tag, error, cap);
    if (!object) return 0;
    if (!strcmp(operation, "alpn")) return cm_sec_return_alpn(object->ssl, result, error, cap);
    if (!strcmp(operation, "tick")) {
        if (!SSL_handle_events(object->ssl)) return cm_sec_io_failure(context, result, 0, EIO);
        result->integer = 1; return 1;
    }
    if (!strcmp(operation, "shutdown")) {
        if (!cm_sec_deadline(a[1].integer, &deadline, error, cap)) return 0;
        for (;;) {
            ERR_clear_error(); errno = 0;
            status = SSL_shutdown(object->ssl);
            if (status == 1) { result->integer = 1; return 1; }
            if (!status) { if (!cm_quic_wait(object, deadline)) break; }
            else if (!cm_quic_retry(object, status, deadline)) break;
        }
        return cm_sec_io_failure(context, result, 0, errno);
    }
    if (!strcmp(operation, "stream_open") || !strcmp(operation, "stream_accept")) {
        int opening = !strcmp(operation, "stream_open");
        uint64_t flags = SSL_STREAM_FLAG_NO_BLOCK;
        if (opening && (a[1].integer < 0 || a[1].integer > 1))
            return cm_host_fail(error, cap, "QUIC stream direction must be 0 (bidirectional) or 1 (unidirectional)");
        if (!cm_sec_deadline(a[opening ? 2 : 1].integer, &deadline, error, cap)) return 0;
        if (opening && a[1].integer) flags |= SSL_STREAM_FLAG_UNI;
        child = cm_quic_allocate(3);
        if (!child) return cm_host_fail(error, cap, "QUIC stream allocation failed");
        child->parent = object; object->references++;
        for (;;) {
            unsigned long ssl_error;
            ERR_clear_error(); errno = 0;
            child->ssl = opening ? SSL_new_stream(object->ssl, flags)
                : SSL_accept_stream(object->ssl, SSL_ACCEPT_STREAM_NO_BLOCK);
            if (child->ssl) break;
            ssl_error = ERR_peek_last_error();
            if (ssl_error && (!opening || ERR_GET_REASON(ssl_error) != SSL_R_STREAM_COUNT_LIMITED)) {
                errno = EPROTO; goto stream_failure;
            }
            ERR_clear_error();
            if (!cm_quic_wait(object, deadline)) goto stream_failure;
        }
        return cm_quic_add(context, child, result, error, cap);
stream_failure:
        saved = errno; cm_quic_release(child);
        return cm_sec_io_failure(context, result, 1, saved);
    }
    return cm_host_fail(error, cap, "unknown QUIC operation");
}
#else
int cm_quic_call(cm_host_context *context, const char *operation, cm_host_value *a,
                 cm_host_value *result, char *error, size_t cap) {
    (void)context; (void)operation; (void)a; (void)result;
    return cm_host_fail(error, cap, "QUIC transport is unavailable in this build/platform");
}
#endif
