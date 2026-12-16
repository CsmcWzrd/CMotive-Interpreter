/* Local TLS/QUIC wire, deadline and lifetime tests. Boost Software License 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "host_extensions.h"
#include <dirent.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <openssl/crypto.h>

static atomic_uint checks;
static const unsigned char payload[] = {'C', 0, 'M', 255, '\n'};
static const char *endpoint = "127.0.0.1";
static const char *peer_identity = "localhost";
static char certificate[4096], private_key[4096], ca_file[4096], wrong_ca[4096];
#define CHECK(condition) do { atomic_fetch_add(&checks, 1); if (!(condition)) { \
    fprintf(stderr, "TLS/QUIC test failed %s:%d: %s\n", __FILE__, __LINE__, #condition); exit(1); } } while (0)

static cm_host_value integer(int64_t value) { cm_host_value v = {0}; v.kind = CM_HOST_INTEGER; v.integer = value; return v; }
static cm_host_value handle(int64_t value) { cm_host_value v = integer(value); v.kind = CM_HOST_HANDLE; return v; }
static cm_host_value string(const char *value) {
    cm_host_value v = {0}; v.kind = CM_HOST_STRING; v.data = (unsigned char *)value;
    v.size = strlen(value); v.capacity = v.size + 1; return v;
}
static cm_host_value bytes(void *value, size_t length) {
    cm_host_value v = {0}; v.kind = CM_HOST_BYTES; v.data = value; v.size = v.capacity = length; return v;
}
static int64_t now_ms(void) { struct timespec t; CHECK(!clock_gettime(CLOCK_MONOTONIC, &t)); return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000; }
static int invoke(int quic, cm_host_context *context, const char *name, cm_host_value *args,
                   cm_host_value *result, char *error, size_t cap) {
    return quic ? cm_quic_call(context, name, args, result, error, cap)
                : cm_tls_call(context, name, args, result, error, cap);
}
static int64_t call(int quic, cm_host_context *context, const char *name, cm_host_value *args) {
    cm_host_value result = {0}; char error[512] = ""; int64_t value;
    if (!invoke(quic, context, name, args, &result, error, sizeof(error))) {
        fprintf(stderr, "%s %s rejected: %s\n", quic ? "QUIC" : "TLS", name, error); CHECK(0);
    }
    value = result.integer; cm_host_value_clear(&result); return value;
}
static void reject(int quic, cm_host_context *context, const char *name, cm_host_value *args) {
    cm_host_value result = {0}; char error[512] = "";
    CHECK(!invoke(quic, context, name, args, &result, error, sizeof(error)));
    CHECK(error[0]); cm_host_value_clear(&result);
}
static void equal_string(int quic, cm_host_context *context, const char *name, int64_t id, const char *expected) {
    cm_host_value result = {0}, args[] = {handle(id)}; char error[512] = "";
    CHECK(invoke(quic, context, name, args, &result, error, sizeof(error)));
    CHECK(result.kind == CM_HOST_STRING && result.data && !strcmp((char *)result.data, expected));
    cm_host_value_clear(&result);
}

typedef struct server_state {
    cm_host_context *context;
    int64_t listener;
    int quic, reject_handshake, close_parents, streams;
    pthread_barrier_t completed_io;
} server_state;

static void *serve(void *opaque) {
    server_state *state = opaque;
    cm_host_context *context = state->context;
    cm_host_value args[6];
    int64_t connection, stream, n;
    unsigned char received[32];
    int round;
    args[0] = handle(state->listener); args[1] = integer(state->reject_handshake ? 1000 : 10000);
    connection = call(state->quic, context, "accept", args);
    args[0] = handle(state->listener);
    CHECK(call(state->quic, context, "listener_close", args) == 0);
    if (state->reject_handshake) {
        if (connection) { args[0] = handle(connection); call(state->quic, context, "close", args); }
        return NULL;
    }
    CHECK(connection > 0);
    equal_string(state->quic, context, "alpn", connection, "cmotive-test");
    for (round = 0; round < state->streams; ++round) {
        int uni = state->quic && state->streams > 1 && round == state->streams - 1;
        size_t total = 0;
        stream = connection;
        if (state->quic) {
            args[0] = handle(connection); args[1] = integer(10000);
            stream = call(1, context, "stream_accept", args); CHECK(stream > 0);
            args[0] = handle(stream);
            CHECK((call(1, context, "stream_id", args) & 2) == (uni ? 2 : 0));
            if (state->close_parents) {
                args[0] = handle(connection); CHECK(call(1, context, "close", args) == 0);
            }
        }
        do {
            args[0] = handle(stream); args[1] = bytes(received + total, sizeof(received) - total);
            args[2] = integer((int64_t)(sizeof(received) - total)); args[3] = integer(10000);
            n = call(state->quic, context, "read", args); CHECK(n >= 0);
            total += (size_t)n; CHECK(total <= sizeof(payload));
        } while (state->quic ? n != 0 : total < sizeof(payload));
        CHECK(total == sizeof(payload) && !memcmp(received, payload, sizeof(payload)));
        args[0] = handle(stream); args[1] = bytes(received, total); args[2] = integer((int64_t)total); args[3] = integer(10000);
        if (uni) CHECK(call(1, context, "write", args) == -1);
        else CHECK(call(state->quic, context, "write", args) == (int64_t)total);
        if (state->quic) {
            args[0] = handle(stream);
            if (!uni) CHECK(call(1, context, "stream_finish", args) == 1);
            if (state->close_parents) {
                /* QUIC writes enqueue data. Prove both peers consumed it before
                 * releasing the last child, which intentionally closes the
                 * retained connection immediately rather than gracefully. */
                int barrier_result = pthread_barrier_wait(&state->completed_io);
                CHECK(barrier_result == 0 || barrier_result == PTHREAD_BARRIER_SERIAL_THREAD);
            }
            CHECK(call(1, context, "stream_close", args) == 0);
        }
    }
    if (!state->close_parents || !state->quic) {
        args[0] = handle(connection); args[1] = integer(3000);
        n = call(state->quic, context, "shutdown", args);
        CHECK(n == 1 || (state->quic && n == -1));
        args[0] = handle(connection); CHECK(call(state->quic, context, "close", args) == 0);
    }
    return NULL;
}

static int64_t make_listener(int quic, cm_host_context *context) {
    cm_host_value args[] = {string(endpoint), integer(0), string(certificate), string(private_key), string("cmotive-test")};
    int64_t id = call(quic, context, "listen", args); CHECK(id > 0); return id;
}

static void roundtrip(int quic, int close_parents, int streams) {
    cm_host_context *server = cm_host_create(NULL, NULL, NULL);
    cm_host_context *client = cm_host_create(NULL, NULL, NULL);
    server_state state = {0}; pthread_t thread;
    cm_host_value args[6]; int64_t port, connection, stream, n, started; int round;
    unsigned char received[32];
    CHECK(server && client);
    state.context = server; state.quic = quic; state.close_parents = close_parents; state.streams = streams;
    if (quic && close_parents) CHECK(!pthread_barrier_init(&state.completed_io, NULL, 2));
    state.listener = make_listener(quic, server);
    args[0] = handle(state.listener); port = call(quic, server, "local_port", args); CHECK(port > 0);
    reject(quic, client, "local_port", args); /* Cross-interpreter resource ID. */
    CHECK(!pthread_create(&thread, NULL, serve, &state));
    args[0] = string(endpoint); args[1] = integer(port); args[2] = string(peer_identity);
    args[3] = string(ca_file); args[4] = string("cmotive-test"); args[5] = integer(10000);
    connection = call(quic, client, "connect", args); CHECK(connection > 0);
    equal_string(quic, client, "alpn", connection, "cmotive-test");
    if (!quic) equal_string(0, client, "version", connection, "TLSv1.3");
    args[0] = handle(connection); reject(!quic, client, "close", args);
    for (round = 0; round < streams; ++round) {
        int uni = quic && streams > 1 && round == streams - 1;
        size_t total = 0;
        stream = connection;
        if (quic) {
            args[0] = handle(connection); args[1] = integer(uni); args[2] = integer(10000);
            stream = call(1, client, "stream_open", args); CHECK(stream > 0);
            args[0] = handle(stream); CHECK(call(1, client, "stream_id", args) >= 0);
            if (close_parents) { args[0] = handle(connection); CHECK(call(1, client, "close", args) == 0); }
        }
        if (!uni) {
            args[0] = handle(stream); args[1] = bytes(received, sizeof(received)); args[2] = integer(sizeof(received)); args[3] = integer(25);
            started = now_ms(); CHECK(call(quic, client, "read", args) == -1); CHECK(now_ms() - started < 2000);
        }
        args[0] = handle(stream); args[1] = bytes((void *)payload, sizeof(payload)); args[2] = integer(sizeof(payload) + 1); args[3] = integer(10000);
        reject(quic, client, "write", args); args[2] = integer(-1); reject(quic, client, "write", args);
        args[2] = integer(sizeof(payload)); args[3] = integer(0); reject(quic, client, "write", args);
        args[3] = integer(10000); CHECK(call(quic, client, "write", args) == (int64_t)sizeof(payload));
        if (quic) { args[0] = handle(stream); CHECK(call(1, client, "stream_finish", args) == 1); }
        if (!uni) {
            do {
                args[0] = handle(stream); args[1] = bytes(received + total, sizeof(received) - total);
                args[2] = integer((int64_t)(sizeof(received) - total)); args[3] = integer(10000);
                n = call(quic, client, "read", args); CHECK(n >= 0);
                total += (size_t)n; CHECK(total <= sizeof(payload));
            } while (quic ? n != 0 : total < sizeof(payload));
            CHECK(total == sizeof(payload) && !memcmp(received, payload, sizeof(payload)));
        }
        if (quic) {
            if (close_parents) {
                int barrier_result = pthread_barrier_wait(&state.completed_io);
                CHECK(barrier_result == 0 || barrier_result == PTHREAD_BARRIER_SERIAL_THREAD);
            }
            args[0] = handle(stream); CHECK(call(1, client, "stream_close", args) == 0);
            reject(1, client, "stream_close", args); /* Nonzero stale ID fails. */
        }
    }
    if (!close_parents || !quic) {
        args[0] = handle(connection); args[1] = integer(3000);
        n = call(quic, client, "shutdown", args); CHECK(n == 1 || (quic && n == -1));
        args[0] = handle(connection); CHECK(call(quic, client, "close", args) == 0);
        reject(quic, client, "close", args);
    }
    CHECK(!pthread_join(thread, NULL));
    if (quic && close_parents) CHECK(!pthread_barrier_destroy(&state.completed_io));
    cm_host_destroy(client); cm_host_destroy(server);
    printf("%s roundtrip address=%s identity=%s streams=%d parent-close=%d passed\n", quic ? "QUIC" : "TLS", endpoint, peer_identity, streams, close_parents);
}

static void rejected_identity(int quic, const char *name, const char *trust, const char *alpn) {
    cm_host_context *server = cm_host_create(NULL, NULL, NULL), *client = cm_host_create(NULL, NULL, NULL);
    server_state state = {0}; pthread_t thread; cm_host_value args[6]; int64_t port;
    CHECK(server && client); state.context = server; state.quic = quic; state.reject_handshake = 1;
    state.listener = make_listener(quic, server);
    args[0] = handle(state.listener); port = call(quic, server, "local_port", args);
    CHECK(!pthread_create(&thread, NULL, serve, &state));
    args[0] = string("127.0.0.1"); args[1] = integer(port); args[2] = string(name);
    args[3] = string(trust); args[4] = string(alpn); args[5] = integer(1000);
    CHECK(call(quic, client, "connect", args) == 0);
    CHECK(!pthread_join(thread, NULL)); cm_host_destroy(client); cm_host_destroy(server);
    printf("%s rejected identity/ALPN case passed\n", quic ? "QUIC" : "TLS");
}

static void invalid_and_deadline(int quic) {
    cm_host_context *context = cm_host_create(NULL, NULL, NULL);
    cm_host_value args[6]; int64_t listener, started;
    CHECK(context != NULL);
    args[0] = string("localhost"); args[1] = integer(0); args[2] = string(certificate); args[3] = string(private_key); args[4] = string("cmotive-test");
    reject(quic, context, "listen", args);
    args[0] = string("127.0.0.1"); args[1] = integer(65536); reject(quic, context, "listen", args);
    listener = make_listener(quic, context);
    args[0] = handle(listener); args[1] = integer(0); reject(quic, context, "accept", args);
    args[1] = integer(25); started = now_ms(); CHECK(call(quic, context, "accept", args) == 0); CHECK(now_ms() - started < 2000);
    args[0] = handle(listener); reject(quic, context, "close", args);
    CHECK(call(quic, context, "listener_close", args) == 0); reject(quic, context, "listener_close", args);
    args[0] = handle(0); CHECK(call(quic, context, "listener_close", args) == 0); CHECK(call(quic, context, "close", args) == 0);
    (void)make_listener(quic, context); /* Context teardown owns an unclosed listener. */
    cm_host_destroy(context);
}

static int count_descriptors(void) {
    DIR *directory = opendir("/proc/self/fd"); struct dirent *entry; int count = 0;
    if (!directory) return -1;
    while ((entry = readdir(directory)) != NULL) if (entry->d_name[0] != '.') ++count;
    closedir(directory); return count;
}

int main(int argc, char **argv) {
    int before, after, quic;
    CHECK(argc == 2 || argc == 3);
    CHECK(snprintf(certificate, sizeof(certificate), "%s/server.pem", argv[1]) < (int)sizeof(certificate));
    CHECK(snprintf(private_key, sizeof(private_key), "%s/server.key", argv[1]) < (int)sizeof(private_key));
    CHECK(snprintf(ca_file, sizeof(ca_file), "%s/ca.pem", argv[1]) < (int)sizeof(ca_file));
    CHECK(snprintf(wrong_ca, sizeof(wrong_ca), "%s/wrong-ca.pem", argv[1]) < (int)sizeof(wrong_ca));
    if (argc == 3) {
        server_state state = {0}; cm_host_value args[1]; int64_t port;
        CHECK(!strcmp(argv[2], "--serve-tls") || !strcmp(argv[2], "--serve-quic"));
        state.quic = !strcmp(argv[2], "--serve-quic"); state.streams = 1;
        state.context = cm_host_create(NULL, NULL, NULL); CHECK(state.context != NULL);
        state.listener = make_listener(state.quic, state.context);
        args[0] = handle(state.listener); port = call(state.quic, state.context, "local_port", args);
        printf("PORT %lld\n", (long long)port); fflush(stdout);
        serve(&state); cm_host_destroy(state.context);
        puts("SERVER_OK"); return 0;
    }
    printf("loaded %s\n", OpenSSL_version(OPENSSL_VERSION));
    before = count_descriptors();
    for (quic = 0; quic <= 1; ++quic) {
        invalid_and_deadline(quic);
        roundtrip(quic, 0, quic ? 3 : 1);
        if (quic) roundtrip(1, 1, 1);
        rejected_identity(quic, "incorrect.invalid", ca_file, "cmotive-test");
        rejected_identity(quic, "localhost", wrong_ca, "cmotive-test");
        rejected_identity(quic, "localhost", ca_file, "wrong-protocol");
    }
    endpoint = "::1"; peer_identity = "::1";
    roundtrip(0, 0, 1);
    roundtrip(1, 0, 1);
    after = count_descriptors();
    CHECK(before < 0 || after == before);
    printf("TLS/QUIC native checks passed: %u; descriptors before=%d after=%d\n", atomic_load(&checks), before, after);
    return 0;
}
