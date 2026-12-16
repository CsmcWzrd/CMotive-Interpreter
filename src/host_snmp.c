/* Numeric-OID SNMPv1/v2c/v3 USM client adapter. Boost Software License 1.0.
 * Net-SNMP remains an independently licensed external shared library.
 * Sessions and response PDUs never escape as native pointers. */
#define _POSIX_C_SOURCE 200809L
#define _DEFAULT_SOURCE 1 /* Net-SNMP's public API uses BSD u_char/u_long. */
#include "host_extensions.h"
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

#if defined(CMOTIVE_HAVE_NETWORK) && CMOTIVE_HAVE_NETWORK && !defined(_WIN32)
#include <net-snmp/net-snmp-config.h>
#include <net-snmp/net-snmp-includes.h>
#include <arpa/inet.h>
#include <pthread.h>
#include <stdint.h>

#define CM_SNMP_MAX_REPETITIONS 64
#define CM_SNMP_MAX_VARIABLES 128u
#define CM_SNMP_MAX_VALUE_BYTES 64000u
#define CM_SNMP_MAX_TIMEOUT_MS 1000
#define CM_SNMP_MAX_RETRIES 2
static const char session_tag[] = "cmotive.snmp.session.v1";
static const char response_tag[] = "cmotive.snmp.response.v1";
typedef struct cm_snmp_session { void *native; int version; } cm_snmp_session;
typedef struct cm_snmp_response { netsnmp_pdu *native; size_t count; } cm_snmp_response;

/* Net-SNMP has process-global USM/engine caches. Serialize all its calls,
 * including teardown, even when different CMotive interpreters coexist. */
static pthread_mutex_t snmp_mutex = PTHREAD_MUTEX_INITIALIZER;
static int snmp_initialized;
static const char *text_arg(const cm_host_value *v) {
    return v->data ? (const char *)v->data : "";
}
static int initialize_snmp(void) {
    netsnmp_session seed;
    if (snmp_initialized) return 1;
    /* Minimal public initializers avoid application/global config files and
     * MIB parsing. Numeric OIDs do not need a MIB database or locale changes. */
    snmp_sess_init(&seed);
    /* USM's registration reads the application type even when config I/O
     * is disabled. Install it before init_snmpv3 and check allocation. */
    if (netsnmp_ds_set_string(NETSNMP_DS_LIBRARY_ID, NETSNMP_DS_LIB_APPTYPE,
                              "cmotive") != SNMPERR_SUCCESS) return 0;
    netsnmp_ds_set_boolean(NETSNMP_DS_LIBRARY_ID, NETSNMP_DS_LIB_DONT_READ_CONFIGS, 1);
    netsnmp_ds_set_boolean(NETSNMP_DS_LIBRARY_ID, NETSNMP_DS_LIB_DONT_PERSIST_STATE, 1);
    init_snmpv3("cmotive");
    snmp_call_callbacks(SNMP_CALLBACK_LIBRARY, SNMP_CALLBACK_POST_PREMIB_READ_CONFIG, NULL);
    snmp_call_callbacks(SNMP_CALLBACK_LIBRARY, SNMP_CALLBACK_POST_READ_CONFIG, NULL);
    snmp_disable_log();
    snmp_initialized = 1;
    return 1;
}
static void destroy_session(void *object) {
    cm_snmp_session *session = (cm_snmp_session *)object;
    pthread_mutex_lock(&snmp_mutex);
    if (session->native) snmp_sess_close(session->native);
    pthread_mutex_unlock(&snmp_mutex);
    free(session);
}
static void destroy_response(void *object) {
    cm_snmp_response *response = (cm_snmp_response *)object;
    pthread_mutex_lock(&snmp_mutex);
    if (response->native) snmp_free_pdu(response->native);
    pthread_mutex_unlock(&snmp_mutex);
    free(response);
}
static int parse_oid(const char *text, oid *output, size_t *length,
                     char *error, size_t capacity) {
    size_t count = 0;
    const unsigned char *p = (const unsigned char *)text;
    uint64_t arc;
    if (*p == '.') p++;
    while (*p) {
        if (count >= MAX_OID_LEN || *p < '0' || *p > '9')
            return cm_host_fail(error, capacity, "SNMP requires a bounded numeric dotted OID");
        arc = 0;
        do {
            unsigned digit = (unsigned)(*p - '0');
            if (arc > (UINT32_MAX - digit) / 10u)
                return cm_host_fail(error, capacity, "SNMP OID arc exceeds 32 bits");
            arc = arc * 10u + digit;
            p++;
        } while (*p >= '0' && *p <= '9');
        output[count++] = (oid)arc;
        if (!*p) break;
        if (*p++ != '.' || !*p)
            return cm_host_fail(error, capacity, "SNMP requires a bounded numeric dotted OID");
    }
    if (count < 2 || output[0] > 2 || (output[0] < 2 && output[1] > 39))
        return cm_host_fail(error, capacity, "SNMP numeric OID has an invalid root");
    *length = count;
    return 1;
}
static int endpoint(const cm_host_value *address, int64_t port,
                    char *peer, size_t peer_capacity, char *error, size_t capacity) {
    unsigned char binary[sizeof(struct in6_addr)];
    int version;
    if (port < 1 || port > 65535)
        return cm_host_fail(error, capacity, "SNMP port must be 1..65535");
    if (inet_pton(AF_INET, text_arg(address), binary) == 1) version = 4;
    else if (inet_pton(AF_INET6, text_arg(address), binary) == 1) version = 6;
    else return cm_host_fail(error, capacity, "SNMP endpoint must be a numeric IPv4 or IPv6 address; DNS resolution is not implemented");
    if (version == 4) snprintf(peer, peer_capacity, "udp:%s:%" PRId64, text_arg(address), port);
    else snprintf(peer, peer_capacity, "udp6:[%s]:%" PRId64, text_arg(address), port);
    return 1;
}
static int timing(int64_t timeout, int64_t retries, char *error, size_t capacity) {
    if (timeout < 1 || timeout > CM_SNMP_MAX_TIMEOUT_MS ||
        retries < 0 || retries > CM_SNMP_MAX_RETRIES)
        return cm_host_fail(error, capacity, "SNMP timeout must be 1..1000 ms and retries 0..2");
    return 1;
}
static int open_call(cm_host_context *context, int usm, cm_host_value *a,
                     cm_host_value *r, char *error, size_t capacity) {
    netsnmp_session settings;
    cm_snmp_session *session;
    char peer[96];
    int64_t timeout = a[usm ? 5 : 4].integer;
    int64_t retries = a[usm ? 6 : 5].integer;
    int code = 0;
    if (!endpoint(&a[0], a[1].integer, peer, sizeof(peer), error, capacity) ||
        !timing(timeout, retries, error, capacity)) return 0;
    if (usm) {
        if (!a[2].size || a[2].size > 32 || a[3].size < 8 || a[3].size > 1024 ||
            a[4].size < 8 || a[4].size > 1024)
            return cm_host_fail(error, capacity, "SNMPv3 requires a 1..32 byte username and 8..1024 byte authentication/privacy passphrases");
    } else {
        if ((a[2].integer != 1 && a[2].integer != 2) || !a[3].size || a[3].size > 255)
            return cm_host_fail(error, capacity, "SNMP community session requires version 1 or 2 (v2c) and a 1..255 byte community");
    }
    session = calloc(1, sizeof(*session));
    if (!session) return cm_host_fail(error, capacity, "out of memory creating SNMP session");
    pthread_mutex_lock(&snmp_mutex);
    if (!initialize_snmp()) {
        pthread_mutex_unlock(&snmp_mutex); free(session);
        return cm_host_fail(error, capacity, "out of memory initializing SNMP");
    }
    snmp_sess_init(&settings);
    settings.peername = peer;
    settings.timeout = (long)timeout * 1000L;
    settings.retries = (int)retries;
    settings.rcvMsgMaxSize = 65535;
    settings.sndMsgMaxSize = 65535;
    if (usm) {
        settings.version = SNMP_VERSION_3;
        /* A process-global USM user with the same name/engine ID would
         * otherwise retain the first session's localized secret keys.
         * Keep credentials in the native session and free them on close. */
        settings.flags |= SNMP_FLAGS_SESSION_USER;
        settings.securityModel = SNMP_SEC_MODEL_USM;
        settings.securityName = (char *)text_arg(&a[2]);
        settings.securityNameLen = a[2].size;
        settings.securityLevel = SNMP_SEC_LEVEL_AUTHPRIV;
        settings.securityAuthProto = usmHMAC192SHA256AuthProtocol;
        settings.securityAuthProtoLen = OID_LENGTH(usmHMAC192SHA256AuthProtocol);
        settings.securityPrivProto = usmAESPrivProtocol;
        settings.securityPrivProtoLen = OID_LENGTH(usmAESPrivProtocol);
        settings.securityAuthKeyLen = USM_AUTH_KU_LEN;
        settings.securityPrivKeyLen = USM_PRIV_KU_LEN;
        if (generate_Ku(settings.securityAuthProto, settings.securityAuthProtoLen,
                        a[3].data, a[3].size, settings.securityAuthKey,
                        &settings.securityAuthKeyLen) != SNMPERR_SUCCESS ||
            generate_Ku(settings.securityAuthProto, settings.securityAuthProtoLen,
                        a[4].data, a[4].size, settings.securityPrivKey,
                        &settings.securityPrivKeyLen) != SNMPERR_SUCCESS) code = EINVAL;
    } else {
        settings.version = a[2].integer == 1 ? SNMP_VERSION_1 : SNMP_VERSION_2c;
        settings.community = (unsigned char *)a[3].data;
        settings.community_len = a[3].size;
    }
    session->version = (int)settings.version;
    if (!code) {
        session->native = snmp_sess_open(&settings);
        if (!session->native) code = settings.s_errno ? settings.s_errno : EACCES;
    }
    { volatile unsigned char *p = (volatile unsigned char *)settings.securityAuthKey;
      size_t n = sizeof(settings.securityAuthKey); while (n--) *p++ = 0; }
    { volatile unsigned char *p = (volatile unsigned char *)settings.securityPrivKey;
      size_t n = sizeof(settings.securityPrivKey); while (n--) *p++ = 0; }
    pthread_mutex_unlock(&snmp_mutex);
    if (code) { free(session); cm_host_set_error(context, code); return 1; }
    r->integer = cm_host_resource_add(context, session_tag, session, destroy_session, error, capacity);
    if (!r->integer) { destroy_session(session); return 0; }
    return 1;
}
static int response_valid(netsnmp_pdu *pdu, size_t *count, char *error, size_t capacity) {
    netsnmp_variable_list *variable;
    size_t bytes = 0;
    *count = 0;
    for (variable = pdu->variables; variable; variable = variable->next_variable) {
        if (++*count > CM_SNMP_MAX_VARIABLES ||
            variable->name_length > MAX_OID_LEN ||
            variable->val_len > CM_SNMP_MAX_VALUE_BYTES ||
            bytes > CM_HOST_MAX_BUFFER - variable->val_len)
            return cm_host_fail(error, capacity, "SNMP response exceeds managed variable/value limits");
        bytes += variable->val_len;
    }
    return 1;
}
static int request_call(cm_host_context *context, const char *operation,
                        cm_host_value *a, cm_host_value *r,
                        char *error, size_t capacity) {
    cm_snmp_session *session = cm_host_resource_get(context, a[0].integer, session_tag, error, capacity);
    cm_snmp_response *response;
    netsnmp_pdu *request = NULL, *reply = NULL;
    oid name[MAX_OID_LEN], value_oid[MAX_OID_LEN];
    size_t name_length = MAX_OID_LEN, value_length = MAX_OID_LEN, count = 0;
    long signed_value = 0;
    unsigned long unsigned_value = 0;
    const void *value = NULL;
    size_t value_size = 0;
    u_char type = ASN_NULL;
    int command, status, code = 0;
    if (!session || !parse_oid(text_arg(&a[1]), name, &name_length, error, capacity)) return 0;
    if (!strcmp(operation, "get")) command = SNMP_MSG_GET;
    else if (!strcmp(operation, "get_next")) command = SNMP_MSG_GETNEXT;
    else if (!strcmp(operation, "get_bulk")) {
        command = SNMP_MSG_GETBULK;
        if (session->version == SNMP_VERSION_1)
            return cm_host_fail(error, capacity, "SNMPv1 does not support GETBULK");
        if (a[2].integer < 1 || a[2].integer > CM_SNMP_MAX_REPETITIONS)
            return cm_host_fail(error, capacity, "SNMP GETBULK repetitions must be 1..64");
    } else if (!strcmp(operation, "set_integer")) {
        command = SNMP_MSG_SET;
        if (a[2].integer < INT32_MIN || a[2].integer > INT32_MAX)
            return cm_host_fail(error, capacity, "SNMP INTEGER value must fit signed 32 bits");
        signed_value = (long)a[2].integer; type = ASN_INTEGER;
        value = &signed_value; value_size = sizeof(signed_value);
    } else if (!strcmp(operation, "set_unsigned")) {
        command = SNMP_MSG_SET;
        if ((a[2].integer != ASN_COUNTER && a[2].integer != ASN_GAUGE && a[2].integer != ASN_TIMETICKS) ||
            a[3].integer < 0 || (uint64_t)a[3].integer > UINT32_MAX)
            return cm_host_fail(error, capacity, "SNMP unsigned SET requires Counter32, Gauge32 or TimeTicks and an unsigned 32-bit value");
        type = (u_char)a[2].integer;
        unsigned_value = (unsigned long)a[3].integer;
        value = &unsigned_value; value_size = sizeof(unsigned_value);
    } else if (!strcmp(operation, "set_bytes")) {
        command = SNMP_MSG_SET;
        if (a[3].integer < 0 || (uint64_t)a[3].integer > a[2].capacity ||
            (uint64_t)a[3].integer > CM_SNMP_MAX_VALUE_BYTES)
            return cm_host_fail(error, capacity, "SNMP octet-string SET exceeds buffer/value limits");
        type = ASN_OCTET_STR; value = a[2].data; value_size = (size_t)a[3].integer;
    } else if (!strcmp(operation, "set_oid")) {
        command = SNMP_MSG_SET;
        if (!parse_oid(text_arg(&a[2]), value_oid, &value_length, error, capacity)) return 0;
        type = ASN_OBJECT_ID; value = value_oid; value_size = value_length * sizeof(oid);
    } else return cm_host_fail(error, capacity, "unknown SNMP request operation");
    pthread_mutex_lock(&snmp_mutex);
    request = snmp_pdu_create(command);
    if (!request || !snmp_pdu_add_variable(request, name, name_length, type, value, value_size)) {
        if (request) snmp_free_pdu(request);
        pthread_mutex_unlock(&snmp_mutex);
        return cm_host_fail(error, capacity, "out of memory constructing SNMP request");
    }
    if (command == SNMP_MSG_GETBULK) {
        request->non_repeaters = 0;
        request->max_repetitions = (long)a[2].integer;
    }
    /* The synchronous API consumes request regardless of its final status. */
    status = snmp_sess_synch_response(session->native, request, &reply);
    if (status != STAT_SUCCESS || !reply) {
        int native_error = 0, system_error = 0;
        char *message = NULL;
        snmp_sess_error(session->native, &system_error, &native_error, &message);
        free(message);
        if (status == STAT_TIMEOUT) code = ETIMEDOUT;
        else code = system_error ? system_error : EIO;
        if (reply) snmp_free_pdu(reply);
        pthread_mutex_unlock(&snmp_mutex);
        cm_host_set_error(context, code); return 1;
    }
    status = response_valid(reply, &count, error, capacity);
    if (!status) {
        snmp_free_pdu(reply);
        pthread_mutex_unlock(&snmp_mutex);
        return 0;
    }
    pthread_mutex_unlock(&snmp_mutex);
    response = calloc(1, sizeof(*response));
    if (!response) {
        pthread_mutex_lock(&snmp_mutex); snmp_free_pdu(reply); pthread_mutex_unlock(&snmp_mutex);
        return cm_host_fail(error, capacity, "out of memory retaining SNMP response");
    }
    response->native = reply;
    response->count = count;
    r->integer = cm_host_resource_add(context, response_tag, response, destroy_response, error, capacity);
    if (!r->integer) { destroy_response(response); return 0; }
    if (reply->errstat != SNMP_ERR_NOERROR) cm_host_set_error(context, EPROTO);
    return 1;
}
static int oid_result(cm_host_value *r, const oid *value, size_t length,
                      char *error, size_t capacity) {
    char buffer[MAX_OID_LEN * 12u + 1u];
    size_t used = 0, index;
    int count;
    if (length > MAX_OID_LEN) return cm_host_fail(error, capacity, "SNMP OID result exceeds its bound");
    for (index = 0; index < length; index++) {
        count = snprintf(buffer + used, sizeof(buffer) - used, "%s%lu",
                         index ? "." : "", (unsigned long)value[index]);
        if (count < 0 || (size_t)count >= sizeof(buffer) - used)
            return cm_host_fail(error, capacity, "SNMP OID result does not fit");
        used += (size_t)count;
    }
    return cm_host_return_string(r, buffer, used, error, capacity);
}
static int scalar_value(netsnmp_variable_list *variable, int64_t *number,
                        char *error, size_t capacity) {
    switch (variable->type) {
    case ASN_INTEGER:
        if (!variable->val.integer) break;
        *number = (int64_t)*variable->val.integer; return 1;
    case ASN_COUNTER: case ASN_GAUGE: case ASN_TIMETICKS: case ASN_UINTEGER:
        if (!variable->val.integer) break;
        *number = (int64_t)(uint32_t)*variable->val.integer; return 1;
    case ASN_COUNTER64:
        if (variable->val.counter64) {
            uint64_t n = ((uint64_t)(uint32_t)variable->val.counter64->high << 32) |
                         (uint32_t)variable->val.counter64->low;
            if (n > INT64_MAX) return cm_host_fail(error, capacity, "SNMP Counter64 exceeds Int; use Text for exact unsigned decimal");
            *number = (int64_t)n; return 1;
        }
        break;
    default: return cm_host_fail(error, capacity, "SNMP response variable is not an integer");
    }
    return cm_host_fail(error, capacity, "invalid SNMP scalar result");
}
static int response_call(cm_host_context *context, const char *operation,
                         cm_host_value *a, cm_host_value *r,
                         char *error, size_t capacity) {
    cm_snmp_response *response = cm_host_resource_get(context, a[0].integer, response_tag, error, capacity);
    netsnmp_variable_list *variable;
    size_t index;
    char text[80];
    int count;
    int64_t number;
    if (!response) return 0;
    if (!strcmp(operation, "result_count")) { r->integer = (int64_t)response->count; return 1; }
    if (!strcmp(operation, "result_status")) { r->integer = response->native->errstat; return 1; }
    if (!strcmp(operation, "result_error_index")) { r->integer = response->native->errindex; return 1; }
    if (a[1].integer < 0 || (uint64_t)a[1].integer >= response->count)
        return cm_host_fail(error, capacity, "SNMP response index is out of bounds");
    variable = response->native->variables;
    for (index = 0; index < (size_t)a[1].integer; index++) variable = variable->next_variable;
    if (!strcmp(operation, "result_type")) { r->integer = variable->type; return 1; }
    if (!strcmp(operation, "result_oid"))
        return oid_result(r, variable->name, variable->name_length, error, capacity);
    if (!strcmp(operation, "result_integer")) {
        if (!scalar_value(variable, &number, error, capacity)) return 0;
        r->integer = number; return 1;
    }
    if (!strcmp(operation, "result_size") || !strcmp(operation, "result_bytes")) {
        if (variable->type != ASN_OCTET_STR && variable->type != ASN_OPAQUE && variable->type != ASN_IPADDRESS)
            return cm_host_fail(error, capacity, "SNMP response variable is not an octet value");
        if (!strcmp(operation, "result_size")) { r->integer = (int64_t)variable->val_len; return 1; }
        if (variable->val_len > a[2].capacity)
            return cm_host_fail(error, capacity, "SNMP octet result exceeds destination capacity");
        if (variable->val_len) memcpy(a[2].data, variable->val.string, variable->val_len);
        a[2].size = variable->val_len;
        r->integer = (int64_t)variable->val_len; return 1;
    }
    if (strcmp(operation, "result_text")) return cm_host_fail(error, capacity, "unknown SNMP response operation");
    switch (variable->type) {
    case ASN_OCTET_STR: case ASN_OPAQUE:
        if (variable->val_len && memchr(variable->val.string, 0, variable->val_len))
            return cm_host_fail(error, capacity, "SNMP octets contain NUL; use Bytes");
        return cm_host_return_string(r, variable->val_len ? (const char *)variable->val.string : "",
                                     variable->val_len, error, capacity);
    case ASN_OBJECT_ID:
        if (variable->val_len % sizeof(oid)) return cm_host_fail(error, capacity, "invalid SNMP object identifier value");
        return oid_result(r, variable->val.objid, variable->val_len / sizeof(oid), error, capacity);
    case ASN_IPADDRESS:
        if (variable->val_len != 4 || !inet_ntop(AF_INET, variable->val.string, text, sizeof(text)))
            return cm_host_fail(error, capacity, "invalid SNMP IpAddress value");
        return cm_host_return_string(r, text, strlen(text), error, capacity);
    case ASN_COUNTER64:
        if (!variable->val.counter64) return cm_host_fail(error, capacity, "invalid SNMP Counter64 value");
        count = snprintf(text, sizeof(text), "%" PRIu64,
                         ((uint64_t)(uint32_t)variable->val.counter64->high << 32) |
                         (uint32_t)variable->val.counter64->low);
        break;
    case ASN_NULL: return cm_host_return_string(r, "null", 4, error, capacity);
    case SNMP_NOSUCHOBJECT: return cm_host_return_string(r, "noSuchObject", 12, error, capacity);
    case SNMP_NOSUCHINSTANCE: return cm_host_return_string(r, "noSuchInstance", 14, error, capacity);
    case SNMP_ENDOFMIBVIEW: return cm_host_return_string(r, "endOfMibView", 12, error, capacity);
    default:
        if (!scalar_value(variable, &number, error, capacity)) return 0;
        count = snprintf(text, sizeof(text), "%" PRId64, number);
        break;
    }
    if (count < 0 || (size_t)count >= sizeof(text)) return cm_host_fail(error, capacity, "SNMP scalar formatting failed");
    return cm_host_return_string(r, text, (size_t)count, error, capacity);
}
#endif

int cm_snmp_call(cm_host_context *context, const char *operation,
                 cm_host_value *a, cm_host_value *r, char *error, size_t capacity) {
    if ((!strcmp(operation, "close") || !strcmp(operation, "result_close")) &&
        a[0].integer == 0) { r->integer = 0; return 1; }
#if defined(CMOTIVE_HAVE_NETWORK) && CMOTIVE_HAVE_NETWORK && !defined(_WIN32)
    if (!strcmp(operation, "available")) { r->integer = 1; return 1; }
    if (!strcmp(operation, "version")) {
        const char *version = netsnmp_get_version();
        return cm_host_return_string(r, version, strlen(version), error, capacity);
    }
    if (!strcmp(operation, "open_community")) return open_call(context, 0, a, r, error, capacity);
    if (!strcmp(operation, "open_usm")) return open_call(context, 1, a, r, error, capacity);
    if (!strcmp(operation, "close")) {
        r->integer = 0;
        return cm_host_resource_close(context, a[0].integer, session_tag, error, capacity);
    }
    if (!strcmp(operation, "result_close")) {
        r->integer = 0;
        return cm_host_resource_close(context, a[0].integer, response_tag, error, capacity);
    }
    if (!strncmp(operation, "result_", 7)) return response_call(context, operation, a, r, error, capacity);
    return request_call(context, operation, a, r, error, capacity);
#else
    (void)context; (void)a;
    if (!strcmp(operation, "available")) { r->integer = 0; return 1; }
    return cm_host_fail(error, capacity, "SNMP requires the compiled network dependency profile");
#endif
}
