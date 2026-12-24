/* Standalone portable binary80 component checks. Boost Software License 1.0. */
#include "extended80.h"
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fenv.h>
#include <inttypes.h>
#define I80 UINT64_C(0x8000000000000000)
static uint64_t count=0;
#define CHECK(c) do{++count;if(!(c)){fprintf(stderr,"check failed at %d: %s\n",__LINE__,#c);return 1;}}while(0)
static uint64_t random64(void){
    static uint64_t state=UINT64_C(0x2fca41b40629d53e);
    state^=state<<13;state^=state>>7;state^=state<<17;return state;
}
static int equal(cm_ext80 a,cm_ext80 b){return a.significand==b.significand&&a.sign_exponent==b.sign_exponent;}
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && LDBL_MIN_EXP==-16381
#define X87_ORACLE 1
static uint64_t d_bits(double x){uint64_t r;memcpy(&r,&x,8);return r;}
static uint32_t f_bits(float x){uint32_t r;memcpy(&r,&x,4);return r;}
static cm_ext80 native80(long double x){
    unsigned char wire[16]={0}; cm_ext80 v={0,0};
    memcpy(wire,&x,10);
    if(!cm_ext80_decode(wire,&v)){fprintf(stderr,"native encoding unsupported\n");abort();}
    return v;
}
static long double native_value(cm_ext80 value){
    unsigned char wire[16];long double v=0;
    if(!cm_ext80_encode(value,wire)){fprintf(stderr,"invalid test value\n");abort();}
    memcpy(&v,wire,10);return v;
}
#endif
int main(void) {
    unsigned char wire[16],bad[16];cm_ext80 a,b;uint64_t u,d;uint32_t f;int64_t i;
    int order;enum cm_ext80_class kind;unsigned k;
    /* Architecture-independent exact known answers. */
    a=cm_ext80_from_u64(UINT64_MAX);CHECK(a.significand==UINT64_MAX&&a.sign_exponent==16446);
    CHECK(cm_ext80_to_u64(a,&u)&&u==UINT64_MAX);
    CHECK(!cm_ext80_to_i64(a,&i));
    a=cm_ext80_from_i64(INT64_MIN);CHECK(a.significand==I80&&a.sign_exponent==(16446|0x8000));
    CHECK(cm_ext80_to_i64(a,&i)&&i==INT64_MIN);CHECK(!cm_ext80_to_u64(a,&u));
    a=cm_ext80_from_binary64(UINT64_C(0x8000000000000000));b=cm_ext80_from_i64(0);
    CHECK(cm_ext80_compare(a,b,&order)&&!order);
    CHECK(cm_ext80_to_binary64(a,&d)&&d==UINT64_C(0x8000000000000000));
    a=cm_ext80_from_binary64(1);CHECK(a.significand==I80&&a.sign_exponent==15309);
    CHECK(cm_ext80_to_binary64(a,&d)&&d==1);
    a=cm_ext80_from_binary32(1);CHECK(cm_ext80_to_binary32(a,&f)&&f==1);
    a=cm_ext80_from_binary64(UINT64_C(0x7ff0000000000001));CHECK(cm_ext80_classify(a,&kind)&&kind==CM_EXT80_NAN);
    CHECK(cm_ext80_compare(a,b,&order)&&order==2);
    CHECK(cm_ext80_encode(a,wire));memcpy(bad,wire,16);bad[15]=1;
    b=cm_ext80_from_i64(1);CHECK(!cm_ext80_decode(bad,&b)&&equal(b,cm_ext80_from_i64(1)));
    memset(bad,0,16);bad[7]=0x80;CHECK(!cm_ext80_decode(bad,&b));
    memset(bad,0,16);bad[8]=1;CHECK(!cm_ext80_decode(bad,&b));
    a=(cm_ext80){I80|1,0x7fff};memset(wire,0xa5,16);CHECK(!cm_ext80_encode(a,wire)&&wire[0]==0xa5&&wire[15]==0xa5);
    /* Explicit double-rounding counterexample and halfway target subnormal. */
    a=(cm_ext80){I80+(UINT64_C(1)<<39)+1,16383};
    CHECK(cm_ext80_to_binary32(a,&f)&&f==0x3f800001u);
    a=(cm_ext80){I80,15308};CHECK(cm_ext80_to_binary64(a,&d)&&d==0);
    a.significand++;CHECK(cm_ext80_to_binary64(a,&d)&&d==1);
    /* Portable exact-answer arithmetic: ties, cancellation, signed zero,
     * subnormals and overflow. */
    a=cm_ext80_from_u64(9007199254740993ULL);b=cm_ext80_from_u64(1);
    {cm_ext80 r;CHECK(cm_ext80_add(a,b,&r)&&equal(r,cm_ext80_from_u64(9007199254740994ULL)));
     CHECK(cm_ext80_sub(a,b,&r)&&equal(r,cm_ext80_from_u64(9007199254740992ULL)));
     CHECK(cm_ext80_mul(a,cm_ext80_from_u64(2),&r)&&equal(r,cm_ext80_from_u64(18014398509481986ULL)));
     CHECK(cm_ext80_sub(a,a,&r)&&equal(r,cm_ext80_from_u64(0)));
     CHECK(cm_ext80_div(a,cm_ext80_from_u64(1),&r)&&equal(r,a));
     CHECK(!cm_ext80_div(a,cm_ext80_from_u64(0),&r)&&equal(r,a));
     CHECK(cm_ext80_div(cm_ext80_from_u64(1),cm_ext80_from_u64(2),&r)&&r.significand==I80&&r.sign_exponent==16382);
     a=(cm_ext80){I80,16383};b=(cm_ext80){I80,16319};
     CHECK(cm_ext80_add(a,b,&r)&&equal(r,a)); /* half ULP ties even */
     a.significand++;CHECK(cm_ext80_add(a,b,&r)&&r.significand==I80+2);
     a=(cm_ext80){1,0};b=(cm_ext80){I80,16382};
     CHECK(cm_ext80_mul(a,b,&r)&&equal(r,cm_ext80_from_u64(0)));
     a.significand=3;CHECK(cm_ext80_mul(a,b,&r)&&r.significand==2&&r.sign_exponent==0);
     a=(cm_ext80){UINT64_MAX,0x7ffe};
     CHECK(cm_ext80_mul(a,cm_ext80_from_u64(2),&r)&&cm_ext80_classify(r,&kind)&&kind==CM_EXT80_INFINITY);}
    for(k=0;k<100000;k++){
        uint64_t bits=random64(),expected=bits;uint32_t word=(uint32_t)random64(),want=word;
        if((bits&UINT64_C(0x7ff0000000000000))==UINT64_C(0x7ff0000000000000)&&(bits&UINT64_C(0x000fffffffffffff)))expected|=UINT64_C(0x0008000000000000);
        if((word&0x7f800000u)==0x7f800000u&&(word&0x007fffffu))want|=0x00400000u;
        CHECK(cm_ext80_to_binary64(cm_ext80_from_binary64(bits),&d)&&d==expected);
        CHECK(cm_ext80_to_binary32(cm_ext80_from_binary32(word),&f)&&f==want);
        CHECK(cm_ext80_to_u64(cm_ext80_from_u64(bits),&u)&&u==bits);
    }
    /* Compare independent host oracle only on the real x87 binary80 profile.
     * Portable known answers above run regardless of long-double ABI. */
#if defined(X87_ORACLE)
    long double x,y;
    if(sizeof(long double)!=16&&sizeof(long double)!=12) {
        printf("portable known answers: %" PRIu64 " checks; x87 storage unsupported\n",count);return 0;
    }
    {const uint16_t endian=1;if(*(const unsigned char*)&endian!=1){
        printf("portable known answers: %" PRIu64 " checks; non-little-endian oracle unavailable\n",count);return 0;}}
    CHECK(fesetround(FE_TONEAREST)==0);
    for(k=0;k<100000;k++){
        uint64_t bits=random64(); uint32_t single=(uint32_t)random64();double v;float w;
        memcpy(&v,&bits,8);memcpy(&w,&single,4);
        a=cm_ext80_from_binary64(bits);CHECK(cm_ext80_valid(a));CHECK(cm_ext80_to_binary64(a,&d));
        if(isnan(v))CHECK((d&UINT64_C(0x7ff8000000000000))==UINT64_C(0x7ff8000000000000));
        else {CHECK(d==bits);CHECK(equal(a,native80((long double)v)));}
        a=cm_ext80_from_binary32(single);CHECK(cm_ext80_valid(a));CHECK(cm_ext80_to_binary32(a,&f));
        if(isnan(w))CHECK((f&0x7fc00000u)==0x7fc00000u);
        else{CHECK(f==single);CHECK(equal(a,native80((long double)w)));}
        a=cm_ext80_from_u64(bits);CHECK(equal(a,native80((long double)bits)));
        CHECK(cm_ext80_to_u64(a,&u)&&u==bits);
        memcpy(&i,&bits,8);a=cm_ext80_from_i64(i);CHECK(equal(a,native80((long double)i)));
        {int64_t back;CHECK(cm_ext80_to_i64(a,&back)&&back==i);}
    }
    for(k=0;k<200000;k++){
        /* Bias test exponents toward binary32, binary64 and signed/unsigned
         * integer boundaries, including subnormal halfway and huge values. */
        static const int edges[]={-16445,-16382,-1076,-1075,-1074,-1023,-1022,-150,-149,-127,-126,-1,0,1,52,53,62,63,64,127,128,1023,1024,16383};
        int exp=k%3?edges[k%(sizeof(edges)/sizeof(edges[0]))]:(int)(random64()%32766)-16382;
        if(exp<-16382)exp=-16383;
        a.sign_exponent=(uint16_t)((unsigned)(exp+16383)|((random64()&1)?0x8000:0));
        a.significand=random64();
        if((a.sign_exponent&0x7fff)!=0)a.significand|=I80;else a.significand&=~I80;
        CHECK(cm_ext80_valid(a)&&cm_ext80_encode(a,wire)&&cm_ext80_decode(wire,&b)&&equal(a,b));
        x=native_value(a);
        {volatile double want=fabsl(x)>DBL_MAX?(signbit(x)?-INFINITY:INFINITY):(double)x;
         CHECK(cm_ext80_to_binary64(a,&d)&&d==d_bits(want));}
        {volatile float want=fabsl(x)>FLT_MAX?(signbit(x)?-INFINITY:INFINITY):(float)x;
         CHECK(cm_ext80_to_binary32(a,&f)&&f==f_bits(want));}
        y=truncl(x);
        if(y>=-0x1p63L&&y<0x1p63L)CHECK(cm_ext80_to_i64(a,&i)&&i==(int64_t)y);
        else CHECK(!cm_ext80_to_i64(a,&i));
        if(y>=0&&y<0x1p64L)CHECK(cm_ext80_to_u64(a,&u)&&u==(uint64_t)y);
        else CHECK(!cm_ext80_to_u64(a,&u));
        b=cm_ext80_from_u64(random64());y=native_value(b);
        CHECK(cm_ext80_compare(a,b,&order)&&order==(x<y?-1:x>y?1:0));
        CHECK(cm_ext80_negate(a,&b));CHECK(native_value(b)==-x&&!!signbit(native_value(b))!=!!signbit(x));
    }
    for(k=0;k<400000;k++){
        /* Independent real x87 arithmetic, including large exponent deltas,
         * nearly equal operands, subnormals, and multiply under/overflow. */
        cm_ext80 r;unsigned ea=(unsigned)(random64()%0x7fffu), eb=(unsigned)(random64()%0x7fffu);
        if(k%4==0)eb=ea;
        if(k%4==1)eb=(ea+1u)%0x7fffu;
        if(k%4==2){ea=(unsigned)(random64()%4);eb=(unsigned)(random64()%4);}
        a=(cm_ext80){random64(),(uint16_t)(ea|((random64()&1)?0x8000:0))};
        b=(cm_ext80){random64(),(uint16_t)(eb|((random64()&1)?0x8000:0))};
        if(ea)a.significand|=I80;else a.significand&=~I80;
        if(eb)b.significand|=I80;else b.significand&=~I80;
        x=native_value(a);y=native_value(b);
        {volatile long double want=x+y;CHECK(cm_ext80_add(a,b,&r)&&equal(r,native80(want)));}
        {volatile long double want=x-y;CHECK(cm_ext80_sub(a,b,&r)&&equal(r,native80(want)));}
        {volatile long double want=x*y;CHECK(cm_ext80_mul(a,b,&r)&&equal(r,native80(want)));}
        if(b.significand){volatile long double want=x/y;CHECK(cm_ext80_div(a,b,&r)&&equal(r,native80(want)));}
    }
    printf("portable binary80: %" PRIu64 " checks passed (known answers and native x87 differential)\n",count);
#else
    printf("portable known answers: %" PRIu64 " checks; x87 oracle unavailable\n",count);
#endif
    return 0;
}
