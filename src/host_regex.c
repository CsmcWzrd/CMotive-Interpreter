/* Bounded PCRE2 adapter. Boost Software License 1.0.
 * PCRE2 10.49, 8-bit interpreted matching; no JIT or callable user callbacks.
 * One host context is caller-serialized. Separate contexts may be independent.
 * Quotas count requested allocation bytes plus our headers, not process RSS. */
#include "host_extensions.h"
#include <errno.h>
#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum cmr_error {
    CMR_OK=0, CMR_ARGUMENT=-10000, CMR_UTF8=-10001, CMR_QUOTA=-10002,
    CMR_MEMORY=-10003, CMR_PROFILE=-10004, CMR_CAPTURES=-10005,
    CMR_STATE=-10006, CMR_CONTRACT=-10007
};
static int cmr_integer(cm_host_value *r,int64_t n) {
    r->kind=CM_HOST_INTEGER;r->integer=n;return 1;
}
static int cmr_bad(cm_host_context *c,char *error,size_t cap,int code,const char *message) {
    cm_host_set_error(c,code);return cm_host_fail(error,cap,"%s",message);
}
static const char *cmr_error_label(int64_t code) {
    switch(code) {
    case CMR_OK:return "no regex error";
    case CMR_ARGUMENT:return "regex argument, mode, flag or byte offset is outside its contract";
    case CMR_UTF8:return "regex Unicode mode requires complete valid UTF-8 and code-point boundaries";
    case CMR_QUOTA:return "regex allocation or source-size quota was exceeded";
    case CMR_MEMORY:return "regex allocation failed";
    case CMR_PROFILE:return "pattern contradicts the fixed regex provider profile";
    case CMR_CAPTURES:return "pattern exceeds the regex capture-group limit";
    case CMR_STATE:return "regex owner is unavailable or already in use";
    case CMR_CONTRACT:return "regex provider returned an inconsistent result";
    default:return NULL;
    }
}

#if defined(CMOTIVE_HAVE_REGEX) && CMOTIVE_HAVE_REGEX
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>
#if PCRE2_MAJOR != 10 || PCRE2_MINOR != 49
#error "The regex candidate requires pinned PCRE2 10.49 headers"
#endif

#define CMR_PATTERN_LIMIT 65536u
#define CMR_SUBJECT_LIMIT CM_HOST_MAX_BUFFER
#define CMR_CAPTURE_LIMIT 128u
#define CMR_COMPILED_LIMIT 1048576u
#define CMR_PARENS_LIMIT 128u
#define CMR_MATCH_LIMIT 100000u
#define CMR_DEPTH_LIMIT 512u
#define CMR_HEAP_KIB 256u
#define CMR_PROVIDER_LIMIT 8388608u
#define CMR_CONTEXT_LIMIT 33554432u
#define CMR_FLAG_MASK 15u
enum cmr_mode {CMR_UNICODE=0,CMR_BINARY=1};
enum cmr_operation {CMR_SEARCH=0,CMR_MATCH_AT=1,CMR_FULL_MATCH=2};

typedef struct cmr_budget {size_t references,used;} cmr_budget;
typedef struct cmr_account {cmr_budget *budget;size_t used;int failure;} cmr_account;
typedef union cmr_block {
    max_align_t alignment;
    struct {cmr_budget *budget;cmr_account *account;size_t charged;} allocation;
} cmr_block;
typedef struct cmr_pattern {
    cmr_budget *budget;
    cmr_account account;
    pcre2_general_context *general;
    pcre2_code *code;
    size_t groups;
    int mode,flags,busy;
} cmr_pattern;
typedef struct cmr_span {size_t start,end;int set;} cmr_span;
typedef struct cmr_match {
    unsigned char *subject;
    size_t subject_size,groups;
    int matched,mode;
    cmr_span spans[];
} cmr_match;
static const char cmr_budget_tag[]="cmotive.regex.private-budget.v1";
static const char cmr_pattern_tag[]="cmotive.regex.pattern.v1";
static const char cmr_match_tag[]="cmotive.regex.match.v1";
static const unsigned char cmr_empty=0;

static int cmr_config_string(uint32_t what,const char *expected) {
    PCRE2_UCHAR value[64];int count=pcre2_config(what,NULL),actual;
    if(count<1||(size_t)count>sizeof(value))return 0;
    memset(value,0,sizeof(value));actual=pcre2_config(what,value);
    return actual==count&&value[count-1]==0&&strlen((const char *)value)+1==(size_t)count&&
        !strcmp((const char *)value,expected);
}
static int cmr_provider_ready(void) {
    uint32_t widths=0,unicode=0,jit=1,never_c=0;
    return cmr_config_string(PCRE2_CONFIG_VERSION,"10.49 2026-09-28")&&
        cmr_config_string(PCRE2_CONFIG_UNICODE_VERSION,"17.0.0")&&
        pcre2_config(PCRE2_CONFIG_COMPILED_WIDTHS,&widths)==0&&widths==1&&
        pcre2_config(PCRE2_CONFIG_UNICODE,&unicode)==0&&unicode==1&&
        pcre2_config(PCRE2_CONFIG_JIT,&jit)==0&&jit==0&&
        pcre2_config(PCRE2_CONFIG_NEVER_BACKSLASH_C,&never_c)==0&&never_c==1;
}
static void cmr_budget_release(void *object) {
    cmr_budget *budget=(cmr_budget *)object;
    if(--budget->references==0)free(budget);
}
static void cmr_failure(int *failure,int code) {if(failure&&!*failure)*failure=code;}
static void *cmr_allocate(cmr_budget *budget,cmr_account *account,size_t bytes,int *failure) {
    cmr_block *block;size_t payload=bytes?bytes:1,charged;
    if(payload>SIZE_MAX-sizeof(*block)){cmr_failure(failure,CMR_QUOTA);return NULL;}
    charged=payload+sizeof(*block);
    if(budget->used>CMR_CONTEXT_LIMIT||charged>CMR_CONTEXT_LIMIT-budget->used||
       budget->references==SIZE_MAX||
       (account&&(account->used>CMR_PROVIDER_LIMIT||charged>CMR_PROVIDER_LIMIT-account->used))){
        cmr_failure(failure,CMR_QUOTA);return NULL;
    }
    block=(cmr_block *)malloc(charged);
    if(!block){cmr_failure(failure,CMR_MEMORY);return NULL;}
    block->allocation.budget=budget;block->allocation.account=account;block->allocation.charged=charged;
    budget->used+=charged;++budget->references;if(account)account->used+=charged;
    return block+1;
}
static void cmr_deallocate(void *pointer) {
    cmr_block *block;cmr_budget *budget;cmr_account *account;size_t charged;
    if(!pointer)return;
    block=(cmr_block *)pointer-1;budget=block->allocation.budget;
    account=block->allocation.account;charged=block->allocation.charged;
    if(account)account->used-=charged;
    budget->used-=charged;free(block);cmr_budget_release(budget);
}
static void *cmr_provider_allocate(size_t bytes,void *opaque) {
    cmr_account *account=(cmr_account *)opaque;
    return cmr_allocate(account->budget,account,bytes,&account->failure);
}
static void cmr_provider_deallocate(void *pointer,void *opaque) {
    (void)opaque;cmr_deallocate(pointer);
}
static cmr_budget *cmr_context_budget(cm_host_context *context,char *error,size_t cap) {
    void *existing=NULL;cmr_budget *budget;
    if(!cm_host_resource_find_unique(context,cmr_budget_tag,&existing,error,cap)){
        cm_host_set_error(context,EINVAL);return NULL;
    }
    if(existing)return (cmr_budget *)existing;
    budget=(cmr_budget *)calloc(1,sizeof(*budget));
    if(!budget){cmr_bad(context,error,cap,ENOMEM,"regex context budget allocation failed");return NULL;}
    budget->references=1;budget->used=sizeof(*budget);
    /* The private singleton consumes one existing registry slot. Its ID is
     * intentionally discarded. Every charged allocation owns another budget
     * reference, so the singleton may be destroyed before any pattern/match. */
    if(!cm_host_resource_add(context,cmr_budget_tag,budget,cmr_budget_release,error,cap)){
        free(budget);cm_host_set_error(context,ENOSPC);return NULL;
    }
    return budget;
}
static void cmr_pattern_destroy(void *object) {
    cmr_pattern *pattern=(cmr_pattern *)object;
    /* Allocator userdata is embedded in pattern and remains alive throughout
     * all provider frees. Match data/contexts never escape one operation. */
    pcre2_code_free(pattern->code);pcre2_general_context_free(pattern->general);
    cmr_deallocate(pattern);
}
static void cmr_match_destroy(void *object) {
    cmr_match *match=(cmr_match *)object;
    cmr_deallocate(match->subject);cmr_deallocate(match);
}
static int cmr_buffer(const cm_host_value *value,int64_t count,size_t limit,
                      const unsigned char **bytes,size_t *length,int *failure) {
    if(!value||value->kind!=CM_HOST_BYTES||value->capacity>CM_HOST_MAX_BUFFER||
       value->size>value->capacity||(!value->data&&value->capacity)||count<0||
       (uint64_t)count>value->capacity){cmr_failure(failure,CMR_ARGUMENT);return 0;}
    if((uint64_t)count>limit){cmr_failure(failure,CMR_QUOTA);return 0;}
    *length=(size_t)count;*bytes=count?value->data:&cmr_empty;return 1;
}
static int cmr_utf8(const unsigned char *text,size_t length) {
    size_t i=0;
    while(i<length){
        unsigned first=text[i++],need,minimum;uint32_t value;
        if(first<0x80)continue; /* U+0000 is data, not a terminator. */
        if(first>=0xc2&&first<=0xdf){need=1;minimum=0x80;value=first&31;}
        else if(first>=0xe0&&first<=0xef){need=2;minimum=0x800;value=first&15;}
        else if(first>=0xf0&&first<=0xf4){need=3;minimum=0x10000;value=first&7;}
        else return 0;
        if(length-i<need)return 0;
        while(need--){unsigned next=text[i++];if((next&0xc0)!=0x80)return 0;value=(value<<6)|(next&63);}
        if(value<minimum||value>0x10ffff||(value>=0xd800&&value<=0xdfff))return 0;
    }
    return 1;
}
static int cmr_boundary(const unsigned char *text,size_t length,size_t offset) {
    return offset==length||(offset<length&&(text[offset]&0xc0)!=0x80);
}
static int cmr_errno(int code) {
    if(code==CMR_OK)return 0;
    if(code==CMR_MEMORY||code==PCRE2_ERROR_NOMEMORY)return ENOMEM;
    if(code==CMR_QUOTA||code==CMR_CAPTURES||code==PCRE2_ERROR_MATCHLIMIT||
       code==PCRE2_ERROR_DEPTHLIMIT||code==PCRE2_ERROR_HEAPLIMIT)return E2BIG;
    if(code==CMR_STATE)return EBUSY;
    return EINVAL;
}
static int cmr_normal_failure(cm_host_context *context,cm_host_value *result,
                              cm_host_value *code,int failure) {
    result->kind=CM_HOST_HANDLE;result->integer=0;code->integer=failure;
    cm_host_set_error(context,cmr_errno(failure));return 1;
}
static int cmr_compiled_profile(cmr_pattern *pattern,int *failure) {
    uint32_t captures=0,options=0,newline=0,bsr=0,extra=0;PCRE2_SIZE bytes=0,jit=0;
    if(pcre2_pattern_info(pattern->code,PCRE2_INFO_CAPTURECOUNT,&captures)!=0||
       pcre2_pattern_info(pattern->code,PCRE2_INFO_ALLOPTIONS,&options)!=0||
       pcre2_pattern_info(pattern->code,PCRE2_INFO_NEWLINE,&newline)!=0||
       pcre2_pattern_info(pattern->code,PCRE2_INFO_BSR,&bsr)!=0||
       pcre2_pattern_info(pattern->code,PCRE2_INFO_EXTRAOPTIONS,&extra)!=0||
       pcre2_pattern_info(pattern->code,PCRE2_INFO_SIZE,&bytes)!=0||
       pcre2_pattern_info(pattern->code,PCRE2_INFO_JITSIZE,&jit)!=0){
        cmr_failure(failure,CMR_CONTRACT);return 0;
    }
    if(captures>CMR_CAPTURE_LIMIT){cmr_failure(failure,CMR_CAPTURES);return 0;}
    if(bytes>CMR_COMPILED_LIMIT||jit){cmr_failure(failure,CMR_CONTRACT);return 0;}
    if(newline!=PCRE2_NEWLINE_LF||bsr!=PCRE2_BSR_ANYCRLF||
       (extra&PCRE2_EXTRA_ALLOW_LOOKAROUND_BSK)||
       !(options&PCRE2_NEVER_BACKSLASH_C)||
       (pattern->mode==CMR_UNICODE&&((options&(PCRE2_UTF|PCRE2_UCP))!=(PCRE2_UTF|PCRE2_UCP)))||
       (pattern->mode==CMR_BINARY&&(options&(PCRE2_UTF|PCRE2_UCP)))){
        cmr_failure(failure,CMR_PROFILE);return 0;
    }
    pattern->groups=(size_t)captures+1;return 1;
}
static int cmr_compile_call(cm_host_context *context,cm_host_value *a,cm_host_value *result,
                            char *error,size_t cap) {
    const unsigned char *input=NULL;unsigned char *copy=NULL;size_t length=0;
    cmr_budget *budget;cmr_pattern *pattern=NULL;pcre2_compile_context *compile=NULL;
    uint32_t options=PCRE2_NEVER_BACKSLASH_C;int failure=0,provider_error=0;
    PCRE2_SIZE provider_offset=PCRE2_UNSET;int64_t id;
    result->kind=CM_HOST_HANDLE;result->integer=0;a[4].integer=0;a[5].integer=-1;
    if((a[2].integer!=CMR_UNICODE&&a[2].integer!=CMR_BINARY)||
       a[3].integer<0||(uint64_t)a[3].integer>CMR_FLAG_MASK)
        return cmr_normal_failure(context,result,&a[4],CMR_ARGUMENT);
    if(!cmr_buffer(&a[0],a[1].integer,CMR_PATTERN_LIMIT,&input,&length,&failure))
        return cmr_normal_failure(context,result,&a[4],failure);
    budget=cmr_context_budget(context,error,cap);if(!budget)return 0;
    pattern=(cmr_pattern *)cmr_allocate(budget,NULL,sizeof(*pattern),&failure);
    if(!pattern)return cmr_normal_failure(context,result,&a[4],failure);
    memset(pattern,0,sizeof(*pattern));pattern->budget=budget;pattern->account.budget=budget;
    pattern->mode=(int)a[2].integer;pattern->flags=(int)a[3].integer;
    copy=(unsigned char *)cmr_allocate(budget,NULL,length+1,&failure);if(!copy)goto failed;
    if(length)memcpy(copy,input,length);
    copy[length]=0;
    if(pattern->mode==CMR_UNICODE&&!cmr_utf8(copy,length)){failure=CMR_UTF8;goto failed;}
    if(pattern->mode==CMR_UNICODE)options|=PCRE2_UTF|PCRE2_UCP;
    else options|=PCRE2_NEVER_UTF|PCRE2_NEVER_UCP;
    if(pattern->flags&1)options|=PCRE2_CASELESS;
    if(pattern->flags&2)options|=PCRE2_MULTILINE;
    if(pattern->flags&4)options|=PCRE2_DOTALL;
    if(pattern->flags&8)options|=PCRE2_EXTENDED;
    pattern->general=pcre2_general_context_create(cmr_provider_allocate,cmr_provider_deallocate,&pattern->account);
    if(!pattern->general){failure=pattern->account.failure?pattern->account.failure:CMR_MEMORY;goto failed;}
    compile=pcre2_compile_context_create(pattern->general);
    if(!compile){failure=pattern->account.failure?pattern->account.failure:CMR_MEMORY;goto failed;}
    if(pcre2_set_max_pattern_length(compile,CMR_PATTERN_LIMIT)!=0||
       pcre2_set_max_pattern_compiled_length(compile,CMR_COMPILED_LIMIT)!=0||
       pcre2_set_parens_nest_limit(compile,CMR_PARENS_LIMIT)!=0||
       pcre2_set_max_varlookbehind(compile,255)!=0||
       pcre2_set_newline(compile,PCRE2_NEWLINE_LF)!=0||
       pcre2_set_bsr(compile,PCRE2_BSR_ANYCRLF)!=0||
       pcre2_set_compile_extra_options(compile,0)!=0){failure=CMR_CONTRACT;goto failed;}
    pattern->code=pcre2_compile(copy,length,options,&provider_error,&provider_offset,compile);
    if(pattern->account.failure){failure=pattern->account.failure;goto failed;}
    if(!pattern->code){
        failure=provider_error>0?provider_error:CMR_CONTRACT;
        if(provider_offset!=PCRE2_UNSET){
            if(provider_offset>length){failure=CMR_CONTRACT;goto failed;}
            a[5].integer=(int64_t)provider_offset;
        }
        goto failed;
    }
    if(!cmr_compiled_profile(pattern,&failure))goto failed;
    pcre2_compile_context_free(compile);compile=NULL;cmr_deallocate(copy);copy=NULL;
    id=cm_host_resource_add(context,cmr_pattern_tag,pattern,cmr_pattern_destroy,error,cap);
    if(!id){cmr_pattern_destroy(pattern);a[4].integer=CMR_QUOTA;cm_host_set_error(context,ENOSPC);return 0;}
    result->integer=id;cm_host_set_error(context,0);return 1;
failed:
    pcre2_compile_context_free(compile);cmr_deallocate(copy);cmr_pattern_destroy(pattern);
    if(failure<=0)a[5].integer=-1;
    return cmr_normal_failure(context,result,&a[4],failure?failure:CMR_CONTRACT);
}
static int cmr_match_call(cm_host_context *context,cm_host_value *a,cm_host_value *result,
                          char *error,size_t cap) {
    cmr_pattern *pattern;const unsigned char *input=NULL;unsigned char *copy=NULL;
    size_t length=0,start=0,bytes,i;int failure=0,rc=PCRE2_ERROR_NOMATCH;int64_t id;
    pcre2_match_context *mcontext=NULL;pcre2_match_data *data=NULL;cmr_match *match=NULL;
    uint32_t options=PCRE2_NO_JIT;PCRE2_SIZE *offsets=NULL;
    result->kind=CM_HOST_HANDLE;result->integer=0;a[5].integer=0;
    pattern=(cmr_pattern *)cm_host_resource_get(context,a[0].integer,cmr_pattern_tag,error,cap);
    if(!pattern){cm_host_set_error(context,EINVAL);return 0;}
    if(pattern->busy)return cmr_normal_failure(context,result,&a[5],CMR_STATE);
    if(!cmr_buffer(&a[1],a[2].integer,CMR_SUBJECT_LIMIT,&input,&length,&failure))
        return cmr_normal_failure(context,result,&a[5],failure);
    if(a[3].integer<0||(uint64_t)a[3].integer>length||a[4].integer<CMR_SEARCH||a[4].integer>CMR_FULL_MATCH||
       (a[4].integer==CMR_FULL_MATCH&&a[3].integer!=0))
        return cmr_normal_failure(context,result,&a[5],CMR_ARGUMENT);
    start=(size_t)a[3].integer;pattern->busy=1;pattern->account.failure=0;
    copy=(unsigned char *)cmr_allocate(pattern->budget,NULL,length+1,&failure);if(!copy)goto done;
    if(length)memcpy(copy,input,length);
    copy[length]=0;
    /* Validate the entire copied subject, including every byte before start.
     * Do not enable PCRE2_NO_UTF_CHECK or PCRE2_MATCH_INVALID_UTF. */
    if(pattern->mode==CMR_UNICODE&&(!cmr_utf8(copy,length)||!cmr_boundary(copy,length,start))){failure=CMR_UTF8;goto done;}
    data=pcre2_match_data_create_from_pattern(pattern->code,pattern->general);
    mcontext=pcre2_match_context_create(pattern->general);
    if(!data||!mcontext){failure=pattern->account.failure?pattern->account.failure:CMR_MEMORY;goto done;}
    if(pcre2_set_match_limit(mcontext,CMR_MATCH_LIMIT)!=0||
       pcre2_set_depth_limit(mcontext,CMR_DEPTH_LIMIT)!=0||
       pcre2_set_heap_limit(mcontext,CMR_HEAP_KIB)!=0){failure=CMR_CONTRACT;goto done;}
    if(a[4].integer!=CMR_SEARCH)options|=PCRE2_ANCHORED;
    if(a[4].integer==CMR_FULL_MATCH)options|=PCRE2_ENDANCHORED;
    rc=pcre2_match(pattern->code,copy,length,start,options,data,mcontext);
    if(pattern->account.failure){failure=pattern->account.failure;goto done;}
    if(rc==0||(rc>0&&(size_t)rc>pattern->groups)){failure=CMR_CONTRACT;goto done;}
    if(rc<0&&rc!=PCRE2_ERROR_NOMATCH){failure=rc;goto done;}
    if(pattern->groups>CMR_CAPTURE_LIMIT+1u||pattern->groups>(SIZE_MAX-sizeof(*match))/sizeof(cmr_span)){
        failure=CMR_CONTRACT;goto done;
    }
    bytes=sizeof(*match)+pattern->groups*sizeof(cmr_span);
    match=(cmr_match *)cmr_allocate(pattern->budget,NULL,bytes,&failure);if(!match)goto done;
    memset(match,0,bytes);match->groups=pattern->groups;match->subject_size=length;
    match->mode=pattern->mode;match->matched=rc>0;
    if(rc>0){
        if(pcre2_get_ovector_count(data)<pattern->groups||(offsets=pcre2_get_ovector_pointer(data))==NULL){failure=CMR_CONTRACT;goto done;}
        /* Pinned pcre2api.html and pcre2_match.c success handling explicitly
         * initialize unused trailing compiled groups to PCRE2_UNSET even
         * when rc is lower. Never inspect entries beyond that inventory,
         * or any ovector entry after NOMATCH. */
        for(i=0;i<pattern->groups;++i){
            PCRE2_SIZE first=offsets[2*i],last=offsets[2*i+1];
            if(first==PCRE2_UNSET||last==PCRE2_UNSET){
                if(first!=PCRE2_UNSET||last!=PCRE2_UNSET||i==0){failure=CMR_CONTRACT;goto done;}
                continue;
            }
            if(first>last||last>length||(pattern->mode==CMR_UNICODE&&
               (!cmr_boundary(copy,length,(size_t)first)||!cmr_boundary(copy,length,(size_t)last)))){
                failure=CMR_CONTRACT;goto done;
            }
            match->spans[i].set=1;match->spans[i].start=(size_t)first;match->spans[i].end=(size_t)last;
        }
        match->subject=copy;copy=NULL;
    }
done:
    /* Match data may retain code/subject pointers and backtracking frames.
     * Release it before either borrowed object; allocator userdata is alive. */
    pcre2_match_data_free(data);pcre2_match_context_free(mcontext);cmr_deallocate(copy);
    pattern->busy=0;
    if(failure){if(match)cmr_match_destroy(match);return cmr_normal_failure(context,result,&a[5],failure);}
    if(!match)return cmr_normal_failure(context,result,&a[5],CMR_CONTRACT);
    id=cm_host_resource_add(context,cmr_match_tag,match,cmr_match_destroy,error,cap);
    if(!id){cmr_match_destroy(match);a[5].integer=CMR_QUOTA;cm_host_set_error(context,ENOSPC);return 0;}
    result->integer=id;cm_host_set_error(context,0);return 1;
}
#endif

int cm_regex_call(cm_host_context *context,const char *operation,cm_host_value *a,
                  cm_host_value *result,char *error,size_t capacity) {
    if(!operation)return cmr_bad(context,error,capacity,EINVAL,"missing regex operation");
    if(!strcmp(operation,"available")){
#if defined(CMOTIVE_HAVE_REGEX) && CMOTIVE_HAVE_REGEX
        return cmr_integer(result,cmr_provider_ready());
#else
        return cmr_integer(result,0);
#endif
    }
    if(!strcmp(operation,"version")||!strcmp(operation,"unicode_version")){
#if defined(CMOTIVE_HAVE_REGEX) && CMOTIVE_HAVE_REGEX
        if(cmr_provider_ready()){
            const char *version=!strcmp(operation,"version")?"10.49":"17.0.0";
            return cm_host_return_string(result,version,strlen(version),error,capacity);
        }
#endif
        return cm_host_return_string(result,"unavailable",11,error,capacity);
    }
    if(!strcmp(operation,"error_text")){
        const char *message=cmr_error_label(a[0].integer);
        if(message)return cm_host_return_string(result,message,strlen(message),error,capacity);
#if defined(CMOTIVE_HAVE_REGEX) && CMOTIVE_HAVE_REGEX
        if(cmr_provider_ready()&&a[0].integer>=INT_MIN&&a[0].integer<=INT_MAX){
            PCRE2_UCHAR buffer[256];int n=pcre2_get_error_message((int)a[0].integer,buffer,sizeof(buffer));
            if(n>=0&&(size_t)n<sizeof(buffer)&&buffer[n]==0)
                return cm_host_return_string(result,(const char *)buffer,(size_t)n,error,capacity);
        }
#endif
        return cm_host_return_string(result,"unknown regex error code",24,error,capacity);
    }
#if defined(CMOTIVE_HAVE_REGEX) && CMOTIVE_HAVE_REGEX
    if(!cmr_provider_ready())return cmr_bad(context,error,capacity,ENOSYS,"regex requires the pinned private PCRE2 profile");
    if(!strcmp(operation,"compile"))return cmr_compile_call(context,a,result,error,capacity);
    if(!strcmp(operation,"match"))return cmr_match_call(context,a,result,error,capacity);
    if(!strcmp(operation,"pattern_close")||!strcmp(operation,"match_close")){
        int pattern=!strcmp(operation,"pattern_close");
        if(pattern&&a[0].integer){
            cmr_pattern *owner=(cmr_pattern *)cm_host_resource_get(context,a[0].integer,cmr_pattern_tag,error,capacity);
            if(!owner){cm_host_set_error(context,EINVAL);return 0;}
            if(owner->busy)return cmr_bad(context,error,capacity,EBUSY,"regex pattern is in use");
        }
        if(!cm_host_resource_close(context,a[0].integer,pattern?cmr_pattern_tag:cmr_match_tag,error,capacity)){
            cm_host_set_error(context,EINVAL);return 0;
        }
        cm_host_set_error(context,0);return cmr_integer(result,1);
    }
    if(!strncmp(operation,"pattern_",8)){
        cmr_pattern *owner=(cmr_pattern *)cm_host_resource_get(context,a[0].integer,cmr_pattern_tag,error,capacity);
        if(!owner){cm_host_set_error(context,EINVAL);return 0;}
        if(!strcmp(operation,"pattern_mode"))return cmr_integer(result,owner->mode);
        if(!strcmp(operation,"pattern_flags"))return cmr_integer(result,owner->flags);
        if(!strcmp(operation,"pattern_group_count"))return cmr_integer(result,(int64_t)owner->groups);
    }else if(!strncmp(operation,"match_",6)){
        cmr_match *owner=(cmr_match *)cm_host_resource_get(context,a[0].integer,cmr_match_tag,error,capacity);
        cmr_span *span;size_t length;
        if(!owner){cm_host_set_error(context,EINVAL);return 0;}
        if(!strcmp(operation,"match_matched"))return cmr_integer(result,owner->matched);
        if(!strcmp(operation,"match_group_count"))return cmr_integer(result,(int64_t)owner->groups);
        if(a[1].integer<0||(uint64_t)a[1].integer>=owner->groups)
            return cmr_bad(context,error,capacity,EINVAL,"regex group index is outside the compiled inventory");
        span=&owner->spans[(size_t)a[1].integer];length=span->set?span->end-span->start:0;
        if(!strcmp(operation,"match_group_matched"))return cmr_integer(result,span->set);
        if(!strcmp(operation,"match_start"))return cmr_integer(result,span->set?(int64_t)span->start:-1);
        if(!strcmp(operation,"match_end"))return cmr_integer(result,span->set?(int64_t)span->end:-1);
        if(!strcmp(operation,"match_bytes"))return cmr_integer(result,span->set?(int64_t)length:-1);
        if(!strcmp(operation,"match_copy")){
            cm_host_value *destination=&a[2];int64_t count=a[3].integer;
            if(destination->kind!=CM_HOST_BYTES||destination->capacity>CM_HOST_MAX_BUFFER||
               destination->size>destination->capacity||(!destination->data&&destination->capacity)||
               count<0||(uint64_t)count>destination->capacity)
                return cmr_bad(context,error,capacity,EINVAL,"regex copy destination has invalid bounds");
            if(!span->set)return cmr_integer(result,-1);
            if((uint64_t)count<length)return cmr_bad(context,error,capacity,ENOBUFS,"regex capture destination is too small; no bytes were written");
            if(length)memcpy(destination->data,owner->subject+span->start,length);
            destination->size=length;cm_host_set_error(context,0);return cmr_integer(result,(int64_t)length);
        }
    }
    return cmr_bad(context,error,capacity,EINVAL,"unsupported managed regex operation");
#else
    (void)a;return cmr_bad(context,error,capacity,ENOSYS,"regex services require the external regex dependency profile");
#endif
}
