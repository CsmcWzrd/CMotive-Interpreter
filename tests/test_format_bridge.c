/* Typed formatted-output gateway, native shape checks and recovery. BSL-1.0. */
#include "parrot_bridge.h"
#include "platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned checks;
static void require(int condition, const char *what, const char *detail)
{
    ++checks;
    if (!condition) {
        fprintf(stderr, "FAIL: %s: %s\n", what, detail ? detail : "");
        exit(1);
    }
}

/* These fixtures call the real public gateway from real PBC. Compiler tests
 * separately cover source typing and borrowed managed-owner lifetime checks. */
static const char helpers[] =
    ".sub 'chars'\n .param string text\n"
    " $P0 = new ['ResizablePMCArray']\n $I0 = length text\n $I1 = 0\n"
    "again:\n if $I1 >= $I0 goto done\n $I2 = ord text, $I1\n"
    " $P0[$I1] = $I2\n inc $I1\n goto again\n"
    "done:\n $P0[$I0] = 0\n $P1 = new ['Hash']\n"
    " $P1['__data'] = $P0\n $P1['__offset'] = 0\n .return ($P1)\n.end\n"
    ".sub 'text'\n .param pmc pointer\n $P0 = pointer['__data']\n"
    " $I0 = pointer['__offset']\n $S0 = ''\n"
    "again:\n $I1 = $P0[$I0]\n unless $I1 goto done\n"
    " $S1 = chr $I1\n concat $S0, $S0, $S1\n inc $I0\n goto again\n"
    "done:\n .return ($S0)\n.end\n"
    ".sub 'cell'\n .param pmc value\n $P0 = new ['ResizablePMCArray']\n"
    " $P0[0] = value\n .return ($P0)\n.end\n"
    ".sub 'collection'\n $P0 = new ['Hash']\n $P0['__deleted'] = 0\n"
    " $P1 = box 0\n $P1 = 'cell'($P1)\n $P0['_count'] = $P1\n"
    " $P2 = new ['ResizablePMCArray']\n $P2 = 32\n $P3 = new ['Hash']\n"
    " $P3['__data'] = $P2\n $P3['__offset'] = 0\n"
    " $P3 = 'cell'($P3)\n $P0['_values'] = $P3\n .return ($P0)\n.end\n"
    ".sub 'invoke'\n .param string operation\n .param pmc arguments\n"
    " .param pmc types\n $P0 = compreg '__cmotive_host_v1'\n"
    " $P1 = new ['Hash']\n $P1['operation'] = operation\n"
    " $P1['arguments'] = arguments\n $P1['argument_types'] = types\n"
    " $P0($P1)\n .return ($P1)\n.end\n";

static const char setup[] =
    ".sub 'cmotive_entry' :main\n"
    " $P10 = 'chars'('unchanged')\n $P11 = $P10['__data']\n $P11 = 128\n"
    " $I0 = 10\nclear_buffer:\n $P11[$I0] = 0\n inc $I0\n if $I0 < 128 goto clear_buffer\n"
    " $P11 = 'chars'('%s:%u:%d:%.1f')\n $P12 = 'chars'('ok')\n"
    " $P1 = new ['ResizablePMCArray']\n $P2 = new ['ResizablePMCArray']\n"
    " $P1[0] = $P10\n $P1[1] = $P11\n $P1[2] = $P12\n"
    " $P1[3] = -1\n $P1[4] = -7\n $P1[5] = 2.5\n"
    " $P2[0] = 'Char*'\n $P2[1] = 'Char*'\n $P2[2] = 'Char*'\n"
    " $P2[3] = 'U64'\n $P2[4] = 'I64'\n $P2[5] = 'Double'\n"
    " $S10 = 'cmotive_sys_io_sprintf_values'\n";

static const char collection_setup[] =
    " $P20 = 'collection'()\n $P1 = 3\n $P2 = 3\n $P1[2] = $P20\n"
    " $P2[2] = 'Sys::IO::FormatArguments*'\n"
    " $P11 = 'chars'('literal%%')\n $P1[1] = $P11\n"
    " $S10 = 'cmotive_sys_io_sprintf_arguments'\n";

static const char one_record[] =
    " $P21 = $P20['_count']\n $P21[0] = 1\n"
    " $P21 = $P20['_values']\n $P21 = $P21[0]\n $P21 = $P21['__data']\n"
    " $P22 = new ['Hash']\n $P22['__deleted'] = 0\n"
    " $P23 = box 1\n $P23 = 'cell'($P23)\n $P22['kind'] = $P23\n"
    " $P23 = box -42\n $P23 = 'cell'($P23)\n $P22['signed_value'] = $P23\n"
    " $P21[0] = $P22\n $P11 = 'chars'('%d')\n $P1[1] = $P11\n";

int main(int argc, char **argv)
{
    static const struct {
        const char *name, *mutation, *expected;
        int collection, record;
    } cases[] = {
        {"mixed typed values preserve uint64", "", "ok:18446744073709551615:-7:2.5", 0, 0},
        {"missing types", " null $P2\n", NULL, 0, 0},
        {"short types", " $P2 = 5\n", NULL, 0, 0},
        {"extra types", " $P2[6] = 'I64'\n", NULL, 0, 0},
        {"unknown scalar type", " $P2[3] = 'Int128'\n", NULL, 0, 0},
        {"opaque address is not a value", " $P2[3] = 'Void*'\n", NULL, 0, 0},
        {"null numeric value", " null $P5\n $P1[3] = $P5\n", NULL, 0, 0},
        {"signed tag cannot satisfy unsigned conversion", " $P2[3] = 'I64'\n", NULL, 0, 0},
        {"floating tag cannot satisfy integer conversion", " $P2[4] = 'Double'\n", NULL, 0, 0},
        {"foreign extended representation", " $P2[5] = 'Ldouble'\n", NULL, 0, 0},
        {"string without terminator", " $P5 = $P12['__data']\n $P5 = 2\n", NULL, 0, 0},
        {"string outside allocation", " $P12['__offset'] = 4\n", NULL, 0, 0},
        {"late format error preserves destination", " $P11 = 'chars'('%s:%u:%d:%q')\n $P1[1] = $P11\n", NULL, 0, 0},
        {"missing value", " $P1 = 5\n $P2 = 5\n", NULL, 0, 0},
        {"extra value", " $P1[6] = 9\n $P2[6] = 'I64'\n", NULL, 0, 0},
        {"destination capacity failure", " $P5 = $P10['__data']\n $P5 = 10\n", NULL, 0, 0},
        {"dynamic width and precision", " $P11 = 'chars'('%*.*f')\n $P1[1] = $P11\n"
            " $P1 = 5\n $P2 = 5\n $P1[2] = 8\n $P1[3] = 2\n $P1[4] = 2.5\n"
            " $P2[2] = 'I64'\n $P2[3] = 'I64'\n $P2[4] = 'Double'\n", "    2.50", 0, 0},
        {"unsigned dynamic width rejected", " $P11 = 'chars'('%*u')\n $P1[1] = $P11\n"
            " $P1 = 4\n $P2 = 4\n $P1[2] = 8\n $P2[2] = 'U64'\n", NULL, 0, 0},
        {"destination source alias snapshot", " $P11 = 'chars'('[%.3s]')\n $P1[1] = $P11\n"
            " $P1 = 3\n $P2 = 3\n $P1[2] = $P10\n", "[unc]", 0, 0},
        {"destination format alias snapshot", " $P10 = 'chars'('--%s--')\n $P1[0] = $P10\n"
            " $P1[1] = $P10\n $P1 = 3\n $P2 = 3\n", "--ok--", 0, 0},
        {"maximum32values", " $P11 = 'chars'('%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d%d')\n"
            " $P1[1] = $P11\n $P1 = 34\n $P2 = 34\n $I0 = 2\n"
            "fill:\n $P1[$I0] = 1\n $P2[$I0] = 'I64'\n inc $I0\n if $I0 < 34 goto fill\n",
            "11111111111111111111111111111111", 0, 0},
        {"over32values", " $P1 = 35\n $P2 = 35\n", NULL, 0, 0},
        {"empty collection literals", "", "literal%", 1, 0},
        {"collection signed value", "", "-42", 1, 1},
        {"collection wrong pointer metadata", " $P2[2] = 'Void*'\n", NULL, 1, 0},
        {"collection missing type metadata", " null $P2\n", NULL, 1, 0},
        {"deleted collection", " $P20['__deleted'] = 1\n", NULL, 1, 0},
        {"null collection", " null $P20\n $P1[2] = $P20\n", NULL, 1, 0},
        {"negative collection count", " $P21 = $P20['_count']\n $P21[0] = -1\n", NULL, 1, 0},
        {"excessive collection count", " $P21 = $P20['_count']\n $P21[0] = 33\n", NULL, 1, 0},
        {"invalid count cell extent", " $P21 = $P20['_count']\n $P21[1] = 0\n", NULL, 1, 0},
        {"short collection storage", " $P21 = $P20['_values']\n $P21 = $P21[0]\n"
            " $P21 = $P21['__data']\n $P21 = 31\n", NULL, 1, 0},
        {"offset collection storage", " $P21 = $P20['_values']\n $P21 = $P21[0]\n"
            " $P21['__offset'] = 1\n", NULL, 1, 0},
        {"deleted collection record", " $P22['__deleted'] = 1\n", NULL, 1, 1},
        {"unknown record tag", " $P23 = $P22['kind']\n $P23[0] = 6\n", NULL, 1, 1},
        {"empty record tag", " $P23 = $P22['kind']\n $P23[0] = 0\n", NULL, 1, 1},
        {"record missing selected field", " $P23 = $P22['kind']\n $P23[0] = 3\n", NULL, 1, 1},
        {"record bad selected cell extent", " $P23 = $P22['signed_value']\n $P23[1] = 0\n", NULL, 1, 1},
        {"record malformed extended value", " $P23 = $P22['kind']\n $P23[0] = 4\n"
            " $P23 = box 42\n $P23 = 'cell'($P23)\n $P22['extended_value'] = $P23\n", NULL, 1, 1},
        {"record string shape checked", " $P23 = $P22['kind']\n $P23[0] = 5\n"
            " $P23 = box 42\n $P23 = 'cell'($P23)\n $P22['string_value'] = $P23\n", NULL, 1, 1},
    };
    const char *invoke =
        " $P3 = 'invoke'($S10,$P1,$P2)\n $I0 = $P3['ok']\n";
    const char *rejected =
        " if $I0 goto bad\n $S0 = $P3['error']\n $I0 = length $S0\n unless $I0 goto bad\n"
        " $S0 = 'text'($P10)\n if $S0 != 'unchanged' goto bad\n";
    const char *recovery =
        " $P1 = new ['ResizablePMCArray']\n $P2 = new ['ResizablePMCArray']\n"
        " $P1[0] = $P10\n $P11 = 'chars'('%d')\n $P1[1] = $P11\n $P1[2] = 17\n"
        " $P2[0] = 'Char*'\n $P2[1] = 'Char*'\n $P2[2] = 'I64'\n"
        " $P3 = 'invoke'('cmotive_sys_io_sprintf_values',$P1,$P2)\n"
        " $I0 = $P3['ok']\n unless $I0 goto bad\n $S0 = 'text'($P10)\n"
        " if $S0 != '17' goto bad\n exit 0\nbad:\n exit 93\n.end\n";
    char pir[4096], pbc[4096], source[32768], check[1024], error[2048];
    require(argc == 2, "fixture directory argument", "");
    for (size_t i = 0; i < sizeof(cases)/sizeof(cases[0]); ++i) {
        int length, status = -1;
        size_t size = 0;
        unsigned char *bytes = NULL;
        const unsigned char *module;
        if (cases[i].expected) {
            length = snprintf(check, sizeof(check),
                " unless $I0 goto bad\n $S0 = 'text'($P10)\n if $S0 != '%s' goto bad\n"
                " $I0 = $P3['result']\n if $I0 != %zu goto bad\n",
                cases[i].expected, strlen(cases[i].expected));
            require(length > 0 && (size_t)length < sizeof(check), "success checks", cases[i].name);
        }
        else {
            require(strlen(rejected) < sizeof(check), "rejection checks", cases[i].name);
            strcpy(check, rejected);
        }
        require(snprintf(pir, sizeof(pir), "%s/format-%zu.pir", argv[1], i) > 0, "PIR name", "");
        require(snprintf(pbc, sizeof(pbc), "%s/format-%zu.pbc", argv[1], i) > 0, "PBC name", "");
        length = snprintf(source, sizeof(source), "%s%s%s%s%s%s%s%s", helpers, setup,
            cases[i].collection ? collection_setup : "", cases[i].record ? one_record : "",
            cases[i].mutation, invoke, check, recovery);
        require(length > 0 && (size_t)length < sizeof(source), "bounded PIR fixture", cases[i].name);
        require(cm_write_file_private(pir, source, (size_t)length, error, sizeof(error)), "write PIR", error);
        require(cm_parrot_compile(pir, pbc, error, sizeof(error)), "compile real formatting fixture", error);
        require(cm_read_file(pbc, 1024 * 1024, &bytes, &size, error, sizeof(error)), "read PBC", error);
        module = bytes;
        require(cm_parrot_run(&module, &size, 1, 0, 0, NULL, &status, error, sizeof(error)), cases[i].name, error);
        require(status == 0, cases[i].name, "wrong result, changed output, or failed recovery");
        free(bytes);
        require(cm_unlink(pir) == 0, "remove PIR", pir);
        require(cm_unlink(pbc) == 0, "remove PBC", pbc);
    }
    printf("PASS: %u checks across %zu formatted gateway scenarios\n", checks, sizeof(cases)/sizeof(cases[0]));
    return 0;
}
