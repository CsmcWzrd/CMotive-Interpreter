/* Portable parser known-answer and independent x87 conversion checks. */
#include "extended80_parse.h"
#include <errno.h>
#include <float.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define I80 UINT64_C(0x8000000000000000)
static unsigned count;
#define CHECK(c) do{count++;if(!(c)){fprintf(stderr,"line %d failure: %s, text=%s\n",__LINE__,#c,text);return 1;}}while(0)
static int equal(cm_ext80 a,cm_ext80 b){return a.significand==b.significand&&a.sign_exponent==b.sign_exponent;}
static uint64_t rng(void){static uint64_t s=UINT64_C(0x19372dbe6a41803b);s^=s<<13;s^=s>>7;s^=s<<17;return s;}
int main(void){
    char text[2100];cm_ext80 v,w;unsigned i;int j;
    struct row {const char *s;uint64_t sig;uint16_t exp;} known[]={
        {"0",0,0},{"-0",0,0x8000},{"1",I80,16383},{"-1",I80,0xbfff},
        {"9007199254740993",UINT64_C(0x8000000000000400),16436},
        {"18446744073709551615",UINT64_MAX,16446},
        {"0x1p-16445",1,0},{"0x1.8p-16444",3,0},
        {"0x1.fffffffffffffffep16383",UINT64_MAX,0x7ffe},
        {"1.0000000000000000001",I80+1,16383},
        {"0x1.0000000000000001p0",I80,16383},
        {"0x1.0000000000000003p0",I80+2,16383},
        {"-Inf",I80,0xffff},{"NaN",I80|UINT64_C(0x4000000000000000),0x7fff}};
    const char *invalid[]={""," ","1 "," 1","1e","1e+","0x","0x.p0",".","1.2.3","1L","1,2","nan(payload)","1e5000","1e-5000","0x1p-16446","0x1p16384"};
    for(i=0;i<sizeof(known)/sizeof(known[0]);++i){strcpy(text,known[i].s);CHECK(cm_ext80_parse(text,&v)==CM_EXT80_PARSE_OK);CHECK(v.significand==known[i].sig&&v.sign_exponent==known[i].exp);}
    for(i=0;i<sizeof(invalid)/sizeof(invalid[0]);++i){strcpy(text,invalid[i]);w=cm_ext80_from_i64(42);v=w;CHECK(cm_ext80_parse(text,&v)!=CM_EXT80_PARSE_OK&&equal(v,w));}
    memset(text,'1',1025);text[1025]=0;CHECK(cm_ext80_parse(text,&v)==CM_EXT80_PARSE_LIMIT);
    for(i=0;i<10000;++i){uint64_t n=rng();snprintf(text,sizeof(text),"%" PRIu64,n);CHECK(cm_ext80_parse(text,&v)==CM_EXT80_PARSE_OK&&equal(v,cm_ext80_from_u64(n)));}
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384
    if(sizeof(long double)==12||sizeof(long double)==16){
        for(i=0;i<3000;++i){
            long double x;unsigned char wire[16]={0};char *end;enum cm_ext80_parse_result rc;
            unsigned digits=1+(unsigned)(rng()%60),at=0,point=(unsigned)(rng()%(digits+1));
            if(rng()&1)text[at++]='-';
            for(j=0;j<(int)digits;++j){if((unsigned)j==point)text[at++]='.';text[at++]=(char)('0'+rng()%10);}
            if(point==digits)text[at++]='.';
            snprintf(text+at,sizeof(text)-at,"e%d",i%8==0?(int)(rng()%10020)-5010:(int)(rng()%701)-350);
            errno=0;x=strtold(text,&end);rc=cm_ext80_parse(text,&v);
            CHECK(!*end);
            if(errno==ERANGE&&(x==0.0L||isinf(x)))CHECK(rc==CM_EXT80_PARSE_RANGE);
            else{CHECK(rc==CM_EXT80_PARSE_OK);memcpy(wire,&x,10);CHECK(cm_ext80_decode(wire,&w)&&equal(v,w));}
        }
        for(i=0;i<3000;++i){
            static const char h[]="0123456789abcdef";
            long double x;unsigned char wire[16]={0};char *end;enum cm_ext80_parse_result rc;
            unsigned digits=1+(unsigned)(rng()%60),at=0,point=(unsigned)(rng()%(digits+1));
            if(rng()&1)text[at++]='-';
            text[at++]='0';text[at++]='x';
            for(j=0;j<(int)digits;++j){if((unsigned)j==point)text[at++]='.';text[at++]=h[rng()%16];}
            if(point==digits)text[at++]='.';
            snprintf(text+at,sizeof(text)-at,"p%d",i%4==0?(int)(rng()%33020)-16510:(int)(rng()%701)-350);
            errno=0;x=strtold(text,&end);rc=cm_ext80_parse(text,&v);
            CHECK(!*end);
            if(errno==ERANGE&&(x==0.0L||isinf(x)))CHECK(rc==CM_EXT80_PARSE_RANGE);
            else{CHECK(rc==CM_EXT80_PARSE_OK);memcpy(wire,&x,10);CHECK(cm_ext80_decode(wire,&w)&&equal(v,w));}
        }
        {long double x;unsigned char wire[16]={0};char *end;
         memset(text,'9',1024);strcpy(text+1024,"e-1023");errno=0;x=strtold(text,&end);
         CHECK(!*end&&cm_ext80_parse(text,&v)==CM_EXT80_PARSE_OK);
         memcpy(wire,&x,10);CHECK(cm_ext80_decode(wire,&w)&&equal(v,w));}
        printf("portable binary80 parser: %u known-answer and native x87 differential checks passed\n",count);return 0;
    }
#else
    (void)j;
#endif
    printf("portable binary80 parser: %u known-answer checks passed; x87 oracle unavailable\n",count);return 0;
}
