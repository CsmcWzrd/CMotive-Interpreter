/* Copyright 2026 CMotive contributors. Boost Software License 1.0.
 * This adapter calls the public Parrot embedding API. No Parrot source is
 * relicensed; the linked runtime is Artistic License 2.0.
 */
#include "parrot_bridge.h"
#include "platform.h"
#include "host_bridge.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "parrot/api.h"
#include "parrot/pbcversion.h"
#include "imcc/api.h"

#define CM_MAX_PBC (64u * 1024u * 1024u)
#define CM_MAX_MODULES 128u
/* Public Parrot 8.2 embedding flag, include/parrot/interpreter.h. API-created
 * master interpreters otherwise intentionally retain their entire allocation. */
#define CM_PARROT_DESTROY_FLAG 0x200

static int fail(char *error, size_t capacity, const char *message)
{
    if (error && capacity) (void)snprintf(error, capacity, "%s", message);
    return 0;
}

static void append_backtrace(char *error, size_t capacity, const char *backtrace)
{
    static const char truncated[] = "\n[call stack truncated]";
    size_t used;
    int written;
    if (!error || !capacity || !backtrace || !*backtrace) return;
    used = strlen(error);
    if (used >= capacity) return;
    written = snprintf(error + used, capacity - used, "\nCall stack:\n%s", backtrace);
    if (written >= 0 && (size_t)written >= capacity - used &&
        capacity > sizeof(truncated))
        memcpy(error + capacity - sizeof(truncated), truncated, sizeof(truncated));
}

/* On a normal Parrot `exit`, is_error is false and the requested exit code is
 * available even though the execution API itself returns false. */
static int result(Parrot_PMC interp, int execution, int *status,
                  char *error, size_t capacity)
{
    Parrot_Int is_error = 1, code = 1;
    Parrot_PMC exception = NULL;
    Parrot_String message = NULL, backtrace = NULL;
    char *text = NULL;
    int retained = 0;
    if (!Parrot_api_get_result(interp, &is_error, &exception, &code, &message))
        return fail(error, capacity, "Cannot retrieve Parrot error state");
    if (execution && !is_error) {
        if (status) *status = (int)code;
        return 1;
    }
    /* get_result cleared the final-exception root. Pin it before any string
     * export/backtrace allocation; do not use its message if pinning failed. */
    if (is_error && !cm_pmc_is_null(interp, exception)) {
        retained = Parrot_api_pmc_keep_alive(interp, exception, 1);
        if (!retained)
            return fail(error, capacity, "Cannot retain Parrot exception for diagnostics");
    }
    if (message && Parrot_api_string_export_ascii(interp, message, &text) && text) {
        (void)fail(error, capacity, text);
        (void)Parrot_api_string_free_exported_ascii(interp, text);
    }
    else (void)fail(error, capacity, "Parrot rejected the bytecode operation");
    /* get_result clears the VM's final-exception root. Retain that object while
     * the public backtrace API allocates its result, then release both exports
     * before interpreter destruction. Runtime frames are truthful PBC/PIR
     * locations; this does not claim original CMotive source-line mapping. */
    if (retained) {
        text = NULL;
        if (Parrot_api_get_exception_backtrace(interp, exception, &backtrace) &&
            backtrace && Parrot_api_string_export_ascii(interp, backtrace, &text) && text) {
            /* The pinned public API emits the current stack followed by saved
             * stacks newest first. Report the original failure, rather than
             * the final compiler cleanup/forwarding helper. Each CMotive
             * exception stores only one original snapshot. */
            static const char separator[] = "\nthrown from:\n";
            const char *original = text, *next;
            while ((next = strstr(original, separator)) != NULL)
                original = next + sizeof(separator) - 1;
            append_backtrace(error, capacity, original);
        }
        if (text) (void)Parrot_api_string_free_exported_ascii(interp, text);
        (void)Parrot_api_pmc_keep_alive(interp, exception, 0);
    }
    return 0;
}

static int start(Parrot_PMC *interp, void *stack_top, int deterministic,
                 char *error, size_t capacity)
{
    Parrot_Init_Args args;
    memset(&args, 0, sizeof(args));
    args.stacktop = stack_top;
    if (deterministic) args.hash_seed = 0x434d4f54u;
    *interp = NULL;
    if (!Parrot_api_make_interpreter(NULL, CM_PARROT_DESTROY_FLAG, &args, interp))
        return fail(error, capacity, "Cannot initialize embedded Parrot VM");
    /* The bounds-checking core is the conservative default. It is not a
     * security sandbox and does not make hostile PBC safe to execute. */
    if (!Parrot_api_set_runcore(*interp, "bounds", 0))
        return result(*interp, 0, NULL, error, capacity);
    return 1;
}

static void drain_result(Parrot_PMC interpreter)
{
    Parrot_Int is_error, code;
    Parrot_PMC exception;
    Parrot_String message;
    /* Clear any retained final exception before full destruction. Preserve
     * the caller's original status/diagnostic, including compiler failures. */
    if (interpreter)
        (void)Parrot_api_get_result(interpreter, &is_error, &exception, &code, &message);
}

int cm_parrot_validate(const unsigned char *bytes, size_t size,
                       char *error, size_t capacity)
{
    static const unsigned char magic[8] = {0xfe, 'P', 'B', 'C', '\r', '\n', 0x1a, '\n'};
    if (!bytes || size < 32 || size > CM_MAX_PBC)
        return fail(error, capacity, "Invalid Parrot bytecode size");
    if (memcmp(bytes, magic, sizeof(magic)))
        return fail(error, capacity, "Member is not Parrot bytecode");
    if (bytes[14] != PARROT_PBC_MAJOR || bytes[15] != PARROT_PBC_MINOR)
        return fail(error, capacity, "Unsupported Parrot bytecode version; rebuild this archive");
    if ((bytes[8] != 4 && bytes[8] != 8) || bytes[9] > 1 || bytes[10] > 2)
        return fail(error, capacity, "Invalid Parrot bytecode architecture header");
    /* CMotive's embedded compiler emits UUID-free packfiles. Upstream 8.2's
     * optional UUID reader mixes an opcode-pointer offset with a byte count;
     * never enter that unneeded path with archive-supplied values. */
    if (bytes[16] || bytes[17])
        return fail(error, capacity, "UUID-bearing Parrot bytecode is not supported; rebuild this archive");
    if ((size % bytes[8]) != 0 || (size_t)bytes[17] > size - 18)
        return fail(error, capacity, "Truncated Parrot bytecode header");
    return 1;
}

int cm_parrot_compile(const char *pir_path, const char *pbc_path,
                      char *error, size_t capacity)
{
    Parrot_PMC interp = NULL, compiler = NULL, bytecode = NULL, method = NULL, call = NULL;
    Parrot_String input = NULL, serialized = NULL, method_name = NULL, virtual_path = NULL;
    Parrot_Int bytecode_size = 0;
    char *packed_bytes = NULL;
    unsigned char *source = NULL;
    size_t source_size = 0;
    int stack_top = 0, ok = 0;
    if (error && capacity) error[0] = 0;
    if (!pir_path || !pbc_path) return fail(error, capacity, "Missing compiler path");
    if (!cm_read_file(pir_path, CM_MAX_PBC, &source, &source_size, error, capacity)) goto done;
    if (!start(&interp, &stack_top, 1, error, capacity)) goto done;
    if (!imcc_get_pir_compreg_api(interp, 1, &compiler) ||
        !Parrot_api_string_import_binary(interp, source, (Parrot_Int)source_size, "utf8", &input) ||
        !Parrot_api_string_import_ascii(interp, "compile", &method_name) ||
        !Parrot_api_string_import_ascii(interp, "cmotive-generated.pir", &virtual_path) ||
        !Parrot_api_pmc_find_method(interp, compiler, method_name, &method) ||
        !Parrot_api_pmc_new_call_object(interp, &call) ||
        !Parrot_api_pmc_setup_signature(interp, call, "PiSS->P", compiler, input, virtual_path) ||
        !Parrot_api_pmc_invoke(interp, method, call) ||
        !Parrot_api_pmc_get_keyed_int(interp, call, 0, &bytecode) ||
        !Parrot_api_serialize_bytecode_pmc(interp, bytecode, &serialized) ||
        !Parrot_api_string_byte_length(interp, serialized, &bytecode_size) ||
        !Parrot_api_string_export_ascii(interp, serialized, &packed_bytes)) {
        (void)result(interp, 0, NULL, error, capacity);
        goto done;
    }
    /* Despite the historical export_ascii API name, upstream exports the
     * current representation unchanged. serialize_bytecode_pmc returns a
     * binary-encoded STRING; use its explicit byte length, never strlen(). */
    if (bytecode_size <= 0 || (size_t)bytecode_size > CM_MAX_PBC || !packed_bytes) {
        (void)fail(error, capacity, "Invalid generated bytecode size");
        goto done;
    }
    ok = cm_write_file_private(pbc_path, packed_bytes, (size_t)bytecode_size,
                               error, capacity);
done:
    if (packed_bytes) (void)Parrot_api_string_free_exported_ascii(interp, packed_bytes);
    drain_result(interp);
    if (interp && !Parrot_api_destroy_interpreter(interp) && ok)
        ok = fail(error, capacity, "Parrot compiler cleanup failed");
    free(source);
    return ok;
}

int cm_parrot_run_host(const unsigned char *const *modules, const size_t *sizes,
                  size_t count, size_t main_index, int argc,
                  const char *const *argv, const CmHostOptions *options, int *exit_status,
                  char *error, size_t capacity)
{
    Parrot_PMC interp = NULL, args = NULL, main_sub = NULL;
    CmHostBridge *host = NULL;
    Parrot_PMC *bytecode = NULL;
    unsigned char **aligned = NULL;
    size_t i, total = 0;
    int stack_top = 0, ok = 0;
    if (error && capacity) error[0] = 0;
    if (exit_status) *exit_status = 1;
    if (!modules || !sizes || !count || count > CM_MAX_MODULES ||
        main_index >= count || argc < 0 || argc > 65536 || (argc && !argv) || !exit_status)
        return fail(error, capacity, "Invalid runtime arguments");
    for (int arg = 0; arg < argc; ++arg)
        if (!argv[arg] || strlen(argv[arg]) > 1048576)
            return fail(error, capacity, "Invalid or oversized runtime argument");
    /* Validate every header before creating a VM or running an initializer. */
    for (i = 0; i < count; ++i) {
        if (!cm_parrot_validate(modules[i], sizes[i], error, capacity)) return 0;
        if (sizes[i] > CM_MAX_PBC - total)
            return fail(error, capacity, "Total bytecode exceeds 64 MiB runtime limit");
        total += sizes[i];
    }
    aligned = (unsigned char **)calloc(count, sizeof(*aligned));
    bytecode = (Parrot_PMC *)calloc(count, sizeof(*bytecode));
    if (!aligned || !bytecode) {
        (void)fail(error, capacity, "Out of memory preparing bytecode modules");
        goto done;
    }
    for (i = 0; i < count; ++i) {
        aligned[i] = (unsigned char *)malloc(sizes[i]);
        if (!aligned[i]) {
            (void)fail(error, capacity, "Out of memory aligning bytecode");
            goto done;
        }
        memcpy(aligned[i], modules[i], sizes[i]);
    }
    if (!start(&interp, &stack_top, 0, error, capacity)) goto done;
    if (!cm_host_bridge_open(interp, argc, argv, options, &host, error, capacity)) goto done;
    /* Unpack all modules before making any initializer runnable. malloc keeps
     * the storage opcode-aligned, including when archive entries were not. */
    for (i = 0; i < count; ++i) {
        if (!Parrot_api_load_bytecode_bytes(interp, aligned[i],
                    (Parrot_Int)sizes[i], &bytecode[i]) ||
            !Parrot_api_pmc_keep_alive(interp, bytecode[i], 1)) {
            (void)result(interp, 0, NULL, error, capacity);
            goto done;
        }
    }
    for (i = 0; i < count; ++i) {
        if (i == main_index) continue;
        if (!Parrot_api_ready_bytecode(interp, bytecode[i], &main_sub)) {
            (void)result(interp, 0, NULL, error, capacity);
            goto done;
        }
    }
    if (!cm_pmc_new(interp, "ResizablePMCArray", &args)) {
        (void)result(interp, 0, NULL, error, capacity);
        goto done;
    }
    for (int arg = 0; arg < argc; ++arg) {
        Parrot_PMC value;
        if (!cm_pmc_box_text(interp, argv[arg], &value) ||
            !Parrot_api_pmc_set_keyed_int(interp, args, arg, value)) {
            (void)result(interp, 0, NULL, error, capacity);
            goto done;
        }
    }
    /* Exit 0 can return true from the API while retaining an exit exception.
     * Always retrieve it; this also makes full interpreter teardown possible. */
    (void)Parrot_api_run_bytecode(interp, bytecode[main_index], args);
    ok = result(interp, 1, exit_status, error, capacity);
done:
    drain_result(interp);
    if (interp && !Parrot_api_destroy_interpreter(interp) && ok)
        ok = fail(error, capacity, "Parrot runtime cleanup failed");
    cm_host_bridge_close(host);
    if (aligned) for (i = 0; i < count; ++i) free(aligned[i]);
    free(aligned);
    free(bytecode);
    return ok;
}

int cm_parrot_run(const unsigned char *const *modules, const size_t *sizes,
                  size_t count, size_t main_index, int argc,
                  const char *const *argv, int *exit_status,
                  char *error, size_t capacity)
{
    return cm_parrot_run_host(modules, sizes, count, main_index, argc, argv,
                              NULL, exit_status, error, capacity);
}

const char *cm_parrot_version(void)
{
    return "Parrot 8.2.0-devel / PBC 13.1 (Artistic License 2.0)";
}
