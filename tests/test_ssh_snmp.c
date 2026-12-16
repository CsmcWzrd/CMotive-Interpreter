/* Native SSH/SNMP integration and resource checks. Boost Software License 1.0.
 * Endpoints are fixture-owned loopback addresses, never public services. */
#define _POSIX_C_SOURCE 200809L
#include "host_services.h"
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static unsigned checks;
static char error[512];
#define CHECK(x) do { checks++; if (!(x)) { fprintf(stderr,"SSH/SNMP check failed %s:%d: %s (%s)\n",__FILE__,__LINE__,#x,error); exit(1); } } while(0)
static cm_host_value i(int64_t n) { cm_host_value v = {0}; v.kind=CM_HOST_INTEGER; v.integer=n; return v; }
static cm_host_value h(int64_t n) { cm_host_value v=i(n); v.kind=CM_HOST_HANDLE; return v; }
static cm_host_value s(const char *p) { cm_host_value v={0}; v.kind=CM_HOST_STRING; v.data=(unsigned char *)p; v.size=p?strlen(p):0; v.capacity=p?v.size+1:0; return v; }
static cm_host_value b(void *p,size_t n) { cm_host_value v={0}; v.kind=CM_HOST_BYTES; v.data=p; v.size=v.capacity=n; return v; }
static cm_host_value call(cm_host_context *c,const char *name,cm_host_value *a,size_t n) {
    cm_host_value r={0}; CHECK(cm_host_call(c,name,a,n,&r,error,sizeof(error))); return r;
}
static int64_t number(cm_host_context *c,const char *name,cm_host_value *a,size_t n) {
    cm_host_value r=call(c,name,a,n); int64_t value=r.integer; cm_host_value_clear(&r); return value;
}
static void rejected(cm_host_context *c,const char *name,cm_host_value *a,size_t n) {
    cm_host_value r={0}; CHECK(!cm_host_call(c,name,a,n,&r,error,sizeof(error))); CHECK(*error); cm_host_value_clear(&r);
}
static int last_error(cm_host_context *c) { return (int)number(c,"cmotive_sys_error_last",NULL,0); }
static int64_t now_ms(void) { struct timespec t; CHECK(!clock_gettime(CLOCK_MONOTONIC,&t)); return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000; }
static void close_handle(cm_host_context *c,const char *name,int64_t id) { cm_host_value a=h(id); CHECK(number(c,name,&a,1)==0); }

static int64_t ssh_connect_to(cm_host_context *c,int port,const char *hosts,int timeout) {
    cm_host_value a[5]={s("127.0.0.1"),i(port),s("fixture"),s(hosts),i(timeout)};
    return number(c,"cmotive_sys_ssh_connect",a,5);
}
static int64_t ssh_channel_open(cm_host_context *c,int64_t session) {
    cm_host_value a[2]={h(session),i(1000)};
    int64_t channel=number(c,"cmotive_sys_ssh_open_channel",a,2); CHECK(channel>0); return channel;
}
static void ssh_auth(cm_host_context *c,int64_t session) {
    cm_host_value a[2]={h(session),s("fixture-password")};
    CHECK(number(c,"cmotive_sys_ssh_auth_password",a,2)==0);
}
static void ssh_exec_command(cm_host_context *c,int64_t channel,const char *command) {
    cm_host_value a[3]={h(channel),s(command),i(1000)};
    CHECK(number(c,"cmotive_sys_ssh_exec",a,3)==0);
}
static size_t ssh_read_all(cm_host_context *c,int64_t channel,unsigned char *out,size_t size,int stream) {
    cm_host_value a[5]; size_t used=0; int64_t got;
    for (;;) {
        CHECK(used<size);
        a[0]=h(channel);a[1]=b(out+used,size-used);a[2]=i((int64_t)(size-used));a[3]=i(stream);a[4]=i(1000);
        got=number(c,"cmotive_sys_ssh_read",a,5);
        if (got < 0) fprintf(stderr,"SSH read failed: stream=%d accumulated=%zu errno=%d\n",stream,used,last_error(c));
        CHECK(got>=0);
        if (!got) return used;
        CHECK((uint64_t)got<=size-used);used+=(size_t)got;
    }
}
static void ssh_tests(int port,int silent_port,const char *hosts,const char *wrong,const char *key) {
    cm_host_context *c=cm_host_create(NULL,NULL,NULL),*other;
    cm_host_value a[8],r;
    int64_t session,channel,file,start,elapsed;
    char pem_key[4096];
    unsigned char output[64],err_output[32],sent[]={0,1,255,'Z'};
    CHECK(c); CHECK(number(c,"cmotive_sys_ssh_available",NULL,0)==1);
    r=call(c,"cmotive_sys_ssh_version",NULL,0);CHECK(r.kind==CM_HOST_STRING&&r.size>0&&!r.managed_owned);cm_host_value_clear(&r);
    a[0]=s("localhost");a[1]=i(port);a[2]=s("fixture");a[3]=s(hosts);a[4]=i(1000);
    rejected(c,"cmotive_sys_ssh_connect",a,5);
    a[0]=s("127.0.0.1");a[1]=i(0);rejected(c,"cmotive_sys_ssh_connect",a,5);
    a[1]=i(port);a[4]=i(0);rejected(c,"cmotive_sys_ssh_connect",a,5);
    a[4]=i(60001);rejected(c,"cmotive_sys_ssh_connect",a,5);
    CHECK(ssh_connect_to(c,port,wrong,1000)==0);CHECK(last_error(c)==EACCES);
    CHECK(ssh_connect_to(c,port,"/dev/null",1000)==0);CHECK(last_error(c)==EACCES);
    CHECK(ssh_connect_to(c,port,"/nonexistent/cmotive-known-hosts",1000)==0);CHECK(last_error(c)==EACCES);
    start=now_ms();CHECK(ssh_connect_to(c,silent_port,hosts,100)==0);
    elapsed=now_ms()-start;CHECK(last_error(c)==ETIMEDOUT&&elapsed>=50&&elapsed<3000);

    session=ssh_connect_to(c,port,hosts,1000);CHECK(session>0);
    a[0]=h(session);a[1]=i(1000);rejected(c,"cmotive_sys_ssh_open_channel",a,2);
    a[1]=s("incorrect-password");CHECK(number(c,"cmotive_sys_ssh_auth_password",a,2)==-1);CHECK(last_error(c)==EACCES);
    ssh_auth(c,session);channel=ssh_channel_open(c,session);ssh_exec_command(c,channel,"fixture");
    a[0]=h(channel);a[1]=s("fixture");a[2]=i(1000);rejected(c,"cmotive_sys_ssh_exec",a,3);
    memset(output,0xaa,sizeof(output));
    a[0]=h(channel);a[1]=b(output,sizeof(output));a[2]=i(sizeof(output)+1);a[3]=i(0);a[4]=i(100);
    rejected(c,"cmotive_sys_ssh_read",a,5);CHECK(output[0]==0xaa);
    a[2]=i(1);a[3]=i(2);rejected(c,"cmotive_sys_ssh_read",a,5);
    CHECK(ssh_read_all(c,channel,output,sizeof(output),0)==4);
    CHECK(output[0]=='A'&&output[1]==0&&output[2]=='B'&&output[3]==255);
    CHECK(ssh_read_all(c,channel,err_output,sizeof(err_output),1)==4&&!memcmp(err_output,"err\n",4));
    a[0]=h(channel);CHECK(number(c,"cmotive_sys_ssh_exit_status",a,1)==7);
    CHECK(number(c,"cmotive_sys_ssh_eof",a,1)==1);
    a[0]=h(session);rejected(c,"cmotive_sys_ssh_eof",a,1);
    a[0]=h(channel);a[1]=s("password");rejected(c,"cmotive_sys_ssh_auth_password",a,2);
    other=cm_host_create(NULL,NULL,NULL);CHECK(other);a[0]=h(channel);rejected(other,"cmotive_sys_ssh_eof",a,1);cm_host_destroy(other);
    close_handle(c,"cmotive_sys_ssh_close_channel",channel);
    a[0]=h(channel);rejected(c,"cmotive_sys_ssh_eof",a,1);rejected(c,"cmotive_sys_ssh_close_channel",a,1);
    close_handle(c,"cmotive_sys_ssh_close",session);
    a[0]=h(session);a[1]=s("fixture-password");rejected(c,"cmotive_sys_ssh_auth_password",a,2);

    session=ssh_connect_to(c,port,hosts,1000);CHECK(session>0);
    a[0]=h(session);a[1]=s("/dev/null");a[2]=s("");
    CHECK(number(c,"cmotive_sys_ssh_auth_key",a,3)==-1);CHECK(last_error(c)==EINVAL);
    a[0]=h(session);a[1]=s(key);a[2]=s("wrong-passphrase");
    CHECK(number(c,"cmotive_sys_ssh_auth_key",a,3)==-1);CHECK(last_error(c)==EACCES);
    a[2]=s("fixture-key-pass");CHECK(number(c,"cmotive_sys_ssh_auth_key",a,3)==0);
    channel=ssh_channel_open(c,session);ssh_exec_command(c,channel,"echo");
    a[0]=h(channel);a[1]=b(sent,sizeof(sent));a[2]=i(sizeof(sent));a[3]=i(1000);
    CHECK(number(c,"cmotive_sys_ssh_write",a,4)==4);
    a[1]=i(1000);CHECK(number(c,"cmotive_sys_ssh_send_eof",a,2)==0);
    CHECK(ssh_read_all(c,channel,output,sizeof(output),0)==4&&!memcmp(output,sent,4));
    close_handle(c,"cmotive_sys_ssh_close_channel",channel);close_handle(c,"cmotive_sys_ssh_close",session);

    CHECK(snprintf(pem_key,sizeof(pem_key),"%s.pem",key)>0);
    session=ssh_connect_to(c,port,hosts,1000);CHECK(session>0);
    a[0]=h(session);a[1]=s(pem_key);a[2]=s("");
    CHECK(number(c,"cmotive_sys_ssh_auth_key",a,3)==-1);CHECK(last_error(c)==EACCES);
    a[2]=s("fixture-key-pass");CHECK(number(c,"cmotive_sys_ssh_auth_key",a,3)==0);
    close_handle(c,"cmotive_sys_ssh_close",session);

    session=ssh_connect_to(c,port,hosts,1000);CHECK(session>0);ssh_auth(c,session);
    channel=ssh_channel_open(c,session);ssh_exec_command(c,channel,"signal");
    CHECK(ssh_read_all(c,channel,output,sizeof(output),0)==0);
    a[0]=h(channel);CHECK(number(c,"cmotive_sys_ssh_exit_status",a,1)==-1&&last_error(c)==EINTR);
    close_handle(c,"cmotive_sys_ssh_close_channel",channel);close_handle(c,"cmotive_sys_ssh_close",session);

    session=ssh_connect_to(c,port,hosts,1000);CHECK(session>0);ssh_auth(c,session);
    channel=ssh_channel_open(c,session);ssh_exec_command(c,channel,"stall");
    a[0]=h(channel);a[1]=b(output,sizeof(output));a[2]=i(1);a[3]=i(0);a[4]=i(100);
    start=now_ms();CHECK(number(c,"cmotive_sys_ssh_read",a,5)==-1);
    elapsed=now_ms()-start;CHECK(last_error(c)==ETIMEDOUT&&elapsed>=50&&elapsed<3000);
    rejected(c,"cmotive_sys_ssh_read",a,5);
    close_handle(c,"cmotive_sys_ssh_close",session);
    close_handle(c,"cmotive_sys_ssh_close_channel",channel);

    /* Regression: disconnect frees native channels; managed child teardown
     * must not free or touch those dangling native pointers a second time. */
    session=ssh_connect_to(c,port,hosts,1000);CHECK(session>0);ssh_auth(c,session);channel=ssh_channel_open(c,session);
    close_handle(c,"cmotive_sys_ssh_close",session);
    a[0]=h(channel);rejected(c,"cmotive_sys_ssh_eof",a,1);
    close_handle(c,"cmotive_sys_ssh_close_channel",channel);
    a[0]=s("/dev/null");a[1]=s("rb");file=number(c,"cmotive_sys_file_open",a,2);CHECK(file>0);
    a[0]=h(file);a[1]=s("x");rejected(c,"cmotive_sys_ssh_auth_password",a,2);
    close_handle(c,"cmotive_sys_file_close",file);
    close_handle(c,"cmotive_sys_ssh_close",0);close_handle(c,"cmotive_sys_ssh_close_channel",0);

    /* Interpreter cleanup with live parent and child resources. */
    session=ssh_connect_to(c,port,hosts,1000);CHECK(session>0);ssh_auth(c,session);
    CHECK(ssh_channel_open(c,session)>0);
    cm_host_destroy(c);
}

static int64_t snmp_community(cm_host_context *c,int port,int version,const char *community) {
    cm_host_value a[6]={s("127.0.0.1"),i(port),i(version),s(community),i(150),i(0)};
    return number(c,"cmotive_sys_snmp_open_community",a,6);
}
static int64_t snmp_get(cm_host_context *c,int64_t session,const char *oid) {
    cm_host_value a[2]={h(session),s(oid)};
    return number(c,"cmotive_sys_snmp_get",a,2);
}
static int64_t result_number(cm_host_context *c,const char *name,int64_t response,int index) {
    cm_host_value a[2]={h(response),i(index)};return number(c,name,a,2);
}
static void snmp_good_result(cm_host_context *c,int64_t response,int expected_type) {
    cm_host_value a[2]={h(response),i(0)},r;
    if (!response) fprintf(stderr,"SNMP response unavailable near check %u: errno=%d\n",checks,last_error(c));
    CHECK(response>0);CHECK(number(c,"cmotive_sys_snmp_result_status",a,1)==0);
    CHECK(number(c,"cmotive_sys_snmp_result_count",a,1)==1);
    CHECK(number(c,"cmotive_sys_snmp_result_type",a,2)==expected_type);
    r=call(c,"cmotive_sys_snmp_result_oid",a,2);CHECK(r.size>0&&!r.managed_owned);cm_host_value_clear(&r);
}
static int64_t snmp_usm(cm_host_context *c,int port,const char *auth,const char *privacy) {
    cm_host_value a[7]={s("127.0.0.1"),i(port),s("fixture"),s(auth),s(privacy),i(150),i(0)};
    return number(c,"cmotive_sys_snmp_open_usm",a,7);
}
static void snmp_bad_credentials(cm_host_context *c,int port,const char *auth,const char *privacy) {
    int64_t session=snmp_usm(c,port,auth,privacy),response;
    if (session) {
        response=snmp_get(c,session,"1.3.6.1.2.1.1.1.0");
        CHECK(response==0);
        CHECK(last_error(c)!=0);
        close_handle(c,"cmotive_sys_snmp_close",session);
    } else CHECK(last_error(c)!=0);
}
static void snmp_tests(int port,int silent_port) {
    cm_host_context *c=cm_host_create(NULL,NULL,NULL);
    cm_host_value a[8],r;
    int64_t session,response,other,start,elapsed;
    unsigned char data[512],small[1],contact[]={'C','M','o','t','i','v','e',' ','S','N','M','P'};
    int version;
    CHECK(c);CHECK(number(c,"cmotive_sys_snmp_available",NULL,0)==1);
    r=call(c,"cmotive_sys_snmp_version",NULL,0);CHECK(r.size&&!r.managed_owned);cm_host_value_clear(&r);
    a[0]=s("localhost");a[1]=i(port);a[2]=i(2);a[3]=s("fixture-write");a[4]=i(150);a[5]=i(0);
    rejected(c,"cmotive_sys_snmp_open_community",a,6);
    a[0]=s("127.0.0.1");a[2]=i(3);rejected(c,"cmotive_sys_snmp_open_community",a,6);
    a[2]=i(2);a[4]=i(1001);rejected(c,"cmotive_sys_snmp_open_community",a,6);
    a[4]=i(150);a[5]=i(3);rejected(c,"cmotive_sys_snmp_open_community",a,6);

    for (version=1;version<=2;version++) {
        session=snmp_community(c,port,version,"fixture-write");CHECK(session>0);
        response=snmp_get(c,session,"1.3.6.1.2.1.1.1.0");snmp_good_result(c,response,4);
        a[0]=h(response);a[1]=i(0);r=call(c,"cmotive_sys_snmp_result_text",a,2);CHECK(r.size>0);cm_host_value_clear(&r);
        a[2]=b(data,sizeof(data));CHECK(number(c,"cmotive_sys_snmp_result_bytes",a,3)>0);
        a[2]=b(small,sizeof(small));rejected(c,"cmotive_sys_snmp_result_bytes",a,3);
        a[1]=i(1);rejected(c,"cmotive_sys_snmp_result_type",a,2);
        a[1]=i(-1);rejected(c,"cmotive_sys_snmp_result_type",a,2);
        a[1]=i(0);rejected(c,"cmotive_sys_snmp_result_integer",a,2);
        a[0]=h(session);rejected(c,"cmotive_sys_snmp_result_count",a,1);
        a[0]=h(response);a[1]=s("1.3.6.1");rejected(c,"cmotive_sys_snmp_get",a,2);
        close_handle(c,"cmotive_sys_snmp_result_close",response);
        a[0]=h(response);rejected(c,"cmotive_sys_snmp_result_count",a,1);
        rejected(c,"cmotive_sys_snmp_result_close",a,1);

        a[0]=h(session);a[1]=s("1.3.6.1.2.1.1.1.0");
        response=number(c,"cmotive_sys_snmp_get_next",a,2);snmp_good_result(c,response,6);
        close_handle(c,"cmotive_sys_snmp_result_close",response);
        a[2]=i(4);
        if (version==1) rejected(c,"cmotive_sys_snmp_get_bulk",a,3);
        else {
            response=number(c,"cmotive_sys_snmp_get_bulk",a,3);CHECK(response>0);
            a[0]=h(response);CHECK(number(c,"cmotive_sys_snmp_result_count",a,1)==4);
            close_handle(c,"cmotive_sys_snmp_result_close",response);
        }
        a[0]=h(session);a[1]=s("1.3.6.1.2.1.1.1.0");a[2]=i(65);
        rejected(c,"cmotive_sys_snmp_get_bulk",a,3);
        a[1]=s("1.3.4294967296");rejected(c,"cmotive_sys_snmp_get",a,2);
        a[1]=s("1.3.");rejected(c,"cmotive_sys_snmp_get",a,2);
        a[1]=s("3.2.1");rejected(c,"cmotive_sys_snmp_get",a,2);
        a[1]=s("SNMPv2-MIB::sysDescr.0");rejected(c,"cmotive_sys_snmp_get",a,2);
        response=snmp_get(c,session,"1.3.6.1.2.1.1.7.0");snmp_good_result(c,response,2);
        CHECK(result_number(c,"cmotive_sys_snmp_result_integer",response,0)==72);
        close_handle(c,"cmotive_sys_snmp_result_close",response);

        response=snmp_get(c,session,"1.3.6.1.4.1.8072.9999.9999.0");CHECK(response>0);
        a[0]=h(response);
        if (version==1) CHECK(number(c,"cmotive_sys_snmp_result_status",a,1)!=0);
        else { a[1]=i(0);CHECK(number(c,"cmotive_sys_snmp_result_type",a,2)==128); }
        close_handle(c,"cmotive_sys_snmp_result_close",response);

        a[0]=h(session);a[1]=s("1.3.6.1.2.1.1.4.0");a[2]=b(contact,sizeof(contact));a[3]=i(sizeof(contact));
        response=number(c,"cmotive_sys_snmp_set_bytes",a,4);snmp_good_result(c,response,4);
        close_handle(c,"cmotive_sys_snmp_result_close",response);
        response=snmp_get(c,session,"1.3.6.1.2.1.1.4.0");snmp_good_result(c,response,4);
        a[0]=h(response);a[1]=i(0);a[2]=b(data,sizeof(data));
        CHECK(number(c,"cmotive_sys_snmp_result_bytes",a,3)==sizeof(contact)&&!memcmp(data,contact,sizeof(contact)));
        /* sysContact's DisplayString convention excludes embedded NUL;
         * unrestricted binary OCTET STRING is exercised by the value fixture. */
        r=call(c,"cmotive_sys_snmp_result_text",a,2);
        CHECK(r.size==sizeof(contact)&&!memcmp(r.data,contact,sizeof(contact)));cm_host_value_clear(&r);
        close_handle(c,"cmotive_sys_snmp_result_close",response);
        a[0]=h(session);a[1]=s("1.3.6.1.2.1.1.7.0");a[2]=i(INT64_MAX);
        rejected(c,"cmotive_sys_snmp_set_integer",a,3);
        a[2]=i(2);a[3]=i(1);rejected(c,"cmotive_sys_snmp_set_unsigned",a,4);
        a[2]=s("1.3.");rejected(c,"cmotive_sys_snmp_set_oid",a,3);
        response=snmp_get(c,session,"1.3.6.1.2.1.1.1.0");CHECK(response>0);
        close_handle(c,"cmotive_sys_snmp_close",session);
        a[0]=h(response);CHECK(number(c,"cmotive_sys_snmp_result_count",a,1)==1);
        close_handle(c,"cmotive_sys_snmp_result_close",response);
        a[0]=h(session);a[1]=s("1.3.6.1");rejected(c,"cmotive_sys_snmp_get",a,2);
    }
    session=snmp_community(c,port,2,"incorrect-community");CHECK(session>0);
    CHECK(snmp_get(c,session,"1.3.6.1.2.1.1.1.0")==0);CHECK(last_error(c)==ETIMEDOUT);
    close_handle(c,"cmotive_sys_snmp_close",session);
    session=snmp_community(c,silent_port,2,"fixture-write");CHECK(session>0);
    start=now_ms();CHECK(snmp_get(c,session,"1.3.6.1.2.1.1.1.0")==0);
    elapsed=now_ms()-start;CHECK(last_error(c)==ETIMEDOUT&&elapsed>=75&&elapsed<3000);
    close_handle(c,"cmotive_sys_snmp_close",session);

    /* Repeat bad credentials after a valid session to catch USM global-cache
     * mistakes that would accidentally retain another session's keys. */
    snmp_bad_credentials(c,port,"incorrect-auth","fixture-privacy");
    session=snmp_usm(c,port,"fixture-authentication","fixture-privacy");CHECK(session>0);
    response=snmp_get(c,session,"1.3.6.1.2.1.1.1.0");snmp_good_result(c,response,4);
    close_handle(c,"cmotive_sys_snmp_result_close",response);
    snmp_bad_credentials(c,port,"incorrect-auth","fixture-privacy");
    snmp_bad_credentials(c,port,"fixture-authentication","incorrect-privacy");
    other=snmp_usm(c,port,"fixture-authentication","fixture-privacy");CHECK(other>0);
    response=snmp_get(c,other,"1.3.6.1.2.1.1.1.0");snmp_good_result(c,response,4);
    close_handle(c,"cmotive_sys_snmp_result_close",response);
    close_handle(c,"cmotive_sys_snmp_close",other);
    close_handle(c,"cmotive_sys_snmp_close",session);
    close_handle(c,"cmotive_sys_snmp_close",0);close_handle(c,"cmotive_sys_snmp_result_close",0);
    session=snmp_community(c,port,2,"fixture-write");CHECK(session>0);
    CHECK(snmp_get(c,session,"1.3.6.1.2.1.1.1.0")>0);
    cm_host_destroy(c);
}

static void snmp_exact_text(cm_host_context *c,int64_t response,const char *expected) {
    cm_host_value a[2]={h(response),i(0)},r=call(c,"cmotive_sys_snmp_result_text",a,2);
    CHECK(r.size==strlen(expected)&&!memcmp(r.data,expected,r.size));cm_host_value_clear(&r);
}
static void snmp_value_tests(int port) {
    cm_host_context *c=cm_host_create(NULL,NULL,NULL);
    cm_host_value a[4];int64_t session,response;
    cm_host_value connection[6]={s("127.0.0.1"),i(port),i(2),s("fixture-values"),i(1000),i(1)};
    int index;char oid[96];unsigned char data[16],sent[]={'x',0,'y',255};
    const int types[]={2,65,66,67,4,6,70,64,68,5,129,130};
    const int64_t numbers[]={-17,4294967295LL,4000000000LL,123456};
    /* This fixture validates exact values, not latency. Allow scheduling
     * room for its Python responder during concurrent qualification. */
    CHECK(c);session=number(c,"cmotive_sys_snmp_open_community",connection,6);CHECK(session>0);
    for (index=0;index<12;index++) {
        snprintf(oid,sizeof(oid),"1.3.6.1.4.1.8072.9999.%d.0",index+1);
        response=snmp_get(c,session,oid);snmp_good_result(c,response,types[index]);
        a[0]=h(response);a[1]=i(0);a[2]=b(data,sizeof(data));
        if (index<4) CHECK(result_number(c,"cmotive_sys_snmp_result_integer",response,0)==numbers[index]);
        else if (index==4) {
            CHECK(number(c,"cmotive_sys_snmp_result_bytes",a,3)==4&&!memcmp(data,"A\0B\xff",4));
            rejected(c,"cmotive_sys_snmp_result_text",a,2);
        } else if (index==5) snmp_exact_text(c,response,"1.3.6.1.4.1.8072.9999.0");
        else if (index==6) {
            snmp_exact_text(c,response,"18446744073709551615");
            rejected(c,"cmotive_sys_snmp_result_integer",a,2);
        } else if (index==7) {
            snmp_exact_text(c,response,"127.0.0.42");
            CHECK(number(c,"cmotive_sys_snmp_result_bytes",a,3)==4&&data[0]==127&&data[3]==42);
        } else if (index==8) {
            CHECK(number(c,"cmotive_sys_snmp_result_bytes",a,3)==3&&!memcmp(data,"x\0y",3));
            rejected(c,"cmotive_sys_snmp_result_text",a,2);
        } else snmp_exact_text(c,response,index==9?"null":index==10?"noSuchInstance":"endOfMibView");
        close_handle(c,"cmotive_sys_snmp_result_close",response);
    }
    a[0]=h(session);a[1]=s("1.3.6.1.4.1.8072.9999.1.0");a[2]=i(INT32_MIN);
    response=number(c,"cmotive_sys_snmp_set_integer",a,3);snmp_good_result(c,response,2);
    CHECK(result_number(c,"cmotive_sys_snmp_result_integer",response,0)==INT32_MIN);
    close_handle(c,"cmotive_sys_snmp_result_close",response);
    for (index=2;index<=4;index++) {
        snprintf(oid,sizeof(oid),"1.3.6.1.4.1.8072.9999.%d.0",index);
        a[0]=h(session);a[1]=s(oid);a[2]=i(63+index);a[3]=i(4294967295LL);
        response=number(c,"cmotive_sys_snmp_set_unsigned",a,4);snmp_good_result(c,response,63+index);
        CHECK(result_number(c,"cmotive_sys_snmp_result_integer",response,0)==4294967295LL);
        close_handle(c,"cmotive_sys_snmp_result_close",response);
    }
    a[0]=h(session);a[1]=s("1.3.6.1.4.1.8072.9999.5.0");a[2]=b(sent,sizeof(sent));a[3]=i(sizeof(sent));
    response=number(c,"cmotive_sys_snmp_set_bytes",a,4);snmp_good_result(c,response,4);
    a[0]=h(response);a[1]=i(0);a[2]=b(data,sizeof(data));
    CHECK(number(c,"cmotive_sys_snmp_result_bytes",a,3)==4&&!memcmp(sent,data,4));
    close_handle(c,"cmotive_sys_snmp_result_close",response);
    a[0]=h(session);a[1]=s("1.3.6.1.4.1.8072.9999.6.0");a[2]=s("2.100.3.4294967295");
    response=number(c,"cmotive_sys_snmp_set_oid",a,3);snmp_good_result(c,response,6);
    snmp_exact_text(c,response,"2.100.3.4294967295");
    close_handle(c,"cmotive_sys_snmp_result_close",response);
    /* A legal UDP response may still exceed CMotive's retained-value bound. */
    a[0]=h(session);a[1]=s("1.3.6.1.4.1.8072.9999.13.0");
    rejected(c,"cmotive_sys_snmp_get",a,2);
    close_handle(c,"cmotive_sys_snmp_close",session);cm_host_destroy(c);
}
static void disabled_profile_tests(void) {
    cm_host_context *c=cm_host_create(NULL,NULL,NULL);
    CHECK(c);
    CHECK(number(c,"cmotive_sys_ssh_available",NULL,0)==0);
    CHECK(number(c,"cmotive_sys_snmp_available",NULL,0)==0);
    close_handle(c,"cmotive_sys_ssh_close",0);
    close_handle(c,"cmotive_sys_ssh_close_channel",0);
    close_handle(c,"cmotive_sys_snmp_close",0);
    close_handle(c,"cmotive_sys_snmp_result_close",0);
    rejected(c,"cmotive_sys_ssh_version",NULL,0);
    rejected(c,"cmotive_sys_snmp_version",NULL,0);
    cm_host_destroy(c);
}
int main(int argc,char **argv) {
    if (argc==7&&!strcmp(argv[1],"ssh"))
        ssh_tests(atoi(argv[2]),atoi(argv[3]),argv[4],argv[5],argv[6]);
    else if (argc==4&&!strcmp(argv[1],"snmp"))
        snmp_tests(atoi(argv[2]),atoi(argv[3]));
    else if (argc==3&&!strcmp(argv[1],"snmp_values")) snmp_value_tests(atoi(argv[2]));
    else if (argc==2&&!strcmp(argv[1],"disabled")) disabled_profile_tests();
    else { fprintf(stderr,"usage: %s ssh port silent_port known_hosts wrong_hosts private_key | snmp port silent_port | snmp_values port | disabled\n",argv[0]);return 2; }
    printf("%u SSH/SNMP checks passed\n",checks);return 0;
}
