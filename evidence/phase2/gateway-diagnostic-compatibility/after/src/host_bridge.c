/* Copyright 2026 CMotive contributors. Boost Software License 1.0.
 * Uses Parrot's public embedding API and its built-in vP NCI thunk. The NCI
 * function pointer is installed by this host, never supplied by CMotive code.
 */
#include "host_bridge.h"
#include "host_services.h"
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_MSC_VER)
#define CM_THREAD_LOCAL __declspec(thread)
#else
#define CM_THREAD_LOCAL _Thread_local
#endif

struct CmHostBridge {
    Parrot_PMC interpreter, owner, null_value;
    cm_host_context *services;
    CmHostOptions options;
    struct CmHostBridge *previous;
    int argc;
    const char *const *argv;
    unsigned depth;
    Parrot_PMC allocations[CM_HOST_MAX_HANDLES];
    size_t allocation_sizes[CM_HOST_MAX_HANDLES], allocation_bytes;
};
static CM_THREAD_LOCAL CmHostBridge *active;
typedef struct ArrayView {
    Parrot_PMC data;
    Parrot_Int offset, length;
    int width;
} ArrayView;

static int failed(char *error, size_t size, const char *message)
{
    if (error && size) (void)snprintf(error, size, "%s", message);
    return 0;
}

int cm_pmc_new(Parrot_PMC interp, const char *type, Parrot_PMC *value)
{
    Parrot_String name;
    Parrot_PMC key, klass;
    return Parrot_api_string_import_ascii(interp, type, &name) &&
        Parrot_api_pmc_box_string(interp, name, &key) &&
        Parrot_api_pmc_get_class(interp, key, &klass) &&
        Parrot_api_pmc_new_from_class(interp, klass, NULL, value);
}

int cm_pmc_field(Parrot_PMC interp, Parrot_PMC object,
                 const char *key, Parrot_PMC *value)
{
    Parrot_String name;
    return object && Parrot_api_string_import_ascii(interp, key, &name) &&
        Parrot_api_pmc_get_keyed_string(interp, object, name, value);
}

int cm_pmc_set_field(Parrot_PMC interp, Parrot_PMC object,
                     const char *key, Parrot_PMC value)
{
    Parrot_String name;
    return object && value && Parrot_api_string_import_ascii(interp, key, &name) &&
        Parrot_api_pmc_set_keyed_string(interp, object, name, value);
}

int cm_pmc_is_null(Parrot_PMC interp, Parrot_PMC value)
{
    Parrot_PMC null_value = NULL;
    if (!value) return 1;
    return Parrot_api_pmc_null(interp, &null_value) && value == null_value;
}

int cm_pmc_text(Parrot_PMC interp, Parrot_PMC value, size_t limit, char **text)
{
    Parrot_String string;
    Parrot_Int length;
    char *exported = NULL, *copy = NULL;
    int ok = 0;
    *text = NULL;
    if (cm_pmc_is_null(interp, value) ||
        !Parrot_api_pmc_get_string(interp, value, &string) ||
        !Parrot_api_string_byte_length(interp, string, &length) ||
        length < 0 || (uint64_t)length > limit ||
        !Parrot_api_string_export_ascii(interp, string, &exported) || !exported)
        goto done;
    /* Gateway text is explicitly imported as UTF-8. Reject embedded NUL
     * instead of silently truncating a path, option or operation name. */
    if (memchr(exported, 0, (size_t)length)) goto done;
    copy = malloc((size_t)length + 1);
    if (!copy) goto done;
    memcpy(copy, exported, (size_t)length);
    copy[length] = 0;
    *text = copy;
    ok = 1;
done:
    if (exported) (void)Parrot_api_string_free_exported_ascii(interp, exported);
    return ok;
}

int cm_pmc_box_text(Parrot_PMC interp, const char *text, Parrot_PMC *value)
{
    Parrot_String string;
    size_t length = strlen(text);
    if (length > INT_MAX) return 0;
    return Parrot_api_string_import_binary(interp, (const unsigned char *)text,
        (Parrot_Int)length, "utf8", &string) &&
        Parrot_api_pmc_box_string(interp, string, value);
}

static int array_view(CmHostBridge *b, Parrot_PMC pointer, ArrayView *view,
                       char *error, size_t capacity)
{
    Parrot_PMC offset;
    if (cm_pmc_is_null(b->interpreter, pointer) ||
        !cm_pmc_field(b->interpreter, pointer, "__data", &view->data) ||
        cm_pmc_is_null(b->interpreter, view->data) ||
        !cm_pmc_field(b->interpreter, pointer, "__offset", &offset) ||
        !Parrot_api_pmc_get_integer(b->interpreter, offset, &view->offset) ||
        !Parrot_api_pmc_get_integer(b->interpreter, view->data, &view->length) ||
        view->offset < 0 || view->length < view->offset ||
        (uint64_t)view->length > CM_HOST_MAX_BUFFER)
        return failed(error, capacity, "host service requires a bounded managed array from a live managed allocation");
    return 1;
}

static int read_argument(CmHostBridge *b, char kind, Parrot_PMC value,
                         Parrot_PMC type, cm_host_value *out, ArrayView *view,
                         char *error, size_t capacity)
{
    Parrot_PMC element;
    Parrot_Int integer;
    Parrot_Float number;
    char *type_name = NULL;
    if (kind == 'i') {
        out->kind = CM_HOST_INTEGER;
        if (!Parrot_api_pmc_get_integer(b->interpreter, value, &integer)) goto invalid;
        out->integer = (int64_t)integer;
        return 1;
    }
    if (kind == 'n') {
        out->kind = CM_HOST_NUMBER;
        if (!Parrot_api_pmc_get_float(b->interpreter, value, &number)) goto invalid;
        out->number = (double)number;
        return 1;
    }
    if (kind == 'l') {
        Parrot_PMC owner, data;
        unsigned char bytes[16];
        if (cm_pmc_is_null(b->interpreter, value) ||
            !cm_pmc_field(b->interpreter, value, "__extended_owner", &owner) || owner != b->owner ||
            !cm_pmc_field(b->interpreter, value, "__extended_data", &data) ||
            !Parrot_api_pmc_get_integer(b->interpreter, data, &integer) || integer != 16)
            return failed(error, capacity, "invalid or foreign managed Ldouble value");
        for (Parrot_Int i = 0; i < 16; ++i) {
            if (!Parrot_api_pmc_get_keyed_int(b->interpreter, data, i, &element) ||
                !Parrot_api_pmc_get_integer(b->interpreter, element, &integer) ||
                integer < 0 || integer > 255)
                return failed(error, capacity, "invalid managed Ldouble byte representation");
            bytes[i] = (unsigned char)integer;
        }
        out->kind = CM_HOST_EXTENDED;
        if (!cm_host_ldouble_unpack(bytes, &out->extended))
            return failed(error, capacity, "noncanonical or unsupported managed Ldouble representation");
        return 1;
    }
    if (kind == 'h') {
        Parrot_PMC owner;
        out->kind = CM_HOST_HANDLE;
        if (cm_pmc_is_null(b->interpreter, value)) return 1;
        if (!cm_pmc_field(b->interpreter, value, "__host_owner", &owner) ||
            owner != b->owner ||
            !cm_pmc_field(b->interpreter, value, "__host_handle", &element) ||
            !Parrot_api_pmc_get_integer(b->interpreter, element, &integer) || integer <= 0)
            return failed(error, capacity, "invalid or foreign managed host handle");
        out->integer = (int64_t)integer;
        return 1;
    }
    if (!array_view(b, value, view, error, capacity)) return 0;
    if (kind == 'I' || kind == 'N') {
        if (view->offset == view->length ||
            !Parrot_api_pmc_get_keyed_int(b->interpreter, view->data, view->offset, &element) ||
            !cm_pmc_text(b->interpreter, type, 32, &type_name)) goto invalid;
        if (kind == 'I') {
            if (!strcmp(type_name, "I32*")) view->width = 32;
            else if (!strcmp(type_name, "I64*")) view->width = 64;
            else { free(type_name); goto invalid; }
            free(type_name);
            out->kind = CM_HOST_INTEGER_REF;
            if (!Parrot_api_pmc_get_integer(b->interpreter, element, &integer)) goto invalid;
            out->integer = (int64_t)integer;
        }
        else {
            int correct = !strcmp(type_name, "Double*");
            free(type_name);
            if (!correct) goto invalid;
            out->kind = CM_HOST_NUMBER_REF;
            if (!Parrot_api_pmc_get_float(b->interpreter, element, &number)) goto invalid;
            out->number = (double)number;
        }
        return 1;
    }
    if (kind != 's' && kind != 'b' && kind != 'B') goto invalid;
    out->capacity = (size_t)(view->length - view->offset);
    out->data = malloc(out->capacity + 1);
    if (!out->data) return failed(error, capacity, "out of memory copying managed buffer");
    out->owned = 1;
    out->kind = kind == 's' ? CM_HOST_STRING : CM_HOST_BYTES;
    for (size_t i = 0; i < out->capacity; ++i) {
        if (!Parrot_api_pmc_get_keyed_int(b->interpreter, view->data,
                view->offset + (Parrot_Int)i, &element) ||
            !Parrot_api_pmc_get_integer(b->interpreter, element, &integer) ||
            integer < -128 || integer > 255) goto invalid;
        out->data[i] = (unsigned char)integer;
        if (kind == 's' && !out->data[i]) {
            out->size = i;
            return 1;
        }
    }
    out->size = out->capacity;
    out->data[out->size] = 0;
    if (kind == 's') return failed(error, capacity, "managed string has no terminating NUL inside its allocation");
    return 1;
invalid:
    return failed(error, capacity, "invalid typed argument to managed host service");
}

/* The compiler emits a closed type tag for each formatted value. Keep these
 * distinct from ordinary host signatures: unsigned values preserve all 64
 * bits, and an address/handle can never become a formatting argument. */
static int read_format_argument(CmHostBridge *b, Parrot_PMC value,
    Parrot_PMC type, cm_host_value *out, ArrayView *view,
    char *error, size_t capacity)
{
    char *name = NULL, kind = 0;
    int is_unsigned = 0, ok;
    if (cm_pmc_is_null(b->interpreter, value) ||
        !cm_pmc_text(b->interpreter, type, 32, &name))
        return failed(error, capacity, "formatted value requires a valid explicit type tag");
    if (!strcmp(name, "I64")) kind = 'i';
    else if (!strcmp(name, "U64")) { kind = 'i'; is_unsigned = 1; }
    else if (!strcmp(name, "Double")) kind = 'n';
    else if (!strcmp(name, "Ldouble")) kind = 'l';
    else if (!strcmp(name, "Char*")) kind = 's';
    free(name);
    if (!kind) return failed(error, capacity, "unsupported formatted value type tag");
    ok = read_argument(b, kind, value, type, out, view, error, capacity);
    if (ok && is_unsigned) out->kind = CM_HOST_UNSIGNED;
    return ok;
}

static int live_format_object(CmHostBridge *b, Parrot_PMC object,
    char *error, size_t capacity)
{
    Parrot_PMC flag;
    Parrot_Int deleted;
    if (cm_pmc_is_null(b->interpreter, object) ||
        !cm_pmc_field(b->interpreter, object, "__deleted", &flag) ||
        cm_pmc_is_null(b->interpreter, flag) ||
        !Parrot_api_pmc_get_integer(b->interpreter, flag, &deleted) || deleted)
        return failed(error, capacity, "invalid or deleted FormatArguments object or value");
    return 1;
}

static int format_field(CmHostBridge *b, Parrot_PMC object, const char *name,
    Parrot_PMC *value, char *error, size_t capacity)
{
    Parrot_PMC cell;
    Parrot_Int length;
    if (!cm_pmc_field(b->interpreter, object, name, &cell) ||
        cm_pmc_is_null(b->interpreter, cell) ||
        !Parrot_api_pmc_get_integer(b->interpreter, cell, &length) || length != 1 ||
        !Parrot_api_pmc_get_keyed_int(b->interpreter, cell, 0, value))
        return failed(error, capacity, "malformed FormatArguments field layout");
    return 1;
}

/* A FormatArguments parameter has ordinary exported class metadata. Its
 * private fixed array is copied into the same typed request as the compiler's
 * variadic console form. Compiler-generated validation checks managed owner
 * liveness (including borrowed strings) before invoking this public-API bridge;
 * the bridge independently checks the count, field extents, tags and values.
 * No C-to-VM callback or native-address conversion is involved. */
static int read_format_collection(CmHostBridge *b, Parrot_PMC collection,
    Parrot_PMC type, cm_host_value *values, ArrayView *views, size_t prefix,
    size_t *count, char *error, size_t capacity)
{
    static const char *const fields[] = {
        "signed_value", "unsigned_value", "number_value", "extended_value", "string_value"
    };
    static const char kinds[] = {'i', 'i', 'n', 'l', 's'};
    Parrot_PMC value, pointer, record;
    Parrot_Int length, tag;
    ArrayView records = {0};
    char *name = NULL;
    int correct;
    if (!cm_pmc_text(b->interpreter, type, 64, &name))
        return failed(error, capacity, "FormatArguments requires its exact managed pointer type");
    correct = !strcmp(name, "Sys::IO::FormatArguments*");
    free(name);
    if (!correct || !live_format_object(b, collection, error, capacity))
        return failed(error, capacity, "invalid or deleted Sys::IO::FormatArguments pointer");
    if (!format_field(b, collection, "_count", &value, error, capacity) ||
        cm_pmc_is_null(b->interpreter, value) ||
        !Parrot_api_pmc_get_integer(b->interpreter, value, &length) ||
        length < 0 || (uint64_t)length > CM_HOST_MAX_FORMAT_ARGS)
        return failed(error, capacity, "FormatArguments count is outside its bounded capacity");
    if (!format_field(b, collection, "_values", &pointer, error, capacity) ||
        !array_view(b, pointer, &records, error, capacity) || records.offset != 0 ||
        records.length != CM_HOST_MAX_FORMAT_ARGS)
        return failed(error, capacity, "FormatArguments requires its complete fixed value array");
    for (Parrot_Int i = 0; i < length; ++i) {
        size_t at = prefix + (size_t)i;
        if (!Parrot_api_pmc_get_keyed_int(b->interpreter, records.data, i, &record) ||
            !live_format_object(b, record, error, capacity) ||
            !format_field(b, record, "kind", &value, error, capacity) ||
            cm_pmc_is_null(b->interpreter, value) ||
            !Parrot_api_pmc_get_integer(b->interpreter, value, &tag) || tag < 1 || tag > 5)
            return failed(error, capacity, "invalid FormatArguments value kind");
        if (!format_field(b, record, fields[tag - 1], &value, error, capacity) ||
            cm_pmc_is_null(b->interpreter, value) ||
            !read_argument(b, kinds[tag - 1], value, b->null_value,
                &values[at], &views[at], error, capacity)) return 0;
        if (tag == 2) values[at].kind = CM_HOST_UNSIGNED;
    }
    *count = prefix + (size_t)length;
    return 1;
}

static int managed_bytes(CmHostBridge *b, const unsigned char *bytes, size_t size,
                         int owned, Parrot_PMC *result)
{
    Parrot_PMC array, pointer, element;
    size_t slot = 0;
    if (owned) {
        while (slot < CM_HOST_MAX_HANDLES && b->allocations[slot]) ++slot;
        if (slot == CM_HOST_MAX_HANDLES || size + 1 > 64u * 1024u * 1024u - b->allocation_bytes)
            return 0;
    }
    if (size >= CM_HOST_MAX_BUFFER || !cm_pmc_new(b->interpreter, "ResizablePMCArray", &array) ||
        !cm_pmc_new(b->interpreter, "Hash", &pointer) ||
        !cm_pmc_set_field(b->interpreter, pointer, "__data", array) ||
        !Parrot_api_pmc_box_integer(b->interpreter, 0, &element) ||
        !cm_pmc_set_field(b->interpreter, pointer, "__offset", element)) return 0;
    for (size_t i = 0; i <= size; ++i) {
        if (!Parrot_api_pmc_box_integer(b->interpreter, i < size ? bytes[i] : 0, &element) ||
            !Parrot_api_pmc_set_keyed_int(b->interpreter, array, (Parrot_Int)i, element)) return 0;
    }
    if (owned) {
        if (!Parrot_api_pmc_keep_alive(b->interpreter, array, 1)) return 0;
        b->allocations[slot] = array;
        b->allocation_sizes[slot] = size + 1;
        b->allocation_bytes += size + 1;
    }
    *result = pointer;
    return 1;
}

static int release_managed_string(CmHostBridge *b, Parrot_PMC pointer,
                                  char *error, size_t capacity)
{
    ArrayView view = {0};
    if (cm_pmc_is_null(b->interpreter, pointer)) return 1;
    if (!array_view(b, pointer, &view, error, capacity)) return 0;
    if (view.offset) return failed(error, capacity, "only the base managed string pointer can be freed");
    for (size_t i = 0; i < CM_HOST_MAX_HANDLES; ++i) {
        if (b->allocations[i] != view.data) continue;
        /* Resizing the shared array invalidates every existing alias. */
        if (!Parrot_api_pmc_set_integer(b->interpreter, view.data, 0) ||
            !Parrot_api_pmc_keep_alive(b->interpreter, view.data, 0))
            return failed(error, capacity, "cannot release managed string allocation");
        b->allocations[i] = NULL;
        b->allocation_bytes -= b->allocation_sizes[i];
        b->allocation_sizes[i] = 0;
        return 1;
    }
    return failed(error, capacity, "string pointer is not a live host-owned allocation");
}

static int return_value(CmHostBridge *b, const cm_host_value *value, Parrot_PMC *result)
{
    Parrot_PMC element;
    switch (value->kind) {
    case CM_HOST_VOID: *result = b->null_value; return 1;
    case CM_HOST_INTEGER:
        return Parrot_api_pmc_box_integer(b->interpreter, (Parrot_Int)value->integer, result);
    case CM_HOST_NUMBER:
        return Parrot_api_pmc_box_float(b->interpreter, value->number, result);
    case CM_HOST_EXTENDED: {
        Parrot_PMC data;
        unsigned char bytes[16];
        if (!cm_host_ldouble_pack(value->extended, bytes) ||
            !cm_pmc_new(b->interpreter, "ResizablePMCArray", &data) ||
            !cm_pmc_new(b->interpreter, "Hash", result) ||
            !cm_pmc_set_field(b->interpreter, *result, "__extended_data", data) ||
            !cm_pmc_set_field(b->interpreter, *result, "__extended_owner", b->owner)) return 0;
        for (Parrot_Int i = 0; i < 16; ++i) {
            if (!Parrot_api_pmc_box_integer(b->interpreter, bytes[i], &element) ||
                !Parrot_api_pmc_set_keyed_int(b->interpreter, data, i, element)) return 0;
        }
        return 1;
    }
    case CM_HOST_STRING:
        if (!value->data) { *result = b->null_value; return 1; }
        return managed_bytes(b, value->data, value->size, value->managed_owned, result);
    case CM_HOST_HANDLE:
        if (!value->integer) { *result = b->null_value; return 1; }
        return cm_pmc_new(b->interpreter, "Hash", result) &&
            Parrot_api_pmc_box_integer(b->interpreter, (Parrot_Int)value->integer, &element) &&
            cm_pmc_set_field(b->interpreter, *result, "__host_handle", element) &&
            cm_pmc_set_field(b->interpreter, *result, "__host_owner", b->owner);
    default: return 0;
    }
}

static int commit_arguments(CmHostBridge *b, const cm_host_descriptor *descriptor,
    cm_host_value *arguments, ArrayView *views, size_t count, char *error, size_t capacity)
{
    size_t prefix = cm_host_format_prefix(descriptor);
    if (prefix) count = prefix; /* Typed formatting tails are input-only. */
    /* Validate every narrowing conversion before mutating any managed cell. */
    for (size_t i = 0; i < count; ++i) {
        if (descriptor->arguments[i] == 'I' && views[i].width == 32 &&
            (arguments[i].integer < INT32_MIN || arguments[i].integer > INT32_MAX))
            return failed(error, capacity, "host service Int32 output is out of range");
        if (descriptor->arguments[i] == 'B' &&
            arguments[i].capacity != (size_t)(views[i].length - views[i].offset))
            return failed(error, capacity, "host service changed a managed buffer extent");
    }
    for (size_t i = 0; i < count; ++i) {
        char kind = descriptor->arguments[i];
        Parrot_PMC element;
        if (kind == 'I' || kind == 'N') {
            int ok = kind == 'I' ?
                Parrot_api_pmc_box_integer(b->interpreter, (Parrot_Int)arguments[i].integer, &element) :
                Parrot_api_pmc_box_float(b->interpreter, arguments[i].number, &element);
            if (!ok || !Parrot_api_pmc_set_keyed_int(b->interpreter,
                    views[i].data, views[i].offset, element)) goto bad;
        }
        else if (kind == 'B') {
            for (size_t j = 0; j < arguments[i].capacity; ++j) {
                if (!Parrot_api_pmc_box_integer(b->interpreter, arguments[i].data[j], &element) ||
                    !Parrot_api_pmc_set_keyed_int(b->interpreter, views[i].data,
                        views[i].offset + (Parrot_Int)j, element)) goto bad;
            }
        }
    }
    return 1;
bad:
    return failed(error, capacity, "cannot commit managed host service output");
}

static void gateway(Parrot_PMC request)
{
    CmHostBridge *b = active;
    Parrot_PMC args, types = NULL, output = NULL, element;
    Parrot_Int count = 0;
    char *operation = NULL, error[2048] = "invalid managed host request";
    cm_host_value values[CM_HOST_MAX_CALL_ARGS] = {{0}}, result = {0};
    ArrayView views[CM_HOST_MAX_CALL_ARGS] = {{0}};
    const cm_host_descriptor *descriptor = NULL;
    size_t prefix = 0, collection_prefix = 0, native_count = 0;
    int ok = 0;
    if (!b || !request || request == b->null_value) return;
    if (!cm_pmc_field(b->interpreter, request, "operation", &element) ||
        !cm_pmc_text(b->interpreter, element, 128, &operation)) goto done;
    if (!strncmp(operation, "cmotive_tool_", 13)) {
        if (!b->options.tool_handler) {
            (void)failed(error, sizeof(error), "tool engine is unavailable in this interpreter");
            goto done;
        }
        ok = b->options.tool_handler(b->options.tool_context, b->interpreter,
            operation, request, &output, error, sizeof(error));
        goto done;
    }
    descriptor = cm_host_find(operation);
    if (!descriptor) { (void)failed(error, sizeof(error), "unknown managed host operation"); goto done; }
    prefix = cm_host_format_prefix(descriptor);
    if (!strcmp(operation, "cmotive_sys_io_format_arguments")) collection_prefix = 1;
    else if (!strcmp(operation, "cmotive_sys_io_sprintf_arguments")) collection_prefix = 2;
    if (!cm_pmc_field(b->interpreter, request, "arguments", &args) ||
        !Parrot_api_pmc_get_integer(b->interpreter, args, &count) || count < 0) goto done;
    if (prefix) {
        if ((size_t)count < prefix || (size_t)count - prefix > CM_HOST_MAX_FORMAT_ARGS) {
            (void)failed(error, sizeof(error), "formatted argument count exceeds its bounded capacity");
            goto done;
        }
    }
    else if (count > CM_HOST_MAX_ARGS || (size_t)count != strlen(descriptor->arguments)) goto done;
    native_count = (size_t)count;
    if (!strcmp(operation, "cmotive_sys_string_free")) {
        if (count != 1 || !Parrot_api_pmc_get_keyed_int(b->interpreter, args, 0, &element)) goto done;
        ok = release_managed_string(b, element, error, sizeof(error));
        goto done;
    }
    if (!cm_pmc_field(b->interpreter, request, "argument_types", &types)) goto done;
    if (prefix || collection_prefix) {
        Parrot_Int type_count;
        if (cm_pmc_is_null(b->interpreter, types) ||
            !Parrot_api_pmc_get_integer(b->interpreter, types, &type_count) || type_count != count) {
            (void)failed(error, sizeof(error), "formatted arguments require matching explicit type metadata");
            goto done;
        }
    }
    for (size_t i = 0; i < (collection_prefix ? collection_prefix : (size_t)count); ++i) {
        Parrot_PMC type = b->null_value;
        if (!Parrot_api_pmc_get_keyed_int(b->interpreter, args, (Parrot_Int)i, &element)) goto done;
        if (types && !cm_pmc_is_null(b->interpreter, types) &&
            !Parrot_api_pmc_get_keyed_int(b->interpreter, types, (Parrot_Int)i, &type)) goto done;
        if (prefix && i >= prefix) {
            if (!read_format_argument(b, element, type, &values[i], &views[i],
                    error, sizeof(error))) goto done;
        }
        else if (!read_argument(b, descriptor->arguments[i], element, type,
                &values[i], &views[i], error, sizeof(error))) goto done;
    }
    if (collection_prefix) {
        Parrot_PMC collection_type;
        if (!Parrot_api_pmc_get_keyed_int(b->interpreter, args, (Parrot_Int)collection_prefix, &element) ||
            !Parrot_api_pmc_get_keyed_int(b->interpreter, types, (Parrot_Int)collection_prefix, &collection_type) ||
            !read_format_collection(b, element, collection_type, values, views,
                collection_prefix, &native_count, error, sizeof(error))) goto done;
        descriptor = cm_host_find(collection_prefix == 1 ?
            "cmotive_sys_io_format_values" : "cmotive_sys_io_sprintf_values");
        if (!descriptor) goto done;
    }
    if (!cm_host_call(b->services, descriptor->name, values, native_count,
            &result, error, sizeof(error))) goto done;
    if (!return_value(b, &result, &output)) {
        (void)failed(error, sizeof(error), "cannot marshal managed host result"); goto done;
    }
    ok = commit_arguments(b, descriptor, values, views, native_count, error, sizeof(error));
done:
    if (!output) output = b->null_value;
    if (!ok && !error[0]) (void)failed(error, sizeof(error), "managed host operation failed");
    if (!ok) {
        /* A checked vtable access can fail inside a nested public API call.
         * Its diagnostic is now represented by this failed request. Consume
         * that API result so a caught gateway error cannot poison a later
         * successful program return. The outer VM exception is raised by the
         * bytecode caller after this callback returns. */
        Parrot_Int is_error, code;
        Parrot_PMC exception;
        Parrot_String message;
        (void)Parrot_api_get_result(b->interpreter, &is_error, &exception, &code, &message);
    }
    (void)cm_pmc_set_field(b->interpreter, request, "result", output);
    if (cm_pmc_box_text(b->interpreter, ok ? "" : error, &element))
        (void)cm_pmc_set_field(b->interpreter, request, "error", element);
    if (Parrot_api_pmc_box_integer(b->interpreter, ok, &element))
        (void)cm_pmc_set_field(b->interpreter, request, "ok", element);
    for (size_t i = 0; i < CM_HOST_MAX_CALL_ARGS; ++i) cm_host_value_clear(&values[i]);
    cm_host_value_clear(&result);
    free(operation);
}

int cm_host_bridge_open(Parrot_PMC interpreter, int argc, const char *const *argv,
    const CmHostOptions *options, CmHostBridge **bridge, char *error, size_t capacity)
{
    CmHostBridge *b;
    Parrot_PMC nci, wrapped, launch, program;
    Parrot_String signature, name;
    void (*function)(Parrot_PMC) = gateway;
    void *address = NULL;
    _Static_assert(sizeof(function) == sizeof(address), "Parrot NCI requires compatible code and data pointer sizes");
    *bridge = NULL;
    if (active && active->depth >= 16)
        return failed(error, capacity, "nested interpreter limit exceeded");
    b = calloc(1, sizeof(*b));
    if (!b) return failed(error, capacity, "out of memory creating host context");
    b->interpreter = interpreter;
    b->argc = argc; b->argv = argv;
    b->previous = active; b->depth = active ? active->depth + 1 : 1;
    if (options) b->options = *options;
    b->services = cm_host_create(stdin, stdout, stderr);
    memcpy(&address, &function, sizeof(address));
    if (!b->services || !Parrot_api_pmc_null(interpreter, &b->null_value) ||
        !cm_pmc_new(interpreter, "Hash", &b->owner) ||
        !Parrot_api_pmc_keep_alive(interpreter, b->owner, 1) ||
        !cm_pmc_new(interpreter, "NCI", &nci) ||
        !Parrot_api_wrap_pointer(interpreter, address, 0, &wrapped) ||
        !Parrot_api_string_import_ascii(interpreter, "vP", &signature) ||
        !Parrot_api_pmc_set_keyed_string(interpreter, nci, signature, wrapped) ||
        !Parrot_api_string_import_ascii(interpreter, "__cmotive_host_v1", &name) ||
        !Parrot_api_set_compiler(interpreter, name, nci) ||
        !cm_pmc_new(interpreter, "Hash", &launch) ||
        !cm_pmc_box_text(interpreter, b->options.program_path ? b->options.program_path : "", &program) ||
        !cm_pmc_set_field(interpreter, launch, "program_path", program) ||
        !Parrot_api_string_import_ascii(interpreter, "__cmotive_launch_v1", &name) ||
        !Parrot_api_set_compiler(interpreter, name, launch)) {
        cm_host_destroy(b->services); free(b);
        return failed(error, capacity, "cannot register managed host gateway");
    }
    active = b;
    *bridge = b;
    return 1;
}

void cm_host_bridge_close(CmHostBridge *bridge)
{
    if (!bridge) return;
    if (active == bridge) active = bridge->previous;
    cm_host_destroy(bridge->services);
    free(bridge);
}
