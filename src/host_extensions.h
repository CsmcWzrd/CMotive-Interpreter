/* Typed host extensions. Boost Software License 1.0.
 * Resources remain private to one interpreter; callers never receive an
 * address, descriptor or external-library object. */
#ifndef CMOTIVE_HOST_EXTENSIONS_H
#define CMOTIVE_HOST_EXTENSIONS_H
#include "host_services.h"

typedef void (*cm_host_resource_destructor)(void *object);
/* Add takes ownership only on success (positive ID); a failure returns zero.
 * Type tags must have static storage. The shared host limit is 4096 handles.
 * Close zero is idempotent; nonzero stale/wrong-type IDs fail closed. */
int64_t cm_host_resource_add(cm_host_context *, const char *type, void *object,
                            cm_host_resource_destructor, char *, size_t);
void *cm_host_resource_get(cm_host_context *, int64_t, const char *type,
                           char *, size_t);
/* Internal extension-state lookup, never an interpreted operation. Returns 1
 * with *out NULL when absent, 1 with the unique matching typed object, or 0
 * for invalid arguments/duplicate matches. It does not add a slot, transfer
 * ownership, or expose an ID. Context mutation remains caller-serialized. */
int cm_host_resource_find_unique(cm_host_context *, const char *type, void **out,
                                char *, size_t);
int cm_host_resource_close(cm_host_context *, int64_t, const char *type,
                            char *, size_t);
void cm_host_set_error(cm_host_context *, int value);
int cm_host_fail(char *, size_t, const char *format, ...);
/* Copies into caller-cleared storage. Result is a GC-managed snapshot, not
 * an explicitly freePtr-owned allocation. Binary data uses B + byte count. */
int cm_host_return_string(cm_host_value *, const char *, size_t, char *, size_t);

int cm_web_call(cm_host_context *, const char *, cm_host_value *,
                cm_host_value *, char *, size_t);
int cm_transfer_call(cm_host_context *, const char *, cm_host_value *,
                     cm_host_value *, char *, size_t);
int cm_ssh_call(cm_host_context *, const char *, cm_host_value *,
                cm_host_value *, char *, size_t);
int cm_snmp_call(cm_host_context *, const char *, cm_host_value *,
                 cm_host_value *, char *, size_t);
int cm_tls_call(cm_host_context *, const char *, cm_host_value *,
                cm_host_value *, char *, size_t);
int cm_quic_call(cm_host_context *, const char *, cm_host_value *,
                 cm_host_value *, char *, size_t);
int cm_backend_call(cm_host_context *, const char *, cm_host_value *,
                    cm_host_value *, char *, size_t);
int cm_database_call(cm_host_context *, const char *, cm_host_value *,
                     cm_host_value *, char *, size_t);
int cm_xml_call(cm_host_context *, const char *, cm_host_value *,
                cm_host_value *, char *, size_t);
int cm_regex_call(cm_host_context *, const char *, cm_host_value *,
                  cm_host_value *, char *, size_t);
/* Optional early process startup hook. Lazy Unicode calls use this same once
 * guard. This does not authorize prior/concurrent external use of private ICU. */
int cm_unicode_initialize(char *, size_t);
int cm_unicode_call(cm_host_context *, const char *, cm_host_value *,
                    cm_host_value *, char *, size_t);
#endif
