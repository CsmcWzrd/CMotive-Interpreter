/* Managed interpreter host services. Boost Software License 1.0.
 * These are VM host operations, not native CMotive linkage or an FFI. */
#define _POSIX_C_SOURCE 200809L
#include "host_services.h"
#include "extended80_parse.h"
#include "extended80_format.h"
#include "extended80_decimal.h"
#include "extended80_hex.h"
#include <fenv.h>
#include "host_extensions.h"
#include <errno.h>
#include <float.h>
#include <inttypes.h>
#include <limits.h>
#include <locale.h>
#include <math.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <time.h>
#if defined(_WIN32)
#include <direct.h>
#include <io.h>
/* Winsock2 must precede windows.h; SOCKET is pointer-width, not an int. */
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#else
#include <unistd.h>
#include <fcntl.h>
#include <pthread.h>
#include <semaphore.h>
#include <sched.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#endif
#include <sys/stat.h>

#if defined(_WIN32)
typedef SOCKET cm_socket;
typedef int cm_socklen;
#define CM_INVALID_SOCKET INVALID_SOCKET
#define cm_socket_close closesocket
#define cm_socket_error WSAGetLastError
#define cm_socket_parse InetPtonA
#else
typedef int cm_socket;
typedef socklen_t cm_socklen;
#define CM_INVALID_SOCKET (-1)
#define cm_socket_close close
static int cm_socket_error(void) { return errno; }
#define cm_socket_parse inet_pton
#endif

#define MATH_UNARY(X) X(sin) X(cos) X(tan) X(asin) X(acos) X(atan) X(sinh) X(cosh) X(tanh) X(exp) X(exp2) X(expm1) X(log) X(log10) X(log2) X(log1p) X(sqrt) X(cbrt) X(ceil) X(floor) X(trunc) X(round) X(nearbyint) X(rint) X(fabs) X(erf) X(erfc) X(tgamma) X(lgamma) X(logb)
#define MATH_BINARY(X) X(atan2) X(pow) X(hypot) X(fmod) X(remainder) X(copysign) X(fmax) X(fmin) X(fdim) X(nextafter)
static const cm_host_descriptor descriptors[] = {
#define CM_HOST_OP(name,args,result) {name,args,result},
#include "host_intrinsics.def"
#undef CM_HOST_OP
};

typedef struct parse_row { char **cells; size_t count; } parse_row;
typedef struct parse_table { parse_row *rows; size_t count; size_t total; } parse_table;
typedef enum resource_kind { R_FREE, R_FILE, R_SOCKET, R_THREAD, R_MUTEX, R_RWLOCK, R_SPIN, R_COND, R_SEM, R_PARSE, R_EXTENSION } resource_kind;
typedef struct resource {
    int64_t id;
    resource_kind kind;
    union { FILE *file; cm_socket socket; parse_table *table;
        struct { const char *type; void *data; cm_host_resource_destructor destroy; } extension;
#if !defined(_WIN32)
        pthread_mutex_t mutex; pthread_rwlock_t rwlock; pthread_cond_t cond; sem_t sem;
#endif
    } object;
} resource;
struct cm_host_context {
    FILE *input, *output, *diagnostics, *log_output, *log_file;
    resource *handles;
    int64_t next_id, current_thread;
    int last_error, log_level;
    char input_format[32], output_format[32];
#if defined(_WIN32)
    int winsock_started;
#else
    locale_t numeric_locale;
#endif
};

static int fail(char *error, size_t capacity, const char *format, ...) {
    va_list ap;
    if (error && capacity) { va_start(ap, format); vsnprintf(error, capacity, format, ap); va_end(ap); }
    return 0;
}
int cm_host_fail(char *error, size_t capacity, const char *format, ...) {
    va_list ap;
    if(error&&capacity){va_start(ap,format);vsnprintf(error,capacity,format,ap);va_end(ap);}
    return 0;
}
void cm_host_set_error(cm_host_context *context,int value) {
    if(context)context->last_error=value;
}
const cm_host_descriptor *cm_host_descriptors(size_t *count) {
    if (count) *count = sizeof(descriptors)/sizeof(descriptors[0]);
    return descriptors;
}
const cm_host_descriptor *cm_host_find(const char *name) {
    size_t i;
    if (!name) return NULL;
    for (i=0;i<sizeof(descriptors)/sizeof(descriptors[0]);i++) if (!strcmp(name,descriptors[i].name)) return &descriptors[i];
    return NULL;
}
size_t cm_host_format_prefix(const cm_host_descriptor *descriptor) {
    if(!descriptor||!descriptor->name||!descriptor->arguments)return 0;
    if(!strcmp(descriptor->name,"cmotive_sys_io_format_values")&&
       !strcmp(descriptor->arguments,"s*"))return 1;
    if(!strcmp(descriptor->name,"cmotive_sys_io_sprintf_values")&&
       !strcmp(descriptor->arguments,"Bs*"))return 2;
    return 0;
}
void cm_host_value_clear(cm_host_value *value) {
    if (!value) return;
    if (value->owned) free(value->data);
    memset(value,0,sizeof(*value));
}
static void parse_free(parse_table *table) {
    size_t row,col;
    if (!table) return;
    for(row=0;row<table->count;row++) { for(col=0;col<table->rows[row].count;col++) free(table->rows[row].cells[col]); free(table->rows[row].cells); }
    free(table->rows); free(table);
}
cm_host_context *cm_host_create(FILE *input, FILE *output, FILE *diagnostics) {
    cm_host_context *context=(cm_host_context *)calloc(1,sizeof(*context));
    if (!context) return NULL;
    context->handles=(resource *)calloc(CM_HOST_MAX_HANDLES,sizeof(resource));
    if (!context->handles) {free(context); return NULL;}
#if !defined(_WIN32)
    context->numeric_locale=newlocale(LC_NUMERIC_MASK,"C",(locale_t)0);
    if(!context->numeric_locale){free(context->handles);free(context);return NULL;}
#endif
    context->input=input?input:stdin; context->output=output?output:stdout; context->diagnostics=diagnostics?diagnostics:stderr;
    context->log_output=context->diagnostics;
    context->next_id=1;
    return context;
}
void cm_host_destroy(cm_host_context *context) {
    size_t i;
    if (!context) return;
    if (context->log_file) fclose(context->log_file);
    for(i=0;i<CM_HOST_MAX_HANDLES;i++) {
        resource *r=&context->handles[i];
        if(r->kind==R_FILE) fclose(r->object.file);
        else if(r->kind==R_PARSE) parse_free(r->object.table);
        else if(r->kind==R_EXTENSION) r->object.extension.destroy(r->object.extension.data);
        else if(r->kind==R_SOCKET) cm_socket_close(r->object.socket);
#if !defined(_WIN32)
        else if(r->kind==R_MUTEX || r->kind==R_SPIN) pthread_mutex_destroy(&r->object.mutex);
        else if(r->kind==R_RWLOCK) pthread_rwlock_destroy(&r->object.rwlock);
        else if(r->kind==R_COND) pthread_cond_destroy(&r->object.cond);
        else if(r->kind==R_SEM) sem_destroy(&r->object.sem);
#endif
    }
#if defined(_WIN32)
    if(context->winsock_started) WSACleanup();
#else
    freelocale(context->numeric_locale);
#endif
    free(context->handles); free(context);
}
static resource *allocate_handle(cm_host_context *context,resource_kind kind,char *error,size_t capacity) {
    size_t i;
    if(context->next_id>INT32_MAX) {fail(error,capacity,"managed host handle identifier space exhausted");return NULL;}
    for(i=0;i<CM_HOST_MAX_HANDLES;i++) if(context->handles[i].kind==R_FREE) {
        resource *r=&context->handles[i]; memset(r,0,sizeof(*r));r->kind=kind;r->id=context->next_id++;return r;
    }
    fail(error,capacity,"managed host resource limit (%u) exceeded",CM_HOST_MAX_HANDLES);return NULL;
}
static resource *get_handle(cm_host_context *context,int64_t id,resource_kind kind,char *error,size_t capacity) {
    size_t i;
    for(i=0;i<CM_HOST_MAX_HANDLES;i++) if(context->handles[i].kind!=R_FREE&&context->handles[i].id==id) {
        if(context->handles[i].kind==kind) return &context->handles[i];
        fail(error,capacity,"host resource handle has the wrong resource type");return NULL;
    }
    fail(error,capacity,"invalid or closed managed host resource handle");return NULL;
}
static void close_handle(resource *r) { memset(r,0,sizeof(*r)); }
/* Extension IDs are globally distinct as well as context-owned. This prevents
 * an embedding caller's foreign integer ID from aliasing an unrelated live
 * resource in another context. Ordinary legacy I32 socket IDs are unchanged. */
static atomic_uint_fast64_t next_extension_id=ATOMIC_VAR_INIT(UINT64_C(4294967296));
int64_t cm_host_resource_add(cm_host_context *context,const char *type,void *object,
                            cm_host_resource_destructor destroy,char *error,size_t capacity) {
    resource *r;uint_fast64_t id=atomic_load_explicit(&next_extension_id,memory_order_relaxed);
    if(!context||!type||!*type||!object||!destroy){fail(error,capacity,"invalid host extension resource");return 0;}
    do {
        if(id>=(uint_fast64_t)INT64_MAX){fail(error,capacity,"managed extension identifier space exhausted");return 0;}
    } while(!atomic_compare_exchange_weak_explicit(&next_extension_id,&id,id+1,memory_order_relaxed,memory_order_relaxed));
    r=allocate_handle(context,R_EXTENSION,error,capacity);if(!r)return 0;
    r->id=(int64_t)id;
    r->object.extension.type=type;r->object.extension.data=object;r->object.extension.destroy=destroy;
    return r->id;
}
void *cm_host_resource_get(cm_host_context *context,int64_t id,const char *type,char *error,size_t capacity) {
    resource *r;
    if(!context||!type){fail(error,capacity,"host extension context and resource type are required");return NULL;}
    r=get_handle(context,id,R_EXTENSION,error,capacity);if(!r)return NULL;
    if(strcmp(r->object.extension.type,type)){fail(error,capacity,"host extension resource has the wrong type");return NULL;}
    return r->object.extension.data;
}
int cm_host_resource_find_unique(cm_host_context *context,const char *type,void **out,
                                 char *error,size_t capacity) {
    size_t i;void *found=NULL;
    if(out)*out=NULL;
    if(!context||!type||!*type||!out)
        return fail(error,capacity,"private host state requires a context, type and output");
    for(i=0;i<CM_HOST_MAX_HANDLES;++i){
        resource *r=&context->handles[i];
        if(r->kind!=R_EXTENSION||strcmp(r->object.extension.type,type))continue;
        if(found)return fail(error,capacity,"private host state type is not unique");
        found=r->object.extension.data;
    }
    *out=found;return 1;
}
int cm_host_resource_close(cm_host_context *context,int64_t id,const char *type,char *error,size_t capacity) {
    resource *r;void *data;cm_host_resource_destructor destroy;
    if(!context||!type)return fail(error,capacity,"host extension context and resource type are required");
    if(!id)return 1;
    if(!cm_host_resource_get(context,id,type,error,capacity))return 0;
    r=get_handle(context,id,R_EXTENSION,error,capacity);
    data=r->object.extension.data;destroy=r->object.extension.destroy;
    close_handle(r);destroy(data);return 1;
}
static const char *string_arg(const cm_host_value *v) { return v->data?(const char *)v->data:""; }
static int64_t finish_console_output(cm_host_context *context,int64_t written) {
    /* Parrot's print/say operations have their own output handle. Publish
     * FILE-backed console output before returning to the VM so interleaving
     * these two paths preserves source order, including newline-free output.
     * Keep caller-owned FILE buffering configuration and normal OS failures. */
    if(written>=0&&fflush(context->output)==EOF)written=-1;
    if(written<0)context->last_error=errno?errno:EIO;
    return written;
}
static int string_result(cm_host_value *result,const char *s,size_t n,char *error,size_t capacity) {
    result->kind=CM_HOST_STRING;
    if(!s) return 1;
    if(n>=CM_HOST_MAX_BUFFER) return fail(error,capacity,"host result string exceeds managed allocation limit");
    result->data=(unsigned char *)malloc(n+1);
    if(!result->data) return fail(error,capacity,"out of memory creating managed string result");
    memcpy(result->data,s,n);result->data[n]=0;result->size=n;result->capacity=n+1;result->owned=1;result->managed_owned=1;return 1;
}
int cm_host_return_string(cm_host_value *result,const char *s,size_t n,char *error,size_t capacity) {
    int ok=string_result(result,s,n,error,capacity);result->managed_owned=0;return ok;
}
static int validate_values(const cm_host_descriptor *d,cm_host_value *a,size_t n,char *error,size_t capacity) {
    size_t i,prefix=cm_host_format_prefix(d);
    if((prefix?(n<prefix||n-prefix>CM_HOST_MAX_FORMAT_ARGS):
       (n!=strlen(d->arguments)||n>CM_HOST_MAX_ARGS))||(!a&&n))
        return fail(error,capacity,"incorrect argument count for host operation %s",d->name);
    for(i=0;i<n;i++) {
        char type=prefix&&i>=prefix?'*':d->arguments[i]; cm_host_kind kind=CM_HOST_VOID;
        switch(type) {case 'i':kind=CM_HOST_INTEGER;break;case 'n':kind=CM_HOST_NUMBER;break;case 'l':kind=CM_HOST_EXTENDED;break;case 's':kind=CM_HOST_STRING;break;case 'b':case 'B':kind=CM_HOST_BYTES;break;case 'h':kind=CM_HOST_HANDLE;break;case 'I':kind=CM_HOST_INTEGER_REF;break;case 'N':kind=CM_HOST_NUMBER_REF;break;
        case 'a':return fail(error,capacity,"format argument collection must be flattened by the VM bridge");
        case '*':
            kind=a[i].kind;
            if(kind!=CM_HOST_INTEGER&&kind!=CM_HOST_UNSIGNED&&kind!=CM_HOST_NUMBER&&
               kind!=CM_HOST_EXTENDED&&kind!=CM_HOST_STRING)
                return fail(error,capacity,"format argument %zu must be a typed scalar or string",i-prefix+1);
            if(kind==CM_HOST_EXTENDED&&!cm_host_ldouble_supported()&&!cm_host_ldouble_uses_portable())
                return fail(error,capacity,"Ldouble requires the qualified little-endian x87 binary80 profile");
            if(kind==CM_HOST_STRING)type='s';
            break;
        default:return fail(error,capacity,"invalid host signature");}
        if(a[i].kind!=kind) return fail(error,capacity,"incorrect type for host argument %zu of %s",i+1,d->name);
        if(type=='s'||type=='b'||type=='B') {
            if(a[i].capacity>CM_HOST_MAX_BUFFER||a[i].size>a[i].capacity||(!a[i].data&&a[i].capacity)) return fail(error,capacity,"invalid managed buffer bounds for host argument %zu",i+1);
            if(type=='s'&&a[i].data&&(a[i].size>=a[i].capacity||a[i].data[a[i].size]!=0||memchr(a[i].data,0,a[i].size))) return fail(error,capacity,"host string argument is not a bounded NUL-terminated string");
        }
    }
    return 1;
}
static int requested_bytes(cm_host_value *buffer,int64_t n,size_t *length,char *error,size_t capacity) {
    if(n<0||(uint64_t)n>buffer->capacity) return fail(error,capacity,"host byte count exceeds managed buffer bounds");
    *length=(size_t)n;return 1;
}
static int literal_format(const char *format,char **output,size_t *size,char *error,size_t capacity) {
    size_t i,n=strlen(format),j=0;char *p=(char *)malloc(n+1);
    if(!p) return fail(error,capacity,"out of memory formatting text");
    for(i=0;i<n;i++) {
        if(format[i]=='%') {if(i+1>=n||format[i+1]!='%'){free(p);return fail(error,capacity,"format conversion requires a typed argument; this Printf/Sprintf overload accepts literal text and %% only");}i++;}
        p[j++]=format[i];
    }
    p[j]=0;*output=p;*size=j;return 1;
}
static int read_token(cm_host_context *context,char *buffer,size_t capacity) {
    int c;size_t n=0;int overflow=0;
    do {c=fgetc(context->input);}while(c!=EOF&&isspace((unsigned char)c));
    if(c==EOF)return EOF;
    do {if(n+1<capacity)buffer[n++]=(char)c;else overflow=1;c=fgetc(context->input);}while(c!=EOF&&!isspace((unsigned char)c));
    if(capacity)buffer[n]=0;
    if(overflow){context->last_error=ENOBUFS;return -2;}return 1;
}
enum stream_value_kind {STREAM_ANY,STREAM_STRING,STREAM_INT,STREAM_UINT,STREAM_DOUBLE,STREAM_EXTENDED};
static int normalize_stream_format(const char *input,enum stream_value_kind kind,char normalized[256],char *conversion,char *error,size_t capacity) {
    const char *source=input;size_t i=0,o=0;char found=0;
    if(!*source&&kind!=STREAM_ANY)source=kind==STREAM_STRING?"%s":kind==STREAM_INT?"%jd":kind==STREAM_UINT?"%ju":kind==STREAM_DOUBLE?"%.17g":"%.21Lg";
    if(strlen(source)>=240)return fail(error,capacity,"stream format exceeds the bounded format length");
    while(source[i]) {
        size_t start,length_start,flags_end,flag;unsigned width=0,precision=0;int has_precision=0;char code;int length=0;
        if(source[i]!='%'){normalized[o++]=source[i++];continue;}
        if(source[i+1]=='%'){normalized[o++]='%';normalized[o++]='%';i+=2;continue;}
        if(found)return fail(error,capacity,"stream format accepts exactly one typed value conversion");
        start=i++;
        while(source[i]&&strchr("-+ #0",source[i]))i++;
        flags_end=i;
        while(source[i]>='0'&&source[i]<='9'){width=width*10u+(unsigned)(source[i++]-'0');if(width>CM_HOST_MAX_BUFFER)return fail(error,capacity,"stream format width exceeds the managed output limit");}
        if(source[i]=='.') {
            has_precision=1;i++;
            while(source[i]>='0'&&source[i]<='9'){precision=precision*10u+(unsigned)(source[i++]-'0');if(precision>CM_HOST_MAX_BUFFER)return fail(error,capacity,"stream format precision exceeds the managed output limit");}
        }
        length_start=i;
        if(source[i]=='h'||source[i]=='l'){length=source[i++];if(source[i]==length){length+=256;i++;}}
        else if(source[i]&&strchr("jztL",source[i]))length=source[i++];
        code=source[i];if(!code)return fail(error,capacity,"unterminated stream format conversion");
        if(code=='s') {
            if(length)return fail(error,capacity,"wide native string formats are unavailable; use a managed Char string");
            if(kind!=STREAM_ANY&&kind!=STREAM_STRING)return fail(error,capacity,"stream format does not match the typed value");
        }else if(code=='c') {
            if(length||has_precision)return fail(error,capacity,"character stream format has an unsupported length or precision");
            if(kind!=STREAM_ANY&&kind!=STREAM_INT&&kind!=STREAM_UINT)return fail(error,capacity,"stream character format requires an integer value");
        }else if(code=='d'||code=='i') {
            if(length=='L')return fail(error,capacity,"integer stream format has an invalid length modifier");
            if(kind!=STREAM_ANY&&kind!=STREAM_INT)return fail(error,capacity,"stream integer format requires a signed value");
        }else if(strchr("uoxX",code)) {
            if(length=='L')return fail(error,capacity,"integer stream format has an invalid length modifier");
            if(kind!=STREAM_ANY&&kind!=STREAM_UINT)return fail(error,capacity,"stream integer format requires an unsigned value");
        }else if(strchr("fFeEgGaA",code)) {
            if(length&&length!='l'&&length!='L')return fail(error,capacity,"floating stream format has an invalid length modifier");
            if(kind!=STREAM_ANY&&kind!=STREAM_DOUBLE&&kind!=STREAM_EXTENDED)return fail(error,capacity,"stream floating format requires a floating value");
        }else return fail(error,capacity,"unsupported stream format conversion; only one typed scalar or string is allowed");
        for(flag=start+1;flag<flags_end;flag++) {
            char option=source[flag];
            if(option=='-')continue;
            if((option=='+'||option==' ')&&strchr("difFeEgGaA",code))continue;
            if(option=='#'&&strchr("oxXfFeEgGaA",code))continue;
            if(option=='0'&&strchr("diuoxXfFeEgGaA",code))continue;
            return fail(error,capacity,"stream format flag is invalid for its conversion");
        }
        if(o+length_start-start+3>=256)return fail(error,capacity,"stream format exceeds the bounded format length");
        memcpy(normalized+o,source+start,length_start-start);o+=length_start-start;
        if(strchr("diuoxX",code))normalized[o++]='j';
        else if(strchr("fFeEgGaA",code)&&kind==STREAM_EXTENDED)normalized[o++]='L';
        normalized[o++]=code;found=code;i++;
    }
    normalized[o]=0;*conversion=found;return 1;
}
static int formatted_values_call(cm_host_context *context,cm_host_value *arguments,size_t count,
                                 int destination,cm_host_value *result,char *error,size_t capacity);
static int stream_format_call(cm_host_context *context,const char *suffix,cm_host_value *a,cm_host_value *r,char *error,size_t capacity) {
    enum stream_value_kind kind;char normalized[256],conversion=0;char *rendered=NULL;int needed,written;size_t size;
#if !defined(_WIN32)
    locale_t previous;
#endif
    if(!strcmp(suffix,"validate_output_format"))return normalize_stream_format(string_arg(&a[0]),STREAM_ANY,normalized,&conversion,error,capacity);
    if(!strcmp(suffix,"format_string"))kind=STREAM_STRING;
    else if(!strcmp(suffix,"format_int"))kind=STREAM_INT;
    else if(!strcmp(suffix,"format_uint"))kind=STREAM_UINT;
    else if(!strcmp(suffix,"format_double"))kind=STREAM_DOUBLE;
    else if(!strcmp(suffix,"format_ldouble"))kind=STREAM_EXTENDED;
    else return fail(error,capacity,"unknown typed stream format operation");
    if(!normalize_stream_format(string_arg(&a[0]),kind,normalized,&conversion,error,capacity))return 0;
    if(kind==STREAM_EXTENDED&&!cm_host_ldouble_supported()&&!cm_host_ldouble_uses_portable())
        return fail(error,capacity,"Ldouble requires the qualified little-endian x87 binary80 profile");
    if(kind==STREAM_EXTENDED&&cm_host_ldouble_uses_portable()&&conversion) {
        /* Reuse the same validated, staged formatter as typed printf.
         * This preserves literal percent escapes and writes nothing on error. */
        cm_host_value staged[2]={a[0],a[1]};
        staged[0].data=(unsigned char *)normalized;
        staged[0].size=strlen(normalized);staged[0].capacity=staged[0].size+1;
        staged[0].owned=0;
        return formatted_values_call(context,staged,2,0,r,error,capacity);
    }
    if(conversion=='c'&&(a[1].integer<0||a[1].integer>255))return fail(error,capacity,"stream character is outside the unsigned byte range");
    if(!conversion) {
        if(!literal_format(normalized,&rendered,&size,error,capacity))return 0;
    }else {
#if !defined(_WIN32)
        previous=uselocale(context->numeric_locale);
#endif
#define STREAM_RENDER(destination,limit) (conversion=='c'?snprintf(destination,limit,normalized,(int)a[1].integer):kind==STREAM_STRING?snprintf(destination,limit,normalized,string_arg(&a[1])):kind==STREAM_INT?snprintf(destination,limit,normalized,(intmax_t)a[1].integer):kind==STREAM_UINT?snprintf(destination,limit,normalized,(uintmax_t)(uint64_t)a[1].integer):kind==STREAM_DOUBLE?snprintf(destination,limit,normalized,a[1].number):snprintf(destination,limit,normalized,a[1].extended))
        needed=STREAM_RENDER(NULL,0);
        if(needed>=0&&(unsigned)needed<CM_HOST_MAX_BUFFER)rendered=(char *)malloc((size_t)needed+1);
        written=rendered?STREAM_RENDER(rendered,(size_t)needed+1):-1;
#undef STREAM_RENDER
#if !defined(_WIN32)
        uselocale(previous);
#endif
        if(needed<0)return fail(error,capacity,"typed stream formatting failed");
        if((unsigned)needed>=CM_HOST_MAX_BUFFER)return fail(error,capacity,"formatted stream value exceeds the managed output limit");
        if(!rendered)return fail(error,capacity,"out of memory formatting stream value");
        if(written!=needed){free(rendered);return fail(error,capacity,"typed stream format produced inconsistent output");}
        size=(size_t)needed;
    }
    r->integer=finish_console_output(context,fwrite(rendered,1,size,context->output)==size?(int64_t)size:-1);
    free(rendered);return 1;
}
typedef struct output_conversion {
    size_t start,end,argument;
    char normalized[48],code;
    cm_host_kind kind;
    unsigned width,flags;
    int precision;
} output_conversion;
typedef struct output_format {
    output_conversion conversions[CM_HOST_MAX_FORMAT_ARGS];
    size_t count,literal_bytes;
} output_format;
typedef struct output_arguments {
    size_t next;
    int mode;
    unsigned char used[CM_HOST_MAX_FORMAT_ARGS];
    unsigned char compatible_kinds[CM_HOST_MAX_FORMAT_ARGS];
} output_arguments;
enum output_kind_mask {
    OUTPUT_SIGNED=1u, OUTPUT_UNSIGNED=2u, OUTPUT_NUMBER=4u,
    OUTPUT_EXTENDED=8u, OUTPUT_STRING=16u
};

/* The typed argument vector is a language value protocol. No user format or
 * untyped argument list ever reaches a native variadic function. Each validated
 * conversion below is normalized and rendered with one statically chosen C
 * argument type, and no external output happens until all conversions succeed. */
static int output_argument(const cm_host_value *values,size_t count,int syntax_only,
                           output_arguments *arguments,unsigned requested,unsigned required_kinds,
                           size_t *selected,
                           const cm_host_value **value,
                           char *error,size_t capacity) {
    int mode=requested?2:1;
    size_t index=requested?(size_t)requested-1u:arguments->next;
    if(arguments->mode&&arguments->mode!=mode)
        return fail(error,capacity,"formatted output cannot mix numbered and sequential arguments");
    if(index>=CM_HOST_MAX_FORMAT_ARGS)
        return fail(error,capacity,"formatted output exceeds the %u typed argument limit",CM_HOST_MAX_FORMAT_ARGS);
    if(!syntax_only&&index>=count)
        return fail(error,capacity,"formatted output has fewer values than its format requires");
    if(arguments->compatible_kinds[index]&&
       !(arguments->compatible_kinds[index]&required_kinds))
        return fail(error,capacity,"numbered formatted output reuses one position with incompatible types");
    arguments->mode=mode;arguments->used[index]=1;
    arguments->compatible_kinds[index]=(unsigned char)(arguments->compatible_kinds[index]?
        arguments->compatible_kinds[index]&required_kinds:required_kinds);
    if(index>=arguments->next)arguments->next=index+1u;
    if(selected)*selected=index;
    *value=syntax_only?NULL:&values[index];
    return 1;
}
/* Look ahead without consuming an ordinary decimal width. Numbered selectors
 * are bounded independently of field widths, including syntax-only checks. */
static int output_position(const char *format,size_t *position,unsigned *argument,
                           char *error,size_t capacity) {
    size_t at=*position;unsigned number=0;int excess=0;
    *argument=0;
    while(format[at]>='0'&&format[at]<='9') {
        unsigned digit=(unsigned)(format[at++]-'0');
        if(number>(CM_HOST_MAX_FORMAT_ARGS-digit)/10u)excess=1;
        else if(!excess)number=number*10u+digit;
    }
    if(at==*position||format[at]!='$')return 1;
    if(excess||!number)
        return fail(error,capacity,"formatted output argument position must be from 1 to %u",CM_HOST_MAX_FORMAT_ARGS);
    *position=at+1u;*argument=number;return 1;
}
static int output_decimal(const char *format,size_t *position,unsigned *value,
                          char *error,size_t capacity) {
    *value=0;
    while(format[*position]>='0'&&format[*position]<='9') {
        unsigned digit=(unsigned)(format[(*position)++]-'0');
        if(*value>(CM_HOST_MAX_BUFFER-digit)/10u)
            return fail(error,capacity,"formatted output width or precision exceeds the managed output limit");
        *value=*value*10u+digit;
    }
    return 1;
}
static int parse_output_format(const char *format,const cm_host_value *values,size_t count,
                               int syntax_only,output_format *parsed,char *error,size_t capacity) {
    size_t position=0,index;
    output_arguments arguments={0};
    memset(parsed,0,sizeof(*parsed));
    if(strlen(format)>CM_HOST_MAX_FORMAT_LENGTH)
        return fail(error,capacity,"formatted output format exceeds %u bytes",CM_HOST_MAX_FORMAT_LENGTH);
    while(format[position]) {
        output_conversion *conversion;const cm_host_value *value;
        unsigned width=0,precision=0,value_position=0,field_position=0,required_kinds=0;
        size_t at=0;int has_width=0,has_precision=0,precision_specified=0,length=0;
        int left=0,plus=0,space=0,alternate=0,zero=0;char code;
        if(format[position]!='%'){parsed->literal_bytes++;position++;continue;}
        if(format[position+1]=='%'){parsed->literal_bytes++;position+=2;continue;}
        if(parsed->count>=CM_HOST_MAX_FORMAT_ARGS)
            return fail(error,capacity,"formatted output exceeds the typed conversion limit");
        conversion=&parsed->conversions[parsed->count];conversion->start=position++;
        if(!output_position(format,&position,&value_position,error,capacity))return 0;
        while(format[position]&&strchr("-+ #0",format[position])) {
            switch(format[position++]) {
            case '-':left=1;break;case '+':plus=1;break;case ' ':space=1;break;
            case '#':alternate=1;break;case '0':zero=1;break;
            }
        }
        if(format[position]=='*') {
            has_width=1;position++;
            if(!output_position(format,&position,&field_position,error,capacity)||
               !output_argument(values,count,syntax_only,&arguments,field_position,OUTPUT_SIGNED,NULL,&value,error,capacity))return 0;
            if(value) {
                if(value->kind!=CM_HOST_INTEGER)
                    return fail(error,capacity,"dynamic format width requires a signed integer");
                if(value->integer<-(int64_t)CM_HOST_MAX_BUFFER||value->integer>(int64_t)CM_HOST_MAX_BUFFER)
                    return fail(error,capacity,"dynamic format width exceeds the managed output limit");
                if(value->integer<0){left=1;width=(unsigned)-value->integer;}
                else width=(unsigned)value->integer;
            }
        }else if(format[position]>='0'&&format[position]<='9') {
            has_width=1;
            if(!output_decimal(format,&position,&width,error,capacity))return 0;
        }
        if(format[position]=='.') {
            has_precision=precision_specified=1;position++;
            if(format[position]=='*') {
                position++;
                if(!output_position(format,&position,&field_position,error,capacity)||
                   !output_argument(values,count,syntax_only,&arguments,field_position,OUTPUT_SIGNED,NULL,&value,error,capacity))return 0;
                if(value) {
                    if(value->kind!=CM_HOST_INTEGER)
                        return fail(error,capacity,"dynamic format precision requires a signed integer");
                    if(value->integer>(int64_t)CM_HOST_MAX_BUFFER)
                        return fail(error,capacity,"dynamic format precision exceeds the managed output limit");
                    if(value->integer<0)has_precision=0;else precision=(unsigned)value->integer;
                }
            }else if(!output_decimal(format,&position,&precision,error,capacity))return 0;
        }
        if(format[position]=='h'||format[position]=='l') {
            length=format[position++];if(format[position]==length){length+=256;position++;}
        }else if(format[position]&&strchr("jztL",format[position]))length=format[position++];
        code=format[position];
        if(!code)return fail(error,capacity,"unterminated formatted output conversion");
        if(code=='s') {
            required_kinds=OUTPUT_STRING;
            if(length)return fail(error,capacity,"wide native string formats are unavailable; use a managed Char string");
            if(plus||space||alternate||zero)return fail(error,capacity,"formatted output flag is invalid for string conversion");
        }else if(code=='c') {
            required_kinds=OUTPUT_SIGNED|OUTPUT_UNSIGNED;
            if(length||precision_specified)return fail(error,capacity,"character format has an unsupported length or precision");
            if(plus||space||alternate||zero)return fail(error,capacity,"formatted output flag is invalid for character conversion");
        }else if(strchr("diuoxX",code)) {
            required_kinds=strchr("di",code)?OUTPUT_SIGNED:OUTPUT_UNSIGNED;
            if(length=='L')return fail(error,capacity,"integer format has an invalid length modifier");
            if((plus||space)&&!strchr("di",code))return fail(error,capacity,"signed format flag is invalid for unsigned conversion");
            if(alternate&&!strchr("oxX",code))return fail(error,capacity,"alternate format flag is invalid for decimal conversion");
        }else if(strchr("fFeEgGaA",code)) {
            required_kinds=OUTPUT_NUMBER|OUTPUT_EXTENDED;
            if(length&&length!='l'&&length!='L')return fail(error,capacity,"floating format has an invalid length modifier");
        }else return fail(error,capacity,"unsupported formatted output conversion");
        conversion->code=code;
        conversion->width=width;
        conversion->precision=has_precision?(int)precision:-1;
        conversion->flags=(left?CM_EXT80_FMT_LEFT:0)|(plus?CM_EXT80_FMT_PLUS:0)|
                          (space?CM_EXT80_FMT_SPACE:0)|(alternate?CM_EXT80_FMT_ALT:0)|(zero?CM_EXT80_FMT_ZERO:0);
        if(!output_argument(values,count,syntax_only,&arguments,value_position,required_kinds,&conversion->argument,&value,error,capacity))return 0;
        conversion->kind=value?value->kind:CM_HOST_VOID;
        if(value) {
            if(code=='s'&&value->kind!=CM_HOST_STRING)
                return fail(error,capacity,"formatted string conversion requires a managed Char string");
            if(strchr("di",code)&&value->kind!=CM_HOST_INTEGER)
                return fail(error,capacity,"formatted integer conversion requires a signed value");
            if(strchr("uoxX",code)&&value->kind!=CM_HOST_UNSIGNED)
                return fail(error,capacity,"formatted integer conversion requires an unsigned value");
            if(strchr("fFeEgGaA",code)&&value->kind!=CM_HOST_NUMBER&&value->kind!=CM_HOST_EXTENDED)
                return fail(error,capacity,"formatted floating conversion requires a floating value");
            if(code=='c'&&((value->kind!=CM_HOST_INTEGER&&value->kind!=CM_HOST_UNSIGNED)||
               (uint64_t)value->integer>255u))
                return fail(error,capacity,"formatted character requires an integer in the unsigned byte range");
        }
        conversion->normalized[at++]='%';
        if(left)conversion->normalized[at++]='-';
        if(plus)conversion->normalized[at++]='+';
        if(space)conversion->normalized[at++]=' ';
        if(alternate)conversion->normalized[at++]='#';
        if(zero)conversion->normalized[at++]='0';
        if(has_width&&width)at+=(size_t)snprintf(conversion->normalized+at,sizeof(conversion->normalized)-at,"%u",width);
        if(has_precision){conversion->normalized[at++]='.';at+=(size_t)snprintf(conversion->normalized+at,sizeof(conversion->normalized)-at,"%u",precision);}
        if(strchr("diuoxX",code))conversion->normalized[at++]='j';
        else if(strchr("fFeEgGaA",code)&&conversion->kind==CM_HOST_EXTENDED)conversion->normalized[at++]='L';
        conversion->normalized[at++]=code;conversion->normalized[at]=0;
        conversion->end=++position;parsed->count++;
    }
    for(index=0;index<arguments.next;index++)if(!arguments.used[index])
        return fail(error,capacity,"numbered formatted output must use every argument position without gaps");
    if(!syntax_only&&arguments.next!=count)return fail(error,capacity,"formatted output has more values than its format consumes");
    return 1;
}
static int render_output_conversion(char *destination,size_t capacity,
                                    const output_conversion *conversion,const cm_host_value *value) {
    const char *format=conversion->normalized;
    if(conversion->code=='c')return snprintf(destination,capacity,format,(int)value->integer);
    if(conversion->kind==CM_HOST_STRING)return snprintf(destination,capacity,format,string_arg(value));
    if(conversion->kind==CM_HOST_INTEGER)return snprintf(destination,capacity,format,(intmax_t)value->integer);
    if(conversion->kind==CM_HOST_UNSIGNED)return snprintf(destination,capacity,format,(uintmax_t)(uint64_t)value->integer);
    if(conversion->kind==CM_HOST_NUMBER)return snprintf(destination,capacity,format,value->number);
    if(conversion->kind==CM_HOST_EXTENDED) {
        if(cm_host_ldouble_uses_portable()) {
            unsigned char wire[16];cm_ext80 exact;size_t length;
            if(fegetround()!=FE_TONEAREST||!cm_host_value_get_extended_wire(value,wire)||!cm_ext80_decode(wire,&exact))return -1;
            length=strchr("aA",conversion->code)?
                cm_ext80_format_hex(exact,conversion->code,conversion->precision,conversion->width,conversion->flags,destination,capacity):
                cm_ext80_format_decimal(exact,conversion->code,conversion->precision,conversion->width,conversion->flags,destination,capacity);
            return length&&length<=INT_MAX?(int)length:-1;
        }
        return snprintf(destination,capacity,format,value->extended);
    }
    return -1;
}
static size_t copy_output_literal(char *destination,const char *format,size_t first,size_t end) {
    size_t written=0;
    while(first<end) {
        destination[written++]=format[first];
        first+=format[first]=='%'?2u:1u;
    }
    return written;
}
static int formatted_values_call(cm_host_context *context,cm_host_value *arguments,size_t count,
                                 int destination,cm_host_value *result,char *error,size_t capacity) {
    size_t prefix=destination?2u:1u,index,total,written=0,first=0;
    const char *format=string_arg(&arguments[prefix-1]);
    cm_host_value *values=arguments+prefix;
    output_format parsed;int sizes[CM_HOST_MAX_FORMAT_ARGS];char *output=NULL;int ok=0;
#if !defined(_WIN32)
    locale_t previous;
#endif
    if(!parse_output_format(format,values,count-prefix,0,&parsed,error,capacity))return 0;
    total=parsed.literal_bytes;
#if !defined(_WIN32)
    previous=uselocale(context->numeric_locale);
#endif
    for(index=0;index<parsed.count;index++) {
        output_conversion *conversion=&parsed.conversions[index];
        sizes[index]=render_output_conversion(NULL,0,conversion,&values[conversion->argument]);
        if(sizes[index]<0){fail(error,capacity,"typed formatted output failed");goto done;}
        if((size_t)sizes[index]>=CM_HOST_MAX_BUFFER-total){fail(error,capacity,"formatted output exceeds the managed output limit");goto done;}
        total+=(size_t)sizes[index];
    }
    if(destination&&total>=arguments[0].capacity){fail(error,capacity,"formatted output exceeds managed destination buffer");goto done;}
    output=(char *)malloc(total+1u);
    if(!output){fail(error,capacity,"out of memory staging formatted output");goto done;}
    for(index=0;index<parsed.count;index++) {
        output_conversion *conversion=&parsed.conversions[index];int length;
        written+=copy_output_literal(output+written,format,first,conversion->start);
        length=render_output_conversion(output+written,(size_t)sizes[index]+1u,conversion,&values[conversion->argument]);
        if(length!=sizes[index]){fail(error,capacity,"typed formatted output produced inconsistent output");goto done;}
        written+=(size_t)length;first=conversion->end;
    }
    written+=copy_output_literal(output+written,format,first,strlen(format));
    if(written!=total){fail(error,capacity,"formatted output staging length mismatch");goto done;}
    output[total]=0;ok=1;
done:
#if !defined(_WIN32)
    uselocale(previous);
#endif
    if(ok) {
        if(destination){memcpy(arguments[0].data,output,total+1u);arguments[0].size=total+1u;result->integer=(int64_t)total;}
        else {
            result->integer=finish_console_output(context,fwrite(output,1,total,context->output)==total?(int64_t)total:-1);
        }
    }
    free(output);return ok;
}
static int io_call(cm_host_context *context,const char *name,cm_host_value *a,size_t count,cm_host_value *r,char *error,size_t capacity) {
    const char *suffix=name+strlen("cmotive_sys_io_");int rc,wrote_output=0;
    if(!strncmp(name,"cmotive_sys_stdio_",18))suffix=!strcmp(name,"cmotive_sys_stdio_print_new")?"print":"println";
    if(!strcmp(suffix,"validate_values_format")){output_format parsed;return parse_output_format(string_arg(&a[0]),NULL,0,1,&parsed,error,capacity);}
    if(!strcmp(suffix,"format_values")||!strcmp(suffix,"sprintf_values"))return formatted_values_call(context,a,count,!strcmp(suffix,"sprintf_values"),r,error,capacity);
    if(!strncmp(suffix,"format_",7)||!strcmp(suffix,"validate_output_format"))return stream_format_call(context,suffix,a,r,error,capacity);
    if(!strcmp(suffix,"read_bytes")||!strcmp(suffix,"write_bytes")) {
        size_t requested=0,transferred;
        if(!requested_bytes(&a[0],a[1].integer,&requested,error,capacity))return 0;
        errno=0;
        if(!strcmp(suffix,"read_bytes")) {
            transferred=requested?fread(a[0].data,1,requested,context->input):0;
            a[0].size=transferred;r->integer=(int64_t)transferred;
            if(ferror(context->input)){context->last_error=errno?errno:EIO;if(!transferred)r->integer=-1;}
        } else {
            transferred=requested?fwrite(a[0].data,1,requested,context->output):0;
            r->integer=finish_console_output(context,transferred==requested?(int64_t)transferred:-1);
        }
        return 1;
    }
    if(!strcmp(suffix,"print")||!strcmp(suffix,"println")) {
        size_t n=a[0].size,written=fwrite(string_arg(&a[0]),1,n,context->output);
        wrote_output=1;
        if(written!=n)r->integer=-1;else if(!strcmp(suffix,"println")&&fputc('\n',context->output)==EOF)r->integer=-1;else r->integer=(int64_t)written+(!strcmp(suffix,"println"));
    } else if(!strcmp(suffix,"print_int")){r->integer=fprintf(context->output,"%" PRId64,a[0].integer);wrote_output=1;}
    else if(!strcmp(suffix,"print_uint")){r->integer=fprintf(context->output,"%" PRIu64,(uint64_t)a[0].integer);wrote_output=1;}
    else if(!strcmp(suffix,"print_double")){r->integer=fprintf(context->output,"%.17g",a[0].number);wrote_output=1;}
    else if(!strcmp(suffix,"flush"))r->integer=fflush(context->output);
    else if(!strcmp(suffix,"printf")||!strcmp(suffix,"sprintf")) {
        char *out=NULL;size_t n=0;int formatted=!strcmp(suffix,"sprintf");
        if(!literal_format(string_arg(&a[formatted]),&out,&n,error,capacity))return 0;
        if(formatted){if(n>=a[0].capacity){free(out);return fail(error,capacity,"Sprintf result exceeds managed destination buffer");}memcpy(a[0].data,out,n+1);a[0].size=n+1;r->integer=(int64_t)n;}
        else {r->integer=fwrite(out,1,n,context->output)==n?(int64_t)n:-1;wrote_output=1;}
        free(out);
    } else if(!strcmp(suffix,"scanf")) {
        const char *format=string_arg(&a[0]);size_t i;
        for(i=0;format[i];i++) {
            int c;if(isspace((unsigned char)format[i])){do{c=fgetc(context->input);}while(c!=EOF&&isspace((unsigned char)c));if(c!=EOF)ungetc(c,context->input);continue;}
            if(format[i]=='%'){if(format[i+1]!='%')return fail(error,capacity,"Scanf conversion requires typed destination arguments; use IStream.ReadInt or ReadString");i++;}
            c=fgetc(context->input);if(c!=(unsigned char)format[i]){if(c!=EOF)ungetc(c,context->input);r->integer=c==EOF?EOF:0;return 1;}
        }r->integer=0;
    } else if(!strcmp(suffix,"set_input_format")||!strcmp(suffix,"set_output_format")) {
        const char *fmt=string_arg(&a[0]);char *dst=!strcmp(suffix,"set_input_format")?context->input_format:context->output_format;
        if(strcmp(fmt,"%s")&&strcmp(fmt,"%d")&&strcmp(fmt,"%i")&&strcmp(fmt,"%ld")&&strcmp(fmt,"%lld")&&strcmp(fmt,"%jd")&&strcmp(fmt,"%f")&&strcmp(fmt,"%lf")&&strcmp(fmt,"%g")&&strcmp(fmt,"%lg")&&*fmt) return fail(error,capacity,"unsupported stream format: expected a string or scalar numeric conversion");
        memcpy(dst,fmt,strlen(fmt)+1);
    } else if(!strcmp(suffix,"scan_int")) {
        char token[128],*end;int64_t value;
        if(*context->input_format&&!strcmp(context->input_format,"%s")) return fail(error,capacity,"ReadInt conflicts with the configured string format");
        rc=read_token(context,token,sizeof(token));if(rc!=1){r->integer=rc==EOF?EOF:0;return 1;}
        errno=0;value=strtoimax(token,&end,!strcmp(context->input_format,"%i")?0:10);
        if(errno==ERANGE||*end){context->last_error=errno?errno:EINVAL;r->integer=0;}else{a[0].integer=value;r->integer=1;}
    } else if(!strcmp(suffix,"scan_double")) {
        char token[128],*end;double value;
        if(*context->input_format&&strcmp(context->input_format,"%f")&&strcmp(context->input_format,"%lf")&&strcmp(context->input_format,"%g")&&strcmp(context->input_format,"%lg"))return fail(error,capacity,"ReadDouble conflicts with the configured stream format");
        rc=read_token(context,token,sizeof(token));if(rc!=1){r->integer=rc==EOF?EOF:0;return 1;}
        errno=0;value=strtod(token,&end);
        if(errno==ERANGE||*end){context->last_error=errno?errno:EINVAL;r->integer=0;}else{a[0].number=value;r->integer=1;}
    } else if(!strcmp(suffix,"scan_string")) {
        if(*context->input_format&&strcmp(context->input_format,"%s"))return fail(error,capacity,"ReadString conflicts with the configured integer format");
        if(a[0].capacity==0)return fail(error,capacity,"ReadString requires a nonempty managed destination buffer");
        rc=read_token(context,(char *)a[0].data,a[0].capacity);r->integer=rc==EOF?EOF:rc==1?1:0;a[0].size=strlen((char *)a[0].data)+1;
    }else return fail(error,capacity,"unknown I/O service");
    if(wrote_output)r->integer=finish_console_output(context,r->integer);
    else if(r->integer<0&&r->kind==CM_HOST_INTEGER)context->last_error=errno?errno:EIO;
    return 1;
}
static int logging_call(cm_host_context *context,const char *name,cm_host_value *a,
                        cm_host_value *r,char *error,size_t capacity) {
    static const char *levels[]={"trace","debug","info","warn","error","fatal"};
    int i,rc=0;
    if(!strcmp(name,"set_level")) {
        if(a[0].integer<0||a[0].integer>5)return fail(error,capacity,"logging level must be between 0 and 5");
        r->integer=context->log_level;context->log_level=(int)a[0].integer;return 1;
    }
    if(!strcmp(name,"set_file")) {
        FILE *fresh;
        if(a[1].integer!=0&&a[1].integer!=1)return fail(error,capacity,"logging append flag must be 0 or 1");
        errno=0;fresh=fopen(string_arg(&a[0]),a[1].integer?"ab":"wb");
        if(!fresh){context->last_error=errno?errno:EIO;r->integer=-1;return 1;}
        /* Opening a replacement must succeed before the previous destination
         * is closed. No interpreter or request owns another context's sink. */
        if(context->log_file){errno=0;rc=fclose(context->log_file);}
        context->log_file=fresh;context->log_output=fresh;
    } else if(!strcmp(name,"set_console")) {
        if(a[0].integer!=1&&a[0].integer!=2)return fail(error,capacity,"logging console must be 1 (stdout) or 2 (stderr)");
        errno=0;if(context->log_file)rc=fclose(context->log_file);
        context->log_file=NULL;context->log_output=a[0].integer==1?context->output:context->diagnostics;
    } else if(!strcmp(name,"flush")) {
        errno=0;rc=fflush(context->log_output);
    } else {
        for(i=0;i<6;i++)if(!strcmp(name,levels[i])) {
            if(i<context->log_level){r->integer=0;return 1;}
            errno=0;rc=fprintf(context->log_output,"[%s] %s\n",levels[i],string_arg(&a[0]));
            if(rc>=0&&fflush(context->log_output)!=0)rc=-1;
            r->integer=rc;
            if(rc<0)context->last_error=errno?errno:EIO;
            return 1;
        }
        return fail(error,capacity,"unknown logging service");
    }
    r->integer=rc<0?-1:0;if(rc<0)context->last_error=errno?errno:EIO;
    return 1;
}
static int file_call(cm_host_context *context,const char *suffix,cm_host_value *a,cm_host_value *r,char *error,size_t capacity) {
    resource *h;size_t n=0;
    if(!strcmp(suffix,"open")) {
        const char *mode=string_arg(&a[1]);FILE *f;
        if(!*mode||!strchr("rwa",mode[0])||strlen(mode)>3||strspn(mode+1,"b+")!=strlen(mode+1)||strchr(mode+1,mode[0]))return fail(error,capacity,"invalid file mode");
        f=fopen(string_arg(&a[0]),mode);if(!f){context->last_error=errno;r->integer=0;return 1;}
        h=allocate_handle(context,R_FILE,error,capacity);if(!h){fclose(f);return 0;}h->object.file=f;r->integer=h->id;return 1;
    }
    if(!strcmp(suffix,"remove")){r->integer=remove(string_arg(&a[0]));if(r->integer)context->last_error=errno;
        return 1;}
    if(!strcmp(suffix,"rename")){r->integer=rename(string_arg(&a[0]),string_arg(&a[1]));if(r->integer)context->last_error=errno;
        return 1;}
    if(!strcmp(suffix,"close")&&a[0].integer==0){r->integer=0;return 1;}
    h=get_handle(context,a[0].integer,R_FILE,error,capacity);if(!h)return 0;
    if(!strcmp(suffix,"close")){r->integer=fclose(h->object.file);close_handle(h);}
    else if(!strcmp(suffix,"read")||!strcmp(suffix,"write")) {
        if(!requested_bytes(&a[1],a[2].integer,&n,error,capacity))return 0;
        if(!strcmp(suffix,"read")){r->integer=(int64_t)fread(a[1].data,1,n,h->object.file);a[1].size=(size_t)r->integer;}
        else r->integer=(int64_t)fwrite(a[1].data,1,n,h->object.file);
        if((size_t)r->integer<n&&ferror(h->object.file)){context->last_error=errno?errno:EIO;if(!r->integer)r->integer=-1;}
    }else if(!strcmp(suffix,"seek")) {
        int origin=(int)a[2].integer;
        if(origin!=SEEK_SET&&origin!=SEEK_CUR&&origin!=SEEK_END)return fail(error,capacity,"invalid file seek origin");
#if defined(_WIN32)
        r->integer=_fseeki64(h->object.file,a[1].integer,origin);
#else
        if((int64_t)(off_t)a[1].integer!=a[1].integer)return fail(error,capacity,"file offset exceeds this platform's range");
        r->integer=fseeko(h->object.file,(off_t)a[1].integer,origin);
#endif
    }else if(!strcmp(suffix,"tell")) {
#if defined(_WIN32)
        r->integer=_ftelli64(h->object.file);
#else
        r->integer=(int64_t)ftello(h->object.file);
#endif
    }else if(!strcmp(suffix,"flush"))r->integer=fflush(h->object.file);
    else if(!strcmp(suffix,"eof"))r->integer=feof(h->object.file)!=0;
    else return fail(error,capacity,"unknown file service");
    if(r->integer<0)context->last_error=errno?errno:EIO;
    return 1;
}
static int filesystem_call(cm_host_context *context,const char *suffix,cm_host_value *a,cm_host_value *r,char *error,size_t capacity) {
    struct stat st;int rc;
    if(!strcmp(suffix,"current_path")) {
        size_t n=256;char *buffer=NULL;
        while(n<=CM_HOST_MAX_BUFFER) {
            char *next=(char *)realloc(buffer,n);if(!next){free(buffer);return fail(error,capacity,"out of memory reading current directory");}buffer=next;
#if defined(_WIN32)
            if(_getcwd(buffer,(int)n))break;
#else
            if(getcwd(buffer,n))break;
#endif
            if(errno!=ERANGE){context->last_error=errno;free(buffer);return 1;}n*=2;
        }
        if(n>CM_HOST_MAX_BUFFER){free(buffer);return fail(error,capacity,"current directory exceeds managed string limit");}
        rc=string_result(r,buffer,strlen(buffer),error,capacity);free(buffer);return rc;
    }
    if(!strcmp(suffix,"remove")||!strcmp(suffix,"rename"))return file_call(context,suffix,a,r,error,capacity);
    if(!strcmp(suffix,"mkdir")) {
#if defined(_WIN32)
        r->integer=_mkdir(string_arg(&a[0]));
#else
        r->integer=mkdir(string_arg(&a[0]),0777);
#endif
        if(r->integer)context->last_error=errno;
        return 1;
    }
    rc=stat(string_arg(&a[0]),&st);if(rc)context->last_error=errno;
    if(!strcmp(suffix,"exists"))r->integer=rc==0;
    else if(!strcmp(suffix,"is_file"))r->integer=rc==0&&S_ISREG(st.st_mode);
    else if(!strcmp(suffix,"is_directory"))r->integer=rc==0&&S_ISDIR(st.st_mode);
    else if(!strcmp(suffix,"size"))r->integer=rc==0?(int64_t)st.st_size:-1;
    else return fail(error,capacity,"unknown filesystem service");
    return 1;
}
static int thread_call(cm_host_context *context,const char *suffix,cm_host_value *a,cm_host_value *r,char *error,size_t capacity) {
    if(!strcmp(suffix,"current")) {
        if(!context->current_thread){resource *h=allocate_handle(context,R_THREAD,error,capacity);if(!h)return 0;context->current_thread=h->id;}
        r->integer=context->current_thread;return 1;
    }
    if(!strcmp(suffix,"yield")) {
#if defined(_WIN32)
        SwitchToThread();r->integer=0;
#else
        r->integer=sched_yield();if(r->integer)context->last_error=errno;
#endif
        return 1;
    }
    {
        uint64_t ns,scale=!strcmp(suffix,"sleep_ms")?1000000u:!strcmp(suffix,"sleep_us")?1000u:1u;
        if(a[0].integer<0||(uint64_t)a[0].integer>INT64_MAX/scale)return fail(error,capacity,"sleep duration is outside the supported range");
        ns=(uint64_t)a[0].integer*scale;
#if defined(_WIN32)
        if(ns/1000000u>UINT32_MAX)return fail(error,capacity,"sleep duration exceeds Windows timer range");
        Sleep((DWORD)((ns+999999u)/1000000u));
#else
        struct timespec request,remaining;request.tv_sec=(time_t)(ns/1000000000u);request.tv_nsec=(long)(ns%1000000000u);
        if((uint64_t)request.tv_sec!=ns/1000000000u)return fail(error,capacity,"sleep duration exceeds platform time range");
        while(nanosleep(&request,&remaining)<0){if(errno!=EINTR){context->last_error=errno;return fail(error,capacity,"operating system rejected sleep request");}request=remaining;}
#endif
    }return 1;
}
static int add_row(parse_table *table) {
    parse_row *rows;
    if(table->count>=65536u)return 0;
    rows=(parse_row *)realloc(table->rows,(table->count+1)*sizeof(*rows));if(!rows)return 0;
    table->rows=rows;memset(&rows[table->count++],0,sizeof(*rows));return 1;
}
static int add_cell(parse_table *table,const char *text,size_t n) {
    parse_row *row=&table->rows[table->count-1];char **cells;char *copy;
    if(table->total>=CM_HOST_MAX_BUFFER||row->count>=65536u)return 0;
    cells=(char **)realloc(row->cells,(row->count+1)*sizeof(*cells));if(!cells)return 0;row->cells=cells;
    copy=(char *)malloc(n+1);if(!copy)return 0;memcpy(copy,text,n);copy[n]=0;row->cells[row->count++]=copy;table->total++;return 1;
}
static int string_call(cm_host_context *context,const char *suffix,cm_host_value *a,cm_host_value *r,char *error,size_t capacity) {
    const char *s;
    if(!strcmp(suffix,"free"))return fail(error,capacity,"managed allocation release must be performed by the VM bridge");
    if(!strncmp(suffix,"str_parse",9)) {
        resource *h;
        if(!strcmp(suffix,"str_parse")) {
            parse_table *table=(parse_table *)calloc(1,sizeof(*table));char *buffer;size_t n=0,i;const char *records=string_arg(&a[1]),*fields=string_arg(&a[2]);unsigned char escape=(unsigned char)a[3].integer;
            if(!table)return fail(error,capacity,"out of memory creating string parser");
            buffer=(char *)malloc(a[0].size+1);if(!buffer||!add_row(table)){free(buffer);parse_free(table);return fail(error,capacity,"out of memory creating string parser");}
            s=string_arg(&a[0]);
            for(i=0;;i++) {
                unsigned char c=(unsigned char)s[i];int record=c&&strchr(records,c)!=NULL;int field=c&&strchr(fields,c)!=NULL;
                if(c&&escape&&c==escape&&s[i+1])c=(unsigned char)s[++i];
                else if(!c||record||field){if(!add_cell(table,buffer,n)){free(buffer);parse_free(table);return fail(error,capacity,"string parser allocation or cell limit exceeded");}n=0;if(record&&!add_row(table)){free(buffer);parse_free(table);return fail(error,capacity,"string parser row limit exceeded");}if(!c)break;continue;}
                buffer[n++]=(char)c;
            }
            free(buffer);h=allocate_handle(context,R_PARSE,error,capacity);if(!h){parse_free(table);return 0;}h->object.table=table;r->integer=h->id;return 1;
        }
        if(a[0].integer==0){if(r->kind==CM_HOST_STRING)r->data=NULL;else r->integer=0;return 1;}
        h=get_handle(context,a[0].integer,R_PARSE,error,capacity);if(!h)return 0;
        if(!strcmp(suffix,"str_parse_free")){parse_free(h->object.table);close_handle(h);return 1;}
        if(!strcmp(suffix,"str_parse_rows")){r->integer=(int64_t)h->object.table->count;return 1;}
        if(a[1].integer<0||(uint64_t)a[1].integer>=h->object.table->count){r->integer=0;return 1;}
        {parse_row *row=&h->object.table->rows[a[1].integer];
         if(!strcmp(suffix,"str_parse_cols")){r->integer=(int64_t)row->count;return 1;}
         if(a[2].integer<0||(uint64_t)a[2].integer>=row->count)return 1;
         int ok;s=row->cells[a[2].integer];ok=string_result(r,s,strlen(s),error,capacity);r->managed_owned=0;return ok;}
    }
    if(!strcmp(suffix,"strerror")){int ok;s=strerror((int)a[0].integer);ok=string_result(r,s,strlen(s),error,capacity);r->managed_owned=0;return ok;}
    s=string_arg(&a[0]);
    if(!strcmp(suffix,"atoi")||!strcmp(suffix,"atoll")||!strcmp(suffix,"strtoll")) {
        int base=!strcmp(suffix,"strtoll")?(int)a[1].integer:10;char *end;intmax_t value;
        if(!strcmp(suffix,"strtoll")&&(a[1].integer<0||a[1].integer>36||(base!=0&&base<2)))return fail(error,capacity,"integer conversion base must be zero or 2 through 36");
        errno=0;value=strtoimax(s,&end,base);r->integer=(int64_t)value;
        if(end==s){context->last_error=EINVAL;r->integer=0;}else if(errno)context->last_error=errno;
        if(!strcmp(suffix,"atoi")&&(value<INT32_MIN||value>INT32_MAX)){context->last_error=ERANGE;r->integer=value<0?INT32_MIN:INT32_MAX;}
        return 1;
    }
    if(!strcmp(suffix,"strtod")){char *end;errno=0;r->number=strtod(s,&end);if(end==s)context->last_error=EINVAL;else if(errno)context->last_error=errno;return 1;}
    if(!strcmp(suffix,"trim")){const char *end=s+strlen(s);while(*s&&isspace((unsigned char)*s))s++;while(end>s&&isspace((unsigned char)end[-1]))end--;return string_result(r,s,(size_t)(end-s),error,capacity);}
    if(!strcmp(suffix,"strdup")||!strcmp(suffix,"to_upper")||!strcmp(suffix,"to_lower")) {
        size_t i;if(!string_result(r,s,strlen(s),error,capacity))return 0;
        if(!strcmp(suffix,"to_upper"))for(i=0;i<r->size;i++)if(r->data[i]>='a'&&r->data[i]<='z')r->data[i]-=32;
        if(!strcmp(suffix,"to_lower"))for(i=0;i<r->size;i++)if(r->data[i]>='A'&&r->data[i]<='Z')r->data[i]+=32;
        return 1;
    }
    return fail(error,capacity,"unknown string host service");
}
static int math_call(cm_host_context *context,const char *suffix,cm_host_value *a,size_t count,cm_host_value *r,char *error,size_t capacity) {
    double x=count>0?a[0].number:0,y=count>1?a[1].number:0;errno=0;
#define MU(n) if(!strcmp(suffix,#n)){r->number=n(x);goto done;}
#define MB(n) if(!strcmp(suffix,#n)){r->number=n(x,y);goto done;}
    MATH_UNARY(MU) MATH_BINARY(MB)
#undef MU
#undef MB
    if(!strcmp(suffix,"pi"))r->number=0x1.921fb54442d18p+1;
    else if(!strcmp(suffix,"e"))r->number=0x1.5bf0a8b145769p+1;
    else if(!strcmp(suffix,"fma"))r->number=fma(x,y,a[2].number);
    else if(!strcmp(suffix,"isfinite"))r->integer=isfinite(x)!=0;
    else if(!strcmp(suffix,"isnan"))r->integer=isnan(x)!=0;
    else if(!strcmp(suffix,"isinf"))r->integer=isinf(x)!=0;
    else if(!strcmp(suffix,"isnormal"))r->integer=isnormal(x)!=0;
    else if(!strcmp(suffix,"signbit"))r->integer=signbit(x)!=0;
    else if(!strcmp(suffix,"fpclassify")){int k=fpclassify(x);r->integer=k==FP_NAN?0:k==FP_INFINITE?1:k==FP_ZERO?2:k==FP_SUBNORMAL?3:4;}
    else if(!strcmp(suffix,"abs_i64")){if(a[0].integer==INT64_MIN)return fail(error,capacity,"Int minimum has no representable absolute value");r->integer=a[0].integer<0?-a[0].integer:a[0].integer;}
    else if(!strcmp(suffix,"min_u64"))r->integer=(uint64_t)a[0].integer<(uint64_t)a[1].integer?a[0].integer:a[1].integer;
    else if(!strcmp(suffix,"max_u64"))r->integer=(uint64_t)a[0].integer>(uint64_t)a[1].integer?a[0].integer:a[1].integer;
    else if(!strcmp(suffix,"ldexp")||!strcmp(suffix,"scalbn")){if(a[1].integer<INT_MIN||a[1].integer>INT_MAX)return fail(error,capacity,"math exponent exceeds Int32 range");r->number=!strcmp(suffix,"ldexp")?ldexp(x,(int)a[1].integer):scalbn(x,(int)a[1].integer);}
    else if(!strcmp(suffix,"ilogb"))r->integer=ilogb(x);
    else if(!strcmp(suffix,"modf"))r->number=modf(x,&a[1].number);
    else if(!strcmp(suffix,"frexp_value")){int exponent;r->number=frexp(x,&exponent);a[1].integer=exponent;}
    else if(!strcmp(suffix,"sinf"))r->number=(double)sinf((float)x);
    else if(!strcmp(suffix,"cosf"))r->number=(double)cosf((float)x);
    else if(!strcmp(suffix,"tanf"))r->number=(double)tanf((float)x);
    else if(!strcmp(suffix,"sqrtf"))r->number=(double)sqrtf((float)x);
    else if(!strcmp(suffix,"powf"))r->number=(double)powf((float)x,(float)y);
    else return fail(error,capacity,"unsupported math precision or service");
 done:if(errno)context->last_error=errno;return 1;
}
/* The portable core is deliberately opt-in until the complete math,
 * formatting and floating-environment service contracts are qualified.
 * No native long double arithmetic is performed in this dispatcher. */
static int portable_ext_value(const cm_host_value *v,cm_ext80 *out) {
    unsigned char wire[16];
    return cm_host_value_get_extended_wire(v,wire)&&cm_ext80_decode(wire,out);
}
static int portable_ext_result(cm_host_value *r,cm_ext80 value,char *error,size_t capacity) {
    unsigned char wire[16];
    if(!cm_ext80_encode(value,wire)||!cm_host_value_set_extended_wire(r,wire))
        return fail(error,capacity,"invalid portable Ldouble result");
    return 1;
}
static int portable_binary64_abi(void) {
    double one=1.0,negative_zero=-0.0;uint64_t u=0,v=0;
    if(sizeof(double)!=sizeof(u)||FLT_RADIX!=2||DBL_MANT_DIG!=53||DBL_MAX_EXP!=1024||DBL_MIN_EXP!=-1021)return 0;
    memcpy(&u,&one,sizeof(u));memcpy(&v,&negative_zero,sizeof(v));
    return u==UINT64_C(0x3ff0000000000000)&&v==UINT64_C(0x8000000000000000);
}
static int portable_binary32_abi(void) {
    float one=1.0f,negative_zero=-0.0f;uint32_t u=0,v=0;
    if(sizeof(float)!=sizeof(u)||FLT_RADIX!=2||FLT_MANT_DIG!=24||FLT_MAX_EXP!=128||FLT_MIN_EXP!=-125)return 0;
    memcpy(&u,&one,sizeof(u));memcpy(&v,&negative_zero,sizeof(v));
    return u==UINT32_C(0x3f800000)&&v==UINT32_C(0x80000000);
}
static int portable_ldouble_call(cm_host_context *context,const char *suffix,cm_host_value *a,size_t count,cm_host_value *r,char *error,size_t capacity) {
    cm_ext80 x={0,0},y={0,0},z={0,0};enum cm_ext80_class klass;
    int order,ok=0;uint64_t bits;uint32_t narrow;
    /* The component is fixed nearest-even. Reject other rounding modes
     * instead of silently changing the process environment or approximating. */
    if(fegetround()!=FE_TONEAREST)
        return fail(error,capacity,"experimental portable Ldouble requires round-to-nearest-even");
    if((count&&a[0].kind==CM_HOST_EXTENDED&&!portable_ext_value(&a[0],&x))||
       (count>1&&a[1].kind==CM_HOST_EXTENDED&&!portable_ext_value(&a[1],&y)))
        return fail(error,capacity,"invalid or unavailable canonical Ldouble argument");
    if(!cm_ext80_classify(x,&klass))return fail(error,capacity,"invalid canonical Ldouble class");
    if(!strcmp(suffix,"parse")) {
        enum cm_ext80_parse_result rc=cm_ext80_parse(string_arg(&a[0]),&z);
        if(rc==CM_EXT80_PARSE_RANGE){context->last_error=ERANGE;return fail(error,capacity,"Ldouble literal is outside the representable range");}
        if(rc==CM_EXT80_PARSE_LIMIT)return fail(error,capacity,"Ldouble literal exceeds portable parser limits");
        if(rc!=CM_EXT80_PARSE_OK)return fail(error,capacity,"invalid Ldouble literal or trailing input");
        ok=1;
    }
    else if(!strcmp(suffix,"print")) {
        char text[64];size_t length;
        if(a[1].integer!=0&&a[1].integer!=1)
            return fail(error,capacity,"Ldouble print newline flag must be zero or one");
        length=cm_ext80_format_general(x,text,sizeof(text));
        if(!length)return fail(error,capacity,"portable Ldouble formatting failed");
        if(a[1].integer)text[length++]='\n';
        r->integer=finish_console_output(context,fwrite(text,1,length,context->output)==length?(int64_t)length:-1);
        return 1;
    }
    else if(!strcmp(suffix,"compare")){if(!cm_ext80_compare(x,y,&order))return fail(error,capacity,"invalid Ldouble comparison");r->integer=order;return 1;}
    else if(!strcmp(suffix,"to_bool")){r->integer=klass!=CM_EXT80_ZERO;return 1;}
    else if(!strcmp(suffix,"to_i64")) {
        if(!cm_ext80_to_i64(x,&r->integer))return fail(error,capacity,"Ldouble conversion is outside Int64 range");
        return 1;
    }
    else if(!strcmp(suffix,"to_u64")) {
        if(!cm_ext80_to_u64(x,&bits))return fail(error,capacity,"Ldouble conversion is outside Uint64 range");
        memcpy(&r->integer,&bits,sizeof(bits));return 1;
    }
    else if(!strcmp(suffix,"from_i64")){z=cm_ext80_from_i64(a[0].integer);ok=1;}
    else if(!strcmp(suffix,"from_u64")){z=cm_ext80_from_u64((uint64_t)a[0].integer);ok=1;}
    else if(!strcmp(suffix,"from_double")) {
        if(!portable_binary64_abi())return fail(error,capacity,"portable Ldouble conversion requires IEEE binary64");
        memcpy(&bits,&a[0].number,sizeof(bits));z=cm_ext80_from_binary64(bits);ok=1;
    }
    else if(!strcmp(suffix,"to_double")) {
        if(!portable_binary64_abi()||!cm_ext80_to_binary64(x,&bits))return fail(error,capacity,"portable Ldouble conversion requires IEEE binary64");
        memcpy(&r->number,&bits,sizeof(bits));return 1;
    }
    else if(!strcmp(suffix,"to_float")) {
        float f;
        if(!portable_binary32_abi()||!portable_binary64_abi()||!cm_ext80_to_binary32(x,&narrow))return fail(error,capacity,"portable Ldouble conversion requires IEEE binary32 and binary64");
        memcpy(&f,&narrow,sizeof(narrow));r->number=(double)f;return 1;
    }
    else if(!strcmp(suffix,"isnan")){r->integer=klass==CM_EXT80_NAN;return 1;}
    else if(!strcmp(suffix,"isinf")){r->integer=klass==CM_EXT80_INFINITY;return 1;}
    else if(!strcmp(suffix,"isfinite")){r->integer=klass>=CM_EXT80_ZERO;return 1;}
    else if(!strcmp(suffix,"signbit")){r->integer=(x.sign_exponent>>15)!=0;return 1;}
    else if(!strcmp(suffix,"fpclassify")){r->integer=klass;return 1;}
    else if(!strcmp(suffix,"neg"))ok=cm_ext80_negate(x,&z);
    else if(!strcmp(suffix,"pi")){z=(cm_ext80){UINT64_C(0xc90fdaa22168c235),0x4000};ok=1;}
    else if(!strcmp(suffix,"e")){z=(cm_ext80){UINT64_C(0xadf85458a2bb4a9b),0x4000};ok=1;}
    else if(!strcmp(suffix,"epsilon")){z=(cm_ext80){UINT64_C(0x8000000000000000),0x3fc0};ok=1;}
    else if(!strcmp(suffix,"min")){z=(cm_ext80){UINT64_C(0x8000000000000000),1};ok=1;}
    else if(!strcmp(suffix,"max")){z=(cm_ext80){UINT64_MAX,0x7ffe};ok=1;}
    else {
        static const struct {const char *name;enum cm_ext80_operation op;} operations[]={
            {"add",CM_EXT80_ADD},{"sub",CM_EXT80_SUB},{"mul",CM_EXT80_MUL},{"div",CM_EXT80_DIV},
            {"ldexp",CM_EXT80_SCALE},{"fma",CM_EXT80_FMA},{"sqrt",CM_EXT80_SQRT},{"fmod",CM_EXT80_FMOD},
            {"remainder",CM_EXT80_REMAINDER},{"cbrt",CM_EXT80_CBRT},{"hypot",CM_EXT80_HYPOT},{"exp2",CM_EXT80_EXP2},{"exp",CM_EXT80_EXP},{"expm1",CM_EXT80_EXPM1},{"tanh",CM_EXT80_TANH},{"sinh",CM_EXT80_SINH},{"cosh",CM_EXT80_COSH},{"atanh",CM_EXT80_ATANH},{"atan",CM_EXT80_ATAN},{"atan2",CM_EXT80_ATAN2},{"asin",CM_EXT80_ASIN},{"acos",CM_EXT80_ACOS},{"sin",CM_EXT80_SIN},{"cos",CM_EXT80_COS},{"tan",CM_EXT80_TAN},{"pow",CM_EXT80_POW},{"erf",CM_EXT80_ERF},{"erfc",CM_EXT80_ERFC},
            {"log2",CM_EXT80_LOG2},{"log",CM_EXT80_LOG},{"log10",CM_EXT80_LOG10},{"log1p",CM_EXT80_LOG1P},{"ceil",CM_EXT80_CEILING},{"floor",CM_EXT80_FLOORING},
            {"trunc",CM_EXT80_TRUNC},{"round",CM_EXT80_ROUND},{"nearbyint",CM_EXT80_NEARBYINT},{"rint",CM_EXT80_RINT},
            {"fabs",CM_EXT80_ABS},{"copysign",CM_EXT80_COPYSIGN},{"nextafter",CM_EXT80_NEXTAFTER},
            {"fmin",CM_EXT80_FMIN},{"fmax",CM_EXT80_FMAX},{"fdim",CM_EXT80_FDIM},{"logb",CM_EXT80_LOGB}
        };
        cm_ext80 third={0,0};cm_ext80_status status;int32_t exponent=0;
        size_t idx;int flags=0;
        for(idx=0;idx<sizeof(operations)/sizeof(operations[0]);idx++)
            if(!strcmp(suffix,operations[idx].name))break;
        if(idx==sizeof(operations)/sizeof(operations[0]))
            return fail(error,capacity,"experimental portable Ldouble operation '%s' is not yet qualified",suffix);
        if(operations[idx].op==CM_EXT80_FMA&&!portable_ext_value(&a[2],&third))
            return fail(error,capacity,"invalid or unavailable canonical Ldouble argument");
        if(operations[idx].op==CM_EXT80_SCALE){
            if(a[1].integer<INT32_MIN||a[1].integer>INT32_MAX)return fail(error,capacity,"Ldouble exponent exceeds Int32 range");
            exponent=(int32_t)a[1].integer;
        }
        if(!cm_ext80_execute(operations[idx].op,x,y,third,exponent,&z,&status))
            return fail(error,capacity,operations[idx].op==CM_EXT80_DIV?"division by zero in Ldouble expression":
                operations[idx].op==CM_EXT80_EXP2||operations[idx].op==CM_EXT80_LOG2||operations[idx].op==CM_EXT80_LOG||operations[idx].op==CM_EXT80_LOG10||operations[idx].op==CM_EXT80_EXP||operations[idx].op==CM_EXT80_LOG1P||operations[idx].op==CM_EXT80_EXPM1||operations[idx].op==CM_EXT80_TANH||operations[idx].op==CM_EXT80_SINH||operations[idx].op==CM_EXT80_COSH||operations[idx].op==CM_EXT80_ATANH||operations[idx].op==CM_EXT80_ATAN||operations[idx].op==CM_EXT80_ATAN2||operations[idx].op==CM_EXT80_ASIN||operations[idx].op==CM_EXT80_ACOS||operations[idx].op==CM_EXT80_SIN||operations[idx].op==CM_EXT80_COS||operations[idx].op==CM_EXT80_TAN||operations[idx].op==CM_EXT80_POW||operations[idx].op==CM_EXT80_ERF||operations[idx].op==CM_EXT80_ERFC?
                "experimental portable Ldouble operation is not yet qualified for these arguments":"invalid portable Ldouble operation");
        /* Only advertise an operation when its exception flags can be
         * represented by this host. Do not silently discard status. */
#define CM_MAP_EXCEPTION(bit,host) if(status.exceptions&(bit))flags|=(host)
#ifdef FE_INVALID
        CM_MAP_EXCEPTION(CM_EXT80_INVALID,FE_INVALID);
#else
        if(status.exceptions&CM_EXT80_INVALID)return fail(error,capacity,"portable Ldouble missing FE_INVALID");
#endif
#ifdef FE_DIVBYZERO
        CM_MAP_EXCEPTION(CM_EXT80_DIVBYZERO,FE_DIVBYZERO);
#else
        if(status.exceptions&CM_EXT80_DIVBYZERO)return fail(error,capacity,"portable Ldouble missing FE_DIVBYZERO");
#endif
#ifdef FE_OVERFLOW
        CM_MAP_EXCEPTION(CM_EXT80_OVERFLOW,FE_OVERFLOW);
#else
        if(status.exceptions&CM_EXT80_OVERFLOW)return fail(error,capacity,"portable Ldouble missing FE_OVERFLOW");
#endif
#ifdef FE_UNDERFLOW
        CM_MAP_EXCEPTION(CM_EXT80_UNDERFLOW,FE_UNDERFLOW);
#else
        if(status.exceptions&CM_EXT80_UNDERFLOW)return fail(error,capacity,"portable Ldouble missing FE_UNDERFLOW");
#endif
#ifdef FE_INEXACT
        CM_MAP_EXCEPTION(CM_EXT80_INEXACT,FE_INEXACT);
#else
        if(status.exceptions&CM_EXT80_INEXACT)return fail(error,capacity,"portable Ldouble missing FE_INEXACT");
#endif
#undef CM_MAP_EXCEPTION
        if(flags&&feraiseexcept(flags)!=0)return fail(error,capacity,"portable Ldouble cannot raise floating-point exceptions");
        if(!portable_ext_result(r,z,error,capacity))return 0;
        errno=status.error==CM_EXT80_ERROR_DOMAIN?EDOM:status.error==CM_EXT80_ERROR_RANGE?ERANGE:0;
        if(errno)context->last_error=errno;
        return 1;
    }
    if(!ok)return fail(error,capacity,"invalid portable Ldouble operation");
    return portable_ext_result(r,z,error,capacity);
}
static int ldouble_call(cm_host_context *context,const char *suffix,cm_host_value *a,size_t count,cm_host_value *r,char *error,size_t capacity) {
    long double x,y;
    if(cm_host_ldouble_uses_portable())return portable_ldouble_call(context,suffix,a,count,r,error,capacity);
    x=count&&a[0].kind==CM_HOST_EXTENDED?a[0].extended:0.0L;
    y=count>1&&a[1].kind==CM_HOST_EXTENDED?a[1].extended:0.0L;
    if(!cm_host_ldouble_supported())return fail(error,capacity,"Ldouble requires the qualified little-endian x87 binary80 profile");
    if(!strcmp(suffix,"parse")) {
        const char *text=string_arg(&a[0]);char *end;int conversion_error;long double value;
#if !defined(_WIN32)
        locale_t previous=uselocale(context->numeric_locale);
#endif
        errno=0;value=strtold(text,&end);conversion_error=errno;
#if !defined(_WIN32)
        uselocale(previous);
#endif
        if(!*text||isspace((unsigned char)*text)||end==text||*end)
            return fail(error,capacity,"invalid Ldouble literal or trailing input");
        if(conversion_error==ERANGE&&(value==0.0L||isinf(value))) {
            context->last_error=ERANGE;return fail(error,capacity,"Ldouble literal is outside the representable range");
        }
        if(conversion_error&&conversion_error!=ERANGE) {
            context->last_error=conversion_error;return fail(error,capacity,"Ldouble literal conversion failed");
        }
        r->extended=value;return 1;
    }
    if(!strcmp(suffix,"compare")){r->integer=isnan(x)||isnan(y)?2:x<y?-1:x>y?1:0;return 1;}
    if(!strcmp(suffix,"to_bool")){r->integer=x!=0.0L;return 1;}
    if(!strcmp(suffix,"to_i64")) {
        long double integral=truncl(x);
        if(!isfinite(integral)||integral < -0x1p63L||integral >= 0x1p63L)
            return fail(error,capacity,"Ldouble conversion is outside Int64 range");
        r->integer=(int64_t)integral;return 1;
    }
    if(!strcmp(suffix,"to_u64")) {
        long double integral=truncl(x);uint64_t bits;
        if(!isfinite(integral)||integral<0.0L||integral>=0x1p64L)
            return fail(error,capacity,"Ldouble conversion is outside Uint64 range");
        bits=(uint64_t)integral;memcpy(&r->integer,&bits,sizeof(bits));return 1;
    }
    if(!strcmp(suffix,"to_double")) {
        r->number=isfinite(x)&&fabsl(x)>DBL_MAX?(signbit(x)?-INFINITY:INFINITY):(double)x;return 1;
    }
    if(!strcmp(suffix,"to_float")) {
        volatile float narrowed=isfinite(x)&&fabsl(x)>FLT_MAX?(signbit(x)?-INFINITY:INFINITY):(float)x;
        r->number=(double)narrowed;return 1;
    }
    if(!strcmp(suffix,"from_i64")){r->extended=(long double)a[0].integer;return 1;}
    if(!strcmp(suffix,"from_u64")){r->extended=(long double)(uint64_t)a[0].integer;return 1;}
    if(!strcmp(suffix,"from_double")){r->extended=(long double)a[0].number;return 1;}
    if(!strcmp(suffix,"print")) {
        int written;
#if !defined(_WIN32)
        locale_t previous;
#endif
        if(a[1].integer!=0&&a[1].integer!=1)return fail(error,capacity,"Ldouble print newline flag must be zero or one");
#if !defined(_WIN32)
        previous=uselocale(context->numeric_locale);
#endif
        written=fprintf(context->output,"%.*Lg",LDBL_DECIMAL_DIG,x);
        if(written>=0&&a[1].integer){if(fputc('\n',context->output)==EOF)written=-1;else written++;}
        r->integer=finish_console_output(context,written);
#if !defined(_WIN32)
        uselocale(previous);
#endif
        return 1;
    }
    errno=0;
#define LU(name) if(!strcmp(suffix,#name)){r->extended=name##l(x);goto done;}
#define LB(name) if(!strcmp(suffix,#name)){r->extended=name##l(x,y);goto done;}
    MATH_UNARY(LU) LU(atanh) MATH_BINARY(LB)
#undef LU
#undef LB
    if(!strcmp(suffix,"add"))r->extended=x+y;
    else if(!strcmp(suffix,"sub"))r->extended=x-y;
    else if(!strcmp(suffix,"mul"))r->extended=x*y;
    else if(!strcmp(suffix,"div")){if(y==0.0L)return fail(error,capacity,"division by zero in Ldouble expression");r->extended=x/y;}
    else if(!strcmp(suffix,"neg"))r->extended=-x;
    else if(!strcmp(suffix,"pi"))r->extended=acosl(-1.0L);
    else if(!strcmp(suffix,"e"))r->extended=expl(1.0L);
    else if(!strcmp(suffix,"epsilon"))r->extended=LDBL_EPSILON;
    else if(!strcmp(suffix,"min"))r->extended=LDBL_MIN;
    else if(!strcmp(suffix,"max"))r->extended=LDBL_MAX;
    else if(!strcmp(suffix,"fma"))r->extended=fmal(x,y,a[2].extended);
    else if(!strcmp(suffix,"ldexp")) {
        if(a[1].integer<INT_MIN||a[1].integer>INT_MAX)return fail(error,capacity,"Ldouble exponent exceeds Int32 range");
        r->extended=ldexpl(x,(int)a[1].integer);
    }
    else if(!strcmp(suffix,"isnan"))r->integer=isnan(x)!=0;
    else if(!strcmp(suffix,"isinf"))r->integer=isinf(x)!=0;
    else if(!strcmp(suffix,"isfinite"))r->integer=isfinite(x)!=0;
    else if(!strcmp(suffix,"signbit"))r->integer=signbit(x)!=0;
    else if(!strcmp(suffix,"fpclassify")){int k=fpclassify(x);r->integer=k==FP_NAN?0:k==FP_INFINITE?1:k==FP_ZERO?2:k==FP_SUBNORMAL?3:4;}
    else return fail(error,capacity,"unknown extended precision service");
 done:if(errno)context->last_error=errno;return 1;
}
/* Winsock is acquired lazily per host context and balanced after all its
 * sockets are closed. Managed I32 IDs never contain a native descriptor. */
#if defined(_WIN32)
static int socket_start(cm_host_context *context) {
    WSADATA data;
    int rc;
    if(context->winsock_started)return 1;
    rc=WSAStartup(MAKEWORD(2,2),&data);
    if(rc){context->last_error=rc;return 0;}
    if(data.wVersion!=MAKEWORD(2,2)){
        WSACleanup();context->last_error=WSAVERNOTSUPPORTED;return 0;
    }
    context->winsock_started=1;return 1;
}
#endif
/* On accepted sockets enforce non-inheritance even if a provider did not
 * preserve the listener property. Capture OS errors before closing. */
static int socket_adopt(cm_host_context *context,cm_socket fd,
                        cm_host_value *r,char *error,size_t capacity) {
    resource *h;
#if defined(_WIN32)
    if(!SetHandleInformation((HANDLE)fd,HANDLE_FLAG_INHERIT,0)){
        context->last_error=(int)GetLastError();cm_socket_close(fd);
        r->integer=-1;return 1;
    }
#else
    if(fcntl(fd,F_SETFD,FD_CLOEXEC)<0){
        context->last_error=errno;cm_socket_close(fd);r->integer=-1;return 1;
    }
#ifdef SO_NOSIGPIPE
    {int one=1;setsockopt(fd,SOL_SOCKET,SO_NOSIGPIPE,&one,sizeof(one));}
#endif
#endif
    h=allocate_handle(context,R_SOCKET,error,capacity);
    if(!h){cm_socket_close(fd);return 0;}
    h->object.socket=fd;r->integer=h->id;return 1;
}
static int network_call(cm_host_context *context,const char *suffix,cm_host_value *a,cm_host_value *r,char *error,size_t capacity) {
    resource *h;cm_socket fd;int rc;
    if(!strncmp(suffix,"socket_",7)&&strcmp(suffix,"socket_close")) {
        int family=strstr(suffix,"ipv6")?AF_INET6:AF_INET;
        int type=strstr(suffix,"tcp")?SOCK_STREAM:strstr(suffix,"udp")?SOCK_DGRAM:SOCK_RAW;
        int protocol=type!=SOCK_RAW?0:strstr(suffix,"icmp")?(family==AF_INET6?IPPROTO_ICMPV6:IPPROTO_ICMP):IPPROTO_RAW;
#if defined(_WIN32)
        if(!socket_start(context)){r->integer=-1;return 1;}
        /* OVERLAPPED is necessary for Winsock timeout options to work;
         * the public calls remain synchronous. No inheritable socket. */
        fd=WSASocketW(family,type,protocol,NULL,0,WSA_FLAG_OVERLAPPED|WSA_FLAG_NO_HANDLE_INHERIT);
#else
        fd=socket(family,type,protocol);
#endif
        if(fd==CM_INVALID_SOCKET){context->last_error=cm_socket_error();r->integer=-1;return 1;}
        return socket_adopt(context,fd,r,error,capacity);
    }
    h=get_handle(context,a[0].integer,R_SOCKET,error,capacity);if(!h)return 0;fd=h->object.socket;
    if(!strcmp(suffix,"socket_close")){
        r->integer=cm_socket_close(fd);
#if defined(_WIN32)
        /* A failed closesocket can leave the descriptor live. Preserve
         * ownership so destruction or a later close can release it. */
        if(!r->integer)close_handle(h);
#else
        close_handle(h);
#endif
    }
    else if(!strcmp(suffix,"send")||!strcmp(suffix,"recv")) {
        size_t n=0;if(!requested_bytes(&a[1],a[2].integer,&n,error,capacity))return 0;
        if(!strcmp(suffix,"send")) {
#if defined(_WIN32)
            r->integer=send(fd,(const char *)a[1].data,(int)n,0);
#elif defined(MSG_NOSIGNAL)
            r->integer=send(fd,a[1].data,n,MSG_NOSIGNAL);
#else
            r->integer=send(fd,a[1].data,n,0);
#endif
        }else {
#if defined(_WIN32)
            r->integer=recv(fd,(char *)a[1].data,(int)n,0);
#else
            r->integer=recv(fd,a[1].data,n,0);
#endif
            a[1].size=r->integer<0?0:(size_t)r->integer;
        }
    }else if(!strncmp(suffix,"bind_",5)||!strncmp(suffix,"connect_",8)) {
        int family=strstr(suffix,"ipv6")?AF_INET6:AF_INET;const char *ip=string_arg(&a[1]);int binding=!strncmp(suffix,"bind_",5);
        struct sockaddr_storage address;cm_socklen size;memset(&address,0,sizeof(address));
        if(a[2].integer<0||a[2].integer>65535)return fail(error,capacity,"socket port must be between 0 and 65535");
        if(family==AF_INET6){struct sockaddr_in6 *p=(struct sockaddr_in6 *)&address;p->sin6_family=AF_INET6;p->sin6_port=htons((uint16_t)a[2].integer);rc=!*ip?1:cm_socket_parse(AF_INET6,ip,&p->sin6_addr);size=sizeof(*p);}
        else {struct sockaddr_in *p=(struct sockaddr_in *)&address;p->sin_family=AF_INET;p->sin_port=htons((uint16_t)a[2].integer);rc=!*ip?1:cm_socket_parse(AF_INET,ip,&p->sin_addr);size=sizeof(*p);}
        if(rc!=1){
#if defined(_WIN32)
            context->last_error=rc==0?WSAEINVAL:cm_socket_error();
#else
            context->last_error=rc==0?EINVAL:cm_socket_error();
#endif
            r->integer=-1;return 1;
        }
        r->integer=binding?bind(fd,(struct sockaddr *)&address,size):connect(fd,(struct sockaddr *)&address,size);
    }else if(!strcmp(suffix,"listen")) {
        if(a[1].integer<0||a[1].integer>INT_MAX)return fail(error,capacity,"socket backlog is outside Int32 range");
        r->integer=listen(fd,(int)a[1].integer);
    }else if(!strcmp(suffix,"accept")) {
        cm_socket accepted=accept(fd,NULL,NULL);
        if(accepted==CM_INVALID_SOCKET){context->last_error=cm_socket_error();r->integer=-1;return 1;}
        return socket_adopt(context,accepted,r,error,capacity);
    }else if(!strcmp(suffix,"local_port")) {
        struct sockaddr_storage address;cm_socklen size=sizeof(address);rc=getsockname(fd,(struct sockaddr *)&address,&size);
        if(rc<0)r->integer=-1;else if(address.ss_family==AF_INET)r->integer=ntohs(((struct sockaddr_in *)&address)->sin_port);else if(address.ss_family==AF_INET6)r->integer=ntohs(((struct sockaddr_in6 *)&address)->sin6_port);else return fail(error,capacity,"socket has an unsupported address family");
    }else if(!strcmp(suffix,"set_nonblocking")) {
#if defined(_WIN32)
        u_long enabled=a[1].integer?1:0;r->integer=ioctlsocket(fd,FIONBIO,&enabled);
#else
        int flags=fcntl(fd,F_GETFL,0);r->integer=flags<0?-1:fcntl(fd,F_SETFL,a[1].integer?flags|O_NONBLOCK:flags&~O_NONBLOCK);
#endif
    }else if(!strcmp(suffix,"set_timeout_ms")) {
        if(a[1].integer<0||a[1].integer>INT32_MAX)return fail(error,capacity,"socket timeout is outside the supported range");
#if defined(_WIN32)
        DWORD duration=(DWORD)a[1].integer;
        r->integer=setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,(const char *)&duration,sizeof(duration));
        if(!r->integer)r->integer=setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,(const char *)&duration,sizeof(duration));
#else
        struct timeval duration;
        duration.tv_sec=(time_t)(a[1].integer/1000);duration.tv_usec=(suseconds_t)((a[1].integer%1000)*1000);
        r->integer=setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&duration,sizeof(duration));
        if(!r->integer)r->integer=setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&duration,sizeof(duration));
#endif
    }else return fail(error,capacity,"unknown network host service");
    if(r->integer<0)context->last_error=cm_socket_error();
    return 1;
}
static int locks_call(cm_host_context *context,const char *suffix,cm_host_value *a,cm_host_value *r,char *error,size_t capacity) {
#if defined(_WIN32)
    (void)context;(void)suffix;(void)a;(void)r;
    return fail(error,capacity,"lock host services require a qualified platform synchronization backend; Windows backend is not available in this build");
#else
    resource_kind kind;resource *h;int rc=0;const char *action=strrchr(suffix,'_');
    if(!action)return fail(error,capacity,"invalid lock host operation");
    action++;
    if(strstr(suffix,"mutex"))kind=R_MUTEX;
    else if(!strncmp(suffix,"rwlock_",7))kind=R_RWLOCK;
    else if(!strncmp(suffix,"spin_",5))kind=R_SPIN;
    else if(!strncmp(suffix,"cond_",5))kind=R_COND;
    else if(!strncmp(suffix,"semaphore_",10))kind=R_SEM;
    else return fail(error,capacity,"unknown synchronization resource type");
    if(!strcmp(action,"create")) {
        if(kind==R_SEM&&(a[0].integer<0||a[0].integer>INT32_MAX))return fail(error,capacity,"invalid semaphore initial count");
        h=allocate_handle(context,kind,error,capacity);if(!h)return 0;
        if(kind==R_MUTEX||kind==R_SPIN){pthread_mutexattr_t attributes;rc=pthread_mutexattr_init(&attributes);if(!rc){rc=pthread_mutexattr_settype(&attributes,strstr(suffix,"recursive")?PTHREAD_MUTEX_RECURSIVE:PTHREAD_MUTEX_ERRORCHECK);if(!rc)rc=pthread_mutex_init(&h->object.mutex,&attributes);pthread_mutexattr_destroy(&attributes);}}
        else if(kind==R_RWLOCK)rc=pthread_rwlock_init(&h->object.rwlock,NULL);
        else if(kind==R_COND)rc=pthread_cond_init(&h->object.cond,NULL);
        else if(kind==R_SEM){if(sem_init(&h->object.sem,0,(unsigned)a[0].integer)<0)rc=errno;}
        if(rc){context->last_error=rc;close_handle(h);r->integer=0;}else r->integer=h->id;
        return 1;
    }
    if(a[0].integer==0&&!strcmp(action,"destroy"))return 1;
    h=get_handle(context,a[0].integer,kind,error,capacity);if(!h)return 0;
    if(kind==R_MUTEX||kind==R_SPIN){if(!strcmp(action,"lock"))rc=pthread_mutex_lock(&h->object.mutex);else if(!strcmp(action,"trylock"))rc=pthread_mutex_trylock(&h->object.mutex);else if(!strcmp(action,"unlock"))rc=pthread_mutex_unlock(&h->object.mutex);else if(!strcmp(action,"destroy"))rc=pthread_mutex_destroy(&h->object.mutex);else return fail(error,capacity,"unknown mutex operation");}
    else if(kind==R_RWLOCK){if(!strcmp(action,"rdlock"))rc=pthread_rwlock_rdlock(&h->object.rwlock);else if(!strcmp(action,"wrlock"))rc=pthread_rwlock_wrlock(&h->object.rwlock);else if(!strcmp(action,"unlock"))rc=pthread_rwlock_unlock(&h->object.rwlock);else if(!strcmp(action,"destroy"))rc=pthread_rwlock_destroy(&h->object.rwlock);else return fail(error,capacity,"unknown reader/writer lock operation");}
    else if(kind==R_COND){if(!strcmp(action,"signal"))rc=pthread_cond_signal(&h->object.cond);else if(!strcmp(action,"broadcast"))rc=pthread_cond_broadcast(&h->object.cond);else if(!strcmp(action,"destroy"))rc=pthread_cond_destroy(&h->object.cond);else if(!strcmp(action,"wait")){resource *mutex=get_handle(context,a[1].integer,R_MUTEX,error,capacity);if(!mutex)return 0;rc=pthread_cond_wait(&h->object.cond,&mutex->object.mutex);}else return fail(error,capacity,"unknown condition variable operation");}
    else if(kind==R_SEM){if(!strcmp(action,"post"))rc=sem_post(&h->object.sem);else if(!strcmp(action,"wait")){do{rc=sem_wait(&h->object.sem);}while(rc<0&&errno==EINTR);}else if(!strcmp(action,"trywait"))rc=sem_trywait(&h->object.sem);else if(!strcmp(action,"destroy"))rc=sem_destroy(&h->object.sem);else return fail(error,capacity,"unknown semaphore operation");if(rc<0)rc=errno;}
    if(rc)context->last_error=rc;
    if(!strcmp(action,"destroy")){if(rc)return fail(error,capacity,"cannot destroy a synchronization resource still in use (OS error %d)",rc);close_handle(h);}else r->integer=rc;
    return 1;
#endif
}
int cm_host_call(cm_host_context *context,const char *operation,cm_host_value *arguments,size_t count,cm_host_value *result,char *error,size_t error_capacity) {
    const cm_host_descriptor *d;const char *suffix;
    if(error&&error_capacity)*error=0;
    if(!context||!result)return fail(error,error_capacity,"host context and result are required");
    memset(result,0,sizeof(*result));
    d=cm_host_find(operation);if(!d)return fail(error,error_capacity,"unknown managed host operation: %s",operation?operation:"(null)");
    if(!validate_values(d,arguments,count,error,error_capacity))return 0;
    switch(d->result){case 'v':result->kind=CM_HOST_VOID;break;case 'i':result->kind=CM_HOST_INTEGER;break;case 'n':result->kind=CM_HOST_NUMBER;break;case 'l':result->kind=CM_HOST_EXTENDED;break;case 's':result->kind=CM_HOST_STRING;break;case 'h':result->kind=CM_HOST_HANDLE;break;default:return fail(error,error_capacity,"invalid host result signature");}
    suffix=operation+strlen("cmotive_sys_");errno=0;
    if(!strcmp(suffix,"error_last")){result->integer=context->last_error;return 1;}
    if(!strcmp(suffix,"error_raise")){const char *message=string_arg(&arguments[0]);return fail(error,error_capacity,"%s",*message?message:"managed operation failed");}
    if(!strcmp(suffix,"clock_monotonic_ns")) {
#if defined(_WIN32)
        LARGE_INTEGER counter,frequency;
        if(!QueryPerformanceCounter(&counter)||!QueryPerformanceFrequency(&frequency)||frequency.QuadPart<=0)return fail(error,error_capacity,"monotonic performance counter is unavailable");
        result->integer=(int64_t)((long double)counter.QuadPart*1000000000.0L/(long double)frequency.QuadPart);
#else
        struct timespec now;
        if(clock_gettime(CLOCK_MONOTONIC,&now))return fail(error,error_capacity,"monotonic clock is unavailable: %s",strerror(errno));
        if(now.tv_sec<0||(uint64_t)now.tv_sec>(uint64_t)INT64_MAX/1000000000u)return fail(error,error_capacity,"monotonic clock exceeds supported nanosecond range");
        result->integer=(int64_t)now.tv_sec*1000000000+now.tv_nsec;
#endif
        return 1;
    }
    if(!strcmp(suffix,"error_message")){
        int ok;const char *s;
#if defined(_WIN32)
        char message[256];
        int code=(int)arguments[0].integer;
        if(code>=WSABASEERR&&code<12000){
            DWORD length=FormatMessageA(FORMAT_MESSAGE_FROM_SYSTEM|FORMAT_MESSAGE_IGNORE_INSERTS,NULL,(DWORD)code,0,message,sizeof(message),NULL);
            if(length){while(length&&(message[length-1]=='\r'||message[length-1]=='\n'))message[--length]=0;}
            else snprintf(message,sizeof(message),"Winsock error %d",code);
            s=message;
        }else
#endif
        s=strerror((int)arguments[0].integer);ok=string_result(result,s,strlen(s),error,error_capacity);result->managed_owned=0;return ok;
    }
    if(!strncmp(suffix,"io_",3)||!strncmp(suffix,"stdio_",6))return io_call(context,operation,arguments,count,result,error,error_capacity);
    if(!strncmp(suffix,"file_",5))return file_call(context,suffix+5,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"filesystem_",11))return filesystem_call(context,suffix+11,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"thread_",7))return thread_call(context,suffix+7,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"string_",7))return string_call(context,suffix+7,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"memory_",7)) {
        size_t n=0;
        if(!requested_bytes(&arguments[0],arguments[2].integer,&n,error,error_capacity))return 0;
        if(!strcmp(suffix+7,"set")) {
            if(n)memset(arguments[0].data,(unsigned char)arguments[1].integer,n);
            result->integer=(int64_t)n;return 1;
        }
        if(n>arguments[1].capacity)return fail(error,error_capacity,"host byte count exceeds managed source buffer bounds");
        if(!strcmp(suffix+7,"copy")) {
            if(n)memmove(arguments[0].data,arguments[1].data,n);
            result->integer=(int64_t)n;return 1;
        }
        if(!strcmp(suffix+7,"compare")){result->integer=n?memcmp(arguments[0].data,arguments[1].data,n):0;return 1;}
        return fail(error,error_capacity,"unknown managed memory service");
    }
    if(!strncmp(suffix,"math_",5))return math_call(context,suffix+5,arguments,count,result,error,error_capacity);
    if(!strncmp(suffix,"ldouble_",8))return ldouble_call(context,suffix+8,arguments,count,result,error,error_capacity);
    if(!strncmp(suffix,"net_",4))return network_call(context,suffix+4,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"web_",4))return cm_web_call(context,suffix+4,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"transfer_",9))return cm_transfer_call(context,suffix+9,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"ssh_",4))return cm_ssh_call(context,suffix+4,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"snmp_",5))return cm_snmp_call(context,suffix+5,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"tls_",4))return cm_tls_call(context,suffix+4,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"quic_",5))return cm_quic_call(context,suffix+5,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"backend_",8))return cm_backend_call(context,suffix+8,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"db_",3))return cm_database_call(context,suffix+3,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"xml_",4))return cm_xml_call(context,suffix+4,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"regex_",6))return cm_regex_call(context,suffix+6,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"unicode_",8))return cm_unicode_call(context,suffix+8,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"locks_",6))return locks_call(context,suffix+6,arguments,result,error,error_capacity);
    if(!strncmp(suffix,"logging_",8))return logging_call(context,suffix+8,arguments,result,error,error_capacity);
    return fail(error,error_capacity,"unimplemented host service dispatch");
}
