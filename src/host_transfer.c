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
#include <time.h>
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
    int protocol,allow_plaintext,imap_require_rev2;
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
    const char *imap_error; /* Static local diagnostic; never a server/auth transcript. */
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
    t->status=t->negotiated=0;t->transport=CURLE_OK;t->response_overflow=0;t->imap_error=NULL;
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

/* Opt-in IMAP revision gating. This private session/cache belongs to one
 * synchronous logical operation and is never shared with transfer.easy.
 * The transfer deadline covers the phases below, not a hard wall deadline
 * for curl cleanup: the pinned provider can wait for LOGOUT and join its
 * threaded resolver separately. Do not use QUICK_EXIT in this interpreter. */
#define IMAP_REV2_LINE_LIMIT 8192u
#define IMAP_REV2_ATOM_LIMIT 256u
#define IMAP_REV2_ATOM_COUNT 256u
enum {R2_CAPABILITY=1,R2_ENABLE,R2_OPERATION,R2_DONE,R2_CLEANUP};
typedef struct imap_rev2_operation {
    transfer *owner;
    CURL *easy;
    char *root_url,*effective_url;
    const char *method,*url;
    int phase,armed,phase_prereqs,operation_started;
    curl_off_t pinned;
    int64_t deadline;
    size_t control_used,cleanup_used,line_size,line_limit;
    unsigned char line[IMAP_REV2_LINE_LIMIT];
    int cap_seen,cap_rev1,cap_rev2,enabled_rev2,last_tagged_ok;
    CURLcode failure;
    const char *failure_text;
    int failure_errno,response_overflow;
    unsigned char *body,*headers;
    size_t body_size,body_capacity,header_size,header_capacity;
    long status;
} imap_rev2_operation;

static void imap_rev2_fail(imap_rev2_operation *q,CURLcode code,const char *message) {
    if(q->failure!=CURLE_OK)return;
    q->failure=code;q->failure_text=message;
    q->failure_errno=code==CURLE_OPERATION_TIMEDOUT?ETIMEDOUT:code==CURLE_OUT_OF_MEMORY?ENOMEM:EIO;
}
static void imap_rev2_limit(imap_rev2_operation *q) {
    if(q->failure!=CURLE_OK)return;
    imap_rev2_fail(q,CURLE_WRITE_ERROR,"response exceeds the configured buffer limit");
    q->failure_errno=ENOBUFS;q->response_overflow=1;
}
static int imap_rev2_now(int64_t *value) {
#if defined(_WIN32)
    LARGE_INTEGER counter,frequency;
    long double milliseconds;
    if(!QueryPerformanceCounter(&counter)||!QueryPerformanceFrequency(&frequency)||
       counter.QuadPart<0||frequency.QuadPart<=0)return 0;
    milliseconds=(long double)counter.QuadPart*1000.0L/(long double)frequency.QuadPart;
    /* MSVC long double can be binary64, where INT64_MAX rounds to 2^63.
     * Reject that boundary conservatively before the signed integer cast. */
    if(milliseconds>=(long double)INT64_MAX)return 0;
    *value=(int64_t)milliseconds;
#else
    struct timespec now;
    if(clock_gettime(CLOCK_MONOTONIC,&now)||now.tv_sec<0||
       (uint64_t)now.tv_sec>((uint64_t)INT64_MAX-999u)/1000u)return 0;
    *value=(int64_t)now.tv_sec*1000+now.tv_nsec/1000000;
#endif
    return 1;
}
static int imap_rev2_remaining(imap_rev2_operation *q,long *remaining) {
    int64_t now,left;
    if(!imap_rev2_now(&now)) {
        imap_rev2_fail(q,CURLE_FAILED_INIT,"monotonic IMAP clock is unavailable");return 0;
    }
    left=q->deadline-now;
    if(left<=0) {
        imap_rev2_fail(q,CURLE_OPERATION_TIMEDOUT,"IMAP shared transfer budget expired");return 0;
    }
    if(left>LONG_MAX) {
        imap_rev2_fail(q,CURLE_FAILED_INIT,"IMAP transfer budget is out of range");return 0;
    }
    *remaining=(long)left;return 1;
}
static int imap_rev2_word(const unsigned char *s,size_t n,const char *word) {
    size_t i;if(n!=strlen(word))return 0;
    for(i=0;i<n;i++) {
        unsigned char ch=s[i],wanted=(unsigned char)word[i];
        if(ch>='a'&&ch<='z')ch=(unsigned char)(ch-'a'+'A');
        if(wanted>='a'&&wanted<='z')wanted=(unsigned char)(wanted-'a'+'A');
        if(ch!=wanted)return 0;
    }
    return 1;
}
static int imap_rev2_atom(unsigned char ch) {
    return ch>=33&&ch<=126&&!strchr("(){%*\"\\]",ch);
}
static int imap_rev2_atoms(const unsigned char *s,size_t n,size_t start,
                           int empty_ok,int *rev1,int *rev2) {
    size_t atoms=0,begin,i;
    *rev1=*rev2=0;
    if(start==n)return empty_ok;
    while(start<n) {
        if(s[start++]!=' '||start==n)return 0;
        if(++atoms>IMAP_REV2_ATOM_COUNT)return -1;
        begin=start;
        while(start<n&&s[start]!=' ')start++;
        if(start==begin)return 0;
        if(start-begin>IMAP_REV2_ATOM_LIMIT)return -1;
        for(i=begin;i<start;i++)if(!imap_rev2_atom(s[i]))return 0;
        if(imap_rev2_word(s+begin,start-begin,"IMAP4rev1"))*rev1=1;
        if(imap_rev2_word(s+begin,start-begin,"IMAP4rev2"))*rev2=1;
    }
    return 1;
}
/* Only structured, non-status response lines reach this detector. Human
 * OK/NO/BAD text may legitimately end in "{123}" and is classified first.
 * Return -1 for malformed literal/quoted data, 1 for an unquoted terminal literal
 * marker (including literal8), otherwise 0. Never consume literal payload. */
static int imap_rev2_literal(const unsigned char *s,size_t n) {
    size_t i,j;int quoted=0,escaped=0;
    for(i=0;i<n;i++) {
        if(quoted) {
            if(escaped)escaped=0;
            else if(s[i]=='\\')escaped=1;
            else if(s[i]=='"')quoted=0;
        } else if(s[i]=='"')quoted=1;
        else if(s[i]=='{') {
            j=i+1;if(j==n||s[j]<'0'||s[j]>'9')return -1;
            while(j<n&&s[j]>='0'&&s[j]<='9')j++;
            if(j<n&&s[j]=='+')j++;
            if(j+1==n&&s[j]=='}')return 1;
            return -1; /* An unquoted '{' cannot be ordinary atom data. */
        }
    }
    return quoted||escaped?-1:0;
}
static int imap_rev2_line(imap_rev2_operation *q,const unsigned char *s,size_t n) {
    size_t word,end,i;int untagged,rev1=0,rev2=0,literal,atoms;
    if(!q->armed)return 1;
    q->last_tagged_ok=0;
    if(!n||s[0]=='+')goto malformed;
    untagged=n>=2&&s[0]=='*'&&s[1]==' ';
    if(untagged)word=2;
    else {
        for(word=0;word<n&&s[word]!=' ';word++)
            if(!imap_rev2_atom(s[word])||s[word]=='+')goto malformed;
        if(!word||word>IMAP_REV2_ATOM_LIMIT||word==n)goto malformed;
        word++;
    }
    for(end=word;end<n&&s[end]!=' ';end++){}
    if(end==word)goto malformed;
    if(imap_rev2_word(s+word,end-word,"OK")||
       imap_rev2_word(s+word,end-word,"NO")||
       imap_rev2_word(s+word,end-word,"BAD")) {
        /* The status token must be followed by SP, even for empty text.
         * The provider's matching-tag OK prefix check alone is insufficient. */
        if(end==n)goto malformed;
        if(!untagged&&imap_rev2_word(s+word,end-word,"OK"))q->last_tagged_ok=1;
        return 1;
    }
    if(!untagged||imap_rev2_word(s+word,end-word,"BYE")||
       imap_rev2_word(s+word,end-word,"PREAUTH"))goto malformed;
    literal=imap_rev2_literal(s,n);
    if(literal) {
        imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,literal>0?
                       "unexpected IMAP negotiation literal":"malformed IMAP negotiation literal or quoting");
        return 0;
    }
    if(imap_rev2_word(s+word,end-word,"CAPABILITY")) {
        atoms=imap_rev2_atoms(s,n,end,0,&rev1,&rev2);
        if(atoms<0){imap_rev2_limit(q);return 0;}
        if(!atoms)goto malformed;
        if(q->phase==R2_CAPABILITY) {
            /* A new complete snapshot replaces old flags; never union them. */
            q->cap_seen=1;q->cap_rev1=rev1;q->cap_rev2=rev2;
        }
    } else if(imap_rev2_word(s+word,end-word,"ENABLED")) {
        atoms=imap_rev2_atoms(s,n,end,1,&rev1,&rev2);
        if(atoms<0){imap_rev2_limit(q);return 0;}
        if(!atoms)goto malformed;
        if(q->phase==R2_ENABLE&&rev2)q->enabled_rev2=1;
    } else {
        /* Unknown structured data is bounded and cannot establish revision
         * state. Reject embedded controls rather than accepting another line. */
        for(i=word;i<n;i++)if(s[i]<32||s[i]==127)goto malformed;
    }
    return 1;
malformed:
    imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"malformed IMAP negotiation response");
    return 0;
}
static int imap_rev2_feed(imap_rev2_operation *q,const char *p,size_t n) {
    size_t i,j;
    for(i=0;i<n;i++) {
        if(!p[i]) {
            imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"NUL in IMAP negotiation response");return 0;
        }
        if(q->line_size==q->line_limit){imap_rev2_limit(q);return 0;}
        q->line[q->line_size++]=(unsigned char)p[i];
        if(p[i]=='\n') {
            if(q->line_size<2||q->line[q->line_size-2]!='\r') {
                imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"invalid IMAP negotiation line ending");return 0;
            }
            for(j=0;j+2<q->line_size;j++)if(q->line[j]=='\r') {
                imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"invalid IMAP negotiation line ending");return 0;
            }
            if(!imap_rev2_line(q,q->line,q->line_size-2))return 0;
            q->line_size=0;
        }
    }
    return 1;
}
static int imap_rev2_control_bytes(imap_rev2_operation *q,size_t n) {
    if(n>q->owner->header_limit-q->control_used){imap_rev2_limit(q);return 0;}
    q->control_used+=n;return 1;
}
static size_t imap_rev2_discard(imap_rev2_operation *q,size_t n) {
    if(n>q->owner->header_limit-q->cleanup_used)return 0;
    q->cleanup_used+=n;return n;
}
static size_t imap_rev2_header(char *p,size_t size,size_t count,void *data) {
    imap_rev2_operation *q=(imap_rev2_operation*)data;size_t n,done;
    if(size&&count>SIZE_MAX/size) {
        if(q->phase!=R2_CLEANUP)imap_rev2_limit(q);
        return 0;
    }
    n=size*count;if(!n)return 0;
    if(q->phase==R2_CLEANUP)return imap_rev2_discard(q,n);
    if(q->failure!=CURLE_OK)return 0;
    if(memchr(p,0,n)) {
        imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"NUL in IMAP response headers");return 0;
    }
    if(!imap_rev2_control_bytes(q,n))return 0;
    if(q->phase==R2_OPERATION&&q->armed) {
        done=append_data(&q->headers,&q->header_size,&q->header_capacity,
                         q->owner->header_limit,p,n);
        if(done!=n)imap_rev2_fail(q,CURLE_OUT_OF_MEMORY,"out of memory receiving IMAP headers");
        return done;
    }
    return imap_rev2_feed(q,p,n)?n:0;
}
static size_t imap_rev2_body(char *p,size_t size,size_t count,void *data) {
    imap_rev2_operation *q=(imap_rev2_operation*)data;size_t n,done;
    if(size&&count>SIZE_MAX/size) {
        if(q->phase!=R2_CLEANUP)imap_rev2_limit(q);
        return 0;
    }
    n=size*count;if(!n)return 0;
    if(q->phase==R2_CLEANUP)return imap_rev2_discard(q,n);
    if(q->failure!=CURLE_OK)return 0;
    if(q->phase!=R2_OPERATION||!q->armed)return imap_rev2_control_bytes(q,n)?n:0;
    if(n>q->owner->body_limit-q->body_size){imap_rev2_limit(q);return 0;}
    done=append_data(&q->body,&q->body_size,&q->body_capacity,q->owner->body_limit,p,n);
    if(done!=n)imap_rev2_fail(q,CURLE_OUT_OF_MEMORY,"out of memory receiving IMAP body");
    return done;
}
static int imap_rev2_prerequisite(void *data,char *remote,char *local,int rp,int lp) {
    imap_rev2_operation *q=(imap_rev2_operation*)data;curl_off_t current=-1;CURLcode rc;
    (void)remote;(void)local;(void)rp;(void)lp;
    /* This is the only libcurl API used inside this callback. */
    rc=curl_easy_getinfo(q->easy,CURLINFO_CONN_ID,&current);
    if(q->failure!=CURLE_OK)return CURL_PREREQFUNC_ABORT;
    if(q->phase<R2_CAPABILITY||q->phase>R2_OPERATION||q->phase_prereqs) {
        imap_rev2_fail(q,CURLE_ABORTED_BY_CALLBACK,"IMAP phase replay was refused");
        return CURL_PREREQFUNC_ABORT;
    }
    q->phase_prereqs=1;
    if(rc!=CURLE_OK||current<0) {
        imap_rev2_fail(q,CURLE_ABORTED_BY_CALLBACK,"IMAP connection identity is unavailable");
        return CURL_PREREQFUNC_ABORT;
    }
    if(q->pinned<0) {
        if(q->phase!=R2_CAPABILITY) {
            imap_rev2_fail(q,CURLE_ABORTED_BY_CALLBACK,"IMAP revision prerequisite is missing");
            return CURL_PREREQFUNC_ABORT;
        }
        q->pinned=current;
    } else if(current!=q->pinned) {
        imap_rev2_fail(q,CURLE_ABORTED_BY_CALLBACK,"IMAP connection changed before the operation");
        return CURL_PREREQFUNC_ABORT;
    }
    if(q->line_size) {
        imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"incomplete IMAP authentication response");
        return CURL_PREREQFUNC_ABORT;
    }
    q->armed=1;q->last_tagged_ok=0;
    if(q->phase==R2_OPERATION)q->operation_started=1;
    return CURL_PREREQFUNC_OK;
}
static CURLcode imap_rev2_root(const char *url,char **root,int *has_query) {
    CURLU *parsed=curl_url();CURLUcode rc;char *query=NULL;
    *root=NULL;*has_query=0;
    if(!parsed)return CURLE_OUT_OF_MEMORY;
    rc=curl_url_set(parsed,CURLUPART_URL,url,0);
    if(rc==CURLUE_OK) {
        CURLUcode qr=curl_url_get(parsed,CURLUPART_QUERY,&query,CURLU_GET_EMPTY);
        if(qr==CURLUE_OK)*has_query=1;
        else if(qr!=CURLUE_NO_QUERY)rc=qr;
    }
    curl_free(query);
    if(rc==CURLUE_OK)rc=curl_url_set(parsed,CURLUPART_PATH,"/",0);
    if(rc==CURLUE_OK)rc=curl_url_set(parsed,CURLUPART_QUERY,NULL,0);
    if(rc==CURLUE_OK)rc=curl_url_set(parsed,CURLUPART_FRAGMENT,NULL,0);
    if(rc==CURLUE_OK)rc=curl_url_get(parsed,CURLUPART_URL,root,0);
    curl_url_cleanup(parsed);
    return rc==CURLUE_OK?CURLE_OK:rc==CURLUE_OUT_OF_MEMORY?CURLE_OUT_OF_MEMORY:CURLE_URL_MALFORMAT;
}
/* Return zero only for a managed argument fault. A normal setup failure is
 * retained in q and must still be passed to imap_rev2_finish(). */
static int imap_rev2_begin(imap_rev2_operation *q,transfer *t,const char *method,
                           const char *url,char *e,size_t c) {
    CURLcode rc;int query=0;int64_t now;
    memset(q,0,sizeof(*q));q->owner=t;q->pinned=-1;q->phase=R2_CAPABILITY;
    q->method=method;q->url=url;
    q->line_limit=t->header_limit<IMAP_REV2_LINE_LIMIT?t->header_limit:IMAP_REV2_LINE_LIMIT;
    rc=imap_rev2_root(url,&q->root_url,&query);
    if(rc==CURLE_OK&&query&&!strcmp(method,"DEFAULT")) {
        curl_free(q->root_url);q->root_url=NULL;
        return cm_host_fail(e,c,"IMAP rev2 DEFAULT URL-query search is unsupported; use an explicit UID SEARCH command");
    }
    clear_response(t);
    if(rc!=CURLE_OK){imap_rev2_fail(q,rc,"cannot prepare IMAP negotiation URL");return 1;}
    if(!imap_rev2_now(&now)||now>INT64_MAX-t->total_ms) {
        imap_rev2_fail(q,CURLE_FAILED_INIT,"monotonic IMAP clock is unavailable");return 1;
    }
    q->deadline=now+t->total_ms;q->easy=curl_easy_init();
    if(!q->easy){imap_rev2_fail(q,CURLE_FAILED_INIT,"cannot create private IMAP session");return 1;}
#define R2_SET(option,value) do {rc=curl_easy_setopt(q->easy,option,value);if(rc!=CURLE_OK){imap_rev2_fail(q,rc,"cannot configure private IMAP session");return 1;}} while(0)
    R2_SET(CURLOPT_PROTOCOLS_STR,"imap,imaps");R2_SET(CURLOPT_PROXY,"");
    R2_SET(CURLOPT_NOSIGNAL,1L);R2_SET(CURLOPT_MAXCONNECTS,1L);
    R2_SET(CURLOPT_SSL_VERIFYPEER,1L);R2_SET(CURLOPT_SSL_VERIFYHOST,2L);
    R2_SET(CURLOPT_SSLVERSION,(long)CURL_SSLVERSION_TLSv1_2);
    R2_SET(CURLOPT_USE_SSL,t->allow_plaintext?(long)CURLUSESSL_NONE:(long)CURLUSESSL_ALL);
    R2_SET(CURLOPT_WRITEFUNCTION,imap_rev2_body);R2_SET(CURLOPT_WRITEDATA,q);
    R2_SET(CURLOPT_HEADERFUNCTION,imap_rev2_header);R2_SET(CURLOPT_HEADERDATA,q);
    R2_SET(CURLOPT_PREREQFUNCTION,imap_rev2_prerequisite);R2_SET(CURLOPT_PREREQDATA,q);
    if(t->username){R2_SET(CURLOPT_USERNAME,t->username);R2_SET(CURLOPT_PASSWORD,t->password?t->password:"");}
    if(t->ca_file&&*t->ca_file)R2_SET(CURLOPT_CAINFO,t->ca_file);
#undef R2_SET
    return 1;
}
static void imap_rev2_snapshot(imap_rev2_operation *q) {
    char *effective=NULL;size_t n;CURLcode rc;
    if(!q->operation_started)return;
    rc=curl_easy_getinfo(q->easy,CURLINFO_RESPONSE_CODE,&q->status);
    if(rc!=CURLE_OK){imap_rev2_fail(q,rc,"cannot read IMAP operation status");return;}
    rc=curl_easy_getinfo(q->easy,CURLINFO_EFFECTIVE_URL,&effective);
    if(rc!=CURLE_OK){imap_rev2_fail(q,rc,"cannot read IMAP operation URL");return;}
    if(!effective)return;
    n=strlen(effective);
    if(n>8192){imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"IMAP operation URL exceeds its limit");return;}
    q->effective_url=(char*)malloc(n+1);
    if(!q->effective_url){imap_rev2_fail(q,CURLE_OUT_OF_MEMORY,"out of memory retaining IMAP URL");return;}
    memcpy(q->effective_url,effective,n+1);
}
/* One call runs at most one real transfer. Return one if another phase is
 * required, zero for completed/failed. Tests can place an external barrier
 * between calls without a test hook or I/O inside a provider callback. */
static int imap_rev2_advance(imap_rev2_operation *q) {
    CURLcode rc;long remaining;const char *custom;
    if(q->failure!=CURLE_OK||q->phase==R2_DONE)return 0;
    if(q->phase<R2_CAPABILITY||q->phase>R2_OPERATION) {
        imap_rev2_fail(q,CURLE_FAILED_INIT,"invalid IMAP revision phase");return 0;
    }
    q->armed=0;q->phase_prereqs=0;q->line_size=0;q->last_tagged_ok=0;
    if(q->phase==R2_CAPABILITY)q->cap_seen=q->cap_rev1=q->cap_rev2=0;
    if(q->phase==R2_ENABLE)q->enabled_rev2=0;
    if(!imap_rev2_remaining(q,&remaining))return 0;
    custom=q->phase==R2_CAPABILITY?"CAPABILITY":q->phase==R2_ENABLE?"ENABLE IMAP4rev2":
           strcmp(q->method,"DEFAULT")?q->method:NULL;
#define R2_SET(option,value) do {rc=curl_easy_setopt(q->easy,option,value);if(rc!=CURLE_OK){imap_rev2_fail(q,rc,"cannot configure IMAP phase");return 0;}} while(0)
    R2_SET(CURLOPT_URL,q->phase==R2_OPERATION?q->url:q->root_url);
    R2_SET(CURLOPT_CUSTOMREQUEST,custom);
    R2_SET(CURLOPT_TIMEOUT_MS,remaining);
    R2_SET(CURLOPT_CONNECTTIMEOUT_MS,q->owner->connect_ms<remaining?q->owner->connect_ms:remaining);
    R2_SET(CURLOPT_SERVER_RESPONSE_TIMEOUT_MS,remaining);
#undef R2_SET
    rc=curl_easy_perform(q->easy);
    if(rc!=CURLE_OK) {
        const char *message=NULL;
        if(rc==CURLE_QUOTE_ERROR&&q->phase==R2_CAPABILITY)message="IMAP capability command was rejected";
        else if(rc==CURLE_QUOTE_ERROR&&q->phase==R2_ENABLE)message="IMAP4rev2 enabling was rejected";
        imap_rev2_fail(q,rc,message);
    }
    if(q->phase==R2_OPERATION)imap_rev2_snapshot(q);
    if(q->failure!=CURLE_OK||!imap_rev2_remaining(q,&remaining))return 0;
    if(q->phase_prereqs!=1||!q->armed) {
        imap_rev2_fail(q,CURLE_ABORTED_BY_CALLBACK,"IMAP prerequisite callback was not accepted");return 0;
    }
    if(q->phase!=R2_OPERATION&&(q->line_size||!q->last_tagged_ok)) {
        imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"IMAP negotiation lacks an exact tagged OK completion");return 0;
    }
    if(q->phase==R2_CAPABILITY) {
        if(!q->cap_seen) {
            imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"IMAP negotiation lacks a capability snapshot");return 0;
        }
        if(!q->cap_rev2) {
            imap_rev2_fail(q,CURLE_QUOTE_ERROR,"IMAP4rev2 was not advertised after authentication");return 0;
        }
        q->phase=q->cap_rev1?R2_ENABLE:R2_OPERATION;return 1;
    }
    if(q->phase==R2_ENABLE) {
        if(!q->enabled_rev2) {
            imap_rev2_fail(q,CURLE_WEIRD_SERVER_REPLY,"IMAP4rev2 enabling was not confirmed");return 0;
        }
        q->phase=R2_OPERATION;return 1;
    }
    q->phase=R2_DONE;return 0;
}
static int imap_rev2_finish(cm_host_context *context,imap_rev2_operation *q,cm_host_value *r) {
    transfer *t=q->owner;
    if(q->failure==CURLE_OK&&q->phase!=R2_DONE)
        imap_rev2_fail(q,CURLE_FAILED_INIT,"IMAP revision operation did not complete");
    q->phase=R2_CLEANUP;q->armed=0;
    /* q and its callback storage stay live throughout cleanup. Do not let
     * cleanup replies become operation headers or replace the first error. */
    if(q->easy)curl_easy_cleanup(q->easy);
    q->easy=NULL;q->pinned=-1;
    curl_free(q->root_url);q->root_url=NULL;
    t->transport=q->failure;t->imap_error=q->failure_text;t->response_overflow=q->response_overflow;
    t->status=q->status;t->effective_url=q->effective_url;q->effective_url=NULL;
    if(q->failure==CURLE_OK) {
        t->body=q->body;t->body_size=q->body_size;t->body_capacity=q->body_capacity;
        t->headers=q->headers;t->header_size=q->header_size;t->header_capacity=q->header_capacity;
        q->body=q->headers=NULL;
        cm_host_set_error(context,0);r->integer=0;
    } else {
        cm_host_set_error(context,q->failure_errno);r->integer=-(int64_t)q->failure;
    }
    free(q->body);free(q->headers);q->body=q->headers=NULL;
    return 1;
}
static int perform_imap_rev2(cm_host_context *context,transfer *t,const char *method,
                             const char *url,cm_host_value *r,char *e,size_t c) {
    imap_rev2_operation q;int phases=0;
    if(!imap_rev2_begin(&q,t,method,url,e,c))return 0;
    while(q.failure==CURLE_OK&&q.phase!=R2_DONE&&phases++<3)
        if(!imap_rev2_advance(&q))break;
    return imap_rev2_finish(context,&q,r);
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
    if(t->protocol==P_IMAP&&t->imap_require_rev2)return perform_imap_rev2(context,t,method,url,r,e,c);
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
    if(!strcmp(op,"imap_rev2")) {
        if(t->protocol!=P_IMAP||(a[1].integer!=0&&a[1].integer!=1))
            return cm_host_fail(e,c,"IMAP rev2 option is a Boolean available only on IMAP clients");
        t->imap_require_rev2=(int)a[1].integer;return 1;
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
    if(!strcmp(op,"error_text")){s=t->imap_error?t->imap_error:t->response_overflow?"response exceeds the configured buffer limit":t->transport==CURLE_OK?"":curl_easy_strerror(t->transport);return cm_host_return_string(r,s,strlen(s),e,c);}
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
