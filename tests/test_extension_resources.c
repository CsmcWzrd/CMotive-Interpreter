/* Global ID, context ownership and destructor contracts. Boost License 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "host_extensions.h"
#include <assert.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

static atomic_int destroyed;
static void cleanup(void *p){atomic_fetch_add(&destroyed,1);free(p);}
static void *object(void){void *p=malloc(1);assert(p);return p;}
static int64_t ids[8][256];
static void *worker(void *argument){
    size_t index=(size_t)argument,k;char error[128];
    cm_host_context *ctx=cm_host_create(NULL,NULL,NULL);assert(ctx);
    for(k=0;k<256;k++){
        ids[index][k]=cm_host_resource_add(ctx,"test.resource",object(),cleanup,error,sizeof(error));
        assert(ids[index][k]>INT32_MAX);
        assert(cm_host_resource_get(ctx,ids[index][k],"test.resource",error,sizeof(error)));
        assert(cm_host_resource_close(ctx,ids[index][k],"test.resource",error,sizeof(error)));
    }
    cm_host_destroy(ctx);return NULL;
}
static int compare(const void *a,const void *b){int64_t x=*(const int64_t*)a,y=*(const int64_t*)b;return x<y?-1:x>y?1:0;}
int main(void){
    cm_host_context *a=cm_host_create(NULL,NULL,NULL),*b=cm_host_create(NULL,NULL,NULL);
    char error[128];int64_t first,second,values[2048];void *left=object(),*right=object(),*failed;pthread_t threads[8];size_t k;
    assert(a&&b);
    first=cm_host_resource_add(a,"test.resource",left,cleanup,error,sizeof(error));
    second=cm_host_resource_add(b,"test.resource",right,cleanup,error,sizeof(error));
    assert(first>INT32_MAX&&second>INT32_MAX&&first!=second);
    assert(!cm_host_resource_get(a,second,"test.resource",error,sizeof(error)));
    assert(!cm_host_resource_get(b,first,"test.resource",error,sizeof(error)));
    assert(!cm_host_resource_get(a,first,"test.other",error,sizeof(error)));
    assert(!cm_host_resource_close(b,first,"test.resource",error,sizeof(error)));
    assert(cm_host_resource_get(a,first,"test.resource",error,sizeof(error))==left);
    assert(cm_host_resource_get(b,second,"test.resource",error,sizeof(error))==right);
    assert(cm_host_resource_close(a,first,"test.resource",error,sizeof(error)));
    assert(!cm_host_resource_close(a,first,"test.resource",error,sizeof(error)));
    assert(cm_host_resource_close(a,0,"test.resource",error,sizeof(error)));
    cm_host_destroy(a);cm_host_destroy(b);assert(atomic_load(&destroyed)==2);
    a=cm_host_create(NULL,NULL,NULL);assert(a);
    for(k=0;k<CM_HOST_MAX_HANDLES;k++)assert(cm_host_resource_add(a,"test.resource",object(),cleanup,error,sizeof(error))>0);
    failed=object();assert(!cm_host_resource_add(a,"test.resource",failed,cleanup,error,sizeof(error)));
    assert(strstr(error,"resource limit"));free(failed);cm_host_destroy(a);
    assert(atomic_load(&destroyed)==2+(int)CM_HOST_MAX_HANDLES);
    for(k=0;k<8;k++)assert(pthread_create(&threads[k],NULL,worker,(void*)k)==0);
    for(k=0;k<8;k++)assert(pthread_join(threads[k],NULL)==0);
    memcpy(values,ids,sizeof(values));qsort(values,2048,sizeof(values[0]),compare);
    for(k=1;k<2048;k++)assert(values[k]>values[k-1]);
    assert(atomic_load(&destroyed)==2+(int)CM_HOST_MAX_HANDLES+2048);
    printf("PASS: extension IDs distinct across populated contexts and 8 concurrent owners; %d exact destructors\n",atomic_load(&destroyed));return 0;
}
