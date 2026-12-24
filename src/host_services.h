/* Managed interpreter host services. Boost Software License 1.0. */
#ifndef CMOTIVE_HOST_SERVICES_H
#define CMOTIVE_HOST_SERVICES_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include "extended80.h"

#define CM_HOST_MAX_BUFFER 1048576u
#define CM_HOST_MAX_HANDLES 4096u
#define CM_HOST_MAX_ARGS 8u
#define CM_HOST_MAX_FORMAT_ARGS 32u
#define CM_HOST_MAX_CALL_ARGS (CM_HOST_MAX_FORMAT_ARGS + 2u)
#define CM_HOST_MAX_FORMAT_LENGTH 4096u
#define CM_HOST_LDOUBLE_BYTES 16u

typedef enum cm_host_kind {
    CM_HOST_VOID, CM_HOST_INTEGER, CM_HOST_NUMBER, CM_HOST_STRING,
    CM_HOST_BYTES, CM_HOST_HANDLE, CM_HOST_INTEGER_REF, CM_HOST_NUMBER_REF,
    CM_HOST_EXTENDED, CM_HOST_UNSIGNED
} cm_host_kind;

typedef struct cm_host_value {
    cm_host_kind kind;
    int64_t integer;
    double number;
    unsigned char *data;
    size_t size;
    size_t capacity;
    int owned;
    /* Native result storage and interpreted ownership are independent.
     * managed_owned=1 permits explicit freePtr and roots the result until
     * release. Zero denotes a GC-managed snapshot (e.g. parser.At/strerror). */
    int managed_owned;
    /* Exact host extended precision value. The qualified current profile is
     * little-endian x87 binary80 in a canonical 16-byte VM value; native
     * storage may be 12 or 16 bytes. Never a Double substitute. */
    long double extended;
    /* Canonical VM value, independent of the native long double ABI.
     * When extended_wire_valid is set, this is authoritative. The native
     * mirror is usable only on the qualified x87 profile. Callers must use
     * the setter to change a wire-backed value, not mutate the mirror. */
    cm_ext80 extended_wire;
    int extended_wire_valid;
} cm_host_value;

/* Signature characters: i=int64, n=double, l=exact long double,
 * s=NUL-terminated managed Char*,
 * b=read-only bytes, B=mutable bytes, h=opaque managed resource handle,
 * I=Int* output cell, N=Double* output cell. Results: v/i/n/l/s/h.
 * Only the two registered format_values/sprintf_values operations permit a
 * final '*': up to CM_HOST_MAX_FORMAT_ARGS independently typed signed/unsigned
 * integers, numbers, exact extended numbers or strings. CM_HOST_UNSIGNED uses
 * integer's 64 bits without signed conversion. The 'a' signatures are VM-only
 * managed FormatArguments collections: the bridge must flatten them to those
 * typed-tail operations before invoking this native service interface.
 * A bridge must copy managed arrays into bounded native buffers, validate
 * cell width, and copy B/I/N results back. Never expose a native address.
 * Strings contain size bytes excluding their NUL; capacity includes it.
 * Byte buffers contain capacity accessible bytes, size initially capacity.
 * h is a registry ID wrapped in a tagged managed object; zero means Null.
 * Integer socket IDs are registry IDs, never OS file descriptors.
 */
typedef struct cm_host_descriptor {
    const char *name;
    const char *arguments;
    char result;
} cm_host_descriptor;

typedef struct cm_host_context cm_host_context;
cm_host_context *cm_host_create(FILE *input, FILE *output, FILE *diagnostics);
void cm_host_destroy(cm_host_context *context);
const cm_host_descriptor *cm_host_descriptors(size_t *count);
const cm_host_descriptor *cm_host_find(const char *name);
/* Return the fixed prefix length for an exact registered typed-tail formatting
 * operation (1 or 2), or zero for ordinary fixed-arity operations. */
size_t cm_host_format_prefix(const cm_host_descriptor *descriptor);
/* Return 1 for a completed operation (including normal OS failures, which
 * retain the documented -1/Null result and LastError). Return 0 for malformed
 * values, stale/wrong-kind handles, unsupported services, or resource limits;
 * error then contains a nonempty diagnostic and the VM must halt the call.
 * Owned result storage belongs to the caller and must be cleared even on
 * failure. Caller-owned arguments are never freed.
 */
int cm_host_call(cm_host_context *context, const char *operation,
                 cm_host_value *arguments, size_t count,
                 cm_host_value *result, char *error, size_t error_capacity);
void cm_host_value_clear(cm_host_value *value);
/* Raw representation is internal to the typed VM value, never a public byte
 * buffer. Pack zeroes the six padding bytes; unpack rejects nonzero padding,
 * unsupported x87 pseudo encodings and signaling NaNs. Both fail closed on
 * an unqualified platform or a null argument. */
int cm_host_ldouble_supported(void);
/* True only in an explicitly experimental build. Not a qualification claim. */
int cm_host_ldouble_uses_portable(void);
int cm_host_ldouble_pack(long double value, unsigned char bytes[16]);
int cm_host_ldouble_unpack(const unsigned char bytes[16], long double *value);
/* Canonical carrier works on any supported C11 integer ABI; this does not
 * qualify arithmetic, formatting, or transcendental services on that ABI.
 * Both require an initialized CM_HOST_EXTENDED value. Invalid input leaves
 * the destination unchanged. Legacy native callers may still use extended
 * directly when extended_wire_valid is zero and the x87 profile qualifies. */
int cm_host_value_set_extended_wire(cm_host_value *value, const unsigned char bytes[16]);
int cm_host_value_get_extended_wire(const cm_host_value *value, unsigned char bytes[16]);

#endif
