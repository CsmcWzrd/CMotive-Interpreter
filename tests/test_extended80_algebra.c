/* Exact binary80 algebra and certified log2 interval tests. BSL-1.0. */
#include "extended80.h"
#include <stdio.h>
#include <stdlib.h>
#define I UINT64_C(0x8000000000000000)
#define Q UINT64_C(0x4000000000000000)
#define N {I|Q,0x7fff}
#define INF {I,0x7fff}
#define ZERO {0,0}
#define ONE {I,0x3fff}
#define NEG_INF {I,0xffff}
static const struct {cm_ext80 input,expected;unsigned flags;} vectors[]={
#include "fixtures/extended80_cbrt_vectors.h"
};
static const struct {cm_ext80 a,b,expected;unsigned flags;enum cm_ext80_error error;} hypot_vectors[]={
#include "fixtures/extended80_hypot_vectors.h"
};
static const struct {cm_ext80 input,expected;unsigned flags;enum cm_ext80_error error;} log2_vectors[]={
#include "fixtures/extended80_log2_vectors.h"
};
static const struct {cm_ext80 input,expected;unsigned flags;enum cm_ext80_error error;} exp2_vectors[]={
#include "fixtures/extended80_exp2_vectors.h"
};
static const struct {cm_ext80 input,expected;unsigned flags;enum cm_ext80_error error;} ln_vectors[]={
#include "fixtures/extended80_ln_vectors.h"
};
static const struct {cm_ext80 input,expected;unsigned flags;enum cm_ext80_error error;} log10_vectors[]={
#include "fixtures/extended80_log10_vectors.h"
};
static const struct {cm_ext80 input,expected;unsigned flags;enum cm_ext80_error error;} exp_vectors[]={
#include "fixtures/extended80_exp_vectors.h"
};
static const struct {cm_ext80 input,expected;unsigned flags;enum cm_ext80_error error;} log1p_vectors[]={
#include "fixtures/extended80_log1p_vectors.h"
};
static const struct {cm_ext80 input,expected;unsigned flags;enum cm_ext80_error error;} expm1_vectors[]={
#include "fixtures/extended80_expm1_vectors.h"
};
static unsigned checks;
#define CHECK(x) do{++checks;if(!(x)){fprintf(stderr,"algebra check %u at line %d: %s\n",checks,__LINE__,#x);return 1;}}while(0)
static int same(cm_ext80 a,cm_ext80 b){return a.significand==b.significand&&a.sign_exponent==b.sign_exponent;}
static int execute(enum cm_ext80_operation op,cm_ext80 a,cm_ext80 *z,cm_ext80_status *st){
 cm_ext80 b=ZERO;return cm_ext80_execute(op,a,b,b,0,z,st);
}
int main(void){
 size_t i;int n;cm_ext80 z,a,expected,b=ZERO;cm_ext80_status st;
 for(i=0;i<sizeof(vectors)/sizeof(vectors[0]);i++){
  CHECK(execute(CM_EXT80_CBRT,vectors[i].input,&z,&st)&&same(z,vectors[i].expected)&&st.exceptions==vectors[i].flags&&st.error==CM_EXT80_ERROR_NONE);
  CHECK(cm_ext80_cbrt(vectors[i].input,&z)&&same(z,vectors[i].expected));
 }
 for(i=0;i<sizeof(hypot_vectors)/sizeof(hypot_vectors[0]);i++){
  cm_ext80 a1=hypot_vectors[i].a,b1=hypot_vectors[i].b;
  CHECK(cm_ext80_execute(CM_EXT80_HYPOT,a1,b1,b,0,&z,&st)&&same(z,hypot_vectors[i].expected)&&
        st.exceptions==hypot_vectors[i].flags&&st.error==hypot_vectors[i].error);
  CHECK(cm_ext80_hypot(a1,b1,&z)&&same(z,hypot_vectors[i].expected));
  CHECK(cm_ext80_execute(CM_EXT80_HYPOT,b1,a1,b,0,&z,&st)&&same(z,hypot_vectors[i].expected)&&
        st.exceptions==hypot_vectors[i].flags&&st.error==hypot_vectors[i].error);
 }
 {cm_ext80 qnan={I|Q|13,0xffff},infinity=NEG_INF,zero={0,0x8000},invalid={I,0};
  CHECK(cm_ext80_execute(CM_EXT80_HYPOT,qnan,infinity,b,0,&z,&st)&&same(z,(cm_ext80)INF)&&!st.exceptions&&!st.error);
  CHECK(cm_ext80_execute(CM_EXT80_HYPOT,infinity,qnan,b,0,&z,&st)&&same(z,(cm_ext80)INF)&&!st.exceptions&&!st.error);
  CHECK(cm_ext80_execute(CM_EXT80_HYPOT,zero,qnan,b,0,&z,&st)&&same(z,qnan)&&!st.exceptions&&!st.error);
  CHECK(cm_ext80_execute(CM_EXT80_HYPOT,zero,zero,b,0,&z,&st)&&same(z,b)&&!st.exceptions&&!st.error);
  z=(cm_ext80)ONE;st.exceptions=31;st.error=CM_EXT80_ERROR_DOMAIN;
  CHECK(!cm_ext80_execute(CM_EXT80_HYPOT,invalid,infinity,b,0,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
  CHECK(!cm_ext80_hypot(z,invalid,&z)&&same(z,(cm_ext80)ONE));
  CHECK(!cm_ext80_hypot(z,z,NULL));
 }
 for(i=0;i<sizeof(log2_vectors)/sizeof(log2_vectors[0]);i++){
  CHECK(execute(CM_EXT80_LOG2,log2_vectors[i].input,&z,&st)&&same(z,log2_vectors[i].expected)&&st.exceptions==log2_vectors[i].flags&&st.error==log2_vectors[i].error);
  CHECK(cm_ext80_log2(log2_vectors[i].input,&z)&&same(z,log2_vectors[i].expected));
 }
 for(i=0;i<sizeof(exp2_vectors)/sizeof(exp2_vectors[0]);i++){
  CHECK(execute(CM_EXT80_EXP2,exp2_vectors[i].input,&z,&st)&&same(z,exp2_vectors[i].expected)&&st.exceptions==exp2_vectors[i].flags&&st.error==exp2_vectors[i].error);
  CHECK(cm_ext80_exp2(exp2_vectors[i].input,&z)&&same(z,exp2_vectors[i].expected));
 }
 for(i=0;i<sizeof(ln_vectors)/sizeof(ln_vectors[0]);i++){
  CHECK(execute(CM_EXT80_LOG,ln_vectors[i].input,&z,&st)&&same(z,ln_vectors[i].expected)&&st.exceptions==ln_vectors[i].flags&&st.error==ln_vectors[i].error);
  CHECK(cm_ext80_log(ln_vectors[i].input,&z)&&same(z,ln_vectors[i].expected));
 }
 for(i=0;i<sizeof(log10_vectors)/sizeof(log10_vectors[0]);i++){
  CHECK(execute(CM_EXT80_LOG10,log10_vectors[i].input,&z,&st)&&same(z,log10_vectors[i].expected)&&st.exceptions==log10_vectors[i].flags&&st.error==log10_vectors[i].error);
  CHECK(cm_ext80_log10(log10_vectors[i].input,&z)&&same(z,log10_vectors[i].expected));
 }
 for(i=0;i<sizeof(exp_vectors)/sizeof(exp_vectors[0]);i++){
  CHECK(execute(CM_EXT80_EXP,exp_vectors[i].input,&z,&st)&&same(z,exp_vectors[i].expected)&&st.exceptions==exp_vectors[i].flags&&st.error==exp_vectors[i].error);
  CHECK(cm_ext80_exp(exp_vectors[i].input,&z)&&same(z,exp_vectors[i].expected));
 }
 for(i=0;i<sizeof(expm1_vectors)/sizeof(expm1_vectors[0]);i++){
  CHECK(execute(CM_EXT80_EXPM1,expm1_vectors[i].input,&z,&st)&&same(z,expm1_vectors[i].expected)&&st.exceptions==expm1_vectors[i].flags&&st.error==expm1_vectors[i].error);
  CHECK(cm_ext80_expm1(expm1_vectors[i].input,&z)&&same(z,expm1_vectors[i].expected));
 }
 for(i=0;i<sizeof(log1p_vectors)/sizeof(log1p_vectors[0]);i++){
  CHECK(execute(CM_EXT80_LOG1P,log1p_vectors[i].input,&z,&st)&&same(z,log1p_vectors[i].expected)&&st.exceptions==log1p_vectors[i].flags&&st.error==log1p_vectors[i].error);
  CHECK(cm_ext80_log1p(log1p_vectors[i].input,&z)&&same(z,log1p_vectors[i].expected));
 }
 for(n=-16445;n<=16383;n++){
  a=cm_ext80_from_i64(n);
  expected=n< -16382?(cm_ext80){UINT64_C(1)<<(n+16445),0}:(cm_ext80){I,(uint16_t)(n+16383)};
  CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,expected)&&!st.exceptions&&!st.error);
  CHECK(execute(CM_EXT80_EXP2,a,&z,&st)&&same(z,expected)&&!st.exceptions&&!st.error);
  CHECK(execute(CM_EXT80_LOG2_POWER,expected,&z,&st)&&same(z,a)&&!st.exceptions&&!st.error);
  CHECK(execute(CM_EXT80_LOG2,expected,&z,&st)&&same(z,a)&&!st.exceptions&&!st.error);
  if(n%3==0){CHECK(execute(CM_EXT80_CBRT,expected,&z,&st)&&same(z,(cm_ext80){I,(uint16_t)(n/3+16383)})&&!st.exceptions&&!st.error);}
 }
 {const cm_ext80 special[]={{0,0},{0,0x8000},INF,NEG_INF,{I|Q|17,0xffff}};
  for(i=0;i<sizeof(special)/sizeof(special[0]);i++)
    CHECK(execute(CM_EXT80_CBRT,special[i],&z,&st)&&same(z,special[i])&&!st.exceptions&&!st.error);}
 a=cm_ext80_from_i64(16384);CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,(cm_ext80)INF)&&st.exceptions==20&&st.error==CM_EXT80_ERROR_RANGE);
 a=cm_ext80_from_i64(-16446);CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,b)&&st.exceptions==24&&st.error==CM_EXT80_ERROR_RANGE);
 a=(cm_ext80)NEG_INF;CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,b)&&!st.exceptions&&!st.error);
 a=(cm_ext80)INF;CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,a)&&!st.exceptions&&!st.error);
 a=(cm_ext80){I,0x7ffe};CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,(cm_ext80)INF)&&st.exceptions==20&&st.error==CM_EXT80_ERROR_RANGE);
 a.sign_exponent|=0x8000;CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,b)&&st.exceptions==24&&st.error==CM_EXT80_ERROR_RANGE);
 a=(cm_ext80){0,0x8000};CHECK(execute(CM_EXT80_LOG2_POWER,a,&z,&st)&&same(z,(cm_ext80)NEG_INF)&&st.exceptions==2&&st.error==CM_EXT80_ERROR_RANGE);
 a=cm_ext80_from_i64(-1);CHECK(execute(CM_EXT80_LOG2_POWER,a,&z,&st)&&same(z,(cm_ext80)N)&&st.exceptions==1&&st.error==CM_EXT80_ERROR_DOMAIN);
 a=(cm_ext80)NEG_INF;CHECK(execute(CM_EXT80_LOG2_POWER,a,&z,&st)&&same(z,(cm_ext80)N)&&st.exceptions==1&&st.error==CM_EXT80_ERROR_DOMAIN);
 a=(cm_ext80){I|Q|1,0xffff};CHECK(execute(CM_EXT80_LOG2_POWER,a,&z,&st)&&same(z,a)&&!st.exceptions&&!st.error);
 CHECK(execute(CM_EXT80_EXP2_INTEGER,a,&z,&st)&&same(z,a)&&!st.exceptions&&!st.error);
 z=(cm_ext80)ONE;st.exceptions=31;st.error=CM_EXT80_ERROR_DOMAIN;
 a=(cm_ext80){I,0x3ffe};CHECK(!execute(CM_EXT80_EXP2_INTEGER,a,&z,&st));
 a=cm_ext80_from_i64(3);CHECK(!execute(CM_EXT80_LOG2_POWER,a,&z,&st));
 a=(cm_ext80){I,0};CHECK(!execute(CM_EXT80_CBRT,a,&z,&st));
 CHECK(!execute(CM_EXT80_LOG2,a,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 CHECK(!cm_ext80_log2(a,&z)&&same(z,(cm_ext80)ONE));
 CHECK(!cm_ext80_log2(z,NULL));
 CHECK(!execute(CM_EXT80_EXP2,a,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 CHECK(!cm_ext80_exp2(a,&z)&&same(z,(cm_ext80)ONE));
 CHECK(!cm_ext80_exp2(z,NULL));
 CHECK(!execute(CM_EXT80_LOG,a,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 CHECK(!cm_ext80_log(a,&z)&&same(z,(cm_ext80)ONE));
 CHECK(!cm_ext80_log(z,NULL));
 CHECK(!execute(CM_EXT80_LOG10,a,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 CHECK(!cm_ext80_log10(a,&z)&&same(z,(cm_ext80)ONE));
 CHECK(!cm_ext80_log10(z,NULL));
 CHECK(!execute(CM_EXT80_EXP,a,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 CHECK(!cm_ext80_exp(a,&z)&&same(z,(cm_ext80)ONE));
 CHECK(!cm_ext80_exp(z,NULL));
 CHECK(!execute(CM_EXT80_LOG1P,a,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 CHECK(!cm_ext80_log1p(a,&z)&&same(z,(cm_ext80)ONE));
 CHECK(!cm_ext80_log1p(z,NULL));
 CHECK(!execute(CM_EXT80_EXPM1,a,&z,&st)&&same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 CHECK(!cm_ext80_expm1(a,&z)&&same(z,(cm_ext80)ONE));
 CHECK(!cm_ext80_expm1(z,NULL));
 CHECK(same(z,(cm_ext80)ONE)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_DOMAIN);
 printf("PASS: %u exact binary80 algebra checks; %zu independent cube-root vectors; %zu independent hypot vectors; %zu certified log2 vectors; %zu certified exp2 vectors; %zu certified ln vectors; %zu certified log10 vectors; %zu certified exp vectors; %zu certified log1p vectors; %zu certified expm1 vectors\n",checks,sizeof(vectors)/sizeof(vectors[0]),sizeof(hypot_vectors)/sizeof(hypot_vectors[0]),sizeof(log2_vectors)/sizeof(log2_vectors[0]),sizeof(exp2_vectors)/sizeof(exp2_vectors[0]),sizeof(ln_vectors)/sizeof(ln_vectors[0]),sizeof(log10_vectors)/sizeof(log10_vectors[0]),sizeof(exp_vectors)/sizeof(exp_vectors[0]),sizeof(log1p_vectors)/sizeof(log1p_vectors[0]),sizeof(expm1_vectors)/sizeof(expm1_vectors[0]));return 0;
}
