/* Certified RNE erfc test, BSL-1.0 */
#include "extended80.h"
#include <stdio.h>
#include <stddef.h>
#include <inttypes.h>
static const struct {cm_ext80 a,result;unsigned flags;enum cm_ext80_error error;} rows[]={
#include "fixtures/extended80_erfc_vectors.h"
};
static int eq(cm_ext80 a,cm_ext80 b){return a.significand==b.significand&&a.sign_exponent==b.sign_exponent;}
static unsigned checks;
#define CHECK(x) do{++checks;if(!(x)){fprintf(stderr,"FAIL index %zu check %u line %d: %s\n",i,checks,__LINE__,#x);return 1;}}while(0)
int main(void){
 size_t i;cm_ext80 z={0,0},zero=z,one={UINT64_C(0x8000000000000000),0x3fff};cm_ext80_status st;
 for(i=0;i<sizeof(rows)/sizeof(rows[0]);++i){
  if(!cm_ext80_execute(CM_EXT80_ERFC,rows[i].a,zero,zero,0,&z,&st)||!eq(z,rows[i].result)||st.exceptions!=rows[i].flags||st.error!=rows[i].error){
   fprintf(stderr,"FAIL %zu (%016" PRIx64 " %04" PRIx16 ") actual=%016" PRIx64 " %04" PRIx16 " %u %d expected=%016" PRIx64 " %04" PRIx16 " %u %d\n",i,rows[i].a.significand,rows[i].a.sign_exponent,z.significand,z.sign_exponent,st.exceptions,st.error,rows[i].result.significand,rows[i].result.sign_exponent,rows[i].flags,rows[i].error);return 1;
  }
  ++checks;CHECK(cm_ext80_erfc(rows[i].a,&z)&&eq(z,rows[i].result));
 }
 {cm_ext80 bad={UINT64_C(0x8000000000000000),0};
 z=one;st.exceptions=31;st.error=CM_EXT80_ERROR_RANGE;
 CHECK(!cm_ext80_execute(CM_EXT80_ERFC,bad,zero,zero,0,&z,&st)&&eq(z,one)&&st.exceptions==31&&st.error==CM_EXT80_ERROR_RANGE);
 CHECK(!cm_ext80_erfc(bad,&z)&&eq(z,one));CHECK(!cm_ext80_erfc(one,NULL));
 }
 printf("PASS: %u exact portable erfc result/status checks over %zu independent inputs\n",checks,sizeof(rows)/sizeof(rows[0]));return 0;
}
