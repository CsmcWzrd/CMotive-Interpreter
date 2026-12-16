/* Crypto known-answer and bounded compression contracts. Boost 1.0.
 * HMAC vectors: RFC 4231 section 4.2. PBKDF2 vectors: RFC 7914 section 11. */
#include "host_extensions.h"
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(CMOTIVE_HAVE_NETWORK)
#include <openssl/evp.h>
#if !defined(_WIN32)
#include <sys/wait.h>
#include <unistd.h>
#endif
#endif

static unsigned checks;
static char error[512];
#define CHECK(x) do {++checks;if(!(x)){fprintf(stderr,"backend check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,error);exit(1);}} while(0)
static cm_host_value integer(int64_t n) {cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=n;return v;}
static cm_host_value bytes(void *data,size_t n) {cm_host_value v={0};v.kind=CM_HOST_BYTES;v.data=(unsigned char *)data;v.size=v.capacity=n;return v;}
static int invoke(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count,cm_host_value *result) {
    error[0]=0;
#if defined(CM_BACKEND_TEST_DIRECT)
    (void)count;return cm_backend_call(context,name,arguments,result,error,sizeof(error));
#else
    char operation[128];snprintf(operation,sizeof(operation),"cmotive_sys_backend_%s",name);
    return cm_host_call(context,operation,arguments,count,result,error,sizeof(error));
#endif
}
static cm_host_value call(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count) {
    cm_host_value result={0};CHECK(invoke(context,name,arguments,count,&result));return result;
}
static int64_t number(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count) {
    cm_host_value result=call(context,name,arguments,count);int64_t n=result.integer;CHECK(result.kind==CM_HOST_INTEGER);cm_host_value_clear(&result);return n;
}
static void rejected(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count) {
    cm_host_value result={0};int ok=invoke(context,name,arguments,count,&result);
    if(ok) snprintf(error,sizeof(error),"unexpected success: %s",name);
    CHECK(!ok);CHECK(error[0]);CHECK(!result.data);cm_host_value_clear(&result);
}
static int64_t last_error(cm_host_context *context) {
    cm_host_value result={0};int64_t value;
    CHECK(cm_host_call(context,"cmotive_sys_error_last",NULL,0,&result,error,sizeof(error)));
    value=result.integer;cm_host_value_clear(&result);return value;
}

#if defined(CMOTIVE_HAVE_NETWORK)
static void expect(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count,const char *value) {
    cm_host_value result=call(context,name,arguments,count);
    CHECK(result.kind==CM_HOST_STRING && result.data && result.owned && !result.managed_owned);
    CHECK(result.size==strlen(value) && !strcmp((char *)result.data,value));cm_host_value_clear(&result);
}
static void expect_hex(const unsigned char *bytes,size_t n,const char *hex) {
    static const char digits[]="0123456789abcdef";size_t i;CHECK(strlen(hex)==2*n);
    for(i=0;i<n;++i) {CHECK(digits[bytes[i]>>4]==hex[2*i]);CHECK(digits[bytes[i]&15]==hex[2*i+1]);}
}
static void rejected_preserves(cm_host_context *context,const char *name,cm_host_value *arguments,size_t count,size_t output_index) {
    cm_host_value *out=&arguments[output_index];size_t old_size=out->size;
    unsigned char *copy=(unsigned char *)malloc(out->capacity?out->capacity:1);CHECK(copy);
    if(out->capacity) memcpy(copy,out->data,out->capacity);
    rejected(context,name,arguments,count);CHECK(out->size==old_size);
    CHECK(!out->capacity || !memcmp(copy,out->data,out->capacity));free(copy);
}

static void crypto_vectors(cm_host_context *context) {
    cm_host_value a[8],result;unsigned char key[20],derived[128];
    a[0]=bytes((void *)"abc",3);a[1]=integer(3);
    expect(context,"crypto_sha256",a,2,"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    expect(context,"crypto_sha512",a,2,"ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f");
    a[0]=bytes(NULL,0);a[1]=integer(0);
    expect(context,"crypto_sha256",a,2,"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    expect(context,"crypto_sha512",a,2,"cf83e1357eefb8bdf1542850d66d8007d620e4050b5715dc83f4a921d36ce9ce47d0d13c5d85f2b0ff8318d2877eec2f63b931bd47417a81a538327af927da3e");
    memset(key,0x0b,sizeof(key));a[0]=bytes(key,sizeof(key));a[1]=integer(sizeof(key));
    a[2]=bytes((void *)"Hi There",8);a[3]=integer(8);
    expect(context,"crypto_hmac_sha256",a,4,"b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7");
    expect(context,"crypto_hmac_sha512",a,4,"87aa7cdea5ef619d4ff0b4241a1d6cb02379f4e2ce4ec2787ad0b30545e17cdedaa833b7d6b8a702038b274eaea3f4e4be9d914eeb61f1702e696c203a126854");
    a[0]=bytes((void *)"passwd",6);a[1]=integer(6);a[2]=bytes((void *)"salt",4);a[3]=integer(4);a[4]=integer(1);
    memset(derived,0xa5,sizeof(derived));a[5]=bytes(derived,sizeof(derived));a[6]=integer(64);
    CHECK(number(context,"crypto_pbkdf2_sha256",a,7)==64 && a[5].size==64 && derived[64]==0xa5);
    expect_hex(derived,64,"55ac046e56e3089fec1691c22544b605f94185216dde0465e68b9d57c20dacbc49ca9cccf179b645991664b39d77ef317c71b845b1e30bd509112041d3a19783");
    a[0]=bytes((void *)"Password",8);a[1]=integer(8);a[2]=bytes((void *)"NaCl",4);a[3]=integer(4);a[4]=integer(80000);
    CHECK(number(context,"crypto_pbkdf2_sha256",a,7)==64);
    expect_hex(derived,64,"4ddcd8f60b98be21830cee5ef22701f9641a4418d04c0414aeff08876b34ab56a1d425a1225833549adb841b51c9b3176a272bdebba1d078478f62b397f33c8d");
    result=call(context,"crypto_version",NULL,0);CHECK(result.data && strstr((char *)result.data,"OpenSSL "));cm_host_value_clear(&result);
    result=call(context,"compression_version",NULL,0);CHECK(result.data && result.size);cm_host_value_clear(&result);
}

static void crypto_bounds_and_ownership(cm_host_context *context) {
    cm_host_value a[8],result;unsigned char left[64],right[64],salt[1025],output[1025];size_t i;
    memset(left,0x2a,sizeof(left));memcpy(right,left,sizeof(left));memset(salt,0x15,sizeof(salt));memset(output,0xa5,sizeof(output));
    a[0]=bytes(left,sizeof(left));a[1]=integer(sizeof(left));a[2]=bytes(right,sizeof(right));a[3]=integer(sizeof(right));
    CHECK(number(context,"crypto_equal",a,4)==1);
    for(i=0;i<sizeof(right);++i) {right[i]^=1;CHECK(number(context,"crypto_equal",a,4)==0);right[i]^=1;}
    a[3]=integer(63);CHECK(number(context,"crypto_equal",a,4)==0);
    a[0]=bytes(NULL,0);a[1]=integer(0);a[2]=bytes(NULL,0);a[3]=integer(0);CHECK(number(context,"crypto_equal",a,4)==1);
    a[0]=bytes(left,sizeof(left));a[1]=integer(-1);rejected(context,"crypto_sha256",a,2);
    CHECK(last_error(context)==EINVAL);a[1]=integer(65);rejected(context,"crypto_sha512",a,2);
    a[1]=integer(0);result=call(context,"crypto_sha256",a,2);cm_host_value_clear(&result);CHECK(last_error(context)==0);
    a[0]=bytes(output,sizeof(output));a[1]=integer(-1);rejected_preserves(context,"crypto_random",a,2,0);
    a[1]=integer(1026);rejected_preserves(context,"crypto_random",a,2,0);
    a[0]=bytes(left,sizeof(left));a[1]=integer(sizeof(left));a[2]=bytes(salt,sizeof(salt));a[3]=integer(16);
    a[4]=integer(1);a[5]=bytes(output,sizeof(output));a[6]=integer(32);
    a[3]=integer(0);rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);
    a[3]=integer(1025);rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);a[3]=integer(16);
    a[4]=integer(0);rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);
    a[4]=integer(1000001);rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);a[4]=integer(1);
    a[6]=integer(0);rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);
    a[6]=integer(1025);rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);
    a[4]=integer(1000000);a[6]=integer(1024);rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);
    a[4]=integer(1);a[6]=integer(1024);CHECK(number(context,"crypto_pbkdf2_sha256",a,7)==1024 && output[1024]==0xa5);
    /* Overlapping source and destination are staged, not overwritten while
     * the provider is still reading password/salt bytes. */
    a[0]=bytes(output,sizeof(output));a[1]=integer(16);a[2]=bytes(output+16,sizeof(output)-16);a[3]=integer(16);
    a[4]=integer(2);a[5]=bytes(output,sizeof(output));a[6]=integer(32);CHECK(number(context,"crypto_pbkdf2_sha256",a,7)==32);
}

static void provider_failure_and_random(cm_host_context *context) {
    cm_host_value a[8];unsigned char output[64],original[64];size_t i;
    memset(output,0xa5,sizeof(output));memcpy(original,output,sizeof(output));
    CHECK(EVP_set_default_properties(NULL,"provider=cmotive_nonexistent_provider")==1);
    a[0]=bytes((void *)"abc",3);a[1]=integer(3);rejected(context,"crypto_sha256",a,2);CHECK(last_error(context)==EIO);
    a[2]=bytes((void *)"x",1);a[3]=integer(1);rejected(context,"crypto_hmac_sha256",a,4);
    a[2]=bytes((void *)"salt",4);a[3]=integer(4);a[4]=integer(1);a[5]=bytes(output,sizeof(output));a[6]=integer(32);
    rejected_preserves(context,"crypto_pbkdf2_sha256",a,7,5);
    CHECK(EVP_set_default_properties(NULL,"")==1);
#if !defined(_WIN32)
    {
        pid_t child=fork();int status;CHECK(child>=0);
        if(!child) {
            CHECK(EVP_set_default_properties(NULL,"provider=cmotive_nonexistent_provider")==1);
            a[0]=bytes(output,sizeof(output));a[1]=integer(32);
            rejected_preserves(context,"crypto_random",a,2,0);CHECK(last_error(context)==EIO);_exit(0);
        }
        CHECK(waitpid(child,&status,0)==child);CHECK(WIFEXITED(status) && WEXITSTATUS(status)==0);
    }
#endif
    a[0]=bytes(output,sizeof(output));a[1]=integer(32);CHECK(number(context,"crypto_random",a,2)==32 && a[0].size==32);
    for(i=32;i<sizeof(output);++i) CHECK(output[i]==original[i]);
    a[1]=integer(0);CHECK(number(context,"crypto_random",a,2)==0 && a[0].size==0);
    /* A successful provider call and unchanged suffix are the assertions;
     * no probabilistic non-equality or statistical randomness claim. */
}

static void compression_roundtrips(cm_host_context *context) {
    unsigned char input[65536],compressed[70000],output[65537];cm_host_value a[8];
    static const size_t lengths[]={0,1,31,257,4096,65535};static const int levels[]={-1,0,1,6,9};
    size_t i,j,k,gzip,n;uint32_t state=0x9a123e74u;int64_t encoded,bound;
    for(i=0;i<sizeof(input);++i) {state^=state<<13;state^=state>>17;state^=state<<5;input[i]=(unsigned char)state;}
    for(gzip=0;gzip<2;++gzip) for(j=0;j<sizeof(lengths)/sizeof(lengths[0]);++j) for(k=0;k<sizeof(levels)/sizeof(levels[0]);++k) {
        const char *compress=gzip?"gzip_compress":"zlib_compress";
        const char *decompress=gzip?"gzip_decompress":"zlib_decompress";
        n=lengths[j];a[0]=integer((int64_t)n);bound=number(context,gzip?"gzip_bound":"zlib_bound",a,1);
        a[0]=bytes(input,sizeof(input));a[1]=integer((int64_t)n);a[2]=bytes(compressed,sizeof(compressed));a[3]=integer(levels[k]);
        encoded=number(context,compress,a,4);CHECK(encoded>0 && encoded<=bound && a[2].size==(size_t)encoded);
        if(gzip) CHECK(compressed[0]==31 && compressed[1]==139 && compressed[4]==0 && compressed[5]==0 && compressed[6]==0 && compressed[7]==0 && compressed[9]==255);
        memset(output,0xa5,sizeof(output));a[0]=bytes(compressed,sizeof(compressed));a[1]=integer(encoded);a[2]=bytes(output,sizeof(output));a[3]=integer((int64_t)n);
        CHECK(number(context,decompress,a,4)==(int64_t)n && a[2].size==n && !memcmp(input,output,n) && output[n]==0xa5);
        /* In-place decompression remains transactional. */
        a[2]=bytes(compressed,sizeof(compressed));CHECK(number(context,decompress,a,4)==(int64_t)n && !memcmp(input,compressed,n));
    }
}

static void compression_failures(cm_host_context *context) {
    unsigned char compressed[1024],good[1024],output[128],tiny[1]={0x55};cm_host_value a[8];
    size_t gzip,cut;int64_t n;const char payload[]="bounded binary\0payload";
    for(gzip=0;gzip<2;++gzip) {
        const char *compress=gzip?"gzip_compress":"zlib_compress";
        const char *decompress=gzip?"gzip_decompress":"zlib_decompress";
        a[0]=bytes((void *)payload,sizeof(payload)-1);a[1]=integer(sizeof(payload)-1);a[2]=bytes(compressed,sizeof(compressed));a[3]=integer(6);
        n=number(context,compress,a,4);memcpy(good,compressed,(size_t)n);memset(output,0xa5,sizeof(output));
        a[2]=bytes(tiny,sizeof(tiny));rejected_preserves(context,compress,a,4,2);
        a[2]=bytes(output,sizeof(output));a[3]=integer(-2);rejected_preserves(context,compress,a,4,2);
        a[3]=integer(10);rejected_preserves(context,compress,a,4,2);
        a[0]=bytes(compressed,sizeof(compressed));a[1]=integer(n);a[2]=bytes(output,sizeof(output));a[3]=integer(sizeof(output));
        for(cut=0;cut<(size_t)n;++cut) {a[1]=integer((int64_t)cut);rejected_preserves(context,decompress,a,4,2);}
        a[1]=integer(n);a[3]=integer(sizeof(payload)-2);rejected_preserves(context,decompress,a,4,2);
        a[3]=integer(-1);rejected_preserves(context,decompress,a,4,2);a[3]=integer(sizeof(output)+1);rejected_preserves(context,decompress,a,4,2);
        a[3]=integer(sizeof(output));compressed[n-1]^=1;rejected_preserves(context,decompress,a,4,2);memcpy(compressed,good,(size_t)n);
        compressed[n]=0;a[1]=integer(n+1);rejected_preserves(context,decompress,a,4,2);
        memcpy(compressed+n,good,(size_t)n);a[1]=integer(2*n);rejected_preserves(context,decompress,a,4,2);
        a[1]=integer(n);rejected_preserves(context,gzip?"zlib_decompress":"gzip_decompress",a,4,2);
        CHECK(number(context,decompress,a,4)==(int64_t)(sizeof(payload)-1));
    }
    a[0]=integer(-1);rejected(context,"zlib_bound",a,1);a[0]=integer(CM_HOST_MAX_BUFFER+1);rejected(context,"gzip_bound",a,1);
    {
        unsigned char *large=(unsigned char *)malloc(CM_HOST_MAX_BUFFER);unsigned char zipped[2048];CHECK(large);
        memset(large,'x',CM_HOST_MAX_BUFFER);a[0]=bytes(large,CM_HOST_MAX_BUFFER);a[1]=integer(CM_HOST_MAX_BUFFER);
        a[2]=bytes(zipped,sizeof(zipped));a[3]=integer(9);n=number(context,"zlib_compress",a,4);
        memset(large,0xa5,CM_HOST_MAX_BUFFER);a[0]=bytes(zipped,sizeof(zipped));a[1]=integer(n);a[2]=bytes(large,CM_HOST_MAX_BUFFER);a[3]=integer(CM_HOST_MAX_BUFFER);
        CHECK(number(context,"zlib_decompress",a,4)==CM_HOST_MAX_BUFFER);CHECK(large[0]=='x' && large[CM_HOST_MAX_BUFFER-1]=='x');
        a[3]=integer(CM_HOST_MAX_BUFFER-1);rejected_preserves(context,"zlib_decompress",a,4,2);free(large);
    }
}
#endif

int main(void) {
    cm_host_context *context=cm_host_create(NULL,NULL,NULL);CHECK(context);
#if defined(CMOTIVE_HAVE_NETWORK)
    CHECK(number(context,"available",NULL,0)==1);crypto_vectors(context);
    crypto_bounds_and_ownership(context);provider_failure_and_random(context);
    compression_roundtrips(context);compression_failures(context);
#else
    cm_host_value a[2];unsigned char output[8]={0};
    CHECK(number(context,"available",NULL,0)==0);a[0]=bytes(output,sizeof(output));a[1]=integer(1);
    rejected(context,"crypto_random",a,2);CHECK(last_error(context)==ENOSYS);CHECK(output[0]==0);
    rejected(context,"compression_version",NULL,0);
#endif
    cm_host_destroy(context);printf("backend services: %u checks passed\n",checks);return 0;
}
