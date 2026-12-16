/* Deterministic parser/emitter mutation harness. Boost Software License 1.0.
 * No Parrot execution; accepted inputs are checked for output invariants.
 * Sanitizers detect memory/undefined behavior, not full language correctness.
 */
#include "compiler.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_SOURCE 4096
static uint64_t seed = UINT64_C(0x434d4f5449564532);
static unsigned cases, accepted, rejected, checks;
static uint32_t random32(void)
{
    seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17;
    return (uint32_t)(seed >> 16);
}
static void require(int ok, const char *message, const char *source, const char *detail)
{
    ++checks;
    if (!ok) {
        fprintf(stderr, "FAIL after case %u: %s\n%s\nSource:\n%s\n", cases, message,
                detail ? detail : "", source ? source : "");
        exit(1);
    }
}

/* expected is -1 for arbitrary mutations, 0 for valid, 1 for rejected. */
static void run(const char *source, const char *interfaces, int library,
                int expected, size_t error_size)
{
    CmCompileResult out;
    char error[1024];
    int rc;
    memset(&out, 0, sizeof(out)); memset(error, 0x55, sizeof(error));
    ++cases;
    rc = cm_compile(source, "fuzz-input.CMOT", interfaces, library, &out,
                    error_size ? error : NULL, error_size);
    require(error_size <= sizeof(error), "harness error-buffer bound", source, "");
    if (error_size) require(memchr(error, 0, error_size) != NULL,
                            "bounded diagnostic terminator", source, "");
    if (!rc) {
        ++accepted;
        require(out.pir && out.interface_text && out.exports && out.imports,
                "successful compiler owns complete output", source, "");
        require(out.export_count > 0 && out.export_count <= 32768,
                "bounded nonempty export table", source, "");
        require(out.import_count <= 32768, "bounded import table", source, "");
        require(out.has_main == !library, "package entry-point invariant", source, "");
        require(strstr(out.pir, ".sub ") != NULL, "PIR has callable code", source, "");
        require(strlen(out.pir) <= 64u*1024u*1024u, "bounded generated PIR", source, "");
    }
    else {
        ++rejected;
        require(!out.pir && !out.interface_text && !out.exports && !out.imports,
                "failed compiler releases partial result", source, "");
    }
    if (expected >= 0) require((rc != 0) == expected,
                               expected ? "invalid input must reject" : "valid input must compile",
                               source, error_size ? error : "diagnostic disabled");
    cm_compile_free(&out);
    cm_compile_free(&out);
    require(!out.pir && !out.interface_text && !out.exports && !out.imports,
            "idempotent result cleanup", source, "");
}

static void mutate(char *buf)
{
    static const char alphabet[] = "{}[]();,.:+-*/%<>=!~&|^?\"' \t\n_0123456789AaZz";
    static const char *tokens[] = {"Class", "Inherits", "Public", "Private", "Protected", "I32", "I64",
        "U64", "Double", "Return", "main", "New", "Delete", "This", "Const", "Void", "Null",
        "0", "1", "-1", "0xffffffffffffffff", "1e9999", "::", "*", "&", "(", ")", "[", "]", "{", "}", ";", "/*", "\""};
    unsigned k, count = 1 + random32()%8;
    for (k = 0; k < count; ++k) {
        size_t n = strlen(buf), at = n ? random32() % n : 0;
        unsigned op = random32() % 5;
        if (op == 0 && n) {
            buf[at] = alphabet[random32() % (sizeof(alphabet)-1)];
        }
        else if (op == 1 && n) {
            size_t remove = 1 + random32() % (n-at);
            memmove(buf+at, buf+at+remove, n-at-remove+1);
        }
        else if (op == 2) {
            const char *s = tokens[random32()%(sizeof(tokens)/sizeof(tokens[0]))];
            size_t len = strlen(s);
            if (n + len + 1 < MAX_SOURCE) {
                memmove(buf+at+len, buf+at, n-at+1); memcpy(buf+at, s, len);
            }
        }
        else if (op == 3 && n) {
            buf[at] = (char)(1 + random32()%255);
        }
        else if (n) {
            size_t len = 1 + random32()%(n-at);
            if (n + len + 1 < MAX_SOURCE) {
                char copy[MAX_SOURCE];
                memcpy(copy, buf+at, len);
                memmove(buf+at+len, buf+at, n-at+1); memcpy(buf+at, copy, len);
            }
        }
    }
}

int main(void)
{
    static const char *valid[] = {
        "I32 main () { Return 0; }",
        "I32 Add a : I32 b : I32 () { Return a+b; } I32 main () { Return Add(19,23); }",
        "I32 main () { a : I64[4] = {1,2,3,4}; i : I32 = 0; sum : I64 = 0; While(i<4){sum+=a[i];i++;} Return sum==10?0:1; }",
        "Class Box { Public { value:I32=7; Block I32 Read () { Return This.value; } } }; I32 main () { b:Box; Return b.Read(); }",
        "Void Store p:I32* value:I32 () { *p=value; } I32 main () { value:I32=0; Store(&value,42); Return value; }",
        "I32 main () { x:Double=0.25; y:Double=0.5; Return x+y==0.75?0:1; }"
    };
    static const char *invalid[] = {
        "", "I32 main () {", "I32 main () { Return unknown; }",
        "I32 main () { x:I32[0]; Return 0; }",
        "I32 main () { x:I32[-1]; Return 0; }",
        "I32 main () { x:I32[99999999999999999999999999999]; Return 0; }",
        "Class A Inherits A { Public {} }; I32 main () { Return 0; }",
        "Class A Inherits B { Public {} }; Class B Inherits A { Public {} }; I32 main () { Return 0; }",
        "Class A { Public { a:A; } }; I32 main () { Return 0; }",
        "I32 main () { Return \"unterminated; }",
        "I32 main () { Return 1; } /* unterminated",
        "I32 main () { Return 1e999999; }",
        "I32 main () { Return 0; } I32 main () { Return 1; }",
        "I32 main () { Break; Return 0; }",
        "I32 main () { Continue; Return 0; }"
    };
    char text[MAX_SOURCE];
    unsigned i;
    for (i = 0; i < sizeof(valid)/sizeof(valid[0]); ++i)
        run(valid[i], "", 0, 0, sizeof(text)/4);
    for (i = 0; i < sizeof(invalid)/sizeof(invalid[0]); ++i)
        run(invalid[i], "", 0, 1, 1024);
    for (i = 0; i < 1200; ++i) {
        snprintf(text, sizeof(text), "%s", valid[random32()%(sizeof(valid)/sizeof(valid[0]))]);
        mutate(text);
        run(text, "", (int)(random32()%2), -1, i%11==0 ? 0 : i%7==0 ? 1 : 1024);
    }
    for (i = 0; i < 200; ++i) {
        snprintf(text, sizeof(text), "Package Imported; Class Value { Public { value:I64; I64 Read (); } }; I32 ReadValue ();\n");
        mutate(text);
        run(valid[0], text, 0, -1, 1024);
    }
    for (i = 1; i <= 320; i += 7) {
        size_t at = 0;
        unsigned j;
        at += (size_t)snprintf(text+at, sizeof(text)-at, "I32 main () { Return ");
        for (j = 0; j < i; ++j) text[at++] = '(';
        text[at++] = '1';
        for (j = 0; j < i; ++j) text[at++] = ')';
        strcpy(text+at, "; }");
        run(text, "", 0, -1, 1024);
    }
    for (i = 1; i <= 320; i += 7) {
        size_t at = 0;
        unsigned j;
        at += (size_t)snprintf(text+at, sizeof(text)-at, "I32 main () { ");
        for (j = 0; j < i; ++j) text[at++] = '{';
        memcpy(text+at, "Return 0;", 9); at += 9;
        for (j = 0; j < i; ++j) text[at++] = '}';
        strcpy(text+at, " }");
        run(text, "", 0, -1, 1024);
    }
    printf("PASS: %u compiler mutation/boundary cases, %u accepted, %u rejected, %u checks\n",
            cases, accepted, rejected, checks);
    return 0;
}
