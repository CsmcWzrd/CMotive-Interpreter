/* Deterministic binary80 operation and status vectors, including P2-69
 * native x87 diagnostic values and explicit signed-zero/NaN policy. BSL-1.0. */
#include "extended80.h"
#include <stdio.h>
#include <stdlib.h>
#include <fenv.h>
#include <errno.h>
#define I80 UINT64_C(0x8000000000000000)
#define Q80 UINT64_C(0x4000000000000000)
typedef struct {const char *name;enum cm_ext80_operation operation;cm_ext80 x,y,z;int exponent;cm_ext80 result;unsigned flags;enum cm_ext80_error error;} scenario;
#define Z {0,0}
#define NZ {0,0x8000}
#define ONE {I80,0x3fff}
#define MINUS_ONE {I80,0xbfff}
#define TWO {I80,0x4000}
#define FOUR {I80,0x4001}
#define HALF {I80,0x3ffe}
#define MINUS_HALF {I80,0xbffe}
#define ONE_HALF {I80|Q80,0x3fff}
#define MAXIMUM {UINT64_MAX,0x7ffe}
#define NEG_MAXIMUM {UINT64_MAX,0xfffe}
#define MINIMUM {I80,1}
#define TRUE_MIN {1,0}
#define INF {I80,0x7fff}
#define NAN80 {I80|Q80|1,0x7fff}
#define HALF_ULP {I80,0x3fbf}
#define NEG_INF {I80,0xffff}
#define THREE {I80|Q80,0x4000}
#define THREE_MIN {3,0}
#define ALMOST_TWO_MIN {UINT64_MAX,1}
#define CASE(name,op,x,y,z,e,sig,se,flags,err) {name,op,x,y,z,e,{sig,se},flags,err}
static const scenario cases[]={
 CASE("sqrt-exact",CM_EXT80_SQRT,FOUR,Z,Z,0,UINT64_C(0x8000000000000000),0x4000,0,CM_EXT80_ERROR_NONE),CASE("sqrt-inexact",CM_EXT80_SQRT,TWO,Z,Z,0,UINT64_C(0xb504f333f9de6484),0x3fff,16,CM_EXT80_ERROR_NONE),
 CASE("sqrt-domain",CM_EXT80_SQRT,MINUS_ONE,Z,Z,0,UINT64_C(0xc000000000000000),0x7fff,1,CM_EXT80_ERROR_DOMAIN),CASE("sqrt-negative-zero",CM_EXT80_SQRT,NZ,Z,Z,0,UINT64_C(0x0000000000000000),0x8000,0,CM_EXT80_ERROR_NONE),
 CASE("sqrt-subnormal",CM_EXT80_SQRT,TRUE_MIN,Z,Z,0,UINT64_C(0xb504f333f9de6484),0x1fe0,16,CM_EXT80_ERROR_NONE),CASE("sqrt-qnan",CM_EXT80_SQRT,NAN80,Z,Z,0,UINT64_C(0xc000000000000001),0x7fff,0,CM_EXT80_ERROR_NONE),
 CASE("fmod-zero",CM_EXT80_FMOD,ONE,Z,Z,0,UINT64_C(0xc000000000000000),0x7fff,1,CM_EXT80_ERROR_DOMAIN),CASE("fmod-infinite",CM_EXT80_FMOD,INF,ONE,Z,0,UINT64_C(0xc000000000000000),0x7fff,1,CM_EXT80_ERROR_DOMAIN),
 CASE("fmod-finite",CM_EXT80_FMOD,ONE_HALF,ONE,Z,0,UINT64_C(0x8000000000000000),0x3ffe,0,CM_EXT80_ERROR_NONE),CASE("remainder-tie",CM_EXT80_REMAINDER,ONE_HALF,ONE,Z,0,UINT64_C(0x8000000000000000),0xbffe,0,CM_EXT80_ERROR_NONE),
 CASE("remainder-zero",CM_EXT80_REMAINDER,ONE,Z,Z,0,UINT64_C(0xc000000000000000),0x7fff,1,CM_EXT80_ERROR_DOMAIN),CASE("remainder-infinite",CM_EXT80_REMAINDER,INF,ONE,Z,0,UINT64_C(0xc000000000000000),0x7fff,1,CM_EXT80_ERROR_DOMAIN),
 CASE("scale-exact-subnormal",CM_EXT80_SCALE,MINIMUM,Z,Z,-1,UINT64_C(0x4000000000000000),0x0000,0,CM_EXT80_ERROR_NONE),CASE("scale-underflow",CM_EXT80_SCALE,TRUE_MIN,Z,Z,-1,UINT64_C(0x0000000000000000),0x0000,24,CM_EXT80_ERROR_RANGE),
 CASE("scale-overflow",CM_EXT80_SCALE,MAXIMUM,Z,Z,1,UINT64_C(0x8000000000000000),0x7fff,20,CM_EXT80_ERROR_RANGE),CASE("scale-finite",CM_EXT80_SCALE,ONE,Z,Z,3,UINT64_C(0x8000000000000000),0x4002,0,CM_EXT80_ERROR_NONE),
 CASE("fma-exact",CM_EXT80_FMA,ONE,ONE,ONE,0,UINT64_C(0x8000000000000000),0x4000,0,CM_EXT80_ERROR_NONE),CASE("fma-overflow",CM_EXT80_FMA,MAXIMUM,TWO,Z,0,UINT64_C(0x8000000000000000),0x7fff,20,CM_EXT80_ERROR_NONE),
 CASE("fma-domain",CM_EXT80_FMA,INF,Z,ONE,0,UINT64_C(0xc000000000000000),0x7fff,1,CM_EXT80_ERROR_NONE),CASE("fma-cancel",CM_EXT80_FMA,MAXIMUM,TWO,NEG_MAXIMUM,0,UINT64_C(0xffffffffffffffff),0x7ffe,0,CM_EXT80_ERROR_NONE),
 CASE("ceil-fraction",CM_EXT80_CEILING,HALF,Z,Z,0,UINT64_C(0x8000000000000000),0x3fff,0,CM_EXT80_ERROR_NONE),CASE("floor-fraction",CM_EXT80_FLOORING,MINUS_HALF,Z,Z,0,UINT64_C(0x8000000000000000),0xbfff,0,CM_EXT80_ERROR_NONE),
 CASE("trunc-fraction",CM_EXT80_TRUNC,MINUS_HALF,Z,Z,0,UINT64_C(0x0000000000000000),0x8000,0,CM_EXT80_ERROR_NONE),CASE("round-tie",CM_EXT80_ROUND,HALF,Z,Z,0,UINT64_C(0x8000000000000000),0x3fff,0,CM_EXT80_ERROR_NONE),
 CASE("rint-tie",CM_EXT80_RINT,HALF,Z,Z,0,UINT64_C(0x0000000000000000),0x0000,16,CM_EXT80_ERROR_NONE),CASE("nearbyint-tie",CM_EXT80_NEARBYINT,HALF,Z,Z,0,UINT64_C(0x0000000000000000),0x0000,0,CM_EXT80_ERROR_NONE),
 CASE("fabs-negative-zero",CM_EXT80_ABS,NZ,Z,Z,0,UINT64_C(0x0000000000000000),0x0000,0,CM_EXT80_ERROR_NONE),CASE("copysign-negative-zero",CM_EXT80_COPYSIGN,ONE,NZ,Z,0,UINT64_C(0x8000000000000000),0xbfff,0,CM_EXT80_ERROR_NONE),
 CASE("nextafter-overflow",CM_EXT80_NEXTAFTER,MAXIMUM,INF,Z,0,UINT64_C(0x8000000000000000),0x7fff,20,CM_EXT80_ERROR_RANGE),CASE("nextafter-underflow-zero",CM_EXT80_NEXTAFTER,Z,ONE,Z,0,UINT64_C(0x0000000000000001),0x0000,24,CM_EXT80_ERROR_NONE),
 CASE("nextafter-underflow-tiny",CM_EXT80_NEXTAFTER,TRUE_MIN,Z,Z,0,UINT64_C(0x0000000000000000),0x0000,24,CM_EXT80_ERROR_RANGE),CASE("nextafter-exact",CM_EXT80_NEXTAFTER,ONE,TWO,Z,0,UINT64_C(0x8000000000000001),0x3fff,0,CM_EXT80_ERROR_NONE),
 CASE("fmin-signed-zero-first",CM_EXT80_FMIN,NZ,Z,Z,0,UINT64_C(0x0000000000000000),0x8000,0,CM_EXT80_ERROR_NONE),CASE("fmin-signed-zero-second",CM_EXT80_FMIN,Z,NZ,Z,0,UINT64_C(0x0000000000000000),0x8000,0,CM_EXT80_ERROR_NONE),
 CASE("fmax-signed-zero-first",CM_EXT80_FMAX,NZ,Z,Z,0,UINT64_C(0x0000000000000000),0x0000,0,CM_EXT80_ERROR_NONE),CASE("fmax-signed-zero-second",CM_EXT80_FMAX,Z,NZ,Z,0,UINT64_C(0x0000000000000000),0x0000,0,CM_EXT80_ERROR_NONE),
 CASE("fmin-qnan",CM_EXT80_FMIN,NAN80,ONE,Z,0,UINT64_C(0x8000000000000000),0x3fff,0,CM_EXT80_ERROR_NONE),CASE("fmax-qnan",CM_EXT80_FMAX,ONE,NAN80,Z,0,UINT64_C(0x8000000000000000),0x3fff,0,CM_EXT80_ERROR_NONE),
 CASE("fdim-overflow",CM_EXT80_FDIM,MAXIMUM,NEG_MAXIMUM,Z,0,UINT64_C(0x8000000000000000),0x7fff,20,CM_EXT80_ERROR_RANGE),CASE("fdim-zero",CM_EXT80_FDIM,ONE,TWO,Z,0,UINT64_C(0x0000000000000000),0x0000,0,CM_EXT80_ERROR_NONE),
 CASE("logb-zero",CM_EXT80_LOGB,Z,Z,Z,0,UINT64_C(0x8000000000000000),0xffff,2,CM_EXT80_ERROR_NONE),CASE("logb-subnormal",CM_EXT80_LOGB,TRUE_MIN,Z,Z,0,UINT64_C(0x807a000000000000),0xc00d,0,CM_EXT80_ERROR_NONE),
 CASE("logb-infinity",CM_EXT80_LOGB,INF,Z,Z,0,UINT64_C(0x8000000000000000),0x7fff,0,CM_EXT80_ERROR_NONE),
 CASE("add-tie",CM_EXT80_ADD,ONE,HALF_ULP,Z,0,I80,0x3fff,CM_EXT80_INEXACT,CM_EXT80_ERROR_NONE),
 CASE("add-overflow",CM_EXT80_ADD,MAXIMUM,MAXIMUM,Z,0,I80,0x7fff,20,CM_EXT80_ERROR_NONE),
 CASE("add-invalid",CM_EXT80_ADD,INF,NEG_INF,Z,0,I80|Q80,0x7fff,1,CM_EXT80_ERROR_NONE),
 CASE("sub-invalid",CM_EXT80_SUB,INF,INF,Z,0,I80|Q80,0x7fff,1,CM_EXT80_ERROR_NONE),
 CASE("mul-invalid",CM_EXT80_MUL,INF,Z,Z,0,I80|Q80,0x7fff,1,CM_EXT80_ERROR_NONE),
 CASE("mul-underflow",CM_EXT80_MUL,TRUE_MIN,HALF,Z,0,0,0,24,CM_EXT80_ERROR_NONE),
 CASE("mul-exact-subnormal",CM_EXT80_MUL,MINIMUM,HALF,Z,0,Q80,0,0,CM_EXT80_ERROR_NONE),
 CASE("div-inexact",CM_EXT80_DIV,ONE,THREE,Z,0,UINT64_C(0xaaaaaaaaaaaaaaab),0x3ffd,16,CM_EXT80_ERROR_NONE),
 CASE("div-invalid",CM_EXT80_DIV,INF,INF,Z,0,I80|Q80,0x7fff,1,CM_EXT80_ERROR_NONE),
 CASE("div-exact-subnormal",CM_EXT80_DIV,MINIMUM,TWO,Z,0,Q80,0,0,CM_EXT80_ERROR_NONE),
 CASE("scale-extreme-positive",CM_EXT80_SCALE,ONE,Z,Z,INT32_MAX,I80,0x7fff,20,CM_EXT80_ERROR_RANGE),
 CASE("scale-extreme-negative",CM_EXT80_SCALE,ONE,Z,Z,INT32_MIN,0,0,24,CM_EXT80_ERROR_RANGE),
 CASE("scale-inexact-nonzero",CM_EXT80_SCALE,THREE_MIN,Z,Z,-1,2,0,24,CM_EXT80_ERROR_NONE),
 CASE("scale-tiny-rounds-normal",CM_EXT80_SCALE,ALMOST_TWO_MIN,Z,Z,-1,I80,1,16,CM_EXT80_ERROR_NONE),
 CASE("fma-underflow",CM_EXT80_FMA,TRUE_MIN,HALF,Z,0,0,0,24,CM_EXT80_ERROR_NONE),
 CASE("fma-cancellation",CM_EXT80_FMA,ONE,ONE,MINUS_ONE,0,0,0,0,CM_EXT80_ERROR_NONE),
 CASE("nextafter-min-normal",CM_EXT80_NEXTAFTER,MINIMUM,Z,Z,0,I80-1,0,24,CM_EXT80_ERROR_RANGE),
 CASE("nextafter-infinity",CM_EXT80_NEXTAFTER,INF,ONE,Z,0,UINT64_MAX,0x7ffe,0,CM_EXT80_ERROR_NONE)
};

static int same(cm_ext80 a,cm_ext80 b){return a.significand==b.significand&&a.sign_exponent==b.sign_exponent;}
int main(void){
 size_t i;cm_ext80 a=ONE,b=Z,invalid={I80,0},z=MINUS_ONE;cm_ext80_status st={31,CM_EXT80_ERROR_RANGE};
 if(feclearexcept(FE_ALL_EXCEPT)!=0)return 2;
 errno=EDOM;
 for(i=0;i<sizeof(cases)/sizeof(*cases);i++){
  const scenario *c=&cases[i];
  if(!cm_ext80_execute(c->operation,c->x,c->y,c->z,c->exponent,&z,&st)||
    !same(z,c->result)||st.exceptions!=c->flags||st.error!=c->error){
   fprintf(stderr,"%s: got %04x:%016llx flags=%u err=%d expected %04x:%016llx flags=%u err=%d\n",c->name,
       (unsigned)z.sign_exponent,(unsigned long long)z.significand,st.exceptions,st.error,
       (unsigned)c->result.sign_exponent,(unsigned long long)c->result.significand,c->flags,c->error);
   return 1;
  }
 }
 z=a;st.exceptions=31;st.error=CM_EXT80_ERROR_DOMAIN;
 if(cm_ext80_execute(CM_EXT80_DIV,a,b,b,0,&z,&st)||cm_ext80_execute(CM_EXT80_ADD,a,invalid,b,0,&z,&st)||
    cm_ext80_execute(CM_EXT80_FMA,a,a,invalid,0,&z,&st)||
    cm_ext80_execute((enum cm_ext80_operation)99,a,b,b,0,&z,&st)||
    cm_ext80_execute(CM_EXT80_ADD,a,b,b,0,NULL,&st)||
    cm_ext80_execute(CM_EXT80_ADD,a,b,b,0,&z,NULL)||
    !same(z,a)||st.exceptions!=31||st.error!=CM_EXT80_ERROR_DOMAIN)return 3;
 if(fetestexcept(FE_ALL_EXCEPT)||errno!=EDOM)return 4;
 printf("PASS: %zu portable binary80 status vectors, rejection atomicity, fenv isolation\n",sizeof(cases)/sizeof(*cases));
 return 0;
}
