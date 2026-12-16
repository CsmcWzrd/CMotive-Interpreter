/* Public API reentry from a host callback. Boost Software License 1.0. */
#include "parrot/api.h"
#include "imcc/api.h"
#include "platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static Parrot_PMC current;
static int callbacks, recover_error, callback_failure;
static unsigned checks;
static void require(int ok, const char *message) {
    ++checks;
    if (!ok) { fprintf(stderr, "FAIL: %s\n", message); exit(1); }
}
static int pmc_new(const char *type, Parrot_PMC *out) {
    Parrot_String name;
    Parrot_PMC key, klass;
    return Parrot_api_string_import_ascii(current, type, &name) &&
        Parrot_api_pmc_box_string(current, name, &key) &&
        Parrot_api_pmc_get_class(current, key, &klass) &&
        Parrot_api_pmc_new_from_class(current, klass, NULL, out);
}
static void string_exports(void) {
    static const unsigned char empty[] = "";
    static const unsigned char plain[] = "text";
    static const unsigned char utf8[] = {0xce, 0xbc};
    static const unsigned char embedded[] = {'a', 0, 'b'};
    static const struct {
        const char *encoding;
        const unsigned char *bytes;
        Parrot_Int length, terminator;
    } cases[] = {
        {"ascii", empty, 0, 1}, {"utf8", empty, 0, 1},
        {"utf16", empty, 0, 2}, {"ucs4", empty, 0, 4},
        {"ascii", plain, 4, 1}, {"utf8", utf8, 2, 1},
        {"utf8", embedded, 3, 1}
    };
    size_t test;
    for (test = 0; test < sizeof(cases) / sizeof(cases[0]); ++test) {
        Parrot_String input = NULL, output = NULL;
        Parrot_PMC boxed = NULL;
        Parrot_Int length = -1, unit;
        char *exported = NULL;
        require(Parrot_api_string_import_binary(current, cases[test].bytes,
                    cases[test].length, cases[test].encoding, &input), "import encoded string including empty input");
        require(Parrot_api_pmc_box_string(current, input, &boxed), "box encoded string");
        require(Parrot_api_pmc_get_string(current, boxed, &output), "get encoded string from PMC");
        require(Parrot_api_string_byte_length(current, output, &length), "get exported byte length");
        require(length == cases[test].length, "preserve exact encoded byte length");
        require(Parrot_api_string_export_ascii(current, output, &exported), "export empty or nonempty string");
        require(exported != NULL, "empty string still owns nonnull terminated export storage");
        require(memcmp(exported, cases[test].bytes, (size_t)length) == 0, "preserve nonempty and embedded-NUL bytes");
        for (unit = 0; unit < cases[test].terminator; ++unit)
            require(exported[length + unit] == 0, "write every encoding terminator byte");
        require(Parrot_api_string_free_exported_ascii(current, exported), "free exported string");
    }
}
static void host_call(Parrot_PMC request) {
    Parrot_PMC number = NULL, compiler = NULL;
    Parrot_String key = NULL;
    ++callbacks;
    if (!Parrot_api_string_import_ascii(current, "value", &key) ||
        !Parrot_api_pmc_box_integer(current, 42, &number) ||
        !Parrot_api_pmc_set_keyed_string(current, request, key, number) ||
        !imcc_get_pir_compreg_api(current, 1, &compiler)) callback_failure = 1;
    if (recover_error) {
        Parrot_String rejected = NULL, error_text = NULL;
        Parrot_PMC exception = NULL;
        Parrot_Int is_error = 0, code = 0;
        if (Parrot_api_string_import_binary(current, (const unsigned char *)"x", 1,
                "cmotive-invalid-encoding", &rejected)) callback_failure = 1;
        if (!Parrot_api_get_result(current, &is_error, &exception, &code, &error_text) ||
            !is_error || !exception) callback_failure = 1;
        /* A second successful API call must preserve the original run target. */
        if (!Parrot_api_pmc_set_keyed_string(current, request, key, number)) callback_failure = 1;
    }
}
int main(int argc, char **argv) {
    int test;
    require(argc == 2, "expected callback fixture directory");
    for (test = 0; test < 8; ++test) {
        Parrot_Init_Args init;
        Parrot_PMC nci = NULL, wrapped = NULL, bytecode = NULL, args = NULL, exception = NULL;
        Parrot_String signature = NULL, name = NULL, message = NULL;
        Parrot_Int is_error = 1, code = -1;
        unsigned char *pbc = NULL;
        size_t size = 0;
        char path[8192], error[2048];
        void (*function)(Parrot_PMC) = host_call;
        void *address = NULL;
        int returned;
        memset(&init, 0, sizeof(init)); init.stacktop = &init;
        callbacks = 0; callback_failure = 0; recover_error = test >= 4;
        require(Parrot_api_make_interpreter(NULL, 0x200, &init, &current), "create callback VM");
        if (!test) string_exports();
        require(pmc_new("NCI", &nci), "create NCI");
        _Static_assert(sizeof(function) == sizeof(address), "NCI pointer ABI");
        memcpy(&address, &function, sizeof(address));
        require(Parrot_api_wrap_pointer(current, address, 0, &wrapped), "wrap callback pointer");
        require(Parrot_api_string_import_ascii(current, "vP", &signature), "callback signature");
        require(Parrot_api_pmc_set_keyed_string(current, nci, signature, wrapped), "bind callback thunk");
        require(Parrot_api_string_import_ascii(current, "cmotive-callback-test", &name), "callback name");
        require(Parrot_api_set_compiler(current, name, nci), "register callback");
        snprintf(path, sizeof(path), "%s/callback-%d.pbc", argv[1], test % 4);
        require(cm_read_file(path, 1024 * 1024, &pbc, &size, error, sizeof(error)), error);
        require(Parrot_api_load_bytecode_bytes(current, pbc, (Parrot_Int)size, &bytecode), "load callback PBC");
        require(Parrot_api_pmc_wrap_string_array(current, 0, NULL, &args), "callback argv");
        returned = Parrot_api_run_bytecode(current, bytecode, args);
        require(callbacks == 1 && !callback_failure, "host API calls complete and restore callback state");
        require(Parrot_api_get_result(current, &is_error, &exception, &code, &message), "retrieve program result after callback");
        if (test % 4 == 2)
            require(!returned && is_error && exception && message, "program exception returns to host");
        else
            require(!is_error && code == (test % 4 == 1 ? 7 : 0), "program exit/return reaches host with exact status");
        require(Parrot_api_destroy_interpreter(current), "destroy callback VM after result cleared");
        current = NULL; free(pbc);
    }
    printf("PASS: %u public API callback checks across exit0, exit7, exception, return, and recovered API errors\n", checks);
    return 0;
}
