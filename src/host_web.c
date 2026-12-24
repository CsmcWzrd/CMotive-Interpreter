/* Bounded managed web data utilities. Boost Software License 1.0.
 * These operations perform no network, filesystem or process actions. */
#include "host_extensions.h"
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define WEB_MAX_TEXT (CM_HOST_MAX_BUFFER - 1u)
#define WEB_MAX_FIELDS 4096u
#define WEB_HEADER_FIELDS 1024u
#define WEB_HEADER_BYTES 65536u
#define WEB_HEADER_NAME 256u
#define WEB_HEADER_VALUE 8192u
#define WEB_COOKIE_BYTES 4096u

typedef struct web_pair {
    char *name, *value;
    size_t name_length, value_length;
} web_pair;

typedef struct web_fields {
    web_pair *pairs;
    size_t count, allocated, bytes, max_fields, max_bytes;
} web_fields;

static const char query_type[] = "cmotive.web.query.v1";
static const char header_type[] = "cmotive.web.headers.v1";

static int integer_result(cm_host_value *result, int64_t value) {
    result->kind = CM_HOST_INTEGER;
    result->integer = value;
    return 1;
}

/* Reject overlong encodings, surrogate scalars, out-of-range scalars and NUL.
 * Every indexing operation is guarded by the explicit byte count. */
static int utf8_valid(const unsigned char *s, size_t n) {
    size_t at = 0;
    while (at < n) {
        unsigned char a = s[at++], b;
        if (!a) return 0;
        if (a < 0x80) continue;
        if (a >= 0xc2 && a <= 0xdf) {
            if (n - at < 1 || s[at] < 0x80 || s[at] > 0xbf) return 0;
            ++at;
        } else if (a >= 0xe0 && a <= 0xef) {
            if (n - at < 2) return 0;
            b = s[at];
            if (b < 0x80 || b > 0xbf || (a == 0xe0 && b < 0xa0) ||
                (a == 0xed && b >= 0xa0) || s[at+1] < 0x80 || s[at+1] > 0xbf) return 0;
            at += 2;
        } else if (a >= 0xf0 && a <= 0xf4) {
            if (n - at < 3) return 0;
            b = s[at];
            if (b < 0x80 || b > 0xbf || (a == 0xf0 && b < 0x90) ||
                (a == 0xf4 && b >= 0x90) || s[at+1] < 0x80 || s[at+1] > 0xbf ||
                s[at+2] < 0x80 || s[at+2] > 0xbf) return 0;
            at += 3;
        } else return 0;
    }
    return 1;
}

static int text_argument(const cm_host_value *value, const char **text,
                         size_t *length, char *error, size_t capacity) {
    if (!value || value->kind != CM_HOST_STRING || !value->data ||
        value->capacity > CM_HOST_MAX_BUFFER || value->size >= value->capacity ||
        value->data[value->size] || !utf8_valid(value->data, value->size)) {
        /* Success guarantees that both output parameters were assigned.
         * Keep the failure return local instead of relying on a separate
         * translation unit's diagnostic helper to return zero. */
        cm_host_fail(error, capacity, "web text must be bounded, non-Null UTF-8 without embedded NUL");
        return 0;
    }
    *text = (const char *)value->data;
    *length = value->size;
    return 1;
}

static int ascii_alnum(unsigned char c) {
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9');
}
static unsigned char ascii_lower(unsigned char c) {
    return c >= 'A' && c <= 'Z' ? (unsigned char)(c + ('a'-'A')) : c;
}
static int ascii_equal(const char *a, size_t an, const char *b, size_t bn) {
    size_t i;
    if (an != bn) return 0;
    for (i=0; i<an; ++i) if (ascii_lower((unsigned char)a[i]) != ascii_lower((unsigned char)b[i])) return 0;
    return 1;
}
static int unreserved(unsigned char c) {
    return ascii_alnum(c) || c == '-' || c == '.' || c == '_' || c == '~';
}
static int hex_value(unsigned char c) {
    if (c >= '0' && c <= '9') return c-'0';
    if (c >= 'a' && c <= 'f') return c-'a'+10;
    if (c >= 'A' && c <= 'F') return c-'A'+10;
    return -1;
}

static int encoded_size(const char *text, size_t n, int form, size_t *length,
                        char *error, size_t capacity) {
    size_t i, total=0, amount;
    for (i=0; i<n; ++i) {
        unsigned char c=(unsigned char)text[i];
        amount = unreserved(c) || (form && c == ' ') ? 1u : 3u;
        if (amount > WEB_MAX_TEXT-total) {
            cm_host_fail(error, capacity, "web encoded result exceeds the managed text limit");
            return 0;
        }
        total += amount;
    }
    *length=total;
    return 1;
}

static size_t encode_into(char *out, const char *text, size_t n, int form) {
    static const char hex[]="0123456789ABCDEF";
    size_t i, at=0;
    for (i=0; i<n; ++i) {
        unsigned char c=(unsigned char)text[i];
        if (unreserved(c)) out[at++]=(char)c;
        else if (form && c==' ') out[at++]='+';
        else {out[at++]='%';out[at++]=hex[c>>4];out[at++]=hex[c&15];}
    }
    return at;
}

static char *decode_new(const char *text, size_t n, int form, size_t *length,
                        char *error, size_t capacity) {
    char *out=(char *)malloc(n+1);
    size_t i, at=0;
    if (!out) {cm_host_fail(error, capacity, "out of memory decoding web text");return NULL;}
    for (i=0; i<n; ++i) {
        unsigned char c=(unsigned char)text[i];
        if (c=='%') {
            int hi,lo;
            if (n-i<3 || (hi=hex_value((unsigned char)text[i+1]))<0 ||
                (lo=hex_value((unsigned char)text[i+2]))<0) {
                free(out);cm_host_fail(error, capacity, "malformed web percent escape at byte %zu", i);return NULL;
            }
            c=(unsigned char)((hi<<4)|lo);i+=2;
        } else if (form && c=='+') c=' ';
        out[at++]=(char)c;
    }
    if (!utf8_valid((const unsigned char *)out, at)) {
        free(out);cm_host_fail(error, capacity, "web decoded text is invalid UTF-8 or contains NUL");return NULL;
    }
    out[at]=0;*length=at;
    return out;
}

static int codec(const cm_host_value *argument, int form, int decode,
                 cm_host_value *result, char *error, size_t capacity) {
    const char *text;
    char *out;
    size_t n, length;
    int ok;
    if (!text_argument(argument,&text,&n,error,capacity)) return 0;
    if (decode) out=decode_new(text,n,form,&length,error,capacity);
    else {
        if (!encoded_size(text,n,form,&length,error,capacity)) return 0;
        out=(char *)malloc(length+1);
        if (!out) return cm_host_fail(error, capacity, "out of memory encoding web text");
        encode_into(out,text,n,form);out[length]=0;
    }
    if (!out) return 0;
    ok=cm_host_return_string(result,out,length,error,capacity);
    free(out);return ok;
}

static const char *html_entity(unsigned char c, int attribute) {
    switch (c) {
        case '&':return "&amp;";
        case '<':return "&lt;";
        case '>':return "&gt;";
        case '"':return attribute?"&quot;":NULL;
        case '\'':return attribute?"&#x27;":NULL;
        default:return NULL;
    }
}
static int html_escape(const cm_host_value *argument, int attribute,
                       cm_host_value *result, char *error, size_t capacity) {
    const char *text, *entity;
    char *out;
    size_t n,i,length=0,at=0,amount;
    int ok;
    if (!text_argument(argument,&text,&n,error,capacity)) return 0;
    for (i=0;i<n;++i) {
        entity=html_entity((unsigned char)text[i],attribute);
        amount=entity?strlen(entity):1;
        if (amount>WEB_MAX_TEXT-length) return cm_host_fail(error,capacity,"web HTML result exceeds the managed text limit");
        length+=amount;
    }
    out=(char *)malloc(length+1);
    if (!out) return cm_host_fail(error,capacity,"out of memory escaping HTML");
    for (i=0;i<n;++i) {
        entity=html_entity((unsigned char)text[i],attribute);
        if (entity) {amount=strlen(entity);memcpy(out+at,entity,amount);at+=amount;}
        else out[at++]=text[i];
    }
    out[at]=0;ok=cm_host_return_string(result,out,at,error,capacity);free(out);return ok;
}

static void fields_free(void *object) {
    web_fields *fields=(web_fields *)object;
    size_t i;
    if (!fields) return;
    for (i=0;i<fields->count;++i) {free(fields->pairs[i].name);free(fields->pairs[i].value);}
    free(fields->pairs);free(fields);
}
static web_fields *fields_new(size_t max_fields, size_t max_bytes, char *error, size_t capacity) {
    web_fields *fields=(web_fields *)calloc(1,sizeof(*fields));
    if (!fields) {cm_host_fail(error,capacity,"out of memory creating web fields");return NULL;}
    fields->max_fields=max_fields;fields->max_bytes=max_bytes;return fields;
}
static int fields_adopt(cm_host_context *context, web_fields *fields, int headers,
                        cm_host_value *result, char *error, size_t capacity) {
    int64_t id=cm_host_resource_add(context,headers?header_type:query_type,fields,fields_free,error,capacity);
    if (!id) {fields_free(fields);return 0;}
    result->kind=CM_HOST_HANDLE;result->integer=id;return 1;
}
static char *copy_text(const char *text, size_t n) {
    char *out=(char *)malloc(n+1);
    if (out) {memcpy(out,text,n);out[n]=0;}
    return out;
}
static int fields_add(web_fields *fields, const char *name, size_t nn,
                      const char *value, size_t vn, char *error, size_t capacity) {
    web_pair pair, *grown;
    size_t allocation;
    if (fields->count>=fields->max_fields || nn>fields->max_bytes-fields->bytes ||
        vn>fields->max_bytes-fields->bytes-nn)
        return cm_host_fail(error,capacity,"web field count or aggregate byte limit exceeded");
    memset(&pair,0,sizeof(pair));
    pair.name=copy_text(name,nn);pair.value=copy_text(value,vn);
    if (!pair.name || !pair.value) {
        free(pair.name);free(pair.value);return cm_host_fail(error,capacity,"out of memory adding web field");
    }
    if (fields->count==fields->allocated) {
        allocation=fields->allocated?fields->allocated*2:8;
        if (allocation>fields->max_fields) allocation=fields->max_fields;
        grown=(web_pair *)realloc(fields->pairs,allocation*sizeof(*grown));
        if (!grown) {free(pair.name);free(pair.value);return cm_host_fail(error,capacity,"out of memory extending web fields");}
        fields->pairs=grown;fields->allocated=allocation;
    }
    pair.name_length=nn;pair.value_length=vn;
    fields->pairs[fields->count++]=pair;fields->bytes+=nn+vn;return 1;
}

static int query_parse(cm_host_context *context, cm_host_value *arguments,
                       cm_host_value *result, char *error, size_t capacity) {
    const char *text;
    size_t n,start=0,end,equals,segments=0,nn,vn;
    int64_t max_fields=arguments[1].integer,max_bytes=arguments[2].integer;
    web_fields *fields;
    if (!text_argument(arguments,&text,&n,error,capacity)) return 0;
    if (max_fields<1 || max_fields>WEB_MAX_FIELDS || max_bytes<1 || max_bytes>WEB_MAX_TEXT)
        return cm_host_fail(error,capacity,"web query limits must be 1..4096 fields and 1..1048575 bytes");
    if (n>(size_t)max_bytes) return cm_host_fail(error,capacity,"web query input exceeds its byte limit");
    fields=fields_new((size_t)max_fields,(size_t)max_bytes,error,capacity);
    if (!fields) return 0;
    while (n && start<=n) {
        char *name,*value;
        if (++segments>(size_t)max_fields) {
            fields_free(fields);return cm_host_fail(error,capacity,"web query segment limit exceeded");
        }
        end=start;while (end<n && text[end]!='&') ++end;
        if (end>start) {
            equals=start;while (equals<end && text[equals]!='=') ++equals;
            name=decode_new(text+start,equals-start,1,&nn,error,capacity);
            if (!name) {fields_free(fields);return 0;}
            value=decode_new(text+(equals<end?equals+1:end),equals<end?end-equals-1:0,1,&vn,error,capacity);
            if (!value) {free(name);fields_free(fields);return 0;}
            if (!fields_add(fields,name,nn,value,vn,error,capacity)) {
                free(name);free(value);fields_free(fields);return 0;
            }
            free(name);free(value);
        }
        if (end==n) break;
        start=end+1;
    }
    return fields_adopt(context,fields,0,result,error,capacity);
}

static int token_name(const char *text, size_t n) {
    static const char extra[]="!#$%&'*+-.^_`|~";
    size_t i;
    if (!n || n>WEB_HEADER_NAME) return 0;
    for (i=0;i<n;++i) {
        unsigned char c=(unsigned char)text[i];
        if (!ascii_alnum(c) && !strchr(extra,c)) return 0;
    }
    return 1;
}
static int header_value(const char *text, size_t n) {
    size_t i;
    if (n>WEB_HEADER_VALUE) return 0;
    for (i=0;i<n;++i) {
        unsigned char c=(unsigned char)text[i];
        if ((c<0x20 && c!='\t') || c==0x7f) return 0;
    }
    return 1;
}
static int fields_encode(const web_fields *fields, int headers,
                         cm_host_value *result, char *error, size_t capacity) {
    size_t i,nn,vn,length=0,at=0;
    char *out;
    int ok;
    for (i=0;i<fields->count;++i) {
        const web_pair *pair=&fields->pairs[i];
        if (headers) {nn=pair->name_length;vn=pair->value_length;}
        else if (!encoded_size(pair->name,pair->name_length,1,&nn,error,capacity) ||
                 !encoded_size(pair->value,pair->value_length,1,&vn,error,capacity)) return 0;
        if (nn>WEB_MAX_TEXT-length || vn>WEB_MAX_TEXT-length-nn ||
            (headers?4u:1u+(i?1u:0u))>WEB_MAX_TEXT-length-nn-vn)
            return cm_host_fail(error,capacity,"web field serialization exceeds managed text limit");
        length+=nn+vn+(headers?4u:1u+(i?1u:0u));
    }
    out=(char *)malloc(length+1);
    if (!out) return cm_host_fail(error,capacity,"out of memory serializing web fields");
    for (i=0;i<fields->count;++i) {
        const web_pair *pair=&fields->pairs[i];
        if (headers) {
            memcpy(out+at,pair->name,pair->name_length);at+=pair->name_length;
            out[at++]=':';out[at++]=' ';
            memcpy(out+at,pair->value,pair->value_length);at+=pair->value_length;
            out[at++]='\r';out[at++]='\n';
        } else {
            if (i) out[at++]='&';
            at+=encode_into(out+at,pair->name,pair->name_length,1);out[at++]='=';
            at+=encode_into(out+at,pair->value,pair->value_length,1);
        }
    }
    out[at]=0;ok=cm_host_return_string(result,out,at,error,capacity);free(out);return ok;
}

static int fields_call(cm_host_context *context, const char *operation, int headers,
                       cm_host_value *arguments, cm_host_value *result,
                       char *error, size_t capacity) {
    web_fields *fields;
    const char *name,*value;
    size_t nn,vn,index;
    const char *type=headers?header_type:query_type;
    if (!strcmp(operation,"new")) {
        fields=fields_new(headers?WEB_HEADER_FIELDS:WEB_MAX_FIELDS,headers?WEB_HEADER_BYTES:WEB_MAX_TEXT,error,capacity);
        return fields?fields_adopt(context,fields,headers,result,error,capacity):0;
    }
    if (!headers && !strcmp(operation,"parse")) return query_parse(context,arguments,result,error,capacity);
    if (!strcmp(operation,"close")) {
        if (!cm_host_resource_close(context,arguments[0].integer,type,error,capacity)) return 0;
        return integer_result(result,0);
    }
    fields=(web_fields *)cm_host_resource_get(context,arguments[0].integer,type,error,capacity);
    if (!fields) return 0;
    if (!strcmp(operation,"count")) return integer_result(result,(int64_t)fields->count);
    if (!strcmp(operation,"add")) {
        if (!text_argument(arguments+1,&name,&nn,error,capacity) ||
            !text_argument(arguments+2,&value,&vn,error,capacity)) return 0;
        if (headers && (!token_name(name,nn) || !header_value(value,vn)))
            return cm_host_fail(error,capacity,"invalid web HTTP header name or value");
        if (headers && (nn+vn+4>WEB_HEADER_BYTES ||
            fields->bytes+4*fields->count>WEB_HEADER_BYTES-nn-vn-4))
            return cm_host_fail(error,capacity,"web HTTP header block exceeds 65536 bytes");
        if (!fields_add(fields,name,nn,value,vn,error,capacity)) return 0;
        return integer_result(result,(int64_t)fields->count);
    }
    if (!strcmp(operation,"name") || !strcmp(operation,"value")) {
        const web_pair *pair;
        if (arguments[1].integer<0 || (uint64_t)arguments[1].integer>=fields->count)
            return cm_host_fail(error,capacity,"web field index is out of range");
        pair=&fields->pairs[(size_t)arguments[1].integer];
        return cm_host_return_string(result,!strcmp(operation,"name")?pair->name:pair->value,
            !strcmp(operation,"name")?pair->name_length:pair->value_length,error,capacity);
    }
    if (!strcmp(operation,"find")) {
        if (!text_argument(arguments+1,&name,&nn,error,capacity)) return 0;
        if (arguments[2].integer<0 || (uint64_t)arguments[2].integer>fields->count)
            return cm_host_fail(error,capacity,"web field search start is out of range");
        for (index=(size_t)arguments[2].integer;index<fields->count;++index) {
            const web_pair *pair=&fields->pairs[index];
            if (headers?ascii_equal(pair->name,pair->name_length,name,nn):
                (pair->name_length==nn && !memcmp(pair->name,name,nn)))
                return integer_result(result,(int64_t)index);
        }
        return integer_result(result,-1);
    }
    if (!strcmp(operation,"encode")) return fields_encode(fields,headers,result,error,capacity);
    return cm_host_fail(error,capacity,"unknown web fields operation");
}

static int cookie_path(const char *text, size_t n) {
    size_t i;
    if (n && text[0]!='/') return 0;
    for (i=0;i<n;++i) {
        unsigned char c=(unsigned char)text[i];
        if (c<0x21 || c>0x7e || c==';' || c==',') return 0;
    }
    return 1;
}
static int cookie_domain(const char *text, size_t n) {
    size_t start=0,i,label=0;
    if (!n) return 1;
    if (text[0]=='.') start=1;
    if (start==n || n-start>253) return 0;
    for (i=start;i<n;++i) {
        unsigned char c=(unsigned char)text[i];
        if (c=='.') {
            if (!label || text[i-1]=='-') return 0;
            label=0;
        } else {
            if ((!ascii_alnum(c) && c!='-') || (!label && c=='-') || ++label>63) return 0;
        }
    }
    return label && text[n-1]!='-';
}
static int cookie_build(cm_host_value *arguments, cm_host_value *result, char *error, size_t capacity) {
    const char *name,*value,*path,*domain,*same_site;
    size_t nn,vn,pn,dn,sn,encoded,length,at;
    int64_t age=arguments[4].integer,secure=arguments[5].integer,http_only=arguments[6].integer;
    char age_text[32],out[WEB_COOKIE_BYTES+1];
    int age_length=0;
    if (!text_argument(arguments,&name,&nn,error,capacity) ||
        !text_argument(arguments+1,&value,&vn,error,capacity) ||
        !text_argument(arguments+2,&path,&pn,error,capacity) ||
        !text_argument(arguments+3,&domain,&dn,error,capacity) ||
        !text_argument(arguments+7,&same_site,&sn,error,capacity)) return 0;
    if (!token_name(name,nn) || !cookie_path(path,pn) || !cookie_domain(domain,dn) ||
        age < -1 || (secure!=0 && secure!=1) || (http_only!=0 && http_only!=1) ||
        (sn && strcmp(same_site,"Lax") && strcmp(same_site,"Strict") && strcmp(same_site,"None")))
        return cm_host_fail(error,capacity,"invalid web cookie name, path, domain, age, flags or SameSite");
    if ((!strcmp(same_site,"None") || (nn>=9 && !memcmp(name,"__Secure-",9))) && !secure)
        return cm_host_fail(error,capacity,"web cookie SameSite=None and __Secure- require Secure");
    if (nn>=7 && !memcmp(name,"__Host-",7) && (!secure || dn || pn!=1 || path[0]!='/'))
        return cm_host_fail(error,capacity,"web __Host- cookie requires Secure, Path=/ and no Domain");
    if (!encoded_size(value,vn,0,&encoded,error,capacity)) return 0;
    if (age>=0) age_length=snprintf(age_text,sizeof(age_text),"%" PRId64,age);
    length=nn+1+encoded+(pn?7+pn:0)+(dn?9+dn:0)+(age>=0?10+(size_t)age_length:0)+
        (secure?8u:0u)+(http_only?10u:0u)+(sn?11+sn:0);
    if (length>WEB_COOKIE_BYTES) return cm_host_fail(error,capacity,"web cookie exceeds 4096 bytes");
    memcpy(out,name,nn);at=nn;out[at++]='=';at+=encode_into(out+at,value,vn,0);
#define COOKIE_APPEND(literal) do {size_t z=sizeof(literal)-1;memcpy(out+at,literal,z);at+=z;} while(0)
    if (pn) {COOKIE_APPEND("; Path=");memcpy(out+at,path,pn);at+=pn;}
    if (dn) {COOKIE_APPEND("; Domain=");memcpy(out+at,domain,dn);at+=dn;}
    if (age>=0) {COOKIE_APPEND("; Max-Age=");memcpy(out+at,age_text,(size_t)age_length);at+=(size_t)age_length;}
    if (secure) {COOKIE_APPEND("; Secure");}
    if (http_only) {COOKIE_APPEND("; HttpOnly");}
    if (sn) {COOKIE_APPEND("; SameSite=");memcpy(out+at,same_site,sn);at+=sn;}
#undef COOKIE_APPEND
    out[at]=0;return cm_host_return_string(result,out,at,error,capacity);
}

typedef struct web_status {int code;const char *reason;} web_status;
static const web_status statuses[] = {
    {100,"Continue"},{101,"Switching Protocols"},{102,"Processing"},{103,"Early Hints"},
    {200,"OK"},{201,"Created"},{202,"Accepted"},{203,"Non-Authoritative Information"},
    {204,"No Content"},{205,"Reset Content"},{206,"Partial Content"},{207,"Multi-Status"},
    {208,"Already Reported"},{226,"IM Used"},{300,"Multiple Choices"},{301,"Moved Permanently"},
    {302,"Found"},{303,"See Other"},{304,"Not Modified"},{305,"Use Proxy"},
    {307,"Temporary Redirect"},{308,"Permanent Redirect"},{400,"Bad Request"},{401,"Unauthorized"},
    {402,"Payment Required"},{403,"Forbidden"},{404,"Not Found"},{405,"Method Not Allowed"},
    {406,"Not Acceptable"},{407,"Proxy Authentication Required"},{408,"Request Timeout"},
    {409,"Conflict"},{410,"Gone"},{411,"Length Required"},{412,"Precondition Failed"},
    {413,"Content Too Large"},{414,"URI Too Long"},{415,"Unsupported Media Type"},
    {416,"Range Not Satisfiable"},{417,"Expectation Failed"},{418,"I'm a Teapot"},
    {421,"Misdirected Request"},{422,"Unprocessable Content"},{423,"Locked"},{424,"Failed Dependency"},
    {425,"Too Early"},{426,"Upgrade Required"},{428,"Precondition Required"},{429,"Too Many Requests"},
    {431,"Request Header Fields Too Large"},{451,"Unavailable For Legal Reasons"},
    {500,"Internal Server Error"},{501,"Not Implemented"},{502,"Bad Gateway"},{503,"Service Unavailable"},
    {504,"Gateway Timeout"},{505,"HTTP Version Not Supported"},{506,"Variant Also Negotiates"},
    {507,"Insufficient Storage"},{508,"Loop Detected"},{510,"Not Extended"},{511,"Network Authentication Required"}
};
typedef struct web_media {const char *extension,*type;} web_media;
static const web_media media_types[] = {
    {"html","text/html"},{"htm","text/html"},{"txt","text/plain"},{"css","text/css"},
    {"csv","text/csv"},{"js","text/javascript"},{"mjs","text/javascript"},
    {"json","application/json"},{"map","application/json"},{"xml","application/xml"},
    {"pdf","application/pdf"},{"jpg","image/jpeg"},{"jpeg","image/jpeg"},{"png","image/png"},
    {"gif","image/gif"},{"webp","image/webp"},{"avif","image/avif"},{"svg","image/svg+xml"},
    {"ico","image/vnd.microsoft.icon"},{"woff","font/woff"},{"woff2","font/woff2"},
    {"ttf","font/ttf"},{"otf","font/otf"},{"wasm","application/wasm"},
    {"zip","application/zip"},{"gz","application/gzip"},{"xz","application/x-xz"},
    {"tar","application/x-tar"},{"mp3","audio/mpeg"},{"mp4","video/mp4"},
    {"webm","video/webm"},{"ogg","audio/ogg"},{"wav","audio/wav"}
};

static int web_dispatch(cm_host_context *context, const char *operation,
                        cm_host_value *arguments, cm_host_value *result,
                        char *error, size_t capacity) {
    const char *text;
    size_t n,i,dot;
    if (!strcmp(operation,"url_encode")) return codec(arguments,0,0,result,error,capacity);
    if (!strcmp(operation,"url_decode")) return codec(arguments,0,1,result,error,capacity);
    if (!strcmp(operation,"form_encode")) return codec(arguments,1,0,result,error,capacity);
    if (!strcmp(operation,"form_decode")) return codec(arguments,1,1,result,error,capacity);
    if (!strcmp(operation,"html_text")) return html_escape(arguments,0,result,error,capacity);
    if (!strcmp(operation,"html_attribute")) return html_escape(arguments,1,result,error,capacity);
    if (!strncmp(operation,"query_",6)) return fields_call(context,operation+6,0,arguments,result,error,capacity);
    if (!strncmp(operation,"headers_",8)) return fields_call(context,operation+8,1,arguments,result,error,capacity);
    if (!strcmp(operation,"header_name_valid") || !strcmp(operation,"header_value_valid")) {
        if (!text_argument(arguments,&text,&n,error,capacity)) return 0;
        return integer_result(result,!strcmp(operation,"header_name_valid")?token_name(text,n):header_value(text,n));
    }
    if (!strcmp(operation,"cookie_build")) return cookie_build(arguments,result,error,capacity);
    if (!strcmp(operation,"status_reason") || !strcmp(operation,"status_class")) {
        int64_t code=arguments[0].integer;
        if (code<100 || code>599) return cm_host_fail(error,capacity,"web HTTP status must be in 100..599");
        if (!strcmp(operation,"status_class")) return integer_result(result,code/100);
        for (i=0;i<sizeof(statuses)/sizeof(statuses[0]);++i)
            if (statuses[i].code==code) return cm_host_return_string(result,statuses[i].reason,strlen(statuses[i].reason),error,capacity);
        return cm_host_return_string(result,NULL,0,error,capacity);
    }
    if (!strcmp(operation,"mime_type")) {
        if (!text_argument(arguments,&text,&n,error,capacity)) return 0;
        dot=n;
        for (i=0;i<n;++i) {
            if (text[i]=='/' || text[i]=='\\') dot=n;
            else if (text[i]=='.') dot=i;
        }
        if (dot<n && dot+1<n) {
            for (i=0;i<sizeof(media_types)/sizeof(media_types[0]);++i)
                if (ascii_equal(text+dot+1,n-dot-1,media_types[i].extension,strlen(media_types[i].extension)))
                    return cm_host_return_string(result,media_types[i].type,strlen(media_types[i].type),error,capacity);
        }
        return cm_host_return_string(result,"application/octet-stream",24,error,capacity);
    }
    return cm_host_fail(error,capacity,"unsupported managed web operation");
}

int cm_web_call(cm_host_context *context, const char *operation, cm_host_value *arguments,
                cm_host_value *result, char *error, size_t capacity) {
    int ok;
    if (!context || !operation || !result)
        return cm_host_fail(error,capacity,"invalid managed web call");
    ok=web_dispatch(context,operation,arguments,result,error,capacity);
    cm_host_set_error(context,ok?0:EINVAL);
    return ok;
}
