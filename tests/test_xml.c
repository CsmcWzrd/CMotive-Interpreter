/* UNEXECUTED candidate: XML ownership, policy and bounded-buffer contracts.
 * Boost Software License 1.0. Includes the adapter once so defensive callback
 * counters can be checked without exposing provider addresses in the API.
 * The future integration build must not also compile host_xml.c separately. */
#include "host_extensions.h"
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/host_xml.c"

static unsigned long checks;
static char diagnostic[512];
#define CHECK(x) do {++checks;if(!(x)){fprintf(stderr,"xml check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,diagnostic);exit(1);}} while(0)
static cm_host_value integer(int64_t n){cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=n;return v;}
static cm_host_value handle(int64_t n){cm_host_value v=integer(n);v.kind=CM_HOST_HANDLE;return v;}
static cm_host_value bytes(void *p,size_t n){cm_host_value v={0};v.kind=CM_HOST_BYTES;v.data=p;v.size=v.capacity=n;return v;}
static int invoke(cm_host_context *c,const char *suffix,cm_host_value *a,size_t n,cm_host_value *r){
    char name[128];diagnostic[0]=0;snprintf(name,sizeof(name),"cmotive_sys_xml_%s",suffix);
    return cm_host_call(c,name,a,n,r,diagnostic,sizeof(diagnostic));
}
static cm_host_value call(cm_host_context *c,const char *op,cm_host_value *a,size_t n){
    cm_host_value r={0};CHECK(invoke(c,op,a,n,&r));return r;
}
static int64_t number(cm_host_context *c,const char *op,cm_host_value *a,size_t n){
    cm_host_value r=call(c,op,a,n);int64_t value=r.integer;
    CHECK(r.kind==CM_HOST_INTEGER||r.kind==CM_HOST_HANDLE);cm_host_value_clear(&r);return value;
}
static void rejected(cm_host_context *c,const char *op,cm_host_value *a,size_t n){
    cm_host_value r={0};int ok=invoke(c,op,a,n,&r);
    CHECK(!ok);CHECK(diagnostic[0]);CHECK(!r.data);cm_host_value_clear(&r);
}
static void expect_string(cm_host_context *c,const char *op,cm_host_value *a,size_t n,const char *expected){
    cm_host_value r=call(c,op,a,n);CHECK(r.kind==CM_HOST_STRING);CHECK(r.data);
    CHECK(r.size==strlen(expected));CHECK(!memcmp(r.data,expected,r.size+1));
    CHECK(r.owned&&!r.managed_owned);cm_host_value_clear(&r);
}
static void descriptor_contracts(void){
    static const cm_host_descriptor proposed[]={
#define CM_HOST_OP(name,args,result) {name,args,result},
#include "../src/xml_intrinsics.def"
#undef CM_HOST_OP
    };
    CHECK(sizeof(proposed)/sizeof(proposed[0])==43);
    for(size_t i=0;i<sizeof(proposed)/sizeof(proposed[0]);++i){
        const cm_host_descriptor *actual=cm_host_find(proposed[i].name);
        CHECK(actual);CHECK(!strcmp(actual->arguments,proposed[i].arguments));CHECK(actual->result==proposed[i].result);
        CHECK(strlen(actual->arguments)<=CM_HOST_MAX_ARGS);
        for(size_t j=i+1;j<sizeof(proposed)/sizeof(proposed[0]);++j)CHECK(strcmp(actual->name,proposed[j].name));
    }
}

#if defined(CMOTIVE_HAVE_XML) && CMOTIVE_HAVE_XML
static int64_t one(cm_host_context *c,const char *op,int64_t id){cm_host_value a=handle(id);return number(c,op,&a,1);}
static const unsigned char golden[]=
    "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
    "<r xmlns=\"urn:root\" xmlns:p=\"urn:p\" plain=\"A&amp;B\" p:id=\"7\">"
    "<p:c>h\xc3\xa9 &amp; <![CDATA[x<y]]>&#33;</p:c><!--note--><?work ok?><e/></r>";

static int64_t new_owner(cm_host_context *c,int document){
    int64_t id=number(c,document?"document_new":"reader_new",NULL,0);CHECK(id>INT32_MAX);return id;
}
static int open_owner(cm_host_context *c,int document,int64_t id,void *source,size_t capacity,int64_t count){
    cm_host_value a[3]={handle(id),bytes(source,capacity),integer(count)};
    return (int)number(c,document?"document_parse":"reader_open",a,3);
}
static void close_owner(cm_host_context *c,int document,int64_t id){
    CHECK(one(c,document?"document_close":"reader_close",id)==1);
}
static void common_rejection(cm_host_context *c,const unsigned char *source,size_t n,int expected){
    for(int document=0;document<2;++document){
        int64_t id=new_owner(c,document);cm_host_value a=handle(id);
        CHECK(!open_owner(c,document,id,(void *)source,n,(int64_t)n));
        CHECK(one(c,document?"document_is_open":"reader_is_open",id)==0);
        int64_t code=one(c,document?"document_error_code":"reader_error_code",id);
        CHECK(expected?code==expected:code>0);
        cm_host_value message=call(c,document?"document_error_text":"reader_error_text",&a,1);
        CHECK(message.data&&message.size>0&&message.size<256);
        CHECK(!strstr((char *)message.data,"private-test-marker"));cm_host_value_clear(&message);
        CHECK(one(c,document?"document_error_line":"reader_error_line",id)>=0);
        CHECK(one(c,document?"document_error_column":"reader_error_column",id)>=0);
        CHECK(one(c,document?"document_provider_error_code":"reader_provider_error_code",id)>=0);
        rejected(c,document?"document_root_local_name":"reader_local_name",&a,1);
        if(!document){CHECK(one(c,"reader_read",id)==-1);CHECK(one(c,"reader_read",id)==-1);}
        close_owner(c,document,id);
    }
}
static void golden_reader(cm_host_context *c){
    unsigned char input[sizeof(golden)],output[128];char combined[128]={0};size_t combined_size=0;
    int64_t reader=new_owner(c,0);cm_host_value a[4],root_snapshot={0};
    unsigned elements=0,comments=0,instructions=0,empty=0,root_ends=0;
    memcpy(input,golden,sizeof(golden));a[0]=handle(reader);
    CHECK(open_owner(c,0,reader,input,sizeof(input)-1,sizeof(input)-1));
    CHECK(one(c,"reader_is_open",reader)==1);CHECK(one(c,"reader_error_code",reader)==0);
    rejected(c,"reader_node_type",a,1);memset(input,'?',sizeof(input));
    int64_t state;
    while((state=one(c,"reader_read",reader))==1){
        int64_t type=one(c,"reader_node_type",reader),depth=one(c,"reader_depth",reader);
        CHECK(depth>=0&&depth<=2);
        if(type==XML_READER_TYPE_ELEMENT){
            ++elements;
            if(elements==1){
                CHECK(depth==0);CHECK(one(c,"reader_empty",reader)==0);
                CHECK(one(c,"reader_has_value",reader)==0);CHECK(one(c,"reader_value_bytes",reader)==0);
                expect_string(c,"reader_local_name",a,1,"r");expect_string(c,"reader_prefix",a,1,"");
                expect_string(c,"reader_namespace_uri",a,1,"urn:root");expect_string(c,"reader_value",a,1,"");
                root_snapshot=call(c,"reader_local_name",a,1);
                CHECK(one(c,"reader_attribute_count",reader)==4);
                unsigned namespaces=0,plain=0,prefixed=0;
                for(int64_t index=0;index<4;++index){
                    a[1]=integer(index);cm_host_value name=call(c,"reader_attr_local_name",a,2);
                    if(number(c,"reader_attr_namespace_declaration",a,2)){
                        ++namespaces;expect_string(c,"reader_attr_namespace_uri",a,2,"http://www.w3.org/2000/xmlns/");
                    }else if(!strcmp((char *)name.data,"plain")){
                        ++plain;expect_string(c,"reader_attr_prefix",a,2,"");expect_string(c,"reader_attr_namespace_uri",a,2,"");
                        expect_string(c,"reader_attr_value",a,2,"A&B");CHECK(number(c,"reader_attr_value_bytes",a,2)==3);
                        memset(output,165,sizeof(output));a[2]=bytes(output,sizeof(output));a[3]=integer(2);
                        rejected(c,"reader_attr_value_copy",a,4);
                        for(size_t i=0;i<sizeof(output);++i)CHECK(output[i]==165);
                        a[3]=integer(3);CHECK(number(c,"reader_attr_value_copy",a,4)==3);CHECK(a[2].size==3);
                        CHECK(!memcmp(output,"A&B",3));CHECK(output[3]==165);
                    }else if(!strcmp((char *)name.data,"id")){
                        ++prefixed;expect_string(c,"reader_attr_prefix",a,2,"p");
                        expect_string(c,"reader_attr_namespace_uri",a,2,"urn:p");expect_string(c,"reader_attr_value",a,2,"7");
                    }else CHECK(0);
                    cm_host_value_clear(&name);
                }
                CHECK(namespaces==2&&plain==1&&prefixed==1);
                a[1]=integer(-1);rejected(c,"reader_attr_value",a,2);
                a[1]=integer(4);rejected(c,"reader_attr_value",a,2);
            }else if(elements==2){
                CHECK(depth==1);expect_string(c,"reader_local_name",a,1,"c");
                expect_string(c,"reader_prefix",a,1,"p");expect_string(c,"reader_namespace_uri",a,1,"urn:p");
            }else{
                CHECK(elements==3&&depth==1&&one(c,"reader_empty",reader)==1);++empty;
                expect_string(c,"reader_local_name",a,1,"e");
            }
        }else if(type==XML_READER_TYPE_TEXT||type==XML_READER_TYPE_CDATA||
                 type==XML_READER_TYPE_WHITESPACE||type==XML_READER_TYPE_SIGNIFICANT_WHITESPACE){
            cm_host_value value=call(c,"reader_value",a,1);CHECK(one(c,"reader_has_value",reader)==1);
            CHECK(one(c,"reader_value_bytes",reader)==(int64_t)value.size);CHECK(combined_size+value.size<sizeof(combined));
            memcpy(combined+combined_size,value.data,value.size);combined_size+=value.size;
            memset(output,165,sizeof(output));a[1]=bytes(output,sizeof(output));a[2]=integer((int64_t)value.size);
            CHECK(number(c,"reader_value_copy",a,3)==(int64_t)value.size);CHECK(a[1].size==value.size);
            CHECK(!memcmp(output,value.data,value.size));CHECK(output[value.size]==165);cm_host_value_clear(&value);
        }else if(type==XML_READER_TYPE_COMMENT){++comments;expect_string(c,"reader_value",a,1,"note");}
        else if(type==XML_READER_TYPE_PROCESSING_INSTRUCTION){++instructions;expect_string(c,"reader_local_name",a,1,"work");expect_string(c,"reader_value",a,1,"ok");}
        else if(type==XML_READER_TYPE_END_ELEMENT&&depth==0)++root_ends;
        else CHECK(type==XML_READER_TYPE_END_ELEMENT);
    }
    CHECK(state==0&&one(c,"reader_read",reader)==0&&one(c,"reader_error_code",reader)==0);
    CHECK(elements==3&&comments==1&&instructions==1&&empty==1&&root_ends==1);
    CHECK(!strcmp(combined,"h\xc3\xa9 & x<y!"));rejected(c,"reader_value",a,1);
    close_owner(c,0,reader);CHECK(root_snapshot.data&&!strcmp((char *)root_snapshot.data,"r"));cm_host_value_clear(&root_snapshot);
}
static void immutable_document(cm_host_context *c){
    unsigned char input[sizeof(golden)];cm_host_value a[3],snapshot;int64_t document=new_owner(c,1);
    memcpy(input,golden,sizeof(golden));a[0]=handle(document);rejected(c,"document_root_local_name",a,1);
    CHECK(open_owner(c,1,document,input,sizeof(input)-1,sizeof(input)-1));memset(input,'!',sizeof(input));
    CHECK(one(c,"document_is_open",document)==1&&one(c,"document_error_code",document)==0);
    expect_string(c,"document_root_local_name",a,1,"r");expect_string(c,"document_root_prefix",a,1,"");
    expect_string(c,"document_root_namespace_uri",a,1,"urn:root");CHECK(one(c,"document_element_count",document)==3);
    snapshot=call(c,"document_root_namespace_uri",a,1);
    a[1]=bytes(input,sizeof(input));a[2]=integer(sizeof(input));rejected(c,"document_parse",a,3);
    CHECK(one(c,"document_element_count",document)==3);close_owner(c,1,document);
    CHECK(snapshot.data&&!strcmp((char *)snapshot.data,"urn:root"));cm_host_value_clear(&snapshot);
}
static void input_and_xml_policy(cm_host_context *c){
    static const unsigned char invalid_utf8[][8]={{'<','r','>',0,0},{'<','r','>',0xc0,0xaf,0},{'<','r','>',0xed,0xa0,0x80,0},{'<','r','>',0xf4,0x90,0x80,0x80,0},{'<','r','>',0xe2,0x82,0}};
    static const size_t lengths[]={4,5,6,7,5};
    static const char *invalid_xml[]={"", " ", "<r>", "<r/><s/>", "<r/>trailing", "<p:r/>",
        "<r xmlns:p='urn:p' xmlns:q='urn:p' p:a='1' q:a='2'/>", "<r a='1' a='2'/>", "<r>&undefined;</r>",
        "<r>&#0;</r>", "<r>\1</r>", "<r><!-- unfinished</r>"};
    for(size_t i=0;i<sizeof(lengths)/sizeof(lengths[0]);++i)common_rejection(c,invalid_utf8[i],lengths[i],CMX_UTF8);
    for(size_t i=0;i<sizeof(invalid_xml)/sizeof(invalid_xml[0]);++i)
        common_rejection(c,(const unsigned char *)invalid_xml[i],strlen(invalid_xml[i]),i?0:CMX_INPUT);
    const char *encoding="<?xml version='1.0' encoding='ISO-8859-1'?><r/>";
    const char *version="<?xml version='1.1'?><r/>";
    common_rejection(c,(const unsigned char *)encoding,strlen(encoding),CMX_ENCODING);
    common_rejection(c,(const unsigned char *)version,strlen(version),CMX_VERSION);
    const unsigned char accepted[]={0xef,0xbb,0xbf,'<','r','/','>','\n',' ','\t'};
    for(int document=0;document<2;++document){
        int64_t id=new_owner(c,document);CHECK(open_owner(c,document,id,(void *)accepted,sizeof(accepted),sizeof(accepted)));close_owner(c,document,id);
        unsigned char range[]="<r/>private-test-marker";id=new_owner(c,document);
        CHECK(open_owner(c,document,id,range,sizeof(range),4));close_owner(c,document,id);
        id=new_owner(c,document);CHECK(!open_owner(c,document,id,range,3,4));
        CHECK(one(c,document?"document_error_code":"reader_error_code",id)==CMX_INPUT);close_owner(c,document,id);
        id=new_owner(c,document);CHECK(!open_owner(c,document,id,range,sizeof(range),-1));close_owner(c,document,id);
        id=new_owner(c,document);CHECK(!open_owner(c,document,id,NULL,0,1));close_owner(c,document,id);
    }
}
static void no_resource_policy(cm_host_context *c){
    static const char *dtds[]={"<!DOCTYPE r><r/>", "<!DOCTYPE r [<!ELEMENT r EMPTY>]><r/>",
        "<!DOCTYPE r SYSTEM 'urn:cmotive:private-test-marker'><r/>"};
    for(size_t i=0;i<sizeof(dtds)/sizeof(dtds[0]);++i){
        for(int document=0;document<2;++document){
            int64_t id=new_owner(c,document);cmx_error *failure;
            CHECK(!open_owner(c,document,id,(void *)dtds[i],strlen(dtds[i]),(int64_t)strlen(dtds[i])));
            if(document){cmx_document *d=cm_host_resource_get(c,id,cmx_document_tag,diagnostic,sizeof(diagnostic));CHECK(d);failure=&d->failure;}
            else{cmx_reader *r=cm_host_resource_get(c,id,cmx_reader_tag,diagnostic,sizeof(diagnostic));CHECK(r);failure=&r->failure;}
            CHECK(failure->code==CMX_DOCTYPE);CHECK(failure->subset_callbacks==1);
            CHECK(failure->declaration_callbacks==0&&failure->denied_resources==0);close_owner(c,document,id);
        }
    }
    cmx_error failure={0};xmlParserInput *output=(xmlParserInput *)(uintptr_t)1;
    CHECK(cmx_deny_resource(&failure,"urn:cmotive:test",NULL,XML_RESOURCE_DTD,0,&output)==XML_IO_EACCES);
    CHECK(output==NULL&&failure.code==CMX_RESOURCE&&failure.denied_resources==1);
    const char inert[]="<?xml-stylesheet href='urn:cmotive:stylesheet'?><r xmlns:xi='http://www.w3.org/2001/XInclude' xmlns:xsi='http://www.w3.org/2001/XMLSchema-instance' xsi:schemaLocation='urn:test urn:cmotive:schema'><xi:include href='urn:cmotive:include'/></r>";
    int64_t id=new_owner(c,1);CHECK(open_owner(c,1,id,(void *)inert,sizeof(inert)-1,sizeof(inert)-1));
    CHECK(one(c,"document_element_count",id)==2);cmx_document *d=cm_host_resource_get(c,id,cmx_document_tag,diagnostic,sizeof(diagnostic));
    CHECK(d&&d->failure.denied_resources==0);close_owner(c,1,id);
}
static void state_and_handle_contracts(cm_host_context *c){
    int64_t reader=new_owner(c,0),document=new_owner(c,1);cm_host_value a[4]={handle(reader)};
    rejected(c,"reader_read",a,1);rejected(c,"reader_value",a,1);rejected(c,"document_parse",a,1);
    a[1]=bytes((void *)"<r/>",4);a[2]=integer(4);rejected(c,"document_parse",a,3);
    a[0]=handle(document);rejected(c,"reader_open",a,3);
    cm_host_context *other=cm_host_create(NULL,NULL,NULL);CHECK(other);
    a[0]=handle(reader);rejected(other,"reader_is_open",a,1);cm_host_destroy(other);
    a[0]=integer(reader);rejected(c,"reader_is_open",a,1);a[0]=handle(reader);
    rejected(c,"reader_open",a,2);a[1]=integer(4);rejected(c,"reader_open",a,3);
    CHECK(open_owner(c,0,reader,(void *)"<r/>",4,4));a[1]=bytes((void *)"<s/>",4);
    rejected(c,"reader_open",a,3);CHECK(one(c,"reader_read",reader)==1);CHECK(one(c,"reader_read",reader)==0);
    close_owner(c,0,reader);a[0]=handle(reader);rejected(c,"reader_read",a,1);rejected(c,"reader_close",a,1);
    close_owner(c,1,document);a[0]=handle(document);rejected(c,"document_close",a,1);
    a[0]=handle(0);CHECK(number(c,"reader_close",a,1)==1);CHECK(number(c,"document_close",a,1)==1);
}
static char *nested(unsigned depth,size_t *n){
    char *s=malloc((size_t)depth*7+1),*p=s;CHECK(s);
    for(unsigned i=0;i<depth;++i){memcpy(p,"<a>",3);p+=3;}
    for(unsigned i=0;i<depth;++i){memcpy(p,"</a>",4);p+=4;}
    *p=0;*n=(size_t)(p-s);return s;
}
static void boundary_contracts(cm_host_context *c){
    size_t n;char *input;
    for(unsigned depth=CMX_DEPTH_LIMIT;depth<=CMX_DEPTH_LIMIT+1;++depth){
        input=nested(depth,&n);
        for(int document=0;document<2;++document){int64_t id=new_owner(c,document);
            CHECK(open_owner(c,document,id,input,n,(int64_t)n)==(depth==CMX_DEPTH_LIMIT));
            if(depth>CMX_DEPTH_LIMIT)CHECK(one(c,document?"document_error_code":"reader_error_code",id)==CMX_LIMIT);
            close_owner(c,document,id);}
        free(input);
    }
    for(size_t name=CMX_NAME_LIMIT;name<=CMX_NAME_LIMIT+1;++name){
        n=name+3;input=malloc(n+1);CHECK(input);input[0]='<';memset(input+1,'a',name);memcpy(input+name+1,"/>",3);
        int64_t id=new_owner(c,1);CHECK(open_owner(c,1,id,input,n,(int64_t)n)==(name==CMX_NAME_LIMIT));
        if(name>CMX_NAME_LIMIT)CHECK(one(c,"document_error_code",id)==CMX_LIMIT);
        close_owner(c,1,id);free(input);
    }
    for(unsigned attributes=CMX_ATTRIBUTE_LIMIT;attributes<=CMX_ATTRIBUTE_LIMIT+1;++attributes){
        input=malloc(16384);CHECK(input);size_t offset=2;memcpy(input,"<r",2);
        for(unsigned i=0;i<attributes;++i){int written=snprintf(input+offset,16384-offset," a%u='x'",i);CHECK(written>0&&(size_t)written<16384-offset);offset+=(size_t)written;}
        memcpy(input+offset,"/>",3);n=offset+2;int64_t id=new_owner(c,1);
        CHECK(open_owner(c,1,id,input,n,(int64_t)n)==(attributes==CMX_ATTRIBUTE_LIMIT));
        if(attributes>CMX_ATTRIBUTE_LIMIT)CHECK(one(c,"document_error_code",id)==CMX_LIMIT);
        close_owner(c,1,id);free(input);
    }
    for(unsigned elements=CMX_ELEMENT_LIMIT;elements<=CMX_ELEMENT_LIMIT+1;++elements){
        n=7+(size_t)(elements-1)*4;input=malloc(n+1);CHECK(input);memcpy(input,"<r>",3);
        for(unsigned i=0;i<elements-1;++i)memcpy(input+3+(size_t)i*4,"<a/>",4);
        memcpy(input+n-4,"</r>",5);int64_t id=new_owner(c,1);
        CHECK(open_owner(c,1,id,input,n,(int64_t)n)==(elements==CMX_ELEMENT_LIMIT));
        if(elements==CMX_ELEMENT_LIMIT)CHECK(one(c,"document_element_count",id)==CMX_ELEMENT_LIMIT);
        else CHECK(one(c,"document_error_code",id)==CMX_LIMIT);
        close_owner(c,1,id);free(input);
    }
    for(unsigned total=CMX_TOTAL_ATTRIBUTE_LIMIT;total<=CMX_TOTAL_ATTRIBUTE_LIMIT+1;++total){
        input=malloc(CMX_INPUT_LIMIT);CHECK(input);memcpy(input,"<r>",3);size_t offset=3;unsigned remaining=total;
        while(remaining){
            unsigned local=remaining>CMX_ATTRIBUTE_LIMIT?CMX_ATTRIBUTE_LIMIT:remaining;
            CHECK(offset+2<CMX_INPUT_LIMIT);memcpy(input+offset,"<a",2);offset+=2;
            for(unsigned i=0;i<local;++i){
                int written=snprintf(input+offset,CMX_INPUT_LIMIT-offset," a%u='x'",i);
                CHECK(written>0&&(size_t)written<CMX_INPUT_LIMIT-offset);offset+=(size_t)written;
            }
            CHECK(offset+2<CMX_INPUT_LIMIT);memcpy(input+offset,"/>",2);offset+=2;remaining-=local;
        }
        CHECK(offset+5<CMX_INPUT_LIMIT);memcpy(input+offset,"</r>",5);n=offset+4;
        int64_t aggregate=new_owner(c,1);CHECK(open_owner(c,1,aggregate,input,n,(int64_t)n)==(total==CMX_TOTAL_ATTRIBUTE_LIMIT));
        if(total>CMX_TOTAL_ATTRIBUTE_LIMIT)CHECK(one(c,"document_error_code",aggregate)==CMX_LIMIT);
        close_owner(c,1,aggregate);free(input);
    }
    n=CMX_INPUT_LIMIT;input=malloc(n+2);CHECK(input);memcpy(input,"<r>",3);memset(input+3,'x',n-7);memcpy(input+n-4,"</r>",5);
    int64_t id=new_owner(c,1);CHECK(open_owner(c,1,id,input,n,(int64_t)n));close_owner(c,1,id);
    id=new_owner(c,1);CHECK(!open_owner(c,1,id,input,n,(int64_t)n+1));CHECK(one(c,"document_error_code",id)==CMX_INPUT);close_owner(c,1,id);free(input);
    cmx_error failure={0};cmx_guard guard={0};guard.failure=&failure;
    size_t count=CMX_EVENT_LIMIT-1;CHECK(cmx_add(&guard,&count,1,CMX_EVENT_LIMIT,"limit"));
    CHECK(count==CMX_EVENT_LIMIT);CHECK(!cmx_add(&guard,&count,1,CMX_EVENT_LIMIT,"limit"));CHECK(count==CMX_EVENT_LIMIT&&failure.code==CMX_LIMIT);
    memset(&failure,0,sizeof(failure));count=SIZE_MAX;CHECK(!cmx_add(&guard,&count,1,CMX_PAYLOAD_LIMIT,"limit"));CHECK(count==SIZE_MAX);
    memset(&failure,0,sizeof(failure));count=CMX_TOTAL_ATTRIBUTE_LIMIT-1;
    CHECK(cmx_add(&guard,&count,1,CMX_TOTAL_ATTRIBUTE_LIMIT,"limit"));CHECK(!cmx_add(&guard,&count,1,CMX_TOTAL_ATTRIBUTE_LIMIT,"limit"));
    memset(&failure,0,sizeof(failure));cmx_string snapshot={0};size_t budget=CMX_PAYLOAD_LIMIT-1;
    CHECK(cmx_string_copy(&snapshot,(const xmlChar *)"x",1,&budget,&failure));cmx_string_clear(&snapshot);
    CHECK(budget==CMX_PAYLOAD_LIMIT);CHECK(!cmx_string_copy(&snapshot,(const xmlChar *)"y",1,&budget,&failure));CHECK(!snapshot.bytes&&failure.code==CMX_LIMIT);
}
static void cleanup_and_recycling(cm_host_context *c){
    for(unsigned i=0;i<CM_HOST_MAX_HANDLES+4;++i){int64_t id=new_owner(c,i&1);
        CHECK(open_owner(c,i&1,id,(void *)"<r/>",4,4));close_owner(c,i&1,id);}
    cm_host_context *scope=cm_host_create(NULL,NULL,NULL);CHECK(scope);
    int64_t reader=new_owner(scope,0),document=new_owner(scope,1);
    CHECK(open_owner(scope,0,reader,(void *)golden,sizeof(golden)-1,sizeof(golden)-1));CHECK(one(scope,"reader_read",reader)==1);
    CHECK(open_owner(scope,1,document,(void *)golden,sizeof(golden)-1,sizeof(golden)-1));
    cm_host_destroy(scope); /* Future instrumented run checks both destructors. */
}
static void snapshot_failure_is_transactional(cm_host_context *c){
    char uri[CMX_NAME_LIMIT+1],input[16384];
    memcpy(uri,"urn:",4);memset(uri+4,'x',CMX_NAME_LIMIT-4);uri[CMX_NAME_LIMIT]=0;
    int written=snprintf(input,sizeof(input),"<p:r xmlns:p='%s'",uri);CHECK(written>0&&(size_t)written<sizeof(input));
    size_t size=(size_t)written;
    /* One declaration plus 255 ordinary attributes fits the per-element cap.
     * Repeating their expanded URI in independent snapshots exceeds 1 MiB. */
    for(unsigned i=0;i<CMX_ATTRIBUTE_LIMIT-1;++i){
        written=snprintf(input+size,sizeof(input)-size," p:a%u='v'",i);
        CHECK(written>0&&(size_t)written<sizeof(input)-size);size+=(size_t)written;
    }
    CHECK(size+3<sizeof(input));memcpy(input+size,"/>",3);size+=2;
    int64_t reader=new_owner(c,0),document=new_owner(c,1);cm_host_value a=handle(reader);
    CHECK(open_owner(c,0,reader,input,size,(int64_t)size));CHECK(open_owner(c,1,document,input,size,(int64_t)size));
    CHECK(one(c,"reader_read",reader)==-1&&one(c,"reader_read",reader)==-1);
    CHECK(one(c,"reader_error_code",reader)==CMX_LIMIT&&one(c,"reader_is_open",reader)==0);
    rejected(c,"reader_attribute_count",&a,1);rejected(c,"reader_namespace_uri",&a,1);
    cmx_reader *owner=cm_host_resource_get(c,reader,cmx_reader_tag,diagnostic,sizeof(diagnostic));CHECK(owner);
    CHECK(!owner->native&&!owner->input&&!owner->current.attributes&&!owner->current.uri.bytes);
    a=handle(document);expect_string(c,"document_root_namespace_uri",&a,1,uri);
    CHECK(one(c,"document_element_count",document)==1);close_owner(c,0,reader);close_owner(c,1,document);
}
/* This isolated native scenario deliberately changes the documented legacy
 * thread-local default, then restores it. The production adapter never does.
 * The narrow suppression permits exercising this deprecated public setting. */
#if defined(__GNUC__) || defined(__clang__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdeprecated-declarations"
#endif
static int saved_whitespace_default,whitespace_default_changed;
static void restore_whitespace_default(void){
    if(whitespace_default_changed){xmlKeepBlanksDefaultValue=saved_whitespace_default;whitespace_default_changed=0;}
}
static void inherited_whitespace_default(cm_host_context *c){
    CHECK(atexit(restore_whitespace_default)==0);
    saved_whitespace_default=xmlKeepBlanksDefaultValue;whitespace_default_changed=1;
    xmlKeepBlanksDefaultValue=0;
    int64_t reader=new_owner(c,0),document=new_owner(c,1);
    char source[]="<r> <a/> </r>";
    CHECK(!open_owner(c,0,reader,source,sizeof(source)-1,sizeof(source)-1));
    CHECK(one(c,"reader_error_code",reader)==CMX_PROVIDER);close_owner(c,0,reader);
    CHECK(open_owner(c,1,document,source,sizeof(source)-1,sizeof(source)-1));
    CHECK(one(c,"document_element_count",document)==2);close_owner(c,1,document);
    restore_whitespace_default();
    reader=new_owner(c,0);CHECK(open_owner(c,0,reader,source,sizeof(source)-1,sizeof(source)-1));
    unsigned blank_bytes=0;int64_t state;
    while((state=one(c,"reader_read",reader))==1){int64_t kind=one(c,"reader_node_type",reader);
        if(kind==XML_READER_TYPE_TEXT||kind==XML_READER_TYPE_WHITESPACE||kind==XML_READER_TYPE_SIGNIFICANT_WHITESPACE)
            blank_bytes+=(unsigned)one(c,"reader_value_bytes",reader);
    }
    CHECK(state==0&&blank_bytes==2);close_owner(c,0,reader);
}
#if defined(__GNUC__) || defined(__clang__)
#pragma GCC diagnostic pop
#endif

enum {CMX_PARALLEL_WORKERS=4,CMX_PARALLEL_ITERATIONS=16};
typedef struct cmx_thread_gate {
    pthread_mutex_t mutex;
    pthread_cond_t condition;
    unsigned ready;
    int released;
} cmx_thread_gate;
typedef struct cmx_thread_case {
    cmx_thread_gate *gate;
    unsigned index,completed;
    unsigned long checks;
    int success;
    int64_t first_reader,first_document;
    char failure[256];
} cmx_thread_case;

/* Workers never use CHECK, invoke, call or the shared diagnostic buffer. Each
 * owns a context, arguments, input, result snapshots and failure/check state. */
static int parallel_call(cmx_thread_case *task,cm_host_context *context,const char *operation,
                         cm_host_value *arguments,size_t count,cm_host_value *result){
    char name[128],message[256]={0};int accepted;
    snprintf(name,sizeof(name),"cmotive_sys_xml_%s",operation);cm_host_value_clear(result);
    accepted=cm_host_call(context,name,arguments,count,result,message,sizeof(message));
    if(!accepted&&!task->failure[0])
        snprintf(task->failure,sizeof(task->failure),"XML thread %u %.48s: %.160s",task->index,operation,message);
    return accepted;
}
static int parallel_number(cmx_thread_case *task,cm_host_context *context,const char *operation,
                           cm_host_value *arguments,size_t count,int64_t expected){
    cm_host_value result={0};int accepted=parallel_call(task,context,operation,arguments,count,&result);
    int matched=accepted&&result.kind==CM_HOST_INTEGER&&result.integer==expected;
    cm_host_value_clear(&result);return matched;
}
static int parallel_snapshot(const cm_host_value *value,const char *expected){
    return value->kind==CM_HOST_STRING&&value->data&&value->owned&&!value->managed_owned&&
           value->size==strlen(expected)&&!memcmp(value->data,expected,value->size+1);
}
static int parallel_text(cmx_thread_case *task,cm_host_context *context,const char *operation,
                         cm_host_value *arguments,size_t count,const char *expected,cm_host_value *retained){
    cm_host_value result={0};int accepted=parallel_call(task,context,operation,arguments,count,&result);
    int matched=accepted&&parallel_snapshot(&result,expected);
    if(matched&&retained){cm_host_value_clear(retained);*retained=result;memset(&result,0,sizeof(result));}
    cm_host_value_clear(&result);return matched;
}
static void *parallel_context_worker(void *opaque){
    static const int types[]={XML_READER_TYPE_ELEMENT,XML_READER_TYPE_ELEMENT,XML_READER_TYPE_TEXT,
                             XML_READER_TYPE_END_ELEMENT,XML_READER_TYPE_ELEMENT,XML_READER_TYPE_END_ELEMENT};
    static const int depths[]={0,1,2,1,1,0};
    static const char *const names[]={"r","item",NULL,"item","empty","r"};
    cmx_thread_case *task=opaque;cm_host_context *context=NULL;
    cm_host_value arguments[3],result={0},root_snapshot={0},text_snapshot={0};
    char input[256],uri[32],identifier[16],text[48];int locked=0,status;
    int64_t reader=0,document=0;void *remaining=NULL;
#define WORKER_CHECK(expression) do {++task->checks;if(!(expression)){ \
    if(!task->failure[0])snprintf(task->failure,sizeof(task->failure),"XML thread %u: %.220s",task->index,#expression); \
    goto done;}} while(0)
    WORKER_CHECK(pthread_mutex_lock(&task->gate->mutex)==0);locked=1;
    ++task->gate->ready;WORKER_CHECK(pthread_cond_broadcast(&task->gate->condition)==0);
    status=0;
    while(!task->gate->released&&status==0)status=pthread_cond_wait(&task->gate->condition,&task->gate->mutex);
    WORKER_CHECK(status==0);
    status=pthread_mutex_unlock(&task->gate->mutex);locked=0;WORKER_CHECK(status==0);
    context=cm_host_create(NULL,NULL,NULL);WORKER_CHECK(context);
    status=snprintf(uri,sizeof(uri),"urn:thread:%u",task->index);WORKER_CHECK(status>0&&(size_t)status<sizeof(uri));
    status=snprintf(identifier,sizeof(identifier),"%u",task->index);WORKER_CHECK(status>0&&(size_t)status<sizeof(identifier));
    for(unsigned iteration=0;iteration<CMX_PARALLEL_ITERATIONS;++iteration){
        size_t length;unsigned namespace_attributes=0,id_attributes=0;
        status=snprintf(text,sizeof(text),"worker-%u-pass-%u",task->index,iteration);
        WORKER_CHECK(status>0&&(size_t)status<sizeof(text));
        status=snprintf(input,sizeof(input),"<r xmlns='%s' id='%s'><item>%s</item><empty/></r>",uri,identifier,text);
        WORKER_CHECK(status>0&&(size_t)status<sizeof(input));length=(size_t)status;
        WORKER_CHECK(parallel_call(task,context,"reader_new",NULL,0,&result));
        WORKER_CHECK(result.kind==CM_HOST_HANDLE&&result.integer>INT32_MAX);reader=result.integer;
        WORKER_CHECK(parallel_call(task,context,"document_new",NULL,0,&result));
        WORKER_CHECK(result.kind==CM_HOST_HANDLE&&result.integer>INT32_MAX&&result.integer!=reader);document=result.integer;
        if(iteration==0){task->first_reader=reader;task->first_document=document;}
        arguments[0]=handle(reader);arguments[1]=bytes(input,sizeof(input));arguments[2]=integer((int64_t)length);
        WORKER_CHECK(parallel_number(task,context,"reader_open",arguments,3,1));
        arguments[0]=handle(document);WORKER_CHECK(parallel_number(task,context,"document_parse",arguments,3,1));
        memset(input,'?',sizeof(input)); /* Both owners must use their counted private copies. */
        WORKER_CHECK(parallel_number(task,context,"document_element_count",arguments,1,3));
        WORKER_CHECK(parallel_text(task,context,"document_root_local_name",arguments,1,"r",NULL));
        WORKER_CHECK(parallel_text(task,context,"document_root_namespace_uri",arguments,1,uri,&root_snapshot));
        arguments[0]=handle(reader);
        for(size_t event=0;event<sizeof(types)/sizeof(types[0]);++event){
            WORKER_CHECK(parallel_number(task,context,"reader_read",arguments,1,1));
            WORKER_CHECK(parallel_number(task,context,"reader_node_type",arguments,1,types[event]));
            WORKER_CHECK(parallel_number(task,context,"reader_depth",arguments,1,depths[event]));
            if(names[event]){
                WORKER_CHECK(parallel_text(task,context,"reader_local_name",arguments,1,names[event],NULL));
                WORKER_CHECK(parallel_text(task,context,"reader_namespace_uri",arguments,1,uri,NULL));
            }else{
                WORKER_CHECK(parallel_text(task,context,"reader_value",arguments,1,text,&text_snapshot));
                WORKER_CHECK(parallel_number(task,context,"reader_value_bytes",arguments,1,(int64_t)strlen(text)));
            }
            if(event==0){
                WORKER_CHECK(parallel_number(task,context,"reader_attribute_count",arguments,1,2));
                for(int64_t attribute=0;attribute<2;++attribute){
                    arguments[1]=integer(attribute);
                    WORKER_CHECK(parallel_call(task,context,"reader_attr_namespace_declaration",arguments,2,&result));
                    WORKER_CHECK(result.kind==CM_HOST_INTEGER&&(result.integer==0||result.integer==1));
                    if(result.integer){
                        ++namespace_attributes;
                        WORKER_CHECK(parallel_text(task,context,"reader_attr_value",arguments,2,uri,NULL));
                    }else{
                        ++id_attributes;
                        WORKER_CHECK(parallel_text(task,context,"reader_attr_local_name",arguments,2,"id",NULL));
                        WORKER_CHECK(parallel_text(task,context,"reader_attr_value",arguments,2,identifier,NULL));
                    }
                }
                WORKER_CHECK(namespace_attributes==1&&id_attributes==1);
            }
            if(event==4)WORKER_CHECK(parallel_number(task,context,"reader_empty",arguments,1,1));
        }
        WORKER_CHECK(parallel_number(task,context,"reader_read",arguments,1,0));
        WORKER_CHECK(parallel_number(task,context,"reader_read",arguments,1,0));
        WORKER_CHECK(parallel_number(task,context,"reader_error_code",arguments,1,0));
        WORKER_CHECK(parallel_number(task,context,"reader_close",arguments,1,1));reader=0;
        arguments[0]=handle(document);WORKER_CHECK(parallel_number(task,context,"document_close",arguments,1,1));document=0;
        remaining=NULL;WORKER_CHECK(cm_host_resource_find_unique(context,cmx_reader_tag,&remaining,task->failure,sizeof(task->failure))&&remaining==NULL);
        remaining=NULL;WORKER_CHECK(cm_host_resource_find_unique(context,cmx_document_tag,&remaining,task->failure,sizeof(task->failure))&&remaining==NULL);
        WORKER_CHECK(parallel_snapshot(&root_snapshot,uri)&&parallel_snapshot(&text_snapshot,text));
        cm_host_value_clear(&root_snapshot);cm_host_value_clear(&text_snapshot);++task->completed;
    }
    /* Exercise context destruction with both native owners still live and a
     * current reader event. The independent returned snapshot must survive. */
    memcpy(input,"<live/>",8);
    WORKER_CHECK(parallel_call(task,context,"reader_new",NULL,0,&result));
    WORKER_CHECK(result.kind==CM_HOST_HANDLE&&result.integer>INT32_MAX);reader=result.integer;
    WORKER_CHECK(parallel_call(task,context,"document_new",NULL,0,&result));
    WORKER_CHECK(result.kind==CM_HOST_HANDLE&&result.integer>INT32_MAX&&result.integer!=reader);document=result.integer;
    arguments[0]=handle(reader);arguments[1]=bytes(input,7);arguments[2]=integer(7);
    WORKER_CHECK(parallel_number(task,context,"reader_open",arguments,3,1));
    WORKER_CHECK(parallel_number(task,context,"reader_read",arguments,1,1));
    arguments[0]=handle(document);WORKER_CHECK(parallel_number(task,context,"document_parse",arguments,3,1));
    WORKER_CHECK(parallel_text(task,context,"document_root_local_name",arguments,1,"live",&root_snapshot));
    cm_host_destroy(context);context=NULL;
    WORKER_CHECK(parallel_snapshot(&root_snapshot,"live"));task->success=1;
done:
    if(locked)pthread_mutex_unlock(&task->gate->mutex);
    cm_host_value_clear(&result);cm_host_value_clear(&root_snapshot);cm_host_value_clear(&text_snapshot);
    cm_host_destroy(context);return NULL;
#undef WORKER_CHECK
}
static void parallel_contexts(void){
    cmx_thread_gate gate={PTHREAD_MUTEX_INITIALIZER,PTHREAD_COND_INITIALIZER,0,0};
    cmx_thread_case tasks[CMX_PARALLEL_WORKERS]={0};pthread_t threads[CMX_PARALLEL_WORKERS];
    int64_t identities[2*CMX_PARALLEL_WORKERS];size_t identity_count=0;int status=0;
    diagnostic[0]=0;
    for(unsigned i=0;i<CMX_PARALLEL_WORKERS;++i){tasks[i].gate=&gate;tasks[i].index=i;}
    for(unsigned i=0;i<CMX_PARALLEL_WORKERS;++i)CHECK(pthread_create(&threads[i],NULL,parallel_context_worker,&tasks[i])==0);
    CHECK(pthread_mutex_lock(&gate.mutex)==0);
    while(gate.ready<CMX_PARALLEL_WORKERS&&status==0)status=pthread_cond_wait(&gate.condition,&gate.mutex);
    CHECK(status==0&&gate.ready==CMX_PARALLEL_WORKERS);gate.released=1;
    CHECK(pthread_cond_broadcast(&gate.condition)==0);CHECK(pthread_mutex_unlock(&gate.mutex)==0);
    for(unsigned i=0;i<CMX_PARALLEL_WORKERS;++i)CHECK(pthread_join(threads[i],NULL)==0);
    CHECK(pthread_cond_destroy(&gate.condition)==0);CHECK(pthread_mutex_destroy(&gate.mutex)==0);
    for(unsigned i=0;i<CMX_PARALLEL_WORKERS;++i){
        snprintf(diagnostic,sizeof(diagnostic),"%s",tasks[i].failure);checks+=tasks[i].checks;
        CHECK(tasks[i].success&&tasks[i].completed==CMX_PARALLEL_ITERATIONS);
        identities[identity_count++]=tasks[i].first_reader;identities[identity_count++]=tasks[i].first_document;
    }
    for(size_t i=0;i<identity_count;++i)for(size_t j=i+1;j<identity_count;++j)CHECK(identities[i]!=identities[j]);
}
#endif

int main(void){
    cm_host_context *context=cm_host_create(NULL,NULL,NULL);CHECK(context);descriptor_contracts();
#if defined(CMOTIVE_HAVE_XML) && CMOTIVE_HAVE_XML
    CHECK(number(context,"available",NULL,0)==1);expect_string(context,"version",NULL,0,"2.15.4");
    golden_reader(context);immutable_document(context);input_and_xml_policy(context);no_resource_policy(context);
    state_and_handle_contracts(context);boundary_contracts(context);cleanup_and_recycling(context);
    snapshot_failure_is_transactional(context);inherited_whitespace_default(context);parallel_contexts();
#else
    CHECK(number(context,"available",NULL,0)==0);expect_string(context,"version",NULL,0,"unavailable");
    rejected(context,"reader_new",NULL,0);rejected(context,"document_new",NULL,0);
    cm_host_value a[3]={handle(0),bytes(NULL,0),integer(0)};
    rejected(context,"reader_open",a,3);rejected(context,"document_parse",a,3);
    rejected(context,"reader_close",a,1);rejected(context,"document_close",a,1);
#endif
    cm_host_destroy(context);printf("xml: %lu checks passed\n",checks);return 0;
}
