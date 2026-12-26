/* Typed, bounded web backend primitives. Boost Software License 1.0.
 * Crypto is provided by the separately built OpenSSL dependency; compression
 * is provided by zlib. There is no home-grown crypto or subprocess fallback. */
#include "host_extensions.h"
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#if defined(CMOTIVE_HAVE_NETWORK)
#include <openssl/crypto.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <zlib.h>
#endif

static int backend_integer(cm_host_value *result, int64_t value) {
    result->kind=CM_HOST_INTEGER;result->integer=value;return 1;
}
static int backend_error(cm_host_context *context, char *error, size_t capacity,
                         int code, const char *message) {
    /* Report the error, then return failure explicitly to every caller. */
    cm_host_set_error(context,code);cm_host_fail(error,capacity,"%s",message);return 0;
}

#if defined(CMOTIVE_HAVE_NETWORK)
#define BACKEND_MAX_ITERATIONS 1000000u
#define BACKEND_MAX_PBKDF2_WORK 8000000u
#define BACKEND_MAX_DERIVED 1024u
#define BACKEND_MAX_SALT 1024u

static const unsigned char empty_byte=0;

static int buffer_valid(cm_host_context *context, const cm_host_value *value,
                         char *error, size_t capacity) {
    if (!value || value->kind!=CM_HOST_BYTES || value->capacity>CM_HOST_MAX_BUFFER ||
        value->size>value->capacity || (!value->data && value->capacity))
        return backend_error(context,error,capacity,EINVAL,"backend buffer is not a bounded managed byte buffer");
    return 1;
}
static int input_bytes(cm_host_context *context, const cm_host_value *value,
                        int64_t count, const unsigned char **data, size_t *length,
                        char *error, size_t capacity) {
    if (!buffer_valid(context,value,error,capacity)) return 0;
    if (count<0 || (uint64_t)count>value->capacity)
        return backend_error(context,error,capacity,EINVAL,"backend byte count is outside the managed buffer");
    *length=(size_t)count;*data=count?value->data:&empty_byte;return 1;
}
static int provider_error(cm_host_context *context, char *error, size_t capacity,
                           const char *message) {
    ERR_clear_error();return backend_error(context,error,capacity,EIO,message);
}
static int hex_result(cm_host_context *context, cm_host_value *result,
                      const unsigned char *bytes, size_t n, char *error, size_t capacity) {
    static const char digits[]="0123456789abcdef";
    char hex[2*EVP_MAX_MD_SIZE+1];size_t i;int ok;
    if (n>EVP_MAX_MD_SIZE) return provider_error(context,error,capacity,"backend digest provider returned an invalid length");
    for(i=0;i<n;++i) {hex[2*i]=digits[bytes[i]>>4];hex[2*i+1]=digits[bytes[i]&15];}
    hex[2*n]=0;ok=cm_host_return_string(result,hex,2*n,error,capacity);OPENSSL_cleanse(hex,sizeof(hex));
    if(!ok) cm_host_set_error(context,ENOMEM);
    return ok;
}

static int digest_call(cm_host_context *context, cm_host_value *arguments,
                       cm_host_value *result, int sha512, char *error, size_t capacity) {
    const unsigned char *input;size_t n,length=0;unsigned char digest[EVP_MAX_MD_SIZE];int ok;
    if(!input_bytes(context,arguments,arguments[1].integer,&input,&n,error,capacity)) return 0;
    ERR_clear_error();
    if(!EVP_Q_digest(NULL,sha512?"SHA512":"SHA256",NULL,input,n,digest,&length) || length!=(sha512?64u:32u)) {
        OPENSSL_cleanse(digest,sizeof(digest));return provider_error(context,error,capacity,"backend digest provider failed");
    }
    ok=hex_result(context,result,digest,length,error,capacity);OPENSSL_cleanse(digest,sizeof(digest));return ok;
}
static int hmac_call(cm_host_context *context, cm_host_value *arguments,
                     cm_host_value *result, int sha512, char *error, size_t capacity) {
    const unsigned char *key,*input;size_t kn,n,length=0;unsigned char digest[EVP_MAX_MD_SIZE];int ok;
    if(!input_bytes(context,arguments,arguments[1].integer,&key,&kn,error,capacity) ||
       !input_bytes(context,arguments+2,arguments[3].integer,&input,&n,error,capacity)) return 0;
    ERR_clear_error();
    if(!EVP_Q_mac(NULL,"HMAC",NULL,sha512?"SHA512":"SHA256",NULL,key,kn,input,n,digest,sizeof(digest),&length) ||
       length!=(sha512?64u:32u)) {
        OPENSSL_cleanse(digest,sizeof(digest));return provider_error(context,error,capacity,"backend HMAC provider failed");
    }
    ok=hex_result(context,result,digest,length,error,capacity);OPENSSL_cleanse(digest,sizeof(digest));return ok;
}
static int random_call(cm_host_context *context, cm_host_value *arguments,
                       cm_host_value *result, char *error, size_t capacity) {
    const unsigned char *unused;size_t n;unsigned char *temporary;
    if(!input_bytes(context,arguments,arguments[1].integer,&unused,&n,error,capacity)) return 0;
    if(!n) {arguments[0].size=0;return backend_integer(result,0);}
    temporary=(unsigned char *)OPENSSL_malloc(n);
    if(!temporary) return backend_error(context,error,capacity,ENOMEM,"out of memory staging backend random bytes");
    ERR_clear_error();
    if(RAND_bytes_ex(NULL,temporary,n,256)!=1) {
        OPENSSL_clear_free(temporary,n);return provider_error(context,error,capacity,"backend secure random provider failed");
    }
    memcpy(arguments[0].data,temporary,n);arguments[0].size=n;OPENSSL_clear_free(temporary,n);
    return backend_integer(result,(int64_t)n);
}
static int equal_call(cm_host_context *context, cm_host_value *arguments,
                      cm_host_value *result, char *error, size_t capacity) {
    const unsigned char *left,*right;size_t ln,rn;
    if(!input_bytes(context,arguments,arguments[1].integer,&left,&ln,error,capacity) ||
       !input_bytes(context,arguments+2,arguments[3].integer,&right,&rn,error,capacity)) return 0;
    /* Lengths are public inputs. Only equal-length contents are compared in
     * constant time by the provider, without a VM-level byte comparison loop. */
    return backend_integer(result,ln==rn && (!ln || CRYPTO_memcmp(left,right,ln)==0));
}
static int pbkdf2_call(cm_host_context *context, cm_host_value *arguments,
                       cm_host_value *result, char *error, size_t capacity) {
    const unsigned char *password,*salt,*unused;size_t pn,sn,n,blocks;unsigned char *temporary;
    int64_t iterations=arguments[4].integer;
    if(!input_bytes(context,arguments,arguments[1].integer,&password,&pn,error,capacity) ||
       !input_bytes(context,arguments+2,arguments[3].integer,&salt,&sn,error,capacity) ||
       !input_bytes(context,arguments+5,arguments[6].integer,&unused,&n,error,capacity)) return 0;
    if(sn<1 || sn>BACKEND_MAX_SALT || n<1 || n>BACKEND_MAX_DERIVED ||
       iterations<1 || iterations>BACKEND_MAX_ITERATIONS)
        return backend_error(context,error,capacity,EINVAL,"backend PBKDF2 requires salt/output 1..1024 bytes and iterations 1..1000000");
    blocks=(n+31)/32;
    if((uint64_t)iterations>BACKEND_MAX_PBKDF2_WORK/blocks)
        return backend_error(context,error,capacity,EINVAL,"backend PBKDF2 iteration/output work limit exceeded");
    temporary=(unsigned char *)OPENSSL_malloc(n);
    if(!temporary) return backend_error(context,error,capacity,ENOMEM,"out of memory staging backend derived key");
    ERR_clear_error();
    if(PKCS5_PBKDF2_HMAC((const char *)password,(int)pn,salt,(int)sn,(int)iterations,EVP_sha256(),(int)n,temporary)!=1) {
        OPENSSL_clear_free(temporary,n);return provider_error(context,error,capacity,"backend PBKDF2 provider failed");
    }
    memcpy(arguments[5].data,temporary,n);arguments[5].size=n;OPENSSL_clear_free(temporary,n);
    return backend_integer(result,(int64_t)n);
}

static int compression_init(cm_host_context *context, z_stream *stream, gz_header *header,
                             int gzip, int level, char *error, size_t capacity) {
    int rc;memset(stream,0,sizeof(*stream));
    rc=deflateInit2(stream,level,Z_DEFLATED,gzip?31:15,8,Z_DEFAULT_STRATEGY);
    if(rc!=Z_OK) return backend_error(context,error,capacity,rc==Z_MEM_ERROR?ENOMEM:EIO,"backend compression initialization failed");
    if(gzip) {
        memset(header,0,sizeof(*header));header->os=255; /* mtime=0; no host-dependent metadata */
        if(deflateSetHeader(stream,header)!=Z_OK) {
            deflateEnd(stream);return backend_error(context,error,capacity,EIO,"backend gzip header initialization failed");
        }
    }
    return 1;
}
static int bound_call(cm_host_context *context, cm_host_value *arguments,
                      cm_host_value *result, int gzip, char *error, size_t capacity) {
    z_stream stream;gz_header header;uLong bound;int64_t n=arguments[0].integer;
    if(n<0 || (uint64_t)n>CM_HOST_MAX_BUFFER)
        return backend_error(context,error,capacity,EINVAL,"backend compression input bound must be 0..1048576");
    if(!compression_init(context,&stream,&header,gzip,Z_DEFAULT_COMPRESSION,error,capacity)) return 0;
    bound=deflateBound(&stream,(uLong)n);deflateEnd(&stream);
    return backend_integer(result,(int64_t)bound);
}
static int compress_call(cm_host_context *context, cm_host_value *arguments,
                         cm_host_value *result, int gzip, char *error, size_t capacity) {
    const unsigned char *input;size_t n,limit,produced;unsigned char *temporary;
    z_stream stream;gz_header header;int rc;int64_t level=arguments[3].integer;
    if(!input_bytes(context,arguments,arguments[1].integer,&input,&n,error,capacity) ||
       !buffer_valid(context,arguments+2,error,capacity)) return 0;
    if(level < -1 || level>9) return backend_error(context,error,capacity,EINVAL,"backend compression level must be -1..9");
    limit=arguments[2].capacity;
    temporary=(unsigned char *)malloc(limit+1);
    if(!temporary) return backend_error(context,error,capacity,ENOMEM,"out of memory staging backend compressed data");
    if(!compression_init(context,&stream,&header,gzip,(int)level,error,capacity)) {free(temporary);return 0;}
    stream.next_in=(Bytef *)input;stream.avail_in=(uInt)n;
    stream.next_out=temporary;stream.avail_out=(uInt)(limit+1);
    rc=deflate(&stream,Z_FINISH);produced=(size_t)stream.total_out;
    if(rc!=Z_STREAM_END || stream.total_in!=(uLong)n || produced>limit) {
        deflateEnd(&stream);free(temporary);
        return backend_error(context,error,capacity,rc==Z_MEM_ERROR?ENOMEM:ENOBUFS,"backend compression did not fit a complete stream in the output buffer");
    }
    deflateEnd(&stream);if(produced) memcpy(arguments[2].data,temporary,produced);
    arguments[2].size=produced;free(temporary);return backend_integer(result,(int64_t)produced);
}
static int decompress_call(cm_host_context *context, cm_host_value *arguments,
                           cm_host_value *result, int gzip, char *error, size_t capacity) {
    const unsigned char *input,*unused;size_t n,limit,produced,consumed;unsigned char *temporary;
    z_stream stream;int rc;
    if(!input_bytes(context,arguments,arguments[1].integer,&input,&n,error,capacity) ||
       !input_bytes(context,arguments+2,arguments[3].integer,&unused,&limit,error,capacity)) return 0;
    temporary=(unsigned char *)malloc(limit+1);
    if(!temporary) return backend_error(context,error,capacity,ENOMEM,"out of memory staging backend decompressed data");
    memset(&stream,0,sizeof(stream));rc=inflateInit2(&stream,gzip?31:15);
    if(rc!=Z_OK) {
        free(temporary);return backend_error(context,error,capacity,rc==Z_MEM_ERROR?ENOMEM:EIO,"backend decompression initialization failed");
    }
    stream.next_in=(Bytef *)input;stream.avail_in=(uInt)n;
    stream.next_out=temporary;stream.avail_out=(uInt)(limit+1);
    rc=inflate(&stream,Z_FINISH);produced=(size_t)stream.total_out;consumed=(size_t)stream.total_in;
    inflateEnd(&stream);
    if(produced>limit) {
        free(temporary);return backend_error(context,error,capacity,ENOBUFS,"backend decompression output limit exceeded");
    }
    if(rc!=Z_STREAM_END) {
        free(temporary);return backend_error(context,error,capacity,rc==Z_MEM_ERROR?ENOMEM:EINVAL,
            rc==Z_NEED_DICT?"backend decompression preset dictionaries are unsupported":"backend decompression requires valid, complete input within the output limit");
    }
    if(consumed!=n) {
        free(temporary);return backend_error(context,error,capacity,EINVAL,"backend decompression accepts exactly one stream without trailing data");
    }
    if(produced) memcpy(arguments[2].data,temporary,produced);
    arguments[2].size=produced;free(temporary);return backend_integer(result,(int64_t)produced);
}
#endif

int cm_backend_call(cm_host_context *context, const char *operation, cm_host_value *arguments,
                     cm_host_value *result, char *error, size_t capacity) {
    if(!context || !operation || !result) return cm_host_fail(error,capacity,"invalid managed backend call");
    cm_host_set_error(context,0);
    if(!strcmp(operation,"available")) {
#if defined(CMOTIVE_HAVE_NETWORK)
        return backend_integer(result,1);
#else
        return backend_integer(result,0);
#endif
    }
#if defined(CMOTIVE_HAVE_NETWORK)
    if(!strcmp(operation,"crypto_version") || !strcmp(operation,"compression_version")) {
        const char *version=!strcmp(operation,"crypto_version")?OpenSSL_version(OPENSSL_VERSION):zlibVersion();
        int ok=cm_host_return_string(result,version,strlen(version),error,capacity);
        if(!ok) cm_host_set_error(context,ENOMEM);
        return ok;
    }
    if(!strcmp(operation,"crypto_random")) return random_call(context,arguments,result,error,capacity);
    if(!strcmp(operation,"crypto_sha256")) return digest_call(context,arguments,result,0,error,capacity);
    if(!strcmp(operation,"crypto_sha512")) return digest_call(context,arguments,result,1,error,capacity);
    if(!strcmp(operation,"crypto_hmac_sha256")) return hmac_call(context,arguments,result,0,error,capacity);
    if(!strcmp(operation,"crypto_hmac_sha512")) return hmac_call(context,arguments,result,1,error,capacity);
    if(!strcmp(operation,"crypto_equal")) return equal_call(context,arguments,result,error,capacity);
    if(!strcmp(operation,"crypto_pbkdf2_sha256")) return pbkdf2_call(context,arguments,result,error,capacity);
    if(!strcmp(operation,"zlib_compress")) return compress_call(context,arguments,result,0,error,capacity);
    if(!strcmp(operation,"gzip_compress")) return compress_call(context,arguments,result,1,error,capacity);
    if(!strcmp(operation,"zlib_decompress")) return decompress_call(context,arguments,result,0,error,capacity);
    if(!strcmp(operation,"gzip_decompress")) return decompress_call(context,arguments,result,1,error,capacity);
    if(!strcmp(operation,"zlib_bound")) return bound_call(context,arguments,result,0,error,capacity);
    if(!strcmp(operation,"gzip_bound")) return bound_call(context,arguments,result,1,error,capacity);
    return backend_error(context,error,capacity,EINVAL,"unsupported managed backend operation");
#else
    (void)arguments;
    return backend_error(context,error,capacity,ENOSYS,"backend cryptography/compression requires the external dependency profile");
#endif
}
