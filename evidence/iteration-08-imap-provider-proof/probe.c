/* Isolated design proof; not CMotive or a production IMAP implementation. */
#define _GNU_SOURCE
#include <curl/curl.h>
#include <dlfcn.h>
#include <link.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

enum { HEADER_BOUND=32768, BODY_BOUND=4096, EVENT_BOUND=16 };
typedef struct {
    const char *phase;
    curl_off_t id, before;
    int getinfo, decision;
} observed_callback;
typedef struct {
    CURL *easy;
    curl_off_t pinned;
    const char *phase;
    char header[HEADER_BOUND+1], body[BODY_BOUND+1];
    size_t header_size, body_size, phase_header_start;
    char error[CURL_ERROR_SIZE];
    observed_callback callbacks[EVENT_BOUND];
    size_t callback_count, printed_count;
    int overflow;
    int64_t started, deadline;
} proof;

static int64_t milliseconds(void) {
    struct timespec now;
    if(clock_gettime(CLOCK_MONOTONIC,&now))return -1;
    return (int64_t)now.tv_sec*1000+now.tv_nsec/1000000;
}
static void json_string(const char *s) {
    const unsigned char *p=(const unsigned char*)s;
    putchar('"');
    for(;*p;p++) {
        if(*p=='"'||*p=='\\'){putchar('\\');putchar(*p);}
        else if(*p<32||*p>=127)printf("\\u%04x",*p);
        else putchar(*p);
    }
    putchar('"');
}
static void json_hex(const char *s,size_t n) {
    size_t i;putchar('"');
    for(i=0;i<n;i++)printf("%02x",(unsigned char)s[i]);
    putchar('"');
}
static size_t body_callback(char *p,size_t unit,size_t count,void *data) {
    proof *q=data;size_t n;
    if(unit&&count>SIZE_MAX/unit)return 0;
    n=unit*count;
    if(n>BODY_BOUND-q->body_size){q->overflow=1;return 0;}
    memcpy(q->body+q->body_size,p,n);q->body_size+=n;q->body[q->body_size]=0;
    return n;
}
static size_t header_callback(char *p,size_t unit,size_t count,void *data) {
    proof *q=data;size_t n;
    if(unit&&count>SIZE_MAX/unit)return 0;
    n=unit*count;
    if(n>HEADER_BOUND-q->header_size||memchr(p,0,n)){q->overflow=1;return 0;}
    memcpy(q->header+q->header_size,p,n);q->header_size+=n;q->header[q->header_size]=0;
    return n;
}

/* No I/O, perform, setopt, reset, send or recv in this callback.
 * The only libcurl API used here is read-only curl_easy_getinfo. */
static int prerequisite(void *data,char *remote,char *local,int rp,int lp) {
    proof *q=data;curl_off_t id=-1,before=q->pinned;
    CURLcode info=curl_easy_getinfo(q->easy,CURLINFO_CONN_ID,&id);
    int decision=CURL_PREREQFUNC_OK;
    (void)remote;(void)local;(void)rp;(void)lp;
    if(info!=CURLE_OK||id<0||q->callback_count>=EVENT_BOUND)
        decision=CURL_PREREQFUNC_ABORT;
    else if(q->pinned==-1) {
        if(strcmp(q->phase,"CAPABILITY"))decision=CURL_PREREQFUNC_ABORT;
        else q->pinned=id;
    }
    else if(id!=q->pinned)decision=CURL_PREREQFUNC_ABORT;
    if(q->callback_count<EVENT_BOUND) {
        observed_callback *e=&q->callbacks[q->callback_count++];
        e->phase=q->phase;e->id=id;e->before=before;
        e->getinfo=(int)info;e->decision=decision;
    }
    if(decision==CURL_PREREQFUNC_OK)q->phase_header_start=q->header_size;
    return decision;
}
static void print_callbacks(proof *q) {
    while(q->printed_count<q->callback_count) {
        observed_callback *e=&q->callbacks[q->printed_count++];
        printf("{\"event\":\"callback\",\"phase\":");json_string(e->phase);
        printf(",\"conn_id\":%" CURL_FORMAT_CURL_OFF_T
               ",\"pinned_before\":%" CURL_FORMAT_CURL_OFF_T
               ",\"getinfo\":%d,\"decision\":%d}\n",
               e->id,e->before,e->getinfo,e->decision);
    }
}
static int loaded_object(struct dl_phdr_info *info,size_t size,void *data) {
    (void)size;(void)data;
    if(info->dlpi_name&&*info->dlpi_name) {
        printf("{\"event\":\"loaded_object\",\"path\":");
        json_string(info->dlpi_name);puts("}");
    }
    return 0;
}
static int stage(proof *q,const char *phase,const char *url,const char *custom) {
    CURLcode rc;int64_t left=q->deadline-milliseconds();
    if(left<=0)return 44;
    q->phase=phase;q->header_size=q->body_size=q->phase_header_start=0;
    q->header[0]=q->body[0]=q->error[0]=0;q->overflow=0;
    rc=curl_easy_setopt(q->easy,CURLOPT_URL,url);if(rc)return (int)rc;
    rc=curl_easy_setopt(q->easy,CURLOPT_CUSTOMREQUEST,custom);if(rc)return (int)rc;
    rc=curl_easy_setopt(q->easy,CURLOPT_TIMEOUT_MS,(long)left);if(rc)return (int)rc;
    rc=curl_easy_setopt(q->easy,CURLOPT_CONNECTTIMEOUT_MS,(long)(left<1500?left:1500));if(rc)return (int)rc;
    rc=curl_easy_perform(q->easy);
    print_callbacks(q);
    printf("{\"event\":\"stage\",\"phase\":");json_string(phase);
    printf(",\"curl_code\":%d,\"elapsed_ms\":%lld,\"header_hex\":",(int)rc,(long long)(milliseconds()-q->started));
    json_hex(q->header,q->header_size);printf(",\"body_hex\":");json_hex(q->body,q->body_size);
    printf(",\"error\":");json_string(q->error);puts("}");fflush(stdout);
    return (int)rc;
}
static int token_in_line(const char *line,size_t n,const char *word) {
    size_t i=0,w=strlen(word);
    while(i<n) {
        size_t begin;
        while(i<n&&(line[i]==' '||line[i]=='\t'||line[i]=='\r'||line[i]=='\n'))i++;
        begin=i;
        while(i<n&&line[i]!=' '&&line[i]!='\t'&&line[i]!='\r'&&line[i]!='\n')i++;
        if(i-begin==w&&!strncasecmp(line+begin,word,w))return 1;
    }
    return 0;
}
static int line_has_atom(const char *s,size_t n,const char *prefix,const char *word) {
    size_t at=0,pn=strlen(prefix);
    while(at<n) {
        size_t end=at;
        while(end<n&&s[end]!='\n')end++;
        if(end-at>=pn&&!strncasecmp(s+at,prefix,pn)&&
           token_in_line(s+at+pn,end-at-pn,word))return 1;
        at=end<n?end+1:n;
    }
    return 0;
}
static int barrier(proof *q,const char *configured,const char *phase) {
    struct pollfd input={STDIN_FILENO,POLLIN,0};
    int64_t left;char one;ssize_t count;
    if(strcmp(configured,phase))return 0;
    printf("{\"event\":\"barrier\",\"phase\":");json_string(phase);puts("}");fflush(stdout);
    left=q->deadline-milliseconds();
    if(left<=0||poll(&input,1,(int)left)!=1)return 44;
    count=read(STDIN_FILENO,&one,1);
    return count==1&&one=='G'?0:43;
}

int main(int argc,char **argv) {
    proof q;CURLcode init;int rc=0,tls;const char *reason="complete";
    char target[2048];long verify=-1;Dl_info provider;
    if(argc!=5)return 50;
    memset(&q,0,sizeof(q));q.pinned=-1;q.phase="INIT";
    q.started=milliseconds();q.deadline=q.started+5000;tls=atoi(argv[2]);
    init=curl_global_init(CURL_GLOBAL_DEFAULT);if(init)return (int)init;
    q.easy=curl_easy_init();if(!q.easy){curl_global_cleanup();return 51;}
    printf("{\"event\":\"provider\",\"version\":");json_string(curl_version());
    printf(",\"path\":");
    if(dladdr((void*)curl_easy_init,&provider)&&provider.dli_fname)json_string(provider.dli_fname);
    else json_string("unknown");
    puts("}");dl_iterate_phdr(loaded_object,NULL);
#define SET(option,value) do { CURLcode set_result=curl_easy_setopt(q.easy,option,value); if(set_result){rc=(int)set_result;reason="setopt";goto finish;} } while(0)
    SET(CURLOPT_PROTOCOLS_STR,"imap");SET(CURLOPT_PROXY,"");SET(CURLOPT_NOSIGNAL,1L);
    SET(CURLOPT_USERNAME,"fixture");SET(CURLOPT_PASSWORD,"test-password");
    SET(CURLOPT_USE_SSL,tls?CURLUSESSL_ALL:CURLUSESSL_NONE);
    SET(CURLOPT_SSL_VERIFYPEER,1L);SET(CURLOPT_SSL_VERIFYHOST,2L);
    SET(CURLOPT_SSLVERSION,CURL_SSLVERSION_TLSv1_2);
    if(tls)SET(CURLOPT_CAINFO,argv[3]);
    SET(CURLOPT_MAXCONNECTS,1L);SET(CURLOPT_ERRORBUFFER,q.error);
    SET(CURLOPT_HEADERFUNCTION,header_callback);SET(CURLOPT_HEADERDATA,&q);
    SET(CURLOPT_WRITEFUNCTION,body_callback);SET(CURLOPT_WRITEDATA,&q);
    SET(CURLOPT_PREREQFUNCTION,prerequisite);SET(CURLOPT_PREREQDATA,&q);
    rc=stage(&q,"CAPABILITY",argv[1],"CAPABILITY");
    if(rc){reason="capability-transfer";goto finish;}
    if(!line_has_atom(q.body,q.body_size,"* CAPABILITY ","IMAP4rev2")) {
        rc=40;reason="missing-rev2-capability";goto finish;
    }
    rc=barrier(&q,argv[4],"CAPABILITY");if(rc){reason="capability-barrier";goto finish;}
    if(line_has_atom(q.body,q.body_size,"* CAPABILITY ","IMAP4rev1")) {
        rc=stage(&q,"ENABLE",argv[1],"ENABLE IMAP4rev2");
        if(rc){reason="enable-transfer";goto finish;}
        if(!line_has_atom(q.header+q.phase_header_start,q.header_size-q.phase_header_start,
                          "* ENABLED ","IMAP4rev2")) {
            rc=41;reason="missing-enabled-confirmation";goto finish;
        }
        rc=barrier(&q,argv[4],"ENABLE");if(rc){reason="enable-barrier";goto finish;}
    }
    if(snprintf(target,sizeof(target),"%sINBOX/;UID=7",argv[1])<0||strlen(target)>=sizeof(target)-1) {
        rc=43;reason="target-size";goto finish;
    }
    rc=stage(&q,"FETCH",target,NULL);
    if(rc){reason="fetch-transfer";goto finish;}
    if(q.body_size!=12||memcmp(q.body,"proof-body\r\n",12)) {
        rc=45;reason="body-mismatch";goto finish;
    }
    if(tls) {
        CURLcode g=curl_easy_getinfo(q.easy,CURLINFO_SSL_VERIFYRESULT,&verify);
        if(g||verify){rc=46;reason="TLS-verification-result";goto finish;}
    }
finish:
    print_callbacks(&q);
    curl_easy_cleanup(q.easy);curl_global_cleanup();
    printf("{\"event\":\"result\",\"exit_code\":%d,\"reason\":",rc);json_string(reason);
    printf(",\"pinned_conn_id\":%" CURL_FORMAT_CURL_OFF_T
           ",\"ssl_verify_result\":%ld,\"total_ms\":%lld}\n",q.pinned,verify,
           (long long)(milliseconds()-q.started));
    return rc;
}
