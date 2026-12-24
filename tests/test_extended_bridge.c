/* Exact extended-number gateway and malformed managed values. BSL-1.0. */
#include "host_services.h"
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

int main(int argc, char **argv)
{
    static const struct {
        const char *name;
        const char *mutation;
        int terminal;
    } cases[] = {
        {"exact Int64 round trip", "",0},
        {"foreign owner", "$P5 = new ['Hash']\n $P2['__extended_owner'] = $P5\n",0},
        {"null value", "null $P2\n",0},
        {"ordinary integer", "$P2 = box 42\n",0},
        {"null byte storage", "null $P5\n $P2['__extended_data'] = $P5\n",0},
        {"short byte storage", "$P5 = $P2['__extended_data']\n $P5 = 15\n",0},
        {"long byte storage", "$P5 = $P2['__extended_data']\n $P5[16] = 0\n",0},
        {"negative byte", "$P5 = $P2['__extended_data']\n $P5[0] = -1\n",0},
        {"oversized byte", "$P5 = $P2['__extended_data']\n $P5[0] = 256\n",0},
        {"nonzero padding", "$P5 = $P2['__extended_data']\n $P5[10] = 1\n",0},
        {"unnormal representation", "$P5 = $P2['__extended_data']\n $P5[7] = 0\n",0},
        {"signaling NaN", "$P5 = $P2['__extended_data']\n $P5[0] = 1\n"
            " $P5[1] = 0\n $P5[2] = 0\n $P5[3] = 0\n $P5[4] = 0\n $P5[5] = 0\n"
            " $P5[6] = 0\n $P5[7] = 128\n $P5[8] = 255\n $P5[9] = 127\n",0},
        {"caught API error then exit seven", "$P2 = box 42\n",7},
        {"caught API error then new exception", "$P2 = box 42\n",-1},
    };
    const char *prefix =
        ".sub 'invoke'\n .param string operation\n .param pmc arguments\n"
        " $P0 = compreg '__cmotive_host_v1'\n $P1 = new ['Hash']\n"
        " $P1['operation'] = operation\n $P1['arguments'] = arguments\n"
        " $P0($P1)\n .return ($P1)\n.end\n"
        ".sub 'cmotive_entry' :main\n"
        " $P0 = new ['ResizablePMCArray']\n $P0[0] = 9007199254740993\n"
        " $P1 = 'invoke'('cmotive_sys_ldouble_from_i64',$P0)\n"
        " $I0 = $P1['ok']\n unless $I0 goto bad\n $P2 = $P1['result']\n"
        " $P5 = $P2['__extended_data']\n $I0 = elements $P5\n if $I0 != 16 goto bad\n"
        " $I0 = 10\ncheck_padding:\n $I1 = $P5[$I0]\n if $I1 goto bad\n"
        " inc $I0\n if $I0 < 16 goto check_padding\n";
    const char *suffix =
        " $P3 = new ['ResizablePMCArray']\n $P3[0] = $P2\n"
        " $P4 = 'invoke'('cmotive_sys_ldouble_to_i64',$P3)\n $I0 = $P4['ok']\n";
    const char *recover =
        " $P1 = 'invoke'('cmotive_sys_ldouble_from_i64',$P0)\n"
        " $I0 = $P1['ok']\n unless $I0 goto bad\n $P2 = $P1['result']\n $P3[0] = $P2\n"
        " $P4 = 'invoke'('cmotive_sys_ldouble_to_i64',$P3)\n"
        " $I0 = $P4['ok']\n unless $I0 goto bad\n $I0 = $P4['result']\n"
        " if $I0 != 9007199254740993 goto bad\n";
    char pir[4096], pbc[4096], source[8192], error[2048];
    require(argc == 2, "fixture directory argument", "");
    if (!cm_host_ldouble_supported() && !cm_host_ldouble_uses_portable()) {
        fputs("SKIP: extended gateway requires the qualified little-endian x87 binary80 profile\n", stderr);
        return 77;
    }
    require(cm_host_ldouble_supported() || cm_host_ldouble_uses_portable(), "available extended carrier service", "unsupported extended-number profile");
    for (size_t i = 0; i < sizeof(cases)/sizeof(cases[0]); ++i) {
        int length, status = -1;
        size_t size = 0;
        unsigned char *bytes = NULL;
        const unsigned char *module;
        const char *expected = i ?
            " if $I0 goto bad\n $S0 = $P4['error']\n $I0 = index $S0,'Ldouble'\n if $I0 < 0 goto bad\n" :
            " unless $I0 goto bad\n $I0 = $P4['result']\n if $I0 != 9007199254740993 goto bad\n";
        const char *terminal = cases[i].terminal < 0 ? " die 'after caught gateway failure'\n" :
            cases[i].terminal ? " exit 7\n" : " exit 0\n";
        require(snprintf(pir,sizeof(pir),"%s/extended-%zu.pir",argv[1],i)>0,"PIR fixture name","");
        require(snprintf(pbc,sizeof(pbc),"%s/extended-%zu.pbc",argv[1],i)>0,"PBC fixture name","");
        length=snprintf(source,sizeof(source),"%s%s%s%s%s%sbad:\n exit 93\n.end\n",prefix,cases[i].mutation,suffix,expected,recover,terminal);
        require(length>0 && (size_t)length<sizeof(source),"bounded fixture construction",cases[i].name);
        require(cm_write_file_private(pir,source,(size_t)length,error,sizeof(error)),"write PIR",error);
        require(cm_parrot_compile(pir,pbc,error,sizeof(error)),"compile real fixture bytecode",error);
        require(cm_read_file(pbc,1024*1024,&bytes,&size,error,sizeof(error)),"read fixture bytecode",error);
        module=bytes;
        if (cases[i].terminal < 0) {
            require(!cm_parrot_run(&module,&size,1,0,0,NULL,&status,error,sizeof(error)),cases[i].name,error);
            require(strstr(error,"after caught gateway failure")!=NULL,"preserve subsequent exception",error);
        }
        else {
            require(cm_parrot_run(&module,&size,1,0,0,NULL,&status,error,sizeof(error)),cases[i].name,error);
            require(status==cases[i].terminal,cases[i].name,"wrong result or failed recovery after rejected value");
        }
        free(bytes);
        require(cm_unlink(pir)==0,"remove PIR fixture",pir);
        require(cm_unlink(pbc)==0,"remove PBC fixture",pbc);
    }
    printf("PASS: %u checks across %zu extended gateway scenarios\n",checks,sizeof(cases)/sizeof(cases[0]));
    return 0;
}
