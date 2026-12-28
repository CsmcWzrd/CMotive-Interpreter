/* Exact binary80 sin/cos/tan RNE qualification vectors. BSL-1.0. */
#include "extended80.h"
#include <stdio.h>
#include <stddef.h>
#define I UINT64_C(0x8000000000000000)
static const struct {cm_ext80 input,sin_result;unsigned sin_flags;enum cm_ext80_error sin_error;cm_ext80 cos_result;unsigned cos_flags;enum cm_ext80_error cos_error;cm_ext80 tan_result;unsigned tan_flags;enum cm_ext80_error tan_error;} vectors[]={
#include "fixtures/extended80_trig_vectors.h"
};
static int same(cm_ext80 a,cm_ext80 b){return a.significand==b.significand&&a.sign_exponent==b.sign_exponent;}
static unsigned checks;
#define CHECK(x) do{++checks;if(!(x)){fprintf(stderr,"FAIL index %zu check %u line %d: %s\n",i,checks,__LINE__,#x);return 1;}}while(0)
int main(void){
 size_t i;cm_ext80 z,zero={0,0},one={I,0x3fff};
 cm_ext80_status st;
 for(i=0;i<sizeof(vectors)/sizeof(vectors[0]);++i){
  cm_ext80 v=vectors[i].input;
  CHECK(cm_ext80_execute(CM_EXT80_SIN,v,zero,zero,0,&z,&st)&&same(z,vectors[i].sin_result)&&st.exceptions==vectors[i].sin_flags&&st.error==vectors[i].sin_error);
  CHECK(cm_ext80_sin(v,&z)&&same(z,vectors[i].sin_result));
  CHECK(cm_ext80_execute(CM_EXT80_COS,v,zero,zero,0,&z,&st)&&same(z,vectors[i].cos_result)&&st.exceptions==vectors[i].cos_flags&&st.error==vectors[i].cos_error);
  CHECK(cm_ext80_cos(v,&z)&&same(z,vectors[i].cos_result));
  CHECK(cm_ext80_execute(CM_EXT80_TAN,v,zero,zero,0,&z,&st)&&same(z,vectors[i].tan_result)&&st.exceptions==vectors[i].tan_flags&&st.error==vectors[i].tan_error);
  CHECK(cm_ext80_tan(v,&z)&&same(z,vectors[i].tan_result));
 }
 {cm_ext80 bad[]={{I,0},{1,1},{I|1,0x7fff},{0,0x7fff}};for(i=0;i<sizeof(bad)/sizeof(bad[0]);++i){
   z=one;st.exceptions=31;st.error=CM_EXT80_ERROR_RANGE;
   CHECK(!cm_ext80_execute(CM_EXT80_SIN,bad[i],zero,zero,0,&z,&st)&&same(z,one)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_RANGE);
   CHECK(!cm_ext80_execute(CM_EXT80_COS,bad[i],zero,zero,0,&z,&st)&&same(z,one)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_RANGE);
   CHECK(!cm_ext80_sin(bad[i],&z)&&same(z,one));
   CHECK(!cm_ext80_cos(bad[i],&z)&&same(z,one));
   CHECK(!cm_ext80_execute(CM_EXT80_TAN,bad[i],zero,zero,0,&z,&st)&&same(z,one)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_RANGE);
   CHECK(!cm_ext80_tan(bad[i],&z)&&same(z,one));
 }}
 CHECK(!cm_ext80_sin(one,NULL));CHECK(!cm_ext80_cos(one,NULL));CHECK(!cm_ext80_tan(one,NULL));
 CHECK(!cm_ext80_execute(CM_EXT80_SIN,one,zero,zero,0,NULL,&st));
 CHECK(!cm_ext80_execute(CM_EXT80_COS,one,zero,zero,0,&z,NULL));
 printf("PASS: %u exact binary80 sine/cosine/tangent checks over %zu certified input triples\n",checks,sizeof(vectors)/sizeof(vectors[0]));return 0;
}
