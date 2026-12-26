/* Experimental canonical Ldouble service dispatch; exact wire oracles. BSL-1.0. */
#include "host_services.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fenv.h>
#include <math.h>
#define I80 UINT64_C(0x8000000000000000)
static unsigned checks;
static char error[512];
#define CHECK(c) do{ ++checks; if(!(c)){fprintf(stderr,"portable host check failed at %d: %s: %s\n",__LINE__,#c,error);exit(1);} }while(0)
static cm_host_value i(int64_t x){cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=x;return v;}
static cm_host_value s(const char *x){cm_host_value v={0};v.kind=CM_HOST_STRING;v.data=(unsigned char*)x;v.size=strlen(x);v.capacity=v.size+1;return v;}
static cm_host_value d(double x){cm_host_value v={0};v.kind=CM_HOST_NUMBER;v.number=x;return v;}
static cm_host_value ext(uint64_t sig,uint16_t se){
 cm_host_value v={0};unsigned char b[16];cm_ext80 exact={sig,se};v.kind=CM_HOST_EXTENDED;
 CHECK(cm_ext80_encode(exact,b)&&cm_host_value_set_extended_wire(&v,b));return v;
}
static cm_host_value do_call(cm_host_context *c,const char *suffix,cm_host_value *a,size_t n){
 cm_host_value r={0};char name[128];snprintf(name,sizeof(name),"cmotive_sys_ldouble_%s",suffix);
 CHECK(cm_host_call(c,name,a,n,&r,error,sizeof(error)));return r;
}
static void reject(cm_host_context *c,const char *suffix,cm_host_value *a,size_t n,const char *diagnostic){
 cm_host_value r={0};char name[128];snprintf(name,sizeof(name),"cmotive_sys_ldouble_%s",suffix);
 CHECK(!cm_host_call(c,name,a,n,&r,error,sizeof(error)));CHECK(strstr(error,diagnostic)!=NULL);cm_host_value_clear(&r);
}
static void eq(cm_host_value v,uint64_t sig,uint16_t se){
 unsigned char b[16];cm_ext80 exact;
 CHECK(v.kind==CM_HOST_EXTENDED&&v.extended_wire_valid);
 CHECK(cm_host_value_get_extended_wire(&v,b)&&cm_ext80_decode(b,&exact));
 CHECK(exact.significand==sig&&exact.sign_exponent==se);
}
static void status_checks(void){
 cm_host_context *c=cm_host_create(NULL,NULL,NULL);cm_host_value a[3],r;
 CHECK(c!=NULL);
 a[0]=ext(I80,0x4000);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));eq(do_call(c,"sqrt",a,1),UINT64_C(0xb504f333f9de6484),0x3fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 a[0]=ext(I80,0xbfff);eq(do_call(c,"sqrt",a,1),UINT64_C(0xc000000000000000),0x7fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==(FE_INVALID|FE_INEXACT)&&errno==EDOM);
 CHECK(cm_host_call(c,"cmotive_sys_error_last",NULL,0,&r,error,sizeof(error))&&r.integer==EDOM);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(I80,0x3fff);a[1]=i(3);
 eq(do_call(c,"ldexp",a,2),I80,0x4002);CHECK(fetestexcept(FE_ALL_EXCEPT)==0&&errno==0);
 CHECK(cm_host_call(c,"cmotive_sys_error_last",NULL,0,&r,error,sizeof(error))&&r.integer==EDOM);
 a[0]=ext(UINT64_MAX,0x7ffe);a[1]=i(INT32_MAX);
 eq(do_call(c,"ldexp",a,2),I80,0x7fff);CHECK(fetestexcept(FE_ALL_EXCEPT)==(FE_OVERFLOW|FE_INEXACT)&&errno==ERANGE);
 CHECK(cm_host_call(c,"cmotive_sys_error_last",NULL,0,&r,error,sizeof(error))&&r.integer==ERANGE);
 a[1]=i(INT64_MAX);reject(c,"ldexp",a,2,"exponent exceeds Int32");
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(I80,0x3fff);a[1]=a[0];a[2]=a[0];eq(do_call(c,"fma",a,3),I80,0x4000);
 CHECK(!fetestexcept(FE_ALL_EXCEPT));
 a[2].extended_wire.sign_exponent=0;reject(c,"fma",a,3,"canonical Ldouble argument");CHECK(!fetestexcept(FE_ALL_EXCEPT));
 a[0]=ext(I80,0x3ffe);eq(do_call(c,"nearbyint",a,1),0,0);CHECK(!fetestexcept(FE_ALL_EXCEPT));
 eq(do_call(c,"rint",a,1),0,0);CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(0,0);eq(do_call(c,"logb",a,1),I80,0xffff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_DIVBYZERO&&errno==0);
 a[1]=ext(I80,0x3fff);eq(do_call(c,"nextafter",a,2),1,0);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==(FE_DIVBYZERO|FE_UNDERFLOW|FE_INEXACT));
 a[0]=ext(0,0x8000);a[1]=ext(0,0);eq(do_call(c,"fmin",a,2),0,0x8000);eq(do_call(c,"fmax",a,2),0,0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=a[1];reject(c,"div",a,2,"division by zero");CHECK(!fetestexcept(FE_ALL_EXCEPT));
 cm_host_destroy(c);
}
static void algebra_checks(void){
 cm_host_context *c=cm_host_create(NULL,NULL,NULL);cm_host_value a[2];
 CHECK(c!=NULL&&!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(UINT64_C(0xd800000000000000),0x4003);eq(do_call(c,"cbrt",a,1),UINT64_C(0xc000000000000000),0x4000);
 CHECK(!fetestexcept(FE_ALL_EXCEPT));
 a[0]=ext(I80,0x4000);eq(do_call(c,"cbrt",a,1),UINT64_C(0xa14517cc6b945711),0x3fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(I80,0x4002);eq(do_call(c,"exp2",a,1),I80,0x4007);
 CHECK(!fetestexcept(FE_ALL_EXCEPT));
 a[0]=ext(1,0);eq(do_call(c,"log2",a,1),UINT64_C(0x807a000000000000),0xc00d);
 CHECK(!fetestexcept(FE_ALL_EXCEPT));
 a[0]=ext(UINT64_C(0xc000000000000000),0x4000);a[1]=ext(I80,0xc001);
 eq(do_call(c,"hypot",a,2),UINT64_C(0xa000000000000000),0x4001);
 CHECK(!fetestexcept(FE_ALL_EXCEPT)&&errno==0);
 a[0]=ext(I80,0x3fff);a[1]=a[0];eq(do_call(c,"hypot",a,2),UINT64_C(0xb504f333f9de6484),0x3fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(UINT64_MAX,0x7ffe);a[1]=a[0];eq(do_call(c,"hypot",a,2),I80,0x7fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==(FE_OVERFLOW|FE_INEXACT)&&errno==ERANGE);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(1,0);a[1]=a[0];eq(do_call(c,"hypot",a,2),1,0);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==(FE_UNDERFLOW|FE_INEXACT)&&errno==ERANGE);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(UINT64_C(0xc000000000000001),0x7fff);a[1]=ext(I80,0xffff);
 eq(do_call(c,"hypot",a,2),I80,0x7fff);CHECK(!fetestexcept(FE_ALL_EXCEPT)&&errno==0);
 a[0]=ext(I80,0x3ffe);eq(do_call(c,"exp2",a,1),UINT64_C(0xb504f333f9de6484),0x3fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(UINT64_C(0x807bffffffffffff),0xc00d);eq(do_call(c,"exp2",a,1),1,0);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==(FE_UNDERFLOW|FE_INEXACT)&&errno==ERANGE);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(UINT64_C(0x807c000000000001),0xc00d);eq(do_call(c,"exp2",a,1),0,0);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==(FE_UNDERFLOW|FE_INEXACT)&&errno==ERANGE);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(UINT64_C(0xc000000000000000),0x4000);eq(do_call(c,"log2",a,1),UINT64_C(0xcae00d1cfdeb43d0),0x3fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(I80|1,0x3fff);eq(do_call(c,"log2",a,1),UINT64_C(0xb8aa3b295c17f0bb),0x3fc0);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));
 a[0]=ext(I80,0x4000);eq(do_call(c,"log",a,1),UINT64_C(0xb17217f7d1cf79ac),0x3ffe);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(I80,0x3ffe);eq(do_call(c,"log",a,1),UINT64_C(0xb17217f7d1cf79ac),0xbffe);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(I80|1,0x3fff);eq(do_call(c,"log",a,1),UINT64_MAX,0x3fbf);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(UINT64_MAX,0x3ffe);eq(do_call(c,"log",a,1),I80,0xbfbf);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(1,0);eq(do_call(c,"log",a,1),UINT64_C(0xb21b38b6aa03736c),0xc00c);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INEXACT&&errno==0);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(I80,0x3fff);eq(do_call(c,"log",a,1),0,0);
 CHECK(!fetestexcept(FE_ALL_EXCEPT)&&errno==0);
 a[0]=ext(0,0x8000);eq(do_call(c,"log",a,1),I80,0xffff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_DIVBYZERO&&errno==ERANGE);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(I80,0xbfff);eq(do_call(c,"log",a,1),UINT64_C(0xc000000000000000),0x7fff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_INVALID&&errno==EDOM);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));a[0]=ext(UINT64_C(0xc000000000000017),0xffff);eq(do_call(c,"log",a,1),UINT64_C(0xc000000000000017),0xffff);
 CHECK(!fetestexcept(FE_ALL_EXCEPT)&&errno==0);
 a[0]=ext(0,0);eq(do_call(c,"log2",a,1),I80,0xffff);
 CHECK(fetestexcept(FE_ALL_EXCEPT)==FE_DIVBYZERO&&errno==ERANGE);
 CHECK(!feclearexcept(FE_ALL_EXCEPT));cm_host_destroy(c);
}
static void format_checks(void) {
    FILE *output=tmpfile();cm_host_context *c;cm_host_value a[4],r;char text[128]={0},format_buffer[64],before[64];
    const char *expected="9007199254740993\n[   1.250] %\n0xa.000p-3";
    CHECK(output!=NULL);c=cm_host_create(NULL,output,NULL);CHECK(c!=NULL);
    a[0]=ext(I80|UINT64_C(0x400),0x4034);a[1]=i(1);
    CHECK(do_call(c,"print",a,2).integer==17);
    a[1]=i(2);reject(c,"print",a,2,"newline flag");
    a[0]=s("[%8.3Lf] %%\n");a[1]=ext(UINT64_C(0xa000000000000000),0x3fff);
    CHECK(cm_host_call(c,"cmotive_sys_io_format_ldouble",a,2,&r,error,sizeof(error))&&r.integer==13);
    a[0]=s("%.3La");
    CHECK(cm_host_call(c,"cmotive_sys_io_format_ldouble",a,2,&r,error,sizeof(error))&&r.integer==10);
    CHECK(ftell(output)==(long)strlen(expected));
    rewind(output);CHECK(fread(text,1,sizeof(text)-1,output)==strlen(expected));CHECK(!strcmp(text,expected));
    memset(format_buffer,'!',sizeof(format_buffer));memset(&a[0],0,sizeof(a[0]));a[0].kind=CM_HOST_BYTES;a[0].data=(unsigned char *)format_buffer;a[0].size=a[0].capacity=sizeof(format_buffer);
    a[1]=s("%2$*1$.3Lf");a[2]=i(-10);a[3]=ext(UINT64_C(0xa000000000000000),0x3fff);
    CHECK(cm_host_call(c,"cmotive_sys_io_sprintf_values",a,4,&r,error,sizeof(error))&&r.integer==10);
    CHECK(!strcmp(format_buffer,"1.250     "));
    a[1]=s("%2$.*1$Lg");a[2]=i(-1);
    CHECK(cm_host_call(c,"cmotive_sys_io_sprintf_values",a,4,&r,error,sizeof(error))&&r.integer==4);
    CHECK(!strcmp(format_buffer,"1.25"));
    memcpy(before,format_buffer,sizeof(before));a[1]=s("%2$*1$.3Lf");a[2]=i(100);
    CHECK(!cm_host_call(c,"cmotive_sys_io_sprintf_values",a,4,&r,error,sizeof(error)));
    CHECK(!memcmp(before,format_buffer,sizeof(before)));
    a[1]=s("%2$*1$.3Lf");a[2]=i(10);a[3].extended_wire.sign_exponent=0;
    CHECK(!cm_host_call(c,"cmotive_sys_io_sprintf_values",a,4,&r,error,sizeof(error)));
    CHECK(!memcmp(before,format_buffer,sizeof(before)));
    cm_host_destroy(c);fclose(output);
}
int main(void){
 cm_host_context *c=cm_host_create(NULL,NULL,NULL);cm_host_value a[3],v,r;
 CHECK(c!=NULL&&cm_host_ldouble_uses_portable());CHECK(fegetround()==FE_TONEAREST);
 a[0]=s("9007199254740993");v=do_call(c,"parse",a,1);eq(v,I80|UINT64_C(0x400),0x4034);
 a[0]=v;a[1]=ext(I80,0x3fff);eq(do_call(c,"add",a,2),I80|UINT64_C(0x800),0x4034);
 eq(do_call(c,"sub",a,2),I80,0x4034);eq(do_call(c,"neg",a,1),I80|UINT64_C(0x400),0xc034);
 a[1]=ext(I80,0x4000);eq(do_call(c,"mul",a,2),I80|UINT64_C(0x400),0x4035);
 eq(do_call(c,"div",a,2),I80|UINT64_C(0x400),0x4033);
 a[1]=ext(0,0x8000);reject(c,"div",a,2,"division by zero");
 CHECK(do_call(c,"to_i64",a,1).integer==INT64_C(9007199254740993));
 a[0]=i(INT64_MIN);eq(do_call(c,"from_i64",a,1),I80,0xc03e);
 a[0]=i(-1);v=do_call(c,"from_u64",a,1);eq(v,UINT64_MAX,0x403e);a[0]=v;
 CHECK(do_call(c,"to_u64",a,1).integer==-1);reject(c,"to_i64",a,1,"Int64 range");
 a[0]=s("0x1p-16445");v=do_call(c,"parse",a,1);eq(v,1,0);a[0]=v;CHECK(do_call(c,"fpclassify",a,1).integer==3);
 a[0]=s("0x1p16383");eq(do_call(c,"parse",a,1),I80,0x7ffe);
 a[0]=s("0x1p16384");reject(c,"parse",a,1,"representable range");
 a[0]=s("0x1p-16447");reject(c,"parse",a,1,"representable range");
 CHECK(cm_host_call(c,"cmotive_sys_error_last",NULL,0,&r,error,sizeof(error))&&r.integer==ERANGE);
 a[0]=s(" 1.0");reject(c,"parse",a,1,"invalid Ldouble literal");
 a[0]=s("1.0 suffix");reject(c,"parse",a,1,"invalid Ldouble literal");
 a[0]=s("nan");v=do_call(c,"parse",a,1);a[0]=v;a[1]=ext(I80,0x3fff);
 CHECK(do_call(c,"compare",a,2).integer==2);CHECK(do_call(c,"isnan",a,1).integer==1);CHECK(do_call(c,"isfinite",a,1).integer==0);CHECK(do_call(c,"to_bool",a,1).integer==1);
 a[0]=ext(0,0x8000);a[1]=ext(0,0);CHECK(do_call(c,"compare",a,2).integer==0);CHECK(do_call(c,"to_bool",a,1).integer==0);CHECK(do_call(c,"signbit",a,1).integer==1);
 a[0]=ext(I80,0x7fff);CHECK(do_call(c,"isinf",a,1).integer==1);
 a[0]=d(1.5);eq(do_call(c,"from_double",a,1),I80|UINT64_C(0x4000000000000000),0x3fff);
 a[0]=ext(I80|(UINT64_C(1)<<39)|1,0x3fff);CHECK(do_call(c,"to_float",a,1).number==1.00000011920928955078125);
 a[0]=ext(UINT64_MAX,0x7ffe);CHECK(isinf(do_call(c,"to_double",a,1).number));
 eq(do_call(c,"pi",NULL,0),UINT64_C(0xc90fdaa22168c235),0x4000);
 eq(do_call(c,"e",NULL,0),UINT64_C(0xadf85458a2bb4a9b),0x4000);
 eq(do_call(c,"epsilon",NULL,0),I80,0x3fc0);eq(do_call(c,"min",NULL,0),I80,1);eq(do_call(c,"max",NULL,0),UINT64_MAX,0x7ffe);
 a[0]=ext(I80,0x3fff);reject(c,"sin",a,1,"not yet qualified");eq(do_call(c,"sqrt",a,1),I80,0x3fff);
 status_checks();
 algebra_checks();
 format_checks();
 a[0].extended_wire.sign_exponent=0;a[0].extended_wire.significand=I80;
 reject(c,"to_bool",a,1,"canonical Ldouble argument");
#ifdef FE_DOWNWARD
 if(fesetround(FE_DOWNWARD)==0){a[0]=i(1);reject(c,"from_i64",a,1,"round-to-nearest-even");CHECK(fesetround(FE_TONEAREST)==0);}
#endif
 cm_host_destroy(c);printf("PASS: %u experimental portable host checks\n",checks);return 0;
}
