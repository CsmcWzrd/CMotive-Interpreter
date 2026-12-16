/* Candidate native contracts. NOT EXECUTED during the frozen qualification.
 * Include the actual adapter so parser/phase tests use its static helpers.
 * Link host_services/platform/other extensions, but NOT host_transfer.o.
 * Boost Software License 1.0. */
#include "../src/host_transfer.c"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if !defined(_WIN32)
#include <poll.h>
#include <unistd.h>
#endif

static unsigned checks;
static char diagnostic[512];
#define CHECK(x) do {++checks;if(!(x)){fprintf(stderr,"IMAP rev2 check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,diagnostic);exit(1);}} while(0)

static cm_host_value v_int(int64_t value) {
    cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=value;return v;
}
static cm_host_value v_handle(int64_t value) {
    cm_host_value v=v_int(value);v.kind=CM_HOST_HANDLE;return v;
}
#ifdef CMOTIVE_HAVE_NETWORK
static cm_host_value v_string(const char *value) {
    cm_host_value v={0};v.kind=CM_HOST_STRING;v.data=(unsigned char*)value;
    v.size=strlen(value);v.capacity=v.size+1;return v;
}
#endif
static int invoke(cm_host_context *context,const char *name,cm_host_value *a,
                   size_t count,cm_host_value *r) {
    char operation[128];
    diagnostic[0]=0;
    snprintf(operation,sizeof(operation),"cmotive_sys_transfer_%s",name);
    return cm_host_call(context,operation,a,count,r,diagnostic,sizeof(diagnostic));
}

#ifdef CMOTIVE_HAVE_NETWORK
static void parser_init(imap_rev2_operation *q,transfer *owner,int phase,int armed) {
    memset(owner,0,sizeof(*owner));owner->header_limit=HEADER_LIMIT;owner->body_limit=CM_HOST_MAX_BUFFER;
    memset(q,0,sizeof(*q));q->owner=owner;q->phase=phase;q->armed=armed;q->pinned=-1;
    q->line_limit=IMAP_REV2_LINE_LIMIT;
}
static int feed(imap_rev2_operation *q,const char *wire) {
    size_t n=strlen(wire);return imap_rev2_header((char*)wire,1,n,q)==n;
}
static void malformed(const char *wire) {
    transfer owner;imap_rev2_operation q;
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(!feed(&q,wire));CHECK(q.failure!=CURLE_OK);CHECK(q.failure_text);
    CHECK(!q.body&&!q.headers);
}
static void parser_contracts(void) {
    transfer owner;imap_rev2_operation q;
    size_t i,n;char wire[IMAP_REV2_LINE_LIMIT+128];
    const char *valid="* CAPABILITY imap4REV1 IMAP4rev2 AUTH=PLAIN X[brace}\r\nA001 OK text {123}\r\n";
    parser_init(&q,&owner,R2_CAPABILITY,1);
    for(i=0;i<strlen(valid);i++)CHECK(imap_rev2_header((char*)valid+i,1,1,&q)==1);
    CHECK(q.cap_seen&&q.cap_rev1&&q.cap_rev2&&q.last_tagged_ok);
    CHECK(q.line_size==0&&!q.body&&!q.headers);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(feed(&q,"* CAPABILITY IMAP4rev1 IMAP4rev2\r\n* CAPABILITY IMAP4rev1\r\nA001 OK done\r\n"));
    CHECK(q.cap_seen&&q.cap_rev1&&!q.cap_rev2&&q.last_tagged_ok);
    parser_init(&q,&owner,R2_CAPABILITY,0);
    CHECK(feed(&q,"* CAPABILITY IMAP4rev2\r\nA000 OK authenticated\r\n"));CHECK(!q.cap_seen);
    q.armed=1;
    CHECK(feed(&q,"* CAPABILITY IMAP4rev1\r\nA001 OK done\r\n"));CHECK(q.cap_seen&&!q.cap_rev2);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(feed(&q,"* CAPABILITY IMAP4rev2x\r\n* OK [CAPABILITY IMAP4rev2] text\r\nA001 OK IMAP4rev2 {5}\r\n"));
    CHECK(q.cap_seen&&!q.cap_rev2&&q.last_tagged_ok);
    parser_init(&q,&owner,R2_ENABLE,1);
    CHECK(feed(&q,"* ENABLED\r\nA002 OK \r\n"));CHECK(!q.enabled_rev2&&q.last_tagged_ok);
    CHECK(feed(&q,"* ENABLED X-OTHER imap4REV2\r\nA003 OK enabled\r\n"));CHECK(q.enabled_rev2&&q.last_tagged_ok);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(feed(&q,"* ENABLED IMAP4rev2\r\nA001 OK unrelated\r\n"));CHECK(!q.enabled_rev2&&!q.cap_seen);
    parser_init(&q,&owner,R2_ENABLE,1);
    CHECK(feed(&q,"* OK status {10}\r\n* NO warning {11}\r\n* BAD warning {12}\r\nA001 OK final {13}\r\n"));
    CHECK(!q.failure&&q.last_tagged_ok);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(feed(&q,"* X-DATA \"{123}\"\r\nA001 OK fine\r\n"));CHECK(!q.failure);
    malformed("A001 OKAY malformed\r\n");
    malformed("A001 OK\r\n");
    malformed("A001 PREAUTH unexpected\r\n");
    malformed("* BYE closed\r\n");
    malformed("* PREAUTH changed state\r\n");
    malformed("+ continuation\r\n");
    malformed("* CAPABILITY IMAP4rev2\tX\r\n");
    malformed("* CAPABILITY  IMAP4rev2\r\n");
    malformed("* CAPABILITY IMAP4rev2 \r\n");
    malformed("* CAPABILITY IMAP4rev2 ]BAD\r\n");
    malformed("* CAPABILITY IMAP4rev2 \"BAD\"\r\n");
    malformed("* CAPABILITY IMAP4rev2\rbroken\n");
    malformed("* CAPABILITY IMAP4rev2\n");
    malformed("* X-DATA \"unterminated\r\n");
    malformed("* X-DATA {not-a-length}\r\n");
    malformed("* X-DATA {5} trailing\r\n");
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(!feed(&q,"* LIST () \"/\" {5}\r\n* CAPABILITY IMAP4rev2\r\n"));
    CHECK(!q.cap_seen&&q.failure==CURLE_WEIRD_SERVER_REPLY);
    parser_init(&q,&owner,R2_ENABLE,1);
    CHECK(!feed(&q,"* 1 FETCH (BINARY[] ~{5}\r\n* ENABLED IMAP4rev2\r\n"));
    CHECK(!q.enabled_rev2&&q.failure==CURLE_WEIRD_SERVER_REPLY);
    /* Validate every atom, including trailing data after the desired atom. */
    for(i=1;i<128;i++)if(!imap_rev2_atom((unsigned char)i)&&i!=' ') {
        n=(size_t)snprintf(wire,sizeof(wire),"* CAPABILITY IMAP4rev2 X");
        wire[n++]=(char)i;wire[n++]='Y';wire[n++]='\r';wire[n++]='\n';wire[n]=0;
        malformed(wire);
    }
    CHECK(imap_rev2_atom('[')&&imap_rev2_atom('}')&&!imap_rev2_atom('{'));
    n=(size_t)snprintf(wire,sizeof(wire),"* CAPABILITY IMAP4rev2 ");
    memset(wire+n,'X',IMAP_REV2_ATOM_LIMIT);n+=IMAP_REV2_ATOM_LIMIT;
    memcpy(wire+n,"\r\nA001 OK done\r\n",17);n+=17;wire[n]=0;
    parser_init(&q,&owner,R2_CAPABILITY,1);CHECK(feed(&q,wire));CHECK(q.cap_rev2);
    n=(size_t)snprintf(wire,sizeof(wire),"* CAPABILITY IMAP4rev2 ");
    memset(wire+n,'X',IMAP_REV2_ATOM_LIMIT+1);n+=IMAP_REV2_ATOM_LIMIT+1;
    memcpy(wire+n,"\r\n",3);malformed(wire);
    n=(size_t)snprintf(wire,sizeof(wire),"* CAPABILITY IMAP4rev2");
    for(i=1;i<IMAP_REV2_ATOM_COUNT;i++){wire[n++]=' ';wire[n++]='X';}
    memcpy(wire+n,"\r\nA001 OK done\r\n",17);n+=17;wire[n]=0;
    parser_init(&q,&owner,R2_CAPABILITY,1);CHECK(feed(&q,wire));CHECK(q.cap_rev2);
    n=(size_t)snprintf(wire,sizeof(wire),"* CAPABILITY IMAP4rev2");
    for(i=1;i<=IMAP_REV2_ATOM_COUNT;i++){wire[n++]=' ';wire[n++]='X';}
    memcpy(wire+n,"\r\n",3);malformed(wire);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    memcpy(wire,"* OK ",5);memset(wire+5,'x',IMAP_REV2_LINE_LIMIT-7);
    memcpy(wire+IMAP_REV2_LINE_LIMIT-2,"\r\n",2);wire[IMAP_REV2_LINE_LIMIT]=0;
    CHECK(feed(&q,wire));CHECK(q.failure==CURLE_OK);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    memmove(wire+IMAP_REV2_LINE_LIMIT-1,wire+IMAP_REV2_LINE_LIMIT-2,3);
    wire[IMAP_REV2_LINE_LIMIT-2]='x';
    CHECK(!feed(&q,wire));CHECK(q.failure==CURLE_WRITE_ERROR&&q.failure_errno==ENOBUFS);
    parser_init(&q,&owner,R2_CAPABILITY,1);owner.header_limit=16;q.line_limit=16;
    CHECK(feed(&q,"* OK a\r\n"));
    CHECK(imap_rev2_body("12345678",1,8,&q)==8);
    CHECK(imap_rev2_body("x",1,1,&q)==0);
    CHECK(q.control_used==16&&q.response_overflow&&q.failure==CURLE_WRITE_ERROR);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(imap_rev2_header("* OK \0bad\r\n",1,11,&q)==0);
    CHECK(q.failure==CURLE_WEIRD_SERVER_REPLY);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    CHECK(imap_rev2_header("x",SIZE_MAX,2,&q)==0);CHECK(q.response_overflow);
    parser_init(&q,&owner,R2_CAPABILITY,1);
    imap_rev2_fail(&q,CURLE_ABORTED_BY_CALLBACK,"first guarded failure");
    CHECK(imap_rev2_header("bad",1,3,&q)==0);
    CHECK(q.failure==CURLE_ABORTED_BY_CALLBACK&&!strcmp(q.failure_text,"first guarded failure"));
    q.phase=R2_CLEANUP;
    CHECK(imap_rev2_header("* BYE cleanup\r\n",1,15,&q)==15);
    CHECK(q.failure==CURLE_ABORTED_BY_CALLBACK&&!q.cap_seen);
    q.cleanup_used=owner.header_limit;
    CHECK(imap_rev2_body("x",1,1,&q)==0);CHECK(q.failure==CURLE_ABORTED_BY_CALLBACK);
}
static int64_t new_owner(cm_host_context *context,int protocol) {
    cm_host_value a=v_int(protocol),r={0};int64_t id;
    CHECK(invoke(context,"new",&a,1,&r));CHECK(r.kind==CM_HOST_HANDLE&&r.integer>0);
    id=r.integer;cm_host_value_clear(&r);return id;
}
static void ownership_contracts(cm_host_context *context) {
    cm_host_value a[8],r={0};int64_t id=new_owner(context,P_IMAP),other;transfer *owner;
    imap_rev2_operation q;const char *header="* 1 EXISTS\r\nA004 OK fetched\r\n";
    unsigned char body[]={65,0,255,66},output[6]={9,9,9,9,9,9};
    char *root=NULL;int query;long remaining;
    a[0]=v_handle(id);owner=(transfer*)cm_host_resource_get(context,id,TRANSFER_TYPE,diagnostic,sizeof(diagnostic));
    CHECK(owner&&!owner->imap_require_rev2);
    a[1]=v_int(1);CHECK(invoke(context,"imap_rev2",a,2,&r));CHECK(owner->imap_require_rev2);
    a[1]=v_int(2);CHECK(!invoke(context,"imap_rev2",a,2,&r));CHECK(owner->imap_require_rev2);
    other=new_owner(context,P_HTTP);a[0]=v_handle(other);a[1]=v_int(1);
    CHECK(!invoke(context,"imap_rev2",a,2,&r));
    CHECK(invoke(context,"close",a,1,&r));
    CHECK(!invoke(context,"imap_rev2",a,2,&r));
    a[0]=v_handle(id);
    {
        cm_host_context *foreign=cm_host_create(NULL,NULL,NULL);CHECK(foreign);
        CHECK(!invoke(foreign,"imap_rev2",a,2,&r));cm_host_destroy(foreign);
    }
    CHECK(imap_rev2_root("imap://[::1]:143/INBOX%3Fmail?ALL#fragment",&root,&query)==CURLE_OK);
    CHECK(query&&!strcmp(root,"imap://[::1]:143/"));curl_free(root);root=NULL;
    CHECK(imap_rev2_root("imap://127.0.0.1:143/INBOX%3Fmail",&root,&query)==CURLE_OK);
    CHECK(!query);curl_free(root);root=NULL;
    CHECK(imap_rev2_root("imap://127.0.0.1:143/INBOX?",&root,&query)==CURLE_OK);
    CHECK(query);curl_free(root);root=NULL;
    CHECK(!imap_rev2_begin(&q,owner,"DEFAULT","imap://127.0.0.1:9/INBOX?ALL",diagnostic,sizeof(diagnostic)));
    CHECK(!q.easy&&!q.root_url&&strstr(diagnostic,"URL-query"));
    memset(&q,0,sizeof(q));q.owner=owner;q.phase=R2_OPERATION;q.armed=1;q.pinned=-1;
    CHECK(imap_rev2_body((char*)body,1,sizeof(body),&q)==sizeof(body));
    CHECK(imap_rev2_header((char*)header,1,strlen(header),&q)==strlen(header));
    CHECK(q.body_size==sizeof(body)&&!memcmp(q.body,body,sizeof(body)));
    q.phase=R2_DONE;CHECK(imap_rev2_finish(context,&q,&r));CHECK(r.integer==0);
    CHECK(owner->body_size==sizeof(body)&&!memcmp(owner->body,body,sizeof(body)));
    CHECK(owner->header_size==strlen(header)&&!memcmp(owner->headers,header,strlen(header)));
    a[0]=v_handle(id);memset(&a[1],0,sizeof(a[1]));a[1].kind=CM_HOST_BYTES;
    a[1].data=output;a[1].size=a[1].capacity=sizeof(output);a[2]=v_int(0);a[3]=v_int(4);
    CHECK(invoke(context,"body_read",a,4,&r));CHECK(r.integer==4&&!memcmp(output,body,4)&&output[4]==9);
    clear_response(owner);
    memset(&q,0,sizeof(q));q.owner=owner;q.phase=R2_CAPABILITY;q.pinned=-1;
    q.easy=curl_easy_init();CHECK(q.easy);
    CHECK(imap_rev2_prerequisite(&q,NULL,NULL,0,0)==CURL_PREREQFUNC_ABORT);
    CHECK(q.failure==CURLE_ABORTED_BY_CALLBACK&&!q.armed&&q.pinned==-1);
    CHECK(imap_rev2_finish(context,&q,&r));CHECK(r.integer==-CURLE_ABORTED_BY_CALLBACK);
    CHECK(!owner->body&&!owner->headers&&owner->imap_error);
    clear_response(owner);CHECK(!owner->imap_error&&owner->transport==CURLE_OK);
    memset(&q,0,sizeof(q));q.owner=owner;q.phase=R2_CAPABILITY;q.deadline=0;
    CHECK(!imap_rev2_remaining(&q,&remaining));CHECK(q.failure==CURLE_OPERATION_TIMEDOUT);
    CHECK(imap_rev2_finish(context,&q,&r));CHECK(r.integer==-CURLE_OPERATION_TIMEDOUT);
    a[0]=v_handle(id);a[1]=v_int(0);CHECK(invoke(context,"imap_rev2",a,2,&r));
    CHECK(!owner->imap_require_rev2);
    CHECK(invoke(context,"close",a,1,&r));
    CHECK(!invoke(context,"imap_rev2",a,2,&r));
    cm_host_value_clear(&r);
}
static void print_hex(const unsigned char *data,size_t n) {
    size_t i;putchar('"');for(i=0;i<n;i++)printf("%02x",data[i]);putchar('"');
}
static int wait_release(imap_rev2_operation *q) {
#if !defined(_WIN32)
    struct pollfd pfd={STDIN_FILENO,POLLIN,0};long remaining;char ch;int status;
    for(;;) {
        if(!imap_rev2_remaining(q,&remaining))return 0;
        status=poll(&pfd,1,(int)remaining);
        if(status<0&&errno==EINTR)continue;
        return status>0&&(pfd.revents&POLLIN)&&read(STDIN_FILENO,&ch,1)==1&&ch=='G';
    }
#else
    (void)q;return 0; /* The qualified barrier harness is Linux/POSIX only. */
#endif
}
static int phase_client(cm_host_context *context,int argc,char **argv) {
    int64_t id;transfer *owner;imap_rev2_operation q;cm_host_value a[8],r={0};
    int prior,more,result,phases=0;const char *barrier;char phase_name[16];
    if(argc!=7)return 90;
    if(strncmp(argv[2],"imap://127.0.0.1:",17)&&strncmp(argv[2],"imaps://127.0.0.1:",18))return 91;
    id=new_owner(context,P_IMAP);owner=(transfer*)cm_host_resource_get(context,id,TRANSFER_TYPE,diagnostic,sizeof(diagnostic));
    CHECK(owner);owner->connect_ms=1000;owner->total_ms=5000;
    a[0]=v_handle(id);a[1]=v_string("fixture-user");a[2]=v_string("fixture-pass");
    CHECK(invoke(context,"credentials",a,3,&r));a[1]=v_int(!strcmp(argv[4],"1"));
    CHECK(invoke(context,"plaintext",a,2,&r));a[1]=v_string(argv[5]);
    CHECK(invoke(context,"ca_file",a,2,&r));barrier=argv[6];
    if(!imap_rev2_begin(&q,owner,argv[3],argv[2],diagnostic,sizeof(diagnostic)))return 92;
    while(q.failure==CURLE_OK&&q.phase!=R2_DONE&&phases++<3) {
        prior=q.phase;more=imap_rev2_advance(&q);
        snprintf(phase_name,sizeof(phase_name),"%s",prior==R2_CAPABILITY?"capability":prior==R2_ENABLE?"enable":"operation");
        printf("{\"event\":\"phase\",\"phase\":\"%s\",\"next\":%d,\"error\":%d,\"pin\":%" CURL_FORMAT_CURL_OFF_T ",\"accepted\":%d}\n",
               phase_name,q.phase,(int)q.failure,q.pinned,q.armed);
        fflush(stdout);
        if(q.failure==CURLE_OK&&prior==R2_CAPABILITY&&!strcmp(barrier,"expire-after-capability")) {
            /* Deterministic state-machine boundary contract, not an elapsed
             * wall-time claim or a product-side test hook. */
            q.deadline=0;
            puts("{\"event\":\"budget_expired\",\"after\":\"capability\"}");fflush(stdout);
        }
        if(q.failure==CURLE_OK&&prior==R2_CAPABILITY&&!strcmp(barrier,"reenter-after-capability")) {
            q.phase=prior;
            CHECK(imap_rev2_prerequisite(&q,NULL,NULL,0,0)==CURL_PREREQFUNC_ABORT);
            break;
        }
        if(q.failure==CURLE_OK&&more&&!strcmp(barrier,phase_name)) {
            printf("{\"event\":\"barrier\",\"phase\":\"%s\"}\n",phase_name);fflush(stdout);
            if(!wait_release(&q)){imap_rev2_fail(&q,CURLE_ABORTED_BY_CALLBACK,"native fixture barrier failed");break;}
        }
        if(!more)break;
    }
    CHECK(imap_rev2_finish(context,&q,&r));result=r.integer?(int)-r.integer:0;
    printf("{\"event\":\"result\",\"return\":%" PRId64 ",\"error_code\":%d,\"status\":%ld,\"body_hex\":",
           r.integer,(int)owner->transport,owner->status);
    print_hex(owner->body,owner->body_size);printf(",\"headers_hex\":");
    print_hex(owner->headers,owner->header_size);printf(",\"diagnostic_hex\":");
    {
        const char *message=owner->imap_error?owner->imap_error:owner->transport==CURLE_OK?"":curl_easy_strerror(owner->transport);
        print_hex((const unsigned char*)message,strlen(message));
    }
    puts("}");fflush(stdout);
    a[0]=v_handle(id);CHECK(invoke(context,"close",a,1,&r));cm_host_value_clear(&r);return result;
}
#endif

int main(int argc,char **argv) {
    cm_host_context *context=cm_host_create(NULL,NULL,NULL);int result=0;
    CHECK(context);
#ifdef CMOTIVE_HAVE_NETWORK
    initialize();CHECK(curl_init_status==CURLE_OK);
    if(argc>1&&!strcmp(argv[1],"--phases"))result=phase_client(context,argc,argv);
    else {CHECK(argc==1);parser_contracts();ownership_contracts(context);}
#else
    cm_host_value a[2],r={0};
    (void)argv;CHECK(argc==1);
    CHECK(cm_host_find("cmotive_sys_transfer_imap_rev2")!=NULL);
    a[0]=v_int(4);CHECK(!invoke(context,"new",a,1,&r));
    CHECK(strstr(diagnostic,"compiled third-party network profile")!=NULL);
    a[0]=v_handle(0);a[1]=v_int(1);CHECK(!invoke(context,"imap_rev2",a,2,&r));
    CHECK(strstr(diagnostic,"compiled third-party network profile")!=NULL);
    cm_host_value_clear(&r);
#endif
    cm_host_destroy(context);
    if(argc==1)printf("IMAP rev2 native: %u checks passed\n",checks);
    return result;
}
