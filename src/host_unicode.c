/* Bounded ICU Unicode adapter. Boost Software License 1.0.
 * C ABI only; the separate ICU79.1 provider requires C++17 to build.
 * The standalone interpreter exclusively controls this private ICU instance:
 * no foreign ICU load/configuration may precede or race initialization, and
 * foreign global reconfiguration/u_cleanup is forbidden for its whole lifetime.
 * Scratch ceilings cover adapter requests, not ICU globals/internals or RSS. */
#include "host_extensions.h"
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum cmu_error {
    CMU_OK=0,CMU_ARGUMENT=-11000,CMU_UTF8=-11001,CMU_LIMIT=-11002,
    CMU_MEMORY=-11003,CMU_PROVIDER=-11004,CMU_LOCALE=-11005,
    CMU_CAPACITY=-11006,CMU_CONTRACT=-11007
};
static int cmu_integer(cm_host_value *result,int64_t value) {
    result->kind=CM_HOST_INTEGER;result->integer=value;return 1;
}
static int cmu_host_error(cm_host_context *context,char *error,size_t capacity,
                          int code,const char *message) {
    cm_host_set_error(context,code);return cm_host_fail(error,capacity,"%s",message);
}
static const char *cmu_label(int64_t code) {
    switch(code){
    case CMU_OK:return "no Unicode error";
    case CMU_ARGUMENT:return "Unicode buffer, count, form or folding option is invalid";
    case CMU_UTF8:return "Unicode text requires complete, strictly valid UTF-8";
    case CMU_LIMIT:return "Unicode input, intermediate, output or scratch ceiling exceeded";
    case CMU_MEMORY:return "Unicode scratch or provider allocation failed";
    case CMU_PROVIDER:return "Unicode provider reported an unexpected error or warning";
    case CMU_LOCALE:return "Unicode locale must be root or a bounded, fully consumed ICU language tag";
    case CMU_CAPACITY:return "Unicode destination is too small; no bytes were written";
    case CMU_CONTRACT:return "Unicode provider returned an inconsistent length or result";
    default:return "unknown Unicode error code";
    }
}
static int cmu_result(cm_host_context *context,cm_host_value *result,int64_t value) {
    int code=0;
    if(value<0){
        code=value==CMU_MEMORY?ENOMEM:value==CMU_LIMIT?E2BIG:value==CMU_CAPACITY?ENOBUFS:
             (value==CMU_PROVIDER||value==CMU_CONTRACT)?EIO:EINVAL;
    }
    cm_host_set_error(context,code);return cmu_integer(result,value);
}

#if defined(CMOTIVE_HAVE_UNICODE) && CMOTIVE_HAVE_UNICODE
#include <unicode/uchar.h>
#include <unicode/uclean.h>
#include <unicode/udata.h>
#include <unicode/icudataver.h>
#include <unicode/uloc.h>
#include <unicode/unorm2.h>
#include <unicode/ustring.h>
#include <unicode/uversion.h>
#if U_ICU_VERSION_MAJOR_NUM != 79 || U_ICU_VERSION_MINOR_NUM != 1
#error "The Unicode candidate requires pinned ICU79.1 headers"
#endif
#if U_DISABLE_RENAMING
#error "The private Unicode provider requires ICU versioned symbol renaming"
#endif
#if defined(_WIN32)
#include <windows.h>
#else
#include <pthread.h>
#endif

#define CMU_INPUT_LIMIT CM_HOST_MAX_BUFFER
#define CMU_UTF16_LIMIT CM_HOST_MAX_BUFFER
#define CMU_OUTPUT_LIMIT CM_HOST_MAX_BUFFER
#define CMU_SCRATCH_LIMIT (6u*CM_HOST_MAX_BUFFER+16u)
#define CMU_TAG_LIMIT 255u
#define CMU_LOCALE_LIMIT 1024u
enum cmu_transform {CMU_NORMALIZE=0,CMU_FOLD=1,CMU_LOWER=2,CMU_UPPER=3};
typedef struct cmu_provider_state {
    int ready;
    const UNormalizer2 *normalizers[4];
    char library_version[U_MAX_VERSION_STRING_LENGTH];
    char unicode_version[U_MAX_VERSION_STRING_LENGTH];
    char data_version[U_MAX_VERSION_STRING_LENGTH];
    char failure[256];
} cmu_provider_state;
static cmu_provider_state cmu_provider;
static const unsigned char cmu_empty_byte=0;

static int cmu_terminated(const char *text,int32_t length,size_t capacity) {
    return length>=0&&(uint32_t)length<capacity&&text[length]==0&&
        memchr(text,0,(size_t)length)==NULL;
}
static int cmu_locale_stage(const char *text,int32_t length,size_t capacity,UErrorCode status) {
    if(status==U_MEMORY_ALLOCATION_ERROR)return CMU_MEMORY;
    if(status==U_BUFFER_OVERFLOW_ERROR||status==U_STRING_NOT_TERMINATED_WARNING)return CMU_LIMIT;
    if(status!=U_ZERO_ERROR)return CMU_PROVIDER;
    return cmu_terminated(text,length,capacity)?0:CMU_CONTRACT;
}
static int cmu_locale_from_tag(const char *input,size_t length,char output[CMU_LOCALE_LIMIT+1u]) {
    char tag[CMU_TAG_LIMIT+1u],converted[CMU_LOCALE_LIMIT+1u];size_t i;
    int32_t consumed=-1,written;int failure;UErrorCode status=U_ZERO_ERROR;
    if(!input||length>CMU_TAG_LIMIT)return CMU_LOCALE;
    for(i=0;i<length;++i){unsigned char c=(unsigned char)input[i];
        if(!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='-'))return CMU_LOCALE;
    }
    memcpy(tag,input,length);tag[length]=0;
    if(!length){output[0]=0;return 0;} /* Explicit root; never a NULL locale. */
    memset(converted,0xa5,sizeof(converted));
    written=uloc_forLanguageTag(tag,converted,(int32_t)sizeof(converted),&consumed,&status);
    failure=cmu_locale_stage(converted,written,sizeof(converted),status);if(failure)return failure;
    if(consumed!=(int32_t)length)return CMU_LOCALE;
    status=U_ZERO_ERROR;memset(output,0xa5,CMU_LOCALE_LIMIT+1u);
    written=uloc_getBaseName(converted,output,CMU_LOCALE_LIMIT+1,&status);
    failure=cmu_locale_stage(output,written,CMU_LOCALE_LIMIT+1u,status);if(failure)return failure;
    return 0;
}
static void cmu_initialization_failed(const char *stage,UErrorCode status) {
    /* u_errorName is metadata; this function runs only inside the same once
     * guard after the UDATA_NO_FILES policy was attempted. */
    snprintf(cmu_provider.failure,sizeof(cmu_provider.failure),
             "ICU initialization failed at %s (%s, code %d)",stage,u_errorName(status),(int)status);
    cmu_provider.ready=0;
}
static int cmu_version_string(const UVersionInfo value,char output[U_MAX_VERSION_STRING_LENGTH]) {
    size_t i;memset(output,0xa5,U_MAX_VERSION_STRING_LENGTH);u_versionToString(value,output);
    for(i=0;i<U_MAX_VERSION_STRING_LENGTH;++i){
        unsigned char c=(unsigned char)output[i];
        if(!c)return i>0;
        if(!((c>='0'&&c<='9')||c=='.'))return 0;
    }
    return 0;
}
static void cmu_initialize_once(void) {
    UErrorCode status=U_ZERO_ERROR;UVersionInfo library={0},unicode={0},data={0};
    UChar output[16];int32_t count,parsed=-1;char locale[CMU_LOCALE_LIMIT+1u],converted[CMU_LOCALE_LIMIT+1u];
    static const UChar decomposed[]={0x0065,0x0301},composed[]={0x00e9},ligature[]={0xfb03};
    static const UChar sharp_s[]={0x00df},capital_i[]={0x0049};size_t i;
    /* This must be the first ICU operation in this controlled private instance.
     * Library packaging alone does not forbid file/package fallback. */
    udata_setFileAccess(UDATA_NO_FILES,&status);
    if(status!=U_ZERO_ERROR){cmu_initialization_failed("no-files data policy",status);return;}
    status=U_ZERO_ERROR;u_init(&status);
    if(status!=U_ZERO_ERROR){cmu_initialization_failed("common data initialization",status);return;}
    u_getVersion(library);u_getUnicodeVersion(unicode);
    if(library[0]!=79||library[1]!=1||library[2]!=0||library[3]!=0||
       unicode[0]!=18||unicode[1]!=0||unicode[2]!=0||unicode[3]!=0){
        cmu_initialization_failed("code/Unicode version profile",U_INVALID_FORMAT_ERROR);return;
    }
    status=U_ZERO_ERROR;u_getDataVersion(data,&status);
    if(status!=U_ZERO_ERROR){cmu_initialization_failed("actual data-version resource",status);return;}
    if(!cmu_version_string(library,cmu_provider.library_version)||
       !cmu_version_string(unicode,cmu_provider.unicode_version)||
       !cmu_version_string(data,cmu_provider.data_version)){
        cmu_initialization_failed("version formatting contract",U_INVALID_FORMAT_ERROR);return;
    }
    for(i=0;i<4;++i){
        status=U_ZERO_ERROR;
        cmu_provider.normalizers[i]=i==0?unorm2_getNFCInstance(&status):i==1?unorm2_getNFDInstance(&status):
                                    i==2?unorm2_getNFKCInstance(&status):unorm2_getNFKDInstance(&status);
        if(status!=U_ZERO_ERROR||!cmu_provider.normalizers[i]){
            cmu_initialization_failed("required normalization data",status==U_ZERO_ERROR?U_MISSING_RESOURCE_ERROR:status);return;
        }
    }
    /* Bounded readiness probes complement actual DSO/data identity checks.
     * They do not attest every Unicode table or replace the build receipt. */
    for(i=0;i<4;++i){
        const UChar *source=i==0?decomposed:i==1?composed:ligature;
        status=U_ZERO_ERROR;count=unorm2_normalize(cmu_provider.normalizers[i],source,i==0?2:1,output,16,&status);
        if(status!=U_ZERO_ERROR||(i==0?(count!=1||output[0]!=0x00e9):
           i==1?(count!=2||output[0]!=0x0065||output[1]!=0x0301):
                (count!=3||output[0]!=0x0066||output[1]!=0x0066||output[2]!=0x0069))){
            cmu_initialization_failed("normalization readiness vector",status==U_ZERO_ERROR?U_INVALID_FORMAT_ERROR:status);return;
        }
    }
    status=U_ZERO_ERROR;count=u_strFoldCase(output,16,sharp_s,1,U_FOLD_CASE_DEFAULT,&status);
    if(status!=U_ZERO_ERROR||count!=2||output[0]!='s'||output[1]!='s'){
        cmu_initialization_failed("case-fold readiness vector",status==U_ZERO_ERROR?U_INVALID_FORMAT_ERROR:status);return;
    }
    memset(converted,0xa5,sizeof(converted));status=U_ZERO_ERROR;
    count=uloc_forLanguageTag("en-u-ca-gregory",converted,sizeof(converted),&parsed,&status);
    if(status!=U_ZERO_ERROR||parsed!=(int32_t)(sizeof("en-u-ca-gregory")-1u)||!cmu_terminated(converted,count,sizeof(converted))||
       strcmp(converted,"en@calendar=gregorian")){
        cmu_initialization_failed("required keyTypeData mapping",status==U_ZERO_ERROR?U_MISSING_RESOURCE_ERROR:status);return;
    }
    if(cmu_locale_from_tag("tr-u-ca-gregory",sizeof("tr-u-ca-gregory")-1u,locale)||strcmp(locale,"tr")){
        cmu_initialization_failed("locale base-name composition",U_INVALID_FORMAT_ERROR);return;
    }
    status=U_ZERO_ERROR;count=u_strToLower(output,16,capital_i,1,locale,&status);
    if(status!=U_ZERO_ERROR||count!=1||output[0]!=0x0131){
        cmu_initialization_failed("explicit-locale casing readiness",status==U_ZERO_ERROR?U_INVALID_FORMAT_ERROR:status);return;
    }
    cmu_provider.failure[0]=0;cmu_provider.ready=1;
    /* Borrowed normalizers and provider global caches remain process-lived.
     * Never call unorm2_close, u_cleanup, or u_setMemoryFunctions here. */
}
#if defined(_WIN32)
static INIT_ONCE cmu_once=INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK cmu_once_callback(PINIT_ONCE once,PVOID parameter,PVOID *output) {
    (void)once;(void)parameter;(void)output;cmu_initialize_once();
    /* TRUE means the attempt is complete, even when provider.ready is false.
     * FALSE would permit an unintended retry of a failed provider init. */
    return TRUE;
}
#else
static pthread_once_t cmu_once=PTHREAD_ONCE_INIT;
#endif

int cm_unicode_initialize(char *error,size_t capacity) {
#if defined(_WIN32)
    if(!InitOnceExecuteOnce(&cmu_once,cmu_once_callback,NULL,NULL))
        return cm_host_fail(error,capacity,"Unicode initialization once guard failed");
#else
    if(pthread_once(&cmu_once,cmu_initialize_once))
        return cm_host_fail(error,capacity,"Unicode initialization once guard failed");
#endif
    if(!cmu_provider.ready)return cm_host_fail(error,capacity,"%s",cmu_provider.failure);
    return 1;
}

typedef struct cmu_block {void *data;size_t bytes;} cmu_block;
typedef struct cmu_work {size_t live;cmu_block input,source,mapped,encoded;} cmu_work;
static void cmu_free(cmu_work *work,cmu_block *block) {
    if(block->data){work->live-=block->bytes;free(block->data);block->data=NULL;block->bytes=0;}
}
static void cmu_work_clear(cmu_work *work) {
    cmu_free(work,&work->encoded);cmu_free(work,&work->mapped);cmu_free(work,&work->source);cmu_free(work,&work->input);
}
static int cmu_allocate(cmu_work *work,cmu_block *block,size_t count,size_t element) {
    size_t bytes;
    if(block->data||!element||count==SIZE_MAX||count+1u>SIZE_MAX/element)return CMU_CONTRACT;
    bytes=(count+1u)*element;
    if(work->live>CMU_SCRATCH_LIMIT||bytes>CMU_SCRATCH_LIMIT-work->live)return CMU_LIMIT;
    block->data=malloc(bytes);if(!block->data)return CMU_MEMORY;
    block->bytes=bytes;work->live+=bytes;return 0;
}
static int cmu_buffer(const cm_host_value *value,int64_t requested,const unsigned char **bytes,size_t *length) {
    if(!value||value->kind!=CM_HOST_BYTES||value->capacity>CM_HOST_MAX_BUFFER||value->size>value->capacity||
       (!value->data&&value->capacity)||requested<0||(uint64_t)requested>value->capacity)return CMU_ARGUMENT;
    if((uint64_t)requested>CMU_INPUT_LIMIT)return CMU_LIMIT;
    *length=(size_t)requested;*bytes=requested?value->data:&cmu_empty_byte;return 0;
}
static int cmu_locale_argument(const cm_host_value *value,char output[CMU_LOCALE_LIMIT+1u]) {
    if(!value||value->kind!=CM_HOST_STRING||!value->data||value->size>CMU_TAG_LIMIT||
       value->size>=value->capacity||value->capacity>CM_HOST_MAX_BUFFER||
       value->data[value->size]!=0||memchr(value->data,0,value->size))return CMU_LOCALE;
    return cmu_locale_from_tag((const char *)value->data,value->size,output);
}
static int cmu_provider_error(UErrorCode status,int input_phase) {
    if(status==U_MEMORY_ALLOCATION_ERROR)return CMU_MEMORY;
    if(status==U_INVALID_CHAR_FOUND||status==U_ILLEGAL_CHAR_FOUND||status==U_TRUNCATED_CHAR_FOUND)
        return input_phase?CMU_UTF8:CMU_CONTRACT;
    return CMU_PROVIDER;
}
static int cmu_preflight(int32_t needed,UErrorCode status,size_t limit,int input_phase) {
    /* Exact-release u_terminate* helpers warn when an empty result fills a
     * zero-capacity destination. This warning is accepted ONLY here, with
     * needed==0. All real conversions and all locale operations require ZERO. */
    int accepted=(needed==0&&(status==U_ZERO_ERROR||status==U_STRING_NOT_TERMINATED_WARNING))||
                 (needed>0&&status==U_BUFFER_OVERFLOW_ERROR);
    if(!accepted){
        if(status==U_ZERO_ERROR||status==U_BUFFER_OVERFLOW_ERROR||status==U_STRING_NOT_TERMINATED_WARNING)
            return CMU_CONTRACT;
        return cmu_provider_error(status,input_phase);
    }
    if(needed<0)return CMU_CONTRACT;
    if((uint32_t)needed>limit||needed==INT32_MAX)return CMU_LIMIT;
    return 0;
}
static int cmu_from_utf8(cmu_work *work,const unsigned char *input,size_t bytes,int32_t *units) {
    UErrorCode status=U_ZERO_ERROR;int32_t needed=-1,actual=-1;int failure;UChar *returned;
    if(bytes>INT32_MAX)return CMU_LIMIT;
    failure=cmu_allocate(work,&work->input,bytes,1);if(failure)return failure;
    if(bytes)memcpy(work->input.data,input,bytes);
    ((char *)work->input.data)[bytes]=0;
    u_strFromUTF8(NULL,0,&needed,work->input.data,(int32_t)bytes,&status);
    failure=cmu_preflight(needed,status,CMU_UTF16_LIMIT,1);if(failure)return failure;
    failure=cmu_allocate(work,&work->source,(size_t)needed,sizeof(UChar));if(failure)return failure;
    status=U_ZERO_ERROR;
    returned=u_strFromUTF8(work->source.data,needed+1,&actual,work->input.data,(int32_t)bytes,&status);
    if(status!=U_ZERO_ERROR)return cmu_provider_error(status,1);
    if(returned!=work->source.data||actual!=needed||((UChar *)work->source.data)[needed]!=0)return CMU_CONTRACT;
    cmu_free(work,&work->input);*units=needed;return 0;
}
static int32_t cmu_apply(int operation,int option,const char *locale,const UChar *source,int32_t length,
                          UChar *output,int32_t capacity,UErrorCode *status) {
    if(operation==CMU_NORMALIZE)return unorm2_normalize(cmu_provider.normalizers[option],source,length,output,capacity,status);
    if(operation==CMU_FOLD)return u_strFoldCase(output,capacity,source,length,
                                option?U_FOLD_CASE_EXCLUDE_SPECIAL_I:U_FOLD_CASE_DEFAULT,status);
    if(operation==CMU_LOWER)return u_strToLower(output,capacity,source,length,locale,status);
    return u_strToUpper(output,capacity,source,length,locale,status);
}
static int cmu_transform_utf16(cmu_work *work,int32_t source_units,int operation,int option,const char *locale,int32_t *units) {
    UErrorCode status=U_ZERO_ERROR;int32_t needed,actual;int failure;
    needed=cmu_apply(operation,option,locale,work->source.data,source_units,NULL,0,&status);
    failure=cmu_preflight(needed,status,CMU_UTF16_LIMIT,0);if(failure)return failure;
    failure=cmu_allocate(work,&work->mapped,(size_t)needed,sizeof(UChar));if(failure)return failure;
    status=U_ZERO_ERROR;actual=cmu_apply(operation,option,locale,work->source.data,source_units,work->mapped.data,needed+1,&status);
    if(status!=U_ZERO_ERROR)return cmu_provider_error(status,0);
    if(actual!=needed||((UChar *)work->mapped.data)[needed]!=0)return CMU_CONTRACT;
    *units=needed;return 0;
}
static int cmu_to_utf8(cmu_work *work,int32_t units,int32_t *bytes) {
    UErrorCode status=U_ZERO_ERROR;int32_t needed=-1,actual=-1;int failure;char *returned;
    u_strToUTF8(NULL,0,&needed,work->mapped.data,units,&status);
    failure=cmu_preflight(needed,status,CMU_OUTPUT_LIMIT,0);if(failure)return failure;
    failure=cmu_allocate(work,&work->encoded,(size_t)needed,1);if(failure)return failure;
    status=U_ZERO_ERROR;returned=u_strToUTF8(work->encoded.data,needed+1,&actual,work->mapped.data,units,&status);
    if(status!=U_ZERO_ERROR)return cmu_provider_error(status,0);
    if(returned!=work->encoded.data||actual!=needed||((char *)work->encoded.data)[needed]!=0)return CMU_CONTRACT;
    *bytes=needed;return 0;
}
static int cmu_text_call(cm_host_context *context,const char *operation,cm_host_value *args,
                          cm_host_value *result,char *error,size_t capacity) {
    cmu_work work={0};const unsigned char *input=NULL,*unused=NULL;size_t length=0,destination_capacity=0;
    int transform=CMU_NORMALIZE,option=0,query=0,validate=0,failure=0;int32_t units=0,mapped_units=0,bytes=0;
    char locale[CMU_LOCALE_LIMIT+1u]={0};
    if(!strcmp(operation,"validate"))validate=1;
    else if(!strcmp(operation,"normalize")||!strcmp(operation,"normalize_size"))transform=CMU_NORMALIZE;
    else if(!strcmp(operation,"fold")||!strcmp(operation,"fold_size"))transform=CMU_FOLD;
    else if(!strcmp(operation,"lower")||!strcmp(operation,"lower_size"))transform=CMU_LOWER;
    else if(!strcmp(operation,"upper")||!strcmp(operation,"upper_size"))transform=CMU_UPPER;
    else return cmu_host_error(context,error,capacity,EINVAL,"unknown managed Unicode operation");
    query=strstr(operation,"_size")!=NULL;
    failure=cmu_buffer(&args[0],args[1].integer,&input,&length);if(failure)goto done;
    if(!validate){
        if(transform==CMU_NORMALIZE||transform==CMU_FOLD){
            if(args[2].integer<0||args[2].integer>(transform==CMU_NORMALIZE?3:1)){failure=CMU_ARGUMENT;goto done;}
            option=(int)args[2].integer;
        }else {failure=cmu_locale_argument(&args[2],locale);if(failure)goto done;}
        if(!query){failure=cmu_buffer(&args[3],args[4].integer,&unused,&destination_capacity);if(failure)goto done;}
    }
    failure=cmu_from_utf8(&work,input,length,&units);if(failure||validate)goto done;
    failure=cmu_transform_utf16(&work,units,transform,option,locale,&mapped_units);if(failure)goto done;
    failure=cmu_to_utf8(&work,mapped_units,&bytes);if(failure)goto done;
    if(!query){
        if((uint32_t)bytes>destination_capacity){failure=CMU_CAPACITY;goto done;}
        if(bytes)memcpy(args[3].data,work.encoded.data,(size_t)bytes);
        args[3].size=(size_t)bytes;
    }
done:
    cmu_work_clear(&work);return cmu_result(context,result,failure?failure:validate?0:bytes);
}
#else
int cm_unicode_initialize(char *error,size_t capacity) {
    return cm_host_fail(error,capacity,"Unicode services require the external ICU dependency profile");
}
#endif

int cm_unicode_call(cm_host_context *context,const char *operation,cm_host_value *args,
                      cm_host_value *result,char *error,size_t capacity) {
    int ready;char diagnostic[256]={0};const char *text=NULL;
    if(!context||!operation||!result)return cm_host_fail(error,capacity,"invalid managed Unicode call");
    if(!strcmp(operation,"error_text")){
        text=cmu_label(args[0].integer);return cm_host_return_string(result,text,strlen(text),error,capacity);
    }
    /* Early startup callers and lazy calls enter exactly the same once guard. */
    ready=cm_unicode_initialize(diagnostic,sizeof(diagnostic));cm_host_set_error(context,ready?0:ENOSYS);
    if(!strcmp(operation,"available"))return cmu_integer(result,ready);
    if(!strcmp(operation,"initialization_error"))text=ready?"":diagnostic;
    else if(!strcmp(operation,"version")||!strcmp(operation,"unicode_version")||!strcmp(operation,"data_version")){
        text="unavailable";
#if defined(CMOTIVE_HAVE_UNICODE) && CMOTIVE_HAVE_UNICODE
        if(ready)text=!strcmp(operation,"version")?cmu_provider.library_version:
                      !strcmp(operation,"unicode_version")?cmu_provider.unicode_version:cmu_provider.data_version;
#endif
    }
    if(text)return cm_host_return_string(result,text,strlen(text),error,capacity);
    if(!ready)return cmu_host_error(context,error,capacity,ENOSYS,diagnostic);
#if defined(CMOTIVE_HAVE_UNICODE) && CMOTIVE_HAVE_UNICODE
    return cmu_text_call(context,operation,args,result,error,capacity);
#else
    (void)args;return cmu_result(context,result,CMU_PROVIDER); /* unreachable after disabled initializer */
#endif
}
