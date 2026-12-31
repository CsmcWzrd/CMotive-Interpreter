/* Native IPv4/IPv6 managed socket regression; local peers only. BSL-1.0. */
#include "host_services.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(_WIN32)
#include <winsock2.h>
#else
#include <errno.h>
#endif
static unsigned checks;
static char diagnostic[512];
#define CHECK(c) do { ++checks; if(!(c)) { fprintf(stderr,"socket check %d: %s (%s)\n",__LINE__,#c,diagnostic); exit(1); } } while(0)
static cm_host_value integer(int64_t n){cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=n;return v;}
static cm_host_value text(const char *s){cm_host_value v={0};v.kind=CM_HOST_STRING;v.data=(unsigned char*)s;v.size=strlen(s);v.capacity=v.size+1;return v;}
static cm_host_value buffer(unsigned char *b,size_t n){cm_host_value v={0};v.kind=CM_HOST_BYTES;v.data=b;v.size=n;v.capacity=n;return v;}
static int64_t call(cm_host_context *c,const char *name,cm_host_value *a,size_t count){
    cm_host_value r={0};char op[128];snprintf(op,sizeof(op),"cmotive_sys_%s",name);
    CHECK(cm_host_call(c,op,a,count,&r,diagnostic,sizeof(diagnostic))&&r.kind==CM_HOST_INTEGER);
    return r.integer;
}
static void reject(cm_host_context *c,const char *name,cm_host_value *a,size_t count){
    cm_host_value r={0};char op[128];snprintf(op,sizeof(op),"cmotive_sys_%s",name);
    CHECK(!cm_host_call(c,op,a,count,&r,diagnostic,sizeof(diagnostic))&&diagnostic[0]);
    cm_host_value_clear(&r);
}
static void check_error(cm_host_context *c,int code){
    cm_host_value r={0},a=integer(code);
    CHECK(call(c,"error_last",NULL,0)==code);
    CHECK(cm_host_call(c,"cmotive_sys_error_message",&a,1,&r,diagnostic,sizeof(diagnostic)));
    CHECK(r.kind==CM_HOST_STRING&&r.size>0&&r.data);
    cm_host_value_clear(&r);
}
static void roundtrip(cm_host_context *c,int ipv6,int udp){
    char open[64],bind[64],connect[64];const char *ip=ipv6?"::1":"127.0.0.1";
    cm_host_value a[3];int64_t listener,client,receiver,port,total,n;
    unsigned char sendbytes[]={0,1,255,42,0,10,13,5},recvbytes[sizeof(sendbytes)]={0};
    snprintf(open,sizeof(open),"net_socket_%s_ipv%d",udp?"udp":"tcp",ipv6?6:4);
    snprintf(bind,sizeof(bind),"net_bind_ipv%d",ipv6?6:4);
    snprintf(connect,sizeof(connect),"net_connect_ipv%d",ipv6?6:4);
    listener=call(c,open,NULL,0);CHECK(listener>0);
    client=call(c,open,NULL,0);CHECK(client>0&&client!=listener);
    a[0]=integer(listener);a[1]=text(ip);a[2]=integer(-1);reject(c,bind,a,3);
    a[1]=text("invalid-address");a[2]=integer(0);CHECK(call(c,bind,a,3)==-1);
#if defined(_WIN32)
    check_error(c,WSAEINVAL);
#else
    check_error(c,EINVAL);
#endif
    a[1]=text(ip);CHECK(call(c,bind,a,3)==0);
    port=call(c,"net_local_port",a,1);CHECK(port>0&&port<=65535);
    if(!udp){a[1]=integer(4);CHECK(call(c,"net_listen",a,2)==0);}
    a[0]=integer(client);a[1]=text(ip);a[2]=integer(port);
    CHECK(call(c,connect,a,3)==0);
    if(udp)receiver=listener;
    else {a[0]=integer(listener);receiver=call(c,"net_accept",a,1);CHECK(receiver>0&&receiver!=listener&&receiver!=client);}
    a[0]=integer(receiver);a[1]=integer(1500);CHECK(call(c,"net_set_timeout_ms",a,2)==0);
    a[0]=integer(client);a[1]=integer(1500);CHECK(call(c,"net_set_timeout_ms",a,2)==0);
    a[1]=buffer(sendbytes,sizeof(sendbytes));a[2]=integer(sizeof(sendbytes)+1);reject(c,"net_send",a,3);
    total=0;
    while(total<(int64_t)sizeof(sendbytes)){
        a[1]=buffer(sendbytes+total,sizeof(sendbytes)-(size_t)total);a[2]=integer(a[1].capacity);
        n=call(c,"net_send",a,3);CHECK(n>0&&n<=a[2].integer);total+=n;if(udp)CHECK(total==sizeof(sendbytes));
    }
    a[0]=integer(receiver);total=0;
    while(total<(int64_t)sizeof(recvbytes)){
        a[1]=buffer(recvbytes+total,sizeof(recvbytes)-(size_t)total);a[2]=integer(a[1].capacity);
        n=call(c,"net_recv",a,3);CHECK(n>0&&n<=a[2].integer&&a[1].size==(size_t)n);total+=n;if(udp)CHECK(total==sizeof(recvbytes));
    }
    CHECK(!memcmp(sendbytes,recvbytes,sizeof(sendbytes)));
    a[1]=integer(1);CHECK(call(c,"net_set_nonblocking",a,2)==0);
    a[1]=buffer(recvbytes,sizeof(recvbytes));a[2]=integer(sizeof(recvbytes));
    CHECK(call(c,"net_recv",a,3)==-1&&a[1].size==0);
#if defined(_WIN32)
    check_error(c,WSAEWOULDBLOCK);
#else
    n=call(c,"error_last",NULL,0);CHECK(n==EAGAIN||n==EWOULDBLOCK);check_error(c,(int)n);
#endif
    a[1]=integer(0);CHECK(call(c,"net_set_nonblocking",a,2)==0);
    CHECK(call(c,"net_socket_close",a,1)==0);reject(c,"net_socket_close",a,1);
    a[0]=integer(client);CHECK(call(c,"net_socket_close",a,1)==0);
    if(!udp){a[0]=integer(listener);CHECK(call(c,"net_socket_close",a,1)==0);}
}
int main(void){
    cm_host_context *first=cm_host_create(NULL,NULL,NULL),*second=cm_host_create(NULL,NULL,NULL);
    CHECK(first&&second);
    /* Destruction releases owned sockets and must not shut down another
     * context's Winsock use. Subsequent independent context also works. */
    CHECK(call(first,"net_socket_tcp_ipv4",NULL,0)>0);
    CHECK(call(second,"net_socket_tcp_ipv4",NULL,0)>0);
    cm_host_destroy(first);
    roundtrip(second,0,0);roundtrip(second,0,1);
    roundtrip(second,1,0);roundtrip(second,1,1);
    cm_host_destroy(second);
    first=cm_host_create(NULL,NULL,NULL);CHECK(first);
    roundtrip(first,0,0);cm_host_destroy(first);
    printf("managed native socket regression: %u checks passed\n",checks);
    return 0;
}
