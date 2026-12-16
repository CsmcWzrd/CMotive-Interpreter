/* Local-only SSH protocol fixture. Boost Software License 1.0.
 * Recognized command strings select fixed test behaviors; no command is
 * executed, no shell is started, and forwarding/SFTP requests are rejected. */
#define _POSIX_C_SOURCE 200809L
#include <libssh/libssh.h>
#include <libssh/server.h>
#include <libssh/callbacks.h>
#include <arpa/inet.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

typedef struct fixture {
    ssh_session session;
    ssh_channel channel;
    ssh_key client_key;
    int authenticated;
    int mode;
    int replied;
    int done;
    struct ssh_channel_callbacks_struct callbacks;
} fixture;

static int password_auth(ssh_session session, const char *user,
                         const char *password, void *userdata) {
    fixture *state = userdata;
    (void)session;
    if (!strcmp(user, "fixture") && !strcmp(password, "fixture-password")) {
        state->authenticated = 1;
        return SSH_AUTH_SUCCESS;
    }
    return SSH_AUTH_DENIED;
}
static int key_auth(ssh_session session, const char *user, ssh_key key,
                    char signature_state, void *userdata) {
    fixture *state = userdata;
    (void)session;
    if (strcmp(user, "fixture") || ssh_key_cmp(key, state->client_key, SSH_KEY_CMP_PUBLIC))
        return SSH_AUTH_DENIED;
    if (signature_state == SSH_PUBLICKEY_STATE_VALID) state->authenticated = 1;
    return (signature_state == SSH_PUBLICKEY_STATE_NONE ||
            signature_state == SSH_PUBLICKEY_STATE_VALID) ? SSH_AUTH_SUCCESS : SSH_AUTH_DENIED;
}
static int exec_request(ssh_session session, ssh_channel channel,
                        const char *command, void *userdata) {
    fixture *state = userdata;
    (void)session; (void)channel;
    if (!strcmp(command, "fixture")) state->mode = 1;
    else if (!strcmp(command, "echo")) state->mode = 2;
    else if (!strcmp(command, "stall")) state->mode = 3;
    else if (!strcmp(command, "signal")) state->mode = 4;
    else return 1;
    return 0;
}
static int data_received(ssh_session session, ssh_channel channel,
                         void *data, uint32_t length, int is_stderr, void *userdata) {
    fixture *state = userdata;
    (void)session;
    if (state->mode == 2 && !is_stderr && length <= 65536) {
        int count = ssh_channel_write(channel, data, length);
        return count > 0 ? count : 0;
    }
    return (int)length;
}
static void eof_received(ssh_session session, ssh_channel channel, void *userdata) {
    fixture *state = userdata;
    (void)session;
    if (state->mode == 2) {
        ssh_channel_request_send_exit_status(channel, 0);
        ssh_channel_send_eof(channel);
        ssh_channel_close(channel);
        /* Keep the SSH transport alive until the client consumes the EOF
         * and closes it. An immediate disconnect races the final packets. */
        state->replied = 1;
    }
}
static ssh_channel open_session(ssh_session session, void *userdata) {
    fixture *state = userdata;
    if (!state->authenticated || state->channel) return NULL;
    state->channel = ssh_channel_new(session);
    if (state->channel) ssh_set_channel_callbacks(state->channel, &state->callbacks);
    return state->channel;
}
static void run_session(ssh_session session, ssh_key client_key) {
    struct ssh_server_callbacks_struct server_callbacks;
    fixture state;
    ssh_event event;
    int rounds = 0;
    memset(&state, 0, sizeof(state));
    memset(&server_callbacks, 0, sizeof(server_callbacks));
    state.session = session; state.client_key = client_key;
    state.callbacks.userdata = &state;
    state.callbacks.channel_exec_request_function = exec_request;
    state.callbacks.channel_data_function = data_received;
    state.callbacks.channel_eof_function = eof_received;
    ssh_callbacks_init(&state.callbacks);
    server_callbacks.userdata = &state;
    server_callbacks.auth_password_function = password_auth;
    server_callbacks.auth_pubkey_function = key_auth;
    server_callbacks.channel_open_request_session_function = open_session;
    ssh_callbacks_init(&server_callbacks);
    ssh_set_server_callbacks(session, &server_callbacks);
    ssh_set_auth_methods(session, SSH_AUTH_METHOD_PASSWORD | SSH_AUTH_METHOD_PUBLICKEY);
    if (ssh_handle_key_exchange(session) != SSH_OK) { ssh_free(session); return; }
    event = ssh_event_new();
    if (!event) { ssh_disconnect(session); ssh_free(session); return; }
    ssh_event_add_session(event, session);
    while (ssh_is_connected(session) && !state.done && rounds++ < 200) {
        if (ssh_event_dopoll(event, 50) == SSH_ERROR) break;
        if (state.mode == 1 && !state.replied) {
            static const unsigned char bytes[] = {'A', 0, 'B', 255};
            state.replied = 1;
            ssh_channel_write(state.channel, bytes, sizeof(bytes));
            ssh_channel_write_stderr(state.channel, "err\n", 4);
            ssh_channel_request_send_exit_status(state.channel, 7);
            ssh_channel_send_eof(state.channel);
            ssh_channel_close(state.channel);
        }
        if (state.mode == 4 && !state.replied) {
            state.replied = 1;
            ssh_channel_request_send_exit_signal(state.channel, "TERM", 0, "", "");
            ssh_channel_send_eof(state.channel);
            ssh_channel_close(state.channel);
        }
    }
    ssh_event_remove_session(event, session);
    ssh_event_free(event);
    if (state.channel) ssh_channel_free(state.channel);
    ssh_disconnect(session);
    ssh_free(session);
}
static int write_known_hosts(const char *path, ssh_key key, int port) {
    char *encoded = NULL;
    FILE *file;
    int ok;
    if (ssh_pki_export_pubkey_base64(key, &encoded) != SSH_OK) return 0;
    file = fopen(path, "w");
    if (!file) { ssh_string_free_char(encoded); return 0; }
    ok = fprintf(file, "[127.0.0.1]:%d %s %s\n", port,
                 ssh_key_type_to_char(ssh_key_type(key)), encoded) > 0;
    if (fclose(file) != 0) ok = 0;
    ssh_string_free_char(encoded);
    return ok;
}
int main(int argc, char **argv) {
    ssh_bind listener;
    ssh_key server_key = NULL, wrong_key = NULL, client_key = NULL;
    struct sockaddr_in address;
    socklen_t address_size = sizeof(address);
    char path[4096];
    int port = 0, disabled = 0;
    if (argc != 2) return 2;
    umask(077);
    signal(SIGPIPE, SIG_IGN);
    signal(SIGCHLD, SIG_IGN);
    if (ssh_init() != SSH_OK ||
        ssh_pki_generate_key(SSH_KEYTYPE_ED25519, NULL, &server_key) != SSH_OK ||
        ssh_pki_generate_key(SSH_KEYTYPE_ED25519, NULL, &wrong_key) != SSH_OK ||
        ssh_pki_generate_key(SSH_KEYTYPE_ED25519, NULL, &client_key) != SSH_OK) return 3;
    listener = ssh_bind_new();
    if (!listener ||
        ssh_bind_options_set(listener, SSH_BIND_OPTIONS_PROCESS_CONFIG, &disabled) != SSH_OK ||
        ssh_bind_options_set(listener, SSH_BIND_OPTIONS_BINDADDR, "127.0.0.1") != SSH_OK ||
        ssh_bind_options_set(listener, SSH_BIND_OPTIONS_BINDPORT, &port) != SSH_OK ||
        ssh_bind_options_set(listener, SSH_BIND_OPTIONS_IMPORT_KEY, server_key) != SSH_OK ||
        ssh_bind_listen(listener) != SSH_OK ||
        getsockname(ssh_bind_get_fd(listener), (struct sockaddr *)&address, &address_size) != 0) return 4;
    port = ntohs(address.sin_port);
    snprintf(path, sizeof(path), "%s/known_hosts", argv[1]);
    if (!write_known_hosts(path, server_key, port)) return 5;
    snprintf(path, sizeof(path), "%s/wrong_hosts", argv[1]);
    if (!write_known_hosts(path, wrong_key, port)) return 5;
    snprintf(path, sizeof(path), "%s/client_key", argv[1]);
    if (ssh_pki_export_privkey_file(client_key, "fixture-key-pass", NULL, NULL, path) != SSH_OK) return 6;
    snprintf(path, sizeof(path), "%s/client_key.pem", argv[1]);
    if (ssh_pki_export_privkey_file_format(client_key, "fixture-key-pass", NULL, NULL,
                                           path, SSH_FILE_FORMAT_PEM) != SSH_OK) return 6;
    printf("%d\n", port); fflush(stdout);
    for (;;) {
        struct pollfd descriptor;
        ssh_session session;
        pid_t child;
        descriptor.fd = ssh_bind_get_fd(listener); descriptor.events = POLLIN; descriptor.revents = 0;
        if (poll(&descriptor, 1, 1000) < 0) { if (errno == EINTR) continue; break; }
        if (!(descriptor.revents & POLLIN)) continue;
        session = ssh_new();
        if (!session) break;
        if (ssh_bind_accept(listener, session) != SSH_OK) { ssh_free(session); continue; }
        child = fork();
        if (child == 0) {
            close(ssh_bind_get_fd(listener));
            alarm(15);
            run_session(session, client_key);
            _exit(0);
        }
        ssh_free(session);
        if (child < 0) break;
    }
    ssh_bind_free(listener);
    ssh_key_free(client_key); ssh_key_free(wrong_key); ssh_key_free(server_key);
    ssh_finalize();
    return 0;
}
