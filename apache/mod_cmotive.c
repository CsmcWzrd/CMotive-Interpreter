/* Apache 2.4 CMotive handler. Boost Software License 1.0.
 * Every request owns a separate interpreter process. Threaded httpd workers
 * share no Parrot interpreter, application handles, stdio, cwd or environment.
 */
#include "httpd.h"
#include "http_config.h"
#include "http_log.h"
#include "http_protocol.h"
#include "http_request.h"
#include "apr_strings.h"
#include "apr_tables.h"
#include "cmotive_process.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#define CM_DEFAULT_REQUEST (1024u * 1024u)
#define CM_DEFAULT_RESPONSE (1024u * 1024u)
#define CM_DEFAULT_DIAGNOSTICS 65536u
#define CM_METADATA_LIMIT 65536u
#define CM_HEADER_LIMIT 16384u

module AP_MODULE_DECLARE_DATA cmotive_module;

typedef struct cm_config {
    const char *executable;
    unsigned timeout_ms;
    apr_size_t request_limit, response_limit, diagnostic_limit;
} cm_config;

static void *create_config(apr_pool_t *pool, server_rec *server)
{
    (void)server;
    return apr_pcalloc(pool, sizeof(cm_config));
}

static void *merge_config(apr_pool_t *pool, void *base, void *added)
{
    cm_config *left = base, *right = added, *merged = apr_pcalloc(pool, sizeof(*merged));
    merged->executable = right->executable ? right->executable : left->executable;
    merged->timeout_ms = right->timeout_ms ? right->timeout_ms : left->timeout_ms;
    merged->request_limit = right->request_limit ? right->request_limit : left->request_limit;
    merged->response_limit = right->response_limit ? right->response_limit : left->response_limit;
    merged->diagnostic_limit = right->diagnostic_limit ? right->diagnostic_limit : left->diagnostic_limit;
    return merged;
}

static const char *set_executable(cmd_parms *command, void *unused, const char *value)
{
    cm_config *config = ap_get_module_config(command->server->module_config, &cmotive_module);
    apr_finfo_t info;
    (void)unused;
    if (value[0] != '/' || apr_stat(&info, value, APR_FINFO_TYPE, command->pool) != APR_SUCCESS ||
        info.filetype != APR_REG)
        return "CMotiveExecutable must name an existing absolute regular-file path";
    config->executable = apr_pstrdup(command->pool, value);
    return NULL;
}

static const char *set_limit(cmd_parms *command, void *unused, const char *text)
{
    cm_config *config = ap_get_module_config(command->server->module_config, &cmotive_module);
    char *end = NULL;
    unsigned long value, maximum = 16u * 1024u * 1024u;
    const char *name = command->cmd->name;
    (void)unused;
    if (!strcmp(name, "CMotiveTimeout")) maximum = 300000;
    if (!strcmp(name, "CMotiveMaxDiagnosticBytes")) maximum = 1048576;
    errno = 0; value = strtoul(text, &end, 10);
    if (!*text || *text < '0' || *text > '9' || *end || errno || value < 1 || value > maximum)
        return apr_psprintf(command->pool, "%s requires an integer from 1 to %lu", name, maximum);
    if (!strcmp(name, "CMotiveTimeout")) config->timeout_ms = (unsigned)value;
    else if (!strcmp(name, "CMotiveMaxRequestBytes")) config->request_limit = value;
    else if (!strcmp(name, "CMotiveMaxResponseBytes")) config->response_limit = value;
    else config->diagnostic_limit = value;
    return NULL;
}

static const command_rec directives[] = {
    AP_INIT_TAKE1("CMotiveExecutable", set_executable, NULL, RSRC_CONF, "Absolute CMotive runtime path"),
    AP_INIT_TAKE1("CMotiveTimeout", set_limit, NULL, RSRC_CONF, "Interpreter execution deadline in milliseconds"),
    AP_INIT_TAKE1("CMotiveMaxRequestBytes", set_limit, NULL, RSRC_CONF, "Maximum request body bytes"),
    AP_INIT_TAKE1("CMotiveMaxResponseBytes", set_limit, NULL, RSRC_CONF, "Maximum response headers and body bytes"),
    AP_INIT_TAKE1("CMotiveMaxDiagnosticBytes", set_limit, NULL, RSRC_CONF, "Maximum captured interpreter diagnostics"),
    { NULL }
};

typedef struct json_buffer { char *bytes; size_t used; int failed, invalid_utf8; } json_buffer;

static void json_append(json_buffer *buffer, const char *text)
{
    size_t length = strlen(text);
    if (buffer->failed || length > CM_METADATA_LIMIT - 1 - buffer->used) {
        buffer->failed = 1; return;
    }
    memcpy(buffer->bytes + buffer->used, text, length + 1);
    buffer->used += length;
}

static int continuation(unsigned char c) { return c >= 0x80 && c <= 0xbf; }

/* A valid scalar keeps its original UTF-8 JSON representation. The tests on
 * earlier bytes short-circuit before any access beyond the string's NUL. */
static unsigned utf8_tail(unsigned char first, const unsigned char *tail)
{
    if (first >= 0xc2 && first <= 0xdf && continuation(tail[0])) return 1;
    if (first >= 0xe0 && first <= 0xef && continuation(tail[0]) &&
        (first != 0xe0 || tail[0] >= 0xa0) && (first != 0xed || tail[0] < 0xa0) &&
        continuation(tail[1])) return 2;
    if (first >= 0xf0 && first <= 0xf4 && continuation(tail[0]) &&
        (first != 0xf0 || tail[0] >= 0x90) && (first != 0xf4 || tail[0] < 0x90) &&
        continuation(tail[1]) && continuation(tail[2])) return 3;
    return 0;
}

static void json_string(json_buffer *buffer, const char *text)
{
    const unsigned char *cursor = (const unsigned char *)(text ? text : "");
    json_append(buffer, "\"");
    while (*cursor && !buffer->failed) {
        char encoded[7];
        unsigned char c = *cursor++;
        if (c == '\\' || c == '"') {
            encoded[0] = '\\'; encoded[1] = (char)c; encoded[2] = 0;
        } else if (c >= 128) {
            unsigned remaining = utf8_tail(c, cursor);
            if (remaining) {
                encoded[0] = (char)c;
                memcpy(encoded + 1, cursor, remaining);
                encoded[remaining + 1] = 0;
                cursor += remaining;
            } else {
                buffer->invalid_utf8 = 1;
                (void)snprintf(encoded, sizeof(encoded), "\\u%04x", c);
            }
        } else if (c < 32 || c == 127) {
            (void)snprintf(encoded, sizeof(encoded), "\\u%04x", c);
        } else { encoded[0] = (char)c; encoded[1] = 0; }
        json_append(buffer, encoded);
    }
    json_append(buffer, "\"");
}

static const char *metadata(request_rec *request, apr_size_t body_size)
{
    json_buffer buffer = { apr_palloc(request->pool, CM_METADATA_LIMIT), 0, 0, 0 };
    const apr_array_header_t *array = apr_table_elts(request->headers_in);
    const apr_table_entry_t *entries = (const apr_table_entry_t *)array->elts;
    char length[32];
    int i;
    buffer.bytes[0] = 0;
    json_append(&buffer, "{\"version\":1,\"method\":"); json_string(&buffer, request->method);
    json_append(&buffer, ",\"uri\":"); json_string(&buffer, request->uri);
    json_append(&buffer, ",\"query\":"); json_string(&buffer, request->args);
    json_append(&buffer, ",\"remote_address\":"); json_string(&buffer, request->useragent_ip);
    json_append(&buffer, ",\"remote_user\":"); json_string(&buffer, request->user);
    json_append(&buffer, ",\"body_bytes\":");
    (void)snprintf(length, sizeof(length), "%lu", (unsigned long)body_size); json_append(&buffer, length);
    json_append(&buffer, ",\"headers\":[");
    for (i = 0; i < array->nelts && !buffer.failed; ++i) {
        if (i) json_append(&buffer, ",");
        json_append(&buffer, "["); json_string(&buffer, entries[i].key);
        json_append(&buffer, ","); json_string(&buffer, entries[i].val); json_append(&buffer, "]");
    }
    json_append(&buffer, buffer.invalid_utf8 ? "],\"invalid_utf8_octets\":true}" :
                                            "],\"invalid_utf8_octets\":false}");
    return buffer.failed ? NULL : buffer.bytes;
}

static void log_result(request_rec *request, const cm_process_result *result, int level)
{
    char *escaped = apr_palloc(request->pool, result->diagnostic_size * 4 + 1);
    size_t i, written = 0;
    for (i = 0; i < result->diagnostic_size; ++i) {
        unsigned char c = result->diagnostics[i];
        if (c < 32 || c >= 127 || c == '\\') {
            (void)snprintf(escaped + written, 5, "\\x%02x", c); written += 4;
        } else escaped[written++] = (char)c;
    }
    escaped[written] = 0;
    ap_log_rerror(APLOG_MARK, level, 0, request,
                  "CMotive worker=%ld status=%s exit=%d signal=%d errno=%d: %s%s%s",
                  result->worker_pid, cm_process_status_name(result->status),
                  result->exit_code, result->signal_number, result->system_error,
                  result->error, written ? "; diagnostics=" : "", escaped);
}

static int token_character(unsigned char value)
{
    return (value >= 'a' && value <= 'z') || (value >= 'A' && value <= 'Z') ||
           (value >= '0' && value <= '9') || (value && strchr("!#$%&'*+-.^_`|~", value));
}

static int forbidden_header(const char *name)
{
    static const char *names[] = {"Connection", "Keep-Alive", "Proxy-Authenticate",
        "Proxy-Authorization", "TE", "Trailer", "Transfer-Encoding", "Upgrade", "Content-Length"};
    size_t i;
    for (i = 0; i < sizeof(names)/sizeof(names[0]); ++i)
        if (!strcasecmp(name, names[i])) return 1;
    return 0;
}

static int send_response(request_rec *request, const cm_process_result *result)
{
    size_t position = 0, body = 0, fields = 0;
    int status = HTTP_OK, have_status = 0, have_type = 0, headers_finished = 0;
    apr_table_t *headers = apr_table_make(request->pool, 16);
    const char *content_type = "application/octet-stream";
    while (position < result->output_size && position < CM_HEADER_LIMIT) {
        size_t start = position, end, colon, i;
        char *name, *value;
        while (position < result->output_size && result->output[position] != '\n' && position < CM_HEADER_LIMIT)
            ++position;
        if (position >= result->output_size || position >= CM_HEADER_LIMIT) break;
        end = position++;
        if (end > start && result->output[end-1] == '\r') --end;
        if (end == start) { body = position; headers_finished = 1; break; }
        if (++fields > 64) break;
        colon = start;
        while (colon < end && result->output[colon] != ':') {
            if (!token_character(result->output[colon])) return HTTP_BAD_GATEWAY;
            ++colon;
        }
        if (colon == start || colon == end) return HTTP_BAD_GATEWAY;
        name = apr_pstrndup(request->pool, (const char *)result->output + start, colon - start);
        ++colon;
        while (colon < end && (result->output[colon] == ' ' || result->output[colon] == '\t')) ++colon;
        while (end > colon && (result->output[end-1] == ' ' || result->output[end-1] == '\t')) --end;
        for (i = colon; i < end; ++i)
            if ((result->output[i] < 32 && result->output[i] != '\t') || result->output[i] == 127)
                return HTTP_BAD_GATEWAY;
        value = apr_pstrndup(request->pool, (const char *)result->output + colon, end - colon);
        if (!strcasecmp(name, "Status")) {
            if (have_status++ || end - colon < 3 || value[0] < '2' || value[0] > '5' ||
                value[1] < '0' || value[1] > '9' || value[2] < '0' || value[2] > '9' ||
                (value[3] && value[3] != ' ')) return HTTP_BAD_GATEWAY;
            status = (value[0]-'0')*100+(value[1]-'0')*10+value[2]-'0';
        } else if (!strcasecmp(name, "Content-Type")) {
            if (have_type++ || !*value) return HTTP_BAD_GATEWAY;
            content_type = value;
        } else {
            if (forbidden_header(name)) return HTTP_BAD_GATEWAY;
            apr_table_addn(headers, name, value);
        }
    }
    if (!headers_finished || ((status == HTTP_NO_CONTENT || status == HTTP_NOT_MODIFIED) &&
                              result->output_size != body)) return HTTP_BAD_GATEWAY;
    request->status = status;
    ap_set_content_type(request, content_type);
    request->headers_out = apr_table_overlay(request->pool, headers, request->headers_out);
    ap_set_content_length(request, (apr_off_t)(result->output_size - body));
    if (!request->header_only && result->output_size > body &&
        ap_rwrite(result->output + body, (int)(result->output_size - body), request) < 0)
        return DONE;
    return OK;
}

static int handler(request_rec *request)
{
    cm_config *config;
    cm_process_limits limits;
    cm_process_result result;
    apr_size_t maximum, count = 0;
    unsigned char *body;
    const char *request_metadata, *arguments[5];
    size_t path_length;
    int status;
    long received;
    if (!request->handler || strcmp(request->handler, "cmotive-handler")) return DECLINED;
    if (!strcmp(request->method, "TRACE") || !strcmp(request->method, "CONNECT")) return HTTP_METHOD_NOT_ALLOWED;
    config = ap_get_module_config(request->server->module_config, &cmotive_module);
    if (!config->executable) {
        ap_log_rerror(APLOG_MARK, APLOG_ERR, 0, request, "CMotiveExecutable is not configured");
        return HTTP_SERVICE_UNAVAILABLE;
    }
    if (!request->filename || request->finfo.filetype != APR_REG) return HTTP_NOT_FOUND;
    path_length = strlen(request->filename);
    if (path_length < 4 || strcmp(request->filename + path_length - 4, ".exz")) return HTTP_NOT_FOUND;
    maximum = config->request_limit ? config->request_limit : CM_DEFAULT_REQUEST;
    status = ap_setup_client_block(request, REQUEST_CHUNKED_DECHUNK);
    if (status != OK) return status;
    if (request->remaining > (apr_off_t)maximum) return HTTP_REQUEST_ENTITY_TOO_LARGE;
    body = apr_palloc(request->pool, maximum + 1);
    if (ap_should_client_block(request)) {
        while ((received = ap_get_client_block(request, (char *)body + count, maximum + 1 - count)) > 0) {
            count += (apr_size_t)received;
            if (count > maximum) return HTTP_REQUEST_ENTITY_TOO_LARGE;
        }
        if (received < 0) return HTTP_BAD_REQUEST;
    }
    request_metadata = metadata(request, count);
    if (!request_metadata) return HTTP_REQUEST_HEADER_FIELDS_TOO_LARGE;
    arguments[0] = config->executable; arguments[1] = request->filename;
    /* HTTP authentication, cookies and query data must not become process
     * command-line arguments. The child owns this sealed metadata descriptor. */
    arguments[2] = "--"; arguments[3] = "/proc/self/fd/3"; arguments[4] = NULL;
    limits.timeout_ms = config->timeout_ms ? config->timeout_ms : 30000;
    limits.output_bytes = config->response_limit ? config->response_limit : CM_DEFAULT_RESPONSE;
    limits.diagnostic_bytes = config->diagnostic_limit ? config->diagnostic_limit : CM_DEFAULT_DIAGNOSTICS;
    if (!cm_process_run_request(config->executable, arguments, body, count,
            (const unsigned char *)request_metadata, strlen(request_metadata), &limits, &result)) {
        log_result(request, &result, APLOG_ERR);
        status = result.status == CM_PROCESS_TIMEOUT ? HTTP_GATEWAY_TIME_OUT :
                 result.status == CM_PROCESS_SPAWN ? HTTP_SERVICE_UNAVAILABLE : HTTP_BAD_GATEWAY;
        cm_process_clear(&result);
        return status;
    }
    if (result.diagnostic_size) log_result(request, &result, APLOG_INFO);
    status = send_response(request, &result);
    if (status == HTTP_BAD_GATEWAY)
        ap_log_rerror(APLOG_MARK, APLOG_ERR, 0, request, "CMotive returned an invalid response header block");
    cm_process_clear(&result);
    return status;
}

static void register_hooks(apr_pool_t *pool)
{
    (void)pool;
    ap_hook_handler(handler, NULL, NULL, APR_HOOK_MIDDLE);
}

module AP_MODULE_DECLARE_DATA cmotive_module = {
    STANDARD20_MODULE_STUFF,
    NULL, NULL, create_config, merge_config, directives, register_hooks,
    AP_MODULE_FLAG_NONE
};
