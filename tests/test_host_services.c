/* Managed host service contract and integration checks. Boost 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "host_services.h"
#include <errno.h>
#include <float.h>
#include <locale.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <pthread.h>

static unsigned checks;
static char error[512];
#define CHECK(x) do {checks++;if(!(x)){fprintf(stderr,"host check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,error);exit(1);}}while(0)
static cm_host_value i(int64_t n){cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=n;return v;}
static cm_host_value u(uint64_t n){cm_host_value v={0};v.kind=CM_HOST_UNSIGNED;memcpy(&v.integer,&n,sizeof(n));return v;}
static cm_host_value h(int64_t n){cm_host_value v=i(n);v.kind=CM_HOST_HANDLE;return v;}
static cm_host_value d(double n){cm_host_value v={0};v.kind=CM_HOST_NUMBER;v.number=n;return v;}
static cm_host_value s(const char *p){cm_host_value v={0};v.kind=CM_HOST_STRING;v.data=(unsigned char *)p;v.size=p?strlen(p):0;v.capacity=p?v.size+1:0;return v;}
static cm_host_value b(void *p,size_t n){cm_host_value v={0};v.kind=CM_HOST_BYTES;v.data=(unsigned char *)p;v.size=v.capacity=n;return v;}
static cm_host_value call(cm_host_context *c,const char *name,cm_host_value *a,size_t n){cm_host_value r={0};CHECK(cm_host_call(c,name,a,n,&r,error,sizeof(error)));return r;}
static int64_t integer(cm_host_context *c,const char *name,cm_host_value *a,size_t n){cm_host_value r=call(c,name,a,n);int64_t value=r.integer;cm_host_value_clear(&r);return value;}
static void rejected(cm_host_context *c,const char *name,cm_host_value *a,size_t n){cm_host_value r={0};CHECK(!cm_host_call(c,name,a,n,&r,error,sizeof(error)));CHECK(*error);cm_host_value_clear(&r);}

static void io_tests(void){
 FILE *input=tmpfile(),*output=tmpfile();cm_host_context *c;cm_host_value a[8],r;char out[128]={0},small[4]={0};
 CHECK(input&&output);fputs("123 -9223372036854775808 word longword",input);rewind(input);c=cm_host_create(input,output,output);CHECK(c);
 a[0]=s("abc");CHECK(integer(c,"cmotive_sys_io_print",a,1)==3);a[0]=i(-42);CHECK(integer(c,"cmotive_sys_io_print_int",a,1)==3);a[0]=s("!");CHECK(integer(c,"cmotive_sys_io_println",a,1)==2);
 CHECK(integer(c,"cmotive_sys_io_flush",NULL,0)==0);rewind(output);CHECK(fread(out,1,8,output)==8&&!memcmp(out,"abc-42!\n",8));
 a[0]=b(out,sizeof(out));a[1]=s("100%% ready");CHECK(integer(c,"cmotive_sys_io_sprintf",a,2)==10&&!strcmp(out,"100% ready"));
 a[0]=b(small,sizeof(small));a[1]=s("overflow");rejected(c,"cmotive_sys_io_sprintf",a,2);CHECK(small[0]==0);
 a[0]=s("%n");rejected(c,"cmotive_sys_io_printf",a,1);a[0]=s("%s");rejected(c,"cmotive_sys_io_scanf",a,1);
 a[0]=i(0);a[0].kind=CM_HOST_INTEGER_REF;CHECK(integer(c,"cmotive_sys_io_scan_int",a,1)==1&&a[0].integer==123);CHECK(integer(c,"cmotive_sys_io_scan_int",a,1)==1&&a[0].integer==INT64_MIN);
 a[0]=b(out,sizeof(out));CHECK(integer(c,"cmotive_sys_io_scan_string",a,1)==1&&!strcmp(out,"word"));a[0]=b(small,sizeof(small));CHECK(integer(c,"cmotive_sys_io_scan_string",a,1)==0&&!strcmp(small,"lon"));
 r=call(c,"cmotive_sys_error_last",NULL,0);CHECK(r.integer==ENOBUFS);cm_host_value_clear(&r);
 a[0]=s("%s");r=call(c,"cmotive_sys_io_set_input_format",a,1);cm_host_value_clear(&r);a[0]=i(0);a[0].kind=CM_HOST_INTEGER_REF;rejected(c,"cmotive_sys_io_scan_int",a,1);
 a[0]=s("%1000s");rejected(c,"cmotive_sys_io_set_input_format",a,1);
 cm_host_destroy(c);fclose(input);fclose(output);
}
static void stream_format_tests(void){
 FILE *output=tmpfile();cm_host_context *c;cm_host_value a[8],r;char actual[512]={0};long position;size_t index;
 const char *bad[]={"%n","%p","%d%s","%*d","%999999999999d","%Ls","%ls","%+s","%0c","%#d","bad%"};
 const char *expected="label[   xy] %\n-42\n+00017 0x00ff 1.25 9007199254740993\n";
 CHECK(output);c=cm_host_create(NULL,output,NULL);CHECK(c);
 a[0]=s("label[%5s] %%\n");a[1]=s("xy");CHECK(integer(c,"cmotive_sys_io_format_string",a,2)==15);
 a[0]=s("%d\n");a[1]=i(-42);CHECK(integer(c,"cmotive_sys_io_format_int",a,2)==4);
 a[0]=s("%+06lld ");a[1]=i(17);CHECK(integer(c,"cmotive_sys_io_format_int",a,2)==7);
 a[0]=s("%#06x ");a[1]=i(255);CHECK(integer(c,"cmotive_sys_io_format_uint",a,2)==7);
 a[0]=s("%.2f ");a[1]=d(1.25);CHECK(integer(c,"cmotive_sys_io_format_double",a,2)==5);
 a[0]=s("%.21Lg\n");a[1].kind=CM_HOST_EXTENDED;a[1].extended=9007199254740993.0L;CHECK(integer(c,"cmotive_sys_io_format_ldouble",a,2)==17);
 position=ftell(output);CHECK(position==(long)strlen(expected));
 for(index=0;index<sizeof(bad)/sizeof(bad[0]);index++){a[0]=s(bad[index]);rejected(c,"cmotive_sys_io_validate_output_format",a,1);}
 a[0]=s("%s");a[1]=i(2);rejected(c,"cmotive_sys_io_format_int",a,2);
 a[0]=s("%d");a[1]=s("wrong");rejected(c,"cmotive_sys_io_format_string",a,2);
 a[0]=s("%1048576d");a[1]=i(1);rejected(c,"cmotive_sys_io_format_int",a,2);CHECK(ftell(output)==position);
 a[0]=s("%d\n");r=call(c,"cmotive_sys_io_validate_output_format",a,1);cm_host_value_clear(&r);
 rewind(output);CHECK(fread(actual,1,sizeof(actual)-1,output)==strlen(expected));CHECK(!strcmp(actual,expected));
 cm_host_destroy(c);fclose(output);
}
static void file_tests(cm_host_context *c,const char *dir){
 cm_host_value a[8],r;char first[512],second[512],child[512];unsigned char bytes[]={0,1,255,4},buffer[8]={0};int64_t file;
 snprintf(first,sizeof(first),"%s/first.bin",dir);snprintf(second,sizeof(second),"%s/second.bin",dir);snprintf(child,sizeof(child),"%s/child",dir);
 a[0]=s(first);a[1]=s("w+b");file=integer(c,"cmotive_sys_file_open",a,2);CHECK(file>0);
 a[0]=h(file);a[1]=b(bytes,sizeof(bytes));a[2]=i(sizeof(bytes));CHECK(integer(c,"cmotive_sys_file_write",a,3)==4);
 CHECK(integer(c,"cmotive_sys_file_tell",a,1)==4);CHECK(integer(c,"cmotive_sys_file_flush",a,1)==0);
 a[1]=i(0);a[2]=i(0);CHECK(integer(c,"cmotive_sys_file_seek",a,3)==0);
 a[1]=b(buffer,sizeof(buffer));a[2]=i(4);CHECK(integer(c,"cmotive_sys_file_read",a,3)==4&&!memcmp(buffer,bytes,4));
 a[2]=i(9);rejected(c,"cmotive_sys_file_read",a,3);a[2]=i(-1);rejected(c,"cmotive_sys_file_read",a,3);
 CHECK(integer(c,"cmotive_sys_file_close",a,1)==0);rejected(c,"cmotive_sys_file_close",a,1);a[0]=h(0);CHECK(integer(c,"cmotive_sys_file_close",a,1)==0);
 a[0]=s(first);CHECK(integer(c,"cmotive_sys_filesystem_exists",a,1)==1);CHECK(integer(c,"cmotive_sys_filesystem_is_file",a,1)==1);CHECK(integer(c,"cmotive_sys_filesystem_is_directory",a,1)==0);CHECK(integer(c,"cmotive_sys_filesystem_size",a,1)==4);
 a[1]=s(second);CHECK(integer(c,"cmotive_sys_filesystem_rename",a,2)==0);CHECK(integer(c,"cmotive_sys_filesystem_exists",a,1)==0);
 a[0]=s(second);CHECK(integer(c,"cmotive_sys_filesystem_remove",a,1)==0);a[1]=s("rb");CHECK(integer(c,"cmotive_sys_file_open",a,2)==0);
 a[0]=s(child);CHECK(integer(c,"cmotive_sys_filesystem_mkdir",a,1)==0);CHECK(integer(c,"cmotive_sys_filesystem_is_directory",a,1)==1);CHECK(integer(c,"cmotive_sys_filesystem_remove",a,1)==0);
 r=call(c,"cmotive_sys_filesystem_current_path",NULL,0);CHECK(r.kind==CM_HOST_STRING&&r.data&&r.data[0]=='/');cm_host_value_clear(&r);
}
static void string_tests(cm_host_context *c){
 cm_host_value a[8],r;int64_t parser;const char *names[]={"strdup","trim","to_upper","to_lower"};const char *expected[]={" AbC ","AbC"," ABC "," abc "};size_t z;char name[96];
 for(z=0;z<4;z++){a[0]=s(" AbC ");snprintf(name,sizeof(name),"cmotive_sys_string_%s",names[z]);r=call(c,name,a,1);CHECK(r.data&&!strcmp((char *)r.data,expected[z]));CHECK(r.owned&&r.managed_owned);cm_host_value_clear(&r);}
 a[0]=s("-2147483649");CHECK(integer(c,"cmotive_sys_string_atoi",a,1)==INT32_MIN);a[0]=s("9223372036854775808");CHECK(integer(c,"cmotive_sys_string_atoll",a,1)==INT64_MAX);
 a[0]=s("0xff");a[1]=i(0);CHECK(integer(c,"cmotive_sys_string_strtoll",a,2)==255);a[1]=i(1);rejected(c,"cmotive_sys_string_strtoll",a,2);
 a[0]=s("1.25");r=call(c,"cmotive_sys_string_strtod",a,1);CHECK(r.number==1.25);cm_host_value_clear(&r);
 a[0]=s("one,two\\,joined\nthree,,");a[1]=s("\n");a[2]=s(",");a[3]=i('\\');parser=integer(c,"cmotive_sys_string_str_parse",a,4);CHECK(parser>0);
 a[0]=h(parser);CHECK(integer(c,"cmotive_sys_string_str_parse_rows",a,1)==2);a[1]=i(0);CHECK(integer(c,"cmotive_sys_string_str_parse_cols",a,2)==2);a[2]=i(1);r=call(c,"cmotive_sys_string_str_parse_at",a,3);CHECK(!strcmp((char *)r.data,"two,joined"));CHECK(r.owned&&!r.managed_owned);cm_host_value_clear(&r);
 a[1]=i(1);CHECK(integer(c,"cmotive_sys_string_str_parse_cols",a,2)==3);a[2]=i(2);r=call(c,"cmotive_sys_string_str_parse_at",a,3);CHECK(r.data&&r.size==0);cm_host_value_clear(&r);
 a[1]=i(99);r=call(c,"cmotive_sys_string_str_parse_at",a,3);CHECK(!r.data);cm_host_value_clear(&r);r=call(c,"cmotive_sys_string_str_parse_free",a,1);cm_host_value_clear(&r);rejected(c,"cmotive_sys_string_str_parse_rows",a,1);
 a[0]=i(ENOENT);r=call(c,"cmotive_sys_string_strerror",a,1);CHECK(r.data&&r.owned&&!r.managed_owned);cm_host_value_clear(&r);
}
static void memory_clock_tests(cm_host_context *c){
 cm_host_value a[8];unsigned char bytes[8]={1,2,3,4,5,6,7,8};int64_t before,after;
 a[0]=b(bytes+1,7);a[1]=b(bytes,8);a[2]=i(5);CHECK(integer(c,"cmotive_sys_memory_copy",a,3)==5);CHECK(!memcmp(bytes,"\1\1\2\3\4\5\7\10",8));
 a[0]=b(bytes,8);a[1]=i(255);a[2]=i(3);CHECK(integer(c,"cmotive_sys_memory_set",a,3)==3&&bytes[0]==255&&bytes[2]==255&&bytes[3]==3);
 a[1]=b(bytes,8);a[2]=i(8);CHECK(integer(c,"cmotive_sys_memory_compare",a,3)==0);a[2]=i(9);rejected(c,"cmotive_sys_memory_compare",a,3);
 before=integer(c,"cmotive_sys_clock_monotonic_ns",NULL,0);a[0]=i(1);integer(c,"cmotive_sys_thread_sleep_ms",a,1);after=integer(c,"cmotive_sys_clock_monotonic_ns",NULL,0);CHECK(after-before>=1000000);
 a[0]=s("");rejected(c,"cmotive_sys_error_raise",a,1);
}
static void math_tests(cm_host_context *c){
 cm_host_value a[8],r;const cm_host_descriptor *ds;size_t count,z,j;
 ds=cm_host_descriptors(&count);
 for(z=0;z<count;z++)if(!strncmp(ds[z].name,"cmotive_sys_math_",17)){
  memset(a,0,sizeof(a));for(j=0;ds[z].arguments[j];j++){a[j]=d(0.5);if(ds[z].arguments[j]=='i')a[j]=i(2);if(ds[z].arguments[j]=='I'){a[j]=i(0);a[j].kind=CM_HOST_INTEGER_REF;}if(ds[z].arguments[j]=='N')a[j].kind=CM_HOST_NUMBER_REF;}
  r=call(c,ds[z].name,a,j);cm_host_value_clear(&r);
 }
 a[0]=d(9);r=call(c,"cmotive_sys_math_sqrt",a,1);CHECK(r.number==3);cm_host_value_clear(&r);
 a[0]=d(-1);r=call(c,"cmotive_sys_math_sqrt",a,1);CHECK(isnan(r.number));cm_host_value_clear(&r);
 a[0]=d(3.75);a[1]=d(0);a[1].kind=CM_HOST_NUMBER_REF;r=call(c,"cmotive_sys_math_modf",a,2);CHECK(r.number==.75&&a[1].number==3);cm_host_value_clear(&r);
 a[0]=d(12);a[1]=i(0);a[1].kind=CM_HOST_INTEGER_REF;r=call(c,"cmotive_sys_math_frexp_value",a,2);CHECK(r.number==.75&&a[1].integer==4);cm_host_value_clear(&r);
 a[0]=i(INT64_MIN);rejected(c,"cmotive_sys_math_abs_i64",a,1);a[0]=i(-1);a[1]=i(5);CHECK(integer(c,"cmotive_sys_math_max_u64",a,2)==-1);
 a[0]=d(-0.0);CHECK(integer(c,"cmotive_sys_math_signbit",a,1)==1);CHECK(integer(c,"cmotive_sys_math_fpclassify",a,1)==2);
}
static cm_host_value ld(long double n){cm_host_value v={0};v.kind=CM_HOST_EXTENDED;v.extended=n;return v;}
static long double extended(cm_host_context *c,const char *name,cm_host_value *a,size_t n){cm_host_value r=call(c,name,a,n);long double value=r.extended;CHECK(r.kind==CM_HOST_EXTENDED);cm_host_value_clear(&r);return value;}
static int extended_equal(long double a,long double b){return isnan(a)?isnan(b):a==b&&(a!=0.0L||signbit(a)==signbit(b));}
static void rejected_formatted_output(cm_host_context *context,FILE *output,
                                     cm_host_value *arguments,size_t count,
                                     unsigned char *destination,size_t capacity){
 unsigned char *original=malloc(capacity);long position=ftell(output);size_t old_size=arguments[0].size;
 CHECK(original&&position>=0);memcpy(original,destination,capacity);
 rejected(context,"cmotive_sys_io_sprintf_values",arguments,count);
 CHECK(!memcmp(original,destination,capacity)&&arguments[0].size==old_size);
 rejected(context,"cmotive_sys_io_format_values",arguments+1,count-1);
 CHECK(ftell(output)==position);free(original);
}
#if !defined(_WIN32)
static void console_flush_failure(const char *operation,cm_host_value *arguments,size_t count){
 FILE *output=tmpfile();cm_host_context *context;
 CHECK(output);CHECK(setvbuf(output,NULL,_IOFBF,BUFSIZ)==0);
 context=cm_host_create(NULL,output,NULL);CHECK(context);CHECK(close(fileno(output))==0);
 CHECK(integer(context,operation,arguments,count)==-1);
 CHECK(integer(context,"cmotive_sys_error_last",NULL,0)==EBADF);
 cm_host_destroy(context);(void)fclose(output);
}
#endif
static void formatted_values_tests(void){
 FILE *output=tmpfile();cm_host_context *context;cm_host_value a[CM_HOST_MAX_CALL_ARGS+1u],r;
 unsigned char destination[512],actual[512];char format[256],expected[256];size_t at,index;
 const char *mixed="signed=+00017 unsigned=0x000000ff text=[  hel] float=1.25 wide=9007199254740993 %\n";
 const char *bad[]={"before %n","before %p","%0$d","%*2$d","%ls","%lc","%Ls","%hhs","%llf","%Lx","%#d","%+u","% u","%0s","%+c","%.c","%.*c","unfinished %","%99999999999999999999999999999999d","%.1048577f","%1048577s"};
 CHECK(output);context=cm_host_create(NULL,output,NULL);CHECK(context);
 CHECK(cm_host_format_prefix(NULL)==0);
 CHECK(cm_host_format_prefix(cm_host_find("cmotive_sys_io_format_values"))==1);
 CHECK(cm_host_format_prefix(cm_host_find("cmotive_sys_io_sprintf_values"))==2);
 CHECK(cm_host_format_prefix(cm_host_find("cmotive_sys_io_format_arguments"))==0);
 CHECK(cm_host_format_prefix(cm_host_find("cmotive_sys_io_print"))==0);

 a[0]=b(destination,sizeof(destination));a[1]=s("signed=%+06lld unsigned=%#010x text=[%5.3s] float=%.2f wide=%.21Lg %%\n");
 a[2]=i(17);a[3]=u(255);a[4]=s("hello");a[5]=d(1.25);a[6]=ld(9007199254740993.0L);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,7)==(int64_t)strlen(mixed));
 CHECK(!strcmp((char *)destination,mixed)&&a[0].size==strlen(mixed)+1);
 CHECK(integer(context,"cmotive_sys_io_format_values",a+1,6)==(int64_t)strlen(mixed));
 rewind(output);memset(actual,0,sizeof(actual));CHECK(fread(actual,1,sizeof(actual),output)==strlen(mixed));
 CHECK(!memcmp(actual,mixed,strlen(mixed)));CHECK(fseek(output,0,SEEK_END)==0);

 a[0]=b(destination,sizeof(destination));a[1]=s("%d|%u|%#o|%#X|%.0u|%#.0o");
 a[2]=i(INT64_MIN);a[3]=u(UINT64_MAX);a[4]=u(8);a[5]=u(255);a[6]=u(0);a[7]=u(0);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,8)==(int64_t)strlen("-9223372036854775808|18446744073709551615|010|0XFF||0"));
 CHECK(!strcmp((char *)destination,"-9223372036854775808|18446744073709551615|010|0XFF||0"));
 a[0]=b(destination,sizeof(destination));a[1]=s("%hhd|%ld|%lld|%jd|%zd|%td");
 for(index=2;index<8;index++)a[index]=i(300);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,8)==23);
 CHECK(!strcmp((char *)destination,"300|300|300|300|300|300"));
 a[0]=b(destination,sizeof(destination));a[1]=s("%.2f|%.1e|%.3g|%a|%A|%.2f|%g|%G");
 a[2]=d(1.25);a[3]=d(1.25);a[4]=d(1.25);a[5]=d(1.5);a[6]=d(1.5);a[7]=d(-0.0);a[8]=d(INFINITY);a[9]=d(NAN);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,10)>0);
 CHECK(!strcmp((char *)destination,"1.25|1.2e+00|1.25|0x1.8p+0|0X1.8P+0|-0.00|inf|NAN"));

 a[0]=b(destination,sizeof(destination));a[1]=s("[%*.*f][%*.*s][%.*f]");
 a[2]=i(8);a[3]=i(3);a[4]=d(1.25);a[5]=i(-6);a[6]=i(3);a[7]=s("abcdef");a[8]=i(INT64_MIN);a[9]=d(1.25);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,10)==28);
 CHECK(!strcmp((char *)destination,"[   1.250][abc   ][1.250000]"));
 a[0]=b(destination,sizeof(destination));a[1]=s("X%c%cY");a[2]=i(0);a[3]=u(255);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,4)==4);
 CHECK(!memcmp(destination,"X\0\xffY\0",5)&&a[0].size==5);
 a[0]=b(destination,sizeof(destination));a[1]=s("A%%B%%");CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,2)==4&&!strcmp((char *)destination,"A%B%"));
 a[0]=b(destination,1);a[1]=s("");CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,2)==0&&destination[0]==0&&a[0].size==1);

 /* Invalid late conversions, values and resource bounds preserve both sinks. */
 memset(destination,0x5a,sizeof(destination));
 for(index=0;index<sizeof(bad)/sizeof(bad[0]);index++){
  a[0]=b(destination,sizeof(destination));a[1]=s(bad[index]);a[2]=i(-1);a[3]=i(65);
  rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
  r=call(context,"cmotive_sys_error_last",NULL,0);cm_host_value_clear(&r);
  rejected(context,"cmotive_sys_io_validate_values_format",a+1,1);
 }
 {const char *mismatched[]={"%d %s","%d %u","%d %f","%d %d","literal",""};
  for(index=0;index<sizeof(mismatched)/sizeof(mismatched[0]);index++){
   a[0]=b(destination,sizeof(destination));a[1]=s(mismatched[index]);a[2]=i(1);a[3]=h(2);
   rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
  }
 }
 a[0]=b(destination,sizeof(destination));a[1]=s("prefix=%d end=%s");a[2]=i(7);a[3]=i(8);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[3]=s("ok");rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[0]=b(destination,sizeof(destination));a[1]=s("%d");a[2]=u(UINT64_MAX);rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[1]=s("%u");a[2]=i(1);rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[1]=s("%c");a[2]=u(256);rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[2]=i(-1);rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[2]=d(65);rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[1]=s("%*s");a[2]=i(INT64_MIN);a[3]=s("ok");rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[2]=i(CM_HOST_MAX_BUFFER+1u);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[2]=u(5);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[1]=s("%.*s");a[2]=d(2);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[2]=i(CM_HOST_MAX_BUFFER+1u);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[1]=s("%.*c");a[2]=i(-1);a[3]=i(65);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[0]=b(destination,4);a[1]=s("%s");a[2]=s("four");
 {unsigned char saved[sizeof(destination)];memcpy(saved,destination,sizeof(destination));rejected(context,"cmotive_sys_io_sprintf_values",a,3);CHECK(!memcmp(saved,destination,sizeof(destination)));}
 a[0]=b(NULL,0);a[1]=s("");rejected(context,"cmotive_sys_io_sprintf_values",a,2);
 a[0]=b(NULL,4);rejected(context,"cmotive_sys_io_sprintf_values",a,2);

 /* All input values and the format are consumed before an aliased destination changes. */
 strcpy((char *)destination,"saved");a[0]=b(destination,sizeof(destination));a[1]=s("[%s] %d");a[2]=s((char *)destination);a[3]=i(9);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,4)==9&&!strcmp((char *)destination,"[saved] 9"));
 strcpy((char *)destination,"%s/%d");a[0]=b(destination,sizeof(destination));a[1]=s((char *)destination);a[2]=s((char *)destination);a[3]=i(7);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,4)==7&&!strcmp((char *)destination,"%s/%d/7"));

 /* Direct native callers receive shape validation before any string traversal. */
 {const cm_host_kind invalid[]={CM_HOST_VOID,CM_HOST_BYTES,CM_HOST_HANDLE,CM_HOST_INTEGER_REF,CM_HOST_NUMBER_REF,(cm_host_kind)99};
  for(index=0;index<sizeof(invalid)/sizeof(invalid[0]);index++){
   a[0]=b(destination,sizeof(destination));a[1]=s("%s");a[2]=s("valid");a[2].kind=invalid[index];
   rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
  }
 }
 {unsigned char unterminated[3]={'x','y','z'},embedded[4]={'x',0,'z',0};
  a[0]=b(destination,sizeof(destination));a[1]=s("%s");a[2]=b(unterminated,sizeof(unterminated));a[2].kind=CM_HOST_STRING;a[2].size=2;
  rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
  a[2]=b(embedded,sizeof(embedded));a[2].kind=CM_HOST_STRING;a[2].size=3;rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
  a[2]=s(NULL);a[2].capacity=2;rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
  a[2]=s("x");a[2].capacity=CM_HOST_MAX_BUFFER+1u;rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
  a[2]=s("x");a[2].size=SIZE_MAX;rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 }
 rejected(context,"cmotive_sys_io_format_values",NULL,1);rejected(context,"cmotive_sys_io_format_values",NULL,SIZE_MAX);
 a[0]=s("x");a[1]=i(0);rejected(context,"cmotive_sys_io_format_arguments",a,2);
 a[0]=b(destination,sizeof(destination));a[1]=s("x");a[2]=i(0);rejected(context,"cmotive_sys_io_sprintf_arguments",a,3);

 /* Exactly32 scalar slots work; stars are part of the same argument budget. */
 at=0;
 for(index=0;index<CM_HOST_MAX_FORMAT_ARGS;index++){
  memcpy(format+at,"%d,",3);at+=3;expected[index*2]=(char)('0'+index%10);expected[index*2+1]=',';a[index+2]=i((int64_t)(index%10));
 }
 format[at]=0;expected[CM_HOST_MAX_FORMAT_ARGS*2u]=0;
 a[0]=b(destination,sizeof(destination));a[1]=s(format);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,CM_HOST_MAX_CALL_ARGS)==CM_HOST_MAX_FORMAT_ARGS*2u);
 CHECK(!strcmp((char *)destination,expected));r=call(context,"cmotive_sys_io_validate_values_format",a+1,1);cm_host_value_clear(&r);
 a[CM_HOST_MAX_CALL_ARGS]=i(0);rejected(context,"cmotive_sys_io_sprintf_values",a,CM_HOST_MAX_CALL_ARGS+1u);
 strcat(format,"%d");a[1]=s(format);rejected(context,"cmotive_sys_io_validate_values_format",a+1,1);
 format[0]=0;for(index=0;index<11;index++)strcat(format,"%*.*f");a[1]=s(format);rejected(context,"cmotive_sys_io_validate_values_format",a+1,1);

 {char *long_format=malloc(CM_HOST_MAX_FORMAT_LENGTH+2u);unsigned char *large=malloc(CM_HOST_MAX_BUFFER);long before;
  CHECK(long_format&&large);memset(long_format,'A',CM_HOST_MAX_FORMAT_LENGTH+1u);long_format[CM_HOST_MAX_FORMAT_LENGTH]=0;
  a[0]=b(large,CM_HOST_MAX_BUFFER);a[1]=s(long_format);
  CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,2)==CM_HOST_MAX_FORMAT_LENGTH);
  CHECK(!memcmp(large,long_format,CM_HOST_MAX_FORMAT_LENGTH+1u));
  long_format[CM_HOST_MAX_FORMAT_LENGTH]='A';long_format[CM_HOST_MAX_FORMAT_LENGTH+1u]=0;a[1]=s(long_format);
  rejected(context,"cmotive_sys_io_validate_values_format",a+1,1);rejected(context,"cmotive_sys_io_sprintf_values",a,2);
  a[0]=b(large,CM_HOST_MAX_BUFFER);a[1]=s("%1048575s");a[2]=s("");
  CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==CM_HOST_MAX_BUFFER-1u);
  CHECK(large[0]==' '&&large[CM_HOST_MAX_BUFFER-2u]==' '&&large[CM_HOST_MAX_BUFFER-1u]==0);
  before=ftell(output);a[0]=b(destination,sizeof(destination));a[1]=s("%1048575sx");
  rejected_formatted_output(context,output,a,3,destination,sizeof(destination));CHECK(ftell(output)==before);
  a[1]=s("%600000s%600000s");a[2]=s("");a[3]=s("");rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
  free(long_format);free(large);
 }
#if !defined(_WIN32)
 {locale_t alternate=newlocale(LC_NUMERIC_MASK,"C",(locale_t)0),before;
  CHECK(alternate);before=uselocale(alternate);
  a[0]=b(destination,sizeof(destination));a[1]=s("%.2f");a[2]=d(1.25);
  CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==4&&!strcmp((char *)destination,"1.25"));
  CHECK(uselocale((locale_t)0)==alternate);
  a[1]=s("%1048576s");a[2]=s("");rejected(context,"cmotive_sys_io_sprintf_values",a,3);
  CHECK(uselocale((locale_t)0)==alternate);uselocale(before);freelocale(alternate);
 }
 a[0]=s("buffered %d");a[1]=i(7);console_flush_failure("cmotive_sys_io_format_values",a,2);
 a[0]=s("text");console_flush_failure("cmotive_sys_io_print",a,1);console_flush_failure("cmotive_sys_io_println",a,1);
 console_flush_failure("cmotive_sys_stdio_print_new",a,1);console_flush_failure("cmotive_sys_stdio_println_new",a,1);
 a[0]=i(-7);console_flush_failure("cmotive_sys_io_print_int",a,1);console_flush_failure("cmotive_sys_io_print_uint",a,1);
 a[0]=d(1.25);console_flush_failure("cmotive_sys_io_print_double",a,1);
 a[0]=s("literal %%");console_flush_failure("cmotive_sys_io_printf",a,1);
 a[0]=s("%s");a[1]=s("value");console_flush_failure("cmotive_sys_io_format_string",a,2);
 a[0]=s("%d");a[1]=i(7);console_flush_failure("cmotive_sys_io_format_int",a,2);
 a[0]=s("%u");console_flush_failure("cmotive_sys_io_format_uint",a,2);
 a[0]=s("%.2f");a[1]=d(1.25);console_flush_failure("cmotive_sys_io_format_double",a,2);
 a[0]=s("%.21Lg");a[1]=ld(9007199254740993.0L);console_flush_failure("cmotive_sys_io_format_ldouble",a,2);
 a[0]=ld(9007199254740993.0L);a[1]=i(1);console_flush_failure("cmotive_sys_ldouble_print",a,2);
#endif
 cm_host_destroy(context);fclose(output);
}
static void positional_formatted_values_tests(void){
 FILE *output=tmpfile();cm_host_context *context;cm_host_value a[CM_HOST_MAX_CALL_ARGS],r;
 unsigned char destination[512],actual[32];char format[256],expected[256];size_t index,at,expected_at;
 const char *bad[]={"%0$d","%33$d","%999999999999999999999999$d","%$d",
  "%1$d %d","%d %1$d","%1$*d","%*1$d","%1$.*d","%.*1$d",
  "%1$*0$d","%1$.*33$d","%2$d","%1$d %3$d","%1$*2$.*4$f",
  "%1$%","%1$*2d","%1$.*2d","%1$ls","%1$n",
  "%1$d:%1$s","%1$d:%1$u","%1$*1$f","%1$.*1$s"};
 CHECK(output);context=cm_host_create(NULL,output,NULL);CHECK(context);

 a[0]=b(destination,sizeof(destination));a[1]=s("%2$s:%1$d:%1$d");a[2]=i(7);a[3]=s("label");
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,4)==9);
 CHECK(!strcmp((char *)destination,"label:7:7")&&a[0].size==10);
 CHECK(integer(context,"cmotive_sys_io_format_values",a+1,3)==9);
 rewind(output);CHECK(fread(actual,1,sizeof(actual),output)==9&&!memcmp(actual,"label:7:7",9));
 CHECK(fseek(output,0,SEEK_END)==0);
 r=call(context,"cmotive_sys_io_validate_values_format",a+1,1);cm_host_value_clear(&r);

 a[0]=b(destination,sizeof(destination));a[1]=s("[%3$*1$.*2$f]");a[2]=i(8);a[3]=i(2);a[4]=d(1.25);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,5)==10&&!strcmp((char *)destination,"[    1.25]"));
 a[0]=b(destination,sizeof(destination));a[1]=s("%3$0*1$.*2$f|%3$.*2$f");a[2]=i(-10);a[3]=i(-1);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,5)==19&&!strcmp((char *)destination,"1.250000  |1.250000"));
 a[0]=b(destination,sizeof(destination));a[1]=s("%1$*1$d");a[2]=i(5);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==5&&!strcmp((char *)destination,"    5"));
 a[0]=b(destination,sizeof(destination));a[1]=s("%1$.*1$d");a[2]=i(5);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==5&&!strcmp((char *)destination,"00005"));
 a[0]=b(destination,sizeof(destination));a[1]=s("%1$d:%1$c");a[2]=i(65);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==4&&!strcmp((char *)destination,"65:A"));
 r=call(context,"cmotive_sys_io_validate_values_format",a+1,1);cm_host_value_clear(&r);
 a[0]=b(destination,sizeof(destination));a[1]=s("%1$c:%1$u");a[2]=u(65);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==4&&!strcmp((char *)destination,"A:65"));
 r=call(context,"cmotive_sys_io_validate_values_format",a+1,1);cm_host_value_clear(&r);
 a[0]=b(destination,sizeof(destination));a[1]=s("%2$.0Lf|%1$#x|%2$.0Lf");a[2]=u(UINT64_MAX);a[3]=ld(9007199254740993.0L);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,4)==52);
 CHECK(!strcmp((char *)destination,"9007199254740993|0xffffffffffffffff|9007199254740993"));
 a[0]=b(destination,sizeof(destination));a[1]=s("%1$c:%1$c");a[2]=i(0);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==3&&!memcmp(destination,"\0:\0",4)&&a[0].size==4);
 a[0]=b(destination,sizeof(destination));a[1]=s("%%[%01$d]%%");a[2]=i(7);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==5&&!strcmp((char *)destination,"%[7]%"));

 /* Repeated reads finish before an aliased managed destination changes. */
 strcpy((char *)destination,"saved");a[0]=b(destination,sizeof(destination));a[1]=s("%1$s/%1$s");a[2]=s((char *)destination);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==11&&!strcmp((char *)destination,"saved/saved"));

 /* Every syntax/type/count failure preserves the complete destination and stdout. */
 memset(destination,0x5a,sizeof(destination));
 for(index=0;index<sizeof(bad)/sizeof(bad[0]);index++){
  a[0]=b(destination,sizeof(destination));a[1]=s(bad[index]);a[2]=i(1);a[3]=i(2);
  rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
  rejected(context,"cmotive_sys_io_validate_values_format",a+1,1);
 }
 a[0]=b(destination,sizeof(destination));a[1]=s("%1$d:%1$u");a[2]=i(7);
 rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[1]=s("%1$s:%1$d");a[2]=s("safe");rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[1]=s("%1$*1$f");a[2]=i(7);rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[1]=s("%2$d:%1$d");a[2]=i(7);rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 a[1]=s("%1$d");a[3]=i(8);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[1]=s("%2$*1$s");a[2]=u(8);a[3]=s("safe");rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[2]=i(INT64_MIN);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[1]=s("%2$.*1$s");a[2]=i(CM_HOST_MAX_BUFFER+1u);rejected_formatted_output(context,output,a,4,destination,sizeof(destination));
 a[0]=b(destination,3);a[1]=s("%1$d:%1$d");a[2]=i(7);
 {unsigned char saved[sizeof(destination)];memcpy(saved,destination,sizeof(destination));rejected(context,"cmotive_sys_io_sprintf_values",a,3);CHECK(!memcmp(saved,destination,sizeof(destination)));}

 /* All 32 numbered slots may be visited in reverse order, with no skipped slot. */
 at=expected_at=0;
 for(index=0;index<CM_HOST_MAX_FORMAT_ARGS;index++){
  size_t selected=CM_HOST_MAX_FORMAT_ARGS-index;
  at+=(size_t)snprintf(format+at,sizeof(format)-at,"%%%zu$d,",selected);
  expected_at+=(size_t)snprintf(expected+expected_at,sizeof(expected)-expected_at,"%zu,",selected-1u);
  a[index+2u]=i((int64_t)index);
 }
 a[0]=b(destination,sizeof(destination));a[1]=s(format);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,CM_HOST_MAX_CALL_ARGS)==(int64_t)expected_at&&!strcmp((char *)destination,expected));
 r=call(context,"cmotive_sys_io_validate_values_format",a+1,1);cm_host_value_clear(&r);

 /* Reusing one slot does not expand the existing 32-conversion budget. */
 format[0]=0;for(index=0;index<CM_HOST_MAX_FORMAT_ARGS;index++)strcat(format,"%1$d");
 a[0]=b(destination,sizeof(destination));a[1]=s(format);a[2]=i(7);
 CHECK(integer(context,"cmotive_sys_io_sprintf_values",a,3)==CM_HOST_MAX_FORMAT_ARGS);
 for(index=0;index<CM_HOST_MAX_FORMAT_ARGS;index++)CHECK(destination[index]=='7');
 CHECK(destination[CM_HOST_MAX_FORMAT_ARGS]==0);
 strcat(format,"%1$d");a[1]=s(format);
 rejected_formatted_output(context,output,a,3,destination,sizeof(destination));
 rejected(context,"cmotive_sys_io_validate_values_format",a+1,1);
 cm_host_destroy(context);fclose(output);
}
static void ldouble_tests(cm_host_context *c){
 cm_host_value a[8],r;long double value,unpacked;unsigned char bytes[16],bad[16];size_t j,k;char operation[96];
 const char *invalid[]={""," ","1x","1 ","1.0L","1e5000","1e-5000"};
 const long double cases[]={0.0L,-0.0L,1.0L,9007199254740993.0L,LDBL_MIN,LDBL_MAX,LDBL_TRUE_MIN,INFINITY,-INFINITY,NAN};
 struct unary_case {const char *name;long double(*oracle)(long double);} unary[]={
  {"sin",sinl},{"cos",cosl},{"tan",tanl},{"asin",asinl},{"acos",acosl},{"atan",atanl},
  {"sinh",sinhl},{"cosh",coshl},{"tanh",tanhl},{"atanh",atanhl},{"exp",expl},{"exp2",exp2l},{"expm1",expm1l},
  {"log",logl},{"log10",log10l},{"log2",log2l},{"log1p",log1pl},{"sqrt",sqrtl},{"cbrt",cbrtl},
  {"ceil",ceill},{"floor",floorl},{"trunc",truncl},{"round",roundl},{"nearbyint",nearbyintl},
  {"rint",rintl},{"fabs",fabsl},{"erf",erfl},{"erfc",erfcl},{"tgamma",tgammal},{"lgamma",lgammal},{"logb",logbl}
 };
 struct binary_case {const char *name;long double(*oracle)(long double,long double);} binary[]={
  {"atan2",atan2l},{"pow",powl},{"hypot",hypotl},{"fmod",fmodl},{"remainder",remainderl},
  {"copysign",copysignl},{"fmax",fmaxl},{"fmin",fminl},{"fdim",fdiml},{"nextafter",nextafterl}
 };
 CHECK(cm_host_ldouble_supported());CHECK((sizeof(long double)==12||sizeof(long double)==16)&&LDBL_MANT_DIG==64);
 for(j=0;j<sizeof(cases)/sizeof(cases[0]);j++){
  memset(bytes,0xff,sizeof(bytes));CHECK(cm_host_ldouble_pack(cases[j],bytes));
  for(k=10;k<16;k++)CHECK(bytes[k]==0);
  CHECK(cm_host_ldouble_unpack(bytes,&unpacked));CHECK(extended_equal(unpacked,cases[j]));
 }
 CHECK(!cm_host_ldouble_pack(1.0L,NULL));CHECK(!cm_host_ldouble_unpack(NULL,&unpacked));CHECK(!cm_host_ldouble_unpack(bytes,NULL));
 CHECK(cm_host_ldouble_pack(1.0L,bytes));memcpy(bad,bytes,16);bad[10]=1;CHECK(!cm_host_ldouble_unpack(bad,&unpacked));
 memcpy(bad,bytes,16);bad[7]&=0x7f;CHECK(!cm_host_ldouble_unpack(bad,&unpacked));
 memset(bad,0,16);bad[7]=0x80;CHECK(!cm_host_ldouble_unpack(bad,&unpacked));
 memset(bad,0,16);bad[8]=0xff;bad[9]=0x7f;bad[7]=0x80;bad[0]=1;CHECK(!cm_host_ldouble_unpack(bad,&unpacked));
 a[0]=s("9007199254740993");value=extended(c,"cmotive_sys_ldouble_parse",a,1);CHECK(value==9007199254740993.0L&&value!=(long double)(double)value);
 a[0]=s("1.0000000000000000001");value=extended(c,"cmotive_sys_ldouble_parse",a,1);CHECK(value==1.0000000000000000001L&&value>1.0L&&(double)value==1.0);
 a[0]=s("0x1p-16445");CHECK(extended(c,"cmotive_sys_ldouble_parse",a,1)==LDBL_TRUE_MIN);
 for(j=0;j<sizeof(invalid)/sizeof(invalid[0]);j++){a[0]=s(invalid[j]);rejected(c,"cmotive_sys_ldouble_parse",a,1);}
 a[0]=ld(9007199254740992.0L);a[1]=ld(1.0L);CHECK(extended(c,"cmotive_sys_ldouble_add",a,2)==9007199254740993.0L);
 a[0]=ld(9007199254740993.0L);a[1]=ld(9007199254740992.0L);CHECK(extended(c,"cmotive_sys_ldouble_sub",a,2)==1.0L);
 a[0]=ld(9007199254740993.0L);a[1]=ld(2.0L);CHECK(extended(c,"cmotive_sys_ldouble_mul",a,2)==18014398509481986.0L);CHECK(extended(c,"cmotive_sys_ldouble_div",a,2)==4503599627370496.5L);
 CHECK(extended(c,"cmotive_sys_ldouble_neg",a,1)==-9007199254740993.0L);a[1]=ld(-0.0L);rejected(c,"cmotive_sys_ldouble_div",a,2);
 a[0]=ld(NAN);a[1]=ld(1.0L);CHECK(integer(c,"cmotive_sys_ldouble_compare",a,2)==2);CHECK(integer(c,"cmotive_sys_ldouble_to_bool",a,1)==1);
 a[0]=ld(-0.0L);a[1]=ld(0.0L);CHECK(integer(c,"cmotive_sys_ldouble_compare",a,2)==0);CHECK(integer(c,"cmotive_sys_ldouble_to_bool",a,1)==0);CHECK(integer(c,"cmotive_sys_ldouble_signbit",a,1)==1);
 a[0]=ld(-1.0L);a[1]=ld(1.0L);CHECK(integer(c,"cmotive_sys_ldouble_compare",a,2)==-1);a[0]=ld(2.0L);CHECK(integer(c,"cmotive_sys_ldouble_compare",a,2)==1);
 a[0]=i(INT64_MAX);CHECK(extended(c,"cmotive_sys_ldouble_from_i64",a,1)==9223372036854775807.0L);a[0]=i(INT64_MIN);CHECK(extended(c,"cmotive_sys_ldouble_from_i64",a,1)==-9223372036854775808.0L);
 a[0]=i(-1);CHECK(extended(c,"cmotive_sys_ldouble_from_u64",a,1)==18446744073709551615.0L);
 a[0]=ld(9223372036854775807.0L);CHECK(integer(c,"cmotive_sys_ldouble_to_i64",a,1)==INT64_MAX);a[0]=ld(-9223372036854775808.0L);CHECK(integer(c,"cmotive_sys_ldouble_to_i64",a,1)==INT64_MIN);
 a[0]=ld(18446744073709551615.0L);CHECK(integer(c,"cmotive_sys_ldouble_to_u64",a,1)==-1);
 a[0]=ld(0x1p63L);rejected(c,"cmotive_sys_ldouble_to_i64",a,1);a[0]=ld(0x1p64L);rejected(c,"cmotive_sys_ldouble_to_u64",a,1);
 a[0]=ld(-1.0L);rejected(c,"cmotive_sys_ldouble_to_u64",a,1);a[0]=ld(-0.75L);CHECK(integer(c,"cmotive_sys_ldouble_to_u64",a,1)==0);a[0]=ld(-123.875L);CHECK(integer(c,"cmotive_sys_ldouble_to_i64",a,1)==-123);
 a[0]=ld(NAN);rejected(c,"cmotive_sys_ldouble_to_i64",a,1);rejected(c,"cmotive_sys_ldouble_to_u64",a,1);a[0]=ld(INFINITY);rejected(c,"cmotive_sys_ldouble_to_i64",a,1);
 a[0]=d(0.1);CHECK(extended(c,"cmotive_sys_ldouble_from_double",a,1)==(long double)0.1);
 a[0]=ld(1.0L+0x1p-24L+0x1p-63L);r=call(c,"cmotive_sys_ldouble_to_float",a,1);CHECK(r.number==(double)nextafterf(1.0f,2.0f));CHECK((float)(double)a[0].extended==1.0f);cm_host_value_clear(&r);
 a[0]=ld(LDBL_MAX);r=call(c,"cmotive_sys_ldouble_to_double",a,1);CHECK(isinf(r.number)&&r.number>0);cm_host_value_clear(&r);
 for(j=0;j<sizeof(unary)/sizeof(unary[0]);j++)for(k=0;k<3;k++){
  long double input=k==0?0.5L:k==1?1.25L:-0.5L;snprintf(operation,sizeof(operation),"cmotive_sys_ldouble_%s",unary[j].name);a[0]=ld(input);
  value=extended(c,operation,a,1);CHECK(extended_equal(value,unary[j].oracle(input)));
 }
 for(j=0;j<sizeof(binary)/sizeof(binary[0]);j++){
  snprintf(operation,sizeof(operation),"cmotive_sys_ldouble_%s",binary[j].name);a[0]=ld(0.5L);a[1]=ld(1.25L);
  value=extended(c,operation,a,2);CHECK(extended_equal(value,binary[j].oracle(0.5L,1.25L)));
 }
 CHECK(extended(c,"cmotive_sys_ldouble_pi",NULL,0)==acosl(-1.0L));CHECK(extended(c,"cmotive_sys_ldouble_e",NULL,0)==expl(1.0L));
 CHECK(extended(c,"cmotive_sys_ldouble_epsilon",NULL,0)==LDBL_EPSILON);CHECK(extended(c,"cmotive_sys_ldouble_min",NULL,0)==LDBL_MIN);CHECK(extended(c,"cmotive_sys_ldouble_max",NULL,0)==LDBL_MAX);
 a[0]=ld(1.25L);a[1]=i(12);CHECK(extended(c,"cmotive_sys_ldouble_ldexp",a,2)==ldexpl(1.25L,12));
 a[0]=ld(1.25L);a[1]=ld(2.5L);a[2]=ld(0.125L);CHECK(extended(c,"cmotive_sys_ldouble_fma",a,3)==fmal(1.25L,2.5L,0.125L));
 a[0]=ld(NAN);CHECK(integer(c,"cmotive_sys_ldouble_isnan",a,1)==1);CHECK(integer(c,"cmotive_sys_ldouble_isfinite",a,1)==0);CHECK(integer(c,"cmotive_sys_ldouble_fpclassify",a,1)==0);
 a[0]=ld(INFINITY);CHECK(integer(c,"cmotive_sys_ldouble_isinf",a,1)==1);CHECK(integer(c,"cmotive_sys_ldouble_fpclassify",a,1)==1);
 a[0]=ld(LDBL_TRUE_MIN);CHECK(integer(c,"cmotive_sys_ldouble_fpclassify",a,1)==3);
 {FILE *output=tmpfile();cm_host_context *printer;char expected[128],actual[128]={0};int size;
  CHECK(output);printer=cm_host_create(NULL,output,NULL);CHECK(printer);a[0]=ld(9007199254740993.0L);a[1]=i(1);
  size=snprintf(expected,sizeof(expected),"%.*Lg\n",LDBL_DECIMAL_DIG,a[0].extended);CHECK(integer(printer,"cmotive_sys_ldouble_print",a,2)==size);rewind(output);CHECK(fread(actual,1,sizeof(actual)-1,output)==(size_t)size);CHECK(!strcmp(actual,expected));
  a[1]=i(2);rejected(printer,"cmotive_sys_ldouble_print",a,2);cm_host_destroy(printer);fclose(output);
 }
}
static void network_tests(cm_host_context *c){
 cm_host_value a[8];int64_t server,client,accepted,port;unsigned char text[]={1,0,255,42},buffer[8]={0};
 server=integer(c,"cmotive_sys_net_socket_tcp_ipv4",NULL,0);CHECK(server>0);client=integer(c,"cmotive_sys_net_socket_tcp_ipv4",NULL,0);CHECK(client>0);
 a[0]=i(server);a[1]=s("127.0.0.1");a[2]=i(0);CHECK(integer(c,"cmotive_sys_net_bind_ipv4",a,3)==0);port=integer(c,"cmotive_sys_net_local_port",a,1);CHECK(port>0&&port<=65535);
 a[1]=i(4);CHECK(integer(c,"cmotive_sys_net_listen",a,2)==0);a[0]=i(client);a[1]=s("127.0.0.1");a[2]=i(port);CHECK(integer(c,"cmotive_sys_net_connect_ipv4",a,3)==0);a[0]=i(server);accepted=integer(c,"cmotive_sys_net_accept",a,1);CHECK(accepted>0);
 a[0]=i(client);a[1]=b(text,sizeof(text));a[2]=i(sizeof(text));CHECK(integer(c,"cmotive_sys_net_send",a,3)==4);
 a[0]=i(accepted);a[1]=b(buffer,sizeof(buffer));a[2]=i(4);CHECK(integer(c,"cmotive_sys_net_recv",a,3)==4&&!memcmp(text,buffer,4));
 a[1]=i(1);CHECK(integer(c,"cmotive_sys_net_set_nonblocking",a,2)==0);a[1]=b(buffer,sizeof(buffer));a[2]=i(4);CHECK(integer(c,"cmotive_sys_net_recv",a,3)==-1);
 a[1]=i(1000);CHECK(integer(c,"cmotive_sys_net_set_timeout_ms",a,2)==0);CHECK(integer(c,"cmotive_sys_net_socket_close",a,1)==0);rejected(c,"cmotive_sys_net_socket_close",a,1);
 a[0]=i(client);CHECK(integer(c,"cmotive_sys_net_socket_close",a,1)==0);a[0]=i(server);CHECK(integer(c,"cmotive_sys_net_socket_close",a,1)==0);
 server=integer(c,"cmotive_sys_net_socket_udp_ipv4",NULL,0);CHECK(server>0);a[0]=i(server);a[1]=s("127.0.0.1");a[2]=i(0);CHECK(integer(c,"cmotive_sys_net_bind_ipv4",a,3)==0);port=integer(c,"cmotive_sys_net_local_port",a,1);a[1]=s("127.0.0.1");a[2]=i(port);CHECK(integer(c,"cmotive_sys_net_connect_ipv4",a,3)==0);a[1]=b(text,sizeof(text));a[2]=i(4);CHECK(integer(c,"cmotive_sys_net_send",a,3)==4);a[1]=b(buffer,sizeof(buffer));CHECK(integer(c,"cmotive_sys_net_recv",a,3)==4&&!memcmp(text,buffer,4));CHECK(integer(c,"cmotive_sys_net_socket_close",a,1)==0);
}
static void lock_tests(cm_host_context *c){
 cm_host_value a[8],r;int64_t lock,cond;const char *types[]={"mutex","recursive_mutex","spin","rwlock","cond","semaphore"};size_t z;char name[96];
 for(z=0;z<6;z++){
  snprintf(name,sizeof(name),"cmotive_sys_locks_%s_create",types[z]);a[0]=i(1);lock=integer(c,name,a,z==5?1:0);CHECK(lock>0);a[0]=h(lock);
  if(z==0||z==1||z==2){const char *type=z==2?"spin":"mutex";snprintf(name,sizeof(name),"cmotive_sys_locks_%s_lock",type);CHECK(integer(c,name,a,1)==0);snprintf(name,sizeof(name),"cmotive_sys_locks_%s_trylock",type);CHECK(integer(c,name,a,1)==(z==1?0:EBUSY));snprintf(name,sizeof(name),"cmotive_sys_locks_%s_unlock",type);CHECK(integer(c,name,a,1)==0);if(z==1)CHECK(integer(c,name,a,1)==0);snprintf(name,sizeof(name),"cmotive_sys_locks_%s_destroy",type);}
  else if(z==3){CHECK(integer(c,"cmotive_sys_locks_rwlock_rdlock",a,1)==0);CHECK(integer(c,"cmotive_sys_locks_rwlock_unlock",a,1)==0);CHECK(integer(c,"cmotive_sys_locks_rwlock_wrlock",a,1)==0);CHECK(integer(c,"cmotive_sys_locks_rwlock_unlock",a,1)==0);snprintf(name,sizeof(name),"cmotive_sys_locks_rwlock_destroy");}
  else if(z==4){CHECK(integer(c,"cmotive_sys_locks_cond_signal",a,1)==0);CHECK(integer(c,"cmotive_sys_locks_cond_broadcast",a,1)==0);snprintf(name,sizeof(name),"cmotive_sys_locks_cond_destroy");}
  else {CHECK(integer(c,"cmotive_sys_locks_semaphore_wait",a,1)==0);CHECK(integer(c,"cmotive_sys_locks_semaphore_trywait",a,1)==EAGAIN);CHECK(integer(c,"cmotive_sys_locks_semaphore_post",a,1)==0);CHECK(integer(c,"cmotive_sys_locks_semaphore_trywait",a,1)==0);snprintf(name,sizeof(name),"cmotive_sys_locks_semaphore_destroy");}
  r=call(c,name,a,1);cm_host_value_clear(&r);rejected(c,name,a,1);
 }
 lock=integer(c,"cmotive_sys_locks_mutex_create",NULL,0);cond=integer(c,"cmotive_sys_locks_cond_create",NULL,0);a[0]=h(lock);rejected(c,"cmotive_sys_locks_cond_signal",a,1);r=call(c,"cmotive_sys_locks_mutex_destroy",a,1);cm_host_value_clear(&r);a[0]=h(cond);r=call(c,"cmotive_sys_locks_cond_destroy",a,1);cm_host_value_clear(&r);
}
static void validation_tests(cm_host_context *c){
 const cm_host_descriptor *ds;size_t count,z,j;cm_host_value a[CM_HOST_MAX_CALL_ARGS+1u],r;unsigned char bad[]={1,2,3};
 ds=cm_host_descriptors(&count);CHECK(count>150);
 for(z=0;z<count;z++){CHECK(cm_host_find(ds[z].name)==&ds[z]);for(j=z+1;j<count;j++)CHECK(strcmp(ds[z].name,ds[j].name)!=0);memset(a,0,sizeof(a));rejected(c,ds[z].name,a,9);if(strlen(ds[z].arguments))rejected(c,ds[z].name,a,strlen(ds[z].arguments));}
 a[0]=s("ok");a[0].capacity=CM_HOST_MAX_BUFFER+1;rejected(c,"cmotive_sys_io_print",a,1);a[0]=b(bad,3);a[0].kind=CM_HOST_STRING;a[0].size=2;rejected(c,"cmotive_sys_io_print",a,1);
 rejected(c,"cmotive_sys_nonexistent",NULL,0);rejected(c,NULL,NULL,0);
 a[0]=i(0);r=call(c,"cmotive_sys_thread_sleep_ns",a,1);cm_host_value_clear(&r);r=call(c,"cmotive_sys_thread_sleep_us",a,1);cm_host_value_clear(&r);r=call(c,"cmotive_sys_thread_sleep_ms",a,1);cm_host_value_clear(&r);CHECK(integer(c,"cmotive_sys_thread_yield",NULL,0)==0);CHECK(integer(c,"cmotive_sys_thread_current",NULL,0)>0);a[0]=i(-1);rejected(c,"cmotive_sys_thread_sleep_ns",a,1);
}
int main(void){char dir[]="/tmp/cmotive-host-XXXXXX";cm_host_context *c;CHECK(mkdtemp(dir));c=cm_host_create(NULL,NULL,NULL);CHECK(c);io_tests();stream_format_tests();formatted_values_tests();positional_formatted_values_tests();file_tests(c,dir);string_tests(c);memory_clock_tests(c);math_tests(c);ldouble_tests(c);network_tests(c);lock_tests(c);validation_tests(c);cm_host_destroy(c);CHECK(rmdir(dir)==0);printf("managed host services: %u checks passed\n",checks);return 0;}
