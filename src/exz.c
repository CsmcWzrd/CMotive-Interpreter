/* CMotive interpreted archive v2. Boost Software License 1.0.
 * This codec does not extract archive paths or execute its contents. */
#define _POSIX_C_SOURCE 200809L
#include "exz.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <errno.h>
#include <limits.h>
#include <fcntl.h>
#include <sys/stat.h>
#ifdef _WIN32
# include <windows.h>
# include <io.h>
#else
# include <unistd.h>
# include <sys/stat.h>
#endif

/* Only opaque-pointer, stable buffer APIs are needed. A full development
 * header is preferred; the optional shim below is for the supplied Linux
 * environment which has liblzma.so.5 without development headers.
 * Function signatures and enum values verified against the official API:
 * https://tukaani.org/xz/liblzma-api/container_8h.html
 * https://tukaani.org/xz/liblzma-api/base_8h.html
 * No liblzma implementation is copied or relicensed here. */
#if defined(CM_EXZ_LZMA_ABI_SHIM)
typedef enum { CM_LZMA_OK = 0, CM_LZMA_LAST_ENUM = 108 } cm_lzma_ret;
typedef enum { CM_LZMA_CHECK_CRC64 = 4 } cm_lzma_check;
typedef struct cm_lzma_allocator cm_lzma_allocator;
extern size_t lzma_stream_buffer_bound(size_t);
extern cm_lzma_ret lzma_easy_buffer_encode(uint32_t, cm_lzma_check,
    const cm_lzma_allocator *, const uint8_t *, size_t, uint8_t *, size_t *, size_t);
extern cm_lzma_ret lzma_stream_buffer_decode(uint64_t *, uint32_t,
    const cm_lzma_allocator *, const uint8_t *, size_t *, size_t,
    uint8_t *, size_t *, size_t);
# define LZMA_OK CM_LZMA_OK
# define LZMA_CHECK_CRC64 CM_LZMA_CHECK_CRC64
#else
# include <lzma.h>
#endif

#define BLOCK CM_EXZ_ALIGNMENT
#define MAX_COMPRESSED (CM_EXZ_MAX_RAW + 1024u * 1024u)
#define NAME_LIMIT 240u
#define RAW_FIXED 96u
#define ENTRY_FIXED 104u
static const unsigned char exz_magic[8] = {'C','M','E','X','Z','0','0','2'};
static const unsigned char xz_magic[6] = {0xFD,'7','z','X','Z',0};
static const unsigned char pbc_magic[8] = {0xFE,'P','B','C',13,10,26,10};

static int fail(char *err, size_t cap, const char *fmt, ...) {
    va_list ap;
    if (err && cap) {
        va_start(ap, fmt); vsnprintf(err, cap, fmt, ap); va_end(ap);
        err[cap-1] = 0;
    }
    return -1;
}
static uint32_t rd32(const unsigned char *p) {
    return (uint32_t)p[0] | (uint32_t)p[1]<<8 | (uint32_t)p[2]<<16 | (uint32_t)p[3]<<24;
}
static uint64_t rd64(const unsigned char *p) {
    return (uint64_t)rd32(p) | (uint64_t)rd32(p+4)<<32;
}
static void wr32(unsigned char *p, uint32_t v) {
    unsigned i; for (i=0;i<4;i++) p[i]=(unsigned char)(v>>(8*i));
}
static void wr64(unsigned char *p, uint64_t v) {
    unsigned i; for (i=0;i<8;i++) p[i]=(unsigned char)(v>>(8*i));
}
static size_t aligned(size_t n) { return (n + BLOCK-1) & ~(size_t)(BLOCK-1); }
static int zeros(const unsigned char *p, size_t n) {
    size_t i; for (i=0;i<n;i++) if (p[i]) return 0; return 1;
}
static int suffix(const char *s, const char *end) {
    size_t a,b; if (!s) return 0; a=strlen(s); b=strlen(end);
    return a>=b && memcmp(s+a-b,end,b)==0;
}
static char *copystr(const char *s, size_t n) {
    char *p=(char *)malloc(n+1); if (!p) return NULL;
    memcpy(p,s,n); p[n]=0; return p;
}

/* Independent SHA-256 implementation, tested against the FIPS 180-4 vectors.
 * It is used for integrity, not authenticity or signing. */
typedef struct { uint32_t h[8]; uint64_t bytes; unsigned char tail[64]; size_t used; } Sha;
static uint32_t ror(uint32_t x,unsigned n) { return x>>n | x<<(32-n); }
static void sha_block(Sha *s,const unsigned char *p) {
    static const uint32_t k[64]={
      0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
      0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
      0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
      0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
      0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
      0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
      0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
      0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
    uint32_t w[64],a,b,c,d,e,f,g,h,t1,t2; unsigned i;
    for(i=0;i<16;i++) w[i]=(uint32_t)p[4*i]<<24 | (uint32_t)p[4*i+1]<<16 | (uint32_t)p[4*i+2]<<8 | p[4*i+3];
    for(i=16;i<64;i++) w[i]=w[i-16]+(ror(w[i-15],7)^ror(w[i-15],18)^(w[i-15]>>3))+w[i-7]+(ror(w[i-2],17)^ror(w[i-2],19)^(w[i-2]>>10));
    a=s->h[0]; b=s->h[1]; c=s->h[2]; d=s->h[3]; e=s->h[4]; f=s->h[5]; g=s->h[6]; h=s->h[7];
    for(i=0;i<64;i++) {
        t1=h+(ror(e,6)^ror(e,11)^ror(e,25))+((e&f)^(~e&g))+k[i]+w[i];
        t2=(ror(a,2)^ror(a,13)^ror(a,22))+((a&b)^(a&c)^(b&c));
        h=g; g=f; f=e; e=d+t1; d=c; c=b; b=a; a=t1+t2;
    }
    s->h[0]+=a; s->h[1]+=b; s->h[2]+=c; s->h[3]+=d;
    s->h[4]+=e; s->h[5]+=f; s->h[6]+=g; s->h[7]+=h;
}
void exz_sha256(const void *data,size_t size,unsigned char digest[32]) {
    Sha s={{0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19},0,{0},0};
    const unsigned char *p=(const unsigned char *)data; size_t n=size; unsigned i;
    s.bytes=(uint64_t)size;
    while(n>=64) { sha_block(&s,p); p+=64; n-=64; }
    if(n) memcpy(s.tail,p,n);
    s.used=n; s.tail[s.used++]=0x80;
    if(s.used>56) { memset(s.tail+s.used,0,64-s.used); sha_block(&s,s.tail); s.used=0; }
    memset(s.tail+s.used,0,56-s.used);
    for(i=0;i<8;i++) s.tail[63-i]=(unsigned char)((s.bytes*8)>>(8*i));
    sha_block(&s,s.tail);
    for(i=0;i<32;i++) digest[i]=(unsigned char)(s.h[i/4]>>(24-8*(i%4)));
}
void exz_sha256_hex(const void *data,size_t size,char hex[65]) {
    static const char digits[]="0123456789abcdef"; unsigned char d[32]; unsigned i;
    exz_sha256(data,size,d); for(i=0;i<32;i++) { hex[2*i]=digits[d[i]>>4]; hex[2*i+1]=digits[d[i]&15]; } hex[64]=0;
}

static int utf8(const unsigned char *s,size_t n) {
    size_t i=0; uint32_t c; unsigned need; unsigned char first;
    while(i<n) {
        c=s[i++]; if(c==0) return 0; if(c<0x80) continue;
        if(c>=0xC2 && c<=0xDF) { need=1; c&=31; }
        else if(c>=0xE0 && c<=0xEF) { need=2; c&=15; }
        else if(c>=0xF0 && c<=0xF4) { need=3; c&=7; }
        else return 0;
        first=s[i-1];
        if(n-i<need) return 0;
        if((first==0xE0 && s[i]<0xA0)||(first==0xED && s[i]>=0xA0)||
           (first==0xF0 && s[i]<0x90)||(first==0xF4 && s[i]>=0x90)) return 0;
        while(need--) { if((s[i]&0xC0)!=0x80) return 0; c=(c<<6)|(s[i++]&63); }
        if(c>0x10FFFF || (c>=0xD800 && c<=0xDFFF)) return 0;
    }
    return 1;
}
static int name_valid(const char *s,size_t n) {
    size_t i; if(!s||!n||n>NAME_LIMIT||s[0]=='.') return 0;
    for(i=0;i<n;i++) {
        unsigned char c=(unsigned char)s[i];
        if(!((c>='A'&&c<='Z')||(c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='_'||c=='-'||c=='.')) return 0;
    }
    return suffix(s,".EXZCMOT")||suffix(s,".LIBCMOT");
}
static int pbc_valid(const unsigned char *p,size_t n) {
    return n>=18 && !memcmp(p,pbc_magic,8) && (p[8]==4||p[8]==8) && p[9]<=1 && p[10]<=2
        && p[11]==8 && p[12]==2 && p[14]==13 && p[15]==1 && !p[16] && !p[17];
}
static int entry_cmp(const void *a,const void *b) {
    return strcmp((*(const CmExzEntry * const *)a)->name,(*(const CmExzEntry * const *)b)->name);
}
void exz_free(CmExzArchive *a) {
    size_t i; if(!a) return;
    for(i=0;i<a->count;i++) { free(a->entries[i].name); free(a->entries[i].data); free(a->entries[i].interface_text); }
    free(a->entries); memset(a,0,sizeof(*a));
}
int exz_require_executable(const CmExzArchive *a,char *err,size_t cap) {
    size_t i,m=0;
    if(!a || !a->entries || !a->count || a->count>CM_EXZ_MAX_ENTRIES) return fail(err,cap,"invalid EXZ archive");
    if(a->kind==CM_EXZ_LIBRARY) return fail(err,cap,"WARNING: interpreted libraries cannot be executed directly");
    if(a->kind!=CM_EXZ_EXECUTABLE) return fail(err,cap,"unknown EXZ archive kind");
    for(i=0;i<a->count;i++) if(suffix(a->entries[i].name,".EXZCMOT")) m++;
    return m==1?0:fail(err,cap,"executable archive requires exactly one .EXZCMOT entry");
}

int exz_encode(const CmExzArchive *a,unsigned char **out,size_t *out_size,char *err,size_t cap) {
    const CmExzEntry *order[CM_EXZ_MAX_ENTRIES];
    size_t i,n,m,total=BLOCK,pos,mem,packed=0,mains=0; unsigned char *raw=NULL,*encoded=NULL;
    if(out) *out=NULL;
    if(out_size) *out_size=0;
    if(!out||!out_size||!a||!a->entries||!a->count||a->count>CM_EXZ_MAX_ENTRIES)
        return fail(err,cap,"invalid EXZ entry count");
    if(a->kind!=CM_EXZ_LIBRARY && a->kind!=CM_EXZ_EXECUTABLE) return fail(err,cap,"unknown EXZ archive kind");
    for(i=0;i<a->count;i++) {
        const CmExzEntry *e=&a->entries[i];
        if(!e->name||!name_valid(e->name,strlen(e->name))) return fail(err,cap,"invalid EXZ member name");
        if(!e->data||!e->size||e->size>CM_EXZ_MAX_RAW||!pbc_valid(e->data,e->size)) return fail(err,cap,"member %s is not supported Parrot bytecode",e->name);
        m=e->interface_text?strlen(e->interface_text):0;
        if(m>CM_EXZ_MAX_INTERFACE || !utf8((const unsigned char *)(e->interface_text?e->interface_text:""),m)) return fail(err,cap,"invalid interface metadata for %s",e->name);
        n=BLOCK+aligned(m)+aligned(e->size);
        if(n>CM_EXZ_MAX_RAW-total) return fail(err,cap,"EXZ uncompressed size limit exceeded");
        total+=n; order[i]=e; if(suffix(e->name,".EXZCMOT")) mains++;
    }
    if((a->kind==CM_EXZ_EXECUTABLE && mains!=1)||(a->kind==CM_EXZ_LIBRARY && mains!=0)) return fail(err,cap,"archive kind and .EXZCMOT entry count disagree");
    qsort(order,a->count,sizeof(order[0]),entry_cmp);
    for(i=1;i<a->count;i++) if(!strcmp(order[i-1]->name,order[i]->name)) return fail(err,cap,"duplicate EXZ member %s",order[i]->name);
    raw=(unsigned char *)calloc(1,total); if(!raw) return fail(err,cap,"out of memory encoding EXZ");
    memcpy(raw,exz_magic,8); wr32(raw+8,2); wr32(raw+12,(uint32_t)a->kind); wr32(raw+16,(uint32_t)a->count);
    wr32(raw+20,BLOCK); wr64(raw+24,total); memcpy(raw+32,CM_EXZ_ENGINE,strlen(CM_EXZ_ENGINE));
    pos=BLOCK;
    for(i=0;i<a->count;i++) {
        const CmExzEntry *e=order[i]; unsigned char *h=raw+pos; n=strlen(e->name); m=e->interface_text?strlen(e->interface_text):0;
        wr32(h,suffix(e->name,".EXZCMOT")?1:2); wr32(h+4,(uint32_t)n); wr64(h+8,e->size); wr64(h+16,m);
        wr64(h+24,aligned(e->size)); wr64(h+32,aligned(m));
        exz_sha256(e->data,e->size,h+40); exz_sha256(e->interface_text?e->interface_text:"",m,h+72);
        memcpy(h+ENTRY_FIXED,e->name,n); pos+=BLOCK;
        if(m) memcpy(raw+pos,e->interface_text,m);
        pos+=aligned(m);
        memcpy(raw+pos,e->data,e->size); pos+=aligned(e->size);
    }
    exz_sha256(raw+BLOCK,total-BLOCK,raw+64);
    mem=lzma_stream_buffer_bound(total);
    if(mem>MAX_COMPRESSED || mem>SIZE_MAX-(BLOCK-1)) { free(raw); return fail(err,cap,"EXZ compression bound exceeded"); }
    mem=aligned(mem); encoded=(unsigned char *)calloc(1,mem);
    if(!encoded) { free(raw); return fail(err,cap,"out of memory compressing EXZ"); }
    if(lzma_easy_buffer_encode(6,LZMA_CHECK_CRC64,NULL,raw,total,encoded,&packed,mem)!=LZMA_OK) {
        free(raw); free(encoded); return fail(err,cap,"XZ compression failed");
    }
    free(raw); *out=encoded; *out_size=aligned(packed); return 0;
}

int exz_decode(const unsigned char *bytes,size_t size,CmExzArchive *a,char *err,size_t cap) {
    unsigned char *raw=NULL,digest[32],engine[32]={0}; size_t inpos=0,n=0,pos,i,count,mains=0;
    uint64_t memlimit=128u*1024u*1024u,v,ds,ms,dp,mp; int kind,ret=-1;
    if(!a) return fail(err,cap,"missing EXZ output structure");
    memset(a,0,sizeof(*a));
    if(!bytes||!size||size%BLOCK||size>MAX_COMPRESSED) return fail(err,cap,"invalid EXZ physical length (4096-byte alignment required)");
    if(size<12 || memcmp(bytes,xz_magic,6) || bytes[6]!=0 || bytes[7]!=4) return fail(err,cap,"expected one XZ CRC64 stream, not native code or another archive format");
    raw=(unsigned char *)malloc(CM_EXZ_MAX_RAW); if(!raw) return fail(err,cap,"out of memory decoding EXZ");
    if(lzma_stream_buffer_decode(&memlimit,0,NULL,bytes,&inpos,size,raw,&n,CM_EXZ_MAX_RAW)!=LZMA_OK) {
        fail(err,cap,"invalid, truncated, oversized or corrupt XZ stream"); goto done;
    }
    if(inpos>size||size-inpos>=BLOCK||(size-inpos)%4||!zeros(bytes+inpos,size-inpos)) {
        fail(err,cap,"invalid XZ trailing padding or concatenated stream"); goto done;
    }
    if(n>=8&&!memcmp(raw,"CMEXZ001",8)) { fail(err,cap,"EXZ v1 is obsolete; rebuild with CMotiveBCC for EXZ v2"); goto done; }
    if(n<BLOCK||n%BLOCK||memcmp(raw,exz_magic,8)||rd32(raw+8)!=2||rd32(raw+20)!=BLOCK||rd64(raw+24)!=n) {
        fail(err,cap,"invalid EXZ v2 header"); goto done;
    }
    kind=(int)rd32(raw+12); count=rd32(raw+16);
    if((kind!=1&&kind!=2)||!count||count>CM_EXZ_MAX_ENTRIES) { fail(err,cap,"invalid EXZ package kind or entry count"); goto done; }
    memcpy(engine,CM_EXZ_ENGINE,strlen(CM_EXZ_ENGINE));
    if(memcmp(raw+32,engine,32)||!zeros(raw+RAW_FIXED,BLOCK-RAW_FIXED)) { fail(err,cap,"unsupported EXZ engine ABI or nonzero reserved header"); goto done; }
    exz_sha256(raw+BLOCK,n-BLOCK,digest);
    if(memcmp(digest,raw+64,32)) { fail(err,cap,"EXZ directory integrity mismatch"); goto done; }
    a->entries=(CmExzEntry *)calloc(count,sizeof(CmExzEntry));
    if(!a->entries) { fail(err,cap,"out of memory allocating EXZ entries"); goto done; }
    a->kind=kind; a->count=count; pos=BLOCK;
    for(i=0;i<count;i++) {
        const unsigned char *h,*interface_bytes,*data; CmExzEntry *e=&a->entries[i]; size_t namelen;
        if(pos>n||n-pos<BLOCK) { fail(err,cap,"truncated EXZ entry header"); goto done; }
        h=raw+pos; v=rd32(h); namelen=rd32(h+4); ds=rd64(h+8); ms=rd64(h+16); dp=rd64(h+24); mp=rd64(h+32);
        if((v!=1&&v!=2)||!namelen||namelen>NAME_LIMIT||ds<18||ds>CM_EXZ_MAX_RAW||ms>CM_EXZ_MAX_INTERFACE||
            dp!=aligned((size_t)ds)||mp!=aligned((size_t)ms)||!zeros(h+ENTRY_FIXED+namelen,BLOCK-ENTRY_FIXED-namelen)) {
            fail(err,cap,"invalid EXZ entry metadata or padding"); goto done;
        }
        e->name=copystr((const char *)h+ENTRY_FIXED,namelen);
        if(!e->name) { fail(err,cap,"out of memory decoding entry name"); goto done; }
        if(strlen(e->name)!=namelen||!name_valid(e->name,namelen)||(v==1)!=suffix(e->name,".EXZCMOT")||
            (i && strcmp(a->entries[i-1].name,e->name)>=0)) { fail(err,cap,"invalid, duplicate, unordered or mismatched EXZ member name"); goto done; }
        if(v==1) mains++;
        pos+=BLOCK;
        if(mp>n-pos) { fail(err,cap,"truncated EXZ interface"); goto done; }
        interface_bytes=raw+pos; pos+=(size_t)mp;
        if(dp>n-pos) { fail(err,cap,"truncated EXZ bytecode member"); goto done; }
        data=raw+pos; pos+=(size_t)dp;
        if(!utf8(interface_bytes,(size_t)ms)||!zeros(interface_bytes+(size_t)ms,(size_t)(mp-ms))||
            !zeros(data+(size_t)ds,(size_t)(dp-ds))||!pbc_valid(data,(size_t)ds)) {
            fail(err,cap,"invalid UTF-8 metadata, bytecode header or member zero padding"); goto done;
        }
        exz_sha256(interface_bytes,(size_t)ms,digest); if(memcmp(digest,h+72,32)) { fail(err,cap,"EXZ interface SHA-256 mismatch"); goto done; }
        exz_sha256(data,(size_t)ds,digest); if(memcmp(digest,h+40,32)) { fail(err,cap,"EXZ bytecode SHA-256 mismatch"); goto done; }
        e->interface_text=copystr((const char *)interface_bytes,(size_t)ms); e->data=(unsigned char *)malloc((size_t)ds);
        if(!e->interface_text||!e->data) { fail(err,cap,"out of memory decoding EXZ entry"); goto done; }
        e->size=(size_t)ds; memcpy(e->data,data,e->size);
    }
    if(pos!=n||(kind==1&&mains!=1)||(kind==2&&mains!=0)) { fail(err,cap,"EXZ trailing content or entry-point count mismatch"); goto done; }
    ret=0;
done:
    free(raw); if(ret) exz_free(a); return ret;
}

int exz_read(const char *path,CmExzArchive *a,char *err,size_t cap) {
    FILE *f; long length; unsigned char *buf; size_t got; int result,fd;
    if(!a) return fail(err,cap,"missing EXZ output structure");
    memset(a,0,sizeof(*a));
    if(!path||!suffix(path,".exz")) return fail(err,cap,"input must have .exz extension");
#ifdef _WIN32
    {
        struct _stat64 st;
        fd=_open(path,_O_RDONLY|_O_BINARY|_O_NOINHERIT);
        if(fd<0) return fail(err,cap,"cannot open %s: %s",path,strerror(errno));
        if(_fstat64(fd,&st)||(st.st_mode&_S_IFMT)!=_S_IFREG) {
            _close(fd); return fail(err,cap,"EXZ input must be a regular file");
        }
        f=_fdopen(fd,"rb"); if(!f) _close(fd);
    }
#else
    {
        struct stat st;
        fd=open(path,O_RDONLY|O_NONBLOCK);
        if(fd<0) return fail(err,cap,"cannot open %s: %s",path,strerror(errno));
        if(fstat(fd,&st)||!S_ISREG(st.st_mode)) {
            close(fd); return fail(err,cap,"EXZ input must be a regular file");
        }
        (void)fcntl(fd,F_SETFD,FD_CLOEXEC);
        f=fdopen(fd,"rb"); if(!f) close(fd);
    }
#endif
    if(!f) return fail(err,cap,"cannot read %s: %s",path,strerror(errno));
    if(fseek(f,0,SEEK_END)|| (length=ftell(f))<0 || length==0 || (unsigned long)length>MAX_COMPRESSED || length%BLOCK || fseek(f,0,SEEK_SET)) {
        fclose(f); return fail(err,cap,"invalid or oversized EXZ file");
    }
    buf=(unsigned char *)malloc((size_t)length);
    if(!buf) { fclose(f); return fail(err,cap,"out of memory reading EXZ"); }
    got=fread(buf,1,(size_t)length,f);
    if(got!=(size_t)length || fgetc(f)!=EOF || ferror(f)) { free(buf); fclose(f); return fail(err,cap,"EXZ read failed or file changed during read"); }
    fclose(f); result=exz_decode(buf,got,a,err,cap); free(buf); return result;
}
int exz_write(const char *path,const CmExzArchive *a,char *err,size_t cap) {
    unsigned char *bytes=NULL; size_t size=0,plen; char *temp=NULL; FILE *f=NULL; int fd=-1,ret=-1;
    if(!path||!suffix(path,".exz")) return fail(err,cap,"output must have .exz extension");
    if(exz_encode(a,&bytes,&size,err,cap)) return -1;
    plen=strlen(path); if(plen>SIZE_MAX-20) { free(bytes); return fail(err,cap,"output path too long"); }
    temp=(char *)malloc(plen+20); if(!temp) { free(bytes); return fail(err,cap,"out of memory creating output"); }
    memcpy(temp,path,plen); memcpy(temp+plen,".tmp-XXXXXX",12);
#ifdef _WIN32
    if(_mktemp_s(temp,plen+20)!=0 || (f=fopen(temp,"wbx"))==NULL) { fail(err,cap,"cannot create temporary EXZ output: %s",strerror(errno)); goto done; }
#else
    fd=mkstemp(temp); if(fd<0) { fail(err,cap,"cannot create temporary EXZ output: %s",strerror(errno)); goto done; }
    f=fdopen(fd,"wb"); if(!f) { close(fd); fd=-1; fail(err,cap,"cannot open temporary EXZ output"); goto done; }
#endif
    if(fwrite(bytes,1,size,f)!=size || fflush(f)) { fail(err,cap,"failed writing EXZ output"); goto done; }
#ifdef _WIN32
    if(_commit(_fileno(f))) { fail(err,cap,"failed syncing EXZ output"); goto done; }
#else
    if(fsync(fd)) { fail(err,cap,"failed syncing EXZ output"); goto done; }
#endif
    if(fclose(f)) { f=NULL; fail(err,cap,"failed closing EXZ output"); goto done; } f=NULL;
#ifdef _WIN32
    if(!MoveFileExA(temp,path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)) { fail(err,cap,"failed replacing EXZ output"); goto done; }
#else
    if(rename(temp,path)) { fail(err,cap,"failed replacing EXZ output: %s",strerror(errno)); goto done; }
#endif
    ret=0;
done:
    if(f) fclose(f);
    if(ret && temp) remove(temp);
    free(temp); free(bytes); return ret;
}
