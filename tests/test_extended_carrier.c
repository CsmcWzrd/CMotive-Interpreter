/* Portable wire carrier and native compatibility checks. BSL-1.0. */
#include "host_services.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define I80 UINT64_C(0x8000000000000000)
static unsigned checks;
#define CHECK(c) do { ++checks; if(!(c)){fprintf(stderr,"carrier check failed at line %d: %s\n",__LINE__,#c);return 1;} } while(0)
int main(void) {
    const cm_ext80 cases[]={
        {0,0},{0,0x8000},{1,0},{UINT64_MAX,0x7ffe},
        {I80,0x7fff},{I80,0xffff},{I80|UINT64_C(0x4000000000000123),0x7fff},
        {I80|UINT64_C(0x800),0x4034},{I80,0x3fff}
    };
    cm_host_value v={0};
    unsigned char wire[16],out[16],bad[16],untouched[16];
    size_t k;
    v.kind=CM_HOST_EXTENDED;
    for(k=0;k<sizeof(cases)/sizeof(cases[0]);k++){
        CHECK(cm_ext80_encode(cases[k],wire));
        CHECK(cm_host_value_set_extended_wire(&v,wire));
        CHECK(v.extended_wire_valid==1);
        CHECK(cm_host_value_get_extended_wire(&v,out));
        CHECK(!memcmp(wire,out,sizeof(out)));
        if(cm_host_ldouble_supported()){
            /* Quiet NaN payload and signed zero must also survive the native mirror. */
            CHECK(cm_host_ldouble_pack(v.extended,out));
            CHECK(!memcmp(wire,out,sizeof(out)));
        }
        memcpy(bad,wire,16);bad[15]=1;
        CHECK(!cm_host_value_set_extended_wire(&v,bad));
        CHECK(cm_host_value_get_extended_wire(&v,out)&&!memcmp(wire,out,16));
    }
    memcpy(bad,wire,16);bad[7]=0;CHECK(!cm_host_value_set_extended_wire(&v,bad));
    memset(bad,0,16);bad[7]=0x80;CHECK(!cm_host_value_set_extended_wire(&v,bad));
    memset(bad,0,16);bad[0]=1;bad[7]=0x80;bad[8]=0xff;bad[9]=0x7f;
    CHECK(!cm_host_value_set_extended_wire(&v,bad));
    CHECK(cm_host_value_get_extended_wire(&v,out)&&!memcmp(wire,out,16));
    CHECK(!cm_host_value_set_extended_wire(NULL,wire));
    CHECK(!cm_host_value_set_extended_wire(&v,NULL));
    CHECK(!cm_host_value_get_extended_wire(NULL,out));
    CHECK(!cm_host_value_get_extended_wire(&v,NULL));
    memset(out,0xa5,sizeof(out));memcpy(untouched,out,sizeof(out));
    v.kind=CM_HOST_INTEGER;
    CHECK(!cm_host_value_set_extended_wire(&v,wire));
    CHECK(!cm_host_value_get_extended_wire(&v,out)&&!memcmp(out,untouched,16));
    memset(&v,0,sizeof(v));v.kind=CM_HOST_EXTENDED;v.extended=1.0L;
    if(cm_host_ldouble_supported()){
        CHECK(cm_host_value_get_extended_wire(&v,out)&&!memcmp(wire,out,16));
    } else {
        CHECK(!cm_host_value_get_extended_wire(&v,out)&&!memcmp(out,untouched,16));
    }
    printf("PASS: %u portable carrier checks; native x87 mirror %s\n",checks,
           cm_host_ldouble_supported()?"qualified":"unavailable (wire only)");
    return 0;
}
