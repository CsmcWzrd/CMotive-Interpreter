/* Managed web utility contracts and resource ownership. Boost 1.0. */
#include "host_extensions.h"
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned checks;
static char error[512];
#define CHECK(x) do {++checks;if(!(x)){fprintf(stderr,"web check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,error);exit(1);}} while(0)

static cm_host_value integer(int64_t value) {cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=value;return v;}
static cm_host_value handle(int64_t value) {cm_host_value v=integer(value);v.kind=CM_HOST_HANDLE;return v;}
static cm_host_value text(const char *value) {
    cm_host_value v={0};v.kind=CM_HOST_STRING;v.data=(unsigned char *)value;
    v.size=value?strlen(value):0;v.capacity=value?v.size+1:0;return v;
}
static int invoke(cm_host_context *context,const char *name,cm_host_value *arguments,
                   size_t count,cm_host_value *result) {
    error[0]=0;
#ifdef CM_WEB_TEST_DIRECT
    (void)count;
    return cm_web_call(context,name,arguments,result,error,sizeof(error));
#else
    char operation[128];
    snprintf(operation,sizeof(operation),"cmotive_sys_web_%s",name);
    return cm_host_call(context,operation,arguments,count,result,error,sizeof(error));
#endif
}
static cm_host_value call(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count) {
    cm_host_value result={0};CHECK(invoke(context,name,arguments,count,&result));return result;
}
static int64_t number(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count) {
    cm_host_value result=call(context,name,arguments,count);int64_t value=result.integer;
    CHECK(result.kind==CM_HOST_INTEGER || result.kind==CM_HOST_HANDLE);cm_host_value_clear(&result);return value;
}
static void rejected(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count) {
    cm_host_value result={0};int ok=invoke(context,name,arguments,count,&result);
    if(ok) snprintf(error,sizeof(error),"unexpected success: %s (check %u)",name,checks+1);
    CHECK(!ok);CHECK(error[0]);
    CHECK(!result.data);cm_host_value_clear(&result);
}
static void expect(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count,const char *expected) {
    cm_host_value result=call(context,name,arguments,count);
    CHECK(result.kind==CM_HOST_STRING);
    if (expected) {
        CHECK(result.data && result.size==strlen(expected) && result.capacity==result.size+1);
        CHECK(!strcmp((const char *)result.data,expected));CHECK(result.owned && !result.managed_owned);
    } else CHECK(!result.data && !result.owned);
    cm_host_value_clear(&result);
}

static void codec_tests(cm_host_context *context) {
    cm_host_value a[8],encoded,decoded;
    size_t i,mode;
    static const char *inputs[]={"","abcXYZ012-._~","a b+c/d","M\xc3\xbcnchen","\xe2\x82\xac\xf0\x9f\x98\x80"};
    static const char *component[]={"","abcXYZ012-._~","a%20b%2Bc%2Fd","M%C3%BCnchen","%E2%82%AC%F0%9F%98%80"};
    static const char *form[]={"","abcXYZ012-._~","a+b%2Bc%2Fd","M%C3%BCnchen","%E2%82%AC%F0%9F%98%80"};
    static const char *bad[]={"%","%0","%Q0","%0Q","%00","prefix%00suffix","%80","%C0%AF","%E0%80%80","%ED%A0%80","%F0%80%80%80","%F4%90%80%80","%FF","%C2","%E2%82","%F0%90%80"};
    static const unsigned char malformed[][5]={{0xc0,0xaf,0},{0x80,0},{0xed,0xa0,0x80,0},{0xf4,0x90,0x80,0x80,0},{0xe2,0x82,0}};
    for(i=0;i<sizeof(inputs)/sizeof(inputs[0]);++i) {
        a[0]=text(inputs[i]);expect(context,"url_encode",a,1,component[i]);expect(context,"form_encode",a,1,form[i]);
        a[0]=text(component[i]);expect(context,"url_decode",a,1,inputs[i]);
        a[0]=text(form[i]);expect(context,"form_decode",a,1,inputs[i]);
    }
    a[0]=text("a+b%2bc");expect(context,"url_decode",a,1,"a+b+c");expect(context,"form_decode",a,1,"a b+c");
    a[0]=text("%252F");expect(context,"url_decode",a,1,"%2F");
    a[0]=text("\n\t");expect(context,"url_encode",a,1,"%0A%09");
    for(i=0;i<sizeof(bad)/sizeof(bad[0]);++i) {
        a[0]=text(bad[i]);rejected(context,"url_decode",a,1);rejected(context,"form_decode",a,1);
    }
    for(i=0;i<sizeof(malformed)/sizeof(malformed[0]);++i) {
        a[0]=text((const char *)malformed[i]);rejected(context,"url_encode",a,1);rejected(context,"html_text",a,1);
    }
    a[0]=text(NULL);rejected(context,"url_encode",a,1);
    for(mode=0;mode<2;++mode) for(i=1;i<128;++i) {
        char input[2]={(char)i,0};a[0]=text(input);
        encoded=call(context,mode?"form_encode":"url_encode",a,1);a[0]=encoded;
        decoded=call(context,mode?"form_decode":"url_decode",a,1);
        CHECK(decoded.size==1 && decoded.data[0]==i);cm_host_value_clear(&decoded);cm_host_value_clear(&encoded);
    }
    {
        char *large=(char *)malloc(CM_HOST_MAX_BUFFER);CHECK(large);
        memset(large,'x',CM_HOST_MAX_BUFFER-1);large[CM_HOST_MAX_BUFFER-1]=0;a[0]=text(large);
        encoded=call(context,"url_encode",a,1);CHECK(encoded.size==CM_HOST_MAX_BUFFER-1);cm_host_value_clear(&encoded);
        memset(large,' ',CM_HOST_MAX_BUFFER-1);rejected(context,"url_encode",a,1);
        encoded=call(context,"form_encode",a,1);CHECK(encoded.size==CM_HOST_MAX_BUFFER-1);cm_host_value_clear(&encoded);
        free(large);
    }
}

static void html_tests(cm_host_context *context) {
    cm_host_value a[1];char *large;
    a[0]=text("<&>\"' \xe2\x82\xac");
    expect(context,"html_text",a,1,"&lt;&amp;&gt;\"' \xe2\x82\xac");
    expect(context,"html_attribute",a,1,"&lt;&amp;&gt;&quot;&#x27; \xe2\x82\xac");
    a[0]=text("&amp;");expect(context,"html_text",a,1,"&amp;amp;");
    a[0]=text("");expect(context,"html_attribute",a,1,"");
    large=(char *)malloc(300001);CHECK(large);memset(large,'&',300000);large[300000]=0;a[0]=text(large);
    rejected(context,"html_text",a,1);free(large);
}

static void query_tests(cm_host_context *context) {
    cm_host_value a[8],snapshot;
    int64_t query,other;
    size_t i;
    a[0]=text("tag=one&tag=two&empty=&=blank&flag");a[1]=integer(8);a[2]=integer(1024);
    query=number(context,"query_parse",a,3);CHECK(query>0);a[0]=handle(query);
    CHECK(number(context,"query_count",a,1)==5);a[1]=integer(0);expect(context,"query_name",a,2,"tag");
    snapshot=call(context,"query_value",a,2);CHECK(!strcmp((char *)snapshot.data,"one"));
    snapshot.data[0]='X';expect(context,"query_value",a,2,"one");
    a[1]=integer(3);expect(context,"query_name",a,2,"");expect(context,"query_value",a,2,"blank");
    a[1]=integer(4);expect(context,"query_value",a,2,"");
    a[1]=text("tag");a[2]=integer(0);CHECK(number(context,"query_find",a,3)==0);
    a[2]=integer(1);CHECK(number(context,"query_find",a,3)==1);a[2]=integer(2);CHECK(number(context,"query_find",a,3)==-1);
    a[1]=text("TAG");a[2]=integer(0);CHECK(number(context,"query_find",a,3)==-1);
    expect(context,"query_encode",a,1,"tag=one&tag=two&empty=&=blank&flag=");
    a[1]=integer(-1);rejected(context,"query_value",a,2);a[1]=integer(5);rejected(context,"query_name",a,2);
    a[1]=text("tag");a[2]=integer(-1);rejected(context,"query_find",a,3);a[2]=integer(6);rejected(context,"query_find",a,3);
    a[1]=text("a[b]. c");a[2]=text("x+y /\xe2\x82\xac");CHECK(number(context,"query_add",a,3)==6);
    expect(context,"query_encode",a,1,"tag=one&tag=two&empty=&=blank&flag=&a%5Bb%5D.+c=x%2By+%2F%E2%82%AC");
    CHECK(number(context,"query_close",a,1)==0);rejected(context,"query_count",a,1);rejected(context,"query_close",a,1);
    CHECK(!strcmp((char *)snapshot.data,"Xne"));cm_host_value_clear(&snapshot);
    a[0]=handle(0);CHECK(number(context,"query_close",a,1)==0);
    a[0]=text("a=b=c&&flag&semi=a;b&");a[1]=integer(5);a[2]=integer(100);
    query=number(context,"query_parse",a,3);a[0]=handle(query);
    expect(context,"query_encode",a,1,"a=b%3Dc&flag=&semi=a%3Bb");number(context,"query_close",a,1);
    a[0]=text("");a[1]=integer(1);a[2]=integer(1);query=number(context,"query_parse",a,3);
    a[0]=handle(query);CHECK(number(context,"query_count",a,1)==0);expect(context,"query_encode",a,1,"");
    a[1]=text("a");a[2]=text("");CHECK(number(context,"query_add",a,3)==1);
    a[1]=text("b");rejected(context,"query_add",a,3);CHECK(number(context,"query_count",a,1)==1);
    number(context,"query_close",a,1);
    a[0]=text("a=");a[1]=integer(2);a[2]=integer(2);query=number(context,"query_parse",a,3);
    a[0]=handle(query);a[1]=text("b");a[2]=text("");CHECK(number(context,"query_add",a,3)==2);
    a[1]=text("c");rejected(context,"query_add",a,3);number(context,"query_close",a,1);
    a[0]=text("a=1&");a[1]=integer(1);a[2]=integer(100);rejected(context,"query_parse",a,3);
    a[0]=text("a=1");a[1]=integer(1);a[2]=integer(2);rejected(context,"query_parse",a,3);
    a[0]=text("");a[1]=integer(0);a[2]=integer(100);rejected(context,"query_parse",a,3);
    a[1]=integer(4097);rejected(context,"query_parse",a,3);a[1]=integer(1);a[2]=integer(0);rejected(context,"query_parse",a,3);
    a[2]=integer(CM_HOST_MAX_BUFFER);rejected(context,"query_parse",a,3);
    /* A valid prefix followed by a malformed field must release all staged
     * allocations and consume no handle, including over repeated failures. */
    for(i=0;i<CM_HOST_MAX_HANDLES+1;++i) {
        a[0]=text("a=valid&b=%00");a[1]=integer(2);a[2]=integer(100);rejected(context,"query_parse",a,3);
    }
    query=number(context,"query_new",NULL,0);other=number(context,"headers_new",NULL,0);
    a[0]=handle(other);rejected(context,"query_count",a,1);rejected(context,"query_close",a,1);
    CHECK(number(context,"headers_count",a,1)==0);number(context,"headers_close",a,1);
    a[0]=handle(query);number(context,"query_close",a,1);
    {
        char *large=(char *)malloc(400001);CHECK(large);memset(large,'+',400000);large[400000]=0;
        query=number(context,"query_new",NULL,0);a[0]=handle(query);a[1]=text("");a[2]=text(large);
        CHECK(number(context,"query_add",a,3)==1);rejected(context,"query_encode",a,1);
        CHECK(number(context,"query_count",a,1)==1);number(context,"query_close",a,1);free(large);
    }
}

static void header_tests(cm_host_context *context) {
    cm_host_value a[8],snapshot;int64_t headers;size_t i;
    const char *bad_names[]={"","contains space","colon:","\t","\xe2\x82\xac"};
    char controls[2]={0,0};
    a[0]=text("X-Test_1!#$%&'*+-.^`|~");CHECK(number(context,"header_name_valid",a,1)==1);
    for(i=0;i<sizeof(bad_names)/sizeof(bad_names[0]);++i) {a[0]=text(bad_names[i]);CHECK(number(context,"header_name_valid",a,1)==0);}
    for(i=1;i<32;++i) {controls[0]=(char)i;a[0]=text(controls);CHECK(number(context,"header_value_valid",a,1)==(i==9));}
    controls[0]=127;a[0]=text(controls);CHECK(number(context,"header_value_valid",a,1)==0);
    a[0]=text(" \tM\xc3\xbcnchen ");CHECK(number(context,"header_value_valid",a,1)==1);
    headers=number(context,"headers_new",NULL,0);a[0]=handle(headers);a[1]=text("Set-Cookie");a[2]=text("a=1");
    CHECK(number(context,"headers_add",a,3)==1);a[1]=text("set-cookie");a[2]=text("b=2");CHECK(number(context,"headers_add",a,3)==2);
    a[1]=text("X-Text");a[2]=text("\tvalue ");CHECK(number(context,"headers_add",a,3)==3);
    a[1]=text("SET-COOKIE");a[2]=integer(0);CHECK(number(context,"headers_find",a,3)==0);
    a[2]=integer(1);CHECK(number(context,"headers_find",a,3)==1);a[2]=integer(2);CHECK(number(context,"headers_find",a,3)==-1);
    a[1]=integer(0);expect(context,"headers_name",a,2,"Set-Cookie");snapshot=call(context,"headers_value",a,2);
    expect(context,"headers_encode",a,1,"Set-Cookie: a=1\r\nset-cookie: b=2\r\nX-Text: \tvalue \r\n");
    a[1]=text("Bad Name");a[2]=text("value");rejected(context,"headers_add",a,3);
    a[1]=text("X-Text");a[2]=text("a\rb");rejected(context,"headers_add",a,3);
    a[2]=text("a\nb");rejected(context,"headers_add",a,3);CHECK(number(context,"headers_count",a,1)==3);
    number(context,"headers_close",a,1);CHECK(!strcmp((char *)snapshot.data,"a=1"));cm_host_value_clear(&snapshot);
    rejected(context,"headers_count",a,1);a[0]=handle(0);CHECK(number(context,"headers_close",a,1)==0);
    {
        char value[8194],name[258];cm_host_value result;
        memset(value,'x',8192);value[8192]=0;memset(name,'X',256);name[256]=0;
        a[0]=text(name);CHECK(number(context,"header_name_valid",a,1)==1);name[256]='X';name[257]=0;
        a[0]=text(name);CHECK(number(context,"header_name_valid",a,1)==0);
        headers=number(context,"headers_new",NULL,0);a[0]=handle(headers);a[1]=text("X");a[2]=text(value);
        for(i=0;i<7;++i) CHECK(number(context,"headers_add",a,3)==(int64_t)i+1);
        value[8152]=0;a[2]=text(value);CHECK(number(context,"headers_add",a,3)==8);
        result=call(context,"headers_encode",a,1);CHECK(result.size==65536);cm_host_value_clear(&result);
        a[2]=text("");rejected(context,"headers_add",a,3);CHECK(number(context,"headers_count",a,1)==8);number(context,"headers_close",a,1);
        value[8152]='x';value[8192]='x';value[8193]=0;a[0]=text(value);CHECK(number(context,"header_value_valid",a,1)==0);
    }
    headers=number(context,"headers_new",NULL,0);a[0]=handle(headers);a[1]=text("X");a[2]=text("");
    for(i=0;i<1024;++i) CHECK(number(context,"headers_add",a,3)==(int64_t)i+1);
    rejected(context,"headers_add",a,3);number(context,"headers_close",a,1);
}

static void cookie_tests(cm_host_context *context) {
    cm_host_value a[8];char large[4097];
    a[0]=text("session");a[1]=text("a b+c\xe2\x82\xac");a[2]=text("/");a[3]=text("example.test");
    a[4]=integer(3600);a[5]=integer(1);a[6]=integer(1);a[7]=text("Lax");
    expect(context,"cookie_build",a,8,"session=a%20b%2Bc%E2%82%AC; Path=/; Domain=example.test; Max-Age=3600; Secure; HttpOnly; SameSite=Lax");
    a[0]=text("empty");a[1]=text("");a[2]=text("");a[3]=text("");a[4]=integer(-1);a[5]=integer(0);a[6]=integer(0);a[7]=text("");
    expect(context,"cookie_build",a,8,"empty=");a[4]=integer(0);expect(context,"cookie_build",a,8,"empty=; Max-Age=0");
    a[4]=integer(INT64_MAX);expect(context,"cookie_build",a,8,"empty=; Max-Age=9223372036854775807");
    a[4]=integer(-2);rejected(context,"cookie_build",a,8);a[4]=integer(-1);
    a[7]=text("None");rejected(context,"cookie_build",a,8);a[5]=integer(1);expect(context,"cookie_build",a,8,"empty=; Secure; SameSite=None");
    a[7]=text("none");rejected(context,"cookie_build",a,8);a[7]=text("");a[5]=integer(2);rejected(context,"cookie_build",a,8);a[5]=integer(1);
    a[6]=integer(-1);rejected(context,"cookie_build",a,8);a[6]=integer(0);
    a[2]=text("relative");rejected(context,"cookie_build",a,8);a[2]=text("/space here");rejected(context,"cookie_build",a,8);
    a[2]=text("/a;b");rejected(context,"cookie_build",a,8);a[2]=text("/");
    a[3]=text("-bad.example");rejected(context,"cookie_build",a,8);a[3]=text("a..b");rejected(context,"cookie_build",a,8);
    a[3]=text("example.");rejected(context,"cookie_build",a,8);a[3]=text(".example.test");
    expect(context,"cookie_build",a,8,"empty=; Path=/; Domain=.example.test; Secure");
    a[0]=text("__Host-id");rejected(context,"cookie_build",a,8);a[3]=text("");
    expect(context,"cookie_build",a,8,"__Host-id=; Path=/; Secure");a[5]=integer(0);rejected(context,"cookie_build",a,8);
    a[0]=text("__Secure-id");rejected(context,"cookie_build",a,8);a[5]=integer(1);
    expect(context,"cookie_build",a,8,"__Secure-id=; Path=/; Secure");
    a[0]=text("bad name");rejected(context,"cookie_build",a,8);
    a[0]=text("x");a[2]=text("");a[5]=integer(0);memset(large,'a',4094);large[4094]=0;a[1]=text(large);
    {cm_host_value result=call(context,"cookie_build",a,8);CHECK(result.size==4096);cm_host_value_clear(&result);}
    large[4094]='a';large[4095]=0;a[1]=text(large);rejected(context,"cookie_build",a,8);
}

static void metadata_tests(cm_host_context *context) {
    cm_host_value a[1];int64_t i;
    a[0]=integer(200);expect(context,"status_reason",a,1,"OK");
    a[0]=integer(422);expect(context,"status_reason",a,1,"Unprocessable Content");
    a[0]=integer(599);expect(context,"status_reason",a,1,NULL);
    for(i=100;i<600;++i) {a[0]=integer(i);CHECK(number(context,"status_class",a,1)==i/100);}
    a[0]=integer(99);rejected(context,"status_class",a,1);a[0]=integer(600);rejected(context,"status_reason",a,1);
    a[0]=text("folder/name.JSON");expect(context,"mime_type",a,1,"application/json");
    a[0]=text("C:\\site\\index.HTML");expect(context,"mime_type",a,1,"text/html");
    a[0]=text("a.css/file");expect(context,"mime_type",a,1,"application/octet-stream");
    a[0]=text("file.js?query=1");expect(context,"mime_type",a,1,"application/octet-stream");
    a[0]=text("file.unknown");expect(context,"mime_type",a,1,"application/octet-stream");
    a[0]=text("file.wasm");expect(context,"mime_type",a,1,"application/wasm");
}

static void ownership_tests(void) {
    cm_host_context *context=cm_host_create(NULL,NULL,NULL);cm_host_value a[8];int64_t ids[CM_HOST_MAX_HANDLES];size_t i;
    CHECK(context);
    for(i=0;i<CM_HOST_MAX_HANDLES;++i) ids[i]=number(context,"query_new",NULL,0);
    rejected(context,"query_new",NULL,0);
    a[0]=text("a=1");a[1]=integer(1);a[2]=integer(10);rejected(context,"query_parse",a,3);
    a[0]=handle(ids[0]);number(context,"query_close",a,1);
    CHECK(number(context,"headers_new",NULL,0)>ids[CM_HOST_MAX_HANDLES-1]);
    rejected(context,"query_count",a,1);
    /* Destruction releases unclosed fields; sanitizer builds check this path. */
    cm_host_destroy(context);
}

static void registry_tests(cm_host_context *context) {
#ifndef CM_WEB_TEST_DIRECT
    cm_host_value a[8],result={0};size_t i,n=0;const cm_host_descriptor *descriptors=cm_host_descriptors(&n);
    for(i=0;i<n;++i) if(!strncmp(descriptors[i].name,"cmotive_sys_web_",16)) {
        CHECK(strlen(descriptors[i].arguments)<=CM_HOST_MAX_ARGS);
        CHECK(cm_host_find(descriptors[i].name)==&descriptors[i]);
    }
    a[0]=integer(1);rejected(context,"url_encode",a,1);
    a[0]=text("x");rejected(context,"url_encode",a,0);
    a[0].size=2;rejected(context,"url_encode",a,1);
    CHECK(!cm_host_call(context,"cmotive_sys_web_unknown",NULL,0,&result,error,sizeof(error)));
    cm_host_value_clear(&result);
#else
    (void)context;
#endif
}

int main(void) {
    cm_host_context *context=cm_host_create(NULL,NULL,NULL);CHECK(context);
    codec_tests(context);html_tests(context);query_tests(context);header_tests(context);
    cookie_tests(context);metadata_tests(context);registry_tests(context);
    cm_host_destroy(context);ownership_tests();
    printf("web backend: %u checks passed\n",checks);return 0;
}
