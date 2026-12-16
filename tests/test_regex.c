/* UNEXECUTED candidate contracts. Boost Software License 1.0.
 * This TU intentionally includes the adapter for private allocator/lifetime
 * assertions. Do NOT also link a separately compiled host_regex.c here.
 * External PCRE2 remains a separately built, uninstrumented provider in the
 * proposed ASan/UBSan profile. No leak-detector substitution is implied. */
#include "../src/host_regex.c"
#include <pthread.h>
#include <stdio.h>

static unsigned checks;
static char error[512];
#define CHECK(x) do { ++checks; if(!(x)) { \
    fprintf(stderr,"regex check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,error); \
    exit(1); } } while(0)

static cm_host_value integer(int64_t n) {
    cm_host_value value={0};value.kind=CM_HOST_INTEGER;value.integer=n;return value;
}
static cm_host_value handle(int64_t n) {
    cm_host_value value=integer(n);value.kind=CM_HOST_HANDLE;return value;
}
static cm_host_value output_cell(void) {
    cm_host_value value=integer(12345);value.kind=CM_HOST_INTEGER_REF;return value;
}
static cm_host_value buffer(void *bytes,size_t count) {
    cm_host_value value={0};value.kind=CM_HOST_BYTES;value.data=bytes;
    value.size=value.capacity=count;return value;
}
static int invoke(cm_host_context *context,const char *name,cm_host_value *args,
                  size_t count,cm_host_value *result) {
    char full[128];error[0]=0;
    snprintf(full,sizeof(full),"cmotive_sys_regex_%s",name);
    return cm_host_call(context,full,args,count,result,error,sizeof(error));
}
static cm_host_value call(cm_host_context *context,const char *name,
                          cm_host_value *args,size_t count) {
    cm_host_value result={0};CHECK(invoke(context,name,args,count,&result));return result;
}
static int64_t number(cm_host_context *context,const char *name,
                       cm_host_value *args,size_t count) {
    cm_host_value result=call(context,name,args,count);int64_t n=result.integer;
    CHECK(result.kind==CM_HOST_INTEGER||result.kind==CM_HOST_HANDLE);
    cm_host_value_clear(&result);return n;
}
static void expect_string(cm_host_context *context,const char *name,
                           cm_host_value *args,size_t count,const char *expected) {
    cm_host_value result=call(context,name,args,count);
    CHECK(result.kind==CM_HOST_STRING&&result.data&&result.owned);
    CHECK(result.size==strlen(expected)&&!strcmp((char *)result.data,expected));
    cm_host_value_clear(&result);
}
static void rejected(cm_host_context *context,const char *name,
                      cm_host_value *args,size_t count,const char *reason) {
    cm_host_value result={0};int accepted=invoke(context,name,args,count,&result);
    CHECK(!accepted&&error[0]&&(!reason||strstr(error,reason)));
    CHECK(!result.data);cm_host_value_clear(&result);
}
static cm_host_context *new_context(void) {
    cm_host_context *context=cm_host_create(NULL,NULL,NULL);CHECK(context);return context;
}
static void destroy_int(void *object) {free(object);}
static int64_t add_int(cm_host_context *context,const char *tag) {
    int *value=malloc(sizeof(*value));int64_t id;CHECK(value);*value=7;
    id=cm_host_resource_add(context,tag,value,destroy_int,error,sizeof(error));
    CHECK(id>INT32_MAX);return id;
}
static void registry_contract(void) {
    cm_host_context *context=new_context();void *found=(void *)&checks;int64_t first,second;
    CHECK(cm_host_resource_find_unique(context,"test.private",&found,error,sizeof(error))&&found==NULL);
    CHECK(!cm_host_resource_find_unique(NULL,"test.private",&found,error,sizeof(error))&&found==NULL);
    CHECK(!cm_host_resource_find_unique(context,"",&found,error,sizeof(error))&&found==NULL);
    CHECK(!cm_host_resource_find_unique(context,"test.private",NULL,error,sizeof(error)));
    first=add_int(context,"test.private");
    CHECK(cm_host_resource_find_unique(context,"test.private",&found,error,sizeof(error))&&found);
    CHECK(found==cm_host_resource_get(context,first,"test.private",error,sizeof(error)));
    second=add_int(context,"test.private");
    CHECK(!cm_host_resource_find_unique(context,"test.private",&found,error,sizeof(error))&&found==NULL);
    CHECK(cm_host_resource_close(context,second,"test.private",error,sizeof(error)));
    CHECK(cm_host_resource_find_unique(context,"test.private",&found,error,sizeof(error))&&found);
    CHECK(cm_host_resource_close(context,first,"test.private",error,sizeof(error)));
    CHECK(cm_host_resource_find_unique(context,"test.private",&found,error,sizeof(error))&&found==NULL);
    cm_host_destroy(context);
}
static void descriptor_contract(void) {
    static const struct {const char *name,*args;char result;} expected[]={
        {"available","",'i'},{"version","",'s'},{"unicode_version","",'s'},
        {"error_text","i",'s'},{"compile","biiiII",'h'},
        {"pattern_close","h",'i'},{"pattern_mode","h",'i'},
        {"pattern_flags","h",'i'},{"pattern_group_count","h",'i'},
        {"match","hbiiiI",'h'},{"match_close","h",'i'},
        {"match_matched","h",'i'},{"match_group_count","h",'i'},
        {"match_group_matched","hi",'i'},{"match_start","hi",'i'},
        {"match_end","hi",'i'},{"match_bytes","hi",'i'},{"match_copy","hiBi",'i'}
    };
    size_t i,total=0,count;const cm_host_descriptor *all=cm_host_descriptors(&count);
    for(i=0;i<count;++i)if(!strncmp(all[i].name,"cmotive_sys_regex_",18))++total;
    CHECK(total==sizeof(expected)/sizeof(expected[0]));
    for(i=0;i<sizeof(expected)/sizeof(expected[0]);++i){
        char full[128];const cm_host_descriptor *descriptor;
        snprintf(full,sizeof(full),"cmotive_sys_regex_%s",expected[i].name);
        descriptor=cm_host_find(full);CHECK(descriptor);
        CHECK(!strcmp(descriptor->arguments,expected[i].args)&&descriptor->result==expected[i].result);
    }
}

#if defined(CMOTIVE_HAVE_REGEX) && CMOTIVE_HAVE_REGEX
static int64_t one(cm_host_context *context,const char *name,int64_t id) {
    cm_host_value arg=handle(id);return number(context,name,&arg,1);
}
static int64_t group(cm_host_context *context,const char *name,int64_t id,int index) {
    cm_host_value args[2]={handle(id),integer(index)};return number(context,name,args,2);
}
static int64_t compile_result(cm_host_context *context,const void *bytes,size_t count,
                               int mode,int flags,int *code,int64_t *offset) {
    cm_host_value args[6]={buffer((void *)bytes,count),integer((int64_t)count),integer(mode),
                           integer(flags),output_cell(),output_cell()};
    int64_t id=number(context,"compile",args,6);*code=(int)args[4].integer;*offset=args[5].integer;
    CHECK(id==0||id>INT32_MAX);return id;
}
static int64_t compile_ok(cm_host_context *context,const char *pattern,int mode,int flags) {
    int code;int64_t offset,id=compile_result(context,pattern,strlen(pattern),mode,flags,&code,&offset);
    CHECK(id&&code==0&&offset==-1);return id;
}
static int64_t match_result(cm_host_context *context,int64_t pattern,const void *bytes,
                             size_t count,int64_t start,int operation,int *code) {
    cm_host_value args[6]={handle(pattern),buffer((void *)bytes,count),integer((int64_t)count),
                           integer(start),integer(operation),output_cell()};
    int64_t id=number(context,"match",args,6);*code=(int)args[5].integer;return id;
}
static int64_t match_ok(cm_host_context *context,int64_t pattern,const void *bytes,
                         size_t count,int64_t start,int operation,int matched) {
    int code;int64_t id=match_result(context,pattern,bytes,count,start,operation,&code);
    CHECK(id>INT32_MAX&&code==0);CHECK(one(context,"match_matched",id)==matched);return id;
}
static void expect_capture(cm_host_context *context,int64_t match,int index,
                             int64_t start,int64_t end,const void *expected,size_t count) {
    unsigned char destination[64];cm_host_value args[4];size_t i;
    CHECK(count<=sizeof(destination));memset(destination,0xa5,sizeof(destination));
    CHECK(group(context,"match_group_matched",match,index)==(start>=0));
    CHECK(group(context,"match_start",match,index)==start&&group(context,"match_end",match,index)==end);
    CHECK(group(context,"match_bytes",match,index)==(start<0?-1:(int64_t)count));
    args[0]=handle(match);args[1]=integer(index);args[2]=buffer(destination,sizeof(destination));args[3]=integer(count);
    CHECK(number(context,"match_copy",args,4)==(start<0?-1:(int64_t)count));
    if(start>=0){CHECK(args[2].size==count);CHECK(!count||!memcmp(destination,expected,count));}
    else CHECK(args[2].size==sizeof(destination));
    for(i=start<0?0:count;i<sizeof(destination);++i)CHECK(destination[i]==0xa5);
}
static cmr_budget *get_budget(cm_host_context *context) {
    void *object=NULL;CHECK(cm_host_resource_find_unique(context,cmr_budget_tag,&object,error,sizeof(error)));
    CHECK(object);return object;
}
static void provider_profile(void) {
    cm_host_context *context=new_context();cm_host_value arg=integer(CMR_UTF8);
    CHECK(number(context,"available",NULL,0)==1);expect_string(context,"version",NULL,0,"10.49");
    expect_string(context,"unicode_version",NULL,0,"17.0.0");
    expect_string(context,"error_text",&arg,1,cmr_error_label(CMR_UTF8));
    arg=integer(INT64_MAX);expect_string(context,"error_text",&arg,1,"unknown regex error code");
    cm_host_destroy(context);
}
static void compile_policy(void) {
    cm_host_context *context=new_context();int code;int64_t offset,id;size_t i;
    unsigned char invalid[]={0xc0,0xaf};char many[4*129+1],nested[2*129+2];
    const char *contradictions[]={"(*UTF)a","(*UCP)a","\\C"};
    id=compile_result(context,"(",1,0,0,&code,&offset);CHECK(!id&&code>0&&offset>=0&&offset<=1);
    id=compile_result(context,invalid,sizeof(invalid),0,0,&code,&offset);CHECK(!id&&code==CMR_UTF8&&offset==-1);
    for(i=0;i<sizeof(contradictions)/sizeof(contradictions[0]);++i){
        id=compile_result(context,contradictions[i],strlen(contradictions[i]),1,0,&code,&offset);
        CHECK(!id&&code>0);
    }
    id=compile_result(context,"\\C",2,0,0,&code,&offset);CHECK(!id&&code>0);
    id=compile_result(context,"(*CR)a",6,0,0,&code,&offset);CHECK(!id&&code==CMR_PROFILE);
    id=compile_result(context,"(*BSR_UNICODE)\\R",16,0,0,&code,&offset);CHECK(!id&&code==CMR_PROFILE);
    id=compile_result(context,"a",1,2,0,&code,&offset);CHECK(!id&&code==CMR_ARGUMENT);
    id=compile_result(context,"a",1,0,16,&code,&offset);CHECK(!id&&code==CMR_ARGUMENT);
    id=compile_result(context,"a",1,0,-1,&code,&offset);CHECK(!id&&code==CMR_ARGUMENT);
    for(i=0;i<129;++i){many[2*i]='(';many[2*i+1]=')';nested[i]='(';nested[129+i]=')';}
    many[258]=0;nested[258]=0;
    id=compile_result(context,many,258,0,0,&code,&offset);CHECK(!id&&code==CMR_CAPTURES);
    id=compile_result(context,nested,258,0,0,&code,&offset);CHECK(!id&&code>0);
    {unsigned char *large=malloc(CMR_PATTERN_LIMIT+1u);CHECK(large);memset(large,'a',CMR_PATTERN_LIMIT+1u);
     id=compile_result(context,large,CMR_PATTERN_LIMIT+1u,0,0,&code,&offset);CHECK(!id&&code==CMR_QUOTA);free(large);}
    id=compile_ok(context,"a",0,15);CHECK(one(context,"pattern_flags",id)==15);
    CHECK(one(context,"pattern_mode",id)==0&&one(context,"pattern_group_count",id)==1);
    CHECK(one(context,"pattern_close",id)==1);
    CHECK(get_budget(context)->used==sizeof(cmr_budget)&&get_budget(context)->references==1);
    cm_host_destroy(context);
}
static void unicode_and_binary(void) {
    cm_host_context *context=new_context();int code;int64_t offset,pattern,match;unsigned char invalid[]={0x80,'a'};
    unsigned char all[256];unsigned i;const unsigned char subject[]={0xc3,0xa9,0,0xf0,0x9f,0x98,0x80};
    pattern=compile_ok(context,"(.)\\x{0}(.)",0,0);
    match=match_ok(context,pattern,subject,sizeof(subject),0,CMR_FULL_MATCH,1);
    expect_capture(context,match,1,0,2,subject,2);expect_capture(context,match,2,3,7,subject+3,4);
    CHECK(one(context,"match_close",match)==1);CHECK(one(context,"pattern_close",pattern)==1);
    pattern=compile_ok(context,"a",0,0);
    CHECK(!match_result(context,pattern,invalid,2,1,CMR_SEARCH,&code)&&code==CMR_UTF8);
    CHECK(!match_result(context,pattern,subject,sizeof(subject),1,CMR_SEARCH,&code)&&code==CMR_UTF8);
    CHECK(!match_result(context,pattern,subject,sizeof(subject),-1,CMR_SEARCH,&code)&&code==CMR_ARGUMENT);
    CHECK(!match_result(context,pattern,subject,sizeof(subject),8,CMR_SEARCH,&code)&&code==CMR_ARGUMENT);
    CHECK(!match_result(context,pattern,subject,sizeof(subject),1,CMR_FULL_MATCH,&code)&&code==CMR_ARGUMENT);
    CHECK(one(context,"pattern_close",pattern)==1);
    for(i=0;i<256;++i)all[i]=(unsigned char)i;
    pattern=compile_ok(context,"(.+)",1,4);match=match_ok(context,pattern,all,sizeof(all),0,CMR_FULL_MATCH,1);
    CHECK(group(context,"match_bytes",match,1)==256);CHECK(one(context,"match_close",match)==1);
    CHECK(one(context,"pattern_close",pattern)==1);
    pattern=compile_result(context,subject,sizeof(subject),0,0,&code,&offset);CHECK(pattern&&code==0);
    match=match_ok(context,pattern,subject,sizeof(subject),0,CMR_FULL_MATCH,1);
    CHECK(one(context,"match_close",match)==1);CHECK(one(context,"pattern_close",pattern)==1);
    {const unsigned char malformed[][4]={{0xc0,0xaf,0,0},{0xed,0xa0,0x80,0},{0xf4,0x90,0x80,0x80},
                                      {0xf0,0x9f,0,0},{0xe2,0x28,0xa1,0}};
     const size_t sizes[]={2,3,4,2,3};
     for(i=0;i<5;++i){CHECK(!compile_result(context,malformed[i],sizes[i],0,0,&code,&offset)&&code==CMR_UTF8);}}
    cm_host_destroy(context);
}
static void capture_snapshot(void) {
    cm_host_context *context=new_context();int64_t pattern,first,second;char subject[]="b";
    pattern=compile_ok(context,"(a)?()(b)(c)?",0,0);
    first=match_ok(context,pattern,subject,1,0,CMR_FULL_MATCH,1);subject[0]='x';
    second=match_ok(context,pattern,"z",1,0,CMR_SEARCH,0);
    CHECK(one(context,"match_group_count",first)==5&&one(context,"match_group_count",second)==5);
    CHECK(one(context,"pattern_close",pattern)==1);
    expect_capture(context,first,0,0,1,"b",1);expect_capture(context,first,1,-1,-1,NULL,0);
    expect_capture(context,first,2,0,0,"",0);expect_capture(context,first,3,0,1,"b",1);
    expect_capture(context,first,4,-1,-1,NULL,0);expect_capture(context,second,0,-1,-1,NULL,0);
    CHECK(one(context,"match_close",first)==1&&one(context,"match_close",second)==1);
    pattern=compile_ok(context,"(abc)(x(yz)?)?",0,0);
    first=match_ok(context,pattern,"abc",3,0,CMR_FULL_MATCH,1);
    CHECK(one(context,"match_group_count",first)==4);
    expect_capture(context,first,1,0,3,"abc",3);
    expect_capture(context,first,2,-1,-1,NULL,0);expect_capture(context,first,3,-1,-1,NULL,0);
    CHECK(one(context,"match_close",first)==1&&one(context,"pattern_close",pattern)==1);
    CHECK(get_budget(context)->used==sizeof(cmr_budget));cm_host_destroy(context);
}
static void search_shapes(void) {
    cm_host_context *context=new_context();int64_t pattern,match;int op;
    pattern=compile_ok(context,"b",0,0);
    for(op=0;op<3;++op){match=match_ok(context,pattern,"ab",2,0,op,op==CMR_SEARCH);
        if(op==CMR_SEARCH)expect_capture(context,match,0,1,2,"b",1);
        CHECK(one(context,"match_close",match)==1);}
    match=match_ok(context,pattern,"ab",2,1,CMR_MATCH_AT,1);CHECK(one(context,"match_close",match)==1);
    CHECK(one(context,"pattern_close",pattern)==1);
    pattern=compile_ok(context,"",0,0);match=match_ok(context,pattern,NULL,0,0,CMR_FULL_MATCH,1);
    expect_capture(context,match,0,0,0,"",0);CHECK(one(context,"match_close",match)==1);
    CHECK(one(context,"pattern_close",pattern)==1);
    pattern=compile_ok(context,"a\\Kb",0,0);match=match_ok(context,pattern,"ab",2,0,CMR_FULL_MATCH,1);
    expect_capture(context,match,0,1,2,"b",1);CHECK(one(context,"match_close",match)==1);
    CHECK(one(context,"pattern_close",pattern)==1);
    pattern=compile_ok(context,"\\R",0,0);match=match_ok(context,pattern,"\v",1,0,CMR_FULL_MATCH,0);
    CHECK(one(context,"match_close",match)==1);match=match_ok(context,pattern,"\r\n",2,0,CMR_FULL_MATCH,1);
    CHECK(one(context,"match_close",match)==1);CHECK(one(context,"pattern_close",pattern)==1);
    cm_host_destroy(context);
}
static void copy_transaction(void) {
    cm_host_context *context=new_context();int64_t pattern=compile_ok(context,"(abc)",0,0);
    int64_t match=match_ok(context,pattern,"abc",3,0,CMR_FULL_MATCH,1);unsigned char out[5];cm_host_value a[4];
    memset(out,0xa5,sizeof(out));a[0]=handle(match);a[1]=integer(1);a[2]=buffer(out,sizeof(out));a[3]=integer(2);
    rejected(context,"match_copy",a,4,"too small");CHECK(a[2].size==sizeof(out));
    CHECK(out[0]==0xa5&&out[1]==0xa5&&out[2]==0xa5&&out[3]==0xa5&&out[4]==0xa5);
    a[3]=integer(6);rejected(context,"match_copy",a,4,"bounds");a[3]=integer(-1);
    rejected(context,"match_copy",a,4,"bounds");a[3]=integer(3);
    CHECK(number(context,"match_copy",a,4)==3&&!memcmp(out,"abc",3)&&out[3]==0xa5);
    a[1]=integer(2);rejected(context,"match_copy",a,4,"group index");
    CHECK(one(context,"match_close",match)==1);CHECK(one(context,"pattern_close",pattern)==1);
    cm_host_destroy(context);
}
static void provider_limits(void) {
    static const struct {const char *pattern;int code;} cases[]={
        {"(*NO_START_OPT)(*NO_AUTO_POSSESS)(*LIMIT_MATCH=1)(a+)+$",PCRE2_ERROR_MATCHLIMIT},
        {"(*NO_START_OPT)(*LIMIT_DEPTH=1)(a)",PCRE2_ERROR_DEPTHLIMIT},
        {"(*NO_START_OPT)(*LIMIT_HEAP=0)(a)",PCRE2_ERROR_HEAPLIMIT}
    };
    cm_host_context *context=new_context();size_t i;int code;int64_t pattern;
    for(i=0;i<sizeof(cases)/sizeof(cases[0]);++i){
        pattern=compile_ok(context,cases[i].pattern,0,0);
        CHECK(!match_result(context,pattern,"a",1,0,CMR_FULL_MATCH,&code)&&code==cases[i].code);
        CHECK(one(context,"pattern_close",pattern)==1);CHECK(get_budget(context)->used==sizeof(cmr_budget));
    }
    /* Independent lower provider limits prove error propagation, not that
     * every production ceiling is reached by these deliberately tiny cases.
     * The fixed adapter ceiling values require later workload qualification. */
    cm_host_destroy(context);
}
static void quota_accounting(void) {
    cm_host_context *context=new_context();cmr_budget *budget;cmr_account account;
    void *block,*large;int failure=0;size_t before;
    budget=cmr_context_budget(context,error,sizeof(error));CHECK(budget);
    CHECK(budget->used==sizeof(*budget)&&budget->references==1);
    memset(&account,0,sizeof(account));account.budget=budget;before=budget->used;
    block=cmr_allocate(budget,&account,0,&failure);CHECK(block&&failure==0&&account.used>0);
    CHECK(budget->used==before+account.used&&budget->references==2);
    CHECK((uintptr_t)block%_Alignof(max_align_t)==0);cmr_deallocate(block);
    CHECK(account.used==0&&budget->used==before&&budget->references==1);
    block=cmr_allocate(budget,&account,SIZE_MAX,&failure);CHECK(!block&&failure==CMR_QUOTA);
    failure=0;block=cmr_allocate(budget,&account,CMR_PROVIDER_LIMIT,&failure);CHECK(!block&&failure==CMR_QUOTA);
    CHECK(account.used==0&&budget->used==before);
    failure=0;large=cmr_allocate(budget,NULL,CMR_CONTEXT_LIMIT-before-sizeof(cmr_block),&failure);
    CHECK(large&&budget->used==CMR_CONTEXT_LIMIT);
    block=cmr_allocate(budget,NULL,1,&failure);CHECK(!block&&failure==CMR_QUOTA);
    cmr_deallocate(large);CHECK(budget->used==before&&budget->references==1);
    cm_host_destroy(context);
}
static void quota_exhaustion(void) {
    cm_host_context *context=new_context();int64_t pattern=compile_ok(context,".*",1,4),ids[40];
    unsigned char *subject=malloc(CMR_SUBJECT_LIMIT);size_t count=0,i;int code=0;cmr_budget *budget=get_budget(context);
    CHECK(subject);memset(subject,0x61,CMR_SUBJECT_LIMIT);
    for(;count<40;++count){ids[count]=match_result(context,pattern,subject,CMR_SUBJECT_LIMIT,0,CMR_FULL_MATCH,&code);
        if(!ids[count])break;
        CHECK(code==0&&budget->used<=CMR_CONTEXT_LIMIT);
    }
    CHECK(count>0&&count<40&&code==CMR_QUOTA);
    for(i=0;i<count;++i)CHECK(one(context,"match_close",ids[i])==1);
    CHECK(one(context,"pattern_close",pattern)==1);free(subject);
    CHECK(budget->used==sizeof(*budget)&&budget->references==1);
    pattern=compile_ok(context,"a",0,0);CHECK(one(context,"pattern_close",pattern)==1);
    cm_host_destroy(context);
}
static void lifetime_teardown(void) {
    cm_host_context *context=new_context();int64_t pattern=compile_ok(context,"(a+)",0,0);
    int64_t snapshot=match_ok(context,pattern,"aaa",3,0,CMR_FULL_MATCH,1);cmr_budget *budget=get_budget(context);
    cmr_pattern *owner=cm_host_resource_get(context,pattern,cmr_pattern_tag,error,sizeof(error));
    pcre2_match_data *late;size_t before;int code;int64_t offset;
    CHECK(owner);before=budget->used;
    late=pcre2_match_data_create_from_pattern(owner->code,owner->general);CHECK(late&&budget->used>before);
    pcre2_match_data_free(late);CHECK(budget->used==before);
    CHECK(!compile_result(context,"(",1,0,0,&code,&offset)&&code>0&&budget->used==before);
    CHECK(one(context,"pattern_close",pattern)==1);expect_capture(context,snapshot,1,0,3,"aaa",3);
    /* Registry teardown visits the earlier singleton slot first. Snapshot
     * allocations retain it independently; sanitizers must catch any UAF. */
    cm_host_destroy(context);
    context=new_context();pattern=compile_ok(context,"a",0,0);
    snapshot=match_ok(context,pattern,"a",1,0,CMR_FULL_MATCH,1);(void)snapshot;
    cm_host_destroy(context); /* live pattern + result, no explicit Close */
}
static void handle_contract(void) {
    cm_host_context *first=new_context(),*second=new_context();cm_host_value arg,args[6];
    int64_t p=compile_ok(first,"a",0,0),q=compile_ok(second,"b",0,0),m;
    int *extra;int64_t ids[CM_HOST_MAX_HANDLES];size_t count=0,i;int code;int64_t offset;
    cmr_pattern *owner=cm_host_resource_get(first,p,cmr_pattern_tag,error,sizeof(error));
    CHECK(owner);owner->busy=1;
    CHECK(!match_result(first,p,"a",1,0,CMR_FULL_MATCH,&code)&&code==CMR_STATE);
    arg=handle(p);rejected(first,"pattern_close",&arg,1,"in use");owner->busy=0;
    CHECK(p!=q);arg=handle(p);rejected(second,"pattern_mode",&arg,1,"closed");
    m=match_ok(first,p,"a",1,0,CMR_FULL_MATCH,1);arg=handle(m);
    rejected(first,"pattern_mode",&arg,1,"wrong type");
    CHECK(one(first,"match_close",m)==1);rejected(first,"match_matched",&arg,1,"closed");
    arg=integer(p);rejected(first,"pattern_mode",&arg,1,"incorrect type");
    arg=handle(p);rejected(first,"pattern_mode",&arg,0,"argument count");
    CHECK(one(first,"pattern_close",p)==1);rejected(first,"pattern_mode",&arg,1,"closed");
    CHECK(one(first,"pattern_close",0)==1&&one(first,"match_close",0)==1);
    cm_host_destroy(first);cm_host_destroy(second);
    first=new_context();CHECK(cmr_context_budget(first,error,sizeof(error)));
    for(i=0;i<CM_HOST_MAX_HANDLES-1u;++i){ids[count++]=add_int(first,"test.fill");}
    extra=malloc(sizeof(*extra));CHECK(extra);
    CHECK(!cm_host_resource_add(first,"test.fill",extra,destroy_int,error,sizeof(error)));free(extra);
    args[0]=buffer((void *)"a",1);args[1]=integer(1);args[2]=integer(0);args[3]=integer(0);
    args[4]=output_cell();args[5]=output_cell();rejected(first,"compile",args,6,"limit");
    CHECK(get_budget(first)->used==sizeof(cmr_budget));
    CHECK(cm_host_resource_close(first,ids[--count],"test.fill",error,sizeof(error)));
    p=compile_result(first,"a",1,0,0,&code,&offset);CHECK(p&&code==0);
    CHECK(one(first,"pattern_close",p)==1);cm_host_destroy(first);
}
typedef struct thread_case {int success;} thread_case;
static void *separate_context_worker(void *opaque) {
    thread_case *task=opaque;cm_host_context *context=cm_host_create(NULL,NULL,NULL);
    char diagnostic[256]={0};cm_host_value r={0},a[6];int64_t pattern=0,match=0;int i;
    task->success=0;if(!context)return NULL;
    a[0]=buffer((void *)"(a)",3);a[1]=integer(3);a[2]=integer(0);a[3]=integer(0);a[4]=output_cell();a[5]=output_cell();
    if(!cm_regex_call(context,"compile",a,&r,diagnostic,sizeof(diagnostic))||!r.integer||a[4].integer)goto done;
    pattern=r.integer;
    for(i=0;i<16;++i){
        a[0]=handle(pattern);a[1]=buffer((void *)"a",1);a[2]=integer(1);a[3]=integer(0);a[4]=integer(2);a[5]=output_cell();
        if(!cm_regex_call(context,"match",a,&r,diagnostic,sizeof(diagnostic))||!r.integer||a[5].integer)goto done;
        match=r.integer;a[0]=handle(match);
        if(!cm_regex_call(context,"match_matched",a,&r,diagnostic,sizeof(diagnostic))||r.integer!=1)goto done;
        if(!cm_regex_call(context,"match_close",a,&r,diagnostic,sizeof(diagnostic)))goto done;
        match=0;
    }
    task->success=1;
done:
    cm_host_destroy(context);return NULL;
}
static void parallel_contexts(void) {
    pthread_t threads[4];thread_case tasks[4]={{0},{0},{0},{0}};size_t i;
    for(i=0;i<4;++i)CHECK(pthread_create(&threads[i],NULL,separate_context_worker,&tasks[i])==0);
    for(i=0;i<4;++i){CHECK(pthread_join(threads[i],NULL)==0);CHECK(tasks[i].success);}
}
#else
static void disabled_profile(void) {
    cm_host_context *context=new_context();cm_host_value args[6],arg=integer(CMR_UTF8);size_t i,count;
    const cm_host_descriptor *all=cm_host_descriptors(&count);
    CHECK(number(context,"available",NULL,0)==0);expect_string(context,"version",NULL,0,"unavailable");
    expect_string(context,"unicode_version",NULL,0,"unavailable");
    expect_string(context,"error_text",&arg,1,cmr_error_label(CMR_UTF8));
    /* Every declared operational entry must fail explicitly, not silently
     * return a successful zero handle. Type-valid arguments reach the stub. */
    for(i=0;i<count;++i){size_t j;const char *suffix;
        if(strncmp(all[i].name,"cmotive_sys_regex_",18))continue;
        suffix=all[i].name+18;
        if(!strcmp(suffix,"available")||!strcmp(suffix,"version")||
           !strcmp(suffix,"unicode_version")||!strcmp(suffix,"error_text"))continue;
        for(j=0;j<strlen(all[i].arguments);++j){char kind=all[i].arguments[j];
            args[j]=(kind=='h')?handle(0):(kind=='I')?output_cell():
                    (kind=='b'||kind=='B')?buffer(NULL,0):integer(0);
        }
        rejected(context,suffix,args,strlen(all[i].arguments),"external regex dependency profile");
    }
    cm_host_destroy(context);
}
#endif

static void run_group(const char *name,void (*run)(void)) {
    unsigned before=checks;run();printf("regex group %s: %u checks passed\n",name,checks-before);
}
int main(void) {
    run_group("registry_contract",registry_contract);run_group("descriptor_contract",descriptor_contract);
#if defined(CMOTIVE_HAVE_REGEX) && CMOTIVE_HAVE_REGEX
    run_group("provider_profile",provider_profile);run_group("compile_policy",compile_policy);
    run_group("unicode_and_binary",unicode_and_binary);run_group("capture_snapshot",capture_snapshot);
    run_group("search_shapes",search_shapes);run_group("copy_transaction",copy_transaction);
    run_group("provider_limits",provider_limits);run_group("quota_accounting",quota_accounting);
    run_group("quota_exhaustion",quota_exhaustion);run_group("lifetime_teardown",lifetime_teardown);
    run_group("handle_contract",handle_contract);run_group("parallel_contexts",parallel_contexts);
#else
    run_group("disabled_profile",disabled_profile);
#endif
    printf("regex native: %u checks passed\n",checks);return 0;
}
