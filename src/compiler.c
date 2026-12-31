/* CMotive interpreter compiler. Boost Software License 1.0.
* Declaration and token model follows the CMotive 0.3.0 MIT-licensed seed
* frontend; this implementation independently lowers to Parrot PIR and never
* emits, links, or executes native CMotive code.
*/
#include "compiler.h"
#include "host_services.h"
#include "extended80_parse.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <stdint.h>
#include <inttypes.h>
#include <ctype.h>
#include <errno.h>
#include <setjmp.h>
#include <math.h>
typedef struct HostIntrinsic {
    const char *name,*arguments;
    char result;
} HostIntrinsic;
#define CM_HOST_OP(name,args,result) {name,args,result},
static const HostIntrinsic host_intrinsics[]={
#include "host_intrinsics.def"
};
#undef CM_HOST_OP
static const HostIntrinsic *host_intrinsic(const char*name) {
    size_t i;
    for(i=0;i<sizeof(host_intrinsics)/sizeof(host_intrinsics[0]);i++)
        if(!strcmp(host_intrinsics[i].name,name))return &host_intrinsics[i];
    return NULL;
}

#define CM_LIMIT_TOKENS 1000000
#define CM_LIMIT_DEPTH 256
#define CM_LIMIT_DECL 8192
#define CM_LIMIT_PARAMS 128
#define CM_LIMIT_OUTPUT (64u*1024u*1024u)
typedef struct Arena {
    void *p;
    struct Arena *next;
} Arena;

typedef struct Buf {
    char *s;
    size_t n, cap;
} Buf;

typedef struct Tok {
    char *s;
    int kind, line, col;
} Tok;

typedef struct Type {
    char *base;
    int ptr, bits, uns, num;
    long count;
    unsigned quals;
    int enum_id, function_id,storage;
} Type;

typedef struct Param {
    char *name;
    Type t;
    int init, end;
} Param;

typedef struct Field {
    char *name;
    Type t;
    int init, end;
    char *owner, *pkg;
    int access,blocked;
} Field;

typedef struct Cls {
    char *name, *pkg, *base, *sym;
    Field *fields;
    int nf, external,public_data,generated,dynamic,noncopyable;
} Cls;

typedef struct Func {
    char *name, *pkg, *owner, *sym;
    Type ret;
    Param *params;
    int np, required, body, end, external, ctor, dtor, access;
    int virtual_method, pure;
    char *slot,*operation,*hit_sender;
    uint64_t hit_id;
} Func;

typedef struct Global {
    char *name, *pkg, *sym;
    Type t;
    int init, end, external;
} Global;

typedef struct EnumDecl {
    char *name,*pkg;
    int first,count,external;
} EnumDecl;
typedef struct EnumValue {
    char *name;
    int enumeration;
    int64_t value;
} EnumValue;

typedef struct TemplateDecl {
    char *name,*pkg;
    char **parameters;
    int np,external,is_class;
    Tok *body;int count;
} TemplateDecl;
typedef struct TemplateInstance {
    char *key,*name;
    int declaration;
} TemplateInstance;

typedef struct Ctx {
    Arena *arena;
    size_t allocated;
    jmp_buf jump;
    char *error;
    size_t error_n;
    const char *file;
    Tok *t;
    int nt, pos, depth;
    Cls *cls;
    int nc;
    Func *func;
    int nf;
    Func *callbacks; int ncallbacks;
    Global *globals;
    int ng;
    EnumDecl *enums; int nenums;
    EnumValue *enum_values; int nenum_values;
    TemplateDecl *templates;int ntemplates;
    TemplateInstance *instances;int ninstances;
    unsigned char *template_skip;
    int *directive_end;
    int template_import_boundary;
    char *pkg, *helper;
    int importing;
    Buf out, iface;
    char **exports, **imports;
    int ne, ni;
} Ctx;

typedef struct Var {
    char *name, *cell;
    Type t;
    int scope, cleanup;
} Var;

typedef struct Emit {
    Ctx *c;
    Func *f;
    Cls *cls;
    int pos, end, reg[4], label, scope, depth;
    Var *vars;
    int nv,vcap;
    char *self,*cleanup_stack,*caught,*temporary_stack;
    int temporary_used;
    int try_scopes[CM_LIMIT_DEPTH],tries;
    int br[CM_LIMIT_DEPTH], co[CM_LIMIT_DEPTH], loop_scope[CM_LIMIT_DEPTH], loops;
    Buf code;
} Emit;

typedef struct Expr {
    Type t;
    char *r, *cell, *index, *name, *self,*ownership;
    int lv, zero, fresh, initializing,stream;
} Expr;

static _Noreturn void fail(Ctx *c, const Tok *t, const char *fmt, ...) {
    va_list ap;
    size_t n=0;
    if (c->error_n) {
        int k=snprintf(c->error, c->error_n, "%s:%d:%d: ", c->file?c->file:"<source>", t?t->line:1, t?t->col:1);
        if (k>0)n=(size_t)k<c->error_n?(size_t)k:c->error_n-1;
        va_start(ap, fmt);
        vsnprintf(c->error+n, c->error_n-n, fmt, ap);
        va_end(ap);
    }
    longjmp(c->jump, 1);
}

static void *alloc(Ctx *c, size_t n) {
    void *p;
    Arena *a;
    if (n>CM_LIMIT_OUTPUT||c->allocated>256u*1024u*1024u-n)fail(c, NULL, "compiler allocation limit exceeded");
    c->allocated+=n;
    p=calloc(n?n:1, 1);
    a=malloc(sizeof(*a));
    if (!p||!a) {
        free(p);
        free(a);
        fail(c, NULL, "out of memory");
    }
    a->p=p;
    a->next=c->arena;
    c->arena=a;
    return p;
}

static char *strn(Ctx *c, const char *s, size_t n) {
    char*p=alloc(c, n+1);
    memcpy(p, s, n);
    return p;
}

static char *str(Ctx*c, const char*s) {
    return strn(c, s, strlen(s));
}

static char *fmt(Ctx*c, const char*f, ...) {
    va_list a;
    int n;
    char*s;
    if (!f)fail(c, NULL, "missing format string");
    va_start(a, f);
    n=vsnprintf(NULL, 0, f, a);
    va_end(a);
    if (n<0)fail(c, NULL, "format error");
    s=alloc(c, (size_t)n+1);
    va_start(a, f);
    vsnprintf(s, (size_t)n+1, f, a);
    va_end(a);
    return s;
}

static void append(Ctx*c, Buf*b, const char*s) {
    size_t n=strlen(s);
    if (n+b->n+1>CM_LIMIT_OUTPUT)fail(c, NULL, "generated code size limit exceeded");
    if (n+b->n+1>b->cap) {
        size_t cap=b->cap?b->cap*2:4096;
        char*p;
        while (cap<n+b->n+1)cap*=2;
        p=alloc(c, cap);
        if (b->n)memcpy(p, b->s, b->n);
        b->s=p;
        b->cap=cap;
    }
    memcpy(b->s+b->n, s, n+1);
    b->n+=n;
}

static void out(Emit*e, const char*f, ...) {
    va_list a;
    int n;
    char*s;
    if (!f)fail(e->c, NULL, "missing format string");
    va_start(a, f);
    n=vsnprintf(NULL, 0, f, a);
    va_end(a);
    if (n<0)fail(e->c, NULL, "format error");
    s=alloc(e->c, (size_t)n+1);
    va_start(a, f);
    vsnprintf(s, (size_t)n+1, f, a);
    va_end(a);
    append(e->c, &e->code, s);
}

static int eq(const char*a, const char*b) {
    return strcmp(a?a:"", b?b:"")==0;
}

static int ident(const char*s) {
    return isalpha((unsigned char)s[0])||s[0]=='_';
}

static Type ti(int bits, int uns) {
    Type t= {
        "I32", 0, 0, 0, 0, 0, 0, 0, 0, 0
    };
    t.bits=bits;
    t.uns=uns;
    return t;
}

static Type tv(void) {
    Type t= {
        "Void", 0, 0, 0, 0, 0, 0, 0, 0, 0
    };
    return t;
}

static int isvoid(Type t) {
    return !t.ptr&&!t.count&&!t.bits&&!t.num&&eq(t.base, "Void");
}

static int isp(Type t) {
    return t.ptr||t.count||(!t.bits&&!t.num&&!isvoid(t));
}

static int issame(Type a, Type b) {
    return a.ptr==b.ptr&&a.count==b.count&&a.bits==b.bits&&a.uns==b.uns&&a.num==b.num&&a.enum_id==b.enum_id&&a.function_id==b.function_id&&a.quals==b.quals&&((a.bits||a.num)||eq(a.base, b.base));
}

static const char*rt(Type t) {
    return isp(t)||t.num==3?"pmc":t.num?"num":"int";
}

static char *reg(Emit*e, Type t) {
    int k=isp(t)||t.num==3?2:t.num?1:0;
    return fmt(e->c, "$%c%d", k==2?'P':k==1?'N':'I', e->reg[k]++);
}

static int label(Emit*e) {
    return ++e->label;
}

static char *quote(Ctx*c, const char*s) {
    Buf b= {
        0
    };
    const unsigned char*p=(const unsigned char*)s;
    append(c, &b, "\"");
    for (; *p; p++) {
        char z[8];
        if (*p=='"')append(c, &b, "\\\"");
        else if (*p=='\\')append(c, &b, "\\\\");
        else if (*p=='\n')append(c, &b, "\\n");
        else if (*p=='\r')append(c, &b, "\\r");
        else if (*p=='\t')append(c, &b, "\\t");
        else if (*p<32||*p>=127) {
            snprintf(z, sizeof z, "\\x%02x", *p);
            append(c, &b, z);
        }
        else {
            z[0]=(char)*p;
            z[1]=0;
            append(c, &b, z);
        }
    }
    append(c, &b, "\"");
    return b.s;
}

static char *mangle(Ctx*c, const char*pkg, const char*owner, const char*name) {
    char*s=fmt(c, "CM_%s%s%s%s%s", pkg?pkg:"", pkg&&*pkg?"__":"", owner?owner:"", owner&&*owner?"__":"", name);
    char*p;
    for (p=s; *p; p++)if (*p==':')*p='_';
    return s;
}

static void symbol(Ctx*c, int imported, const char*s) {
    char***v=imported?&c->imports:&c->exports;
    int*n=imported?&c->ni:&c->ne;
    int i;
    for (i=0; i<*n; i++)if (eq((*v)[i], s))return;
    if (*n>=CM_LIMIT_DECL*4)fail(c, NULL, "symbol limit");
    (*v)[(*n)++]=str(c, s);
}

static void token(Ctx*c, Tok*v, int*n, const char*s, size_t len, int kind, int line, int col) {
    if (*n>=CM_LIMIT_TOKENS)fail(c, NULL, "token limit");
    v[*n].s=strn(c, s, len);
    v[*n].kind=kind;
    v[*n].line=line;
    v[*n].col=col;
    (*n)++;
}

static void lex(Ctx*c, const char*s) {
    const char*p=s;
    int line=1, col=1, n=0;
    Tok*v=alloc(c, (CM_LIMIT_TOKENS+1u)*sizeof(Tok));
    static const char*ops[]= {
        ">>>=", "<<<=", ">>>", "<<<", ">>=", "<<=", "==", "!=", "<=", ">=", "->", "::", "++", "--", "&&", "||", "<<", ">>", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", NULL
    };
    while (*p) {
        const char*b=p;
        int l=line, k=col, i;
        if (isspace((unsigned char)*p)) {
            if (*p=='\n') {
                line++;
                col=1;
            }
            else col++;
            p++;
            continue;
        }
        if (p[0]=='/'&&p[1]=='/') {
            while (*p&&*p!='\n') {
                p++;
                col++;
            }
            continue;
        }
        if (p[0]=='/'&&p[1]=='*') {
            p+=2;
            col+=2;
            while (*p&&!(p[0]=='*'&&p[1]=='/')) {
                if (*p++=='\n') {
                    line++;
                    col=1;
                }
                else col++;
            }
            if (!*p)fail(c, NULL, "unterminated block comment");
            p+=2;
            col+=2;
            continue;
        }
        if (ident(p)) {
            p++;
            while (isalnum((unsigned char)*p)||*p=='_')p++;
            token(c, v, &n, b, (size_t)(p-b), 1, l, k);
            col+=(int)(p-b);
            continue;
        }
        if (isdigit((unsigned char)*p)) {
            int hexadecimal=p[0]=='0'&&(p[1]=='x'||p[1]=='X');
            p++;
            while (isalnum((unsigned char)*p)||*p=='.'||*p=='_'||((*p=='+'||*p=='-')&&
                (hexadecimal?(p[-1]=='p'||p[-1]=='P'):(p[-1]=='e'||p[-1]=='E'))))p++;
            token(c, v, &n, b, (size_t)(p-b), 2, l, k);
            col+=(int)(p-b);
            continue;
        }
        if (*p=='"'||*p=='\'') {
            char q=*p++;
            while (*p&&*p!=q) {
                if (*p=='\n'||*p=='\r')fail(c, NULL, "newline in quoted literal");
                if (*p=='\\'&&p[1])p+=2;
                else p++;
            }
            if (!*p)fail(c, NULL, "unterminated literal");
            p++;
            token(c, v, &n, b, (size_t)(p-b), q=='"'?3:4, l, k);
            col+=(int)(p-b);
            continue;
        }
        for (i=0; ops[i]; i++)if (!strncmp(p, ops[i], strlen(ops[i])))break;
        if (ops[i]) {
            size_t z=strlen(ops[i]);
            token(c, v, &n, p, z, 5, l, k);
            p+=z;
            col+=(int)z;
        }
        else {
            if (!strchr("{}[]();,.:+-*/%<>=!~&|^?@$", *p))fail(c, NULL, "unsupported character 0x%02x", (unsigned char)*p);
            token(c, v, &n, p++, 1, 5, l, k);
            col++;
        }
    }
    token(c, v, &n, "", 0, 0, line, col);
    c->t=v;
    c->nt=n;
    c->pos=0;
}

static Tok *at(Ctx*c, int p) {
    if (p<0||p>=c->nt)return &c->t[c->nt-1];
    return &c->t[p];
}

static int accept(Ctx*c, const char*s) {
    if (eq(at(c, c->pos)->s, s)) {
        c->pos++;
        return 1;
    }
    return 0;
}

static void need(Ctx*c, const char*s) {
    if (!accept(c, s))fail(c, at(c, c->pos), "expected '%s', found '%s'", s, at(c, c->pos)->s);
}

static char *name(Ctx*c) {
    Tok*t=at(c, c->pos);
    if (t->kind!=1)fail(c, t, "expected identifier");
    c->pos++;
    return t->s;
}

static char *qname(Ctx*c) {
    char*n=name(c);
    while (accept(c, "::"))n=fmt(c, "%s::%s", n, name(c));
    return n;
}

static EnumDecl *find_enum(Ctx*c,const char*name,const char*pkg) {
    EnumDecl*found=NULL;
    int i;
    for(i=0;i<c->nenums;i++) {
        EnumDecl*d=&c->enums[i];
        size_t len=strlen(d->pkg);
        int qualified=!strncmp(name,d->pkg,len)&&name[len]==':'&&name[len+1]==':'&&eq(name+len+2,d->name);
        if(!eq(name,d->name)&&!qualified)continue;
        if(qualified||eq(pkg,d->pkg))return d;
        if(found)fail(c,NULL,"ambiguous Enum type '%s'",name);
        found=d;
    }
    return found;
}

static EnumValue *find_enum_value(Ctx*c,const char*name,const char*pkg) {
    EnumValue*found=NULL;
    int i;
    for(i=0;i<c->nenum_values;i++) {
        EnumValue*v=&c->enum_values[i];
        EnumDecl*d=&c->enums[v->enumeration];
        int match=eq(name,v->name)||eq(name,fmt(c,"%s::%s",d->name,v->name))||
            eq(name,fmt(c,"%s::%s::%s",d->pkg,d->name,v->name))||
            eq(name,fmt(c,"%s::%s",d->pkg,v->name));
        if(!match)continue;
        if(eq(pkg,d->pkg))return v;
        if(found)fail(c,NULL,"ambiguous Enum constant '%s'",name);
        found=v;
    }
    return found;
}

static char *decode_string(Ctx*c,Tok*t,size_t*len);
static uint64_t constant_expression(Ctx*c,int*pos,const char*pkg,int precedence,int depth,int active);

static Func *find_callback(Ctx*c,const char*name,const char*pkg) {
    Func*found=NULL;
    int i;
    for(i=0;i<c->ncallbacks;i++) {
        Func*f=&c->callbacks[i];
        size_t len=strlen(f->pkg);
        int qualified=!strncmp(name,f->pkg,len)&&name[len]==':'&&name[len+1]==':'&&eq(name+len+2,f->name);
        if(!eq(name,f->name)&&!qualified)continue;
        if(qualified||eq(pkg,f->pkg))return f;
        if(found)fail(c,NULL,"ambiguous Fptr type '%s'",name);
        found=f;
    }
    return found;
}

static Type base_type(Ctx*c, char*n) {
    Type t= {
        0
    };
    t.base=n;
    if (eq(n, "I8")||eq(n, "Char")) {
        t.bits=8;
    }
    else if (eq(n, "U8")||eq(n, "Uchar")) {
        t.bits=8;
        t.uns=1;
    }
    else if (eq(n, "I16")||eq(n, "Int16"))t.bits=16;
    else if (eq(n, "U16")||eq(n, "Uint16")||eq(n, "Char16")) {
        t.bits=16;
        t.uns=1;
    }
    else if (eq(n, "I32")||eq(n, "Int32"))t.bits=32;
    else if (eq(n, "U32")||eq(n, "Uint32")||eq(n, "Char32")) {
        t.bits=32;
        t.uns=1;
    }
    else if (eq(n, "I64")||eq(n, "Int"))t.bits=64;
    else if (eq(n, "U64")||eq(n, "Uint")) {
        t.bits=64;
        t.uns=1;
    }
    else if (eq(n, "Boolean")||eq(n, "Bool")) {
        t.bits=1;
        t.uns=1;
    }
    else if (eq(n, "Double")) {
        t.num=1;
        t.bits=0;
    }
    else if (eq(n, "Float"))t.num=2;
    else if(eq(n,"Ldouble"))t.num=3;
    /* The archived frontend maps these opaque aliases to void*.  Keep a
       single managed type identity in overloads, templates and interfaces. */
    else if(eq(n,"Dynamic")||eq(n,"Type")){t.base="Void";t.ptr=1;}
    else if(find_callback(c,n,c->pkg))t.function_id=(int)(find_callback(c,n,c->pkg)-c->callbacks)+1;
    else if(find_enum(c,n,c->pkg)) {
        t.bits=32;t.enum_id=(int)(find_enum(c,n,c->pkg)-c->enums)+1;
    }
    else if (eq(n, "Const")||eq(n, "Volatile")||eq(n, "Tstore")||eq(n, "ThreadStore"))fail(c, at(c, c->pos), "unsupported type qualifier %s", n);
    return t;
}

static Type parse_type_mode(Ctx*c,int arrays) {
    int constant=0,storage=0;
    Type t;
    for(;;) {
        if(accept(c,"Const")){constant=1;continue;}
        if(accept(c,"Volatile"))continue;
        if(eq(at(c,c->pos)->s,"Tstore")||eq(at(c,c->pos)->s,"ThreadStore")||eq(at(c,c->pos)->s,"Global")) {
            int requested=eq(at(c,c->pos)->s,"Global")?1:2;
            if(storage&&storage!=requested)fail(c,at(c,c->pos),"conflicting storage qualifiers");
            storage=requested;c->pos++;continue;
        }
        break;
    }
    t=base_type(c,qname(c));t.storage=storage;
    t.quals=constant?1u:0u;
    while(eq(at(c,c->pos)->s,"Const")||eq(at(c,c->pos)->s,"Volatile")) {
        if(accept(c,"Const"))t.quals|=1u;else c->pos++;
    }
    while (accept(c, "*")) {
        if (++t.ptr>4)fail(c, at(c, c->pos), "pointer depth limit");
        while(eq(at(c,c->pos)->s,"Const")||eq(at(c,c->pos)->s,"Volatile")) {
            if(accept(c,"Const"))t.quals|=1u<<t.ptr;else c->pos++;
        }
    }
    if (eq(at(c, c->pos)->s, "*=")) {
        t.ptr++;
        at(c, c->pos)->s="=";
    }
    if (arrays&&accept(c, "[")) {
        uint64_t n;
        Tok*x=at(c,c->pos);
        n=constant_expression(c,&c->pos,c->pkg,1,0,1);
        if(n<1||n>1048576)fail(c,x,"array extent must be 1..1048576");
        need(c, "]");
        t.count=(long)n;
    }
    if (t.ptr>4)fail(c, at(c, c->pos), "pointer depth limit");
    return t;
}

static Type parse_type(Ctx*c) {return parse_type_mode(c,1);}

static int matching(Ctx*c, int p, const char*open, const char*close) {
    int d=0;
    for (; p<c->nt; p++) {
        if (eq(at(c, p)->s, open))d++;
        if (eq(at(c, p)->s, close)&&--d==0)return p;
        if (d>CM_LIMIT_DEPTH)fail(c, at(c, p), "nesting limit");
    }
    fail(c, at(c, p), "missing '%s'", close);
    return 0;
}

static int to_semi(Ctx*c, int p) {
    int b=0, k=0;
    for (; p<c->nt; p++) {
        char*s=at(c, p)->s;
        if (eq(s, "(")||eq(s, "["))b++;
        if (eq(s, ")")||eq(s, "]"))b--;
        if (eq(s, "{"))k++;
        if (eq(s, "}"))k--;
        if (!b&&!k&&eq(s, ";"))return p;
        if (b<0||k<0)break;
    }
    fail(c, at(c, p), "missing semicolon");
    return 0;
}

static Cls *find_class(Ctx*c, const char*base, const char*pkg) {
    int i;Cls*found=NULL;
    if(!base)return NULL;
    for(i=0;i<c->nc;i++)if(eq(base,c->cls[i].name)&&eq(pkg,c->cls[i].pkg))return &c->cls[i];
    for(i=0;i<c->nc;i++) {
        Cls*k=&c->cls[i];size_t len=strlen(k->pkg);
        int qualified=!strncmp(base,k->pkg,len)&&base[len]==':'&&base[len+1]==':'&&eq(base+len+2,k->name);
        if(!eq(base,k->name)&&!qualified)continue;
        if(qualified)return k;
        if(found)fail(c,NULL,"ambiguous class '%s'",base);
        found=k;
    }
    return found;
}

/* Canonical parameter encoding is part of interface ABI 4. Numeric aliases
 * share an identity; return types never distinguish overloads. */
static char *type_key(Ctx*c,Type t,const char*pkg);
static char *callback_base_key(Ctx*c,Func*f) {
    Buf signature={0};int j;
    append(c,&signature,fmt(c,"fn_%s_%d",type_key(c,f->ret,f->pkg),f->np));
    for(j=0;j<f->np;j++)append(c,&signature,fmt(c,"_%s",type_key(c,f->params[j].t,f->pkg)));
    return signature.s;
}

static char *type_key(Ctx*c, Type t, const char *pkg) {
    char *base;
    unsigned qualifiers=t.quals&((1u<<t.ptr)-1u);
    if(t.function_id) {
        base=callback_base_key(c,&c->callbacks[t.function_id-1]);
    }
    else if(t.enum_id) {
        EnumDecl*d=&c->enums[t.enum_id-1];
        base=fmt(c,"e%zu_%s_%s",strlen(d->pkg)+strlen(d->name)+2,d->pkg,d->name);
    }
    else if (t.bits)base=fmt(c, "%c%d", t.uns?'u':'i', t.bits);
    else if (t.num)base=str(c, t.num==2?"f32":t.num==3?"f80":"f64");
    else if (eq(t.base,"Void"))base=str(c,"v");
    else {
        Cls*k=find_class(c,t.base,pkg);
        base=k?fmt(c,"%s::%s",k->pkg,k->name):
            strstr(t.base,"::")?t.base:fmt(c,"%s::%s",pkg,t.base);
        base=fmt(c,"c%zu_%s",strlen(base),base);
    }
    return fmt(c,"%s_p%d_a%ld_q%u",base,t.ptr,t.count,qualifiers);
}

static char *function_signature(Ctx*c, Func*f, int owner) {
    Buf b={0};
    int j;
    append(c,&b,owner?mangle(c,f->pkg,*f->owner?f->owner:NULL,
        f->ctor?"__ctor":f->dtor?"__destroy":f->name):f->name);
    append(c,&b,fmt(c,"__%d",f->np));
    for(j=0;j<f->np;j++)append(c,&b,fmt(c,"_%s",type_key(c,f->params[j].t,f->pkg)));
    /* PIR identifiers are quoted, but export metadata is token-oriented. */
    for(j=0;b.s[j];j++)if(b.s[j]==':')b.s[j]='_';
    return b.s;
}

static int same_signature(Ctx*c, Func*a, Func*b) {
    int j;
    if(!eq(a->name,b->name)||a->np!=b->np||a->ctor!=b->ctor||a->dtor!=b->dtor)return 0;
    for(j=0;j<a->np;j++)if(!eq(type_key(c,a->params[j].t,a->pkg),
                                 type_key(c,b->params[j].t,b->pkg)))return 0;
    return 1;
}

static Func *find_func(Ctx*c, const char*n, const char*pkg, const char*owner, int np) {
    int i;
    Func*found=NULL;
    for(i=0;i<c->nf;i++) {
        Func*f=&c->func[i];
        if(!f->dtor&&eq(f->owner,owner)&&eq(f->pkg,pkg)&&eq(f->name,n)&&f->required<=np&&f->np>=np) {
            if(found)fail(c,NULL,"ambiguous function '%s' with %d arguments",n,np);
            found=f;
        }
    }
    return found;
}

static Field *find_field(Ctx*c, Cls*k, const char*n) {
    int i;
    for (i=0; i<k->nf; i++)if (eq(k->fields[i].name, n))return &k->fields[i];
    if (k->base&&*k->base) {
        Cls*b=find_class(c, k->base, k->pkg);
        if (b)return find_field(c, b, n);
    }
    return NULL;
}

static uint64_t value_layout(Ctx*c,Type type,const char*pkg,uint64_t*alignment,int depth) {
    uint64_t size=0,align=1,count=(uint64_t)type.count;int i;
    if(depth>CM_LIMIT_DEPTH)fail(c,NULL,"Sizeof layout depth limit");
    type.count=0;
    if(type.ptr||type.function_id){size=8;align=8;}
    else if(type.bits){size=(uint64_t)(type.bits+7)/8;align=size;}
    else if(type.num){size=type.num==2?4:type.num==3?16:8;align=size;}
    else {
        Cls*k=find_class(c,type.base,pkg);
        if(!k||isvoid(type))fail(c,NULL,"Sizeof requires a complete value type");
        if(*k->base) {
            Type base=base_type(c,k->base);size=value_layout(c,base,k->pkg,&align,depth+1);
        }
        for(i=0;i<k->nf;i++) {
            uint64_t field_alignment,field_size=value_layout(c,k->fields[i].t,k->pkg,&field_alignment,depth+1);
            if(field_alignment>align)align=field_alignment;
            if(size>UINT64_MAX-(field_alignment-1))fail(c,NULL,"Sizeof layout overflow");
            size=(size+field_alignment-1)&~(field_alignment-1);
            if(size>UINT64_MAX-field_size)fail(c,NULL,"Sizeof layout overflow");
            size+=field_size;
        }
        if(!size)size=1;
        if(size>UINT64_MAX-(align-1))fail(c,NULL,"Sizeof layout overflow");
        size=(size+align-1)&~(align-1);
    }
    if(count) {
        if(size>UINT64_MAX/count)fail(c,NULL,"Sizeof array layout overflow");
        size*=count;
    }
    *alignment=align;return size;
}

static int const_precedence(const char*s) {
    if(eq(s,"||"))return 1;
    if(eq(s,"&&"))return 2;
    if(eq(s,"|"))return 3;
    if(eq(s,"^"))return 4;
    if(eq(s,"&"))return 5;
    if(eq(s,"==")||eq(s,"!="))return 6;
    if(eq(s,"<")||eq(s,">")||eq(s,"<=")||eq(s,">="))return 7;
    if(eq(s,"<<")||eq(s,">>"))return 8;
    if(eq(s,"+")||eq(s,"-"))return 9;
    if(eq(s,"*")||eq(s,"/")||eq(s,"%"))return 10;
    return 0;
}

/* Integer suffixes select a CMotive width without depending on the host C long.
   This profile uses 64 bits for both L and LL, and 32/64 bits for bare U. */
static int parse_integer_literal(const char*text,uint64_t*value,Type*type) {
    char*end;const char*suffix;uint64_t number;int uns=0,wide=0,had_suffix;
    errno=0;number=strtoull(text,&end,0);
    if(errno||end==text)return 0;
    suffix=end;had_suffix=*suffix!=0;
    if(*suffix=='u'||*suffix=='U'){uns=1;suffix++;}
    if(*suffix=='l'||*suffix=='L') {
        char letter=*suffix++;wide=1;
        if(*suffix==letter)suffix++;
    }
    if(*suffix=='u'||*suffix=='U') {if(uns)return 0;uns=1;suffix++;}
    if(*suffix)return 0;
    if(wide&&!uns&&number>INT64_MAX&&text[0]!='0')return 0;
    *value=number;
    if(type) {
        if(!had_suffix)*type=ti(number<=INT32_MAX?32:64,number>INT64_MAX);
        else if(uns)*type=ti(wide||number>UINT32_MAX?64:32,1);
        else *type=ti(64,number>INT64_MAX);
    }
    return 1;
}

static uint64_t constant_expression(Ctx*c,int*pos,const char*pkg,int precedence,int depth,int active) {
    Tok*t=at(c,*pos);
    uint64_t value=0;
    if(depth>CM_LIMIT_DEPTH)fail(c,t,"constant expression depth limit");
    (*pos)++;
    if(t->kind==2) {
        if(!parse_integer_literal(t->s,&value,NULL))fail(c,t,"valid non-overflowing integer constant required");
    }
    else if(t->kind==4) {
        size_t length;char*bytes=decode_string(c,t,&length);
        if(length!=1)fail(c,t,"character constant must encode one byte");
        value=(unsigned char)bytes[0];
    }
    else if(eq(t->s,"Sizeof")) {
        int saved=c->pos;Type type;uint64_t alignment;
        c->pos=*pos;need(c,"(");type=parse_type(c);need(c,")");{int end=c->pos;c->pos=saved;*pos=end;}
        value=value_layout(c,type,pkg,&alignment,0);
    }
    else if(eq(t->s,"True"))value=1;
    else if(eq(t->s,"False"))value=0;
    else if(eq(t->s,"(") ) {
        value=constant_expression(c,pos,pkg,1,depth+1,active);
        if(!eq(at(c,*pos)->s,")"))fail(c,at(c,*pos),"missing ')' in constant expression");
        (*pos)++;
    }
    else if(eq(t->s,"-")||eq(t->s,"+")||eq(t->s,"~")||eq(t->s,"!")||eq(t->s,"Not")) {
        value=constant_expression(c,pos,pkg,11,depth+1,active);
        if(eq(t->s,"-"))value=0-value;
        if(eq(t->s,"~"))value=~value;
        if(eq(t->s,"!")||eq(t->s,"Not"))value=!value;
    }
    else if(t->kind==1) {
        EnumValue*v;
        char*n=t->s;
        int i;
        while(eq(at(c,*pos)->s,"::")) {
            (*pos)++;
            if(at(c,*pos)->kind!=1)fail(c,at(c,*pos),"expected qualified constant");
            n=fmt(c,"%s::%s",n,at(c,(*pos)++)->s);
        }
        v=find_enum_value(c,n,pkg);
        if(v)value=(uint64_t)v->value;
        else {
            for(i=0;i<c->ng;i++) {
                Global*g=&c->globals[i];
                if(eq(g->name,n)&&eq(g->pkg,pkg)&&(g->t.quals&1u)&&g->t.bits&&!g->t.ptr&&!g->t.count&&g->init>=0) {
                    int p=g->init;
                    value=constant_expression(c,&p,g->pkg,1,depth+1,active);
                    if(p!=g->end)fail(c,t,"invalid Const initializer in constant expression");
                    break;
                }
            }
            if(i==c->ng)fail(c,t,"'%s' is not an integer constant",n);
        }
    }
    else fail(c,t,"integer constant expression required");
    while(const_precedence(at(c,*pos)->s)>=precedence) {
        Tok*op=at(c,(*pos)++);
        uint64_t right;
        int pr=const_precedence(op->s),right_active=active;
        if(eq(op->s,"&&")&&!value)right_active=0;
        if(eq(op->s,"||")&&value)right_active=0;
        right=constant_expression(c,pos,pkg,pr+1,depth+1,right_active);
        if(eq(op->s,"+"))value+=right;
        else if(eq(op->s,"-"))value-=right;
        else if(eq(op->s,"*"))value*=right;
        else if(eq(op->s,"/")||eq(op->s,"%")) {
            if(!right||((int64_t)value==INT64_MIN&&(int64_t)right==-1)) {
                if(active)fail(c,op,"invalid division in constant expression");
                value=0;
            }
            else value=(uint64_t)(eq(op->s,"/")?(int64_t)value/(int64_t)right:(int64_t)value%(int64_t)right);
        }
        else if(eq(op->s,"<<")||eq(op->s,">>")) {
            if(right>=64) {if(active)fail(c,op,"constant shift count out of range");value=0;}
            else if(eq(op->s,"<<"))value<<=right;
            else value=(uint64_t)((int64_t)value>>right);
        }
        else if(eq(op->s,"&"))value&=right;
        else if(eq(op->s,"|"))value|=right;
        else if(eq(op->s,"^"))value^=right;
        else if(eq(op->s,"=="))value=value==right;
        else if(eq(op->s,"!="))value=value!=right;
        else if(eq(op->s,"<"))value=(int64_t)value<(int64_t)right;
        else if(eq(op->s,">"))value=(int64_t)value>(int64_t)right;
        else if(eq(op->s,"<="))value=(int64_t)value<=(int64_t)right;
        else if(eq(op->s,">="))value=(int64_t)value>=(int64_t)right;
        else if(eq(op->s,"&&"))value=value&&right;
        else if(eq(op->s,"||"))value=value||right;
    }
    return value;
}

static void parse_enum(Ctx*c) {
    EnumDecl*d;
    char*n=name(c);
    int id=c->nenums,i;
    int64_t next=0;
    if(id>=CM_LIMIT_DECL)fail(c,NULL,"Enum declaration limit");
    if(find_enum(c,n,c->pkg))fail(c,at(c,c->pos),"duplicate Enum '%s'",n);
    d=&c->enums[c->nenums++];d->name=n;d->pkg=c->pkg;d->first=c->nenum_values;d->external=c->importing;
    need(c,"{");
    if(!accept(c,"}")) {
        do {
            EnumValue*v;
            char*name_value=name(c);
            if(c->nenum_values>=CM_LIMIT_DECL)fail(c,NULL,"Enum value limit");
            for(i=0;i<c->nenum_values;i++)if(eq(c->enum_values[i].name,name_value)&&eq(c->enums[c->enum_values[i].enumeration].pkg,c->pkg))
                fail(c,at(c,c->pos),"duplicate Enum constant '%s'",name_value);
            if(accept(c,"="))next=(int64_t)constant_expression(c,&c->pos,c->pkg,1,0,1);
            if(next<INT32_MIN||next>INT32_MAX)fail(c,at(c,c->pos),"Enum value is outside I32 range");
            v=&c->enum_values[c->nenum_values++];v->name=name_value;v->enumeration=id;v->value=next++;
            d->count++;
        }while(accept(c,",")&&!eq(at(c,c->pos)->s,"}"));
        need(c,"}");
    }
    need(c,";");
}

static const char *operation_code(const char*op) {
    static const char *const pairs[][2]={{"+","add"},{"-","sub"},{"*","mul"},{"/","div"},{"%","mod"},{"==","eq"},{"!=","ne"},{"<","lt"},{">","gt"},{"<=","le"},{">=","ge"},{"&","and"},{"|","or"},{"^","xor"},{"<<","shl"},{">>","shr"}};
    size_t i;for(i=0;i<sizeof(pairs)/sizeof(pairs[0]);i++)if(eq(op,pairs[i][0]))return pairs[i][1];
    return NULL;
}

static void declarations(Ctx*c, Cls*k, int group);

static TemplateDecl *find_template(Ctx*c,const char*name,const char*pkg) {
    TemplateDecl*found=NULL;int i;
    for(i=0;i<c->ntemplates;i++)if(eq(name,c->templates[i].name)&&eq(pkg,c->templates[i].pkg))return &c->templates[i];
    for(i=0;i<c->ntemplates;i++) {
        TemplateDecl*t=&c->templates[i];size_t len=strlen(t->pkg);
        int qualified=!strncmp(name,t->pkg,len)&&name[len]==':'&&name[len+1]==':'&&eq(name+len+2,t->name);
        if(!eq(name,t->name)&&!qualified)continue;
        if(qualified)return t;
        if(found)fail(c,NULL,"ambiguous Template '%s'",name);
        found=t;
    }
    return found;
}

static void template_token(Ctx*c,const char*text,int kind,const Tok*origin) {
    int p=c->nt-1;
    if(p>=CM_LIMIT_TOKENS-1)fail(c,origin,"Template expansion token limit");
    c->t[p]=(Tok){str(c,text),kind,origin->line,origin->col};c->template_skip[p]=0;
    c->t[p+1]=(Tok){"",0,origin->line,origin->col};c->template_skip[p+1]=0;c->nt++;
}

static void template_type_tokens(Ctx*c,Type t,const Tok*origin) {
    int i;
    if(t.quals&1u)template_token(c,"Const",1,origin);
    template_token(c,t.base,1,origin);
    for(i=0;i<t.ptr;i++) {
        template_token(c,"*",5,origin);
        if(t.quals&(1u<<(i+1)))template_token(c,"Const",1,origin);
    }
    if(t.count) {
        template_token(c,"[",5,origin);template_token(c,fmt(c,"%ld",t.count),2,origin);template_token(c,"]",5,origin);
    }
}

static char *instantiate_template(Ctx*c,TemplateDecl*t,Type*arguments,const char*use_package,const Tok*origin) {
    Buf key={0};uint64_t hash=UINT64_C(1469598103934665603);const unsigned char*p;
    TemplateInstance*instance;char*name;int i,j;
    append(c,&key,fmt(c,"%s::%s",t->pkg,t->name));
    for(i=0;i<t->np;i++)append(c,&key,fmt(c,"|%s",type_key(c,arguments[i],use_package)));
    for(i=0;i<c->ninstances;i++)if(eq(key.s,c->instances[i].key))return c->instances[i].name;
    if(c->ninstances>=256)fail(c,origin,"Template specialization limit (256)");
    for(p=(const unsigned char*)key.s;*p;p++){hash^=*p;hash*=UINT64_C(1099511628211);}
    name=fmt(c,"__cm_template_%s_%016" PRIx64,t->name,hash);
    for(i=0;i<c->ninstances;i++)if(eq(name,c->instances[i].name))fail(c,origin,"Template specialization name collision");
    instance=&c->instances[c->ninstances++];instance->key=key.s;instance->name=fmt(c,"%s::%s",t->pkg,name);instance->declaration=(int)(t-c->templates);
    /* A linked archive can already export this exact specialization, for
     * example because its compatibility wrappers instantiate it. Reuse that
     * interface and bytecode instead of emitting a duplicate definition. */
    for(i=0;i<c->template_import_boundary;i++)if(!c->template_skip[i]&&eq(at(c,i)->s,name))return instance->name;
    template_token(c,"Package",1,origin);template_token(c,t->pkg,1,origin);template_token(c,";",5,origin);
    for(i=0;i<t->count;i++) {
        Tok*token=&t->body[i];
        for(j=0;j<t->np;j++)if(token->kind==1&&eq(token->s,t->parameters[j]))break;
        if(j<t->np)template_type_tokens(c,arguments[j],token);
        else if(token->kind==1&&eq(token->s,t->name)&&!(i+1<t->count&&eq(t->body[i+1].s,"<")))template_token(c,name,1,token);
        else template_token(c,token->s,token->kind,token);
    }
    return instance->name;
}

static char *template_name(Ctx*c,int*pos) {
    char*n;
    if(at(c,*pos)->kind!=1)fail(c,at(c,*pos),"Template argument requires a type name");
    n=at(c,(*pos)++)->s;
    while(eq(at(c,*pos)->s,"::")&&at(c,*pos+1)->kind==1) {
        (*pos)++;
        n=fmt(c,"%s::%s",n,at(c,(*pos)++)->s);
    }
    return n;
}

static Type template_argument(Ctx*c,int*pos,const char*pkg,int depth);

static char *template_application(Ctx*c,TemplateDecl*t,int*pos,const char*pkg,int depth,const Tok*origin) {
    Type args[CM_LIMIT_PARAMS];int count=0;
    if(depth>CM_LIMIT_DEPTH)fail(c,origin,"nested Template argument limit");
    if(!eq(at(c,*pos)->s,"<"))fail(c,at(c,*pos),"Template arguments require '<'");
    (*pos)++;
    while(!eq(at(c,*pos)->s,">")&&!eq(at(c,*pos)->s,">>")) {
        if(count>=t->np)fail(c,at(c,*pos),"too many Template arguments for '%s'",t->name);
        args[count++]=template_argument(c,pos,pkg,depth+1);
        if(!eq(at(c,*pos)->s,","))break;
        (*pos)++;
    }
    if(count!=t->np)fail(c,at(c,*pos),"Template '%s' requires %d type arguments",t->name,t->np);
    if(eq(at(c,*pos)->s,">>"))at(c,*pos)->s=">";
    else if(eq(at(c,*pos)->s,">"))(*pos)++;
    else fail(c,at(c,*pos),"Template arguments require '>'");
    return instantiate_template(c,t,args,pkg,origin);
}

static Type template_argument(Ctx*c,int*pos,const char*pkg,int depth) {
    Type type;TemplateDecl*templ;char*n;Tok*origin=at(c,*pos);int constant=0;
    if(eq(at(c,*pos)->s,"Const")){constant=1;(*pos)++;}
    n=template_name(c,pos);templ=find_template(c,n,pkg);
    if(templ&&eq(at(c,*pos)->s,"<"))n=template_application(c,templ,pos,pkg,depth+1,origin);
    type=base_type(c,n);type.quals=constant?1u:0u;
    if(!type.bits&&!type.num&&!eq(type.base,"Void")&&!strstr(n,"::"))type.base=fmt(c,"%s::%s",pkg,n);
    while(eq(at(c,*pos)->s,"*")) {
        (*pos)++;if(++type.ptr>4)fail(c,origin,"pointer depth limit");
        if(eq(at(c,*pos)->s,"Const")){type.quals|=1u<<type.ptr;(*pos)++;}
    }
    if(eq(at(c,*pos)->s,"[")) {
        uint64_t size;(*pos)++;size=constant_expression(c,pos,pkg,1,0,1);
        if(size<1||size>1048576||!eq(at(c,*pos)->s,"]"))fail(c,origin,"invalid Template array type argument");
        type.count=(long)size;(*pos)++;
    }
    return type;
}

static void prepare_templates(Ctx*c,int*boundary) {
    int i,original=c->nt-1,depth=0,write=0,new_boundary=0,package_depth=0;
    int package_end[CM_LIMIT_DEPTH];char*saved_packages[CM_LIMIT_DEPTH];char*pkg="CMotiveDefault";
    c->template_import_boundary=*boundary;
    c->templates=alloc(c,CM_LIMIT_DECL*sizeof(TemplateDecl));
    c->instances=alloc(c,256*sizeof(TemplateInstance));
    c->template_skip=alloc(c,CM_LIMIT_TOKENS+1u);
    /* Collect generic declarations without treating their bodies as ordinary
     * interface function definitions. They are validated when specialized. */
    for(i=0;i<original;i++) {
        Tok*token=at(c,i);
        if(i==*boundary&&*boundary)pkg="CMotiveDefault";
        if(package_depth&&i==package_end[package_depth-1]) {pkg=saved_packages[--package_depth];depth--;continue;}
        if(eq(token->s,"Package")&&depth==package_depth) {
            int p=i+1;char*next=template_name(c,&p);
            if(eq(at(c,p)->s,"{")) {
                if(package_depth>=CM_LIMIT_DEPTH)fail(c,token,"Package nesting limit");
                saved_packages[package_depth]=pkg;package_end[package_depth++]=matching(c,p,"{","}");depth++;i=p;
            }
            pkg=next;continue;
        }
        if(eq(token->s,"{")){depth++;continue;}
        if(eq(token->s,"}")){depth--;continue;}
        if(!eq(token->s,"Template"))continue;
        if(depth!=package_depth)fail(c,token,"Template declarations require package scope");
        {
            TemplateDecl*t;int begin=i,p=i+1,body,end,j;
            if(c->ntemplates>=CM_LIMIT_DECL)fail(c,token,"Template declaration limit");
            t=&c->templates[c->ntemplates++];t->pkg=pkg;t->external=i<*boundary;
            t->parameters=alloc(c,CM_LIMIT_PARAMS*sizeof(char*));
            while(at(c,p)->kind==1&&eq(at(c,p+1)->s,":")&&eq(at(c,p+2)->s,"Type")) {
                if(t->np>=CM_LIMIT_PARAMS)fail(c,at(c,p),"Template parameter limit");
                for(j=0;j<t->np;j++)if(eq(t->parameters[j],at(c,p)->s))fail(c,at(c,p),"duplicate Template parameter");
                t->parameters[t->np++]=at(c,p)->s;p+=3;if(eq(at(c,p)->s,","))p++;
            }
            if(!t->np)fail(c,at(c,p),"Template requires named Type parameters");
            body=p;t->is_class=eq(at(c,p)->s,"Class");
            if(t->is_class)p++;
            else {
                int angles=0;
                if(eq(at(c,p)->s,"Const"))p++;
                (void)template_name(c,&p);
                if(eq(at(c,p)->s,"<")) {
                    do {if(eq(at(c,p)->s,"<"))angles++;if(eq(at(c,p)->s,">"))angles--;if(eq(at(c,p)->s,">>"))angles-=2;p++;}while(angles>0&&p<original);
                }
                while(eq(at(c,p)->s,"*")||eq(at(c,p)->s,"Const"))p++;
            }
            if(at(c,p)->kind!=1)fail(c,at(c,p),"Template declaration requires a name");
            t->name=at(c,p)->s;
            for(j=0;j<c->ntemplates-1;j++)if(eq(c->templates[j].name,t->name)&&eq(c->templates[j].pkg,pkg))fail(c,at(c,p),"duplicate Template '%s'",t->name);
            while(p<original&&!eq(at(c,p)->s,"{")&&!eq(at(c,p)->s,";"))p++;
            if(!eq(at(c,p)->s,"{"))fail(c,at(c,p),"Template declaration requires a body");
            end=matching(c,p,"{","}")+1;if(eq(at(c,end)->s,";"))end++;
            t->count=end-body;t->body=alloc(c,(size_t)t->count*sizeof(Tok));memcpy(t->body,&c->t[body],(size_t)t->count*sizeof(Tok));
            for(j=begin;j<end;j++)c->template_skip[j]=1;
            i=end-1;
        }
    }
    pkg="CMotiveDefault";depth=0;package_depth=0;
    for(i=0;i<c->nt-1;i++) {
        int p;char*n;TemplateDecl*t;
        if(c->template_skip[i])continue;
        if(i==*boundary&&*boundary)pkg="CMotiveDefault";
        if(package_depth&&i==package_end[package_depth-1]) {pkg=saved_packages[--package_depth];depth--;continue;}
        if(eq(at(c,i)->s,"Package")&&depth==package_depth) {
            char*next;p=i+1;next=template_name(c,&p);
            if(eq(at(c,p)->s,"{")) {
                if(package_depth>=CM_LIMIT_DEPTH)fail(c,at(c,i),"Package nesting limit");
                saved_packages[package_depth]=pkg;package_end[package_depth++]=matching(c,p,"{","}");depth++;i=p;
            }
            pkg=next;continue;
        }
        if(eq(at(c,i)->s,"{")){depth++;continue;}
        if(eq(at(c,i)->s,"}")){depth--;continue;}
        if(at(c,i)->kind!=1)continue;
        p=i;n=template_name(c,&p);t=find_template(c,n,pkg);
        if(t&&eq(at(c,p)->s,"<")) {
            char*concrete=template_application(c,t,&p,pkg,0,at(c,i));int j;
            at(c,i)->s=concrete;
            for(j=i+1;j<p;j++)c->template_skip[j]=1;
        }
    }
    for(i=0;i<c->nt-1;i++)if(!c->template_skip[i]) {
        if(i<*boundary)new_boundary++;
        c->t[write++]=c->t[i];
    }
    c->t[write]=(Tok){"",0,at(c,c->nt-1)->line,at(c,c->nt-1)->col};c->nt=write+1;c->pos=0;*boundary=new_boundary;
}

static void parse_parameter(Ctx*c, Func*f, int parenthesized) {
    Param*p;
    int depth=0, start;
    if(f->np>=CM_LIMIT_PARAMS)fail(c,at(c,c->pos),"parameter limit");
    p=&f->params[f->np++];
    p->name=name(c);
    need(c,":");
    p->t=parse_type(c);
    p->init=-1;
    if(!accept(c,"=")) {
        if(f->required!=f->np-1)fail(c,at(c,c->pos),"required parameter follows default argument");
        f->required=f->np;
        return;
    }
    start=p->init=c->pos;
    while(at(c,c->pos)->kind) {
        char*t=at(c,c->pos)->s;
        if(!depth&&(eq(t,",")||eq(t,")")||
            (!parenthesized&&((eq(t,"(")&&eq(at(c,c->pos+1)->s,")")&&
             (eq(at(c,c->pos+2)->s,"{")||eq(at(c,c->pos+2)->s,";")||eq(at(c,c->pos+2)->s,"=")))||
             (at(c,c->pos)->kind==1&&eq(at(c,c->pos+1)->s,":"))))))break;
        if(eq(t,"(")||eq(t,"["))depth++;
        if(eq(t,")")||eq(t,"]"))depth--;
        if(depth<0||depth>CM_LIMIT_DEPTH||eq(t,"{")||eq(t,";")||eq(t,"}"))
            fail(c,at(c,c->pos),"invalid default argument");
        c->pos++;
    }
    p->end=c->pos;
    if(p->end==start)fail(c,at(c,c->pos),"empty default argument");
}

static void parse_function(Ctx*c, Cls*k, Type ret, char*n, int ctor, int dtor, int access, int virtual_method,int callback,char*operation,char*hit_sender,uint64_t hit_id,int outside,int interpreted_extern) {
    Func f= {
        0
    };
    int i;
    if (!k&&(((eq(n,"Print")||eq(n,"Println"))&&eq(c->pkg,"CMotiveDefault"))||!strncmp(n,"cmotive_sys_",12)))
        fail(c, at(c, c->pos), "'%s' is a reserved diagnostic intrinsic", n);
    /* The historical frontend also accepted Tstore/ThreadStore on functions.
       Only variables have storage; a function decorator has no TLS effect. */
    if(ret.storage==2&&!callback)ret.storage=0;
    f.name=n;
    f.ret=ret;
    f.pkg=c->pkg;
    f.owner=k?k->name:"";
    f.ctor=ctor;
    f.dtor=dtor;
    f.access=access;
    f.virtual_method=virtual_method;f.operation=operation;f.hit_sender=hit_sender;f.hit_id=hit_id;
    if(hit_sender&&(ctor||dtor||callback))fail(c,at(c,c->pos),"Hit requires an ordinary function or method");
    if(ret.storage)fail(c,at(c,c->pos),"storage qualifier cannot modify a function return type");
    f.params=alloc(c, CM_LIMIT_PARAMS*sizeof(Param));
    while (!accept(c, "(")) {
        parse_parameter(c,&f,0);
        accept(c,",");
    }
    if (!accept(c,")")) {
        do { parse_parameter(c,&f,1); } while(accept(c,","));
        need(c,")");
    }
    if(dtor&&f.np)fail(c,at(c,c->pos),"destructor must take no parameters");
    for(i=0;i<f.np;i++)if(f.params[i].t.storage)fail(c,at(c,c->pos),"storage qualifier cannot modify a parameter type");
    f.sym=eq(n,"main")&&!k?str(c,"cmotive_entry"):function_signature(c,&f,1);
    f.external=c->importing;
    f.body=-1;
    if(accept(c,"=")) {
        if(!k||!virtual_method||ctor||dtor)fail(c,at(c,c->pos),"only Overridable methods may be pure virtual");
        need(c,"0");need(c,";");f.pure=1;f.external=1;
    }
    else if (accept(c, ";")) {
        f.external=1;
    }
    else {
        int end;
        need(c, "{");
        f.body=c->pos;
        end=matching(c, c->pos-1, "{", "}");
        f.end=end;
        c->pos=end+1;
        if(callback)fail(c,at(c,f.body),"Fptr declaration may not have a body");
        if (c->importing)fail(c, at(c, f.body), "interfaces may not contain function bodies");
    }
    /* Extern names a package-scoped interpreted definition, never native linkage. */
    if(interpreted_extern&&f.external)
        fail(c,at(c,c->pos),"Extern requires an interpreted function body; native linkage is unsupported");
    if(outside&&f.external)fail(c,at(c,c->pos),"out-of-class method requires a definition");
    if(callback) {
        if(f.required!=f.np)fail(c,NULL,"Fptr signatures may not have default arguments");
        for(i=0;i<c->ncallbacks;i++)if(eq(c->callbacks[i].name,n)&&eq(c->callbacks[i].pkg,c->pkg))
            fail(c,NULL,"duplicate Fptr type '%s'",n);
        if(c->ncallbacks>=CM_LIMIT_DECL)fail(c,NULL,"Fptr declaration limit");
        f.external=c->importing;c->callbacks[c->ncallbacks++]=f;return;
    }
    for (i=0; i<c->nf; i++)if (eq(c->func[i].sym, f.sym)) {
        Func*old=&c->func[i];
        if (!eq(old->name, f.name)||!eq(old->pkg, f.pkg)||!eq(old->owner, f.owner))
            fail(c, at(c, c->pos), "mangled symbol collision for '%s'", f.sym);
        if(outside&&!f.hit_sender){f.hit_sender=old->hit_sender;f.hit_id=old->hit_id;}
        if((old->hit_sender!=NULL)!=(f.hit_sender!=NULL)||(old->hit_sender&&(!eq(old->hit_sender,f.hit_sender)||old->hit_id!=f.hit_id)))fail(c,NULL,"conflicting Hit declaration '%s'",n);
        if (old->np!=f.np||!issame(old->ret, f.ret))fail(c, NULL, "conflicting declaration '%s'", n);
        {
            int j;
            for (j=0; j<f.np; j++)if (!eq(type_key(c,old->params[j].t,old->pkg),type_key(c,f.params[j].t,f.pkg)))fail(c, NULL, "conflicting parameter types '%s'", n);
        }
        if(outside) {
            int j;
            if(old->pure)fail(c,at(c,c->pos),"cannot define a pure Overridable method outside its class");
            /* A body supplies implementation, not a new public signature.
               Parameter names may differ, but declaration defaults retain
               their original token ranges and the class's package scope. */
            f.access=old->access;f.virtual_method=old->virtual_method;
            if(f.required<f.np&&old->required<old->np)
                fail(c,at(c,c->pos),"out-of-class definition repeats default arguments");
            if(f.required==f.np&&old->required<old->np) {
                for(j=old->required;j<old->np;j++) {
                    f.params[j].init=old->params[j].init;f.params[j].end=old->params[j].end;
                }
                f.required=old->required;
            }
        }
        if (old->external&&!f.external) {
            *old=f;
            return;
        }
        if (!old->external&&!f.external)fail(c, NULL, "duplicate definition '%s'", n);
        return;
    }
    if (c->nf>=CM_LIMIT_DECL)fail(c, NULL, "function limit");
    c->func[c->nf++]=f;
}

static void parse_class(Ctx*c) {
    char*n=name(c);
    Cls*k;
    int i;
    if (c->nc>=CM_LIMIT_DECL)fail(c, NULL, "class limit");
    for (i=0; i<c->nc; i++)if (eq(c->cls[i].name, n)&&eq(c->cls[i].pkg, c->pkg))fail(c, at(c, c->pos), "duplicate class '%s'", n);
    k=&c->cls[c->nc++];
    k->name=n;
    k->pkg=c->pkg;
    k->sym=mangle(c, c->pkg, n, "__new");
    k->base="";
    k->noncopyable=accept(c,"NonCopyable");
    if(accept(c,"Inherits")||accept(c,":")){accept(c,"Public");k->base=qname(c);}
    if (*k->base) {
        accept(c, "Public");
        if (accept(c, "Private")||accept(c, "Protected"))fail(c, at(c, c->pos), "non-public inheritance is not implemented");
    }
    k->external=c->importing;
    k->fields=alloc(c, 1024*sizeof(Field));
    need(c, "{");
    declarations(c, k, 0);
    need(c, "}");
    accept(c, ";");
}

static void dynamic_fields(Ctx*c,Cls*k) {
    need(c,"{");
    while(!accept(c,"}")) {
        Type type;char*n;int init=-1,end,j;
        if(k->nf>=1024)fail(c,at(c,c->pos),"Dynamic Struct field limit");
        if(at(c,c->pos)->kind==1&&eq(at(c,c->pos+1)->s,":")) {n=name(c);need(c,":");type=parse_type(c);}
        else {type=parse_type(c);n=name(c);}
        if(type.storage)fail(c,at(c,c->pos),"storage-qualified Dynamic field is not supported");
        for(j=0;j<k->nf;j++)if(eq(k->fields[j].name,n))fail(c,at(c,c->pos),"duplicate Dynamic field '%s'",n);
        if(n[0]=='_'&&n[1]=='_')fail(c,at(c,c->pos),"Dynamic field uses reserved internal namespace");
        if(accept(c,"=")) {
            if(c->importing)fail(c,at(c,c->pos),"interface initializers are forbidden");
            init=c->pos;c->pos=to_semi(c,c->pos);
        }
        end=c->pos;need(c,";");
        k->fields[k->nf++]=(Field){n,type,init,end,k->name,k->pkg,2,0};
    }
    accept(c,";");
}

static void parse_dynamic(Ctx*c) {
    Cls*k;char*n;
    need(c,"Struct");n=name(c);
    if(find_class(c,n,c->pkg))fail(c,at(c,c->pos),"duplicate Dynamic Struct '%s'",n);
    if(c->nc>=CM_LIMIT_DECL)fail(c,at(c,c->pos),"class limit");
    k=&c->cls[c->nc++];k->name=n;k->pkg=c->pkg;k->base="";k->sym=mangle(c,c->pkg,n,"__new");
    k->dynamic=1;k->external=c->importing;k->fields=alloc(c,1024*sizeof(Field));
    dynamic_fields(c,k);
}

static void parse_expand(Ctx*c,const char*n) {
    Cls*k=find_class(c,n,c->pkg);
    if(!k||!k->dynamic)fail(c,at(c,c->pos),"Expand requires a declared Dynamic Struct");
    if(k->external)fail(c,at(c,c->pos),"cannot Expand a separately compiled Dynamic Struct");
    need(c,"Expand");dynamic_fields(c,k);
}

static void declarations(Ctx*c, Cls*k, int group) {
    if (++c->depth>CM_LIMIT_DEPTH)fail(c, at(c, c->pos), "declaration nesting limit");
    while (at(c, c->pos)->kind&&!eq(at(c, c->pos)->s, "}")) {
        int before=c->pos;
        char*s=at(c, c->pos)->s;
        int virtual_method=0;
        char*function_decorator=NULL;
        char*hit_sender=NULL;uint64_t hit_id=0;
        if (accept(c, ";"))continue;
        if (!k&&accept(c,"Package")) {
            char*saved=c->pkg;c->pkg=qname(c);
            if(accept(c,"{")) {declarations(c,NULL,0);need(c,"}");c->pkg=saved;accept(c,";");}
            else accept(c,";");
            continue;
        }
        if(accept(c,"Extern")) {
            Type t;char*n;
            if(k||c->importing)fail(c,at(c,c->pos),"Extern requires a package-scope interpreted function definition");
            t=parse_type(c);n=name(c);
            if(eq(n,"main")||eq(at(c,c->pos)->s,"::")||eq(n,"Operation"))
                fail(c,at(c,c->pos),"Extern requires an ordinary unqualified package function");
            parse_function(c,NULL,t,n,0,0,2,0,0,NULL,NULL,0,0,1);
            continue;
        }
        if(!k&&accept(c,"Global")) {
            if(accept(c,"{")){declarations(c,NULL,0);need(c,"}");accept(c,";");}
            continue;
        }
        if(!k&&accept(c,"Enum")){parse_enum(c);continue;}
        if(accept(c,"Fptr")) {
            Type t;char*n;
            if(k)fail(c,at(c,c->pos),"Fptr types must be declared at package scope");
            t=parse_type(c);n=name(c);parse_function(c,NULL,t,n,0,0,2,0,1,NULL,NULL,0,0,0);continue;
        }
        if(!k&&eq(at(c,c->pos)->s,"Dynamic")&&eq(at(c,c->pos+1)->s,"Struct")) {
            c->pos++;parse_dynamic(c);continue;
        }
        if(!k&&at(c,c->pos)->kind==1&&eq(at(c,c->pos+1)->s,"Expand")) {
            char*n=name(c);parse_expand(c,n);continue;
        }
        if (accept(c, "Class")) {
            /* Legacy nested declarations are package-level class records;
               the enclosing class does not establish a lexical namespace. */
            parse_class(c);
            continue;
        }
        if (k&&(accept(c, "Public")||accept(c, "Private")||accept(c, "Protected"))) {
            need(c, "{");
            declarations(c, k, eq(s, "Public")?2:eq(s, "Protected")?1:0);
            need(c, "}");
            continue;
        }
        if (k&&accept(c,"Block")) {if(!k->nf)fail(c,at(c,c->pos),"Block requires a preceding field");k->fields[k->nf-1].blocked=1;continue;}
        /* These historical function decorators do not imply native storage,
           register allocation, inlining or internal linkage in this profile. */
        while(eq(at(c,c->pos)->s,"Static")||eq(at(c,c->pos)->s,"Inline")||eq(at(c,c->pos)->s,"Register")) {
            function_decorator=at(c,c->pos++)->s;s=at(c,c->pos)->s;
        }
        if(accept(c,"$")) {
            char*owner,*saved=c->pkg,*method;Cls*declaring;Type result;
            if(k)fail(c,at(c,c->pos),"out-of-class method must be declared at package scope");
            owner=qname(c);declaring=find_class(c,owner,c->pkg);
            if(!declaring)fail(c,at(c,c->pos),"unknown out-of-class method owner '%s'",owner);
            if(declaring->external)fail(c,at(c,c->pos),"cannot define methods of an imported class");
            c->pkg=declaring->pkg;result=parse_type(c);method=name(c);
            if(eq(at(c,c->pos)->s,"::"))fail(c,at(c,c->pos),"out-of-class method name must be unqualified");
            parse_function(c,declaring,result,method,0,0,2,0,0,NULL,NULL,0,1,0);
            c->pkg=saved;continue;
        }
        if(accept(c,"Hit")) {
            hit_sender=accept(c,":")?str(c,""):name(c);
            if(*hit_sender)need(c,":");
            hit_id=constant_expression(c,&c->pos,c->pkg,1,0,1);
            s=at(c,c->pos)->s;
        }
        if(accept(c,"Overridable")) {
            if(!k)fail(c,at(c,c->pos),"Overridable requires a class method");
            virtual_method=1;s=at(c,c->pos)->s;
        }
        if (k&&accept(c, "~")) {
            char*n=name(c);
            if(function_decorator)fail(c,at(c,c->pos),"%s compatibility decorator requires an ordinary function or method",function_decorator);
            if (!eq(n, k->name))fail(c, at(c, c->pos), "destructor name mismatch");
            parse_function(c, k, tv(), n, 0, 1, group,virtual_method,0,NULL,hit_sender,hit_id,0,0);
            continue;
        }
        if (k&&eq(s,k->name)&&(eq(at(c,c->pos+1)->s,"(")||(at(c,c->pos+1)->kind==1&&eq(at(c,c->pos+2)->s,":")))) {
            if(function_decorator)fail(c,at(c,c->pos),"%s compatibility decorator requires an ordinary function or method",function_decorator);
            c->pos++;
            parse_function(c, k, tv(), s, 1, 0, group,virtual_method,0,NULL,hit_sender,hit_id,0,0);
            continue;
        }
        if (at(c, c->pos)->kind==1&&eq(at(c, c->pos+1)->s, ":")) {
            char*n=name(c);
            Type t;
            int init=-1, end;
            if(function_decorator)fail(c,at(c,c->pos),"%s compatibility decorator requires an ordinary function or method",function_decorator);
            if(virtual_method||hit_sender)fail(c,at(c,c->pos),"Overridable/Hit requires a function or method");
            need(c, ":");
            t=parse_type(c);
            if (accept(c, "=")) {
                if (c->importing)fail(c, at(c, c->pos), "interface initializers are forbidden");
                init=c->pos;
                end=to_semi(c, c->pos);
                c->pos=end;
            }
            else end=c->pos;
            need(c, ";");
            if (k) {
                int i;
                if(t.storage)fail(c,at(c,c->pos),"storage-qualified instance field is not supported");
                if (n[0]=='_'&&n[1]=='_')
                    fail(c, at(c, c->pos), "field '%s' uses the reserved internal namespace", n);
                if (k->nf>=1024)fail(c, NULL, "field limit");
                for (i=0; i<k->nf; i++)if (eq(k->fields[i].name, n))fail(c, NULL, "duplicate field '%s'", n);
                k->fields[k->nf++]=(Field) {
                    n, t, init, end, k->name, k->pkg, group,0
                };
            }
            else {
                Global*g;
                if (c->ng>=CM_LIMIT_DECL)fail(c, NULL, "global limit");
                {
                    int gi;
                    for (gi=0; gi<c->ng; gi++)if (eq(c->globals[gi].name, n)&&eq(c->globals[gi].pkg, c->pkg))fail(c, at(c, c->pos), "duplicate global '%s'", n);
                }
                g=&c->globals[c->ng++];
                g->name=n;
                g->t=t;
                g->pkg=c->pkg;
                g->sym=mangle(c, c->pkg, NULL, n);
                g->init=init;
                g->end=end;
                g->external=c->importing;
            }
            continue;
        }
        if (eq(s, "NativeInclude")||eq(s, "Template")||eq(s, "Fptr")||eq(s, "Overridable")||eq(s, "Hit")||eq(s, "Enum")||eq(s, "Blend")||eq(s, "Plugin")||eq(s, "Global")||eq(s, "Static"))fail(c, at(c, c->pos), "unsupported declaration '%s'", s);
        {
            Type t=parse_type(c);
            char*n=qname(c),*saved_package=c->pkg,*last=strrchr(n,':'),*operation=NULL;
            if(eq(n,"Operation")) {
                const char*code=operation_code(at(c,c->pos)->s);
                if(!k||!code)fail(c,at(c,c->pos),"unsupported Operation declaration");
                operation=at(c,c->pos++)->s;n=fmt(c,"__cm_operation_%s",code);
            }
            if(last) {
                if(k)fail(c,at(c,c->pos),"qualified method definitions require class scope");
                c->pkg=strn(c,n,(size_t)(last-n-1));n=last+1;
            }
            parse_function(c,k,t,n,0,0,k?group:2,virtual_method,0,operation,hit_sender,hit_id,0,0);
            c->pkg=saved_package;
        }
        if (c->pos<=before)fail(c, at(c, c->pos), "declaration parser made no progress");
    }
    if (group&&!k)fail(c, NULL, "invalid visibility group");
    c->depth--;
}

static void prepare_body_declarations(Ctx*c) {
    int i;char*saved_pkg=c->pkg;int saved_pos=c->pos;
    c->directive_end=alloc(c,(size_t)c->nt*sizeof(int));
    for(i=0;i<c->nf;i++) {
        Func*f=&c->func[i];int p;
        if(f->external||f->body<0)continue;
        c->pkg=f->pkg;
        for(p=f->body;p<f->end;p++) {
            int prefix=eq(at(c,p)->s,"Global");
            if(at(c,p)->kind==1&&eq(at(c,p+1)->s,"Expand")) {
                c->pos=p+1;parse_expand(c,at(c,p)->s);c->directive_end[p]=c->pos;p=c->pos-1;continue;
            }
            if(prefix||(at(c,p)->kind==1&&eq(at(c,p+1)->s,":")&&eq(at(c,p+2)->s,"Global"))) {
                char*n;Type type;Global*g;int init=-1,end,j;
                c->pos=p+prefix;n=name(c);need(c,":");type=parse_type(c);
                if(type.storage==2)fail(c,at(c,p),"Global conflicts with task-local storage");
                type.storage=1;
                if(accept(c,"=")){init=c->pos;c->pos=to_semi(c,c->pos);}
                end=c->pos;need(c,";");
                for(j=0;j<c->ng;j++)if(eq(c->globals[j].name,n)&&eq(c->globals[j].pkg,c->pkg))fail(c,at(c,p),"duplicate global '%s'",n);
                if(c->ng>=CM_LIMIT_DECL)fail(c,at(c,p),"global declaration limit");
                g=&c->globals[c->ng++];g->name=n;g->pkg=c->pkg;g->sym=mangle(c,c->pkg,NULL,n);g->t=type;g->init=init;g->end=end;
                c->directive_end[p]=c->pos;p=c->pos-1;
            }
        }
    }
    c->pkg=saved_pkg;c->pos=saved_pos;
}

static void canonicalize_declared_type(Ctx*c,Type*type,const char*pkg) {
    if(type->function_id) {
        Func*callback=&c->callbacks[type->function_id-1];type->base=fmt(c,"%s::%s",callback->pkg,callback->name);
    }else if(type->enum_id) {
        EnumDecl*enumeration=&c->enums[type->enum_id-1];type->base=fmt(c,"%s::%s",enumeration->pkg,enumeration->name);
    }else if(!type->bits&&!type->num&&!eq(type->base,"Void")) {
        Cls*k=find_class(c,type->base,pkg);if(k)type->base=fmt(c,"%s::%s",k->pkg,k->name);
    }
}

static void canonicalize_declared_types(Ctx*c) {
    int i,j;
    for(i=0;i<c->nc;i++) {
        Cls*k=&c->cls[i];
        if(*k->base){Cls*base=find_class(c,k->base,k->pkg);if(base)k->base=fmt(c,"%s::%s",base->pkg,base->name);}
        for(j=0;j<k->nf;j++)canonicalize_declared_type(c,&k->fields[j].t,k->pkg);
    }
    for(i=0;i<c->nf;i++) {
        Func*f=&c->func[i];canonicalize_declared_type(c,&f->ret,f->pkg);
        for(j=0;j<f->np;j++)canonicalize_declared_type(c,&f->params[j].t,f->pkg);
    }
    for(i=0;i<c->ncallbacks;i++) {
        Func*f=&c->callbacks[i];canonicalize_declared_type(c,&f->ret,f->pkg);
        for(j=0;j<f->np;j++)canonicalize_declared_type(c,&f->params[j].t,f->pkg);
    }
    for(i=0;i<c->ng;i++)canonicalize_declared_type(c,&c->globals[i].t,c->globals[i].pkg);
}

static void create_public_data(Ctx*c) {
    int i,j,original=c->nc;
    for(i=0;i<original;i++) {
        Cls*k=&c->cls[i],*data=NULL;
        char*pkg,*name;
        int count=0;
        size_t len=strlen(k->name);
        if(k->generated||(len>=12&&eq(k->name+len-12,"__PublicData"))) {k->generated=1;continue;}
        for(j=0;j<k->nf;j++)if(k->fields[j].access==2&&!k->fields[j].blocked)count++;
        if(!count)continue;
        pkg=eq(k->pkg,"CMotiveDefault")?"StartPackage":str(c,k->pkg);
        if(!eq(k->pkg,"CMotiveDefault"))for(j=0;pkg[j];j++)if(pkg[j]==':')pkg[j]='_';
        name=fmt(c,"%s__%s__PublicData",pkg,k->name);
        for(j=0;j<c->nc;j++)if(eq(c->cls[j].pkg,k->pkg)&&eq(c->cls[j].name,name))data=&c->cls[j];
        if(data) {
            int at=0;
            if(!data->external||data->nf!=count)fail(c,NULL,"generated public-data type collision '%s'",name);
            for(j=0;j<k->nf;j++)if(k->fields[j].access==2&&!k->fields[j].blocked) {
                if(!eq(data->fields[at].name,k->fields[j].name)||!issame(data->fields[at].t,k->fields[j].t))fail(c,NULL,"incompatible public-data interface '%s'",name);
                at++;
            }
            data->generated=1;k->public_data=(int)(data-c->cls)+1;continue;
        }
        if(c->nc>=CM_LIMIT_DECL)fail(c,NULL,"public-data class limit");
        data=&c->cls[c->nc++];data->name=name;data->pkg=k->pkg;data->base="";
        data->sym=mangle(c,data->pkg,data->name,"__new");data->external=k->external;data->generated=1;
        data->fields=alloc(c,1024*sizeof(Field));
        for(j=0;j<k->nf;j++)if(k->fields[j].access==2&&!k->fields[j].blocked) {
            Field*f=&data->fields[data->nf++];*f=k->fields[j];
            f->init=-1;f->end=0;f->owner=data->name;f->blocked=1;
        }
        k->public_data=(int)(data-c->cls)+1;
    }
}

static void visit_class(Ctx*c, int id, unsigned char*state, int depth) {
    Cls*k=&c->cls[id];
    int i;
    if (depth>CM_LIMIT_DEPTH)fail(c, NULL, "class dependency depth limit");
    if (state[id]==1)fail(c, NULL, "cyclic inheritance or by-value class fields at '%s'", k->name);
    if (state[id]==2)return;
    state[id]=1;
    if (*k->base) {
        Cls*b=find_class(c, k->base, k->pkg);
        if (!b)fail(c, NULL, "unknown base class '%s'", k->base);
        visit_class(c, (int)(b-c->cls), state, depth+1);
        if(b->noncopyable)k->noncopyable=1;
    }
    for (i=0; i<k->nf; i++) {
        Field*f=&k->fields[i];
        if (!f->t.ptr&&!f->t.bits&&!f->t.num&&!f->t.function_id&&!isvoid(f->t)) {
            Cls*b=find_class(c, f->t.base, k->pkg);
            if (!b)fail(c, NULL, "unknown field type '%s'", f->t.base);
            visit_class(c, (int)(b-c->cls), state, depth+1);
            if(b->noncopyable)k->noncopyable=1;
        }
    }
    state[id]=2;
}

static void validate_type(Ctx*c, Type t, const char*pkg, int allowvoid) {
    if (!t.ptr&&t.count&&eq(t.base, "Void"))
        fail(c, NULL, "Void arrays are not valid value types");
    if (isvoid(t)) {
        if (!allowvoid)fail(c, NULL, "Void is not a value type");
        return;
    }
    if (!t.bits&&!t.num&&!t.function_id&&!eq(t.base, "Void")&&!find_class(c, t.base, pkg))fail(c, NULL, "unknown type '%s'", t.base);
}

static void validate_classes(Ctx*c) {
    unsigned char*state=alloc(c, (size_t)c->nc+1);
    int i, j;
    for (i=0; i<c->nc; i++) {
        visit_class(c, i, state, 0);
        for (j=0; j<c->cls[i].nf; j++)validate_type(c, c->cls[i].fields[j].t, c->cls[i].pkg, 0);
    }
    for (i=0; i<c->nf; i++) {
        Func*f=&c->func[i];
        validate_type(c, f->ret, f->pkg, 1);
        for (j=0; j<f->np; j++)validate_type(c, f->params[j].t, f->pkg, 0);
    }
    for (i=0; i<c->ng; i++)validate_type(c, c->globals[i].t, c->globals[i].pkg, 0);
    for(i=0;i<c->ncallbacks;i++) {
        Func*f=&c->callbacks[i];validate_type(c,f->ret,f->pkg,1);
        for(j=0;j<f->np;j++)validate_type(c,f->params[j].t,f->pkg,0);
    }
}

typedef struct SymbolDeclaration {
    const char *name;
    const char *kind;
} SymbolDeclaration;

static int compare_symbol_declarations(const void *left, const void *right) {
    const SymbolDeclaration *a=left, *b=right;
    return strcmp(a->name, b->name);
}

static void validate_symbols(Ctx*c) {
    size_t n=(size_t)c->nc+(size_t)c->nf+(size_t)c->ng;
    SymbolDeclaration *symbols=alloc(c, (n?n:1)*sizeof(*symbols));
    size_t p=0, j;
    int i;
    for(i=0;i<c->nf;i++) {
        Func*f=&c->func[i];
        if(*f->owner&&(eq(f->name,"__new")||eq(f->name,"__dispose")))
            fail(c,NULL,"mangled symbol collision with reserved internal method '%s'",f->name);
        if(! *f->owner)for(j=0;j<(size_t)c->ng;j++)if(eq(f->name,c->globals[j].name)&&eq(f->pkg,c->globals[j].pkg))
            fail(c,NULL,"mangled symbol collision between function and global '%s'",f->name);
    }
    for (i=0; i<c->nc; i++) {
        symbols[p].name=c->cls[i].sym;
        symbols[p++].kind="class allocator";
    }
    for (i=0; i<c->nf; i++) {
        symbols[p].name=c->func[i].sym;
        symbols[p++].kind="function";
    }
    for (i=0; i<c->ng; i++) {
        symbols[p].name=c->globals[i].sym;
        symbols[p++].kind="global";
    }
    qsort(symbols, n, sizeof(*symbols), compare_symbol_declarations);
    for (j=1; j<n; j++) {
        if (eq(symbols[j-1].name, symbols[j].name))
            fail(c, NULL, "mangled symbol collision between %s and %s: '%s'",
                 symbols[j-1].kind, symbols[j].kind, symbols[j].name);
    }
}

static int derives(Ctx*c, Cls*child, Cls*base) {
    int n=0;
    while (child) {
        if (child==base)return 1;
        if (!*child->base)return 0;
        child=find_class(c, child->base, child->pkg);
        if (++n>CM_LIMIT_DEPTH)return 0;
    }
    return 0;
}

static void resolve_virtual(Ctx*c,Func*f,int depth) {
    Cls*k;
    int i;
    if(f->slot||! *f->owner)return;
    if(depth>CM_LIMIT_DEPTH)fail(c,NULL,"virtual inheritance depth limit");
    if(f->ctor&&f->virtual_method)fail(c,NULL,"constructor cannot be Overridable");
    k=find_class(c,f->owner,f->pkg);
    k=k&&*k->base?find_class(c,k->base,k->pkg):NULL;
    while(k) {
        for(i=0;i<c->nf;i++) {
            Func*b=&c->func[i];
            if(eq(b->owner,k->name)&&eq(b->pkg,k->pkg)&&same_signature(c,b,f)) {
                resolve_virtual(c,b,depth+1);
                if(b->virtual_method) {
                    if(!issame(b->ret,f->ret))fail(c,NULL,"overriding return type conflicts for '%s'",f->name);
                    f->virtual_method=1;f->slot=b->slot;return;
                }
            }
        }
        k=*k->base?find_class(c,k->base,k->pkg):NULL;
    }
    if(f->virtual_method)f->slot=fmt(c,"__virtual_%s",function_signature(c,f,0));
}

static int abstract_class(Ctx*c,Cls*k) {
    int i,j;
    for(i=0;i<c->nf;i++)if(c->func[i].pure) {
        Func*p=&c->func[i];
        Cls*b=find_class(c,p->owner,p->pkg),*scan=k;
        if(!b||!derives(c,k,b))continue;
        while(scan) {
            for(j=0;j<c->nf;j++) {
                Func*f=&c->func[j];
                if(eq(f->owner,scan->name)&&eq(f->pkg,scan->pkg)&&same_signature(c,p,f))break;
            }
            if(j<c->nf) {
                if(c->func[j].pure)return 1;
                break;
            }
            scan=*scan->base?find_class(c,scan->base,scan->pkg):NULL;
        }
    }
    return 0;
}

static void access_member(Emit*e, int access, const char*owner, const char*pkg, const char*n) {
    Cls*k;
    if (access==2)return;
    k=find_class(e->c, owner, pkg);
    if (e->cls&&k&&(e->cls==k||(access==1&&derives(e->c, e->cls, k))))return;
    fail(e->c, at(e->c, e->pos), "member '%s.%s' is not accessible", owner, n);
}

static Expr expr(Emit*e, int precedence);

static void statement(Emit*e);

static Tok *et(Emit*e, int off) {
    return at(e->c, e->end>0&&e->pos+off>=e->end?e->c->nt-1:e->pos+off);
}

static int eat(Emit*e, const char*s) {
    if (eq(et(e, 0)->s, s)) {
        e->pos++;
        return 1;
    }
    return 0;
}

static void eneed(Emit*e, const char*s) {
    if (!eat(e, s))fail(e->c, et(e, 0), "expected '%s', found '%s'", s, et(e, 0)->s);
}

static Expr val(Type t, char*r) {
    Expr x= {
        0
    };
    x.t=t;
    x.r=r;
    return x;
}

static Type ptrtype(void) {
    Type t=tv();
    t.ptr=1;
    return t;
}

/* Parrot CONTROL_EXIT (65543) is process control, including terminal cleanup
 * failure. Neither user catches nor generated lifetime guards may intercept
 * it and continue executing destructors. */
static void catch_ordinary(Emit*e,int target) {
    char*handler=reg(e,ptrtype());
    out(e,"    %s = new ['ExceptionHandler']\n    set_label %s, L%d\n"
        "    %s.'handle_types_except'(65543)\n    push_eh %s\n",
        handler,handler,target,handler,handler);
}

/* Handwritten helper frames reserve $P9 for their exception handlers. */
#define CM_PIR_ORDINARY_HANDLER(target) \
    "    $P9 = new ['ExceptionHandler']\n" \
    "    set_label $P9, " target "\n" \
    "    $P9.'handle_types_except'(65543)\n" \
    "    push_eh $P9\n"

static char *helper(Emit*e, const char*n) {
    return fmt(e->c, "%s_%s", e->c->helper, n);
}

static int class_value(Type type) {
    return !type.ptr&&!type.count&&!type.bits&&!type.num&&!type.function_id&&!isvoid(type);
}

static int class_array(Type type) {
    return type.count&&!type.ptr&&!type.bits&&!type.num&&!type.function_id&&!eq(type.base,"Void");
}

static int owned_value(Type type) {
    return class_value(type)||class_array(type);
}

static int class_reference(Type type) {
    return type.ptr==1&&!type.count&&!type.bits&&!type.num&&!type.function_id&&!eq(type.base,"Void");
}

static Expr own_temporary(Emit*e,Expr value) {
    char*entry;
    if(!e->temporary_stack||!owned_value(value.t)||value.ownership)return value;
    entry=reg(e,ptrtype());e->temporary_used=1;
    out(e,"    %s = new ['ResizablePMCArray']\n    %s[0] = %s\n    %s[1] = 0\n    push %s, %s\n",
        entry,entry,value.r,entry,e->temporary_stack,entry);
    value.ownership=entry;return value;
}

static void transfer_temporary(Emit*e,Expr value) {
    if(value.ownership&&owned_value(value.t)) {
        char*empty=reg(e,ptrtype());out(e,"    null %s\n    %s[0] = %s\n",empty,value.ownership,empty);
    }
}

static void cleanup_temporaries(Emit*e,int unwinding) {
    if(e->temporary_stack&&e->temporary_used)out(e,"    '%s'(%s,0,%d)\n",helper(e,"unwind"),e->temporary_stack,unwinding);
}

static void narrow_integer(Emit*e, char*r, Type t) {
    if (!isp(t)&&!t.num&&t.bits&&t.bits<64) {
        uint64_t mask=(UINT64_C(1)<<t.bits)-1;
        out(e, "    band %s, %s, %" PRIu64 "\n", r, r, mask);
        if (!t.uns) {
            int l=label(e);
            uint64_t sign=UINT64_C(1)<<(t.bits-1);
            out(e, "    if %s < %" PRIu64 " goto L%d\n    %s = %s - %" PRIu64 "\nL%d:\n",
                r, sign, l, r, r, mask+1, l);
        }
    }
}

static Expr readval(Emit*e, Expr x) {
    if (isvoid(x.t))fail(e->c, et(e, 0), "Void expression used as a value");
    if (x.name)fail(e->c, et(e, 0), "function '%s' requires a call", x.name);
    if (x.r)return x;
    if (!x.lv)fail(e->c, et(e, 0), "invalid expression");
    if (x.lv==1) {
        x.r=reg(e, x.t);
        out(e, "    %s = %s[0]\n", x.r, x.cell);
    }
    else {
        char*p=reg(e, ptrtype());
        out(e, "    %s = '%s'(%s, %s)\n", p,
            helper(e,class_value(x.t)?"class_get":"get"), x.cell, x.index);
        x.r=reg(e, x.t);
        out(e, "    %s = %s\n", x.r, p);
    }
    narrow_integer(e, x.r, x.t);
    return x;
}

static Expr host_call(Emit*e,const HostIntrinsic*h,Expr*args,int n);
static Expr extended_call(Emit*e,const char*operation,Expr*args,int n) {
    const HostIntrinsic*h=host_intrinsic(fmt(e->c,"cmotive_sys_ldouble_%s",operation));
    if(!h)fail(e->c,et(e,0),"missing Ldouble intrinsic '%s'",operation);
    return host_call(e,h,args,n);
}

static Expr boolean(Emit*e, Expr x) {
    char*r;
    x=readval(e, x);
    if(x.t.num==3&&!isp(x.t))return extended_call(e,"to_bool",&x,1);
    r=reg(e, ti(32, 0));
    if (isp(x.t)) {
        int l=label(e);
        out(e, "    %s = 0\n    if_null %s, L%d\n    %s = 1\nL%d:\n", r, x.r, l, r, l);
    }
    else out(e, "    isne %s, %s, %s\n", r, x.r, x.t.num?"0.0":"0");
    return val(ti(32, 0), r);
}

static void emit_double_constant(Emit*e, const char *destination, double value) {
    /* Parrot 8.2's decimal constant parser can round equivalent decimal and
     * scientific literals differently. Feed it exact integer mantissas and
     * binary scaling factors instead; all factors are at most 2^30. */
    int exponent=0;
    double fraction=frexp(value, &exponent);
    int64_t mantissa=(int64_t)ldexp(fraction, 53);
    char *integer=reg(e, ti(64, 0));
    int remaining=exponent-53;
    out(e, "    %s = %" PRId64 "\n    %s = %s\n",
        integer, mantissa, destination, integer);
    if (value==0.0)return;
    while (remaining) {
        int bits=remaining>0?remaining:-remaining;
        uint64_t factor;
        if (bits>30)bits=30;
        factor=UINT64_C(1)<<bits;
        out(e, "    %s %s= %" PRIu64 ".0\n", destination,
            remaining>0?"*":"/", factor);
        remaining+=remaining>0?-bits:bits;
    }
}

static int callback_signature(Ctx*c,Func*actual,Func*signature) {
    int i;
    if(actual->np!=signature->np||!eq(type_key(c,actual->ret,actual->pkg),type_key(c,signature->ret,signature->pkg)))return 0;
    for(i=0;i<actual->np;i++)if(!eq(type_key(c,actual->params[i].t,actual->pkg),type_key(c,signature->params[i].t,signature->pkg)))return 0;
    return 1;
}

static Func *function_reference(Emit*e,Expr x,Type t) {
    Func*signature=&e->c->callbacks[t.function_id-1],*found=NULL;
    const char*pkg=e->f?e->f->pkg:"";
    int i;
    if(x.self)fail(e->c,et(e,0),"bound method callbacks are not implemented");
    for(i=0;i<e->c->nf;i++) {
        Func*f=&e->c->func[i];
        size_t len=strlen(f->pkg);
        int qualified=!strncmp(x.name,f->pkg,len)&&x.name[len]==':'&&x.name[len+1]==':'&&eq(x.name+len+2,f->name);
        if(*f->owner||(!eq(x.name,f->name)&&!qualified)||!callback_signature(e->c,f,signature))continue;
        if(qualified||eq(pkg,f->pkg))return f;
        if(found)fail(e->c,et(e,0),"ambiguous function reference '%s'",x.name);
        found=f;
    }
    return found;
}

static Func *untyped_function_reference(Emit*e,const char*name) {
    Func*found=NULL;
    int i,preferred=0;
    const char*pkg=e->f?e->f->pkg:"";
    for(i=0;i<e->c->nf;i++)if(! *e->c->func[i].owner&&eq(e->c->func[i].name,name)&&eq(e->c->func[i].pkg,pkg))preferred=1;
    for(i=0;i<e->c->nf;i++) {
        Func*f=&e->c->func[i];size_t len=strlen(f->pkg);
        int qualified=!strncmp(name,f->pkg,len)&&name[len]==':'&&name[len+1]==':'&&eq(name+len+2,f->name);
        if(*f->owner||(!eq(name,f->name)&&!qualified)||(preferred&&!eq(f->pkg,pkg)))continue;
        if(found)fail(e->c,et(e,0),"ambiguous untyped function reference '%s'; use an Fptr type",name);
        found=f;
    }
    return found;
}

static Expr emit_function_reference(Emit*e,Func*f,Type t) {
    char*r=reg(e,t),*metadata=reg(e,ptrtype());
    out(e,"    %s = get_global '%s'\n    %s = new ['String']\n    %s = %s\n",
        r,f->sym,metadata,metadata,quote(e->c,fmt(e->c,"%s_p0_a0_q0",callback_base_key(e->c,f))));
    out(e,"    %s = setprop '__cm_signature', %s\n",r,metadata);
    if(f->external)symbol(e->c,1,f->sym);
    return val(t,r);
}

static Cls *matching_class_array(Emit*e,Type target,Type source) {
    const char*pkg=e->f?e->f->pkg:"";
    Cls*destination=find_class(e->c,target.base,pkg);
    if(!class_array(source)||source.count!=target.count||
       find_class(e->c,source.base,pkg)!=destination)
        fail(e->c,et(e,0),"class array copy requires the same element type and extent");
    return destination;
}

static void require_class_copy(Emit*e,Cls*k,const char*operation) {
    if(k->noncopyable)
        fail(e->c,et(e,0),"%s of NonCopyable class '%s::%s' is forbidden; use a pointer/reference",operation,k->pkg,k->name);
}

static char *class_function(Emit*e,Cls*k,const char*operation) {
    char*symbol_name=fmt(e->c,"%s__%s",k->sym,operation);
    char*function=reg(e,ptrtype());
    require_class_copy(e,k,operation);
    out(e,"    %s = get_global '%s'\n",function,symbol_name);
    if(k->external)symbol(e->c,1,symbol_name);
    return function;
}

static Expr convert(Emit*e, Expr x, Type t) {
    char*r;
    if(t.function_id&&!t.ptr&&!t.count&&x.name) {
        Func*f=function_reference(e,x,t);
        if(!f)fail(e->c,et(e,0),"no function matches Fptr signature for '%s'",x.name);
        return emit_function_reference(e,f,t);
    }
    if(x.name&&eq(t.base,"Void")&&t.ptr==1&&!t.count) {
        Func*f=untyped_function_reference(e,x.name);
        if(!f)fail(e->c,et(e,0),"unknown function reference '%s'",x.name);
        return emit_function_reference(e,f,t);
    }
    x=readval(e, x);
    if(isvoid(t))fail(e->c,et(e,0),"cannot convert to Void");
    if(class_value(t)) {
        const char*pkg=e->f?e->f->pkg:"";
        Cls*destination=find_class(e->c,t.base,pkg);
        /* Opaque pointer casts must not erase the no-copy rule. Only a fresh value
           of this exact class may transfer construction ownership here. */
        if(destination&&destination->noncopyable&&
           (!x.fresh||find_class(e->c,x.t.base,pkg)!=destination))
            require_class_copy(e,destination,"copy initialization");
    }
    if(class_array(t)) {
        Cls*k=matching_class_array(e,t,x.t);
        if(!x.fresh) {
            char*cloner=class_function(e,k,"clone");
            r=reg(e,t);
            out(e,"    %s = '%s'(%s, %ld, %s)\n",r,helper(e,"class_array_clone"),x.r,t.count,cloner);
            x=val(t,r);x.fresh=1;
        }
        x.t=t;
        return own_temporary(e,x);
    }
    if(!isp(x.t)&&!isp(t)&&(x.t.num==3||t.num==3)) {
        Expr converted;
        if(t.num==3) {
            if(x.t.num==3){x.t=t;return x;}
            converted=extended_call(e,x.t.num?"from_double":x.t.uns&&x.t.bits==64?"from_u64":"from_i64",&x,1);
            converted.t=t;return converted;
        }
        if(t.bits==1)converted=extended_call(e,"to_bool",&x,1);
        else if(t.num)converted=extended_call(e,t.num==2?"to_float":"to_double",&x,1);
        else {
            int good=label(e),bad=label(e);
            converted=extended_call(e,t.uns?"to_u64":"to_i64",&x,1);
            converted.t=ti(64,t.uns);
            if(t.bits<64) {
                int64_t lower=t.uns?0:-(INT64_C(1)<<(t.bits-1));
                uint64_t upper=UINT64_C(1)<<(t.uns?t.bits:t.bits-1);
                out(e,"    if %s < %" PRId64 " goto L%d\n    if %s < %" PRIu64 " goto L%d\nL%d:\n    die 'Ldouble value cannot be represented by integer type'\nL%d:\n",
                    converted.r,lower,bad,converted.r,upper,good,bad,good);
            }
        }
        converted.t=t;return converted;
    }
    if(x.t.function_id&&!x.t.ptr&&!x.t.count&&eq(t.base,"Void")&&t.ptr==1&&!t.count) {x.t=t;return x;}
    if(t.function_id&&!t.ptr&&!t.count&&eq(x.t.base,"Void")&&x.t.ptr==1&&!x.zero) {
        int valid=label(e),bad=label(e);char*p=reg(e,ptrtype()),*text=fmt(e->c,"$S%d",e->reg[3]++);
        out(e,"    if_null %s, L%d\n    %s = getprop %s, '__cm_signature'\n    if_null %s, L%d\n    %s = %s\n",
            x.r,valid,p,x.r,p,bad,text,p);
        out(e,"    if %s == %s goto L%d\nL%d:\n    die 'incompatible managed function signature'\nL%d:\n",
            text,quote(e->c,type_key(e->c,t,e->f?e->f->pkg:"")),valid,bad,valid);
        x.t=t;return x;
    }
    if((t.function_id||x.t.function_id)&&!x.zero&&!(t.bits==1&&!isp(t))) {
        if(!t.function_id||!x.t.function_id||t.ptr!=x.t.ptr||t.count!=x.t.count||
           !callback_signature(e->c,&e->c->callbacks[t.function_id-1],&e->c->callbacks[x.t.function_id-1]))
            fail(e->c,et(e,0),"incompatible Fptr conversion");
        x.t=t;return x;
    }
    if (isvoid(t))fail(e->c, et(e, 0), "cannot convert to Void");
    if (isp(t)) {
        unsigned levels=(1u<<(x.t.ptr+(x.t.count?1:0)))-1u;
        if(!x.zero&&(x.t.quals&levels)&~t.quals)
            fail(e->c,et(e,0),"conversion discards Const qualification");
        if(!x.zero&&x.t.ptr==t.ptr&&t.ptr>1) {
            unsigned added=(t.quals&~x.t.quals)&levels;int level,above;
            for(level=0;level<t.ptr;level++)if(added&(1u<<level))
                for(above=level+1;above<t.ptr;above++)if(!(t.quals&(1u<<above)))
                    fail(e->c,et(e,0),"unsafe multilevel Const pointer conversion");
        }
        if (isp(x.t)&&!x.zero&&!eq(t.base, "Void")&&!eq(x.t.base, "Void")) {
            Cls*tc=find_class(e->c, t.base, e->f?e->f->pkg:"");
            Cls*sc=find_class(e->c, x.t.base, e->f?e->f->pkg:"");
            if (tc||sc) {
                if (!tc||!sc||(!derives(e->c, sc, tc)))fail(e->c, et(e, 0), "incompatible class conversion from '%s' to '%s'", x.t.base, t.base);
                if(class_array(x.t)&&!t.ptr)
                    fail(e->c,et(e,0),"a class array cannot be converted to a scalar class value");
                if(t.ptr&&x.t.ptr+(x.t.count?1:0)!=t.ptr+(t.count?1:0)&&
                   !(t.ptr==1&&class_value(x.t)&&x.fresh))
                    fail(e->c,et(e,0),"incompatible class reference depth");
                if(!t.ptr&&!t.count&&(!x.fresh||tc!=sc)) {
                    if(x.t.ptr&&!x.fresh)fail(e->c,et(e,0),"dereference a class pointer before value copying");
                    require_class_copy(e,tc,"copy initialization");
                    r=reg(e,t);
                    out(e,"    %s = '%s__clone'(%s)\n",r,tc->sym,x.r);
                    if(tc->external)symbol(e->c,1,fmt(e->c,"%s__clone",tc->sym));
                    x=val(t,r);x.fresh=1;return own_temporary(e,x);
                }
                if (t.ptr&&!x.t.ptr&&!x.t.count&&!x.fresh)fail(e->c, et(e, 0), "use '&' to take an object reference");
            }
            else {
                int tp=t.ptr+(t.count?1:0), sp=x.t.ptr+(x.t.count?1:0);
                if (tp!=sp||t.bits!=x.t.bits||t.num!=x.t.num)fail(e->c, et(e, 0), "pointer element types are incompatible");
            }
        }
        if (!isp(x.t)) {
            if (!x.zero)fail(e->c, et(e, 0), "integer-to-pointer conversion is forbidden");
            r=reg(e, t);
            out(e, "    null %s\n", r);
            return val(t, r);
        }
        x.t=t;
        return x.fresh&&owned_value(t)?own_temporary(e,x):x;
    }
    r=reg(e, t);
    if (!t.num&&t.bits==1) {
        Expr truth=boolean(e, x);
        out(e, "    %s = %s\n", r, truth.r);
        return val(t, r);
    }
    if (isp(x.t))fail(e->c, et(e, 0), "pointer-to-number conversion is forbidden");
    if(t.num==2&&!x.t.num) {
        out(e,"    %s = '%s'(%s, %d)\n",r,helper(e,"itof32"),x.r,x.t.uns);
    }
    else if (t.num&&!x.t.num&&x.t.uns&&x.t.bits==64) {
        /* Round-to-odd before halving avoids signed conversion and double
         * rounding for unsigned values above INT64_MAX. */
        int small=label(e), done=label(e);
        char *half=reg(e, ti(64, 0)), *lowbit=reg(e, ti(64, 0));
        out(e, "    if %s >= 0 goto L%d\n", x.r, small);
        out(e, "    lsr %s, %s, 1\n    band %s, %s, 1\n    bor %s, %s, %s\n",
            half, x.r, lowbit, x.r, half, half, lowbit);
        out(e, "    %s = %s\n    %s *= 2.0\n    goto L%d\nL%d:\n    %s = %s\nL%d:\n",
            r, half, r, done, small, r, x.r, done);
    }
    else if (!t.num&&x.t.num) {
        /* Truncate in a numeric register, check its target range, then use
         * Parrot's signed conversion only on representable INTVAL values. */
        const char *lower=t.uns?"0.0":t.bits==8?"-128.0":t.bits==16?"-32768.0":
                          t.bits==32?"-2147483648.0":"-9223372036854775808.0";
        const char *upper=t.uns?(t.bits==8?"256.0":t.bits==16?"65536.0":
                          t.bits==32?"4294967296.0":"18446744073709551616.0"):
                          (t.bits==8?"128.0":t.bits==16?"32768.0":
                          t.bits==32?"2147483648.0":"9223372036854775808.0");
        int negative=label(e), check=label(e), bad=label(e), done=label(e);
        char *truncated=reg(e, x.t);
        char *unsigned_half=NULL;
        if (t.bits==64) {
            char *upper_register=reg(e, x.t);
            emit_double_constant(e, upper_register,
                                 t.uns?18446744073709551616.0:9223372036854775808.0);
            upper=upper_register;
            if (!t.uns) {
                char *lower_register=reg(e, x.t);
                out(e, "    neg %s, %s\n", lower_register, upper_register);
                lower=lower_register;
            }
            else {
                unsigned_half=reg(e, x.t);
                emit_double_constant(e, unsigned_half, 9223372036854775808.0);
            }
        }
        out(e, "    if %s != %s goto L%d\n    if %s < 0.0 goto L%d\n",
            x.r, x.r, bad, x.r, negative);
        out(e, "    floor %s, %s\n    goto L%d\nL%d:\n    ceil %s, %s\nL%d:\n",
            truncated, x.r, check, negative, truncated, x.r, check);
        out(e, "    if %s < %s goto L%d\n    if %s >= %s goto L%d\n",
            truncated, lower, bad, truncated, upper, bad);
        if (t.uns&&t.bits==64) {
            int small=label(e);
            out(e, "    if %s < %s goto L%d\n",
                truncated, unsigned_half, small);
            out(e, "    %s -= %s\nL%d:\n", truncated, upper, small);
        }
        out(e, "    %s = %s\n    goto L%d\nL%d:\n",
            r, truncated, done, bad);
        out(e, "    die 'floating-point value cannot be represented by integer type'\nL%d:\n", done);
    }
    else {
        out(e, "    %s = %s\n", r, x.r);
    }
    narrow_integer(e, r, t);
    if(t.num==2)out(e,"    %s = '%s'(%s)\n",r,helper(e,"f32"),r);
    x=val(t, r);
    return x;
}

static char *boxed(Emit*e, Expr x) {
    x=readval(e, x);
    if (isp(x.t)||x.t.num==3)return x.r;
    {
        char*r=reg(e, ptrtype());
        out(e, "    %s = box %s\n", r, x.r);
        return r;
    }
}

static int class_assignable(Ctx*c,Cls*k) {
    int i;
    if(*k->base&&!class_assignable(c,find_class(c,k->base,k->pkg)))return 0;
    for(i=0;i<k->nf;i++) {
        Type t=k->fields[i].t;
        if(t.quals&(1u<<t.ptr))return 0;
        if(!t.ptr&&!t.bits&&!t.num&&!t.function_id&&!class_assignable(c,find_class(c,t.base,k->pkg)))return 0;
    }
    return 1;
}

static Expr storeval(Emit*e, Expr target, Expr value) {
    Expr v;
    if (!target.lv)fail(e->c, et(e, 0), "assignment needs an lvalue");
    if(!target.initializing&&(target.t.quals&(1u<<target.t.ptr)))
        fail(e->c,et(e,0),"assignment to Const-qualified object");
    if(!target.initializing&&class_array(target.t)) {
        Cls*k=matching_class_array(e,target.t,value.t);
        Expr destination=readval(e,target);
        char*assigner;
        require_class_copy(e,k,"array assignment");
        if(!class_assignable(e->c,k))fail(e->c,et(e,0),"assignment to a class array containing Const fields");
        value=readval(e,value);assigner=class_function(e,k,"assign");
        out(e,"    '%s'(%s, %s, %ld, %s)\n",helper(e,"class_array_assign"),
            destination.r,value.r,target.t.count,assigner);
        destination.lv=0;return destination;
    }
    if(!target.initializing&&!target.t.ptr&&!target.t.count&&!target.t.bits&&!target.t.num&&!target.t.function_id) {
        Cls*k=find_class(e->c,target.t.base,e->f?e->f->pkg:"");
        Cls*source=find_class(e->c,value.t.base,e->f?e->f->pkg:"");
        Expr destination=readval(e,target);
        if(!k||!source||!derives(e->c,source,k)||value.t.ptr||value.t.count)fail(e->c,et(e,0),"incompatible class value assignment");
        require_class_copy(e,k,"assignment");
        if(!class_assignable(e->c,k))fail(e->c,et(e,0),"assignment to a class containing Const fields");
        value=readval(e,value);
        out(e,"    '%s__assign'(%s, %s)\n",k->sym,destination.r,value.r);
        if(k->external)symbol(e->c,1,fmt(e->c,"%s__assign",k->sym));
        destination.lv=0;return destination;
    }
    v=convert(e, value, target.t);
    if (target.lv==1)out(e, "    %s[0] = %s\n", target.cell, v.r);
    else out(e, "    '%s'(%s, %s, %s)\n", helper(e, "set"), target.cell, target.index, boxed(e, v));
    if(target.lv==1&&target.t.count) {
        int standalone=label(e);
        char*parent=reg(e,ptrtype()),*data=reg(e,ptrtype());
        out(e,"    %s = getprop %s, '__cm_owner'\n    if_null %s, L%d\n"
            "    %s = %s['__data']\n    %s = setprop '__cm_owner', %s\nL%d:\n",
            parent,target.cell,parent,standalone,data,v.r,data,parent,standalone);
    }
    if(owned_value(target.t)){transfer_temporary(e,v);v.ownership=NULL;}
    return v;
}

static Expr addr(Emit*e, Expr x) {
    Type t=x.t;
    char*r;
    if(x.name)return x;
    if(class_array(t))fail(e->c,et(e,0),"use array decay or '&array[0]' for a class element reference");
    if (!t.ptr&&!t.count&&!t.bits&&!t.num&&!t.function_id) {
        if(x.lv==2) {
            t.ptr=1;r=reg(e,t);
            out(e,"    %s = '%s'(%s, %s)\n",r,helper(e,"class_offset"),x.cell,x.index);
            return val(t,r);
        }
        x=readval(e, x);
        x.t.ptr=1;
        x.lv=0;
        x.fresh=0;
        return x;
    }
    if (!x.lv)fail(e->c, et(e, 0), "address-of needs an lvalue");
    t.count=0;
    t.ptr++;
    r=reg(e, t);
    if (x.lv==1)out(e, "    %s = '%s'(%s, 0)\n", r, helper(e, "ptr"), x.cell);
    else out(e, "    %s = '%s'(%s, %s)\n", r, helper(e, "offset"), x.cell, x.index);
    return val(t, r);
}

static Var *findvar(Emit*e, const char*n) {
    int i;
    for (i=e->nv-1; i>=0; i--)if (eq(e->vars[i].name, n))return &e->vars[i];
    return NULL;
}

static Var *newvar(Emit*e, char*n, Type t) {
    Var*v;
    int i;
    if (e->nv>=CM_LIMIT_DECL)fail(e->c, et(e, 0), "local variable limit");
    if(e->nv==e->vcap) {
        int capacity=e->vcap*2;Var*grown;
        if(capacity>CM_LIMIT_DECL)capacity=CM_LIMIT_DECL;
        grown=alloc(e->c,(size_t)capacity*sizeof(Var));memcpy(grown,e->vars,(size_t)e->nv*sizeof(Var));
        e->vars=grown;e->vcap=capacity;
    }
    for (i=e->nv-1; i>=0&&e->vars[i].scope==e->scope; i--)if (eq(e->vars[i].name, n))fail(e->c, et(e, 0), "duplicate local '%s'", n);
    v=&e->vars[e->nv++];
    v->name=n;
    v->t=t;
    v->scope=e->scope;
    v->cell=reg(e, ptrtype());
    out(e, "    %s = new ['ResizablePMCArray']\n", v->cell);
    return v;
}

static Expr variable(Emit*e, const char*n) {
    Var*v=findvar(e, n);
    Expr x= {
        0
    };
    int i;
    if (v) {
        x.t=v->t;
        x.lv=1;
        x.cell=v->cell;
        return x;
    }
    if (eq(n, "This")||eq(n, "this")) {
        if (!e->cls)fail(e->c, et(e, 0), "This outside a method");
        x.t=base_type(e->c, e->cls->name);
        x.r=e->self;
        return x;
    }
    if (e->cls) {
        Field*f=find_field(e->c, e->cls, n);
        if (f) {
            access_member(e, f->access, f->owner, f->pkg, n);
            x.t=f->t;
            x.lv=1;
            x.cell=reg(e, ptrtype());
            out(e, "    %s = %s[%s]\n", x.cell, e->self, quote(e->c, n));
            return x;
        }
    }
    {
        Global*found=NULL;
        const char*pkg=e->f?e->f->pkg:"";
        for(i=0;i<e->c->ng;i++)if(eq(e->c->globals[i].name,n)&&eq(e->c->globals[i].pkg,pkg)){found=&e->c->globals[i];break;}
        if(!found)for(i=0;i<e->c->ng;i++) {
            Global*g=&e->c->globals[i];size_t len=strlen(g->pkg);
            int qualified=!strncmp(n,g->pkg,len)&&n[len]==':'&&n[len+1]==':'&&eq(n+len+2,g->name);
            if(!eq(g->name,n)&&!qualified)continue;
            if(qualified){found=g;break;}
            if(found)fail(e->c,et(e,0),"ambiguous global '%s'",n);
            found=g;
        }
        if(found) {
            x.t=found->t;x.lv=1;x.cell=reg(e,ptrtype());
            if(found->t.storage==2)out(e,"    %s = '%s'()\n",x.cell,found->sym);
            else out(e,"    %s = get_global '%s'\n",x.cell,found->sym);
            if(found->external)symbol(e->c,1,found->sym);
            return x;
        }
    }
    {
        EnumValue*v=find_enum_value(e->c,n,e->f?e->f->pkg:"");
        if(v) {
            EnumDecl*d=&e->c->enums[v->enumeration];
            x.t=ti(32,0);x.t.base=fmt(e->c,"%s::%s",d->pkg,d->name);x.t.enum_id=v->enumeration+1;
            x.r=reg(e,x.t);out(e,"    %s = %" PRId64 "\n",x.r,v->value);return x;
        }
    }
    x.name=(char*)n;
    if(eq(n,"cout")||eq(n,"cin")) {
        for(i=0;i<e->c->nf;i++)if(!*e->c->func[i].owner&&eq(e->c->func[i].name,n))return x;
        x.t=tv();x.stream=eq(n,"cout")?1:2;
    }
    return x;
}

static char *decode_string(Ctx*c, Tok*t, size_t*len) {
    const char*p=t->s+1, *end=t->s+strlen(t->s)-1;
    char*b=alloc(c, strlen(t->s)+1);
    size_t n=0;
    while (p<end) {
        unsigned char ch=(unsigned char)*p++;
        if (ch=='\\') {
            int k=0;
            ch=(unsigned char)*p++;
            if (ch=='n')ch='\n';
            else if (ch=='r')ch='\r';
            else if (ch=='t')ch='\t';
            else if (ch=='0')ch=0;
            else if (ch=='a')ch='\a';
            else if (ch=='b')ch='\b';
            else if (ch=='f')ch='\f';
            else if (ch=='v')ch='\v';
            else if (ch=='x') {
                unsigned z=0;
                while (p<end&&isxdigit((unsigned char)*p)&&k<2) {
                    unsigned d=(unsigned)(isdigit((unsigned char)*p)?*p-'0':tolower((unsigned char)*p)-'a'+10);
                    z=z*16+d;
                    p++;
                    k++;
                }
                if (!k)fail(c, t, "invalid hex escape");
                ch=(unsigned char)z;
            }
            else if (ch!='\\'&&ch!='\''&&ch!='"')fail(c, t, "unsupported escape");
        }
        b[n++]=(char)ch;
    }
    *len=n;
    return b;
}

static Expr literal(Emit*e) {
    Tok*t=et(e, 0);
    Expr x;
    char*r;
    e->pos++;
    if (t->kind==2) {
        char*end;
        int hexadecimal=!strncmp(t->s,"0x",2)||!strncmp(t->s,"0X",2);
        int floating=(strchr(t->s, '.')||(hexadecimal?(strchr(t->s,'p')||strchr(t->s,'P')):(strchr(t->s,'e')||strchr(t->s,'E'))));
        size_t text_length=strlen(t->s);
        if(floating&&text_length&&(t->s[text_length-1]=='L'||t->s[text_length-1]=='l')) {
            char*text=strn(e->c,t->s,text_length-1),*endptr,*data=reg(e,ptrtype()),*pointer=reg(e,ptrtype());
            long double parsed;size_t i;Type chars=base_type(e->c,"Char");Expr argument;
            if(cm_host_ldouble_uses_portable()) {
                cm_ext80 exact;enum cm_ext80_class klass;
                if(cm_ext80_parse(text,&exact)!=CM_EXT80_PARSE_OK||!cm_ext80_classify(exact,&klass)||klass<CM_EXT80_ZERO)
                    fail(e->c,t,"invalid Ldouble literal or portable parser range/limit");
            } else {
                errno=0;parsed=strtold(text,&endptr);
                if(*endptr||!isfinite(parsed)||(errno&&!(errno==ERANGE&&parsed!=0.0L)))fail(e->c,t,"invalid Ldouble literal");
            }
            chars.ptr=1;out(e,"    %s = new ['ResizablePMCArray']\n",data);
            for(i=0;i<text_length;i++)out(e,"    %s[%zu] = %u\n",data,i,(unsigned char)text[i]);
            out(e,"    %s = '%s'(%s,0)\n",pointer,helper(e,"ptr"),data);
            argument=val(chars,pointer);return extended_call(e,"parse",&argument,1);
        }
        if (floating) {
            double d;
            int single=text_length&&(t->s[text_length-1]=='f'||t->s[text_length-1]=='F');
            char*text=single?strn(e->c,t->s,text_length-1):t->s;
            Type ty=tv();
            ty.base=single?"Float":"Double";
            ty.num=single?2:1;
            errno=0;
            /* strtof rounds the exact source directly to binary32. Parsing
               through Double first would incorrectly round midpoint cases. */
            d=single?(double)strtof(text,&end):strtod(text,&end);
            if (*end||!isfinite(d)||(errno&&!(errno==ERANGE&&(single||d!=0.0))))
                fail(e->c, t, "invalid or overflowing %s literal '%s'",single?"Float":"Double",t->s);
            r=reg(e, ty);
            emit_double_constant(e, r, d);
            return val(ty, r);
        }
        else {
            uint64_t n;
            Type ty;
            if(!parse_integer_literal(t->s,&n,&ty))fail(e->c,t,"invalid or overflowing integer literal '%s'",t->s);
            r=reg(e, ty);
            out(e, "    %s = %" PRId64 "\n", r, (int64_t)n);
            x=val(ty, r);
            x.zero=n==0;
            return x;
        }
    }
    if (t->kind==4) {
        size_t n;
        char*b=decode_string(e->c, t, &n);
        if (n!=1)fail(e->c, t, "character literal must encode exactly one byte");
        r=reg(e, ti(32, 0));
        out(e, "    %s = %u\n", r, (unsigned char)b[0]);
        return val(ti(32, 0), r);
    }
    if (t->kind==3) {
        size_t n, i;
        char*b=decode_string(e->c, t, &n);
        Type ty=base_type(e->c, "Char");
        char*data=reg(e, ptrtype());
        ty.ptr=1;
        r=reg(e, ty);
        out(e, "    %s = new ['ResizablePMCArray']\n", data);
        for (i=0; i<=n; i++) {
            int byte=i==n?0:(unsigned char)b[i];
            out(e, "    %s[%zu] = %d\n", data, i, byte>=128?byte-256:byte);
        }
        out(e, "    %s = '%s'(%s, 0)\n", r, helper(e, "ptr"), data);
        return val(ty, r);
    }
    fail(e->c, t, "invalid literal");
    return val(tv(), NULL);
}

static Type common(Type a, Type b) {
    Type t;
    if (a.num||b.num) {
        t=tv();
        t.num=(a.num==3||b.num==3)?3:(a.num==1||b.num==1)?1:2;
        t.base=t.num==3?"Ldouble":t.num==2?"Float":"Double";
        return t;
    }
    if (a.bits<32) {
        a.bits=32;
        a.uns=0;
    }
    if (b.bits<32) {
        b.bits=32;
        b.uns=0;
    }
    t=a.bits>=b.bits?a:b;
    if (t.bits<32) {
        t.bits=32;
        t.uns=0;
    }
    if (a.bits==b.bits)t.uns=a.uns||b.uns;
    t.enum_id=0;t.quals=0;
    return t;
}

static Expr operator_call(Emit*e,const char*op,Expr left,Expr right,int*handled);

static void check_pointer_offset(Emit*e,Expr offset) {
    if(offset.t.uns&&offset.t.bits==64) {
        int valid=label(e);
        /* Managed offsets use signed Parrot INTVAL. Preserve the source
         * unsigned range instead of interpreting its high bit as a minus. */
        out(e,"    if %s >= 0 goto L%d\n    die 'unsigned offset outside managed allocation'\nL%d:\n",
            offset.r,valid,valid);
    }
}

static Expr binary(Emit*e, const char*op, Expr a, Expr b) {
    Type ty;
    char*r;
    int cmp=eq(op, "==")||eq(op, "!=")||eq(op, "<")||eq(op, ">")||eq(op, "<=")||eq(op, ">=");
    if(class_value(a.t)&&a.t.base) {
        int handled;Expr result=operator_call(e,op,a,b,&handled);if(handled)return result;
    }
    if(a.name&&b.t.function_id)a=convert(e,a,b.t);
    if(b.name&&a.t.function_id)b=convert(e,b,a.t);
    a=readval(e, a);
    b=readval(e, b);
    if (isp(a.t)||isp(b.t)) {
        if (!isp(a.t)&&a.zero)a=convert(e, a, b.t);
        if (!isp(b.t)&&b.zero)b=convert(e, b, a.t);
        if ((eq(op, "+")||eq(op, "-"))&&isp(a.t)&&!isp(b.t)) {
            Expr off=b;
            if(b.t.num)fail(e->c,et(e,0),"pointer offset must be an integer");
            check_pointer_offset(e,b);
            r=reg(e, a.t);
            if (eq(op, "-")) {
                off.r=reg(e, ti(64, 0));
                out(e, "    %s = neg %s\n", off.r, b.r);
            }
            out(e, "    %s = '%s'(%s, %s)\n", r,
                helper(e,class_reference(a.t)||class_array(a.t)?"class_offset":"offset"), a.r, off.r);
            if(a.t.count){a.t.count=0;a.t.ptr++;}
            return val(a.t, r);
        }
        if (!isp(a.t)||!isp(b.t)||(!eq(op, "==")&&!eq(op, "!=")))fail(e->c, et(e, 0), "unsupported pointer operation '%s'", op);
        r=reg(e, ti(32, 0));
        out(e, "    %s = '%s'(%s, %s)\n", r, helper(e, "ptreq"), a.r, b.r);
        if (eq(op, "!="))out(e, "    not %s, %s\n", r, r);
        return val(ti(32, 0), r);
    }
    if(a.t.num==3||b.t.num==3) {
        Expr args[2],answer;
        args[0]=convert(e,a,base_type(e->c,"Ldouble"));args[1]=convert(e,b,base_type(e->c,"Ldouble"));
        if(cmp) {
            answer=extended_call(e,"compare",args,2);r=reg(e,ti(32,0));
            if(eq(op,"==")||eq(op,"!="))out(e,"    %s %s, %s, 0\n",eq(op,"==")?"iseq":"isne",r,answer.r);
            else if(eq(op,"<")||eq(op,">"))out(e,"    iseq %s, %s, %d\n",r,answer.r,eq(op,"<")?-1:1);
            else {
                int done=label(e);
                out(e,"    %s = 0\n    if %s == 2 goto L%d\n    %s %s, %s, 0\nL%d:\n",
                    r,answer.r,done,eq(op,"<=")?"isle":"isge",r,answer.r,done);
            }
            return val(ti(32,0),r);
        }
        if(!eq(op,"+")&&!eq(op,"-")&&!eq(op,"*")&&!eq(op,"/"))fail(e->c,et(e,0),"integer operator on Ldouble");
        return extended_call(e,eq(op,"+")?"add":eq(op,"-")?"sub":eq(op,"*")?"mul":"div",args,2);
    }
    if(eq(op,"<<<")||eq(op,">>>")) {
        char*count,*inverse,*left,*right;
        if(a.t.num||b.t.num)fail(e->c,et(e,0),"rotation requires integer operands");
        ty=ti(64,1);a=convert(e,a,ty);b=convert(e,b,ti(64,0));
        count=reg(e,ti(64,0));inverse=reg(e,ti(64,0));left=reg(e,ty);right=reg(e,ty);r=reg(e,ty);
        out(e,"    band %s, %s, 63\n    neg %s, %s\n    band %s, %s, 63\n",count,b.r,inverse,count,inverse,inverse);
        out(e,"    shl %s, %s, %s\n    lsr %s, %s, %s\n    bor %s, %s, %s\n",
            left,a.r,eq(op,"<<<")?count:inverse,right,a.r,eq(op,"<<<")?inverse:count,r,left,right);
        return val(ty,r);
    }
    if (eq(op, "<<")||eq(op, ">>")) {
        ty=a.t;
        if (ty.bits<32) {
            ty=ti(32, 0);
        }
        if (ty.num||b.t.num)fail(e->c, et(e, 0), "shift requires integers");
        a=convert(e, a, ty);
        b=convert(e, b, ti(64, 0));
    }
    else {
        ty=common(a.t, b.t);
        a=convert(e, a, ty);
        b=convert(e, b, ty);
    }
    r=reg(e, cmp?ti(32, 0):ty);
    if (cmp) {
        const char*code=eq(op, "==")?"iseq":eq(op, "!=")?"isne":eq(op, "<")?"islt":eq(op, ">")?"isgt":eq(op, "<=")?"isle":"isge";
        if (ty.uns&&ty.bits==64&&!eq(op, "==")&&!eq(op, "!=")) {
            char*ar=reg(e, ti(64, 0)), *br=reg(e, ti(64, 0));
            out(e, "    bxor %s, %s, -9223372036854775808\n    bxor %s, %s, -9223372036854775808\n", ar, a.r, br, b.r);
            a.r=ar;
            b.r=br;
        }
        out(e, "    %s %s, %s, %s\n", code, r, a.r, b.r);
        return val(ti(32, 0), r);
    }
    if ((eq(op, "&")||eq(op, "|")||eq(op, "^")||eq(op, "<<")||eq(op, ">>")||eq(op, "%"))&&ty.num)fail(e->c, et(e, 0), "integer operator on Double");
    if (eq(op, "/")||eq(op, "%")) {
        if (ty.uns&&ty.bits==64) {
            out(e, "    %s = '%s'(%s, %s, %d)\n", r, helper(e, "udiv"), a.r, b.r, eq(op, "%"));
        }
        else {
            int l=label(e);
            out(e, "    unless %s goto L%d\n", b.r, l);
            if (!ty.num&&!ty.uns&&(ty.bits==32||ty.bits==64)) {
                int safe=label(e);
                const char *minimum=ty.bits==64?"-9223372036854775808":"-2147483648";
                out(e, "    if %s != %s goto L%d\n    if %s != -1 goto L%d\n    die 'integer division overflow'\nL%d:\n", a.r, minimum, safe, b.r, safe, safe);
            }
            out(e, "    div %s, %s, %s\n", r, a.r, b.r);
            if (eq(op, "%"))out(e, "    mul %s, %s, %s\n    sub %s, %s, %s\n", r, r, b.r, r, a.r, r);
            {
                int done=label(e);
                out(e, "    goto L%d\nL%d:\n    die 'division by zero'\nL%d:\n", done, l, done);
            }
        }
    }
    else {
        const char*code=eq(op, "+")?"add":eq(op, "-")?"sub":eq(op, "*")?"mul":eq(op, "&")?"band":eq(op, "|")?"bor":eq(op, "^")?"bxor":eq(op, "<<")?"shl":eq(op, ">>")?(ty.uns?"lsr":"shr"):NULL;
        if (!code)fail(e->c, et(e, 0), "unsupported operator '%s'", op);
        if (eq(op, "<<")||eq(op, ">>")) {
            int good=label(e);
            out(e, "    if %s < 0 goto L%d\n    if %s < %d goto L%d\nL%d:\n    die 'shift count out of range'\nL%d:\n", b.r, good, b.r, ty.bits, good+1, good, good+1);
            e->label++;
        }
        out(e, "    %s %s, %s, %s\n", code, r, a.r, b.r);
    }
    return convert(e, val(ty, r), ty);
}

/* Overload selection compares per-argument conversion ranks. A candidate
 * wins only when it is no worse for every argument and strictly better for
 * at least one; summing ranks would silently choose ambiguous calls. */
static int conversion_rank(Emit*e, Expr x, Type t, const char*pkg) {
    int sp=x.t.ptr+(x.t.count?1:0),tp=t.ptr+(t.count?1:0);
    if(x.name) {
        if(!t.function_id||t.ptr||t.count)return -1;
        return function_reference(e,x,t)?0:-1;
    }
    if(isvoid(x.t)||isvoid(t))return -1;
    if(class_array(t)) {
        if(!class_array(x.t)||x.t.count!=t.count)return -1;
        return find_class(e->c,x.t.base,e->f?e->f->pkg:"")==find_class(e->c,t.base,pkg)?0:-1;
    }
    if(t.function_id||x.t.function_id) {
        if(x.t.function_id&&!x.t.ptr&&!x.t.count&&eq(t.base,"Void")&&t.ptr==1&&!t.count)return 3;
        if(x.zero&&t.function_id)return 3;
        if(!t.function_id||!x.t.function_id||t.ptr!=x.t.ptr||t.count!=x.t.count)return -1;
        return callback_signature(e->c,&e->c->callbacks[t.function_id-1],&e->c->callbacks[x.t.function_id-1])?0:-1;
    }
    if(isp(t)) {
        Cls*sc,*tc;
        if(x.zero)return 3;
        if(!isp(x.t))return -1;
        if((x.t.quals&((1u<<sp)-1u))&~t.quals)return -1;
        if(eq(t.base,"Void")&&tp==1)return 4;
        if(eq(x.t.base,"Void")&&sp==1)return 4;
        if(sp!=tp)return -1;
        if(x.t.bits||x.t.num||t.bits||t.num) {
            if(x.t.bits!=t.bits||x.t.num!=t.num)return -1;
            return x.t.uns==t.uns?0:2;
        }
        sc=find_class(e->c,x.t.base,e->f?e->f->pkg:"");
        tc=find_class(e->c,t.base,pkg);
        if(!sc||!tc||!derives(e->c,sc,tc))return -1;
        return sc==tc?(class_array(x.t)&&class_reference(t)?1:0):2;
    }
    if(isp(x.t))return -1;
    if(x.t.bits==t.bits&&x.t.uns==t.uns&&x.t.num==t.num&&x.t.enum_id==t.enum_id)return 0;
    if(x.t.enum_id&&!t.enum_id&&t.bits==32&&!t.uns)return 1;
    if((!x.t.num&&x.t.bits<32&&t.bits==32&&!t.uns)||
       (x.t.num==2&&t.num==1)||(x.t.num==1&&t.num==3))return 1;
    if(!x.t.num&&!t.num) {
        if(t.bits>x.t.bits)return x.t.uns==t.uns?2:3;
        return 3;
    }
    if(x.t.num&&t.num)return x.t.num==2&&t.num==3?2:3;
    return 4;
}

static int function_scope(Emit*e,Func*f,const char*n,const char*pkg,Cls*owner) {
    if(f->dtor)return 0;
    if(owner) {
        Cls*k=owner;
        if(!eq(f->name,n))return 0;
        while(k) {
            if(eq(f->owner,k->name)&&eq(f->pkg,k->pkg))return 1;
            k=*k->base?find_class(e->c,k->base,k->pkg):NULL;
        }
        return 0;
    }
    if(*f->owner)return 0;
    if(strstr(n,"::")) {
        size_t len=strlen(f->pkg);
        return !strncmp(n,f->pkg,len)&&n[len]==':'&&n[len+1]==':'&&eq(n+len+2,f->name);
    }
    return eq(f->name,n)&&(pkg==NULL||eq(f->pkg,pkg));
}

static Func *resolve_call(Emit*e,const char*n,const char*pkg,Cls*owner,Expr*args,int count) {
    Func*viable[CM_LIMIT_DECL];
    int total=0,i,j,k,preferred=0,winner=-1;
    if(!owner&&!strstr(n,"::")) {
        for(i=0;i<e->c->nf;i++)if(function_scope(e,&e->c->func[i],n,pkg,NULL))preferred=1;
    }
    for(i=0;i<e->c->nf;i++) {
        Func*f=&e->c->func[i];
        if(!function_scope(e,f,n,preferred?pkg:NULL,owner)||count<f->required||count>f->np)continue;
        for(j=0;j<count;j++)if(conversion_rank(e,args[j],f->params[j].t,f->pkg)<0)break;
        if(j==count)viable[total++]=f;
    }
    for(i=0;i<total;i++) {
        int dominated=0;
        for(j=0;j<total&&!dominated;j++)if(i!=j) {
            int better=0,worse=0;
            for(k=0;k<count;k++) {
                int a=conversion_rank(e,args[k],viable[j]->params[k].t,viable[j]->pkg);
                int b=conversion_rank(e,args[k],viable[i]->params[k].t,viable[i]->pkg);
                better|=a<b;worse|=a>b;
            }
            if(!better&&!worse&&owner&&same_signature(e->c,viable[j],viable[i])) {
                Cls*a=find_class(e->c,viable[j]->owner,viable[j]->pkg);
                Cls*b=find_class(e->c,viable[i]->owner,viable[i]->pkg);
                if(a!=b&&derives(e->c,a,b))better=1;
            }
            if(better&&!worse)dominated=1;
        }
        if(!dominated) {
            if(winner>=0)fail(e->c,et(e,0),"ambiguous overload '%s' with %d arguments",n,count);
            winner=i;
        }
    }
    return winner<0?NULL:viable[winner];
}

static int prepare_arguments(Emit*e,Func*f,Expr*args,int n) {
    int i;
    for(i=0;i<n;i++)args[i]=convert(e,args[i],f->params[i].t);
    for(;i<f->np;i++) {
        int pos=e->pos,end=e->end,nv=e->nv;
        Func*oldf=e->f;
        Cls*oldcls=e->cls;
        char*oldself=e->self,*oldpkg=e->c->pkg;
        e->pos=f->params[i].init;e->end=f->params[i].end;
        e->f=f;e->cls=NULL;e->self=NULL;e->nv=0;e->c->pkg=f->pkg;
        args[i]=convert(e,expr(e,1),f->params[i].t);
        if(e->pos!=e->end)fail(e->c,et(e,0),"invalid default argument for '%s'",f->name);
        e->pos=pos;e->end=end;e->nv=nv;e->f=oldf;e->cls=oldcls;e->self=oldself;e->c->pkg=oldpkg;
    }
    return f->np;
}

static Expr invoke_function(Emit*e,Func*f,const char*self,Expr*args,int n) {
    char*r=NULL;int i;
    if (*f->owner)access_member(e, f->access, f->owner, f->pkg, f->name);
    if (f->ctor||f->dtor)fail(e->c, et(e, 0), "constructor/destructor cannot be called as a normal function");
    n=prepare_arguments(e,f,args,n);
    if (f->external&&!f->pure)symbol(e->c, 1, f->sym);
    if (!isvoid(f->ret))r=reg(e, f->ret);
    if (self)out(e, "    '%s'(%s)\n", helper(e, "alive"), self);
    if(f->virtual_method&&self) {
        char*method=reg(e,ptrtype());
        int valid=label(e);
        out(e,"    %s = %s[%s]\n    unless_null %s, L%d\n    die 'pure virtual method call'\nL%d:\n",
            method,self,quote(e->c,f->slot),method,valid,valid);
        for(i=0;i<n;i++)transfer_temporary(e,args[i]);
        out(e,"    %s%s%s(",r?r:"",r?" = ":"",method);
    }
    else {
        for(i=0;i<n;i++)transfer_temporary(e,args[i]);
        out(e, "    %s%s'%s'(", r?r:"", r?" = ":"", f->sym);
    }
    if (self)out(e, "%s%s", self, n?", ":"");
    for (i=0; i<n; i++)out(e, "%s%s", i?", ":"", args[i].r);
    out(e, ")\n");
    {Expr result=val(f->ret,r?r:"0");result.fresh=owned_value(f->ret);return result.fresh?own_temporary(e,result):result;}
}

static Expr operator_call(Emit*e,const char*op,Expr left,Expr right,int*handled) {
    const char*code=operation_code(op);Cls*k;Func*f;Expr args[CM_LIMIT_PARAMS];
    *handled=0;if(!code)return val(tv(),"0");
    k=find_class(e->c,left.t.base,e->f?e->f->pkg:"");if(!k)return val(tv(),"0");
    args[0]=right;f=resolve_call(e,fmt(e->c,"__cm_operation_%s",code),k->pkg,k,args,1);
    if(!f)return val(tv(),"0");
    *handled=1;left=readval(e,left);
    return invoke_function(e,f,left.r,args,1);
}

static Expr host_call(Emit*e,const HostIntrinsic*h,Expr*args,int n) {
    int i;
    size_t fixed=strlen(h->arguments);
    int formatted=fixed&&h->arguments[fixed-1]=='*';
    Type result=tv();
    char*array,*types,*boxed_result,*r;
    if(formatted) {
        fixed--;
        if((size_t)n<fixed||(size_t)n>fixed+CM_HOST_MAX_FORMAT_ARGS)
            fail(e->c,et(e,0),"host intrinsic '%s' requires %zu fixed arguments and at most %u typed format arguments",
                h->name,fixed,(unsigned)CM_HOST_MAX_FORMAT_ARGS);
    }
    else if((size_t)n!=fixed)fail(e->c,et(e,0),"host intrinsic '%s' requires %zu arguments",h->name,fixed);
    array=reg(e,ptrtype());types=reg(e,ptrtype());
    out(e,"    %s = new ['ResizablePMCArray']\n    %s = new ['ResizablePMCArray']\n",array,types);
    for(i=0;i<n;i++) {
        char code=(size_t)i<fixed?h->arguments[i]:'*';
        Type t=args[i].t;
        int pointer=t.ptr+(t.count?1:0);
        if(code=='*') {
            if(args[i].name||t.function_id||isvoid(t))
                fail(e->c,et(e,0),"typed format argument %d must be a scalar or managed Char string",i+1);
            if(isp(t)) {
                if(pointer!=1||t.bits!=8||t.num)
                    fail(e->c,et(e,0),"typed format argument %d must be a scalar or managed Char string",i+1);
                code='s';
            }
            else code=t.num==3?'l':t.num?'n':t.uns?'u':'i';
        }
        if(code=='i'||code=='u'||code=='n') {
            if(isp(t))fail(e->c,et(e,0),"host intrinsic '%s' argument %d requires a number",h->name,i+1);
            args[i]=convert(e,args[i],code=='n'?base_type(e->c,"Double"):ti(64,code=='u'));
        }
        else if(code=='l') {
            if(isp(t))fail(e->c,et(e,0),"host Ldouble argument requires a numeric value");
            args[i]=convert(e,args[i],base_type(e->c,"Ldouble"));
        }
        else if(code=='h') {
            if(!args[i].zero&&(!eq(t.base,"Void")||pointer!=1))fail(e->c,et(e,0),"host intrinsic '%s' argument %d requires an opaque Void* handle",h->name,i+1);
            args[i]=convert(e,args[i],ptrtype());
        }
        else if(code=='a') {
            Cls*collection=find_class(e->c,t.base,e->f?e->f->pkg:"");
            char*object;
            if(t.ptr!=1||t.count||t.function_id||!collection||
               !eq(collection->pkg,"Sys::IO")||!eq(collection->name,"FormatArguments"))
                fail(e->c,et(e,0),"host intrinsic '%s' argument %d requires Sys::IO::FormatArguments*",h->name,i+1);
            object=reg(e,ptrtype());
            out(e,"    %s = '%s'(%s,0)\n",object,helper(e,"class_get"),args[i].r);
            out(e,"    '%s'(%s)\n",helper(e,"format_arguments"),object);
            args[i].r=object;
        }
        else {
            int valid=pointer==1;
            if(code=='I')valid=valid&&!t.num&&!t.uns&&(t.bits==32||t.bits==64);
            else if(code=='N')valid=valid&&t.num==1;
            else valid=valid&&t.bits==8&&!t.num;
            if(!valid)fail(e->c,et(e,0),"host intrinsic '%s' argument %d has incompatible managed pointer type",h->name,i+1);
            if((code=='B'||code=='I'||code=='N')&&(t.quals&1u))fail(e->c,et(e,0),"host intrinsic '%s' cannot write through Const pointer",h->name);
            /* The gateway owns null-argument policy (including free(NULL)).
             * Keep offset/lifetime checks for every non-null managed pointer. */
            {
                int valid=label(e);out(e,"    if_null %s, L%d\n    '%s'(%s,0)\nL%d:\n",args[i].r,valid,helper(e,"offset"),args[i].r,valid);
            }
        }
        out(e,"    %s[%d] = %s\n",array,i,boxed(e,args[i]));
        out(e,"    %s[%d] = %s\n",types,i,quote(e->c,
            code=='I'?(t.bits==32?"I32*":"I64*"):code=='N'?"Double*":
            code=='h'?"Void*":code=='a'?"Sys::IO::FormatArguments*":
            code=='i'?"I64":code=='u'?"U64":code=='n'?"Double":code=='l'?"Ldouble":"Char*"));
    }
    boxed_result=reg(e,ptrtype());
    out(e,"    %s = '%s'(%s, %s, %s)\n",boxed_result,helper(e,"host"),quote(e->c,h->name),array,types);
    if(h->result=='v')return val(tv(),"0");
    if(h->result=='i')result=ti(64,0);
    else if(h->result=='n')result=base_type(e->c,"Double");
    else if(h->result=='l')result=base_type(e->c,"Ldouble");
    else if(h->result=='s'){result=base_type(e->c,"Char");result.ptr=1;}
    else if(h->result=='h')result=ptrtype();
    else fail(e->c,et(e,0),"invalid compiler host descriptor");
    if(isp(result)||result.num==3)return val(result,boxed_result);
    r=reg(e,result);out(e,"    %s = %s\n",r,boxed_result);
    return val(result,r);
}

static Expr auto_access(Emit*e,Cls*k,Expr receiver,const char*name,Expr*args,int n,int*handled) {
    Field*f=NULL;
    Expr target={0};
    int setter=!strncmp(name,"Set@",4),getter=!strncmp(name,"Get@",4),i,index=0;
    *handled=0;
    if(!receiver.self)return val(tv(),"0");
    if(setter||getter) {
        f=find_field(e->c,k,name+4);
        if(!f||f->access!=2||f->blocked)fail(e->c,et(e,0),"automatic accessor is unavailable for '%s'",name+4);
        if(n!=(setter?1:0))fail(e->c,et(e,0),"automatic accessor '%s' requires %d arguments",name,setter?1:0);
        out(e,"    '%s'(%s)\n",helper(e,"alive"),receiver.self);
        target.t=f->t;target.cell=reg(e,ptrtype());target.lv=1;
        if(receiver.t.quals&1u)target.t.quals|=1u<<target.t.ptr;
        out(e,"    %s = %s[%s]\n",target.cell,receiver.self,quote(e->c,f->name));
        *handled=1;
        if(setter){storeval(e,target,args[0]);return val(tv(),"0");}
        target=readval(e,target);target.lv=0;target.cell=NULL;return target;
    }
    if(!eq(name,"Getall")&&!eq(name,"Setall"))return val(tv(),"0");
    if(!k->public_data)fail(e->c,et(e,0),"class '%s' has no automatic public-data fields",k->name);
    {
        Cls*d=&e->c->cls[k->public_data-1];
        Expr data={0};
        int from_record=0;
        require_class_copy(e,d,name);
        *handled=1;
        out(e,"    '%s'(%s)\n",helper(e,"alive"),receiver.self);
        if(eq(name,"Getall")) {
            if(n)fail(e->c,et(e,0),"Getall requires no arguments");
            data.t=base_type(e->c,fmt(e->c,"%s::%s",d->pkg,d->name));data.r=reg(e,data.t);data.fresh=1;
            if(d->external)symbol(e->c,1,d->sym);
            out(e,"    %s = '%s'(1)\n",data.r,d->sym);
            data=own_temporary(e,data);
        }
        else {
            if(receiver.t.quals&1u)fail(e->c,et(e,0),"Setall through Const-qualified object");
            if(n==1&&find_class(e->c,args[0].t.base,e->f?e->f->pkg:"")==d) {
                data=readval(e,args[0]);from_record=1;
                out(e,"    '%s'(%s)\n",helper(e,"alive"),data.r);
            }
            else if(n!=d->nf)fail(e->c,et(e,0),"Setall requires %d field values or one public-data record",d->nf);
        }
        for(i=0;i<k->nf;i++) {
            Expr value={0};char*source,*destination;
            f=&k->fields[i];if(f->access!=2||f->blocked)continue;
            target.t=f->t;target.lv=1;target.initializing=eq(name,"Getall");
            destination=eq(name,"Getall")?data.r:receiver.self;
            target.cell=reg(e,ptrtype());
            out(e,"    %s = %s[%s]\n",target.cell,destination,quote(e->c,f->name));
            if(eq(name,"Getall")||from_record) {
                source=eq(name,"Getall")?receiver.self:data.r;
                value.t=f->t;value.lv=1;value.cell=reg(e,ptrtype());
                out(e,"    %s = %s[%s]\n",value.cell,source,quote(e->c,f->name));
            }
            else value=args[index];
            if(f->t.count) {
                Expr to=readval(e,target),from=readval(e,value);
                if(!target.initializing&&(f->t.quals&1u))fail(e->c,et(e,0),"Setall cannot assign Const array fields");
                if(class_array(f->t)) {
                    Cls*element=matching_class_array(e,f->t,from.t);
                    char*assigner;
                    if(!target.initializing&&!class_assignable(e->c,element))
                        fail(e->c,et(e,0),"Setall cannot assign class arrays containing Const fields");
                    assigner=class_function(e,element,"assign");
                    out(e,"    '%s'(%s, %s, %ld, %s)\n",helper(e,"class_array_assign"),to.r,from.r,f->t.count,assigner);
                }else out(e,"    '%s'(%s, %s, %ld)\n",helper(e,"copy_array"),to.r,from.r,f->t.count);
            }
            else if(class_value(f->t)&&target.initializing) {
                Cls*child=find_class(e->c,f->t.base,k->pkg);
                Expr to=readval(e,target),from=readval(e,value);
                out(e,"    '%s__assign'(%s, %s)\n",child->sym,to.r,from.r);
                if(child->external)symbol(e->c,1,fmt(e->c,"%s__assign",child->sym));
            }
            else storeval(e,target,value);
            index++;
        }
        return eq(name,"Getall")?data:val(tv(),"0");
    }
}

static Expr task_call(Emit*e,const char*name,Expr*args,int n,int*handled) {
    const char*op=NULL;Type result=ti(32,0);char*r;int required=0,i;
    *handled=1;
    if(eq(name,"cmotive_sys_thread_start")){op="task_start";required=2;result=ptrtype();}
    else if(eq(name,"cmotive_sys_thread_join")){op="task_join";required=1;}
    else if(eq(name,"cmotive_sys_thread_detach")){op="task_detach";required=1;}
    else if(eq(name,"cmotive_sys_thread_current")){op="task_current";result=ptrtype();}
    else if(eq(name,"cmotive_sys_thread_yield"))op="task_yield";
    else {*handled=0;return val(tv(),"0");}
    if(n!=required)fail(e->c,et(e,0),"%s requires %d arguments",name,required);
    for(i=0;i<n;i++)args[i]=convert(e,args[i],ptrtype());
    r=reg(e,result);out(e,"    %s = '%s'(",r,helper(e,op));
    for(i=0;i<n;i++)out(e,"%s%s",i?", ":"",args[i].r);
    out(e,")\n");return val(result,r);
}

static Expr stream_call(Emit*e,Expr callee,Expr*args,int n) {
    const char*operation=NULL;Expr result=val(tv(),"0");
    result.stream=callee.stream;result.self=callee.self;
    if(eq(callee.name,"expect")||eq(callee.name,"Expect")) {
        if(n!=1)fail(e->c,et(e,0),"console expect requires one format string");
        operation=callee.stream==1?"cmotive_sys_io_validate_values_format":"cmotive_sys_io_set_input_format";
        if(callee.stream==1)result.self=args[0].r;
    }
    else if(callee.stream==1&&(eq(callee.name,"flush")||eq(callee.name,"Flush"))) {
        if(n)fail(e->c,et(e,0),"console flush takes no arguments");
        operation="cmotive_sys_io_flush";
    }
    else if(callee.stream==1&&(eq(callee.name,"write")||eq(callee.name,"Write"))) {
        Expr formatted[CM_HOST_MAX_FORMAT_ARGS+1];Type chars=base_type(e->c,"Char");const HostIntrinsic*h;
        if(n>(int)CM_HOST_MAX_FORMAT_ARGS)fail(e->c,et(e,0),"console write accepts at most %u typed format arguments",(unsigned)CM_HOST_MAX_FORMAT_ARGS);
        chars.ptr=1;
        if(!result.self) {
            char*data=reg(e,ptrtype());result.self=reg(e,ptrtype());
            out(e,"    %s = new ['ResizablePMCArray']\n    %s[0] = 0\n    %s = '%s'(%s,0)\n",data,data,result.self,helper(e,"ptr"),data);
        }
        formatted[0]=val(chars,result.self);
        if(n!=1) {
            int i;
            for(i=0;i<n;i++)formatted[i+1]=args[i];
            h=host_intrinsic("cmotive_sys_io_format_values");
            if(!h)fail(e->c,et(e,0),"console host service is unavailable");
            (void)host_call(e,h,formatted,n+1);return result;
        }
        formatted[1]=args[0];
        operation=isp(args[0].t)?"cmotive_sys_io_format_string":args[0].t.num==3?"cmotive_sys_io_format_ldouble":
            args[0].t.num?"cmotive_sys_io_format_double":args[0].t.uns?"cmotive_sys_io_format_uint":"cmotive_sys_io_format_int";
        h=host_intrinsic(operation);if(!h)fail(e->c,et(e,0),"console host service is unavailable");
        (void)host_call(e,h,formatted,2);return result;
    }
    else if(callee.stream==2&&(eq(callee.name,"read")||eq(callee.name,"Read"))) {
        if(n!=1)fail(e->c,et(e,0),"console read requires one managed output pointer");
        operation=args[0].t.num?"cmotive_sys_io_scan_double":args[0].t.bits==8?"cmotive_sys_io_scan_string":"cmotive_sys_io_scan_int";
    }
    else fail(e->c,et(e,0),"unsupported console method '%s'",callee.name);
    if(operation) {
        const HostIntrinsic*h=host_intrinsic(operation);
        if(!h)fail(e->c,et(e,0),"console host service is unavailable");
        (void)host_call(e,h,args,n);
    }
    return result;
}

static Expr call(Emit*e, Expr callee) {
    Expr args[CM_LIMIT_PARAMS];
    int n=0, i;
    Func*f;
    char*r=NULL;
    const char*pkg=e->f?e->f->pkg:"";
    Cls*k=NULL;
    eneed(e, "(");
    if (!eat(e, ")")) {
        do {
            if (n>=CM_LIMIT_PARAMS)fail(e->c, et(e, 0), "argument limit");
            args[n]=expr(e,1);if(!args[n].name)args[n]=readval(e,args[n]);n++;
        }
        while (eat(e, ","));
        eneed(e, ")");
    }
    if(callee.stream)return stream_call(e,callee,args,n);
    if(callee.t.function_id&&!callee.t.ptr&&!callee.t.count) {
        Func*signature=&e->c->callbacks[callee.t.function_id-1];
        int valid=label(e);
        if(n!=signature->np)fail(e->c,et(e,0),"Fptr call requires %d arguments",signature->np);
        callee=readval(e,callee);
        for(i=0;i<n;i++)args[i]=convert(e,args[i],signature->params[i].t);
        if(!isvoid(signature->ret))r=reg(e,signature->ret);
        out(e,"    unless_null %s, L%d\n    die 'null Fptr call'\nL%d:\n",callee.r,valid,valid);
        for(i=0;i<n;i++)transfer_temporary(e,args[i]);
        out(e,"    %s%s%s(",r?r:"",r?" = ":"",callee.r);
        for(i=0;i<n;i++)out(e,"%s%s",i?", ":"",args[i].r);
        out(e,")\n");{Expr result=val(signature->ret,r?r:"0");result.fresh=owned_value(signature->ret);return result.fresh?own_temporary(e,result):result;}
    }
    if (!callee.name)fail(e->c, et(e, 0), "expression is not callable");
    if(!callee.self) {
        int handled;Expr task=task_call(e,callee.name,args,n,&handled);
        const HostIntrinsic*h;
        if(handled)return task;
        h=host_intrinsic(callee.name);
        if(h)return host_call(e,h,args,n);
        if(!strncmp(callee.name,"cmotive_sys_",12))fail(e->c,et(e,0),"unknown host intrinsic '%s'",callee.name);
    }
    if (!callee.self&&(eq(callee.name, "Print")||eq(callee.name, "Println"))&&
        !(e->cls&&resolve_call(e,callee.name,e->cls->pkg,e->cls,args,n))&&
        !(!eq(pkg,"CMotiveDefault")&&resolve_call(e,callee.name,pkg,NULL,args,n))) {
        if (n!=1)fail(e->c, et(e, 0), "Print/Println requires one argument");
        if (isp(args[0].t)) {
            int byte_mode=args[0].t.bits==8&&
                (args[0].t.ptr==1||(!args[0].t.ptr&&args[0].t.count));
            out(e, "    '%s'(%s, %d, %d)\n", helper(e, "print"), args[0].r,
                eq(callee.name, "Println"), byte_mode);
        }
        else if(args[0].t.num==3) {
            Expr extended_args[2]={args[0],val(ti(32,0),eq(callee.name,"Println")?"1":"0")};
            (void)extended_call(e,"print",extended_args,2);
        }
        else if (args[0].t.uns&&args[0].t.bits==64)out(e, "    '%s'(%s, %d)\n", helper(e, "uprint"), args[0].r, eq(callee.name, "Println"));
        else out(e, "    %s %s\n", eq(callee.name, "Println")?"say":"print", args[0].r);
        return val(tv(), "0");
    }
    if (callee.self) {
        k=find_class(e->c, callee.t.base, pkg);
        if (!k)fail(e->c, et(e, 0), "unknown method owner '%s'", callee.t.base);
        pkg=k->pkg;
    }
    f=resolve_call(e,callee.name,pkg,k,args,n);
    if(!f&&!callee.self&&e->cls) {
        f=resolve_call(e,callee.name,e->cls->pkg,e->cls,args,n);
        if(f)callee.self=e->self;
    }
    if(!f&&(callee.self||e->cls)) {
        int handled;
        Expr result;
        if(!callee.self){callee.self=e->self;callee.t=base_type(e->c,e->cls->name);k=e->cls;}
        result=auto_access(e,k,callee,callee.name,args,n,&handled);
        if(handled)return result;
    }
    if (!f)fail(e->c, et(e, 0), "no declaration for function '%s' with %d arguments", callee.name, n);
    return invoke_function(e,f,callee.self,args,n);
}

static Expr construct(Emit*e, Type t, int explicit_args) {
    Cls*k=find_class(e->c, t.base, e->f?e->f->pkg:"");
    Expr args[CM_LIMIT_PARAMS];
    int n=0, i;
    char*r;
    Func*f=NULL;
    if (!k)fail(e->c, et(e, 0), "unknown class '%s'", t.base);
    if(abstract_class(e->c,k))fail(e->c,et(e,0),"cannot construct abstract class '%s'",k->name);
    if (explicit_args>0) {
        eneed(e, "(");
        if (!eat(e, ")")) {
            do {
                if (n>=CM_LIMIT_PARAMS)fail(e->c, et(e, 0), "argument limit");
                args[n]=expr(e,1);if(!args[n].name)args[n]=readval(e,args[n]);n++;
            }
            while (eat(e, ","));
            eneed(e, ")");
        }
    }
    if(explicit_args>=0)f=resolve_call(e,k->name,k->pkg,k,args,n);
    if (f&&!f->ctor)f=NULL;
    if (n&&!f)fail(e->c, et(e, 0), "no matching constructor for '%s'", k->name);
    if (explicit_args>=0&&!f) {
        int z;
        for (z=0; z<e->c->nf; z++)if (e->c->func[z].ctor&&eq(e->c->func[z].owner, k->name)&&eq(e->c->func[z].pkg, k->pkg))fail(e->c, et(e, 0), "no default constructor for '%s'", k->name);
    }
    if (k->external)symbol(e->c, 1, k->sym);
    r=reg(e, t);
    out(e, "    %s = '%s'(%d)\n", r, k->sym, explicit_args<0);
    if (f&&explicit_args>=0) {
        access_member(e, f->access, f->owner, f->pkg, f->name);
        if (f->external)symbol(e->c, 1, f->sym);
        {
            int failed=label(e),done=label(e),fatal=label(e);char*exception=reg(e,ptrtype());
            catch_ordinary(e,failed);
            n=prepare_arguments(e,f,args,n);
            for(i=0;i<n;i++)transfer_temporary(e,args[i]);
            out(e,"    '%s'(%s",f->sym,r);
            for(i=0;i<n;i++)out(e,", %s",args[i].r);
            out(e,")\n    pop_eh\n    goto L%d\nL%d:\n    .get_results (%s)\n    pop_eh\n",
                done,failed,exception);
            catch_ordinary(e,fatal);
            out(e,"    '%s__abort'(%s)\n    pop_eh\n    '%s'(%s)\nL%d:\n    pop_eh\n    $P0 = getstderr\n    print $P0, \"destructor threw during exception unwinding\\n\"\n    exit 70\nL%d:\n",
                k->sym,r,helper(e,"exception_forward"),exception,fatal,done);
            if(k->external)symbol(e->c,1,fmt(e->c,"%s__abort",k->sym));
        }
    }
    {
        Expr fresh=val(t, r);
        fresh.fresh=1;
        return class_value(t)?own_temporary(e,fresh):fresh;
    }
}

/* The owner is on the temporary cleanup stack before any element constructor
 * runs. Only completely initialized elements are published to its cleanup
 * stack. Ownership moves to the destination after the complete array exists. */
static Expr build_class_array(Emit*e,Type type,const char*count,int zero,int list,int dynamic) {
    Type element=type;
    Expr result;
    char*owner=reg(e,ptrtype()),*index=reg(e,ti(64,0)),*mark=reg(e,ti(64,0));
    int initialized=0;
    element.count=0;
    if(!type.count)type.count=1; /* Internal ownership type for dynamic arrays. */
    out(e,"    %s = '%s'(%s, %d)\n",owner,helper(e,"class_array"),count,dynamic);
    result=val(type,owner);result.fresh=1;result=own_temporary(e,result);
    if(list) {
        eneed(e,"{");
        if(!eat(e,"}")) {
            do {
                Expr item;
                if(initialized>=type.count)fail(e->c,et(e,0),"too many class array initializers");
                item=convert(e,expr(e,1),element);
                out(e,"    '%s'(%s, %d, %s)\n",helper(e,"class_publish"),owner,initialized++,item.r);
                transfer_temporary(e,item);
            }while(eat(e,",")&&!eq(et(e,0)->s,"}"));
            eneed(e,"}");
        }
    }
    if(dynamic||initialized<type.count) {
        int again=label(e),done=label(e);
        Expr item;
        out(e,"    %s = %d\nL%d:\n    if %s >= %s goto L%d\n",index,initialized,again,index,count,done);
        out(e,"    %s = elements %s\n",mark,e->temporary_stack);
        item=construct(e,element,zero?-1:0);
        out(e,"    '%s'(%s, %s, %s)\n",helper(e,"class_publish"),owner,index,item.r);
        transfer_temporary(e,item);
        out(e,"    '%s'(%s, 0, 0, %s)\n    inc %s\n    goto L%d\nL%d:\n",
            helper(e,"unwind"),e->temporary_stack,mark,index,again,done);
    }
    return result;
}

static Expr primary(Emit*e) {
    Expr x;
    Tok*t=et(e, 0);
    if (++e->depth>CM_LIMIT_DEPTH)fail(e->c, t, "expression nesting limit");
    if (t->kind==2||t->kind==3||t->kind==4)x=literal(e);
    else if(eat(e,"Sizeof")) {
        Type type;uint64_t alignment,size;int p,known=0;char*n;Buf saved_code=e->code;
        int saved_registers[4],saved_label=e->label,saved_imports=e->c->ni,saved_temporaries=e->temporary_used;
        eneed(e,"(");p=e->pos;while(eq(at(e->c,p)->s,"Const")||eq(at(e->c,p)->s,"Volatile"))p++;
        n=at(e->c,p)->s;
        if(at(e->c,p)->kind==1) {
            int q=p+1;
            while(eq(at(e->c,q)->s,"::")&&at(e->c,q+1)->kind==1){n=fmt(e->c,"%s::%s",n,at(e->c,q+1)->s);q+=2;}
            type=base_type(e->c,n);
            known=!findvar(e,n)&&(type.bits||type.num||type.function_id||eq(type.base,"Void")||find_class(e->c,n,e->f?e->f->pkg:""))&&
             (eq(at(e->c,q)->s,")")||eq(at(e->c,q)->s,"*")||eq(at(e->c,q)->s,"[")||eq(at(e->c,q)->s,"Const")||eq(at(e->c,q)->s,"Volatile"));
        }
        memcpy(saved_registers,e->reg,sizeof saved_registers);memset(&e->code,0,sizeof e->code);
        if(known) {
            int saved=e->c->pos;e->c->pos=e->pos;type=parse_type(e->c);e->pos=e->c->pos;e->c->pos=saved;
        }else type=expr(e,1).t;
        eneed(e,")");e->code=saved_code;memcpy(e->reg,saved_registers,sizeof saved_registers);e->label=saved_label;e->c->ni=saved_imports;e->temporary_used=saved_temporaries;
        size=value_layout(e->c,type,e->f?e->f->pkg:"",&alignment,0);
        x=val(ti(64,1),reg(e,ti(64,1)));out(e,"    %s = %" PRId64 "\n",x.r,(int64_t)size);
    }
    else if (eat(e, "True")||eat(e, "False")) {
        char*r=reg(e, ti(32, 0));
        out(e, "    %s = %d\n", r, eq(t->s, "True"));
        x=val(ti(32, 0), r);
        x.zero=eq(t->s, "False");
    }
    else if (eat(e, "Null")) {
        Type ty=ptrtype();
        char*r=reg(e, ty);
        out(e, "    null %s\n", r);
        x=val(ty, r);
        x.zero=1;
    }
    else if (eat(e, "Zero")) {
        char*r=reg(e, ti(32, 0));
        out(e, "    %s = 0\n", r);
        x=val(ti(32, 0), r);
        x.zero=1;
    }
    else if (eat(e, "New")) {
        if(eat(e,"(")) {
            char*data=reg(e,ptrtype()),*pointer=reg(e,ptrtype());
            if(!eat(e,")"))fail(e->c,et(e,0),"untyped New() takes no arguments");
            out(e,"    %s = '%s'(1, 0)\n    %s = '%s'(%s, 0)\n",
                data,helper(e,"new_array"),pointer,helper(e,"ptr"),data);
            x=val(ptrtype(),pointer);
        }else {
        Type ty;
        int old=e->c->pos;
        e->c->pos=e->pos;
        ty=parse_type_mode(e->c,0);
        e->pos=e->c->pos;e->c->pos=old;
        validate_type(e->c,ty,e->f?e->f->pkg:"",0);
        if(ty.ptr>=4)fail(e->c,t,"pointer depth limit");
        if(eat(e,"[")) {
            Expr length=readval(e,expr(e,1));
            char*data,*pointer;
            if(isp(length.t)||length.t.num)fail(e->c,t,"New array length must be an integer");
            eneed(e,"]");
            if(class_value(ty)) {
                x=build_class_array(e,ty,length.r,0,0,1);
                transfer_temporary(e,x);x.ownership=NULL;
                ty.ptr++;x.t=ty;x.fresh=0;
            }
            else {
            data=reg(e,ptrtype());pointer=reg(e,ptrtype());
            out(e,"    %s = '%s'(%s, %d)\n",data,helper(e,"new_array"),length.r,isp(ty));
            if(ty.num==3&&!ty.ptr) {Expr zero=convert(e,val(ti(32,0),"0"),ty);out(e,"    '%s'(%s, %s, %s)\n",helper(e,"fill_array"),data,length.r,zero.r);}
            out(e,"    %s = '%s'(%s, 0)\n",pointer,helper(e,"ptr"),data);
            ty.ptr++;x=val(ty,pointer);
            }
        }
        else if(ty.bits||ty.num||ty.ptr||ty.function_id) {
            Expr initial=ty.num==3&&!isp(ty)?val(ti(32,0),"0"):val(ty,isp(ty)?"0":ty.num?"0.0":"0");
            char*data,*pointer;
            if(isp(ty))initial.zero=1;
            if(eat(e,"(")) {
                if(!eat(e,")")){initial=expr(e,1);eneed(e,")");}
            }
            initial=convert(e,initial,ty);
            data=reg(e,ptrtype());pointer=reg(e,ptrtype());
            out(e,"    %s = '%s'(1, %d)\n    %s[0] = %s\n",data,helper(e,"new_array"),isp(ty),data,initial.r);
            out(e,"    %s = '%s'(%s, 0)\n",pointer,helper(e,"ptr"),data);
            ty.ptr++;x=val(ty,pointer);
        }
        else {ty.ptr++;x=construct(e,ty,eq(et(e,0)->s,"(")?1:0);}
        }
    }
    else if (eat(e, "(")) {
        int saved=e->pos;
        int istype=0;
        Type ty;
        int scan=e->pos;
        char*n;
        while(eq(at(e->c,scan)->s,"Const")||eq(at(e->c,scan)->s,"Volatile"))scan++;
        n=at(e->c,scan)->s;
        {
            int p=scan+1;
            while(eq(at(e->c,p)->s,"::")&&at(e->c,p+1)->kind==1){n=fmt(e->c,"%s::%s",n,at(e->c,p+1)->s);p+=2;}
            ty=base_type(e->c,n);
            if(at(e->c,scan)->kind==1&&(ty.bits||ty.num||ty.function_id||eq(ty.base,"Void")||find_class(e->c,n,e->f?e->f->pkg:""))) {
                while(eq(at(e->c,p)->s,"*")||eq(at(e->c,p)->s,"Const")||eq(at(e->c,p)->s,"Volatile"))p++;
                if(eq(at(e->c,p)->s,")"))istype=1;
            }
        }
        if (istype) {
            int old=e->c->pos;
            e->c->pos=e->pos;
            ty=parse_type(e->c);
            e->pos=e->c->pos;
            e->c->pos=old;
            eneed(e, ")");
            x=convert(e, primary(e), ty);
        }
        else {
            e->pos=saved;
            x=expr(e, 1);
            eneed(e, ")");
        }
    }
    else if (eat(e, "!")||eat(e,"Not")||eat(e, "~")||eat(e, "-")||eat(e, "+")||eat(e, "*")||eat(e, "&")||eat(e, "++")||eat(e, "--")) {
        char*op=t->s;
        x=primary(e);
        if (eq(op, "&"))x=addr(e, x);
        else if (eq(op, "*")) {
            x=readval(e, x);
            if (!x.t.ptr&&!x.t.count)fail(e->c, t, "dereference of non-pointer");
            if (x.t.count)x.t.count=0;
            else x.t.ptr--;
            x.cell=x.r;
            x.r=NULL;
            x.lv=2;
            x.index="0";
            x.fresh=0;
        }
        else if (eq(op, "++")||eq(op, "--")) {
            Expr one=val(ti(32, 0), "1");
            x=storeval(e, x, binary(e, eq(op, "++")?"+":"-", x, one));
        }
        else if (eq(op, "!")||eq(op,"Not")) {
            x=boolean(e, x);
            out(e, "    not %s, %s\n", x.r, x.r);
        }
        else {
            x=readval(e, x);
            if (isp(x.t))fail(e->c, t, "numeric unary operation on pointer");
            if (!x.t.num&&(x.t.bits<32||x.t.enum_id))x=convert(e, x, ti(32, 0));
            if(eq(op,"-")&&x.t.num==3)x=extended_call(e,"neg",&x,1);
            else if (eq(op, "-")) {
                char*r=reg(e, x.t);
                out(e, "    neg %s, %s\n", r, x.r);
                x=convert(e, val(x.t, r), x.t);
            }
            else if (eq(op, "~")) {
                char*r;
                if (x.t.num)fail(e->c, t, "bitwise complement of Double");
                r=reg(e, x.t);
                out(e, "    bxor %s, %s, -1\n", r, x.r);
                x=convert(e, val(x.t, r), x.t);
            }
        }
    }
    else if (t->kind==1) {
        char*n=t->s;
        e->pos++;
        while (eat(e, "::")) {
            if (et(e, 0)->kind!=1)fail(e->c, et(e, 0), "expected qualified identifier");
            n=fmt(e->c, "%s::%s", n, et(e, 0)->s);
            e->pos++;
        }
        x=variable(e, n);
    }
    else fail(e->c, t, "expected expression, found '%s'", t->s);
    for (; ; ) {
        if (eq(et(e, 0)->s, "(")) {
            x=call(e, x);
            continue;
        }
        if (eat(e, ".")||eat(e, "->")) {
            char*n;
            Cls*k;
            Field*f;
            if(x.stream) {
                if(et(e,0)->kind!=1)fail(e->c,et(e,0),"expected console method name");
                x.name=et(e,0)->s;e->pos++;
                if(!eq(et(e,0)->s,"("))fail(e->c,et(e,0),"console methods require a call");
                continue;
            }
            x=readval(e, x);
            k=find_class(e->c, x.t.base, e->f?e->f->pkg:"");
            if (!k)fail(e->c, at(e->c, e->pos), "member access on non-class '%s'", x.t.base);
            if(x.t.count||x.t.ptr>1)fail(e->c,et(e,0),"member access requires one class object or reference");
            if(class_reference(x.t)) {
                char*object=reg(e,ptrtype());
                out(e,"    %s = '%s'(%s, 0)\n",object,helper(e,"class_get"),x.r);
                x.r=object;
            }
            if (et(e, 0)->kind!=1)fail(e->c, et(e, 0), "expected member name");
            n=et(e, 0)->s;
            e->pos++;
            if(eat(e,"@")) {
                if(et(e,0)->kind!=1)fail(e->c,et(e,0),"accessor requires a field name");
                n=fmt(e->c,"%s@%s",n,et(e,0)->s);e->pos++;
            }
            if (eq(et(e, 0)->s, "(")) {
                x.self=x.r;
                x.name=n;
                x.r=NULL;
                x.lv=0;
            }
            else {
                char*cell;
                unsigned object_const=x.t.quals&1u;
                f=find_field(e->c, k, n);
                if (!f)fail(e->c, et(e, 0), "unknown field '%s.%s'", k->name, n);
                access_member(e, f->access, f->owner, f->pkg, n);
                out(e, "    '%s'(%s)\n", helper(e, "alive"), x.r);
                cell=reg(e, ptrtype());
                out(e, "    %s = %s[%s]\n", cell, x.r, quote(e->c, n));
                memset(&x, 0, sizeof x);
                x.t=f->t;
                if(object_const)x.t.quals|=1u<<x.t.ptr;
                x.cell=cell;
                x.lv=1;
            }
            continue;
        }
        if (eat(e, "[")) {
            Expr idx=readval(e, expr(e, 1));
            eneed(e, "]");
            x=readval(e, x);
            if ((!x.t.ptr&&!x.t.count)||isp(idx.t)||idx.t.num)fail(e->c, et(e, 0), "invalid subscript");
            check_pointer_offset(e,idx);
            if (x.t.count)x.t.count=0;
            else x.t.ptr--;
            x.cell=x.r;
            x.r=NULL;
            x.index=idx.r;
            x.lv=2;
            continue;
        }
        if (eat(e, "++")||eat(e, "--")) {
            const char*op=at(e->c, e->pos-1)->s;
            Expr old=readval(e, x);
            Expr save=val(old.t, reg(e, old.t));
            out(e, "    %s = %s\n", save.r, old.r);
            storeval(e, x, binary(e, eq(op, "++")?"+":"-", old, val(ti(32, 0), "1")));
            x=save;
            continue;
        }
        break;
    }
    e->depth--;
    return x;
}

static int prec(const char*s) {
    if (eq(s, "=")||eq(s, "+=")||eq(s, "-=")||eq(s, "*=")||eq(s, "/=")||eq(s, "%=")||eq(s, "&=")||eq(s, "|=")||eq(s, "^=")||eq(s, "<<=")||eq(s, ">>=")||eq(s,"<<<=")||eq(s,">>>="))return 1;
    if (eq(s, "?"))return 2;
    if (eq(s, "||"))return 3;
    if (eq(s, "&&"))return 4;
    if (eq(s, "|"))return 5;
    if (eq(s, "^"))return 6;
    if (eq(s, "&"))return 7;
    if (eq(s, "==")||eq(s, "!="))return 8;
    if (eq(s, "<")||eq(s, ">")||eq(s, "<=")||eq(s, ">="))return 9;
    if (eq(s, "<<")||eq(s, ">>")||eq(s,"<<<")||eq(s,">>>"))return 10;
    if (eq(s, "+")||eq(s, "-"))return 11;
    if (eq(s, "*")||eq(s, "/")||eq(s, "%"))return 12;
    return 0;
}

static Expr expr(Emit*e, int p) {
    if (++e->depth>CM_LIMIT_DEPTH)
        fail(e->c, et(e, 0), "expression nesting limit");
    Expr left=primary(e);
    for (; ; ) {
        char*op=et(e, 0)->s;
        int q=prec(op);
        Expr right;
        if (q<p||!q)break;
        e->pos++;
        if (q==1) {
            right=expr(e, q);
            if (!eq(op, "=")) {
                char*b=strn(e->c, op, strlen(op)-1);
                right=binary(e, b, left, right);
            }
            left=storeval(e, left, right);
        }
        else if (eq(op, "&&")||eq(op, "||")) {
            Expr b=boolean(e, left);
            char*r=reg(e, ti(32, 0));
            int done=label(e);
            out(e, "    %s = %s\n    %s %s goto L%d\n", r, b.r, eq(op, "&&")?"unless":"if", r, done);
            right=boolean(e, expr(e, q+1));
            out(e, "    %s = %s\nL%d:\n", r, right.r, done);
            left=val(ti(32, 0), r);
        }
        else if (eq(op, "?")) {
            Expr cond=boolean(e, left), a, b;
            int no=label(e), done=label(e);
            char*r;
            Type join;
            Buf original=e->code, acode, bcode;
            memset(&e->code, 0, sizeof e->code);
            a=readval(e, expr(e, 1));
            acode=e->code;
            eneed(e, ":");
            memset(&e->code, 0, sizeof e->code);
            b=readval(e, expr(e, q));
            bcode=e->code;
            e->code=original;
            if (isp(a.t)||isp(b.t)) {
                if (!isp(a.t)&&!a.zero)fail(e->c, et(e, 0), "incompatible conditional branches");
                if (!isp(b.t)&&!b.zero)fail(e->c, et(e, 0), "incompatible conditional branches");
                join=isp(a.t)?a.t:b.t;
            }
            else join=common(a.t, b.t);
            r=reg(e, join);
            out(e, "    unless %s goto L%d\n", cond.r, no);
            append(e->c, &e->code, acode.s?acode.s:"");
            a=convert(e, a, join);
            out(e, "    %s = %s\n    goto L%d\nL%d:\n", r, a.r, done, no);
            append(e->c, &e->code, bcode.s?bcode.s:"");
            b=convert(e, b, join);
            out(e, "    %s = %s\nL%d:\n", r, b.r, done);
            left=val(join, r);
        }
        else {
            if(!left.name)left=readval(e,left);
            right=expr(e, q+1);
            left=binary(e, op, left, right);
        }
    }
    e->depth--;
    return left;
}

static void install_vtable(Emit*e,Cls*k,const char*object,int bases) {
    int i;
    if(bases&&*k->base)install_vtable(e,find_class(e->c,k->base,k->pkg),object,1);
    for(i=0;i<e->c->nf;i++) {
        Func*f=&e->c->func[i];
        char*p;
        if(!f->virtual_method||!eq(f->owner,k->name)||!eq(f->pkg,k->pkg))continue;
        p=reg(e,ptrtype());
        if(f->pure)out(e,"    null %s\n",p);
        else {
            out(e,"    %s = get_global '%s'\n",p,f->sym);
            if(f->external)symbol(e->c,1,f->sym);
        }
        out(e,"    %s[%s] = %s\n",object,quote(e->c,f->slot),p);
    }
}


static void destroy(Emit*e, Expr x) {
    Cls*k=find_class(e->c, x.t.base, e->f?e->f->pkg:"");
    int done=label(e);
    x=readval(e,x);
    if(class_array(x.t)||class_reference(x.t)||class_value(x.t)) {
        out(e,"    '%s'(%s, %d)\n",helper(e,"delete_class"),x.r,class_reference(x.t));return;
    }
    if((x.t.ptr||x.t.count)&&(x.t.bits||x.t.num||eq(x.t.base,"Void")||x.t.ptr>1)) {
        out(e,"    '%s'(%s)\n",helper(e,"delete_array"),x.r);return;
    }
    if (!k)fail(e->c, et(e, 0), "Delete requires a class object");
    out(e, "    if_null %s, L%d\n    '%s'(%s)\n", x.r, done, helper(e, "alive"), x.r);
    {
        char*dispose=reg(e,ptrtype());
        out(e,"    %s = %s['__dispose']\n    %s(%s)\n",dispose,x.r,dispose,x.r);
    }
    out(e, "    %s['__deleted'] = 1\nL%d:\n", x.r, done);
}

static void cleanup(Emit*e, int scope) {
    int i;
    cleanup_temporaries(e,0);
    if(e->cleanup_stack) {out(e,"    '%s'(%s, %d)\n",helper(e,"unwind"),e->cleanup_stack,scope);return;}
    for (i=e->nv-1; i>=0; i--)if (e->vars[i].scope>=scope&&e->vars[i].cleanup) {
        Expr x= {
            0
        };
        x.t=e->vars[i].t;
        x.cell=e->vars[i].cell;
        x.lv=1;
        x=readval(e, x);
        {
            int done=label(e);
            char*dead=reg(e, ti(32, 0));
            out(e, "    %s = %s['__deleted']\n    if %s goto L%d\n", dead, x.r, dead, done);
            destroy(e, x);
            out(e, "L%d:\n", done);
        }
    }
}

static void cleanup_exception(Emit*e,int scope) {
    cleanup_temporaries(e,1);
    if(e->cleanup_stack)out(e,"    '%s'(%s, %d, 1)\n",helper(e,"unwind"),e->cleanup_stack,scope);
    else cleanup(e,scope);
}

static void initialize(Emit*e, Expr target, int hasinit) {
    Type t=target.t;
    target.initializing=1;
    if(class_array(t)) {
        Expr value;
        int zero=hasinit&&eat(e,"Zero");
        if(hasinit&&!zero&&!eq(et(e,0)->s,"{"))value=expr(e,1);
        else value=build_class_array(e,t,fmt(e->c,"%ld",t.count),zero,hasinit&&!zero,0);
        storeval(e,target,value);
        return;
    }
    if (t.count) {
        Type elem=t;
        Expr arr;
        char*data=reg(e, ptrtype()), *p=reg(e, ptrtype());
        int i=0;
        elem.count=0;
        out(e, "    %s = '%s'(%ld, %d)\n", data, helper(e, "array"), t.count, isp(elem));
        out(e, "    %s = '%s'(%s, 0)\n", p, helper(e, "ptr"), data);
        arr=val(t, p);
        storeval(e, target, arr);
        if(elem.num==3&&!elem.ptr) {
            Expr zero=convert(e,val(ti(32,0),"0"),elem);
            out(e,"    '%s'(%s, %ld, %s)\n",helper(e,"fill_array"),data,t.count,zero.r);
        }
        if (hasinit) {
            if (et(e, 0)->kind==3) {
                Tok*text=et(e, 0);
                size_t n, j;
                char*bytes;
                if (elem.ptr||(!eq(elem.base, "Char")&&!eq(elem.base, "Uchar")))
                    fail(e->c, text, "string initializer requires a Char or Uchar array");
                bytes=decode_string(e->c, text, &n);
                if (n>=(size_t)t.count)
                    fail(e->c, text, "character array needs room for %zu bytes and terminating NUL", n);
                for (j=0; j<n; j++) {
                    int byte=(unsigned char)bytes[j];
                    if (!elem.uns&&byte>=128)byte-=256;
                    out(e, "    %s[%zu] = %d\n", data, j, byte);
                }
                e->pos++;
                return;
            }
            eneed(e, "{");
            if (!eat(e, "}")) {
                do {
                    Expr item, slot= {
                        0
                    };
                    int saved_registers[4];
                    memcpy(saved_registers,e->reg,sizeof saved_registers);
                    if (i>=t.count)fail(e->c, et(e, 0), "too many array initializers");
                    /* A literal element needs no temporary cell, bounds call,
                     * or control-flow graph. The array was allocated to its
                     * validated declared extent above. Preserve the ordinary
                     * integer-store modulo/Boolean rules exactly. */
                    if(elem.bits&&!elem.ptr&&!elem.num) {
                        int sign=eq(et(e,0)->s,"-")?-1:eq(et(e,0)->s,"+")?1:0;
                        Tok*literal_token=et(e,sign?1:0);
                        Tok*next=et(e,sign?2:1);
                        if(literal_token->kind==2&&(eq(next->s,",")||eq(next->s,"}"))) {
                            uint64_t number;
                            if(parse_integer_literal(literal_token->s,&number,NULL)) {
                                if(sign<0)number=UINT64_C(0)-number;
                                if(elem.bits==1)number=number!=0;
                                else if(elem.bits<64) {
                                    uint64_t mask=(UINT64_C(1)<<elem.bits)-1;
                                    number&=mask;
                                    if(!elem.uns&&(number&(UINT64_C(1)<<(elem.bits-1))))number|=~mask;
                                }
                                out(e,"    %s[%d] = %" PRId64 "\n",data,i++,(int64_t)number);
                                e->pos+=sign?2:1;
                                continue;
                            }
                        }
                    }
                    item=expr(e, 1);
                    slot.t=elem;
                    slot.initializing=1;
                    slot.lv=2;
                    slot.cell=p;
                    slot.index=fmt(e->c, "%d", i++);
                    storeval(e, slot, item);
                    /* All initializer temporaries are dead after the element store.
                     * Reuse their register names so IMCC's register analysis is
                     * bounded by expression complexity, not table length. */
                    memcpy(e->reg,saved_registers,sizeof saved_registers);
                }
                while (eat(e, ",")&&!eq(et(e, 0)->s, "}"));
                eneed(e, "}");
            }
        }
        return;
    }
    if (!t.ptr&&!t.bits&&!t.num&&!t.function_id&&!isvoid(t)) {
        Expr x;
        if (hasinit&&eat(e, "Zero"))x=construct(e, t, -1);
        else if (hasinit)x=expr(e, 1);
        else x=construct(e, t, 0);
        storeval(e, target, x);
        return;
    }
    if (hasinit)storeval(e, target, expr(e, 1));
    else if (isp(t)) {
        char*p=reg(e, t);
        out(e, "    null %s\n", p);
        storeval(e, target, val(t, p));
    }
    else storeval(e,target,t.num==3?val(ti(32,0),"0"):val(t,t.num?"0.0":"0"));
}

static void initialize_tls_cell(Emit*e,Expr target,int hasinit) {
    int ready=label(e),failed=label(e);char*count=reg(e,ti(64,0)),*busy=reg(e,ptrtype()),*exception=reg(e,ptrtype());
    out(e,"    %s = getprop %s, '__cm_initializing'\n    if_null %s, L%d\n    %s = %s\n    unless %s goto L%d\n    die 'recursive task-local initialization'\nL%d:\n",
        busy,target.cell,busy,ready,count,busy,count,ready,ready);
    ready=label(e);
    out(e,"    %s = elements %s\n    if %s goto L%d\n    %s = box 1\n    %s = setprop '__cm_initializing', %s\n",
        count,target.cell,count,ready,busy,target.cell,busy);
    catch_ordinary(e,failed);
    initialize(e,target,hasinit);
    cleanup_temporaries(e,0);
    out(e,"    pop_eh\n    %s = box 0\n    %s = setprop '__cm_initializing', %s\n",busy,target.cell,busy);
    if(owned_value(target.t)) {
        Expr value=readval(e,target);out(e,"    '%s'(%s)\n",helper(e,"tls_own"),value.r);
    }
    out(e,"    goto L%d\nL%d:\n    .get_results (%s)\n    pop_eh\n",ready,failed,exception);
    cleanup_temporaries(e,1);
    if(owned_value(target.t)) {
        int empty=label(e);char*value=reg(e,ptrtype());
        out(e,"    %s = elements %s\n    unless %s goto L%d\n    %s = %s[0]\n    '%s'(%s)\nL%d:\n",count,target.cell,count,empty,value,target.cell,helper(e,"dispose_failed_init"),value,empty);
    }
    out(e,"    %s = 0\n    %s = box 0\n    %s = setprop '__cm_initializing', %s\n    '%s'(%s)\nL%d:\n",
        target.cell,busy,target.cell,busy,helper(e,"exception_forward"),exception,ready);
}

static void local_decl(Emit*e, int semicolon) {
    char*n=et(e, 0)->s;
    Type t;
    Var*v;
    Expr target= {
        0
    };
    int old=e->c->pos, has,declaration=e->pos;
    e->pos++;
    eneed(e, ":");
    e->c->pos=e->pos;
    t=parse_type(e->c);
    e->pos=e->c->pos;
    e->c->pos=old;
    validate_type(e->c, t, e->f?e->f->pkg:"", 0);
    if (isvoid(t))fail(e->c, et(e, 0), "Void variable");
    if (!t.bits&&!t.num&&!t.function_id&&!eq(t.base, "Void")&&!find_class(e->c, t.base, e->f?e->f->pkg:""))fail(e->c, et(e, 0), "unknown type '%s'", t.base);
    v=newvar(e, n, t);
    target.t=t;
    target.lv=1;
    target.cell=v->cell;
    has=eat(e, "=");
    if(t.storage==2) {
        out(e,"    %s = '%s'(%s)\n",v->cell,helper(e,"tls_cell"),quote(e->c,fmt(e->c,"%s::local_%d_%s",e->f->sym,declaration,n)));
        initialize_tls_cell(e,target,has);
    }else initialize(e, target, has);
    v->cleanup=t.storage!=2&&owned_value(t);
    if(v->cleanup&&e->cleanup_stack) {
        Expr value=readval(e,target);char*entry=reg(e,ptrtype());
        out(e,"    %s = new ['ResizablePMCArray']\n    %s[0] = %s\n    %s[1] = %d\n    push %s, %s\n",
            entry,entry,value.r,entry,e->scope,e->cleanup_stack,entry);
    }
    if (semicolon)eneed(e, ";");
}

static void block(Emit*e) {
    int nv=e->nv;
    eneed(e, "{");
    e->scope++;
    if (e->scope>CM_LIMIT_DEPTH)fail(e->c, et(e, 0), "scope depth limit");
    while (!eat(e, "}")) {
        if (e->pos>=e->end||!et(e, 0)->kind)fail(e->c, et(e, 0), "unterminated block");
        statement(e);
    }
    cleanup(e, e->scope);
    e->nv=nv;
    e->scope--;
}

static void scoped_statement(Emit*e) {
    int nv=e->nv;
    e->scope++;
    if (e->scope>CM_LIMIT_DEPTH)fail(e->c, et(e, 0), "scope depth limit");
    statement(e);
    cleanup(e, e->scope);
    e->nv=nv;
    e->scope--;
}

static void if_statement(Emit*e) {
    Expr cond;
    int no=label(e), done=label(e);
    eneed(e, "(");
    cond=boolean(e, expr(e, 1));
    eneed(e, ")");
    cleanup_temporaries(e,0);
    out(e, "    unless %s goto L%d\n", cond.r, no);
    scoped_statement(e);
    out(e, "    goto L%d\nL%d:\n", done, no);
    if (eat(e, "Elif"))if_statement(e);
    else if (eat(e, "Else"))scoped_statement(e);
    out(e, "L%d:\n", done);
}

static void switch_statement(Emit*e) {
    typedef struct Case { int token,label; uint64_t value; } Case;
    Case*cases=alloc(e->c,CM_LIMIT_DECL*sizeof(Case));
    int count=0,start,end,p,depth=0,default_label=0,done=label(e),i,nv=e->nv;
    Expr selector;
    eneed(e,"(");selector=readval(e,expr(e,1));eneed(e,")");
    if(isp(selector.t)||selector.t.num)fail(e->c,et(e,0),"Switch requires an integer expression");
    if(selector.t.bits<32)selector=convert(e,selector,ti(32,0));
    cleanup_temporaries(e,0);
    eneed(e,"{");start=e->pos;end=matching(e->c,start-1,"{","}");
    if(end>=e->end)fail(e->c,et(e,0),"unterminated Switch");
    for(p=start;p<end;p++) {
        Tok*t=at(e->c,p);
        if(eq(t->s,"{")){depth++;continue;}
        if(eq(t->s,"}")){depth--;continue;}
        if(depth||(!eq(t->s,"Case")&&!eq(t->s,"Default")))continue;
        if(count>=CM_LIMIT_DECL)fail(e->c,t,"Switch case limit");
        cases[count].token=p;cases[count].label=label(e);
        p++;
        if(eq(t->s,"Default")) {
            if(default_label)fail(e->c,t,"duplicate Default label");
            default_label=cases[count].label;
        }
        else {
            uint64_t v=constant_expression(e->c,&p,e->f?e->f->pkg:"",1,0,1);
            if(selector.t.bits<64) {
                uint64_t mask=(UINT64_C(1)<<selector.t.bits)-1;
                v&=mask;
                if(!selector.t.uns&&(v&(UINT64_C(1)<<(selector.t.bits-1))))v|=~mask;
            }
            cases[count].value=v;
            for(i=0;i<count;i++)if(cases[i].label!=default_label&&cases[i].value==v)
                fail(e->c,t,"duplicate Case value after conversion to Switch type");
            out(e,"    if %s == %" PRId64 " goto L%d\n",selector.r,(int64_t)v,cases[count].label);
        }
        if(!eq(at(e->c,p)->s,":"))fail(e->c,at(e->c,p),"Case/Default requires ':'");
        count++;
    }
    if(!count&&start!=end)fail(e->c,at(e->c,start),"Switch body requires Case or Default labels");
    if(count&&cases[0].token!=start)fail(e->c,at(e->c,start),"statement before first Switch label");
    out(e,"    goto L%d\n",default_label?default_label:done);
    if(e->loops>=CM_LIMIT_DEPTH)fail(e->c,et(e,0),"control-flow nesting limit");
    e->scope++;
    e->br[e->loops]=done;e->co[e->loops]=-1;e->loop_scope[e->loops++]=e->scope;
    e->pos=start;i=0;
    while(e->pos<end) {
        if(i<count&&e->pos==cases[i].token) {
            int dummy=e->pos+1;
            if(eq(et(e,0)->s,"Case"))constant_expression(e->c,&dummy,e->f?e->f->pkg:"",1,0,1);
            e->pos=dummy;eneed(e,":");
            out(e,"L%d:\n",cases[i++].label);
        }
        else {
            if(et(e,0)->kind==1&&eq(et(e,1)->s,":"))
                fail(e->c,et(e,0),"a variable declared under Case must be enclosed in a block");
            statement(e);
        }
    }
    eneed(e,"}");e->loops--;
    cleanup(e,e->scope);e->scope--;e->nv=nv;
    out(e,"L%d:\n",done);
}

static void try_statement(Emit*e) {
    int handler=label(e),done=label(e),scope=e->scope+1,matched=0,catchall=0;
    char*exception=reg(e,ptrtype()),*old_caught=e->caught;
    if(e->tries>=CM_LIMIT_DEPTH)fail(e->c,et(e,0),"Try nesting limit");
    e->try_scopes[e->tries++]=scope;
    catch_ordinary(e,handler);
    block(e);
    out(e,"    pop_eh\n    goto L%d\nL%d:\n    .get_results (%s)\n    pop_eh\n",done,handler,exception);
    e->tries--;
    cleanup_exception(e,scope);e->caught=exception;
    while(eq(et(e,0)->s,"Catch")||eq(et(e,0)->s,"Catchall")) {
        int isall=eat(e,"Catchall"),next=label(e),nv=e->nv;
        if(catchall)fail(e->c,et(e,0),"Catch after Catchall is unreachable");
        matched++;
        if(isall)catchall=1;
        else {
            Type type;char*name,*tag=reg(e,ptrtype()),*tagtext=fmt(e->c,"$S%d",e->reg[3]++);
            int old=e->c->pos;Var*v;Expr target={0},value;
            int parenthesized;
            eneed(e,"Catch");parenthesized=eat(e,"(");
            if(et(e,0)->kind!=1)fail(e->c,et(e,0),"Catch requires a named typed parameter");
            name=et(e,0)->s;e->pos++;eneed(e,":");
            e->c->pos=e->pos;type=parse_type(e->c);e->pos=e->c->pos;e->c->pos=old;if(parenthesized)eneed(e,")");
            validate_type(e->c,type,e->f?e->f->pkg:"",0);
            if(owned_value(type))fail(e->c,et(e,0),"Catch class values and class arrays by reference");
            out(e,"    %s = getprop %s, '__cm_type'\n    if_null %s, L%d\n    %s = %s\n",
                tag,exception,tag,next,tagtext,tag);
            out(e,"    if %s != %s goto L%d\n",tagtext,quote(e->c,type_key(e->c,type,e->f?e->f->pkg:"")),next);
            e->scope++;v=newvar(e,name,type);target.t=type;target.lv=1;target.cell=v->cell;target.initializing=1;
            value=val(type,reg(e,type));
            out(e,"    %s = getprop %s, '__cm_value'\n    %s = %s\n",tag,exception,value.r,tag);
            storeval(e,target,value);
        }
        block(e);
        if(!isall){cleanup(e,e->scope);e->scope--;}
        e->nv=nv;
        out(e,"    goto L%d\nL%d:\n",done,next);
    }
    if(!matched)fail(e->c,et(e,0),"Try requires Catch or Catchall");
    if(!catchall)out(e,"    '%s'(%s)\n",helper(e,"exception_forward"),exception);
    out(e,"L%d:\n",done);e->caught=old_caught;
}

static void target_statement(Emit*e) {
    char*sender=str(e->c,"");Expr receiver={0},args[CM_LIMIT_PARAMS];
    Cls*owner=NULL;Func*chosen=NULL;int n=0,i,j,preferred=0;uint64_t id;
    if(!eq(et(e,0)->s,":")&&!eq(et(e,0)->s,"::")) {
        if(et(e,0)->kind!=1)fail(e->c,et(e,0),"Target sender requires an identifier tag");
        sender=et(e,0)->s;e->pos++;
    }
    if(!eat(e,"::")) {
        eneed(e,":");receiver=readval(e,expr(e,1));eneed(e,":");
        owner=find_class(e->c,receiver.t.base,e->f?e->f->pkg:"");
        if(!owner||receiver.t.count||receiver.t.ptr>1)fail(e->c,et(e,0),"Target receiver must be a class object or reference");
        if(class_reference(receiver.t)) {
            char*object=reg(e,ptrtype());out(e,"    %s = '%s'(%s,0)\n",object,helper(e,"class_get"),receiver.r);
            receiver.r=object;
        }
    }
    if(!eq(et(e,0)->s,":")) {
        do {
            if(n>=CM_LIMIT_PARAMS)fail(e->c,et(e,0),"Target argument limit");
            args[n]=expr(e,1);if(!args[n].name)args[n]=readval(e,args[n]);n++;
        }while(eat(e,","));
    }
    eneed(e,":");id=constant_expression(e->c,&e->pos,e->f?e->f->pkg:"",1,0,1);eneed(e,";");
    if(!owner)for(i=0;i<e->c->nf;i++) {
        Func*f=&e->c->func[i];
        if(f->hit_sender&&f->hit_id==id&&eq(f->hit_sender,sender)&&!*f->owner&&eq(f->pkg,e->f?e->f->pkg:""))preferred=1;
    }
    for(i=0;i<e->c->nf;i++) {
        Func*f=&e->c->func[i];Cls*k;
        if(!f->hit_sender||f->hit_id!=id||!eq(f->hit_sender,sender)||n<f->required||n>f->np)continue;
        if(owner) {
            k=owner;while(k&&(!eq(f->owner,k->name)||!eq(f->pkg,k->pkg)))k=*k->base?find_class(e->c,k->base,k->pkg):NULL;
            if(!k)continue;
        }else if(*f->owner||(preferred&&!eq(f->pkg,e->f?e->f->pkg:"")))continue;
        for(j=0;j<n;j++)if(conversion_rank(e,args[j],f->params[j].t,f->pkg)<0)break;
        if(j!=n)continue;
        if(chosen)fail(e->c,et(e,0),"ambiguous Hit for Target %s:%" PRIu64,sender,id);
        chosen=f;
    }
    if(!chosen)fail(e->c,et(e,0),"no compatible Hit for Target %s:%" PRIu64,sender,id);
    (void)invoke_function(e,chosen,owner?receiver.r:NULL,args,n);
}

static void statement(Emit*e) {
    Tok*t=et(e, 0);
    int before=e->pos;
    if (++e->depth>CM_LIMIT_DEPTH)fail(e->c, t, "statement nesting limit");
    if(e->c->directive_end&&e->c->directive_end[e->pos])e->pos=e->c->directive_end[e->pos];
    else if (eat(e, ";")) {
    }
    else if (eq(t->s, "{"))block(e);
    else if (eat(e, "If"))if_statement(e);
    else if(eat(e,"Try"))try_statement(e);
    else if(eat(e,"Target"))target_statement(e);
    else if(eat(e,"Throw")) {
        if(eat(e,";")) {
            if(!e->caught)fail(e->c,t,"Throw without a value requires an active Catch");
            out(e,"    '%s'(%s)\n",helper(e,"exception_forward"),e->caught);
        }
        else {
            Expr value=readval(e,expr(e,1));char*exception=reg(e,ptrtype()),*tag=reg(e,ptrtype());
            eneed(e,";");
            if(owned_value(value.t))fail(e->c,t,"Throw class values and class arrays by reference");
            out(e,"    %s = new ['Exception']\n    %s['message'] = 'CMotive user exception'\n",exception,exception);
            if(value.t.bits==8&&value.t.ptr==1&&!value.t.function_id) {
                char *message=fmt(e->c,"$S%d",e->reg[3]++);
                out(e,"    %s = '%s'(%s)\n    %s['message'] = %s\n",message,
                    helper(e,"exception_text"),value.r,exception,message);
            }
            out(e,"    %s = new ['String']\n    %s = %s\n    %s = setprop '__cm_type', %s\n",
                tag,tag,quote(e->c,type_key(e->c,value.t,e->f?e->f->pkg:"")),exception,tag);
            out(e,"    %s = setprop '__cm_value', %s\n    throw %s\n",exception,boxed(e,value),exception);
        }
    }
    else if(eat(e,"Switch"))switch_statement(e);
    else if (eat(e, "While")) {
        int start=label(e), done=label(e);
        Expr cond;
        if (e->loops>=CM_LIMIT_DEPTH)fail(e->c, t, "loop depth limit");
        e->br[e->loops]=done;
        e->loop_scope[e->loops]=e->scope+1;
        e->co[e->loops++]=start;
        out(e, "L%d:\n", start);
        eneed(e, "(");
        cond=boolean(e, expr(e, 1));
        eneed(e, ")");
        cleanup_temporaries(e,0);
        out(e, "    unless %s goto L%d\n", cond.r, done);
        scoped_statement(e);
        out(e, "    goto L%d\nL%d:\n", start, done);
        e->loops--;
    }
    else if (eat(e, "Do")) {
        int start=label(e), condlab=label(e), done=label(e);
        Expr cond;
        if (e->loops>=CM_LIMIT_DEPTH)fail(e->c, t, "loop depth limit");
        e->br[e->loops]=done;
        e->loop_scope[e->loops]=e->scope+1;
        e->co[e->loops++]=condlab;
        out(e, "L%d:\n", start);
        scoped_statement(e);
        eneed(e, "While");
        eneed(e, "(");
        out(e, "L%d:\n", condlab);
        cond=boolean(e, expr(e, 1));
        eneed(e, ")");
        eneed(e, ";");
        cleanup_temporaries(e,0);
        out(e, "    if %s goto L%d\nL%d:\n", cond.r, start, done);
        e->loops--;
    }
    else if (eat(e, "For")) {
        int start=label(e), inc=label(e), done=label(e), is, ie, after, nv=e->nv;
        Expr cond;
        if (e->loops>=CM_LIMIT_DEPTH)fail(e->c, t, "loop depth limit");
        e->scope++;
        eneed(e, "(");
        if (!eat(e, ";")) {
            if (et(e, 0)->kind==1&&eq(et(e, 1)->s, ":"))local_decl(e, 1);
            else {
                expr(e, 1);
                eneed(e, ";");
            }
        }
        cleanup_temporaries(e,0);
        out(e, "L%d:\n", start);
        if (!eat(e, ";")) {
            cond=boolean(e, expr(e, 1));
            eneed(e, ";");
            cleanup_temporaries(e,0);
            out(e, "    unless %s goto L%d\n", cond.r, done);
        }
        is=e->pos;
        {
            int depth=0;
            while (e->pos<e->end) {
                if (eq(et(e, 0)->s, ")")&&!depth)break;
                if (eq(et(e, 0)->s, "("))depth++;
                if (eq(et(e, 0)->s, ")"))depth--;
                e->pos++;
            }
        }
        ie=e->pos;
        eneed(e, ")");
        e->br[e->loops]=done;
        e->loop_scope[e->loops]=e->scope+1;
        e->co[e->loops++]=inc;
        scoped_statement(e);
        after=e->pos;
        out(e, "L%d:\n", inc);
        e->pos=is;
        if (is<ie) {
            expr(e, 1);
            if (e->pos!=ie)fail(e->c, et(e, 0), "invalid For increment");
        }
        e->pos=after;
        cleanup_temporaries(e,0);
        out(e, "    goto L%d\nL%d:\n", start, done);
        e->loops--;
        cleanup(e, e->scope);
        e->nv=nv;
        e->scope--;
    }
    else if (eat(e, "Break")||eat(e, "Continue")) {
        int level=e->loops-1;
        if(eq(t->s,"Continue"))while(level>=0&&e->co[level]<0)level--;
        if(level<0)fail(e->c,t,"%s outside a %s",t->s,eq(t->s,"Break")?"loop or Switch":"loop");
        eneed(e,";");
        cleanup(e,e->loop_scope[level]);
        {int h;for(h=e->tries-1;h>=0&&e->try_scopes[h]>=e->loop_scope[level];h--)out(e,"    pop_eh\n");}
        out(e,"    goto L%d\n",eq(t->s,"Break")?e->br[level]:e->co[level]);
    }
    else if (eat(e, "Return")) {
        Expr x;
        if (!e->f)fail(e->c, t, "Return outside function");
        if (isvoid(e->f->ret)) {
            eneed(e, ";");
            cleanup(e, 0);
            out(e, "    .return ()\n");
        }
        else {
            x=convert(e, expr(e, 1), e->f->ret);
            eneed(e, ";");
            transfer_temporary(e,x);
            if(eq(e->f->sym,"cmotive_entry")) {
                char*previous=reg(e,ptrtype()),*exception=reg(e,ptrtype());
                int failed=label(e),ready=label(e);
                out(e,"    '%s'()\n    %s = get_global '__cmotive_global_closing_v1'\n    '%s'()\n",
                    helper(e,"task_drain"),previous,helper(e,"shutdown_begin"));
                catch_ordinary(e,failed);
                cleanup(e,0);
                /* A caught destructor error can cancel Return. The task-start
                 * restriction is temporary until local cleanup succeeds. */
                out(e,"    pop_eh\n    goto L%d\nL%d:\n    .get_results (%s)\n    pop_eh\n"
                    "    set_global '__cmotive_global_closing_v1', %s\n    '%s'(%s)\nL%d:\n",
                    ready,failed,exception,previous,helper(e,"exception_forward"),exception,ready);
                out(e,"    '%s'()\n",helper(e,"main_finish"));
            }else cleanup(e,0);
            if (eq(e->f->sym, "cmotive_entry"))out(e,"    exit %s\n",x.r);
            else out(e, "    .return (%s)\n", x.r);
        }
    }
    else if (eat(e, "Delete")) {
        Expr x=expr(e, 1);
        eneed(e, ";");
        destroy(e, x);
    }
    else if (et(e, 0)->kind==1&&eq(et(e, 1)->s, ":")) {
        local_decl(e, 1);
    }
    else if (eq(t->s, "Target")||eq(t->s, "Getall")||eq(t->s, "Asm"))fail(e->c, t, "unsupported statement '%s'", t->s);
    else {
        Expr x=expr(e, 1);
        if (x.name)fail(e->c, t, "unknown identifier '%s'", x.name);
        eneed(e, ";");
    }
    cleanup_temporaries(e,0);
    if (e->pos<=before)fail(e->c, t, "statement parser made no progress");
    e->depth--;
}

static void emit_setup(Ctx*c, Emit*e, Func*f, Cls*k) {
    memset(e, 0, sizeof(*e));
    e->c=c;
    e->f=f;
    e->cls=k;
    c->pkg=f?f->pkg:"CMotiveDefault";
    e->vcap=32;
    e->vars=alloc(c,(size_t)e->vcap*sizeof(Var));
}

static void emit_function(Ctx*c, Func*f) {
    Emit e;
    int i,unwind;
    Cls*k=*f->owner?find_class(c, f->owner, f->pkg):NULL;
    emit_setup(c, &e, f, k);
    e.pos=f->body;
    e.end=f->end;
    out(&e, ".sub '%s'%s\n", f->sym, eq(f->sym, "cmotive_entry")?" :main":"");
    if (k) {
        e.self="self";
        out(&e, "    .param pmc self\n");
    }
    if(eq(f->sym,"cmotive_entry")&&f->np) {
        out(&e,"    .param pmc __cmotive_raw_argv\n"
            "    .local int arg0, __cmotive_arg_index, __cmotive_byte_index, __cmotive_byte_count, __cmotive_byte\n"
            "    .local pmc arg1, __cmotive_argv_data, __cmotive_arg_data, __cmotive_arg_pointer, __cmotive_bytes, __cmotive_launch\n"
            "    .local string __cmotive_arg_text\n");
    }
    else for (i=0; i<f->np; i++)out(&e, "    .param %s arg%d\n", rt(f->params[i].t), i);
    e.cleanup_stack=reg(&e,ptrtype());e.temporary_stack=reg(&e,ptrtype());unwind=label(&e);
    out(&e,"    %s = new ['ResizablePMCArray']\n    %s = new ['ResizablePMCArray']\n",e.cleanup_stack,e.temporary_stack);
    catch_ordinary(&e,unwind);
    if(eq(f->sym,"cmotive_entry")&&f->np) {
        /* Parrot passes one array of user arguments to :main. Materialize the
         * language's argc/argv convention as managed, terminated UTF-8 bytes.
         * The launch record supplies argv[0] without changing tool-image argv. */
        out(&e,"    __cmotive_launch = compreg '__cmotive_launch_v1'\n"
            "    if_null __cmotive_launch, __cmotive_argv_missing\n"
            "    arg0 = elements __cmotive_raw_argv\n    inc arg0\n"
            "    __cmotive_argv_data = new ['ResizablePMCArray']\n"
            "    __cmotive_arg_index = 0\n"
            "__cmotive_argv_next:\n"
            "    if __cmotive_arg_index >= arg0 goto __cmotive_argv_done\n"
            "    if __cmotive_arg_index goto __cmotive_argv_user\n"
            "    __cmotive_arg_text = __cmotive_launch['program_path']\n"
            "    goto __cmotive_argv_string\n"
            "__cmotive_argv_user:\n"
            "    __cmotive_byte_index = __cmotive_arg_index - 1\n"
            "    __cmotive_arg_text = __cmotive_raw_argv[__cmotive_byte_index]\n"
            "__cmotive_argv_string:\n"
            "    __cmotive_bytes = new ['ByteBuffer']\n"
            "    __cmotive_bytes = __cmotive_arg_text\n"
            "    __cmotive_byte_count = elements __cmotive_bytes\n"
            "    if __cmotive_byte_count >= 1048576 goto __cmotive_argv_large\n"
            "    __cmotive_arg_data = new ['ResizablePMCArray']\n"
            "    __cmotive_byte_index = 0\n"
            "__cmotive_argv_byte:\n"
            "    if __cmotive_byte_index >= __cmotive_byte_count goto __cmotive_argv_terminated\n"
            "    __cmotive_byte = __cmotive_bytes[__cmotive_byte_index]\n"
            "    if __cmotive_byte < 128 goto __cmotive_argv_store\n"
            "    __cmotive_byte -= 256\n"
            "__cmotive_argv_store:\n"
            "    __cmotive_arg_data[__cmotive_byte_index] = __cmotive_byte\n"
            "    inc __cmotive_byte_index\n    goto __cmotive_argv_byte\n"
            "__cmotive_argv_terminated:\n"
            "    __cmotive_arg_data[__cmotive_byte_count] = 0\n"
            "    __cmotive_arg_pointer = '%s'(__cmotive_arg_data,0)\n"
            "    push __cmotive_argv_data, __cmotive_arg_pointer\n"
            "    inc __cmotive_arg_index\n    goto __cmotive_argv_next\n"
            "__cmotive_argv_done:\n"
            "    null __cmotive_arg_pointer\n    push __cmotive_argv_data, __cmotive_arg_pointer\n"
            "    arg1 = '%s'(__cmotive_argv_data,0)\n"
            "    goto __cmotive_argv_ready\n"
            "__cmotive_argv_missing:\n    die 'formal main requires a managed launch record'\n"
            "__cmotive_argv_large:\n    die 'argument exceeds managed string limit'\n"
            "__cmotive_argv_ready:\n",helper(&e,"ptr"),helper(&e,"ptr"));
    }
    for (i=0; i<f->np; i++) {
        Var*v=newvar(&e, f->params[i].name, f->params[i].t);
        out(&e, "    %s[0] = arg%d\n", v->cell, i);
        if(owned_value(v->t)) {
            char*entry=reg(&e,ptrtype());v->cleanup=1;
            out(&e,"    %s = new ['ResizablePMCArray']\n    %s[0] = arg%d\n    %s[1] = 0\n    push %s, %s\n",entry,entry,i,entry,e.cleanup_stack,entry);
        }
    }
    while (e.pos<e.end) {
        statement(&e);
    }
    cleanup(&e, 0);
    if (isvoid(f->ret))out(&e, "    pop_eh\n    .return ()\n");
    else out(&e, "    die 'non-Void function reached its end without Return'\n");
    {
        char*exception=reg(&e,ptrtype());
        out(&e,"L%d:\n    .get_results (%s)\n    pop_eh\n",unwind,exception);
        if(eq(f->sym,"cmotive_entry"))out(&e,"    '%s'()\n",helper(&e,"shutdown_begin"));
        cleanup_exception(&e,0);
        if(eq(f->sym,"cmotive_entry"))out(&e,"    '%s'(%s)\n",helper(&e,"main_finish"),exception);
        out(&e,"    '%s'(%s)\n",helper(&e,"exception_forward"),exception);
    }
    out(&e, ".end\n\n");
    append(c, &c->out, e.code.s);
    symbol(c, 0, f->sym);
}

static void emit_copy_fields(Emit*e,Cls*k,const char*destination,const char*source) {
    int i;
    if(*k->base)emit_copy_fields(e,find_class(e->c,k->base,k->pkg),destination,source);
    for(i=0;i<k->nf;i++) {
        Field*f=&k->fields[i];char*to=reg(e,ptrtype()),*from=reg(e,ptrtype()),*value=reg(e,ptrtype());
        out(e,"    %s = %s[%s]\n    %s = %s[%s]\n    %s = %s[0]\n",to,destination,quote(e->c,f->name),from,source,quote(e->c,f->name),value,from);
        if(f->t.count) {
            char*target=reg(e,ptrtype());out(e,"    %s = %s[0]\n",target,to);
            if(class_array(f->t)) {
                Cls*element=find_class(e->c,f->t.base,k->pkg);
                char*assigner=class_function(e,element,"assign");
                out(e,"    '%s'(%s, %s, %ld, %s)\n",helper(e,"class_array_assign"),target,value,f->t.count,assigner);
            }else out(e,"    '%s'(%s, %s, %ld)\n",helper(e,"copy_array"),target,value,f->t.count);
        }
        else if(!f->t.ptr&&!f->t.bits&&!f->t.num&&!f->t.function_id) {
            Cls*child=find_class(e->c,f->t.base,k->pkg);char*target=reg(e,ptrtype());
            out(e,"    %s = %s[0]\n    '%s__assign'(%s, %s)\n",target,to,child->sym,target,value);
            if(child->external)symbol(e->c,1,fmt(e->c,"%s__assign",child->sym));
        }
        else out(e,"    %s[0] = %s\n",to,value);
    }
}

static void emit_abort_fields(Emit*e,Cls*k,const char*object,const char*progress) {
    int i;
    for(i=k->nf-1;i>=0;i--) {
        Field*f=&k->fields[i];
        if(owned_value(f->t)) {
            Cls*child=find_class(e->c,f->t.base,k->pkg);char*cell=reg(e,ptrtype()),*value=reg(e,ptrtype());int skip=label(e);
            if(progress)out(e,"    if %s < %d goto L%d\n",progress,i+2,skip);
            out(e,"    %s = %s[%s]\n    if_null %s, L%d\n    %s = %s[0]\n    if_null %s, L%d\n",
                cell,object,quote(e->c,f->name),cell,skip,value,cell,value,skip);
            if(class_array(f->t))out(e,"    '%s'(%s)\n",helper(e,"class_array_dispose"),value);
            else {
                out(e,"    '%s__dispose'(%s)\n",child->sym,value);
                if(child->external)symbol(e->c,1,fmt(e->c,"%s__dispose",child->sym));
            }
            out(e,"    %s['__deleted'] = 1\nL%d:\n",value,skip);
        }
    }
    if(*k->base) {
        Cls*base=find_class(e->c,k->base,k->pkg);int aborted=label(e),done=label(e);
        if(progress)out(e,"    if %s == -1 goto L%d\n    if %s < 1 goto L%d\n",progress,aborted,progress,done);
        out(e,"    '%s__dispose'(%s)\n    goto L%d\nL%d:\n",base->sym,object,done,aborted);
        if(progress)out(e,"    '%s__abort'(%s)\n",base->sym,object);
        out(e,"L%d:\n",done);
        if(base->external) {symbol(e->c,1,fmt(e->c,"%s__dispose",base->sym));if(progress)symbol(e->c,1,fmt(e->c,"%s__abort",base->sym));}
    }
}

static void emit_class(Ctx*c, Cls*k) {
    Emit e;
    Func f= {
        0
    };
    int i,failed,fatal;
    char*r,*progress,*exception;
    f.pkg=k->pkg;
    f.owner=k->name;
    f.ret=base_type(c, k->name);
    emit_setup(c, &e, &f, k);
    e.end=c->nt-1;
    r=reg(&e, ptrtype());
    e.self=r;
    out(&e, ".sub '%s'\n    .param int zero :optional\n", k->sym);
    progress=reg(&e,ti(32,0));exception=reg(&e,ptrtype());failed=label(&e);fatal=label(&e);
    e.temporary_stack=reg(&e,ptrtype());out(&e,"    %s = new ['ResizablePMCArray']\n",e.temporary_stack);
    out(&e,"    null %s\n    %s = 0\n",r,progress);
    catch_ordinary(&e,failed);
    if (k->base&&*k->base) {
        Cls*b=find_class(c, k->base, k->pkg);
        if (!b)fail(c, NULL, "unknown base class '%s'", k->base);
        if (b->external)symbol(c, 1, b->sym);
        out(&e, "    %s = '%s'(zero)\n    %s = -1\n", r, b->sym,progress);
        {
            Func*ctor=find_func(c, b->name, b->pkg, b->name, 0);
            if (ctor&&ctor->ctor) {
                int done=label(&e);
                if (ctor->external)symbol(c, 1, ctor->sym);
                Expr args[CM_LIMIT_PARAMS];
                int count,j;
                out(&e,"    if zero goto L%d\n",done);
                count=prepare_arguments(&e,ctor,args,0);
                out(&e,"    '%s'(%s",ctor->sym,r);
                for(j=0;j<count;j++)out(&e,", %s",args[j].r);
                out(&e,")\nL%d:\n",done);
            }
        }
    }
    else out(&e, "    %s = new ['Hash']\n", r);
    out(&e, "    %s = 1\n    %s['__type'] = %s\n    %s['__deleted'] = 0\n",progress, r, quote(c, k->sym), r);
    install_vtable(&e,k,r,0);
    {
        char*p=reg(&e,ptrtype());
        out(&e,"    %s = get_global '%s__dispose'\n    %s['__dispose'] = %s\n",p,k->sym,r,p);
    }
    for (i=0; i<k->nf; i++) {
        Field*f=&k->fields[i];
        Expr target= {
            0
        };
        char*cell=reg(&e, ptrtype());
        if (k->base&&*k->base) {
            Cls*b=find_class(c, k->base, k->pkg);
            if (b&&find_field(c, b, f->name))fail(c, NULL, "field shadows inherited member '%s'", f->name);
        }
        out(&e, "    %s = new ['ResizablePMCArray']\n    %s[%s] = %s\n    %s = setprop '__cm_owner', %s\n",
            cell, r, quote(c, f->name), cell,cell,r);
        target.t=f->t;
        target.initializing=1;
        target.cell=cell;
        target.lv=1;
        {
            int z=label(&e), done=label(&e);
            out(&e, "    if zero goto L%d\n", z);
            e.pos=f->init;
            if(k->generated&&class_array(f->t))storeval(&e,target,build_class_array(&e,f->t,fmt(c,"%ld",f->t.count),1,0,0));
            else if(k->generated&&class_value(f->t))storeval(&e,target,construct(&e,f->t,-1));
            else initialize(&e, target, f->init>=0);
            if (f->init>=0&&e.pos!=f->end)fail(c, at(c, e.pos), "invalid field initializer");
            out(&e, "    goto L%d\nL%d:\n", done, z);
            if(class_array(f->t))storeval(&e,target,build_class_array(&e,f->t,fmt(c,"%ld",f->t.count),1,0,0));
            else if (!f->t.ptr&&!f->t.count&&!f->t.bits&&!f->t.num&&!f->t.function_id) {
                Expr value=construct(&e, f->t, -1);
                storeval(&e, target, value);
            }
            else initialize(&e, target, 0);
            out(&e, "L%d:\n", done);
        }
        out(&e,"    %s = %d\n",progress,i+2);
        cleanup_temporaries(&e,0);
    }
    out(&e,"    pop_eh\n    .return (%s)\nL%d:\n    .get_results (%s)\n    pop_eh\n",r,failed,exception);
    catch_ordinary(&e,fatal);
    cleanup_temporaries(&e,1);
    emit_abort_fields(&e,k,r,progress);
    {
        int empty=label(&e);out(&e,"    if_null %s, L%d\n    %s['__deleted'] = 1\nL%d:\n",r,empty,r,empty);
    }
    out(&e,"    pop_eh\n    '%s'(%s)\nL%d:\n    pop_eh\n    $P0 = getstderr\n    print $P0, \"destructor threw during exception unwinding\\n\"\n    exit 70\n.end\n\n",helper(&e,"exception_forward"),exception,fatal);
    append(c, &c->out, e.code.s);
    symbol(c, 0, k->sym);
    emit_setup(c,&e,&f,k);
    e.self="self";e.end=c->nt-1;
    out(&e,".sub '%s__dispose'\n    .param pmc self\n",k->sym);
    {
        Func*destructor=NULL;char*remaining=reg(&e,ti(32,0)),*exception=reg(&e,ptrtype());
        int handler=label(&e),terminal=label(&e),disposed=label(&e),recursive=label(&e);
        char*guard=quote(c,fmt(c,"__destroying_%s",k->sym));
        out(&e,"    %s = self['__deleted']\n    if %s goto L%d\n    %s = self[%s]\n    if %s goto L%d\n    self[%s] = 1\n",remaining,remaining,disposed,remaining,guard,remaining,recursive,guard);
        for(i=0;i<c->nf;i++)if(c->func[i].dtor&&eq(c->func[i].owner,k->name)&&eq(c->func[i].pkg,k->pkg)){destructor=&c->func[i];break;}
        out(&e,"    %s = %d\n",remaining,k->nf+1);
        catch_ordinary(&e,handler);
        install_vtable(&e,k,"self",1);
        if(destructor) {
            out(&e,"    '%s'(self)\n",destructor->sym);
            if(destructor->external)symbol(c,1,destructor->sym);
        }
        for(i=k->nf-1;i>=0;i--)if(owned_value(k->fields[i].t)) {
            Field*field=&k->fields[i];Cls*child=find_class(c,field->t.base,k->pkg);
            char*cell=reg(&e,ptrtype()),*value=reg(&e,ptrtype());
            out(&e,"    %s = %d\n    %s = self[%s]\n    %s = %s[0]\n",
                remaining,i+1,cell,quote(c,field->name),value,cell);
            if(class_array(field->t))out(&e,"    '%s'(%s)\n",helper(&e,"class_array_dispose"),value);
            else {
                out(&e,"    '%s__dispose'(%s)\n",child->sym,value);
                if(child->external)symbol(c,1,fmt(c,"%s__dispose",child->sym));
            }
        }
        if(*k->base) {
            Cls*base=find_class(c,k->base,k->pkg);
            out(&e,"    %s = 0\n    '%s__dispose'(self)\n",remaining,base->sym);
            if(base->external)symbol(c,1,fmt(c,"%s__dispose",base->sym));
        }
        out(&e,"    pop_eh\n    self['__deleted'] = 1\n    .return ()\nL%d:\n    .get_results (%s)\n    pop_eh\n",handler,exception);
        catch_ordinary(&e,terminal);
        emit_abort_fields(&e,k,"self",remaining);
        out(&e,"    pop_eh\n    self['__deleted'] = 1\n    '%s'(%s)\nL%d:\n    pop_eh\n    $P0 = getstderr\n    print $P0, \"destructor threw during exception unwinding\\n\"\n    exit 70\nL%d:\n    die 'recursive destruction of the same object'\nL%d:\n    .return ()\n.end\n\n",helper(&e,"exception_forward"),exception,terminal,recursive,disposed);
    }
    append(c,&c->out,e.code.s);
    symbol(c,0,fmt(c,"%s__dispose",k->sym));
    emit_setup(c,&e,&f,k);
    out(&e,".sub '%s__abort'\n    .param pmc object\n",k->sym);
    emit_abort_fields(&e,k,"object",NULL);
    out(&e,"    object['__deleted'] = 1\n    .return ()\n.end\n\n");append(c,&c->out,e.code.s);symbol(c,0,fmt(c,"%s__abort",k->sym));
    if(k->noncopyable) {
        /* Export the normal helper symbols, but reject direct/stale callers
           before allocating, changing fields, or duplicating an owner. */
        emit_setup(c,&e,&f,k);
        out(&e,".sub '%s__assign'\n    .param pmc destination\n    .param pmc source\n    die 'assignment of NonCopyable class is forbidden'\n.end\n\n",k->sym);
        append(c,&c->out,e.code.s);symbol(c,0,fmt(c,"%s__assign",k->sym));
        emit_setup(c,&e,&f,k);
        out(&e,".sub '%s__clone'\n    .param pmc source\n    die 'copy of NonCopyable class is forbidden'\n.end\n\n",k->sym);
        append(c,&c->out,e.code.s);symbol(c,0,fmt(c,"%s__clone",k->sym));
        return;
    }
    emit_setup(c,&e,&f,k);
    out(&e,".sub '%s__assign'\n    .param pmc destination\n    .param pmc source\n",k->sym);
    out(&e,"    '%s'(destination)\n    '%s'(source)\n",helper(&e,"alive"),helper(&e,"alive"));
    emit_copy_fields(&e,k,"destination","source");out(&e,"    .return ()\n.end\n\n");append(c,&c->out,e.code.s);symbol(c,0,fmt(c,"%s__assign",k->sym));
    emit_setup(c,&e,&f,k);
    out(&e,".sub '%s__clone'\n    .param pmc source\n    $P0 = '%s'(1)\n"
        CM_PIR_ORDINARY_HANDLER("failed")
        "    '%s__assign'($P0,source)\n    pop_eh\n    .return ($P0)\n"
        "failed:\n    .get_results ($P1)\n    pop_eh\n"
        CM_PIR_ORDINARY_HANDLER("fatal")
        "    '%s__abort'($P0)\n    pop_eh\n    '%s'($P1)\n"
        "fatal:\n    pop_eh\n    $P2 = getstderr\n    print $P2, \"destructor threw during exception unwinding\\n\"\n    exit 70\n.end\n\n",
        k->sym,k->sym,k->sym,k->sym,helper(&e,"exception_forward"));
    append(c,&c->out,e.code.s);symbol(c,0,fmt(c,"%s__clone",k->sym));
}

static void emit_globals(Ctx*c) {
    Emit e;
    Func f= {
        0
    };
    int i, any=0,failed;
    f.pkg="";
    emit_setup(c, &e, &f, NULL);
    e.end=c->nt-1;
    out(&e, ".sub '%s_globals' :load :init\n", c->helper);
    e.temporary_stack=reg(&e,ptrtype());failed=label(&e);
    out(&e,"    %s = new ['ResizablePMCArray']\n",e.temporary_stack);
    catch_ordinary(&e,failed);
    for (i=0; i<c->ng; i++) {
        Global*g=&c->globals[i];
        Expr target= {
            0
        };
        char*cell;
        if (g->external||g->t.storage==2)continue;
        any=1;
        f.pkg=g->pkg;c->pkg=g->pkg;
        cell=reg(&e, ptrtype());
        out(&e, "    %s = new ['ResizablePMCArray']\n    set_global '%s', %s\n", cell, g->sym, cell);
        target.t=g->t;
        target.cell=cell;
        target.lv=1;
        e.pos=g->init;
        initialize(&e, target, g->init>=0);
        if (g->init>=0&&e.pos!=g->end)fail(c, at(c, e.pos), "invalid global initializer");
        if(owned_value(g->t)) {Expr value=readval(&e,target);out(&e,"    '%s'(%s)\n",helper(&e,"global_own"),value.r);}
        cleanup_temporaries(&e,0);
        symbol(c, 0, g->sym);
    }
    {
        char*exception=reg(&e,ptrtype());
        out(&e,"    pop_eh\n    .return ()\nL%d:\n    .get_results (%s)\n    pop_eh\n",failed,exception);
        cleanup_temporaries(&e,1);
        out(&e,"    '%s'(1)\n    '%s'(%s)\n.end\n\n",helper(&e,"global_finish"),helper(&e,"exception_forward"),exception);
    }
    if (any)append(c, &c->out, e.code.s);
    for(i=0;i<c->ng;i++) {
        Global*g=&c->globals[i];Expr target={0};
        if(g->external||g->t.storage!=2)continue;
        f.pkg=g->pkg;emit_setup(c,&e,&f,NULL);e.end=c->nt-1;target.t=g->t;target.lv=1;target.cell=reg(&e,ptrtype());
        out(&e,".sub '%s'\n    %s = '%s'(%s)\n",g->sym,target.cell,helper(&e,"tls_cell"),quote(c,g->sym));
        e.temporary_stack=reg(&e,ptrtype());out(&e,"    %s = new ['ResizablePMCArray']\n",e.temporary_stack);
        e.pos=g->init;initialize_tls_cell(&e,target,g->init>=0);
        if(g->init>=0&&e.pos!=g->end)fail(c,at(c,e.pos),"invalid task-local initializer");
        out(&e,"    .return (%s)\n.end\n\n",target.cell);append(c,&c->out,e.code.s);symbol(c,0,g->sym);
    }
}

static const char *const task_helpers_template[]={
    ".sub '@PREFIX@_shutdown_begin'\n"
    "    $P0 = box 1\n"
    "    set_global '__cmotive_global_closing_v1', $P0\n"
    "    .return ()\n.end\n\n"

    /* The ordinary main-error path retains its original exception while
     * draining tasks and destroying main-task/global owners. Completed phases
     * are not repeated when a normal shutdown becomes exception unwinding. */
    ".sub '@PREFIX@_main_finish'\n"
    "    .param pmc exception :optional\n"
    "    $P0 = get_global '__cmotive_shutdown_v1'\n"
    "    unless_null $P0, state_ready\n"
    "    $P0 = new ['Hash']\n"
    "    set_global '__cmotive_shutdown_v1', $P0\n"
    "state_ready:\n"
    "    $I0 = $P0['__active']\n    if $I0 goto recursive\n"
    "    $I0 = $P0['__done']\n    if $I0 goto done\n"
    "    $P0['__active'] = 1\n"
    "    $I1 = isnull exception\n    $I1 = not $I1\n"
    CM_PIR_ORDINARY_HANDLER("failed")
    "    unless $I1 goto tls\n"
    "    $P1 = '@PREFIX@_task_current'()\n    $P1['__error'] = exception\n"
    "    '@PREFIX@_task_drain'(1)\n"
    "tls:\n"
    "    $I0 = $P0['__tls_done']\n    if $I0 goto globals\n"
    "    '@PREFIX@_task_tls_finish_current'()\n    $P0['__tls_done'] = 1\n"
    "globals:\n"
    "    $I0 = $P0['__globals_done']\n    if $I0 goto completed\n"
    "    '@PREFIX@_global_finish'($I1)\n    $P0['__globals_done'] = 1\n"
    "completed:\n"
    "    pop_eh\n    $P0['__active'] = 0\n    $P0['__done'] = 1\n"
    "done:\n    .return ()\n"
    "failed:\n"
    "    .get_results ($P1)\n    pop_eh\n    $P0['__active'] = 0\n    '@PREFIX@_exception_forward'($P1)\n"
    "recursive:\n    die 'recursive lifetime shutdown'\n.end\n\n"
,
    ".sub '@PREFIX@_global_own'\n"
    "    .param pmc object\n"
    "    $P0 = get_global '__cmotive_global_cleanup_v1'\n"
    "    unless_null $P0, append\n"
    "    $P0 = new ['ResizablePMCArray']\n"
    "    set_global '__cmotive_global_cleanup_v1', $P0\n"
    "append:\n"
    "    $P1 = new ['ResizablePMCArray']\n"
    "    $P1[0] = object\n"
    "    $P1[1] = 0\n"
    "    push $P0, $P1\n"
    "    .return ()\n"
    ".end\n"
    "\n"
    ".sub '@PREFIX@_global_finish'\n"
    "    .param int unwinding\n"
    "    $P0 = get_global '__cmotive_global_cleanup_v1'\n"
    "    if_null $P0, done\n"
    "    $P1 = box 1\n"
    "    set_global '__cmotive_global_closing_v1', $P1\n"
    "    '@PREFIX@_unwind'($P0,0,unwinding)\n"
    "done:\n"
    "    .return ()\n"
    ".end\n"
    "\n"
    ".sub '@PREFIX@_dispose_failed_init'\n"
    "    .param pmc object\n"
    "    $P0 = new ['ResizablePMCArray']\n"
    "    $P1 = new ['ResizablePMCArray']\n"
    "    $P1[0] = object\n"
    "    $P1[1] = 0\n"
    "    push $P0, $P1\n"
    "    '@PREFIX@_unwind'($P0,0,1)\n"
    "    .return ()\n"
    ".end\n"
    "\n"
,

    ".sub '@PREFIX@_tls_cell'\n"
    "    .param string key\n"
    "    $P0 = '@PREFIX@_task_current'()\n"
    "    $P1 = $P0['__tls_values']\n"
    "    unless_null $P1, lookup\n"
    "    $P1 = new ['Hash']\n"
    "    $P0['__tls_values'] = $P1\n"
    "lookup:\n"
    "    $P2 = $P1[key]\n"
    "    unless_null $P2, done\n"
    "    $I0 = $P0['__tls_closing']\n"
    "    if $I0 goto closing\n"
    "    $P2 = new ['ResizablePMCArray']\n"
    "    $P1[key] = $P2\n"
    "done:\n"
    "    .return ($P2)\n"
    "closing:\n"
    "    die 'new task-local storage requested during task teardown'\n"
    ".end\n"
    "\n"
    ".sub '@PREFIX@_tls_own'\n"
    "    .param pmc object\n"
    "    $P0 = '@PREFIX@_task_current'()\n"
    "    $P1 = $P0['__tls_cleanup']\n"
    "    unless_null $P1, append\n"
    "    $P1 = new ['ResizablePMCArray']\n"
    "    $P0['__tls_cleanup'] = $P1\n"
    "append:\n"
    "    $P2 = new ['ResizablePMCArray']\n"
    "    $P2[0] = object\n"
    "    $P2[1] = 0\n"
    "    push $P1, $P2\n"
    "    .return ()\n"
    ".end\n"
    "\n"
    ".sub '@PREFIX@_task_tls_finish'\n"
    "    .param pmc state\n"
    "    state['__tls_closing'] = 1\n"
    "    $P0 = state['__tls_cleanup']\n"
    "    if_null $P0, done\n"
    "    $P1 = state['__error']\n"
    "    $I0 = isnull $P1\n"
    "    $I0 = not $I0\n"
    "    '@PREFIX@_unwind'($P0,0,$I0)\n"
    "done:\n"
    "    .return ()\n"
    ".end\n"
    "\n"
    ".sub '@PREFIX@_task_tls_finish_current'\n"
    "    $P0 = '@PREFIX@_task_current'()\n"
    "    '@PREFIX@_task_tls_finish'($P0)\n"
    "    .return ()\n"
    ".end\n"
    "\n"
,

    ".sub '@PREFIX@_task_registry'\n"
    "    $P0 = get_global '__cmotive_tasks_v1'\n"
    "    unless_null $P0, done\n"
    "    $P0 = new ['ResizablePMCArray']\n"
    "    set_global '__cmotive_tasks_v1', $P0\n"
    "done:\n"
    "    .return ($P0)\n"
    ".end\n"
    "\n"
,
    ".sub '@PREFIX@_task_start'\n"
    "    .param pmc callback\n"
    "    .param pmc userdata\n"
    "    $P9 = get_global '__cmotive_global_closing_v1'\n"
    "    unless_null $P9, teardown\n"
    "    $P9 = '@PREFIX@_task_current'()\n"
    "    $I9 = $P9['__tls_closing']\n"
    "    if $I9 goto teardown\n"
    "    if_null callback, bad_callback\n"
    "    $S0 = typeof callback\n"
    "    if $S0 != 'Sub' goto bad_callback\n"
    "    $P0 = getprop callback, '__cm_signature'\n"
    "    if_null $P0, bad_callback\n"
    "    $S0 = $P0\n"
    "    if $S0 != 'fn_v_p1_a0_q0_1_v_p1_a0_q0_p0_a0_q0' goto bad_callback\n"
    "    $P0 = '@PREFIX@_task_registry'()\n"
    "    $I0 = elements $P0\n"
    "    $I1 = 0\n"
    "find_slot:\n"
    "    if $I1 >= $I0 goto append_slot\n"
    "    $P1 = $P0[$I1]\n"
    "    if_null $P1, found_slot\n"
    "    inc $I1\n"
    "    goto find_slot\n"
    "append_slot:\n"
    "    if $I1 >= 4096 goto limit\n"
    "found_slot:\n"
    "    $P1 = new ['Hash']\n"
    "    $P1['__task_magic'] = 'CMotiveTask1'\n"
    "    $P1['__done'] = 0\n"
    "    $P1['__claim'] = 0\n"
    "    $P1['__main'] = 0\n"
    "    $P1['__index'] = $I1\n"
    "    $P1['__callback'] = callback\n"
    "    $P1['__userdata'] = userdata\n"
    "    $P2 = new ['Hash']\n"
    "    $P3 = get_global '@PREFIX@_task_worker'\n"
    "    $P2['code'] = $P3\n"
    "    $P2['data'] = $P1\n"
    "    $P3 = new ['Task'], $P2\n"
    "    $P1['__task'] = $P3\n"
    "    $P3 = setprop '__cmotive_state', $P1\n"
    "    $P0[$I1] = $P1\n"
    "    schedule_local $P3\n"
    "    .return ($P1)\n"
    "bad_callback:\n"
    "    die 'Thread.Start requires a non-null Void* callback(Void*)'\n"
    "limit:\n"
    "    die 'managed task limit exceeded'\n"
    "teardown:\n"
    "    die 'cannot start a task during lifetime teardown'\n"
    ".end\n"
    "\n"
,
    /* CONTROL_EXIT must reach the VM immediately, not become a deferred
     * callback or task-local cleanup exception observed only by Join. */
    ".sub '@PREFIX@_task_worker'\n"
    "    .param pmc state\n"
    CM_PIR_ORDINARY_HANDLER("failed")
    "    $P0 = state['__callback']\n"
    "    $P1 = state['__userdata']\n"
    "    $P2 = $P0($P1)\n"
    "    pop_eh\n"
    "    state['__result'] = $P2\n"
    "    goto complete\n"
    "failed:\n"
    "    .get_results ($P2)\n"
    "    pop_eh\n"
    "    state['__error'] = $P2\n"
    "complete:\n"
    CM_PIR_ORDINARY_HANDLER("tls_failed")
    "    '@PREFIX@_task_tls_finish'(state)\n"
    "    pop_eh\n"
    "    goto tls_complete\n"
    "tls_failed:\n"
    "    .get_results ($P2)\n"
    "    pop_eh\n"
    "    state['__error'] = $P2\n"
    "tls_complete:\n"
    "    state['__done'] = 1\n"
    "    $I0 = state['__claim']\n"
    "    if $I0 != 2 goto finish\n"
    "    $P0 = state['__error']\n"
    "    unless_null $P0, finish\n"
    "    $P0 = '@PREFIX@_task_registry'()\n"
    "    $I0 = state['__index']\n"
    "    null $P1\n"
    "    $P0[$I0] = $P1\n"
    "finish:\n"
    "    .return ()\n"
    ".end\n"
    "\n"
,
    ".sub '@PREFIX@_task_current'\n"
    "    $P0 = getinterp\n"
    "    $P1 = $P0.'current_task'()\n"
    "    if_null $P1, unavailable\n"
    "    $P2 = getprop $P1, '__cmotive_state'\n"
    "    unless_null $P2, done\n"
    "    $P2 = new ['Hash']\n"
    "    $P2['__task_magic'] = 'CMotiveTask1'\n"
    "    $P2['__main'] = 1\n"
    "    $P2['__task'] = $P1\n"
    "    $P1 = setprop '__cmotive_state', $P2\n"
    "done:\n"
    "    .return ($P2)\n"
    "unavailable:\n"
    "    die 'current managed task is unavailable'\n"
    ".end\n"
    "\n"
,
    ".sub '@PREFIX@_task_validate'\n"
    "    .param pmc state\n"
    "    if_null state, bad\n"
    "    $S0 = typeof state\n"
    "    if $S0 != 'Hash' goto bad\n"
    "    $S0 = state['__task_magic']\n"
    "    if $S0 != 'CMotiveTask1' goto bad\n"
    "    .return ()\n"
    "bad:\n"
    "    die 'invalid managed task handle'\n"
    ".end\n"
    "\n"
,
    ".sub '@PREFIX@_task_join'\n"
    "    .param pmc state\n"
    "    '@PREFIX@_task_validate'(state)\n"
    "    $P0 = '@PREFIX@_task_current'()\n"
    "    $I0 = issame state, $P0\n"
    "    if $I0 goto self_join\n"
    "    $I0 = state['__main']\n"
    "    if $I0 goto main_join\n"
    "    $I0 = state['__claim']\n"
    "    if $I0 goto claimed\n"
    "    state['__claim'] = 1\n"
    "again:\n"
    "    $I0 = state['__done']\n"
    "    if $I0 goto done\n"
    "    pass\n"
    "    goto again\n"
    "done:\n"
    "    $P0 = '@PREFIX@_task_registry'()\n"
    "    $I0 = state['__index']\n"
    "    null $P1\n"
    "    $P0[$I0] = $P1\n"
    "    $P0 = state['__error']\n"
    "    unless_null $P0, failed\n"
    "    .return (0)\n"
    "failed:\n"
    "    '@PREFIX@_exception_forward'($P0)\n"
    "self_join:\n"
    "    die 'a task cannot Join itself'\n"
    "main_join:\n"
    "    die 'the main task cannot be joined'\n"
    "claimed:\n"
    "    die 'task was already joined or detached'\n"
    ".end\n"
    "\n"
,
    ".sub '@PREFIX@_task_detach'\n"
    "    .param pmc state\n"
    "    '@PREFIX@_task_validate'(state)\n"
    "    $I0 = state['__main']\n"
    "    if $I0 goto bad_main\n"
    "    $I0 = state['__claim']\n"
    "    if $I0 goto claimed\n"
    "    state['__claim'] = 2\n"
    "    $I0 = state['__done']\n"
    "    unless $I0 goto done\n"
    "    $P0 = state['__error']\n"
    "    unless_null $P0, done\n"
    "    $P0 = '@PREFIX@_task_registry'()\n"
    "    $I0 = state['__index']\n"
    "    null $P1\n"
    "    $P0[$I0] = $P1\n"
    "done:\n"
    "    .return (0)\n"
    "bad_main:\n"
    "    die 'the main task cannot be detached'\n"
    "claimed:\n"
    "    die 'task was already joined or detached'\n"
    ".end\n"
    "\n"
,
    ".sub '@PREFIX@_task_yield'\n"
    "    pass\n"
    "    .return (0)\n"
    ".end\n"
    "\n"
,
    ".sub '@PREFIX@_task_drain'\n"
    "    .param int preserve_original :optional\n"
    "    $P0 = '@PREFIX@_task_registry'()\n"
    "    $I0 = 0\n"
    "again:\n"
    "    $I1 = elements $P0\n"
    "    if $I0 >= $I1 goto done\n"
    "    $P1 = $P0[$I0]\n"
    "    if_null $P1, next\n"
    "    $I2 = $P1['__done']\n"
    "    if $I2 goto completed\n"
    "    pass\n"
    "    goto again\n"
    "completed:\n"
    "    $P2 = $P1['__error']\n"
    "    null $P3\n"
    "    $P0[$I0] = $P3\n"
    "    if preserve_original goto restart\n"
    "    unless_null $P2, failed\n"
    "restart:\n"
    "    $I0 = 0\n"
    "    goto again\n"
    "next:\n"
    "    inc $I0\n"
    "    goto again\n"
    "failed:\n"
    "    '@PREFIX@_exception_forward'($P2)\n"
    "done:\n"
    "    .return ()\n"
    ".end\n"
    "\n"
    "\n"
,
};

static void emit_template(Ctx*c,Emit*e,const char*source) {
    const char*p;
    while((p=strstr(source,"@PREFIX@"))!=NULL) {
        append(c,&e->code,strn(c,source,(size_t)(p-source)));
        append(c,&e->code,c->helper);source=p+8;
    }
    append(c,&e->code,source);
}

static void emit_class_array_helpers(Ctx*c,Emit*e) {
    emit_template(c,e,
        ".sub '@PREFIX@_class_array'\n"
        "    .param int count\n    .param int owned\n"
        "    if count < 1 goto bad\n    $P0 = '@PREFIX@_array'(count,1)\n"
        "    $P1 = '@PREFIX@_ptr'($P0,0)\n"
        "    $P1['__class_array'] = 1\n    $P1['__initialized'] = 0\n"
        "    $P1['__deleted'] = 0\n    $P1['__destroying'] = 0\n"
        "    $P2 = new ['ResizablePMCArray']\n    $P1['__elements'] = $P2\n"
        "    $P2 = get_global '@PREFIX@_class_array_dispose'\n    $P1['__dispose'] = $P2\n"
        "    $P0 = setprop '__cm_class_owner', $P1\n"
        "    $P2 = box owned\n    $P0 = setprop '__cm_owned', $P2\n"
        "    $P2 = box 0\n    $P0 = setprop '__cm_dead', $P2\n    .return ($P1)\n"
        "bad:\n    die 'class array length must be 1..1048576'\n.end\n\n");
    emit_template(c,e,
        ".sub '@PREFIX@_class_publish'\n"
        "    .param pmc owner\n    .param int index\n    .param pmc value\n"
        "    '@PREFIX@_alive'(value)\n    $I0 = owner['__initialized']\n"
        "    if index != $I0 goto bad\n    $P0 = owner['__data']\n    $I1 = elements $P0\n"
        "    if index >= $I1 goto bad\n    $P0[index] = value\n"
        "    value['__cm_array_owner'] = owner\n    value['__cm_array_index'] = index\n"
        "    $P0 = owner['__elements']\n    $P1 = new ['ResizablePMCArray']\n"
        "    $P1[0] = value\n    $P1[1] = 0\n    push $P0, $P1\n"
        "    inc $I0\n    owner['__initialized'] = $I0\n    .return ()\n"
        "bad:\n    die 'invalid class array construction progress'\n.end\n\n");
    emit_template(c,e,
        ".sub '@PREFIX@_class_array_dead'\n    .param pmc owner\n"
        "    owner['__deleted'] = 1\n    $P0 = owner['__data']\n"
        "    $P1 = box 1\n    $P0 = setprop '__cm_dead', $P1\n    .return ()\n.end\n\n"
        ".sub '@PREFIX@_class_array_dispose'\n    .param pmc owner\n"
        "    $I0 = owner['__deleted']\n    if $I0 goto done\n"
        "    $I0 = owner['__destroying']\n    if $I0 goto recursive\n"
        "    owner['__destroying'] = 1\n    $P0 = owner['__elements']\n"
        CM_PIR_ORDINARY_HANDLER("failed")
        "    '@PREFIX@_unwind'($P0,0)\n    pop_eh\n"
        "    '@PREFIX@_class_array_dead'(owner)\n    .return ()\n"
        "failed:\n    .get_results ($P1)\n    pop_eh\n"
        "    '@PREFIX@_class_array_dead'(owner)\n    '@PREFIX@_exception_forward'($P1)\n"
        "recursive:\n    die 'recursive destruction of the same class array'\n"
        "done:\n    .return ()\n.end\n\n");
    emit_template(c,e,
        ".sub '@PREFIX@_class_array_clone'\n    .param pmc source\n"
        "    .param int count\n    .param pmc cloner\n"
        "    $P0 = '@PREFIX@_class_array'(count,0)\n    $I0 = 0\n"
        CM_PIR_ORDINARY_HANDLER("failed")
        "again:\n    if $I0 >= count goto done\n"
        "    $P1 = '@PREFIX@_get'(source,$I0)\n    $P2 = cloner($P1)\n"
        "    '@PREFIX@_class_publish'($P0,$I0,$P2)\n    inc $I0\n    goto again\n"
        "done:\n    pop_eh\n    .return ($P0)\n"
        "failed:\n    .get_results ($P3)\n    pop_eh\n"
        "    '@PREFIX@_dispose_failed_init'($P0)\n    '@PREFIX@_exception_forward'($P3)\n.end\n\n"
        ".sub '@PREFIX@_class_array_assign'\n    .param pmc destination\n"
        "    .param pmc source\n    .param int count\n    .param pmc assigner\n    $I0 = 0\n"
        "again:\n    if $I0 >= count goto done\n"
        "    $P0 = '@PREFIX@_get'(destination,$I0)\n    $P1 = '@PREFIX@_get'(source,$I0)\n"
        "    assigner($P0,$P1)\n    inc $I0\n    goto again\n"
        "done:\n    .return ()\n.end\n\n");
    emit_template(c,e,
        ".sub '@PREFIX@_class_offset'\n    .param pmc pointer\n    .param int delta\n"
        "    if_null pointer, bad\n    $S0 = typeof pointer\n    if $S0 != 'Hash' goto bad\n"
        "    $I0 = exists pointer['__data']\n    if $I0 goto array\n"
        "    $P0 = pointer['__cm_array_owner']\n    if_null $P0, scalar\n"
        "    $P1 = $P0['__data']\n    $I0 = pointer['__cm_array_index']\n"
        "    pointer = '@PREFIX@_ptr'($P1,$I0)\n"
        "array:\n    $P0 = '@PREFIX@_offset'(pointer,delta)\n    .return ($P0)\n"
        "scalar:\n    '@PREFIX@_alive'(pointer)\n    if delta goto bad\n    .return (pointer)\n"
        "bad:\n    die 'class reference outside managed allocation'\n.end\n\n"
        ".sub '@PREFIX@_class_get'\n    .param pmc pointer\n    .param int delta\n"
        "    $P0 = '@PREFIX@_class_offset'(pointer,delta)\n"
        "    $I0 = exists $P0['__data']\n    unless $I0 goto object\n"
        "    $P0 = '@PREFIX@_get'($P0,0)\n"
        "object:\n    if_null $P0, bad\n    $S0 = typeof $P0\n    if $S0 != 'Hash' goto bad\n"
        "    $I0 = exists $P0['__type']\n    unless $I0 goto bad\n"
        "    '@PREFIX@_alive'($P0)\n    .return ($P0)\n"
        "bad:\n    die 'invalid managed class reference'\n.end\n\n");
    emit_template(c,e,
        ".sub '@PREFIX@_canonical_pointer'\n    .param pmc pointer\n"
        "    if_null pointer, done\n    $S0 = typeof pointer\n    if $S0 != 'Hash' goto done\n"
        "    $P0 = pointer['__cm_array_owner']\n    if_null $P0, done\n"
        "    $P1 = $P0['__data']\n    $I0 = pointer['__cm_array_index']\n"
        "    pointer = '@PREFIX@_ptr'($P1,$I0)\n"
        "done:\n    .return (pointer)\n.end\n\n"
        ".sub '@PREFIX@_delete_class'\n    .param pmc pointer\n    .param int base_reference\n"
        "    if_null pointer, done\n    $S0 = typeof pointer\n    if $S0 != 'Hash' goto invalid\n"
        "    $I0 = exists pointer['__data']\n    if $I0 goto array\n"
        "    $P0 = pointer['__cm_array_owner']\n    if_null $P0, scalar\n"
        "    unless base_reference goto element\n    pointer = '@PREFIX@_canonical_pointer'(pointer)\n    goto array\n"
        "scalar:\n"
        "    '@PREFIX@_alive'(pointer)\n    $P0 = pointer['__dispose']\n"
        "    if_null $P0, invalid\n    $P0(pointer)\n    pointer['__deleted'] = 1\n    .return ()\n"
        "array:\n    '@PREFIX@_delete_array'(pointer)\n    .return ()\n"
        "element:\n    die 'Delete cannot destroy an individual class array element'\n"
        "invalid:\n    die 'Delete requires a managed class object or owned array base'\n"
        "done:\n    .return ()\n.end\n\n");
}

/* Array element access needs a checked index, not a fresh managed pointer.
 * Keep offset's lifetime and inclusive arithmetic checks before rejecting the
 * one-past element. Address-producing expressions still use the offset helper. */
static void emit_array_access_helper(Ctx*c,Emit*e,int write) {
    out(e,".sub '%s_%s'\n    .param pmc p\n    .param int delta\n",
        c->helper,write?"set":"get");
    if(write)out(e,"    .param pmc value\n");
    out(e,"    if_null p, bad_pointer\n"
        "    $P0 = p['__data']\n    if_null $P0, bad_pointer\n"
        "    $P2 = getprop $P0, '__cm_owner'\n    if_null $P2, check_dead\n"
        "    $I3 = $P2['__deleted']\n    if $I3 goto deleted\n"
        "check_dead:\n    $P2 = getprop $P0, '__cm_dead'\n    if_null $P2, live\n"
        "    $I3 = $P2\n    if $I3 goto deleted\n"
        "live:\n    $I0 = p['__offset']\n    $I1 = elements $P0\n"
        "    $I2 = neg $I0\n    if delta < $I2 goto bad_pointer\n"
        "    $I2 = $I1 - $I0\n    if delta > $I2 goto bad_pointer\n"
        "    $I0 = $I0 + delta\n    if $I0 >= $I1 goto bad_access\n");
    if(write)out(e,"    $P0[$I0] = value\n    .return ()\n");
    else out(e,"    $P2 = $P0[$I0]\n    .return ($P2)\n");
    out(e,"deleted:\n    die 'use after Delete'\n"
        "bad_pointer:\n    die 'pointer outside managed allocation'\n"
        "bad_access:\n    die 'array %s out of bounds'\n.end\n\n",write?"write":"read");
}

static void emit_helpers(Ctx*c) {
    Emit e;
    emit_setup(c, &e, NULL, NULL);
    /* Retain one original stack before the ordinary throw opcode replaces its
     * resume continuation. Parrot rethrow also changes handler selection, which
     * would change nested Catch/Throw and cross-task propagation semantics. */
    out(&e,".sub '%s_exception_forward'\n    .param pmc exception\n"
        "    $P0 = getattribute exception, 'bt_strings'\n    unless_null $P0, forward\n"
        "    $P0 = exception.'backtrace_strings'()\n    setattribute exception, 'bt_strings', $P0\n"
        "forward:\n    throw exception\n.end\n\n",c->helper);
    /* Only the display message is copied. Typed exception payloads and codes
     * retain their original values, including null/invalid text pointers. */
    out(&e,".sub '%s_exception_text'\n    .param pmc text\n"
        "    if_null text, unavailable\n"
        CM_PIR_ORDINARY_HANDLER("failed")
        "    $P0 = new ['ByteBuffer']\n    $I0 = 0\n"
        "again:\n    $P1 = '%s_get'(text,$I0)\n    $I1 = $P1\n    band $I1, $I1, 255\n"
        "    unless $I1 goto decode\n    if $I0 >= 1024 goto excessive\n"
        "    $P0[$I0] = $I1\n    inc $I0\n    goto again\n"
        "decode:\n    $S0 = $P0.'get_string'('utf8')\n    pop_eh\n    .return ($S0)\n"
        "excessive:\n    pop_eh\n    .return ('CMotive user exception (text exceeds 1024 bytes)')\n"
        "failed:\n    .get_results ($P1)\n    pop_eh\n"
        "unavailable:\n    .return ('CMotive user exception (text unavailable)')\n.end\n\n",
        c->helper,c->helper);
    emit_class_array_helpers(c,&e);
    {size_t part;for(part=0;part<sizeof(task_helpers_template)/sizeof(task_helpers_template[0]);part++)emit_template(c,&e,task_helpers_template[part]);}
    out(&e, ".sub '%s_ptr'\n    .param pmc data\n    .param int offset\n    $P0 = new ['Hash']\n    $P0['__data'] = data\n    $P0['__offset'] = offset\n    .return ($P0)\n.end\n\n", c->helper);
    out(&e, ".sub '%s_array'\n    .param int n\n    .param int pointers\n    if n < 0 goto bad\n    if n > 1048576 goto bad\n    $P0 = new ['ResizablePMCArray']\n    $I0 = 0\n    null $P1\nagain:\n    if $I0 >= n goto done\n    if pointers goto ptr\n    $P0[$I0] = 0\n    goto next\nptr:\n    $P0[$I0] = $P1\nnext:\n    inc $I0\n    goto again\ndone:\n    .return ($P0)\nbad:\n    die 'invalid array length'\n.end\n\n", c->helper);
    out(&e, ".sub '%s_offset'\n    .param pmc p\n    .param int delta\n    if_null p, bad\n    $P0 = p['__data']\n    if_null $P0, bad\n    $P2 = getprop $P0, '__cm_owner'\n    if_null $P2, check_dead\n    $I3 = $P2['__deleted']\n    if $I3 goto deleted\ncheck_dead:\n    $P2 = getprop $P0, '__cm_dead'\n    if_null $P2, live\n    $I3 = $P2\n    if $I3 goto deleted\nlive:\n    $I0 = p['__offset']\n    $I1 = elements $P0\n    $I2 = neg $I0\n    if delta < $I2 goto bad\n    $I2 = $I1 - $I0\n    if delta > $I2 goto bad\n    $I0 = $I0 + delta\n    $P1 = '%s_ptr'($P0, $I0)\n    .return ($P1)\ndeleted:\n    die 'use after Delete'\nbad:\n    die 'pointer outside managed allocation'\n.end\n\n", c->helper, c->helper);
    emit_array_access_helper(c,&e,0);
    emit_array_access_helper(c,&e,1);
    out(&e, ".sub '%s_ptreq'\n    .param pmc a\n    .param pmc b\n    $I0 = issame a, b\n    if $I0 goto yes\n    a = '%s_canonical_pointer'(a)\n    b = '%s_canonical_pointer'(b)\n    if_null a, no\n    if_null b, no\n    $S0 = typeof a\n    if $S0 != 'Hash' goto no\n    $S0 = typeof b\n    if $S0 != 'Hash' goto no\n    $I1 = exists a['__data']\n    unless $I1 goto no\n    $I1 = exists b['__data']\n    unless $I1 goto no\n    $P0 = a['__data']\n    $P1 = b['__data']\n    $I1 = issame $P0, $P1\n    unless $I1 goto no\n    $I1 = a['__offset']\n    $I2 = b['__offset']\n    if $I1 != $I2 goto no\nyes:\n    .return (1)\nno:\n    .return (0)\n.end\n\n", c->helper, c->helper, c->helper);
    out(&e, ".sub '%s_alive'\n    .param pmc p\n    if_null p, null_object\n    $I0 = p['__deleted']\n    if $I0 goto deleted\n    .return ()\nnull_object:\n    die 'null object reference'\ndeleted:\n    die 'use after Delete'\n.end\n\n", c->helper);
    /* Validate source-level lifetime properties before entering the native
     * gateway. The public Parrot C API cannot inspect the owner/dead
     * properties used by managed strings; the ordinary pointer helper can.
     * The native bridge independently checks the complete collection shape
     * and copies every selected value before formatting or output. */
    out(&e, ".sub '%s_format_arguments'\n    .param pmc arguments\n"
        "    '%s_alive'(arguments)\n    $P0 = arguments['_count']\n    $I0 = $P0[0]\n"
        "    if $I0 < 0 goto bad\n    if $I0 > %u goto bad\n"
        "    $P0 = arguments['_values']\n    $P1 = $P0[0]\n    $I1 = 0\n"
        "again:\n    if $I1 >= $I0 goto done\n    $P2 = '%s_class_get'($P1,$I1)\n"
        "    $P3 = $P2['kind']\n    $I2 = $P3[0]\n    if $I2 < 1 goto bad\n    if $I2 > 5 goto bad\n"
        "    if $I2 != 5 goto next\n    $P3 = $P2['string_value']\n    $P3 = $P3[0]\n"
        "    '%s_offset'($P3,0)\nnext:\n    inc $I1\n    goto again\n"
        "bad:\n    die 'invalid managed format argument collection'\ndone:\n    .return ()\n.end\n\n",
        c->helper,c->helper,(unsigned)CM_HOST_MAX_FORMAT_ARGS,c->helper,c->helper);
    /* The signed VM operation is exact when both unsigned operands fit in
     * INTVAL. In this branch q*b cannot exceed a, so the remainder product
     * cannot overflow either. Retain the full-width algorithm otherwise. */
    out(&e, ".sub '%s_udiv'\n    .param int a\n    .param int b\n    .param int remainder\n"
        "    unless b goto bad\n    if a < 0 goto full_width\n    if b < 0 goto full_width\n"
        "    div $I0, a, b\n    unless remainder goto small_quotient\n"
        "    mul $I1, $I0, b\n    sub $I1, a, $I1\n    .return ($I1)\n"
        "small_quotient:\n    .return ($I0)\n"
        "full_width:\n    $I0 = 0\n    $I1 = 0\n    $I2 = 63\nagain:\n    $I3 = islt $I1, 0\n    shl $I1, $I1, 1\n    lsr $I4, a, $I2\n    band $I4, $I4, 1\n    bor $I1, $I1, $I4\n    if $I3 goto subtract\n    bxor $I5, $I1, -9223372036854775808\n    bxor $I6, b, -9223372036854775808\n    if $I5 < $I6 goto next\nsubtract:\n    sub $I1, $I1, b\n    shl $I4, 1, $I2\n    bor $I0, $I0, $I4\nnext:\n    dec $I2\n    if $I2 >= 0 goto again\n    if remainder goto rem\n    .return ($I0)\nrem:\n    .return ($I1)\nbad:\n    die 'division by zero'\n.end\n\n", c->helper);
    out(&e, ".sub '%s_uprint'\n    .param int value\n    .param int newline\n    $S0 = \"\"\nagain:\n    $I0 = '%s_udiv'(value, 10, 1)\n    $I0 += 48\n    $S1 = chr $I0\n    concat $S0, $S1, $S0\n    value = '%s_udiv'(value, 10, 0)\n    if value goto again\n    print $S0\n    unless newline goto done\n    print \"\\n\"\ndone:\n    .return ()\n.end\n\n", c->helper, c->helper, c->helper);
    out(&e, ".sub '%s_print'\n    .param pmc p\n    .param int newline\n    .param int byte_mode\n    $I0 = 0\nagain:\n    $P0 = '%s_get'(p, $I0)\n    $I1 = $P0\n    unless byte_mode goto decoded\n    band $I1, $I1, 255\ndecoded:\n    unless $I1 goto done\n    $S0 = chr $I1\n    print $S0\n    inc $I0\n    goto again\ndone:\n    unless newline goto endprint\n    print \"\\n\"\nendprint:\n    .return ()\n.end\n\n", c->helper, c->helper);
    out(&e,".sub '%s_new_array'\n    .param int count\n    .param int pointers\n"
        "    if count < 1 goto bad\n    $P0 = '%s_array'(count,pointers)\n"
        "    $P1 = box 1\n    $P0 = setprop '__cm_owned', $P1\n"
        "    $P1 = box 0\n    $P0 = setprop '__cm_dead', $P1\n    .return ($P0)\n"
        "bad:\n    die 'New array length must be 1..1048576'\n.end\n\n",c->helper,c->helper);
    out(&e,".sub '%s_delete_array'\n    .param pmc pointer\n"
        "    if_null pointer, done\n    pointer = '%s_canonical_pointer'(pointer)\n    $P0 = '%s_offset'(pointer,0)\n"
        "    $I0 = pointer['__offset']\n    if $I0 goto bad\n"
        "    $P0 = pointer['__data']\n    $P1 = getprop $P0, '__cm_owned'\n"
        "    if_null $P1, bad\n    $I0 = $P1\n    unless $I0 goto bad\n"
        "    $P1 = getprop $P0, '__cm_class_owner'\n    if_null $P1, primitive\n"
        "    $P2 = $P1['__dispose']\n    $P2($P1)\n    goto done\nprimitive:\n"
        "    $P1 = box 1\n    $P0 = setprop '__cm_dead', $P1\n"
        "done:\n    .return ()\nbad:\n    die 'Delete requires the base of an allocation returned by New'\n.end\n\n",c->helper,c->helper,c->helper);
    out(&e,".sub '%s_fill_array'\n    .param pmc data\n    .param int count\n    .param pmc value\n"
        "    $I0 = 0\nagain:\n    if $I0 >= count goto done\n    data[$I0] = value\n    inc $I0\n    goto again\ndone:\n    .return ()\n.end\n\n",c->helper);
    out(&e,".sub '%s_copy_array'\n    .param pmc destination\n    .param pmc source\n    .param int count\n"
        "    $I0 = 0\nagain:\n    if $I0 >= count goto done\n    $P0 = '%s_get'(source,$I0)\n"
        "    '%s_set'(destination,$I0,$P0)\n    inc $I0\n    goto again\ndone:\n    .return ()\n.end\n\n",c->helper,c->helper,c->helper);
    out(&e,".sub '%s_unwind'\n    .param pmc stack\n    .param int minimum\n    .param int unwinding :optional\n    .param int mark :optional\n"
        "again:\n    $I0 = elements stack\n    if $I0 <= mark goto done\n    dec $I0\n"
        "    $P0 = stack[$I0]\n    $I1 = $P0[1]\n    if $I1 < minimum goto done\n"
        "    $P0 = pop stack\n    $P1 = $P0[0]\n    if_null $P1, again\n"
        "    $I1 = $P1['__deleted']\n    if $I1 goto again\n"
        "    $P2 = $P1['__dispose']\n"
        CM_PIR_ORDINARY_HANDLER("destructor_failed")
        "    $P2($P1)\n    pop_eh\n    $P1['__deleted'] = 1\n    goto again\n"
        "destructor_failed:\n    .get_results ($P3)\n    pop_eh\n    $P1['__deleted'] = 1\n    if unwinding goto terminal\n    '%s'(stack,minimum,1,mark)\n    '%s'($P3)\n"
        "terminal:\n    $P0 = getstderr\n    print $P0, \"destructor threw during exception unwinding\\n\"\n    exit 70\n"
        "done:\n    .return ()\n.end\n\n",c->helper,helper(&e,"unwind"),helper(&e,"exception_forward"));
    out(&e,".sub '%s_host'\n    .param string operation\n    .param pmc arguments\n    .param pmc argument_types\n"
        "    $P0 = compreg '__cmotive_host_v1'\n    if_null $P0, unavailable\n"
        "    $P1 = new ['Hash']\n    $P1['operation'] = operation\n    $P1['arguments'] = arguments\n"
        "    $P1['argument_types'] = argument_types\n    $P0($P1)\n    $I0 = $P1['ok']\n    unless $I0 goto failed\n"
        "    $P2 = $P1['result']\n    .return ($P2)\n"
        "failed:\n    $S0 = $P1['error']\n    die $S0\n"
        "unavailable:\n    die 'CMotive host services are unavailable'\n.end\n\n",c->helper);
    out(&e, ".sub '%s_itof32'\n"
        "    .param int value\n"
        "    .param int uns\n"
        "    $I0 = value\n"
        "    $I1 = 0\n"
        "    if uns goto magnitude\n"
        "    if value >= 0 goto magnitude\n"
        "    $I1 = 1\n"
        "    neg $I0, $I0\n"
        "magnitude:\n"
        "    $I2 = $I0\n"
        "    $I3 = 0\n"
        "length:\n"
        "    unless $I2 goto found\n"
        "    lsr $I2, $I2, 1\n"
        "    inc $I3\n"
        "    goto length\n"
        "found:\n"
        "    $I3 -= 24\n"
        "    if $I3 <= 0 goto exact\n"
        "    lsr $I4, $I0, $I3\n"
        "    shl $I5, 1, $I3\n"
        "    $I6 = $I5 - 1\n"
        "    band $I6, $I0, $I6\n"
        "    lsr $I5, $I5, 1\n"
        "    if $I6 > $I5 goto up\n"
        "    if $I6 < $I5 goto rounded\n"
        "    band $I7, $I4, 1\n"
        "    unless $I7 goto rounded\n"
        "up:\n"
        "    inc $I4\n"
        "rounded:\n"
        "    $N0 = $I4\n"
        "scale:\n"
        "    unless $I3 goto sign\n"
        "    $N0 *= 2.0\n"
        "    dec $I3\n"
        "    goto scale\n"
        "exact:\n"
        "    $N0 = $I0\n"
        "sign:\n"
        "    unless $I1 goto result\n"
        "    neg $N0, $N0\n"
        "result:\n"
        "    .return ($N0)\n.end\n\n",c->helper);
    out(&e, ".sub '%s_f32'\n"
        "    .param num x\n"
        "    if x == 0.0 goto unchanged\n"
        "    if x != x goto unchanged\n"
        "    $N9 = x * 0.0\n"
        "    if $N9 != $N9 goto unchanged\n"
        "    abs $N0, x\n"
        "    $I0 = 0\n"
        "normal_up:\n"
        "    if $N0 < 2.0 goto normal_down\n"
        "    $N0 /= 2.0\n"
        "    inc $I0\n"
        "    if $I0 > 127 goto infinite\n"
        "    goto normal_up\n"
        "normal_down:\n"
        "    if $N0 >= 1.0 goto scaled\n"
        "    if $I0 <= -126 goto scaled\n"
        "    $N0 *= 2.0\n"
        "    dec $I0\n"
        "    goto normal_down\n"
        "scaled:\n"
        "    $N0 *= 8388608.0\n"
        "    floor $N1, $N0\n"
        "    $N2 = $N0 - $N1\n"
        "    if $N2 > 0.5 goto round_up\n"
        "    if $N2 < 0.5 goto rounded\n"
        "    $I1 = $N1\n"
        "    band $I1, $I1, 1\n"
        "    unless $I1 goto rounded\n"
        "round_up:\n"
        "    $N1 += 1.0\n"
        "rounded:\n"
        "    if $I0 < 127 goto rescale\n"
        "    if $N1 >= 16777216.0 goto infinite\n"
        "rescale:\n"
        "    $I0 -= 23\n"
        "scale_up:\n"
        "    if $I0 <= 0 goto scale_down\n"
        "    $N1 *= 2.0\n"
        "    dec $I0\n"
        "    goto scale_up\n"
        "scale_down:\n"
        "    if $I0 >= 0 goto sign\n"
        "    $N1 /= 2.0\n"
        "    inc $I0\n"
        "    goto scale_down\n"
        "infinite:\n"
        "    $N1 = 1e300\n"
        "    $N1 *= $N1\n"
        "sign:\n"
        "    if x >= 0.0 goto result\n"
        "    neg $N1, $N1\n"
        "result:\n"
        "    .return ($N1)\n"
        "unchanged:\n"
        "    .return (x)\n.end\n\n",c->helper);
    append(c, &c->out, e.code.s);
}

static char *typestr(Ctx*c, Type t) {
    Buf b= {
        0
    };
    int i;
    if(t.quals&1u)append(c,&b,"Const ");
    append(c, &b, t.base);
    for (i=0; i<t.ptr; i++) {
        append(c, &b, "*");
        if(t.quals&(1u<<(i+1)))append(c,&b," Const");
    }
    if (t.count)append(c, &b, fmt(c, "[%ld]", t.count));
    return b.s;
}

static void iface_params(Ctx*c,Func*f) {
    int i,j;
    for(i=0;i<f->np;i++) {
        Param*p=&f->params[i];
        append(c,&c->iface,fmt(c,"%s : %s",p->name,typestr(c,p->t)));
        if(p->init>=0) {
            append(c,&c->iface," = ");
            for(j=p->init;j<p->end;j++)append(c,&c->iface,fmt(c,"%s ",at(c,j)->s));
        }
        append(c,&c->iface,"\n");
    }
}

static void iface_func(Ctx*c, Func*f) {
    if(f->hit_sender)append(c,&c->iface,fmt(c,"Hit %s:%" PRIu64 "\n",f->hit_sender,f->hit_id));
    if(f->virtual_method)append(c,&c->iface,"Overridable ");
    append(c, &c->iface, fmt(c, "%s\n%s%s\n", typestr(c, f->ret),f->operation?"Operation ":"",f->operation?f->operation:f->name));
    iface_params(c,f);
    append(c, &c->iface, f->pure?"()=0;\n":"();\n");
}

static const char *access_name(int access) {
    return access==2?"Public":access==1?"Protected":"Private";
}

static void emit_interface(Ctx*c) {
    int i, j;
    for(i=0;i<c->ntemplates;i++) {
        TemplateDecl*t=&c->templates[i];
        if(t->external)continue;
        append(c,&c->iface,fmt(c,"Package %s;\nTemplate ",t->pkg));
        for(j=0;j<t->np;j++)append(c,&c->iface,fmt(c,"%s : Type ",t->parameters[j]));
        append(c,&c->iface,"\n");
        for(j=0;j<t->count;j++)append(c,&c->iface,fmt(c,"%s ",t->body[j].s));
        append(c,&c->iface,"\n");
    }
    for(i=0;i<c->nenums;i++) {
        EnumDecl*d=&c->enums[i];
        if(d->external)continue;
        append(c,&c->iface,fmt(c,"Package %s;\nEnum %s {\n",d->pkg,d->name));
        for(j=0;j<d->count;j++) {
            EnumValue*v=&c->enum_values[d->first+j];
            append(c,&c->iface,fmt(c,"%s = %" PRId64 "%s\n",v->name,v->value,j+1<d->count?",":""));
        }
        append(c,&c->iface,"};\n");
    }
    for(i=0;i<c->ncallbacks;i++) {
        Func*f=&c->callbacks[i];
        if(f->external)continue;
        append(c,&c->iface,fmt(c,"Package %s;\nFptr ",f->pkg));iface_func(c,f);
    }
    for (i=0; i<c->nc; i++) {
        Cls*k=&c->cls[i];
        if (k->external)continue;
        if(k->dynamic) {
            append(c,&c->iface,fmt(c,"Package %s;\nDynamic Struct %s {\n",k->pkg,k->name));
            for(j=0;j<k->nf;j++)append(c,&c->iface,fmt(c,"%s %s;\n",typestr(c,k->fields[j].t),k->fields[j].name));
            append(c,&c->iface,"};\n");continue;
        }
        append(c, &c->iface, fmt(c, "Package %s;\nClass %s%s%s%s {\n", *k->pkg?k->pkg:"CMotiveDefault", k->name, k->noncopyable?" NonCopyable":"", *k->base?" Inherits ":"", k->base));
        for (j=0; j<k->nf; j++) {
            Field*f=&k->fields[j];
            append(c, &c->iface, fmt(c, "%s { %s : %s; %s}\n", access_name(f->access), f->name, typestr(c, f->t),f->blocked?"Block ":""));
        }
        for (j=0; j<c->nf; j++) {
            Func*f=&c->func[j];
            if (!eq(f->owner, k->name)||!eq(f->pkg, k->pkg))continue;
            append(c, &c->iface, fmt(c, "%s {\n", access_name(f->access)));
            if (f->ctor||f->dtor) {
                append(c, &c->iface, fmt(c, "%s%s\n", f->dtor?"~":"", f->name));
                iface_params(c,f);
                append(c, &c->iface, "();\n");
            }
            else iface_func(c, f);
            append(c, &c->iface, "}\n");
        }
        append(c, &c->iface, "};\n");
    }
    for (i=0; i<c->nf; i++) {
        Func*f=&c->func[i];
        if (f->external||*f->owner||eq(f->sym, "cmotive_entry"))continue;
        append(c, &c->iface, fmt(c, "Package %s;\n", *f->pkg?f->pkg:"CMotiveDefault"));
        iface_func(c, f);
    }
    for (i=0; i<c->ng; i++) {
        Global*g=&c->globals[i];
        if (g->external)continue;
        append(c, &c->iface, fmt(c, "Package %s;\n%s : %s;\n", *g->pkg?g->pkg:"CMotiveDefault", g->name, g->t.storage==2?fmt(c,"Tstore %s",typestr(c,g->t)):typestr(c,g->t)));
    }
    for (i=0; i<c->ne; i++)append(c, &c->iface, fmt(c, "// CMEXPORT %s\n", c->exports[i]));
    for (i=0; i<c->ni; i++)append(c, &c->iface, fmt(c, "// CMIMPORT %s\n", c->imports[i]));
}

static void release_arena(Ctx*c) {
    Arena*a=c->arena;
    while (a) {
        Arena*n=a->next;
        free(a->p);
        free(a);
        a=n;
    }
    c->arena=NULL;
}

static char *dupheap(const char*s) {
    size_t n=strlen(s)+1;
    char*p=malloc(n);
    if (p)memcpy(p, s, n);
    return p;
}

void cm_compile_free(CmCompileResult*r) {
    size_t i;
    if (!r)return;
    free(r->pir);
    free(r->interface_text);
    if (r->exports)for (i=0; i<r->export_count; i++)free(r->exports[i]);
    if (r->imports)for (i=0; i<r->import_count; i++)free(r->imports[i]);
    free(r->exports);
    free(r->imports);
    memset(r, 0, sizeof(*r));
}

static int compile_worker(Ctx*c, const char*source, const char*interfaces, int library, CmCompileResult*result) {
    int i, boundary=0, main_count=0, ok=1;
    uint64_t hash=UINT64_C(1469598103934665603);
    const unsigned char*p;
    c->cls=alloc(c, CM_LIMIT_DECL*sizeof(Cls));
    c->func=alloc(c, CM_LIMIT_DECL*sizeof(Func));
    c->callbacks=alloc(c,CM_LIMIT_DECL*sizeof(Func));
    c->globals=alloc(c, CM_LIMIT_DECL*sizeof(Global));
    c->enums=alloc(c,CM_LIMIT_DECL*sizeof(EnumDecl));
    c->enum_values=alloc(c,CM_LIMIT_DECL*sizeof(EnumValue));
    c->exports=alloc(c, CM_LIMIT_DECL*4*sizeof(char*));
    c->imports=alloc(c, CM_LIMIT_DECL*4*sizeof(char*));
    if (interfaces&&*interfaces) {
        lex(c, interfaces);
        boundary=c->nt-1;
    }
    lex(c, fmt(c, "%s\n%s", interfaces?interfaces:"", source));
    c->pkg="CMotiveDefault";
    prepare_templates(c,&boundary);
    if (boundary) {
        int kind=c->t[boundary].kind;
        c->t[boundary].kind=0;
        c->importing=1;
        declarations(c, NULL, 0);
        c->t[boundary].kind=kind;
        c->pos=boundary;
    }
    c->importing=0;
    c->pkg="CMotiveDefault";
    declarations(c, NULL, 0);
    prepare_body_declarations(c);
    canonicalize_declared_types(c);
    create_public_data(c);
    validate_classes(c);
    for(i=0;i<c->nf;i++)if(!eq(c->func[i].sym,"cmotive_entry"))c->func[i].sym=function_signature(c,&c->func[i],1);
    for(i=0;i<c->nf;i++)resolve_virtual(c,&c->func[i],0);
    validate_symbols(c);
    if (at(c, c->pos)->kind)fail(c, at(c, c->pos), "unexpected closing brace");
    for (i=0; i<c->nf; i++)if (!c->func[i].external&&eq(c->func[i].sym, "cmotive_entry")) {
        Func*f=&c->func[i];
        main_count++;
        int parameters_ok=f->np==0;
        if(f->np==2) {
            Type count=f->params[0].t,vector=f->params[1].t;
            parameters_ok=(count.bits==32||count.bits==64)&&!count.ptr&&!count.count&&
                !count.num&&!count.enum_id&&!count.function_id&&
                eq(vector.base,"Char")&&vector.ptr==2&&!vector.count&&f->required==2;
        }
        if (!parameters_ok||!f->ret.bits||f->ret.ptr||f->ret.num||f->ret.count||f->ret.enum_id)
            fail(c, NULL, "main must return an integer and take no parameters or a 32/64-bit integer argc and Char** argv");
    }
    if (library&&main_count)fail(c, NULL, "library contains main");
    if (!library&&main_count!=1)fail(c, NULL, "executable requires exactly one main");
    for (p=(const unsigned char*)source; *p; p++) {
        hash^=*p;
        hash*=UINT64_C(1099511628211);
    }
    c->helper=fmt(c, "__cm_%016" PRIx64, hash);
    emit_helpers(c);
    for (i=0; i<c->nc; i++)if (!c->cls[i].external)emit_class(c, &c->cls[i]);
    emit_globals(c);
    for (i=0; i<c->nf; i++)if (!c->func[i].external)emit_function(c, &c->func[i]);
    if(!c->ne&&library&&c->ntemplates) {
        char*anchor=fmt(c,"%s_template_module",c->helper);
        append(c,&c->out,fmt(c,".sub '%s'\n    .return ()\n.end\n",anchor));symbol(c,0,anchor);
    }
    if (!c->ne)fail(c, NULL, "empty module");
    emit_interface(c);
    result->pir=dupheap(c->out.s?c->out.s:"");
    result->interface_text=dupheap(c->iface.s?c->iface.s:"");
    result->export_count=(size_t)c->ne;
    result->import_count=(size_t)c->ni;
    result->exports=calloc((size_t)c->ne+1, sizeof(char*));
    result->imports=calloc((size_t)c->ni+1, sizeof(char*));
    result->has_main=main_count!=0;
    if (!result->pir||!result->interface_text||!result->exports||!result->imports)ok=0;
    for (i=0; ok&&i<c->ne; i++)if (!(result->exports[i]=dupheap(c->exports[i])))ok=0;
    for (i=0; ok&&i<c->ni; i++)if (!(result->imports[i]=dupheap(c->imports[i])))ok=0;
    if (!ok) {
        cm_compile_free(result);
        if (c->error&&c->error_n)snprintf(c->error, c->error_n, "out of memory returning compilation result");
        return 1;
    }
    return 0;
}

int cm_compile(const char*source, const char*filename, const char*interfaces, int library, CmCompileResult*result, char*error, size_t error_size) {
    Ctx *const c=calloc(1, sizeof(Ctx));
    int status;
    if (!result||!source) {
        free(c);
        return 1;
    }
    memset(result, 0, sizeof(*result));
    if (error&&error_size)error[0]=0;
    if (!c) {
        if (error&&error_size)snprintf(error, error_size, "out of memory");
        return 1;
    }
    c->file=filename;
    c->error=error;
    c->error_n=error?error_size:0;
    if (setjmp(c->jump)) {
        release_arena(c);
        free(c);
        cm_compile_free(result);
        return 1;
    }
    status=compile_worker(c, source, interfaces, library, result);
    release_arena(c);
    free(c);
    return status;
}

