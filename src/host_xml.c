/* Bounded XML adapter. Boost Software License 1.0.
 * Bounded UTF-8 XML 1.0 memory; no DTD, external resolution or native handles. */
#include "host_extensions.h"
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int cmx_integer(cm_host_value *r,int64_t n) {r->kind=CM_HOST_INTEGER;r->integer=n;return 1;}
static int cmx_bad(cm_host_context *c,char *e,size_t cap,int code,const char *message) {
    cm_host_set_error(c,code);return cm_host_fail(e,cap,"%s",message);
}
#if defined(CMOTIVE_HAVE_XML) && CMOTIVE_HAVE_XML
#include <libxml/parser.h>
#include <libxml/tree.h>
#include <libxml/xmlreader.h>
#include <libxml/xmlerror.h>
#include <libxml/entities.h>
#include <libxml/valid.h>
#if LIBXML_VERSION != 21504
#error "The XML candidate requires pinned libxml2 2.15.4 headers"
#endif

#define CMX_INPUT_LIMIT 1048576u
#define CMX_PAYLOAD_LIMIT 1048576u
#define CMX_NAME_LIMIT 4096u
#define CMX_DEPTH_LIMIT 128u
#define CMX_ATTRIBUTE_LIMIT 256u
#define CMX_ELEMENT_LIMIT 50000u
#define CMX_TOTAL_ATTRIBUTE_LIMIT 100000u
#define CMX_EVENT_LIMIT 200000u
#define CMX_SAFE_OPTIONS (XML_PARSE_NO_XXE|XML_PARSE_NONET|XML_PARSE_NO_SYS_CATALOG)
enum cmx_error_code {CMX_OK=0,CMX_INPUT=1,CMX_UTF8=2,CMX_ENCODING=3,CMX_VERSION=4,
    CMX_DOCTYPE=5,CMX_RESOURCE=6,CMX_LIMIT=7,CMX_PARSE=8,CMX_STATE=9,CMX_MEMORY=10,CMX_PROVIDER=11};
enum cmx_reader_state {CMX_EMPTY,CMX_READY,CMX_CURRENT,CMX_EOF,CMX_FAILED};
typedef struct cmx_error {
    int code,provider_code,domain,line,column;
    size_t denied_resources,subset_callbacks,declaration_callbacks;
    char message[256];
} cmx_error;
typedef struct cmx_string {char *bytes;size_t size;} cmx_string;
typedef struct cmx_attribute {cmx_string local,prefix,uri,value;int namespace_declaration;} cmx_attribute;
typedef struct cmx_event {
    cmx_string local,prefix,uri,value;
    cmx_attribute *attributes;
    size_t attribute_count,copied_bytes;
    int type,depth,empty,has_value;
} cmx_event;
typedef struct cmx_counts {size_t elements,attributes,events,payload;unsigned depth;} cmx_counts;
typedef struct cmx_guard {
    xmlParserCtxt *ctxt;cmx_error *failure;xmlSAXHandler original;cmx_counts counts;
    size_t input_size;unsigned starts,ends,roots;int build_tree,completed_input;
} cmx_guard;
typedef struct cmx_reader {
    xmlTextReader *native;unsigned char *input;size_t input_size,events;
    enum cmx_reader_state state;cmx_error failure;cmx_event current;
} cmx_reader;
typedef struct cmx_document {
    xmlDoc *native;cmx_string root_local,root_prefix,root_uri;
    size_t elements;int attempted;cmx_error failure;
} cmx_document;
static const char cmx_reader_tag[]="cmotive.xml.reader.v1";
static const char cmx_document_tag[]="cmotive.xml.document.v1";

static int cmx_provider_ready(void) {
    return xmlParserVersion&&!strcmp(xmlParserVersion,"21504")&&
        xmlHasFeature(XML_WITH_THREAD)&&xmlHasFeature(XML_WITH_PUSH)&&xmlHasFeature(XML_WITH_READER)&&
        !xmlHasFeature(XML_WITH_CATALOG)&&!xmlHasFeature(XML_WITH_ICONV)&&!xmlHasFeature(XML_WITH_ICU)&&
        !xmlHasFeature(XML_WITH_MODULES)&&!xmlHasFeature(XML_WITH_ZLIB)&&!xmlHasFeature(XML_WITH_XINCLUDE);
}
static void cmx_record(cmx_error *f,int code,const char *message) {
    if(!f||f->code)return;
    f->code=code;snprintf(f->message,sizeof(f->message),"%s",message);
}
static int cmx_errno(const cmx_error *f) {
    if(f->code==CMX_MEMORY)return ENOMEM;
    if(f->code==CMX_LIMIT||f->code==CMX_INPUT)return E2BIG;
    if(f->code==CMX_RESOURCE||f->code==CMX_DOCTYPE)return EACCES;
    if(f->code==CMX_PROVIDER)return ENOSYS;
    return f->code?EINVAL:0;
}
static void cmx_provider_error(void *opaque,const xmlError *error) {
    cmx_error *f=(cmx_error *)opaque;
    if(!f||f->code||!error||error->level<XML_ERR_ERROR)return;
    f->code=CMX_PARSE;f->provider_code=error->code;f->domain=error->domain;
    f->line=error->line>0?error->line:0;f->column=error->int2>0?error->int2:0;
    /* Never copy provider messages, filenames, identifiers or document text. */
    snprintf(f->message,sizeof(f->message),
        "XML parser rejected input (domain %d, code %d, line %d, column %d)",
        f->domain,f->provider_code,f->line,f->column);
}
static xmlParserErrors cmx_deny_resource(void *opaque,const char *url,const char *public_id,
        xmlResourceType type,xmlParserInputFlags flags,xmlParserInput **out) {
    cmx_error *f=(cmx_error *)opaque;(void)url;(void)public_id;(void)type;(void)flags;
    if(out)*out=NULL;
    if(f&&f->denied_resources<SIZE_MAX)++f->denied_resources;
    cmx_record(f,CMX_RESOURCE,"XML external resource resolution is disabled");return XML_IO_EACCES;
}
static cmx_guard *cmx_guard_for(void *ctxt) {return (cmx_guard *)xmlCtxtGetPrivate((xmlParserCtxt *)ctxt);}
static void cmx_stop(cmx_guard *g,int code,const char *message) {
    if(!g)return;
    if(!g->failure->code){
        cmx_record(g->failure,code,message);
        if(g->ctxt)(void)xmlCtxtGetInputPosition(g->ctxt,0,NULL,&g->failure->line,&g->failure->column,NULL);
    }
    if(g->ctxt)xmlStopParser(g->ctxt);
}
static int cmx_add(cmx_guard *g,size_t *value,size_t amount,size_t limit,const char *message) {
    if(g->failure->code)return 0;
    if(*value>limit||amount>limit-*value){cmx_stop(g,CMX_LIMIT,message);return 0;}
    *value+=amount;return 1;
}
static int cmx_measure(const xmlChar *s,size_t limit,size_t *length) {
    size_t n=0;if(s){while(n<limit&&s[n])++n;if(n==limit&&s[n])return 0;}
    *length=n;return 1;
}
static int cmx_name(cmx_guard *g,const xmlChar *s) {
    size_t n;if(!cmx_measure(s,CMX_NAME_LIMIT,&n)){
        cmx_stop(g,CMX_LIMIT,"XML name, prefix or namespace URI exceeds the byte limit");return 0;
    }return 1;
}
static int cmx_payload(cmx_guard *g,const xmlChar *s,size_t n) {
    if(n&&!s){cmx_stop(g,CMX_PROVIDER,"XML provider returned an invalid payload");return 0;}
    return cmx_add(g,&g->counts.payload,n,CMX_PAYLOAD_LIMIT,"XML decoded payload exceeds the aggregate byte limit");
}
static int cmx_event_count(cmx_guard *g) {
    return cmx_add(g,&g->counts.events,1,CMX_EVENT_LIMIT,"XML callback event limit exceeded");
}
static int cmx_utf8(const unsigned char *s,size_t n) {
    size_t i=0;while(i<n){
        unsigned c=s[i++],need,min;uint32_t value;
        if(c<0x80){if(!c)return 0;continue;}
        if(c>=0xc2&&c<=0xdf){need=1;min=0x80;value=c&31;}
        else if(c>=0xe0&&c<=0xef){need=2;min=0x800;value=c&15;}
        else if(c>=0xf0&&c<=0xf4){need=3;min=0x10000;value=c&7;}else return 0;
        if(n-i<need)return 0;
        while(need--){c=s[i++];if((c&0xc0)!=0x80)return 0;value=(value<<6)|(c&63);}
        if(value<min||value>0x10ffff||(value>=0xd800&&value<=0xdfff))return 0;
    }return 1;
}
static int cmx_input_copy(const cm_host_value *v,int64_t count,unsigned char **out,size_t *size,cmx_error *f) {
    unsigned char *copy;size_t n;
    if(!v||v->kind!=CM_HOST_BYTES||count<1||(uint64_t)count>CMX_INPUT_LIMIT||
       (uint64_t)count>INT_MAX||(uint64_t)count>v->capacity||v->capacity>CM_HOST_MAX_BUFFER||!v->data){
        cmx_record(f,CMX_INPUT,"XML input must contain 1 through 1048576 accessible bytes");return 0;
    }
    n=(size_t)count;copy=(unsigned char *)malloc(n+1);
    if(!copy){cmx_record(f,CMX_MEMORY,"XML input allocation failed");return 0;}
    memcpy(copy,v->data,n);copy[n]=0;
    if(!cmx_utf8(copy,n)){free(copy);cmx_record(f,CMX_UTF8,"XML input must be complete UTF-8 without embedded NUL");return 0;}
    *out=copy;*size=n;return 1;
}
static int cmx_utf8_encoding(const xmlChar *s) {
    static const char expected[]="utf-8";size_t i;if(!s)return 1;
    for(i=0;i<5;++i){unsigned c=s[i];if(!c)return 0;if(c>='A'&&c<='Z')c+='a'-'A';if(c!=(unsigned)expected[i])return 0;}
    return s[5]==0;
}

static void cmx_start_document(void *opaque) {
    cmx_guard *g=cmx_guard_for(opaque);const xmlChar *version;
    if(!g||g->failure->code)return;
    version=xmlCtxtGetVersion(g->ctxt);
    if(!version||strcmp((const char *)version,"1.0")){cmx_stop(g,CMX_VERSION,"XML profile requires version 1.0");return;}
    if(!cmx_utf8_encoding(xmlCtxtGetDeclaredEncoding(g->ctxt))){cmx_stop(g,CMX_ENCODING,"XML declared encoding must be UTF-8 or absent");return;}
    if(++g->starts!=1||!cmx_event_count(g)){cmx_stop(g,CMX_PARSE,"XML document start state is invalid");return;}
    if(g->build_tree&&g->original.startDocument)g->original.startDocument(opaque);
}
static void cmx_end_document(void *opaque) {
    cmx_guard *g=cmx_guard_for(opaque);unsigned long consumed=0;
    if(!g||g->failure->code)return;
    if(g->starts!=1||g->counts.depth||g->roots!=1||++g->ends!=1||
       xmlCtxtGetInputPosition(g->ctxt,0,NULL,NULL,NULL,&consumed)!=0||
       (uint64_t)consumed!=(uint64_t)g->input_size){cmx_stop(g,CMX_PARSE,"XML document did not complete its entire input");return;}
    g->completed_input=1;if(!cmx_event_count(g))return;
    if(g->build_tree&&g->original.endDocument)g->original.endDocument(opaque);
}
static void cmx_subset(void *opaque,const xmlChar *name,const xmlChar *pub,const xmlChar *sys) {
    cmx_guard *g=cmx_guard_for(opaque);(void)name;(void)pub;(void)sys;if(!g)return;
    ++g->failure->subset_callbacks;cmx_stop(g,CMX_DOCTYPE,"XML DOCTYPE declarations are unsupported");
}
static void cmx_declaration(cmx_guard *g) {
    if(!g)return;
    ++g->failure->declaration_callbacks;cmx_stop(g,CMX_DOCTYPE,"XML DTD declarations are unsupported");
}
static void cmx_entity_decl(void *opaque,const xmlChar *n,int type,const xmlChar *pub,const xmlChar *sys,xmlChar *content) {
    (void)n;(void)type;(void)pub;(void)sys;(void)content;cmx_declaration(cmx_guard_for(opaque));
}
static void cmx_attribute_decl(void *opaque,const xmlChar *element,const xmlChar *name,
        int type,int def,const xmlChar *value,xmlEnumeration *enumeration) {
    (void)element;(void)name;(void)type;(void)def;(void)value;
    /* Enumeration ownership transfers to a custom attributeDecl callback. */
    xmlFreeEnumeration(enumeration);cmx_declaration(cmx_guard_for(opaque));
}
static void cmx_element_decl(void *opaque,const xmlChar *name,int type,xmlElementContent *content) {
    (void)name;(void)type;(void)content;
    /* Content is borrowed and freed by the parser after this callback. */
    cmx_declaration(cmx_guard_for(opaque));
}
static void cmx_notation_decl(void *opaque,const xmlChar *n,const xmlChar *pub,const xmlChar *sys) {
    (void)n;(void)pub;(void)sys;cmx_declaration(cmx_guard_for(opaque));
}
static void cmx_unparsed_decl(void *opaque,const xmlChar *n,const xmlChar *pub,const xmlChar *sys,const xmlChar *notation) {
    (void)n;(void)pub;(void)sys;(void)notation;cmx_declaration(cmx_guard_for(opaque));
}
static xmlEntity *cmx_get_entity(void *opaque,const xmlChar *name) {
    cmx_guard *g=cmx_guard_for(opaque);if(!g||g->failure->code)return NULL;
    return xmlGetPredefinedEntity(name);
}
static xmlEntity *cmx_parameter_entity(void *opaque,const xmlChar *name) {
    (void)name;cmx_declaration(cmx_guard_for(opaque));return NULL;
}
static xmlParserInput *cmx_resolve_entity(void *opaque,const xmlChar *pub,const xmlChar *sys) {
    cmx_guard *g=cmx_guard_for(opaque);(void)pub;(void)sys;
    if(g)cmx_stop(g,CMX_RESOURCE,"XML external entity resolution is disabled");
    return NULL;
}
static void cmx_start_element(void *opaque,const xmlChar *local,const xmlChar *prefix,const xmlChar *uri,
        int namespace_count,const xmlChar **namespaces,int attribute_count,int defaulted,const xmlChar **attributes) {
    cmx_guard *g=cmx_guard_for(opaque);int i;size_t count;if(!g||g->failure->code)return;
    if(namespace_count<0||attribute_count<0||defaulted!=0||namespace_count>(int)CMX_ATTRIBUTE_LIMIT||
       attribute_count>(int)CMX_ATTRIBUTE_LIMIT||(namespace_count&&!namespaces)||(attribute_count&&!attributes)){
        cmx_stop(g,CMX_LIMIT,"XML attribute or namespace count is invalid");return;
    }
    count=(size_t)namespace_count+(size_t)attribute_count;
    if(count>CMX_ATTRIBUTE_LIMIT||g->counts.depth>=CMX_DEPTH_LIMIT){cmx_stop(g,CMX_LIMIT,"XML element depth or attribute count exceeds its limit");return;}
    if(!g->counts.depth&&++g->roots!=1){cmx_stop(g,CMX_PARSE,"XML requires one document element");return;}
    if(!cmx_event_count(g)||!cmx_name(g,local)||!cmx_name(g,prefix)||!cmx_name(g,uri)||
       !cmx_add(g,&g->counts.elements,1,CMX_ELEMENT_LIMIT,"XML element limit exceeded")||
       !cmx_add(g,&g->counts.attributes,count,CMX_TOTAL_ATTRIBUTE_LIMIT,"XML aggregate attribute limit exceeded"))return;
    for(i=0;i<namespace_count;++i)if(!cmx_name(g,namespaces[2*i])||!cmx_name(g,namespaces[2*i+1]))return;
    for(i=0;i<attribute_count;++i){
        const xmlChar **a=attributes+5*i;size_t n;
        if(!cmx_name(g,a[0])||!cmx_name(g,a[1])||!cmx_name(g,a[2]))return;
        if(!a[3]||!a[4]||a[4]<a[3]){cmx_stop(g,CMX_PROVIDER,"XML provider returned invalid attribute bounds");return;}
        n=(size_t)(a[4]-a[3]);if(!cmx_payload(g,a[3],n))return;
    }
    ++g->counts.depth;
    if(g->build_tree&&g->original.startElementNs)g->original.startElementNs(opaque,local,prefix,uri,namespace_count,namespaces,attribute_count,defaulted,attributes);
}
static void cmx_end_element(void *opaque,const xmlChar *local,const xmlChar *prefix,const xmlChar *uri) {
    cmx_guard *g=cmx_guard_for(opaque);if(!g||g->failure->code)return;
    if(!g->counts.depth){cmx_stop(g,CMX_PARSE,"XML element state is invalid");return;}
    if(!cmx_event_count(g))return;
    if(g->build_tree&&g->original.endElementNs)g->original.endElementNs(opaque,local,prefix,uri);
    --g->counts.depth;
}
static void cmx_text(void *opaque,const xmlChar *text,int length) {
    cmx_guard *g=cmx_guard_for(opaque);if(!g||g->failure->code)return;
    if(length<0){cmx_stop(g,CMX_PROVIDER,"XML provider returned a negative text length");return;}
    if(!cmx_event_count(g)||!cmx_payload(g,text,(size_t)length))return;
    if(g->build_tree&&g->original.characters)g->original.characters(opaque,text,length);
}
static void cmx_cdata(void *opaque,const xmlChar *text,int length) {
    cmx_guard *g=cmx_guard_for(opaque);if(!g||g->failure->code)return;
    if(length<0){cmx_stop(g,CMX_PROVIDER,"XML provider returned a negative CDATA length");return;}
    if(!cmx_event_count(g)||!cmx_payload(g,text,(size_t)length))return;
    if(g->build_tree&&g->original.cdataBlock)g->original.cdataBlock(opaque,text,length);
}
static void cmx_comment(void *opaque,const xmlChar *text) {
    cmx_guard *g=cmx_guard_for(opaque);size_t n;if(!g||g->failure->code)return;
    if(!cmx_measure(text,CMX_PAYLOAD_LIMIT,&n)){cmx_stop(g,CMX_LIMIT,"XML comment exceeds the byte limit");return;}
    if(!cmx_event_count(g)||!cmx_payload(g,text,n))return;
    if(g->build_tree&&g->original.comment)g->original.comment(opaque,text);
}
static void cmx_pi(void *opaque,const xmlChar *target,const xmlChar *text) {
    cmx_guard *g=cmx_guard_for(opaque);size_t n;if(!g||g->failure->code)return;
    if(!cmx_name(g,target))return;
    if(!cmx_measure(text,CMX_PAYLOAD_LIMIT,&n)){cmx_stop(g,CMX_LIMIT,"XML instruction exceeds the byte limit");return;}
    if(!cmx_event_count(g)||!cmx_payload(g,text,n))return;
    if(g->build_tree&&g->original.processingInstruction)g->original.processingInstruction(opaque,target,text);
}

static void cmx_install_sax(xmlSAXHandler *sax) {
    sax->initialized=XML_SAX2_MAGIC;sax->startDocument=cmx_start_document;sax->endDocument=cmx_end_document;
    sax->internalSubset=cmx_subset;sax->externalSubset=cmx_subset;sax->entityDecl=cmx_entity_decl;
    sax->attributeDecl=cmx_attribute_decl;sax->elementDecl=cmx_element_decl;sax->notationDecl=cmx_notation_decl;
    sax->unparsedEntityDecl=cmx_unparsed_decl;sax->getEntity=cmx_get_entity;sax->getParameterEntity=cmx_parameter_entity;
    sax->resolveEntity=cmx_resolve_entity;sax->startElementNs=cmx_start_element;sax->endElementNs=cmx_end_element;
    sax->characters=cmx_text;sax->ignorableWhitespace=cmx_text;sax->cdataBlock=cmx_cdata;
    sax->comment=cmx_comment;sax->processingInstruction=cmx_pi;
    sax->startElement=NULL;sax->endElement=NULL;sax->reference=NULL;
    sax->warning=NULL;sax->error=NULL;sax->fatalError=NULL;sax->serror=NULL;
}
static int cmx_parse_pass(const unsigned char *bytes,size_t n,int tree,cmx_error *failure,
                          xmlDoc **out,cmx_counts *counts) {
    xmlParserCtxt *ctxt;xmlSAXHandler sax;cmx_guard guard;xmlDoc *doc;int accepted;
    memset(&guard,0,sizeof(guard));memset(&sax,0,sizeof(sax));cmx_install_sax(&sax);
    ctxt=xmlNewSAXParserCtxt(tree?NULL:&sax,NULL);
    if(!ctxt){cmx_record(failure,CMX_MEMORY,"XML parser context allocation failed");return 0;}
    guard.ctxt=ctxt;guard.failure=failure;guard.input_size=n;guard.build_tree=tree;
    if(tree){guard.original=*xmlCtxtGetSaxHandler(ctxt);sax=guard.original;cmx_install_sax(&sax);}
    xmlCtxtSetPrivate(ctxt,&guard);xmlCtxtSetErrorHandler(ctxt,cmx_provider_error,failure);
    xmlCtxtSetResourceLoader(ctxt,cmx_deny_resource,failure);xmlCtxtSetMaxAmplification(ctxt,5);
    if(xmlCtxtSetSaxHandler(ctxt,&sax)!=0||xmlCtxtSetOptions(ctxt,CMX_SAFE_OPTIONS)!=0){
        cmx_record(failure,CMX_PROVIDER,"XML provider does not support the fixed parsing policy");
        xmlFreeParserCtxt(ctxt);return 0;
    }
    /* Public API. Pinned reset preserves SAX/userData/private/error/loader
     * hooks; exact SetOptions clears deprecated defaults. ReadMemory selects
     * UTF-8 explicitly and borrows only this owned immutable input copy. */
    doc=xmlCtxtReadMemory(ctxt,(const char *)bytes,(int)n,NULL,"UTF-8",CMX_SAFE_OPTIONS);
    accepted=!failure->code&&xmlCtxtGetStatus(ctxt)==0&&xmlCtxtGetOptions(ctxt)==CMX_SAFE_OPTIONS&&
        guard.starts==1&&guard.ends==1&&guard.completed_input&&!guard.counts.depth&&guard.roots==1&&(!tree||doc);
    if(!accepted&&!failure->code)cmx_record(failure,CMX_PARSE,"XML parse did not complete cleanly");
    if(accepted&&counts)*counts=guard.counts;
    xmlFreeParserCtxt(ctxt);
    if(!accepted||!tree){xmlFreeDoc(doc);doc=NULL;}
    if(out)*out=doc;else xmlFreeDoc(doc);
    return accepted;
}
static void cmx_string_clear(cmx_string *s) {free(s->bytes);memset(s,0,sizeof(*s));}
static int cmx_string_copy(cmx_string *out,const xmlChar *input,size_t limit,size_t *budget,cmx_error *f) {
    size_t n;char *copy;
    if(!cmx_measure(input,limit,&n)||*budget>CMX_PAYLOAD_LIMIT||n>CMX_PAYLOAD_LIMIT-*budget){
        cmx_record(f,CMX_LIMIT,"XML copied snapshot exceeds its byte limit");return 0;
    }
    copy=(char *)malloc(n+1);
    if(!copy){cmx_record(f,CMX_MEMORY,"XML snapshot allocation failed");return 0;}
    if(n)memcpy(copy,input,n);
    copy[n]=0;out->bytes=copy;out->size=n;*budget+=n;return 1;
}
static void cmx_event_clear(cmx_event *event) {
    size_t i;cmx_string_clear(&event->local);cmx_string_clear(&event->prefix);
    cmx_string_clear(&event->uri);cmx_string_clear(&event->value);
    for(i=0;i<event->attribute_count;++i){cmx_attribute *a=event->attributes+i;
        cmx_string_clear(&a->local);cmx_string_clear(&a->prefix);cmx_string_clear(&a->uri);cmx_string_clear(&a->value);
    }
    free(event->attributes);memset(event,0,sizeof(*event));
}
static int cmx_copy_reader_fields(xmlTextReader *r,cmx_string *local,cmx_string *prefix,
        cmx_string *uri,cmx_string *value,size_t *budget,cmx_error *f) {
    return cmx_string_copy(local,xmlTextReaderConstLocalName(r),CMX_NAME_LIMIT,budget,f)&&
        cmx_string_copy(prefix,xmlTextReaderConstPrefix(r),CMX_NAME_LIMIT,budget,f)&&
        cmx_string_copy(uri,xmlTextReaderConstNamespaceUri(r),CMX_NAME_LIMIT,budget,f)&&
        cmx_string_copy(value,xmlTextReaderConstValue(r),CMX_PAYLOAD_LIMIT,budget,f);
}
static int cmx_capture_event(cmx_reader *owner,cmx_event *event) {
    xmlTextReader *r=owner->native;cmx_error *f=&owner->failure;int count,i;
    event->type=xmlTextReaderNodeType(r);event->depth=xmlTextReaderDepth(r);event->empty=xmlTextReaderIsEmptyElement(r);
    event->has_value=xmlTextReaderHasValue(r);count=xmlTextReaderAttributeCount(r);
    if(event->type<=0||event->type==XML_READER_TYPE_DOCUMENT_TYPE||event->type==XML_READER_TYPE_ENTITY_REFERENCE||
       event->depth<0||event->depth>(int)CMX_DEPTH_LIMIT||event->empty<0||event->has_value<0||count<0||count>(int)CMX_ATTRIBUTE_LIMIT){
        cmx_record(f,CMX_PROVIDER,"XML reader returned an unsupported event or invalid bounds");return 0;
    }
    if(!cmx_copy_reader_fields(r,&event->local,&event->prefix,&event->uri,&event->value,&event->copied_bytes,f))return 0;
    if(count){
        event->attributes=(cmx_attribute *)calloc((size_t)count,sizeof(*event->attributes));
        if(!event->attributes){cmx_record(f,CMX_MEMORY,"XML attribute snapshot allocation failed");return 0;}
        event->attribute_count=(size_t)count;
    }
    for(i=0;i<count;++i){cmx_attribute *a=event->attributes+i;
        if(xmlTextReaderMoveToAttributeNo(r,i)!=1){cmx_record(f,CMX_PROVIDER,"XML reader could not select an attribute");return 0;}
        a->namespace_declaration=xmlTextReaderIsNamespaceDecl(r);
        if(a->namespace_declaration<0||!cmx_copy_reader_fields(r,&a->local,&a->prefix,&a->uri,&a->value,&event->copied_bytes,f))return 0;
    }
    if(count&&xmlTextReaderMoveToElement(r)!=1){cmx_record(f,CMX_PROVIDER,"XML reader could not restore its element cursor");return 0;}
    return !f->code;
}
static void cmx_reader_release(cmx_reader *owner) {
    cmx_event_clear(&owner->current);
    if(owner->native)xmlFreeTextReader(owner->native);
    owner->native=NULL;free(owner->input);owner->input=NULL;owner->input_size=0;
}
static void cmx_reader_destroy(void *object) {cmx_reader *r=(cmx_reader *)object;cmx_reader_release(r);free(r);}
static int cmx_reader_defaults(cmx_error *failure) {
    /* The pinned Reader constructor can copy an ignorableWhitespace callback
     * selected by an inherited deprecated keep-blanks default. Its later
     * option reset does not restore that callback. Detect the state through a
     * fresh public context; do not mutate globals or inspect Reader internals. */
    xmlParserCtxt *probe=xmlNewParserCtxt();int options;
    if(!probe){cmx_record(failure,CMX_MEMORY,"XML reader policy probe allocation failed");return 0;}
    options=xmlCtxtGetOptions(probe);xmlFreeParserCtxt(probe);
    if(options<0||(options&XML_PARSE_NOBLANKS)){
        cmx_record(failure,CMX_PROVIDER,"XML Reader requires the default whitespace-preserving provider state");return 0;
    }
    return 1;
}
static int cmx_reader_open(cmx_reader *owner,const cm_host_value *input,int64_t count) {
    if(!cmx_input_copy(input,count,&owner->input,&owner->input_size,&owner->failure)||
       !cmx_parse_pass(owner->input,owner->input_size,0,&owner->failure,NULL,NULL)||
       !cmx_reader_defaults(&owner->failure))goto failed;
    owner->native=xmlReaderForMemory((const char *)owner->input,(int)owner->input_size,NULL,"UTF-8",CMX_SAFE_OPTIONS);
    if(!owner->native){cmx_record(&owner->failure,CMX_MEMORY,"XML reader allocation failed");goto failed;}
    /* The complete immutable input already passed SAX policy. Install these
     * immediately after construction and before the first cursor read. */
    xmlTextReaderSetResourceLoader(owner->native,cmx_deny_resource,&owner->failure);
    xmlTextReaderSetStructuredErrorHandler(owner->native,cmx_provider_error,&owner->failure);
    xmlTextReaderSetMaxAmplification(owner->native,5);owner->state=CMX_READY;return 1;
failed:
    cmx_reader_release(owner);owner->state=CMX_FAILED;return 0;
}
static int cmx_reader_step(cmx_reader *owner) {
    int rc;cmx_event next;memset(&next,0,sizeof(next));
    if(owner->state==CMX_EOF)return 0;
    if(owner->state==CMX_FAILED)return -1;
    cmx_event_clear(&owner->current);owner->state=CMX_READY;
    rc=xmlTextReaderRead(owner->native);
    cmx_provider_error(&owner->failure,xmlTextReaderGetLastError(owner->native));
    if(owner->failure.code||rc<0){cmx_record(&owner->failure,CMX_PARSE,"XML reader failed");goto failed;}
    if(rc==0){owner->state=CMX_EOF;return 0;}
    if(owner->events>=CMX_EVENT_LIMIT){cmx_record(&owner->failure,CMX_LIMIT,"XML reader event limit exceeded");goto failed;}
    ++owner->events;
    if(!cmx_capture_event(owner,&next))goto failed;
    owner->current=next;owner->state=CMX_CURRENT;return 1;
failed:
    cmx_event_clear(&next);cmx_reader_release(owner);owner->state=CMX_FAILED;return -1;
}

static int cmx_tree_payload(cmx_guard *g,const xmlChar *text) {
    size_t n;if(!cmx_measure(text,CMX_PAYLOAD_LIMIT,&n)){
        cmx_stop(g,CMX_LIMIT,"XML tree payload exceeds the byte limit");return 0;
    }return cmx_payload(g,text,n);
}
static int cmx_inspect_tree(xmlDoc *doc,cmx_error *failure,size_t *elements) {
    xmlNode *node;cmx_guard g;unsigned level=1;
    memset(&g,0,sizeof(g));g.failure=failure;
    if(!doc||doc->intSubset||doc->extSubset){cmx_record(failure,CMX_DOCTYPE,"XML tree contains an unsupported DTD");return 0;}
    for(node=doc->children;node;){
        if(!cmx_event_count(&g))return 0;
        if(node->type==XML_ELEMENT_NODE){
            xmlAttr *attr;xmlNs *ns;size_t local_attributes=0;
            if(level>CMX_DEPTH_LIMIT||!cmx_name(&g,node->name)||
               (node->ns&&(!cmx_name(&g,node->ns->prefix)||!cmx_name(&g,node->ns->href)))||
               !cmx_add(&g,&g.counts.elements,1,CMX_ELEMENT_LIMIT,"XML tree element limit exceeded")){
                cmx_record(failure,CMX_LIMIT,"XML tree depth or name limit exceeded");return 0;
            }
            for(ns=node->nsDef;ns;ns=ns->next){
                if(!cmx_name(&g,ns->prefix)||!cmx_name(&g,ns->href)||
                   !cmx_add(&g,&local_attributes,1,CMX_ATTRIBUTE_LIMIT,"XML tree namespace limit exceeded"))return 0;
            }
            for(attr=node->properties;attr;attr=attr->next){
                xmlNode *part;
                if(!cmx_add(&g,&local_attributes,1,CMX_ATTRIBUTE_LIMIT,"XML tree attribute limit exceeded")||
                   !cmx_name(&g,attr->name)||(attr->ns&&(!cmx_name(&g,attr->ns->prefix)||!cmx_name(&g,attr->ns->href))))return 0;
                for(part=attr->children;part;part=part->next){
                    if(part->type!=XML_TEXT_NODE||part->children){cmx_record(failure,CMX_PROVIDER,"XML attribute contains an unsupported node");return 0;}
                    if(!cmx_tree_payload(&g,part->content))return 0;
                }
            }
            if(!cmx_add(&g,&g.counts.attributes,local_attributes,CMX_TOTAL_ATTRIBUTE_LIMIT,"XML tree aggregate attribute limit exceeded"))return 0;
        }else if(node->type==XML_TEXT_NODE||node->type==XML_CDATA_SECTION_NODE||
                 node->type==XML_COMMENT_NODE||node->type==XML_PI_NODE){
            if(node->children||!cmx_name(&g,node->name)||!cmx_tree_payload(&g,node->content))return 0;
        }else{cmx_record(failure,CMX_PROVIDER,"XML tree contains an unsupported node kind");return 0;}
        if(node->children){node=node->children;++level;continue;}
        while(node&&!node->next){
            if(node->parent==(xmlNode *)doc){node=NULL;break;}
            node=node->parent;if(level)--level;
        }
        if(node)node=node->next;
    }
    *elements=g.counts.elements;return !failure->code;
}
static void cmx_document_release(cmx_document *owner) {
    if(owner->native)xmlFreeDoc(owner->native);
    owner->native=NULL;
    cmx_string_clear(&owner->root_local);cmx_string_clear(&owner->root_prefix);cmx_string_clear(&owner->root_uri);
    owner->elements=0;
}
static void cmx_document_destroy(void *object) {cmx_document *d=(cmx_document *)object;cmx_document_release(d);free(d);}
static int cmx_document_parse(cmx_document *owner,const cm_host_value *input,int64_t count) {
    unsigned char *bytes=NULL;size_t n=0,budget=0;xmlNode *root;cmx_counts preflight,second;
    owner->attempted=1;
    if(!cmx_input_copy(input,count,&bytes,&n,&owner->failure)||
       !cmx_parse_pass(bytes,n,0,&owner->failure,NULL,&preflight)||
       !cmx_parse_pass(bytes,n,1,&owner->failure,&owner->native,&second))goto failed;
    if(preflight.elements!=second.elements||preflight.attributes!=second.attributes||
       !cmx_inspect_tree(owner->native,&owner->failure,&owner->elements)||owner->elements!=preflight.elements){
        cmx_record(&owner->failure,CMX_PROVIDER,"XML two-pass tree verification failed");goto failed;
    }
    root=xmlDocGetRootElement(owner->native);
    if(!root){cmx_record(&owner->failure,CMX_PARSE,"XML document has no root element");goto failed;}
    if(!cmx_string_copy(&owner->root_local,root->name,CMX_NAME_LIMIT,&budget,&owner->failure)||
       !cmx_string_copy(&owner->root_prefix,root->ns?root->ns->prefix:NULL,CMX_NAME_LIMIT,&budget,&owner->failure)||
       !cmx_string_copy(&owner->root_uri,root->ns?root->ns->href:NULL,CMX_NAME_LIMIT,&budget,&owner->failure))goto failed;
    free(bytes);return 1;
failed:
    free(bytes);cmx_document_release(owner);return 0;
}
static int cmx_snapshot(cm_host_value *out,const cmx_string *value,char *error,size_t cap) {
    return cm_host_return_string(out,value->bytes?value->bytes:"",value->size,error,cap);
}
static int cmx_error_value(const char *operation,const cmx_error *f,cm_host_value *out,char *error,size_t cap) {
    if(!strcmp(operation,"error_code"))return cmx_integer(out,f->code);
    if(!strcmp(operation,"error_text"))return cm_host_return_string(out,f->message,strlen(f->message),error,cap);
    if(!strcmp(operation,"error_line"))return cmx_integer(out,f->line);
    if(!strcmp(operation,"error_column"))return cmx_integer(out,f->column);
    if(!strcmp(operation,"provider_error_code"))return cmx_integer(out,f->provider_code);
    return -1;
}
static int cmx_copy_value(cm_host_context *context,const cmx_string *s,cm_host_value *buffer,
                         int64_t capacity,cm_host_value *result,char *error,size_t cap) {
    if(buffer->kind!=CM_HOST_BYTES||capacity<0||(uint64_t)capacity>buffer->capacity||
       buffer->capacity>CM_HOST_MAX_BUFFER||(!buffer->data&&buffer->capacity))
        return cmx_bad(context,error,cap,EINVAL,"XML copy destination has invalid bounds");
    if((uint64_t)capacity<s->size)return cmx_bad(context,error,cap,ENOBUFS,"XML copy destination is too small; no bytes were written");
    if(s->size)memcpy(buffer->data,s->bytes,s->size);
    buffer->size=s->size;return cmx_integer(result,(int64_t)s->size);
}

#endif

int cm_xml_call(cm_host_context *context,const char *operation,cm_host_value *a,
                cm_host_value *result,char *error,size_t capacity) {
    if(!operation)return cmx_bad(context,error,capacity,EINVAL,"missing XML operation");
    if(!strcmp(operation,"available")){
#if defined(CMOTIVE_HAVE_XML) && CMOTIVE_HAVE_XML
        return cmx_integer(result,cmx_provider_ready());
#else
        return cmx_integer(result,0);
#endif
    }
    if(!strcmp(operation,"version")){
#if defined(CMOTIVE_HAVE_XML) && CMOTIVE_HAVE_XML
        if(cmx_provider_ready())return cm_host_return_string(result,"2.15.4",6,error,capacity);
#endif
        return cm_host_return_string(result,"unavailable",11,error,capacity);
    }
#if defined(CMOTIVE_HAVE_XML) && CMOTIVE_HAVE_XML
    if(!cmx_provider_ready())return cmx_bad(context,error,capacity,ENOSYS,"XML requires the pinned private libxml2 profile");
    if(!strcmp(operation,"reader_new")||!strcmp(operation,"document_new")){
        int reader=!strcmp(operation,"reader_new");void *object=calloc(1,reader?sizeof(cmx_reader):sizeof(cmx_document));int64_t id;
        if(!object)return cmx_bad(context,error,capacity,ENOMEM,"XML owner allocation failed");
        id=cm_host_resource_add(context,reader?cmx_reader_tag:cmx_document_tag,object,
                                reader?cmx_reader_destroy:cmx_document_destroy,error,capacity);
        if(!id){free(object);return 0;}
        result->kind=CM_HOST_HANDLE;result->integer=id;return 1;
    }
    if(!strcmp(operation,"reader_close")||!strcmp(operation,"document_close")){
        int reader=!strcmp(operation,"reader_close");
        if(!cm_host_resource_close(context,a[0].integer,reader?cmx_reader_tag:cmx_document_tag,error,capacity)){
            cm_host_set_error(context,EINVAL);return 0;
        }
        return cmx_integer(result,1);
    }
    if(!strncmp(operation,"reader_",7)){
        cmx_reader *owner=(cmx_reader *)cm_host_resource_get(context,a[0].integer,cmx_reader_tag,error,capacity);
        const char *op=operation+7;int handled;
        if(!owner){cm_host_set_error(context,EINVAL);return 0;}
        handled=cmx_error_value(op,&owner->failure,result,error,capacity);if(handled>=0)return handled;
        if(!strcmp(op,"is_open"))return cmx_integer(result,owner->native!=NULL);
        if(!strcmp(op,"open")){
            int ok;if(owner->state!=CMX_EMPTY)return cmx_bad(context,error,capacity,EINVAL,"XML Reader.OpenBytes requires an unused or explicitly closed owner");
            ok=cmx_reader_open(owner,&a[1],a[2].integer);cm_host_set_error(context,cmx_errno(&owner->failure));return cmx_integer(result,ok);
        }
        if(!strcmp(op,"read")){
            int rc;if(owner->state==CMX_EMPTY)return cmx_bad(context,error,capacity,EINVAL,"XML reader is not open");
            rc=cmx_reader_step(owner);cm_host_set_error(context,cmx_errno(&owner->failure));return cmx_integer(result,rc);
        }
        if(owner->state!=CMX_CURRENT)return cmx_bad(context,error,capacity,EINVAL,"XML reader getter requires a current event");
        if(!strcmp(op,"node_type"))return cmx_integer(result,owner->current.type);
        if(!strcmp(op,"depth"))return cmx_integer(result,owner->current.depth);
        if(!strcmp(op,"empty"))return cmx_integer(result,owner->current.empty);
        if(!strcmp(op,"has_value"))return cmx_integer(result,owner->current.has_value);
        if(!strcmp(op,"local_name"))return cmx_snapshot(result,&owner->current.local,error,capacity);
        if(!strcmp(op,"prefix"))return cmx_snapshot(result,&owner->current.prefix,error,capacity);
        if(!strcmp(op,"namespace_uri"))return cmx_snapshot(result,&owner->current.uri,error,capacity);
        if(!strcmp(op,"value"))return cmx_snapshot(result,&owner->current.value,error,capacity);
        if(!strcmp(op,"value_bytes"))return cmx_integer(result,(int64_t)owner->current.value.size);
        if(!strcmp(op,"value_copy"))return cmx_copy_value(context,&owner->current.value,&a[1],a[2].integer,result,error,capacity);
        if(!strcmp(op,"attribute_count"))return cmx_integer(result,(int64_t)owner->current.attribute_count);
        if(!strncmp(op,"attr_",5)){
            cmx_attribute *attribute;
            if(a[1].integer<0||(uint64_t)a[1].integer>=owner->current.attribute_count)
                return cmx_bad(context,error,capacity,EINVAL,"XML attribute index is outside the current snapshot");
            attribute=owner->current.attributes+(size_t)a[1].integer;
            if(!strcmp(op,"attr_local_name"))return cmx_snapshot(result,&attribute->local,error,capacity);
            if(!strcmp(op,"attr_prefix"))return cmx_snapshot(result,&attribute->prefix,error,capacity);
            if(!strcmp(op,"attr_namespace_uri"))return cmx_snapshot(result,&attribute->uri,error,capacity);
            if(!strcmp(op,"attr_value"))return cmx_snapshot(result,&attribute->value,error,capacity);
            if(!strcmp(op,"attr_namespace_declaration"))return cmx_integer(result,attribute->namespace_declaration);
            if(!strcmp(op,"attr_value_bytes"))return cmx_integer(result,(int64_t)attribute->value.size);
            if(!strcmp(op,"attr_value_copy"))return cmx_copy_value(context,&attribute->value,&a[2],a[3].integer,result,error,capacity);
        }
    }else if(!strncmp(operation,"document_",9)){
        cmx_document *owner=(cmx_document *)cm_host_resource_get(context,a[0].integer,cmx_document_tag,error,capacity);
        const char *op=operation+9;int handled;
        if(!owner){cm_host_set_error(context,EINVAL);return 0;}
        handled=cmx_error_value(op,&owner->failure,result,error,capacity);if(handled>=0)return handled;
        if(!strcmp(op,"is_open"))return cmx_integer(result,owner->native!=NULL);
        if(!strcmp(op,"parse")){
            int ok;if(owner->attempted)return cmx_bad(context,error,capacity,EINVAL,"XML Document.ParseBytes requires an unused or explicitly closed owner");
            ok=cmx_document_parse(owner,&a[1],a[2].integer);cm_host_set_error(context,cmx_errno(&owner->failure));return cmx_integer(result,ok);
        }
        if(!owner->native)return cmx_bad(context,error,capacity,EINVAL,"XML document getter requires a successful parse");
        if(!strcmp(op,"root_local_name"))return cmx_snapshot(result,&owner->root_local,error,capacity);
        if(!strcmp(op,"root_prefix"))return cmx_snapshot(result,&owner->root_prefix,error,capacity);
        if(!strcmp(op,"root_namespace_uri"))return cmx_snapshot(result,&owner->root_uri,error,capacity);
        if(!strcmp(op,"element_count"))return cmx_integer(result,(int64_t)owner->elements);
    }
    return cmx_bad(context,error,capacity,EINVAL,"unsupported managed XML operation");
#else
    (void)a;return cmx_bad(context,error,capacity,ENOSYS,"XML services require the external XML dependency profile");
#endif
}
