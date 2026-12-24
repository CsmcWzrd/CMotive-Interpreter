#include "extended80_hex.h"
#include <assert.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
static uint64_t seed=UINT64_C(0x728ece87a4aab547);
static unsigned long checks;
static uint64_t rand64(void){seed^=seed<<13;seed^=seed>>7;seed^=seed<<17;return seed;}
static cm_ext80 make(uint64_t s,unsigned e,int neg){cm_ext80 x={s,(uint16_t)(e|(neg?0x8000:0))};return x;}
static void expected(cm_ext80 a,char c,int p,unsigned w,unsigned f,const char *want){
    char *got;size_t n=cm_ext80_format_hex(a,c,p,w,f,NULL,0);
    assert(n==strlen(want));got=malloc(n+1);assert(got);
    memset(got,0x5a,n+1);
    assert(!cm_ext80_format_hex(a,c,p,w,f,got,n));
    assert(got[0]==0x5a&&got[n]==0x5a);
    assert(cm_ext80_format_hex(a,c,p,w,f,got,n+1)==n);
    if(strcmp(want,got)){
        fprintf(stderr,"format %c prec %d width %u flags %u: expected '%s', received '%s'\n",c,p,w,f,want,got);
        abort();
    }
    ++checks;free(got);
}
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
static int native_ok(void){
    const long double one=1.0L;unsigned char expected[16];
    assert(cm_ext80_encode(cm_ext80_from_i64(1),expected));return (sizeof(long double)==12||sizeof(long double)==16)&&!memcmp(&one,expected,10);
}
static long double unpack(cm_ext80 v){
    unsigned char wire[16];long double y=0;assert(cm_ext80_encode(v,wire));memcpy(&y,wire,10);return y;
}
static cm_ext80 random_finite(unsigned exponent){
    uint64_t s=rand64();
    if(exponent)s|=UINT64_C(0x8000000000000000);else s&=UINT64_C(0x7fffffffffffffff);
    return make(s,exponent,(int)(rand64()&1));
}
static void compare(cm_ext80 a,char c,int p,unsigned w,unsigned f){
    char fmt[64],buf[10000];unsigned at=0;int n;long double x=unpack(a);
    fmt[at++]='%';
    if(f&1)fmt[at++]='-';
    if(f&2)fmt[at++]='+';
    if(f&4)fmt[at++]=' ';
    if(f&8)fmt[at++]='#';
    if(f&16)fmt[at++]='0';
    if(w)at+=(unsigned)snprintf(fmt+at,sizeof(fmt)-at,"%u",w);
    if(p>=0)at+=(unsigned)snprintf(fmt+at,sizeof(fmt)-at,".%d",p);
    fmt[at++]='L';fmt[at++]=c;fmt[at]=0;
    n=snprintf(buf,sizeof(buf),fmt,x);assert(n>0&&(size_t)n<sizeof(buf));
    expected(a,c,p,w,f,buf);
}
#endif
int main(void){
    const uint64_t I=UINT64_C(0x8000000000000000);
    cm_ext80 one=make(I,16383,0),zero=make(0,0,0),negative_zero=make(0,0,1);
    cm_ext80 inf=make(I,32767,0),nan=make(I|(I>>1),32767,1);
    expected(one,'a',-1,0,0,"0x8p-3");
    expected(one,'A',3,0,CM_EXT80_FMT_ALT,"0X8.000P-3");
    expected(zero,'a',0,0,0,"0x0p+0");
    expected(negative_zero,'a',-1,0,0,"-0x0p+0");
    expected(make(1,0,0),'a',-1,0,0,"0x0.000000000000001p-16385");
    expected(make(UINT64_MAX,16383,0),'a',0,0,0,"0x1p+1");
    expected(make(I+(I>>4),16383,0),'a',0,0,0,"0x8p-3");
    expected(one,'A',0,10,CM_EXT80_FMT_PLUS|CM_EXT80_FMT_ZERO,"+0X0008P-3");
    expected(inf,'A',3,8,CM_EXT80_FMT_PLUS|CM_EXT80_FMT_ZERO,"    +INF");
    expected(nan,'a',0,0,0,"-nan");
    assert(!cm_ext80_format_hex(one,'f',0,0,0,NULL,0));
    assert(!cm_ext80_format_hex(make(I,0,0),'a',0,0,0,NULL,0));
    assert(cm_ext80_format_hex(one,'a',1048576,0,0,NULL,0)==1048583);
    assert(!cm_ext80_format_hex(one,'a',1048577,0,0,NULL,0));
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
    if(!native_ok()){fprintf(stderr,"native x87 wire oracle unavailable\n");return 2;}
    for(unsigned i=0;i<150000u;i++){
        cm_ext80 x=random_finite((unsigned)(rand64()%32767));
        int p=(int)(rand64()%34)-1;unsigned w=(unsigned)(rand64()%64),f=(unsigned)(rand64()%32);
        compare(x,rand64()&1?'a':'A',p,w,f);
    }
    for(unsigned i=0;i<10000u;i++)compare(random_finite(0),i&1?'a':'A',(int)(i%20)-1,i%32,i%32);
    compare(inf,'a',5,8,31);compare(nan,'A',2,10,16);
    puts("native x87 differential oracle executed");
#else
    (void)rand64;
    puts("native x87 differential oracle not run in this profile");
#endif
    printf("portable binary80 hex formatting: %lu checks passed\n",checks);return 0;
}
