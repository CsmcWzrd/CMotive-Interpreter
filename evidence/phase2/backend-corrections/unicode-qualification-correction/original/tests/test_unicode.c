/* UNEXECUTED ICU candidate contracts. Boost Software License 1.0.
 * Includes the adapter once for private stage/allocation checks. Do not also
 * compile host_unicode.c into this native test. Provider calls are real except
 * the named, fresh-process u_init failure control. No global ICU cleanup. */
#define _POSIX_C_SOURCE 200809L
#include "host_extensions.h"
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(CMOTIVE_HAVE_UNICODE) && CMOTIVE_HAVE_UNICODE
#include <unicode/uclean.h>
#include <unicode/uloc.h>
static void (U_EXPORT2 *const cmu_test_real_init)(UErrorCode *)=u_init;
static atomic_uint cmu_test_init_calls=ATOMIC_VAR_INIT(0);
static int cmu_test_reject_init;
static void U_EXPORT2 cmu_test_u_init(UErrorCode *status) {
    atomic_fetch_add_explicit(&cmu_test_init_calls,1,memory_order_relaxed);
    if(cmu_test_reject_init){*status=U_FILE_ACCESS_ERROR;return;}
    cmu_test_real_init(status);
}
#undef u_init
#define u_init cmu_test_u_init
static _Thread_local int cmu_test_fail_after=-1;
static _Thread_local size_t cmu_test_live;
static void *cmu_test_malloc(size_t bytes) {
    void *pointer;
    if(cmu_test_fail_after==0)return NULL;
    if(cmu_test_fail_after>0)--cmu_test_fail_after;
    pointer=malloc(bytes);if(pointer)++cmu_test_live;return pointer;
}
static void cmu_test_free(void *pointer) {
    if(pointer)--cmu_test_live;
    free(pointer);
}
#define malloc cmu_test_malloc
#define free cmu_test_free
#endif
#include "../src/host_unicode.c"
#if defined(CMOTIVE_HAVE_UNICODE) && CMOTIVE_HAVE_UNICODE
#undef malloc
#undef free
#undef u_init
#endif

static unsigned checks;
static char error[512];
#define CHECK(x) do {++checks;if(!(x)){fprintf(stderr,"Unicode check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,error);exit(1);}}while(0)
static cm_host_value integer(int64_t n){cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=n;return v;}
static cm_host_value buffer(void *p,size_t n){cm_host_value v={0};v.kind=CM_HOST_BYTES;v.data=p;v.size=v.capacity=n;return v;}
static cm_host_value string(const char *text){cm_host_value v={0};v.kind=CM_HOST_STRING;v.data=(unsigned char *)text;
    v.size=text?strlen(text):0;v.capacity=text?v.size+1:0;return v;}
static cm_host_context *new_context(void){cm_host_context *c=cm_host_create(NULL,NULL,NULL);CHECK(c);return c;}
static int invoke(cm_host_context *c,const char *name,cm_host_value *a,size_t n,cm_host_value *result){
    char full[128];snprintf(full,sizeof(full),"cmotive_sys_unicode_%s",name);error[0]=0;
    return cm_host_call(c,full,a,n,result,error,sizeof(error));
}
static cm_host_value call(cm_host_context *c,const char *name,cm_host_value *a,size_t n){
    cm_host_value result={0};CHECK(invoke(c,name,a,n,&result));return result;
}
static int64_t number(cm_host_context *c,const char *name,cm_host_value *a,size_t n){
    cm_host_value result=call(c,name,a,n);int64_t value=result.integer;
    CHECK(result.kind==CM_HOST_INTEGER);cm_host_value_clear(&result);return value;
}
static void expect_string(cm_host_context *c,const char *name,const char *text){
    cm_host_value result=call(c,name,NULL,0);CHECK(result.kind==CM_HOST_STRING&&result.data);
    CHECK(result.size==strlen(text)&&!strcmp((char *)result.data,text));cm_host_value_clear(&result);
}
static void rejected(cm_host_context *c,const char *name,cm_host_value *a,size_t n,const char *reason){
    cm_host_value result={0};CHECK(!invoke(c,name,a,n,&result));CHECK(error[0]&&strstr(error,reason));
    CHECK(!result.data);cm_host_value_clear(&result);
}
static void descriptor_contract(void){
    const char *names[]={"available","version","unicode_version","data_version","initialization_error","error_text","validate",
                         "normalize_size","normalize","fold_size","fold","lower_size","lower","upper_size","upper"};
    const char *args[]={"","","","","","i","bi","bii","biiBi","bii","biiBi","bis","bisBi","bis","bisBi"};
    const char kinds[]={'i','s','s','s','s','s','i','i','i','i','i','i','i','i','i'};
    size_t i,n,found=0;const cm_host_descriptor *all=cm_host_descriptors(&n);
    for(i=0;i<n;++i)if(!strncmp(all[i].name,"cmotive_sys_unicode_",20))++found;
    CHECK(found==15);
    for(i=0;i<15;++i){char name[128];const cm_host_descriptor *d;
        snprintf(name,sizeof(name),"cmotive_sys_unicode_%s",names[i]);d=cm_host_find(name);CHECK(d);
        CHECK(!strcmp(d->arguments,args[i])&&d->result==kinds[i]);}
}

#if defined(CMOTIVE_HAVE_UNICODE) && CMOTIVE_HAVE_UNICODE
static int64_t transform(cm_host_context *c,const char *name,const void *input,size_t bytes,int option,
                           const char *locale,void *output,size_t output_size,int64_t capacity,size_t *committed){
    cm_host_value a[5]={buffer((void *)input,bytes),integer(bytes),integer(option),buffer(output,output_size),integer(capacity)};
    if(!strcmp(name,"lower")||!strcmp(name,"upper"))a[2]=string(locale);
    {int64_t result=number(c,name,a,5);if(committed)*committed=a[3].size;CHECK(cmu_test_live==0);return result;}
}
static void exact(cm_host_context *c,const char *name,const void *input,size_t count,int option,const char *locale,
                    const void *expected,size_t expected_count){
    unsigned char output[256];cm_host_value a[3]={buffer((void *)input,count),integer(count),integer(option)};
    char size_name[40];size_t committed,i;int64_t result;CHECK(expected_count<=sizeof(output));
    if(!strcmp(name,"lower")||!strcmp(name,"upper"))a[2]=string(locale);
    snprintf(size_name,sizeof(size_name),"%s_size",name);CHECK(number(c,size_name,a,3)==(int64_t)expected_count);
    memset(output,0xa5,sizeof(output));result=transform(c,name,input,count,option,locale,output,sizeof(output),expected_count,&committed);
    CHECK(result==(int64_t)expected_count&&committed==expected_count);
    CHECK(!expected_count||!memcmp(output,expected,expected_count));
    for(i=expected_count;i<sizeof(output);++i)CHECK(output[i]==0xa5);
}
static void initialization_profile(void){
    cm_host_context *c=new_context();UErrorCode status=U_ZERO_ERROR;UVersionInfo data={0};char actual[U_MAX_VERSION_STRING_LENGTH];
    cm_host_value label_arg=integer(CMU_UTF8),label;
    CHECK(cm_unicode_initialize(error,sizeof(error)));CHECK(number(c,"available",NULL,0)==1);
    expect_string(c,"version","79.1");expect_string(c,"unicode_version","18.0");expect_string(c,"initialization_error","");
    u_getDataVersion(data,&status);CHECK(status==U_ZERO_ERROR);u_versionToString(data,actual);
    expect_string(c,"data_version",actual);printf("Unicode actual data version: %s\n",actual);
    CHECK(atomic_load_explicit(&cmu_test_init_calls,memory_order_relaxed)==1);
    label=call(c,"error_text",&label_arg,1);CHECK(!strcmp((char *)label.data,cmu_label(CMU_UTF8)));cm_host_value_clear(&label);
    cm_host_destroy(c); /* never triggers global cleanup */
    c=new_context();CHECK(number(c,"available",NULL,0)==1);CHECK(atomic_load(&cmu_test_init_calls)==1);cm_host_destroy(c);
}
static void utf8_validation(void){
    cm_host_context *c=new_context();cm_host_value a[2];size_t i;
    static const unsigned char good[]={0,0xc3,0xa9,0xf0,0x9f,0x98,0x80,0};
    static const unsigned char bad[][5]={{0xc0,0xaf},{0xed,0xa0,0x80},{0xf4,0x90,0x80,0x80},
                                        {0xf0,0x9f},{0x61,0,0x80},{0xe2,0x28,0xa1}};
    const size_t sizes[]={2,3,4,2,3,3};
    a[0]=buffer(NULL,0);a[1]=integer(0);CHECK(number(c,"validate",a,2)==0);
    a[0]=buffer((void *)good,sizeof(good));a[1]=integer(sizeof(good));CHECK(number(c,"validate",a,2)==0);
    for(i=0;i<6;++i){a[0]=buffer((void *)bad[i],sizes[i]);a[1]=integer(sizes[i]);CHECK(number(c,"validate",a,2)==CMU_UTF8);CHECK(cmu_test_live==0);}
    a[0]=buffer((void *)good,sizeof(good));a[1]=integer(-1);CHECK(number(c,"validate",a,2)==CMU_ARGUMENT);
    a[1]=integer(sizeof(good)+1);CHECK(number(c,"validate",a,2)==CMU_ARGUMENT);
    cm_host_destroy(c);
}
static void normalization_vectors(void){
    cm_host_context *c=new_context();int form;
    for(form=0;form<4;++form)exact(c,"normalize",NULL,0,form,NULL,"",0);
    exact(c,"normalize","e\xcc\x81",3,0,NULL,"\xc3\xa9",2);
    exact(c,"normalize","\xc3\xa9",2,1,NULL,"e\xcc\x81",3);
    exact(c,"normalize","\xe2\x91\xa0\xef\xac\x83",6,2,NULL,"1ffi",4);
    exact(c,"normalize","\xc3\x85\xe2\x91\xa0",5,3,NULL,"A\xcc\x8a" "1",4);
    exact(c,"normalize","a\xcc\x95\xcc\x80",5,1,NULL,"a\xcc\x80\xcc\x95",5);
    exact(c,"normalize","\xe1\x84\x80\xe1\x85\xa1",6,0,NULL,"\xea\xb0\x80",3);
    exact(c,"normalize","\xf0\x9d\x94\x84",4,2,NULL,"A",1);
    {const unsigned char input[]={0xc3,0xa9,0,0xc3,0x85},output[]={0x65,0xcc,0x81,0,0x41,0xcc,0x8a};
     exact(c,"normalize",input,sizeof(input),1,NULL,output,sizeof(output));}
    cm_host_destroy(c);
}
static void folding_vectors(void){
    cm_host_context *c=new_context();const char *input="I\xc4\xb0\xc4\xb1i";
    exact(c,"fold",NULL,0,0,NULL,"",0);exact(c,"fold",NULL,0,1,NULL,"",0);
    exact(c,"fold","Stra\xc3\x9f" "e",7,0,NULL,"strasse",7);
    exact(c,"fold",input,6,0,NULL,"ii\xcc\x87\xc4\xb1i",7);
    exact(c,"fold",input,6,1,NULL,"\xc4\xb1i\xc4\xb1i",6);
    exact(c,"fold","\xce\xa3\xcf\x83\xcf\x82",6,0,NULL,"\xcf\x83\xcf\x83\xcf\x83",6);
    exact(c,"fold","A\xc2\xad",3,0,NULL,"a\xc2\xad",3); /* not NFKC_Casefold */
    cm_host_destroy(c);
}
static void locale_vectors(void){
    cm_host_context *c=new_context();size_t i;char base[CMU_LOCALE_LIMIT+1u],tag[257];
    const char *turkish[]={"tr","TR","tr-Latn-TR","tr-u-ca-gregory","tr-x-demo","tr-u-ca-gregory-ca-buddhist"};
    const char *generic[]={"","und","und-Latn-US","x-elmer","bogus","root","i-default","i-navajo-latn-us"};
    const char *invalid[]={"123","en_us","de-de_euro","en-latn-x","en-","-en","en--US"," tr", "en\tUS",
                           "de-1901-1901","en-a-foo-a-bar","tr@calendar=gregorian","tr, en;q=0.8","\xc3\xa9"};
    for(i=0;i<sizeof(turkish)/sizeof(turkish[0]);++i){
        exact(c,"lower","I",1,0,turkish[i],"\xc4\xb1",2);exact(c,"upper","i",1,0,turkish[i],"\xc4\xb0",2);
    }
    for(i=0;i<sizeof(generic)/sizeof(generic[0]);++i)exact(c,"lower","I",1,0,generic[i],"i",1);
    CHECK(!cmu_locale_from_tag("tr-Latn-TR",sizeof("tr-Latn-TR")-1,base)&&!strcmp(base,"tr_Latn_TR"));
    for(i=0;i<sizeof(invalid)/sizeof(invalid[0]);++i){unsigned char out[8];size_t committed;
        memset(out,0xa5,sizeof(out));CHECK(transform(c,"lower","I",1,0,invalid[i],out,sizeof(out),sizeof(out),&committed)==CMU_LOCALE);
        CHECK(committed==sizeof(out)&&out[0]==0xa5);}
    CHECK(cmu_locale_from_tag("en\0US",5,base)==CMU_LOCALE);
    memcpy(tag,"x-abcdefgh",10);for(i=0;i<27;++i)memcpy(tag+10+9*i,"-abcdefgh",9);
    memcpy(tag+253,"-a",2);tag[255]=0;CHECK(strlen(tag)==255);
    exact(c,"lower","I",1,0,tag,"i",1);tag[255]='b';tag[256]=0;
    {unsigned char out[4]={1,2,3,4};CHECK(transform(c,"lower","I",1,0,tag,out,4,4,NULL)==CMU_LOCALE);CHECK(out[0]==1&&out[3]==4);}
    exact(c,"lower",NULL,0,0,"",NULL,0);exact(c,"upper",NULL,0,0,"tr",NULL,0);
    exact(c,"lower","\xce\x9f\xce\xa3",4,0,"","\xce\xbf\xcf\x82",4);
    exact(c,"lower","I\xcc\x81",3,0,"lt","i\xcc\x87\xcc\x81",5);
    exact(c,"upper","i\xcc\x87",3,0,"lt","I",1);
    cm_host_destroy(c);
}
static void phase_status_contract(void){
    UErrorCode status=U_ZERO_ERROR;int32_t needed=-1,parsed=-1,written;char output[32];
    u_strFromUTF8(NULL,0,&needed,"",0,&status);
    CHECK(needed==0&&status==U_STRING_NOT_TERMINATED_WARNING);
    CHECK(cmu_preflight(needed,status,8,1)==0);
    CHECK(cmu_preflight(0,U_ZERO_ERROR,8,1)==0);
    CHECK(cmu_preflight(1,U_BUFFER_OVERFLOW_ERROR,8,1)==0);
    CHECK(cmu_preflight(1,U_ZERO_ERROR,8,1)==CMU_CONTRACT);
    CHECK(cmu_preflight(1,U_STRING_NOT_TERMINATED_WARNING,8,1)==CMU_CONTRACT);
    CHECK(cmu_preflight(0,U_USING_DEFAULT_WARNING,8,1)==CMU_PROVIDER);
    CHECK(cmu_preflight(-1,U_ZERO_ERROR,8,1)==CMU_CONTRACT);
    CHECK(cmu_preflight(9,U_BUFFER_OVERFLOW_ERROR,8,1)==CMU_LIMIT);
    CHECK(cmu_preflight(-1,U_INVALID_CHAR_FOUND,8,1)==CMU_UTF8);
    CHECK(cmu_preflight(-1,U_INVALID_CHAR_FOUND,8,0)==CMU_CONTRACT);
    CHECK(cmu_preflight(-1,U_MEMORY_ALLOCATION_ERROR,8,0)==CMU_MEMORY);
    for(int capacity=4;capacity<=6;++capacity){
        memset(output,0xa5,sizeof(output));status=U_ZERO_ERROR;parsed=-1;
        written=uloc_forLanguageTag("en-US",output,capacity,&parsed,&status);
        CHECK(written==5&&parsed==5);
        CHECK(cmu_locale_stage(output,written,capacity,status)==(capacity<6?CMU_LIMIT:0));
    }
    for(int capacity=1;capacity<=3;++capacity){
        memset(output,0xa5,sizeof(output));status=U_ZERO_ERROR;
        written=uloc_getBaseName("tr@calendar=gregorian",output,capacity,&status);
        CHECK(written==2);CHECK(cmu_locale_stage(output,written,capacity,status)==(capacity<3?CMU_LIMIT:0));
    }
    CHECK(cmu_locale_stage("en",2,3,U_USING_DEFAULT_WARNING)==CMU_PROVIDER);
    CHECK(cmu_locale_stage("en",2,3,U_MEMORY_ALLOCATION_ERROR)==CMU_MEMORY);
    CHECK(cmu_locale_stage("en",2,2,U_ZERO_ERROR)==CMU_CONTRACT);
}
static void capacity_and_aliasing(void){
    cm_host_context *c=new_context();unsigned char output[12],alias[12]={'e',0xcc,0x81,0xa5};size_t committed;
    memset(output,0xa5,sizeof(output));
    CHECK(transform(c,"normalize","e\xcc\x81",3,0,NULL,output,sizeof(output),1,&committed)==CMU_CAPACITY);
    CHECK(committed==sizeof(output));for(size_t i=0;i<sizeof(output);++i)CHECK(output[i]==0xa5);
    CHECK(transform(c,"normalize",alias,3,0,NULL,alias,sizeof(alias),sizeof(alias),&committed)==2);
    CHECK(committed==2&&alias[0]==0xc3&&alias[1]==0xa9&&alias[2]==0x81&&alias[3]==0xa5);
    {unsigned char overlap[12]={0x78,'e',0xcc,0x81,0xa5};
     CHECK(transform(c,"normalize",overlap+1,3,0,NULL,overlap,sizeof(overlap),12,&committed)==2);
     CHECK(overlap[0]==0xc3&&overlap[1]==0xa9&&overlap[2]==0xcc&&overlap[4]==0xa5);}
    CHECK(transform(c,"normalize",NULL,0,0,NULL,NULL,0,0,&committed)==0&&committed==0);
    CHECK(transform(c,"normalize","x",1,0,NULL,NULL,0,0,&committed)==CMU_CAPACITY&&committed==0);
    CHECK(transform(c,"normalize","x",1,4,NULL,output,sizeof(output),12,NULL)==CMU_ARGUMENT);
    CHECK(transform(c,"fold","x",1,2,NULL,output,sizeof(output),12,NULL)==CMU_ARGUMENT);
    CHECK(transform(c,"lower","x",1,0,NULL,output,sizeof(output),12,NULL)==CMU_LOCALE);
    CHECK(transform(c,"upper","x",1,0,"",output,sizeof(output),13,NULL)==CMU_ARGUMENT);
    cm_host_destroy(c);
}
static void allocation_failures(void){
    cm_host_context *c=new_context();unsigned char output[8];int fail;
    for(fail=0;fail<4;++fail){memset(output,0xa5,sizeof(output));cmu_test_fail_after=fail;
        CHECK(transform(c,"normalize","e\xcc\x81",3,0,NULL,output,sizeof(output),8,NULL)==CMU_MEMORY);
        cmu_test_fail_after=-1;CHECK(cmu_test_live==0);for(size_t i=0;i<sizeof(output);++i)CHECK(output[i]==0xa5);}
    exact(c,"normalize","e\xcc\x81",3,0,NULL,"\xc3\xa9",2);cm_host_destroy(c);
}
static void output_limits(void){
    cm_host_context *c=new_context();unsigned char *input=malloc(CMU_INPUT_LIMIT);unsigned char output[4]={1,2,3,4};size_t i;
    cm_host_value a[3];CHECK(input);
    /* 350000 decomposed e-acute values fit the UTF-16 ceiling but exceed the
     * UTF-8 output ceiling. U+FDFA x60000 exceeds the intermediate ceiling. */
    for(i=0;i<350000;++i){input[2*i]=0xc3;input[2*i+1]=0xa9;}
    a[0]=buffer(input,700000);a[1]=integer(700000);a[2]=integer(1);
    CHECK(number(c,"normalize_size",a,3)==CMU_LIMIT);
    CHECK(transform(c,"normalize",input,700000,1,NULL,output,4,4,NULL)==CMU_LIMIT&&output[0]==1);
    for(i=0;i<60000;++i){input[3*i]=0xef;input[3*i+1]=0xb7;input[3*i+2]=0xba;}
    a[0]=buffer(input,180000);a[1]=integer(180000);a[2]=integer(3);CHECK(number(c,"normalize_size",a,3)==CMU_LIMIT);
    memset(input,'A',CMU_INPUT_LIMIT);a[0]=buffer(input,CMU_INPUT_LIMIT);a[1]=integer(CMU_INPUT_LIMIT);a[2]=integer(0);
    CHECK(number(c,"fold_size",a,3)==CMU_INPUT_LIMIT);CHECK(cmu_test_live==0);
    free(input);cm_host_destroy(c);
}
static void typed_gateway(void){
    cm_host_context *c=new_context();cm_host_value a[5];unsigned char output[4]={1,2,3,4};
    a[0]=integer(0);a[1]=integer(0);rejected(c,"validate",a,2,"incorrect type");
    a[0]=buffer(NULL,1);rejected(c,"validate",a,2,"buffer bounds");
    a[0]=buffer(output,CM_HOST_MAX_BUFFER+1u);rejected(c,"validate",a,2,"buffer bounds");
    a[0]=buffer((void *)"I",1);a[1]=integer(1);a[2]=string("tr\0US");a[2].size=5;a[2].capacity=6;
    a[3]=buffer(output,4);a[4]=integer(4);rejected(c,"lower",a,5,"NUL-terminated");CHECK(output[0]==1&&output[3]==4);
    rejected(c,"lower",a,4,"argument count");cm_host_destroy(c);
}
static void initialization_failure_cached(void){
    cm_host_context *c=new_context();cm_host_value result,a[2]={buffer((void *)"a",1),integer(1)};char saved[256];
    cmu_test_reject_init=1;CHECK(number(c,"available",NULL,0)==0);CHECK(atomic_load(&cmu_test_init_calls)==1);
    result=call(c,"initialization_error",NULL,0);CHECK(result.size<sizeof(saved));
    CHECK(strstr((char *)result.data,"common data initialization")&&strstr((char *)result.data,"U_FILE_ACCESS_ERROR"));
    memcpy(saved,result.data,result.size+1);cm_host_value_clear(&result);
    cmu_test_reject_init=0; /* Removing the control does NOT authorize a retry. */
    CHECK(number(c,"available",NULL,0)==0);expect_string(c,"version","unavailable");expect_string(c,"data_version","unavailable");
    expect_string(c,"initialization_error",saved);rejected(c,"validate",a,2,"initialization failed");
    CHECK(!cm_unicode_initialize(error,sizeof(error)));CHECK(atomic_load(&cmu_test_init_calls)==1);cm_host_destroy(c);
}
typedef struct cmu_thread {pthread_barrier_t *barrier;int success;} cmu_thread;
static void *concurrent_worker(void *opaque){
    cmu_thread *task=opaque;cm_host_context *c=cm_host_create(NULL,NULL,NULL);cm_host_value a[5],r={0};
    unsigned char input[]={'e',0xcc,0x81},output[4];char message[256];int rc;
    task->success=0;rc=pthread_barrier_wait(task->barrier);
    if((rc!=0&&rc!=PTHREAD_BARRIER_SERIAL_THREAD)||!c)goto done;
    for(int i=0;i<16;++i){
        memset(output,0xa5,4);a[0]=buffer(input,3);a[1]=integer(3);a[2]=integer(0);a[3]=buffer(output,4);a[4]=integer(4);
        if(!cm_host_call(c,"cmotive_sys_unicode_normalize",a,5,&r,message,sizeof(message))||r.integer!=2||
           output[0]!=0xc3||output[1]!=0xa9||output[2]!=0xa5||cmu_test_live)goto done;
    }
    task->success=1;
done:cm_host_destroy(c);return NULL;
}
static void concurrent_first_use(void){
    pthread_t threads[4];pthread_barrier_t barrier;cmu_thread tasks[4];size_t i;
    CHECK(atomic_load(&cmu_test_init_calls)==0);CHECK(pthread_barrier_init(&barrier,NULL,4)==0);
    for(i=0;i<4;++i){tasks[i].barrier=&barrier;tasks[i].success=0;CHECK(pthread_create(&threads[i],NULL,concurrent_worker,&tasks[i])==0);}
    for(i=0;i<4;++i){CHECK(pthread_join(threads[i],NULL)==0);CHECK(tasks[i].success);}
    CHECK(pthread_barrier_destroy(&barrier)==0);CHECK(atomic_load(&cmu_test_init_calls)==1);
}
static char saved_default[CMU_LOCALE_LIMIT+1u];static int restore_needed,restore_failed;
static void restore_default(void){
    UErrorCode status=U_ZERO_ERROR;
    if(restore_needed){
        uloc_setDefault(saved_default,&status);
        if(status!=U_ZERO_ERROR){restore_failed=1;fputs("Unicode test could not restore the isolated ambient default\n",stderr);}
        restore_needed=0;
    }
}
static void explicit_root_ignores_ambient(void){
    cm_host_context *c=new_context();const char *prior;size_t n;UErrorCode status=U_ZERO_ERROR;
    CHECK(cm_unicode_initialize(error,sizeof(error)));prior=uloc_getDefault();CHECK(prior);n=strlen(prior);CHECK(n<sizeof(saved_default));
    memcpy(saved_default,prior,n+1);CHECK(atexit(restore_default)==0);restore_needed=1;
    /* This isolated test-only mutation happens after initialization and with
     * no other threads. Production never gets or sets an ambient default. */
    uloc_setDefault("tr",&status);CHECK(status==U_ZERO_ERROR);
    exact(c,"lower","I",1,0,"","i",1);exact(c,"lower","I",1,0,"und","i",1);
    exact(c,"lower","I",1,0,"tr","\xc4\xb1",2);restore_default();CHECK(!restore_failed);cm_host_destroy(c);
}
#else
static void disabled_profile(void){
    cm_host_context *c=new_context();cm_host_value a[5],result;size_t i,n;
    const cm_host_descriptor *descriptors=cm_host_descriptors(&n);
    CHECK(number(c,"available",NULL,0)==0);expect_string(c,"version","unavailable");
    expect_string(c,"unicode_version","unavailable");expect_string(c,"data_version","unavailable");
    result=call(c,"initialization_error",NULL,0);CHECK(strstr((char *)result.data,"external ICU"));cm_host_value_clear(&result);
    a[0]=integer(CMU_UTF8);result=call(c,"error_text",a,1);CHECK(!strcmp((char *)result.data,cmu_label(CMU_UTF8)));cm_host_value_clear(&result);
    for(i=0;i<n;++i){const char *name=descriptors[i].name;size_t j,count;
        if(strncmp(name,"cmotive_sys_unicode_",20))continue;
        name+=20;
        if(!strcmp(name,"available")||!strcmp(name,"version")||!strcmp(name,"unicode_version")||
           !strcmp(name,"data_version")||!strcmp(name,"initialization_error")||!strcmp(name,"error_text"))continue;
        count=strlen(descriptors[i].arguments);
        for(j=0;j<count;++j){char kind=descriptors[i].arguments[j];a[j]=kind=='s'?string(""):
            (kind=='b'||kind=='B')?buffer(NULL,0):integer(0);}
        rejected(c,name,a,count,"external ICU dependency profile");
    }
    CHECK(!cm_unicode_initialize(error,sizeof(error)));cm_host_destroy(c);
}
#endif
static void run_group(const char *name,void (*run)(void)){unsigned before=checks;run();printf("Unicode group %s: %u checks passed\n",name,checks-before);}
int main(int argc,char **argv){
#if defined(CMOTIVE_HAVE_UNICODE) && CMOTIVE_HAVE_UNICODE
    if(argc==2){
        if(!strcmp(argv[1],"init-failure"))run_group("initialization_failure_cached",initialization_failure_cached);
        else if(!strcmp(argv[1],"concurrent-first"))run_group("concurrent_first_use",concurrent_first_use);
        else if(!strcmp(argv[1],"ambient-default"))run_group("explicit_root_ignores_ambient",explicit_root_ignores_ambient);
        else return 2;
    }else if(argc==1){
        run_group("descriptor_contract",descriptor_contract);run_group("initialization_profile",initialization_profile);
        run_group("utf8_validation",utf8_validation);run_group("normalization_vectors",normalization_vectors);
        run_group("folding_vectors",folding_vectors);run_group("locale_vectors",locale_vectors);
        run_group("phase_status_contract",phase_status_contract);run_group("capacity_and_aliasing",capacity_and_aliasing);
        run_group("allocation_failures",allocation_failures);run_group("output_limits",output_limits);run_group("typed_gateway",typed_gateway);
    }else return 2;
#else
    (void)argv;if(argc!=1)return 2;run_group("descriptor_contract",descriptor_contract);run_group("disabled_profile",disabled_profile);
#endif
    printf("Unicode native: %u checks passed\n",checks);return 0;
}
