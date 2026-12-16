/* HTTP/mail/Telnet clients for the interpreter edition. Boost License 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "host_extensions.h"
#ifdef CMOTIVE_HAVE_NETWORK
#include <curl/curl.h>
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#if defined(_WIN32)
#include <windows.h>
static INIT_ONCE curl_once=INIT_ONCE_STATIC_INIT;
static CURLcode curl_init_status=CURLE_FAILED_INIT;
static BOOL CALLBACK curl_initialize(PINIT_ONCE a,PVOID b,PVOID *c) {
    (void)a;(void)b;(void)c;curl_init_status=curl_global_init(CURL_GLOBAL_DEFAULT);return TRUE;
}
static void initialize(void){InitOnceExecuteOnce(&curl_once,curl_initialize,NULL,NULL);}
#else
#include <pthread.h>
static pthread_once_t curl_once=PTHREAD_ONCE_INIT;
static CURLcode curl_init_status=CURLE_FAILED_INIT;
static void curl_initialize(void){curl_init_status=curl_global_init(CURL_GLOBAL_DEFAULT);}
static void initialize(void){(void)pthread_once(&curl_once,curl_initialize);}
#endif

#define TRANSFER_TYPE "cmotive.network.transfer.v1"
#define HEADER_LIMIT 65536u
#define HEADER_COUNT 256u
enum {P_HTTP=1,P_SMTP,P_POP3,P_IMAP,P_TELNET};
typedef struct transfer {
    CURL *easy;
    int protocol,allow_plaintext;
    long connect_ms,total_ms,http_version,redirects;
    size_t body_limit,header_limit;
    char *username,*password,*ca_file,*sender,*effective_url;
    struct curl_slist *request_headers,*recipients;
    size_t request_header_bytes,request_header_count,recipient_count;
    unsigned char *body,*headers;
    size_t body_size,body_capacity,header_size,header_capacity;
    const unsigned char *upload;
    size_t upload_size,upload_position;
    CURLcode transport;
    long status,negotiated;
    int response_overflow;
} transfer;
static const char *text(const cm_host_value *v){return v->data?(const char*)v->data:"";}
static int control_free(const char *s,int allow_tab) {
    const unsigned char *p=(const unsigned char*)s;
    for(;*p;p++)if((*p<32&&(!allow_tab||*p!=9))||*p==127)return 0;
    return 1;
}
static int token(const char *s) {
    const unsigned char *p=(const unsigned char*)s;
    if(!*p)return 0;
    for(;*p;p++)if(!((*p>='0'&&*p<='9')||(*p>='A'&&*p<='Z')||(*p>='a'&&*p<='z')||strchr("!#$%&'*+-.^_`|~",*p)))return 0;
    return 1;
}
static int https_url(const char *s) {
    static const char pattern[]="https:";size_t i;
    for(i=0;i<6;i++){unsigned char ch=(unsigned char)s[i];if(ch>='A'&&ch<='Z')ch=(unsigned char)(ch+32);if(ch!=(unsigned char)pattern[i])return 0;}return 1;
}
static int mailbox(const char *s,int empty_ok) {
    const unsigned char *p=(const unsigned char*)s;
    if(!*p)return empty_ok;
    if(strlen(s)>254)return 0;
    for(;*p;p++)if(*p<=32||*p>=127||*p=='<'||*p=='>')return 0;
    return 1;
}
static void clear_response(transfer *t) {
    free(t->body);free(t->headers);free(t->effective_url);
    t->body=t->headers=NULL;t->effective_url=NULL;
    t->body_size=t->body_capacity=t->header_size=t->header_capacity=0;
    t->status=t->negotiated=0;t->transport=CURLE_OK;t->response_overflow=0;
}
static void wipe_free(char *s){if(s){volatile unsigned char *p=(volatile unsigned char*)s;size_t n=strlen(s);while(n--)*p++=0;free(s);}}
static void destroy(void *object) {
    transfer *t=(transfer*)object;
    curl_easy_cleanup(t->easy);curl_slist_free_all(t->request_headers);curl_slist_free_all(t->recipients);
    free(t->username);wipe_free(t->password);free(t->ca_file);free(t->sender);clear_response(t);free(t);
}
static int replace(char **target,const char *value,int secret,char *e,size_t c) {
    size_t n=strlen(value);char *copy=(char*)malloc(n+1);
    if(!copy)return cm_host_fail(e,c,"out of memory configuring network client");
    memcpy(copy,value,n+1);if(secret)wipe_free(*target);else free(*target);*target=copy;return 1;
}
static size_t append_data(unsigned char **data,size_t *used,size_t *capacity,size_t limit,const char *input,size_t n) {
    size_t need,new_capacity;unsigned char *next;
    if(n>limit-*used)return 0;
    need=*used+n+1;
    if(need>*capacity){new_capacity=*capacity?*capacity:1024;while(new_capacity<need){if(new_capacity>(limit+1)/2){new_capacity=limit+1;break;}new_capacity*=2;}
        if(new_capacity>limit+1)new_capacity=limit+1;
        next=(unsigned char*)realloc(*data,new_capacity);if(!next)return 0;*data=next;*capacity=new_capacity;}
    if(n)memcpy(*data+*used,input,n);
    *used+=n;(*data)[*used]=0;return n;
}
static size_t write_body(char *p,size_t size,size_t count,void *data) {
    transfer *t=(transfer*)data;size_t n,done;
    if(size&&count>SIZE_MAX/size){t->response_overflow=1;return 0;}n=size*count;
    if(!n)return 0;
    done=append_data(&t->body,&t->body_size,&t->body_capacity,t->body_limit,p,n);
    if(done!=n)t->response_overflow=1;
    return done;
}
static size_t write_header(char *p,size_t size,size_t count,void *data) {
    transfer *t=(transfer*)data;size_t n,done;
    if(size&&count>SIZE_MAX/size){t->response_overflow=1;return 0;}n=size*count;
    if(!n)return 0;
    if(memchr(p,0,n)){t->response_overflow=1;return 0;}
    done=append_data(&t->headers,&t->header_size,&t->header_capacity,t->header_limit,p,n);
    if(done!=n)t->response_overflow=1;
    return done;
}
static size_t read_upload(char *p,size_t size,size_t count,void *data) {
    transfer *t=(transfer*)data;size_t n;
    if(size&&count>SIZE_MAX/size)return CURL_READFUNC_ABORT;
    n=size*count;if(n>t->upload_size-t->upload_position)n=t->upload_size-t->upload_position;
    if(n)memcpy(p,t->upload+t->upload_position,n);
    t->upload_position+=n;return n;
}
static int seek_upload(void *data,curl_off_t offset,int origin) {
    transfer *t=(transfer*)data;curl_off_t base;
    if(origin==SEEK_SET)base=0;
    else if(origin==SEEK_CUR)base=(curl_off_t)t->upload_position;
    else if(origin==SEEK_END)base=(curl_off_t)t->upload_size;
    else return CURL_SEEKFUNC_FAIL;
    if(offset < -base || offset > (curl_off_t)t->upload_size-base)return CURL_SEEKFUNC_FAIL;
    t->upload_position=(size_t)(base+offset);return CURL_SEEKFUNC_OK;
}
static int validate_url(transfer *t,const char *url,char *e,size_t c) {
    CURLU *u;CURLUcode rc;char *scheme=NULL,*user=NULL,*password=NULL,*host=NULL;int ok=0;
    if(!*url||strlen(url)>8192||!control_free(url,0))return cm_host_fail(e,c,"network URL is empty, too long or contains control characters");
    u=curl_url();if(!u)return cm_host_fail(e,c,"out of memory parsing network URL");
    rc=curl_url_set(u,CURLUPART_URL,url,0);
    if(rc==CURLUE_OK&&curl_url_get(u,CURLUPART_SCHEME,&scheme,0)==CURLUE_OK&&curl_url_get(u,CURLUPART_HOST,&host,0)==CURLUE_OK&&host&&*host) {
        ok=(t->protocol==P_HTTP&&(!strcmp(scheme,"http")||!strcmp(scheme,"https")))||
           (t->protocol==P_SMTP&&(!strcmp(scheme,"smtp")||!strcmp(scheme,"smtps")))||
           (t->protocol==P_POP3&&(!strcmp(scheme,"pop3")||!strcmp(scheme,"pop3s")))||
           (t->protocol==P_IMAP&&(!strcmp(scheme,"imap")||!strcmp(scheme,"imaps")))||
           (t->protocol==P_TELNET&&!strcmp(scheme,"telnet"));
        if(curl_url_get(u,CURLUPART_USER,&user,0)==CURLUE_OK||curl_url_get(u,CURLUPART_PASSWORD,&password,0)==CURLUE_OK)ok=0;
    }
    curl_free(scheme);curl_free(user);curl_free(password);curl_free(host);curl_url_cleanup(u);
    if(!ok)return cm_host_fail(e,c,"URL must use the selected protocol and omit embedded credentials");
    return 1;
}
static int method_allowed(const char *s) {
    return !strcmp(s,"GET")||!strcmp(s,"HEAD")||!strcmp(s,"POST")||!strcmp(s,"PUT")||!strcmp(s,"PATCH")||!strcmp(s,"DELETE")||!strcmp(s,"OPTIONS");
}
static int perform(cm_host_context *context,transfer *t,cm_host_value *a,cm_host_value *r,char *e,size_t c) {
    const char *method=text(&a[1]),*url=text(&a[2]);CURLcode rc=CURLE_OK;const char *protocols=NULL;char *effective=NULL;int overflow;
    if(a[4].integer<0||(uint64_t)a[4].integer>a[3].capacity)return cm_host_fail(e,c,"upload byte count exceeds managed buffer bounds");
    if(!validate_url(t,url,e,c))return 0;
    if(t->protocol==P_HTTP&&!method_allowed(method))return cm_host_fail(e,c,"HTTP method is not one of GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS");
    if((t->protocol==P_SMTP&&strcmp(method,"SEND"))||(t->protocol==P_TELNET&&strcmp(method,"EXCHANGE")))return cm_host_fail(e,c,"operation does not match the selected network protocol");
    if((t->protocol==P_POP3||t->protocol==P_IMAP)&&(!*method||strlen(method)>4096||!control_free(method,0)))return cm_host_fail(e,c,"mail command is empty, too long or contains control characters");
    if((t->protocol==P_POP3||t->protocol==P_IMAP)&&a[4].integer)return cm_host_fail(e,c,"mail read/command operation does not accept upload bytes");
    if(t->protocol==P_SMTP&&(!t->sender||!t->recipients))return cm_host_fail(e,c,"SMTP submission requires an envelope sender and at least one recipient");
    if(t->protocol==P_HTTP&&(!strcmp(method,"HEAD")||!strcmp(method,"GET"))&&a[4].integer)return cm_host_fail(e,c,"GET/HEAD request cannot contain upload bytes in this API");
    clear_response(t);curl_easy_reset(t->easy);
    t->upload=a[3].data;t->upload_size=(size_t)a[4].integer;t->upload_position=0;
    protocols=t->protocol==P_HTTP?"http,https":t->protocol==P_SMTP?"smtp,smtps":t->protocol==P_POP3?"pop3,pop3s":t->protocol==P_IMAP?"imap,imaps":"telnet";
#define SET(option,value) do {rc=curl_easy_setopt(t->easy,option,value);if(rc!=CURLE_OK)goto done;} while(0)
    SET(CURLOPT_URL,url);SET(CURLOPT_PROTOCOLS_STR,protocols);
    SET(CURLOPT_PROXY,""); /* No ambient proxy/credential policy. */
    SET(CURLOPT_NOSIGNAL,1L);SET(CURLOPT_CONNECTTIMEOUT_MS,t->connect_ms);SET(CURLOPT_TIMEOUT_MS,t->total_ms);
    SET(CURLOPT_SSL_VERIFYPEER,1L);SET(CURLOPT_SSL_VERIFYHOST,2L);SET(CURLOPT_SSLVERSION,(long)CURL_SSLVERSION_TLSv1_2);
    SET(CURLOPT_WRITEFUNCTION,write_body);SET(CURLOPT_WRITEDATA,t);
    SET(CURLOPT_HEADERFUNCTION,write_header);SET(CURLOPT_HEADERDATA,t);
    SET(CURLOPT_READFUNCTION,read_upload);SET(CURLOPT_READDATA,t);
    SET(CURLOPT_SEEKFUNCTION,seek_upload);SET(CURLOPT_SEEKDATA,t);
    if(t->username){SET(CURLOPT_USERNAME,t->username);SET(CURLOPT_PASSWORD,t->password?t->password:"");}
    if(t->ca_file&&*t->ca_file)SET(CURLOPT_CAINFO,t->ca_file);
    if(t->protocol==P_HTTP) {
        SET(CURLOPT_HTTP_VERSION,t->http_version);SET(CURLOPT_HTTPHEADER,t->request_headers);
        SET(CURLOPT_FOLLOWLOCATION,t->redirects?CURLFOLLOW_OBEYCODE:0L);SET(CURLOPT_MAXREDIRS,t->redirects);
        SET(CURLOPT_REDIR_PROTOCOLS_STR,https_url(url)?"https":"http,https");
        SET(CURLOPT_HTTP09_ALLOWED,0L);
        if(!strcmp(method,"HEAD"))SET(CURLOPT_NOBODY,1L);
        else if(!strcmp(method,"POST")) {
            SET(CURLOPT_POSTFIELDSIZE_LARGE,(curl_off_t)t->upload_size);
            SET(CURLOPT_POSTFIELDS,t->upload_size?(const char*)t->upload:"");
        } else if(strcmp(method,"GET")) {
            SET(CURLOPT_UPLOAD,1L);
            SET(CURLOPT_INFILESIZE_LARGE,(curl_off_t)t->upload_size);
        }
        SET(CURLOPT_CUSTOMREQUEST,method);
    } else if(t->protocol==P_SMTP) {
        SET(CURLOPT_USE_SSL,t->allow_plaintext?(long)CURLUSESSL_NONE:(long)CURLUSESSL_ALL);
        SET(CURLOPT_MAIL_FROM,t->sender);SET(CURLOPT_MAIL_RCPT,t->recipients);SET(CURLOPT_UPLOAD,1L);
        SET(CURLOPT_INFILESIZE_LARGE,(curl_off_t)t->upload_size);
    } else if(t->protocol==P_POP3||t->protocol==P_IMAP) {
        SET(CURLOPT_USE_SSL,t->allow_plaintext?(long)CURLUSESSL_NONE:(long)CURLUSESSL_ALL);
        /* DEFAULT uses the URL-selected LIST/RETR/FETCH behavior. */
        if(strcmp(method,"DEFAULT"))SET(CURLOPT_CUSTOMREQUEST,method);
    }
    rc=curl_easy_perform(t->easy);
    (void)curl_easy_getinfo(t->easy,CURLINFO_RESPONSE_CODE,&t->status);
    (void)curl_easy_getinfo(t->easy,CURLINFO_HTTP_VERSION,&t->negotiated);
    if(curl_easy_getinfo(t->easy,CURLINFO_EFFECTIVE_URL,&effective)==CURLE_OK&&effective) {
        if(!replace(&t->effective_url,effective,0,e,c)){rc=CURLE_OUT_OF_MEMORY;}
    }
done:
#undef SET
    t->upload=NULL;t->upload_size=t->upload_position=0;
    t->transport=rc;
    if(rc!=CURLE_OK) {
        overflow=t->response_overflow;
        free(t->body);free(t->headers);t->body=t->headers=NULL;t->body_size=t->header_size=t->body_capacity=t->header_capacity=0;
        t->response_overflow=overflow;cm_host_set_error(context,overflow?ENOBUFS:rc==CURLE_OPERATION_TIMEDOUT?ETIMEDOUT:EIO);
        r->integer=-(int64_t)rc;
    } else {cm_host_set_error(context,0);r->integer=0;}
    return 1;
}
int cm_transfer_call(cm_host_context *context,const char *op,cm_host_value *a,cm_host_value *r,char *e,size_t c) {
    transfer *t;const char *s;struct curl_slist *list;
    initialize();if(curl_init_status!=CURLE_OK)return cm_host_fail(e,c,"libcurl initialization failed");
    if(!strcmp(op,"capabilities")){s=curl_version();return cm_host_return_string(r,s,strlen(s),e,c);}
    if(!strcmp(op,"new")) {
        if(a[0].integer<P_HTTP||a[0].integer>P_TELNET)return cm_host_fail(e,c,"network client protocol must be 1=HTTP, 2=SMTP, 3=POP3, 4=IMAP, 5=Telnet");
        t=(transfer*)calloc(1,sizeof(*t));if(!t)return cm_host_fail(e,c,"out of memory creating network client");
        t->protocol=(int)a[0].integer;t->connect_ms=5000;t->total_ms=30000;t->body_limit=CM_HOST_MAX_BUFFER;t->header_limit=HEADER_LIMIT;
        t->http_version=CURL_HTTP_VERSION_NONE;t->easy=curl_easy_init();
        if(!t->easy){free(t);return cm_host_fail(e,c,"libcurl client creation failed");}
        r->integer=cm_host_resource_add(context,TRANSFER_TYPE,t,destroy,e,c);if(!r->integer){destroy(t);return 0;}return 1;
    }
    if(!strcmp(op,"close")){r->integer=0;return cm_host_resource_close(context,a[0].integer,TRANSFER_TYPE,e,c);}
    t=(transfer*)cm_host_resource_get(context,a[0].integer,TRANSFER_TYPE,e,c);if(!t)return 0;
    if(!strcmp(op,"limits")) {
        if(a[1].integer<1||a[1].integer>60000||a[2].integer<a[1].integer||a[2].integer>300000||a[3].integer<1||a[3].integer>CM_HOST_MAX_BUFFER||a[4].integer<1||a[4].integer>HEADER_LIMIT)return cm_host_fail(e,c,"network limits require connect 1..60000ms, total connect..300000ms, body 1..1048576, headers 1..65536");
        t->connect_ms=(long)a[1].integer;t->total_ms=(long)a[2].integer;t->body_limit=(size_t)a[3].integer;t->header_limit=(size_t)a[4].integer;return 1;
    }
    if(!strcmp(op,"credentials")) {
        char *user,*password;size_t un=a[1].size,pn=a[2].size;
        if(un>1024||pn>4096||!control_free(text(&a[1]),0)||!control_free(text(&a[2]),0))return cm_host_fail(e,c,"credentials exceed the limit or contain control characters");
        user=(char*)malloc(un+1);password=(char*)malloc(pn+1);
        if(!user||!password){free(user);free(password);return cm_host_fail(e,c,"out of memory setting credentials");}
        memcpy(user,text(&a[1]),un+1);memcpy(password,text(&a[2]),pn+1);
        free(t->username);wipe_free(t->password);t->username=user;t->password=password;return 1;
    }
    if(!strcmp(op,"ca_file")){if(a[1].size>4096||!control_free(text(&a[1]),0))return cm_host_fail(e,c,"CA path is too long or contains control characters");return replace(&t->ca_file,text(&a[1]),0,e,c);}
    if(!strcmp(op,"plaintext")) {
        if((t->protocol!=P_SMTP&&t->protocol!=P_POP3&&t->protocol!=P_IMAP)||(a[1].integer!=0&&a[1].integer!=1))return cm_host_fail(e,c,"plaintext option is a Boolean available only on mail clients");
        t->allow_plaintext=(int)a[1].integer;return 1;
    }
    if(!strcmp(op,"http_version")) {
        if(t->protocol!=P_HTTP)return cm_host_fail(e,c,"HTTP version requires an HTTP client");
        switch(a[1].integer){case 0:t->http_version=CURL_HTTP_VERSION_NONE;break;case 10:t->http_version=CURL_HTTP_VERSION_1_0;break;case 11:t->http_version=CURL_HTTP_VERSION_1_1;break;case 2:t->http_version=CURL_HTTP_VERSION_2_PRIOR_KNOWLEDGE;break;case 3:t->http_version=CURL_HTTP_VERSION_3ONLY;break;default:return cm_host_fail(e,c,"HTTP version must be 0, 10, 11, 2 or 3");}return 1;
    }
    if(!strcmp(op,"redirects")){if(t->protocol!=P_HTTP||a[1].integer<0||a[1].integer>10)return cm_host_fail(e,c,"HTTP redirect count must be 0..10");t->redirects=(long)a[1].integer;return 1;}
    if(!strcmp(op,"header")) {
        size_t n=a[1].size+a[2].size+2;char *line;
        if(t->protocol!=P_HTTP||!token(text(&a[1]))||!control_free(text(&a[2]),1)||n>HEADER_LIMIT-t->request_header_bytes||t->request_header_count>=HEADER_COUNT)return cm_host_fail(e,c,"invalid HTTP header or header limit exceeded");
        line=(char*)malloc(n+1);if(!line)return cm_host_fail(e,c,"out of memory creating HTTP header");
        memcpy(line,text(&a[1]),a[1].size);
        if(a[2].size){line[a[1].size]=':';line[a[1].size+1]=' ';memcpy(line+a[1].size+2,text(&a[2]),a[2].size+1);}
        else {line[a[1].size]=';';line[a[1].size+1]=0;}
        list=curl_slist_append(t->request_headers,line);free(line);if(!list)return cm_host_fail(e,c,"out of memory storing HTTP header");
        t->request_headers=list;t->request_header_bytes+=n;t->request_header_count++;return 1;
    }
    if(!strcmp(op,"headers_clear")){curl_slist_free_all(t->request_headers);t->request_headers=NULL;t->request_header_bytes=t->request_header_count=0;return 1;}
    if(!strcmp(op,"sender")){if(t->protocol!=P_SMTP||!mailbox(text(&a[1]),1))return cm_host_fail(e,c,"invalid SMTP envelope sender");return replace(&t->sender,text(&a[1]),0,e,c);}
    if(!strcmp(op,"recipient")) {
        if(t->protocol!=P_SMTP||!mailbox(text(&a[1]),0)||t->recipient_count>=100)return cm_host_fail(e,c,"invalid SMTP recipient or recipient limit exceeded");
        list=curl_slist_append(t->recipients,text(&a[1]));if(!list)return cm_host_fail(e,c,"out of memory storing SMTP recipient");t->recipients=list;t->recipient_count++;return 1;
    }
    if(!strcmp(op,"recipients_clear")){curl_slist_free_all(t->recipients);t->recipients=NULL;t->recipient_count=0;return 1;}
    if(!strcmp(op,"perform"))return perform(context,t,a,r,e,c);
    if(!strcmp(op,"status")){r->integer=t->status;return 1;}
    if(!strcmp(op,"error_code")){r->integer=t->transport;return 1;}
    if(!strcmp(op,"error_text")){s=t->response_overflow?"response exceeds the configured buffer limit":t->transport==CURLE_OK?"":curl_easy_strerror(t->transport);return cm_host_return_string(r,s,strlen(s),e,c);}
    if(!strcmp(op,"negotiated_http")){r->integer=t->negotiated==CURL_HTTP_VERSION_1_0?10:t->negotiated==CURL_HTTP_VERSION_1_1?11:t->negotiated==CURL_HTTP_VERSION_2_0?2:t->negotiated==CURL_HTTP_VERSION_3?3:0;return 1;}
    if(!strcmp(op,"effective_url")){s=t->effective_url?t->effective_url:"";return cm_host_return_string(r,s,strlen(s),e,c);}
    if(!strcmp(op,"body_size")){r->integer=(int64_t)t->body_size;return 1;}
    if(!strcmp(op,"body_read")) {
        size_t n,offset;
        if(a[2].integer<0||a[3].integer<0||(uint64_t)a[3].integer>a[1].capacity||(uint64_t)a[2].integer>t->body_size)return cm_host_fail(e,c,"response read exceeds managed buffer bounds or body range");
        offset=(size_t)a[2].integer;n=(size_t)a[3].integer;if(n>t->body_size-offset)n=t->body_size-offset;
        if(n)memcpy(a[1].data,t->body+offset,n);
        r->integer=(int64_t)n;return 1;
    }
    if(!strcmp(op,"response_headers"))return cm_host_return_string(r,t->headers?(const char*)t->headers:"",t->header_size,e,c);
    return cm_host_fail(e,c,"unknown network transfer operation");
}
#else
int cm_transfer_call(cm_host_context *context,const char *op,cm_host_value *a,cm_host_value *r,char *e,size_t c) {
    (void)context;(void)op;(void)a;(void)r;return cm_host_fail(e,c,"network clients require the compiled third-party network profile");
}
#endif
