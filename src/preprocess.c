/* CMotive interpreter preprocessor. Boost Software License 1.0.
 * Independently implemented from the CMotive language's documented directives.
 * The original MIT-licensed frontend was inspected for accepted spellings;
 * its substring-based evaluator and token replacement are not used here. */
#include "preprocess.h"
#include <ctype.h>
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define PP_MAX_MACROS 4096
#define PP_MAX_NAME 128
#define PP_MAX_PARAMS 32
#define PP_MAX_EXPANSION_DEPTH 64
#define PP_MAX_LINE (1024u*1024u)
#define PP_MAX_MACRO_BYTES (8u*1024u*1024u)
#define PP_MAX_WORK (64u*1024u*1024u)
typedef struct Macro { char *name,*value; char *params[PP_MAX_PARAMS]; int count,busy; } Macro;
typedef struct Buf { char *s; size_t n,cap; } Buf;
struct CmPp {
    Macro *macros; size_t count,bytes,work;
    const char *path; unsigned line;
    char *error; size_t error_capacity;
};
static int error(CmPp *p,const char *fmt,...) {
    va_list ap; size_t at=0;
    if(p->error&&p->error_capacity) {
        int n=snprintf(p->error,p->error_capacity,"%s:%u: ",p->path?p->path:"<preprocessor>",p->line);
        if(n>0) at=(size_t)n<p->error_capacity?(size_t)n:p->error_capacity-1;
        va_start(ap,fmt);vsnprintf(p->error+at,p->error_capacity-at,fmt,ap);va_end(ap);
    }
    return -1;
}
static int idfirst(int c) { return (c>='a'&&c<='z')||(c>='A'&&c<='Z')||c=='_'; }
static int idnext(int c) { return idfirst(c)||(c>='0'&&c<='9'); }
static const char *space(const char *s) { while(*s==' '||*s=='\t'||*s=='\v'||*s=='\f')s++;return s; }
static char *copy(CmPp *p,const char *s,size_t n) {
    char *b;
    if(n>PP_MAX_LINE){error(p,"preprocessor line exceeds 1 MiB");return NULL;}
    b=(char *)malloc(n+1);if(!b){error(p,"out of memory preprocessing");return NULL;}
    memcpy(b,s,n);b[n]=0;return b;
}
static int put(CmPp *p,Buf *b,const char *s,size_t n) {
    size_t cap;char *v;
    if(n>PP_MAX_LINE-b->n)return error(p,"macro expansion exceeds 1 MiB per line");
    if(b->n+n+1>b->cap){cap=b->cap?b->cap:256;while(cap<b->n+n+1)cap*=2;v=realloc(b->s,cap);if(!v)return error(p,"out of memory preprocessing");b->s=v;b->cap=cap;}
    memcpy(b->s+b->n,s,n);b->n+=n;b->s[b->n]=0;return 0;
}
static int ch(CmPp *p,Buf *b,char c){return put(p,b,&c,1);}
static char *take(CmPp *p,Buf *b){if(!b->s)b->s=copy(p,"",0);return b->s;}
static int quoted_byte(CmPp *p,Buf *b,unsigned char c){
    char escaped[5];
    if(c=='"')return put(p,b,"\\\"",2);
    if(c=='\\')return put(p,b,"\\\\",2);
    if(c=='\n')return put(p,b,"\\n",2);
    if(c=='\r')return put(p,b,"\\r",2);
    if(c=='\t')return put(p,b,"\\t",2);
    if(c<32||c==127){snprintf(escaped,sizeof(escaped),"\\x%02x",c);return put(p,b,escaped,4);}
    return ch(p,b,(char)c);
}
int cm_pp_logical(CmPp *p,const CmPpFile *f,const char *path,unsigned line,
                  const char *input,size_t size,size_t *consumed,
                  unsigned *physical_lines,char **text){
    Buf out={0};size_t i=0;unsigned lines=0;int block=f->block_comment,comment=0,quote=0,escape=0;
    *text=NULL;*consumed=0;*physical_lines=0;p->path=path;p->line=line;
    while(i<size){
        unsigned char c=(unsigned char)input[i];
        if(c=='\\'&&i+1<size&&input[i+1]=='\n'){
            i+=2;lines++;
            if(i==size){error(p,"line continuation reaches source boundary");goto bad;}
            continue;
        }
        if(c=='\n'){i++;lines++;break;}
        if(comment){if(ch(p,&out,(char)c))goto bad;i++;continue;}
        if(block){
            if(c=='*'&&i+1<size&&input[i+1]=='/'){
                if(put(p,&out,"*/",2))goto bad;
                i+=2;block=0;
            }else{if(ch(p,&out,(char)c))goto bad;i++;}
            continue;
        }
        if(quote){
            if(ch(p,&out,(char)c))goto bad;
            i++;
            if(escape)escape=0;
            else if(c=='\\')escape=1;
            else if(c==quote)quote=0;
            continue;
        }
        if(c=='"'||c=='\''){quote=c;if(ch(p,&out,(char)c))goto bad;i++;continue;}
        if(c=='/'&&i+1<size&&(input[i+1]=='/'||input[i+1]=='*')){
            comment=input[i+1]=='/';block=!comment;
            if(put(p,&out,input+i,2))goto bad;
            i+=2;continue;
        }
        if(idfirst(c)){
            Buf word={0};size_t j=i;
            /* Splices may split an identifier, including the Contains token. */
            while(j<size){
                if(idnext((unsigned char)input[j])){if(ch(p,&word,input[j++])){free(word.s);goto bad;}}
                else if(input[j]=='\\'&&j+1<size&&input[j+1]=='\n'){
                    j+=2;lines++;
                    if(j==size){free(word.s);error(p,"line continuation reaches source boundary");goto bad;}
                }else break;
            }
            if(word.n==8&&!memcmp(word.s,"Contains",8)){
                size_t open=j;unsigned skipped_lines=0;
                while(open<size&&isspace((unsigned char)input[open])){if(input[open]=='\n')skipped_lines++;open++;}
                if(open<size&&input[open]=='{'){
                    unsigned depth=1;free(word.s);word.s=NULL;i=open+1;lines+=skipped_lines;
                    if(ch(p,&out,'"'))goto bad;
                    while(i<size&&depth){
                        c=(unsigned char)input[i++];
                        if(c=='/'&&i<size&&(input[i]=='{'||input[i]=='}'||input[i]=='/'))c=(unsigned char)input[i++];
                        else if(c=='{'){if(++depth>256){error(p,"Contains literal nesting limit");goto bad;}}
                        else if(c=='}'){if(!--depth)break;}
                        if(c=='\n')lines++;
                        if(quoted_byte(p,&out,c))goto bad;
                    }
                    if(depth){error(p,"unterminated Contains literal");goto bad;}
                    if(ch(p,&out,'"'))goto bad;
                    continue;
                }
            }
            if(put(p,&out,word.s,word.n)){free(word.s);goto bad;}
            free(word.s);i=j;continue;
        }
        if(ch(p,&out,(char)c))goto bad;
        i++;
    }
    *text=take(p,&out);if(!*text)return -1;
    *consumed=i;*physical_lines=lines?lines:1;return 0;
bad:free(out.s);return -1;
}
static Macro *lookup(CmPp *p,const char *name,size_t n) {
    size_t i;for(i=0;i<p->count;i++)if(strlen(p->macros[i].name)==n&&!memcmp(p->macros[i].name,name,n))return &p->macros[i];return NULL;
}
static void macro_free(Macro *m){int i;free(m->name);free(m->value);for(i=0;i<m->count;i++)free(m->params[i]);memset(m,0,sizeof(*m));}
static int define(CmPp *p,const char *input,int replace) {
    const char *s=space(input),*begin=s,*end;Macro m={0},*old;size_t n,bytes;int i;
    m.count=-1;
    if(!idfirst((unsigned char)*s))return error(p,"macro requires an identifier");
    while(idnext((unsigned char)*s))s++;
    n=(size_t)(s-begin);
    if(n>PP_MAX_NAME|| (n==7&&!memcmp(begin,"defined",7)))return error(p,"invalid or reserved macro name");
    m.name=copy(p,begin,n);if(!m.name)return -1;
    if(*s=='('){
        m.count=0;s=space(s+1);
        if(*s!=')')for(;;){
            begin=s;if(!idfirst((unsigned char)*s)){error(p,"invalid function macro parameter");goto bad;}
            while(idnext((unsigned char)*s))s++;
    n=(size_t)(s-begin);
            if(n>PP_MAX_NAME||m.count==PP_MAX_PARAMS){error(p,"macro parameter limit");goto bad;}
            for(i=0;i<m.count;i++)if(strlen(m.params[i])==n&&!memcmp(m.params[i],begin,n)){error(p,"duplicate macro parameter");goto bad;}
            m.params[m.count]=copy(p,begin,n);if(!m.params[m.count])goto bad;m.count++;
            s=space(s);if(*s!=',')break;s=space(s+1);
        }
        if(*s!=')'){error(p,"unclosed function macro parameters");goto bad;}s++;
    }
    else if(*s&&!isspace((unsigned char)*s)&&!(replace&&*s==';')){error(p,"invalid token after macro name");goto bad;}
    s=space(s);end=s+strlen(s);while(end>s&&isspace((unsigned char)end[-1]))end--;
    if(replace){if(end==s||end[-1]!=';'){error(p,"Replace requires a final semicolon");goto bad;}end--;while(end>s&&isspace((unsigned char)end[-1]))end--;}
    /* Stringification and token pasting need a separate token-level contract. */
    {int quote=0;const char *q;for(q=s;q<end;q++){if(quote){if(*q=='\\'&&q+1<end)q++;else if(*q==quote)quote=0;}else if(*q=='"'||*q=='\'')quote=*q;else if(*q=='#'){error(p,"macro stringification/token-pasting is unsupported");goto bad;}}}
    m.value=end==s?copy(p,"1",1):copy(p,s,(size_t)(end-s));if(!m.value)goto bad;
    old=lookup(p,m.name,strlen(m.name));bytes=strlen(m.name)+strlen(m.value);
    for(i=0;i<m.count;i++)bytes+=strlen(m.params[i]);
    if(bytes>PP_MAX_MACRO_BYTES-p->bytes){error(p,"macro storage limit exceeded");goto bad;}
    p->bytes+=bytes;
    if(old){if(old->busy){error(p,"cannot replace an expanding macro");goto bad;}macro_free(old);*old=m;return 0;}
    if(p->count==PP_MAX_MACROS){error(p,"macro count limit exceeded");goto bad;}
    p->macros[p->count++]=m;return 0;
bad:macro_free(&m);return -1;
}
static int undefine(CmPp *p,const char *input) {
    const char *s=space(input),*a=s;size_t i,n;
    if(!idfirst((unsigned char)*s))return error(p,"#undef requires an identifier");
    while(idnext((unsigned char)*s))s++;
    n=(size_t)(s-a);if(*space(s))return error(p,"unexpected text after #undef");
    for(i=0;i<p->count;i++)if(strlen(p->macros[i].name)==n&&!memcmp(p->macros[i].name,a,n)){
        macro_free(&p->macros[i]);memmove(p->macros+i,p->macros+i+1,(p->count-i-1)*sizeof(Macro));p->count--;return 0;
    }return 0;
}
static const char *quoted_end(const char *s) {
    char q=*s++;while(*s){if(*s=='\\'&&s[1])s+=2;else if(*s++==q)return s;}return NULL;
}
static char *expand(CmPp *,const char *,unsigned,int);
static char *substitute(CmPp *p,Macro *m,char **args) {
    const char *s=m->value;Buf b={0};
    while(*s){
        const char *e;int found=-1,i;
        if(*s=='"'||*s=='\''){e=quoted_end(s);if(!e){error(p,"unterminated quoted macro value");goto bad;}if(put(p,&b,s,(size_t)(e-s)))goto bad;
            s=e;continue;}
        if(idfirst((unsigned char)*s)){e=s+1;while(idnext((unsigned char)*e))e++;for(i=0;i<m->count;i++)if(strlen(m->params[i])==(size_t)(e-s)&&!memcmp(m->params[i],s,(size_t)(e-s))){found=i;break;}
            if(found>=0){if(put(p,&b,args[found],strlen(args[found])))goto bad;}else if(put(p,&b,s,(size_t)(e-s)))goto bad;s=e;
        }else{if(ch(p,&b,*s++))goto bad;}
    }return take(p,&b);
bad:free(b.s);return NULL;
}
static int arguments(CmPp *p,const char **position,char **args,int expected) {
    const char *s=*position,*a;int count=0,depth=0;size_t len;
    s=space(s);if(*s!='(')return -2;s++;a=s;
    if(expected==0&&*space(s)==')'){*position=space(s)+1;return 0;}
    for(;;){
        if(!*s)return error(p,"unclosed macro invocation");
        if(*s=='"'||*s=='\''){const char *e=quoted_end(s);if(!e)return error(p,"unterminated macro argument string");s=e;continue;}
        if(*s=='('){if(++depth>PP_MAX_EXPANSION_DEPTH)return error(p,"macro argument nesting limit");s++;continue;}
        if(*s==')'&&depth){depth--;s++;continue;}
        if((*s==','&&!depth)||(*s==')'&&!depth)){
            if(count>=PP_MAX_PARAMS||count>=expected)return error(p,"wrong macro argument count");
            len=(size_t)(s-a);args[count]=copy(p,a,len);if(!args[count])return -1;count++;
            if(*s==')'){*position=s+1;return count==expected?0:error(p,"wrong macro argument count");}
            a=++s;continue;
        }s++;
    }
}
static char *expand(CmPp *p,const char *input,unsigned depth,int condition) {
    const char *s=input;Buf b={0};size_t n=strlen(input);
    if(depth>PP_MAX_EXPANSION_DEPTH){error(p,"recursive macro expansion depth limit");return NULL;}
    if(n>PP_MAX_WORK-p->work){error(p,"preprocessor expansion work limit");return NULL;}p->work+=n;
    while(*s){
        const char *e;Macro *m;
        if(*s=='"'||*s=='\''){e=quoted_end(s);if(!e){error(p,"unterminated quoted source text");goto bad;}if(put(p,&b,s,(size_t)(e-s)))goto bad;
            s=e;continue;}
        if(isdigit((unsigned char)*s)){
            e=s+1;while(idnext((unsigned char)*e)||*e=='.'||((*e=='+'||*e=='-')&&(e[-1]=='e'||e[-1]=='E')))e++;
            if(put(p,&b,s,(size_t)(e-s)))goto bad;
            s=e;continue;
        }
        if(!idfirst((unsigned char)*s)){if(ch(p,&b,*s++))goto bad;continue;}
        e=s+1;while(idnext((unsigned char)*e))e++;
        if(condition&&(size_t)(e-s)==7&&!memcmp(s,"defined",7)){
            const char *a;int paren,value;e=space(e);paren=*e=='(';if(paren)e=space(e+1);a=e;
            if(!idfirst((unsigned char)*e)){error(p,"defined requires a macro identifier");goto bad;}
            while(idnext((unsigned char)*e))e++;
            value=lookup(p,a,(size_t)(e-a))!=NULL;e=space(e);
            if(paren){if(*e!=')'){error(p,"unclosed defined expression");goto bad;}e++;}
            if(ch(p,&b,value?'1':'0'))goto bad;
            s=e;continue;
        }
        m=lookup(p,s,(size_t)(e-s));
        if(m){
            char *args[PP_MAX_PARAMS]={0},*value=NULL,*replacement=NULL;int i,status=0;
            if(m->count>=0){const char *after=e;status=arguments(p,&after,args,m->count);if(status==-2){m=NULL;status=0;}else if(!status)e=after;}
            if(m&&m->busy){error(p,"recursive macro '%s'",m->name);status=-1;}
            if(m&&!status&&m->count>=0)for(i=0;i<m->count;i++){
                char *arg=expand(p,args[i],depth+1,condition);if(!arg){status=-1;break;}free(args[i]);args[i]=arg;
            }
            if(m&&!status){
                value=m->count>=0?substitute(p,m,args):copy(p,m->value,strlen(m->value));
                if(value){m->busy=1;replacement=expand(p,value,depth+1,condition);m->busy=0;}
                if(!value||!replacement)status=-1;
                if(!status&&put(p,&b,replacement,strlen(replacement)))status=-1;
            }
            for(i=0;i<PP_MAX_PARAMS;i++)free(args[i]);
            free(value);free(replacement);
            if(status)goto bad;
        }
        if(!m&&put(p,&b,s,(size_t)(e-s)))goto bad;
        s=e;
    }return take(p,&b);
bad:free(b.s);return NULL;
}

/* Integer conditional expression parser. Evaluated arithmetic is checked;
 * short-circuited branches are parsed without performing invalid arithmetic. */
typedef struct Expr { CmPp *pp;const char *s;unsigned depth;int bad; } Expr;
static int64_t expression(Expr *,int);
static void expr_error(Expr *e,const char *message){if(!e->bad)error(e->pp,"%s",message);e->bad=1;}
static int64_t primary(Expr *e,int eval){
    const char *s;int64_t result=0;e->s=space(e->s);s=e->s;
    if(++e->depth>128){expr_error(e,"conditional expression nesting limit");goto done;}
    if(*s=='('){e->s=s+1;result=expression(e,eval);e->s=space(e->s);if(*e->s!=')')expr_error(e,"unclosed conditional expression");else e->s++;}
    else if(*s=='!'||*s=='~'||*s=='+'||*s=='-'){
        char op=*s;e->s=s+1;result=primary(e,eval);
        if(eval){if(op=='!')result=!result;else if(op=='~')result=~result;else if(op=='-'){if(result==INT64_MIN)expr_error(e,"conditional negation overflow");else result=-result;}}
    }else if(isdigit((unsigned char)*s)){
        char *end;uint64_t value;errno=0;value=strtoull(s,&end,0);
        if(end==s||errno==ERANGE||value>INT64_MAX){expr_error(e,"conditional integer out of signed 64-bit range");e->s=end==s?s+1:end;}
        else{e->s=end;while(*e->s=='u'||*e->s=='U'||*e->s=='l'||*e->s=='L')e->s++;result=(int64_t)value;}
    }else if(idfirst((unsigned char)*s)){
        e->s=s+1;while(idnext((unsigned char)*e->s))e->s++;
        result=(size_t)(e->s-s)==4&&!memcmp(s,"True",4); /* Undefined names evaluate to zero. */
    }else if(*s=='\''){
        unsigned char c;const char *q;
        if(!quoted_end(s)){expr_error(e,"unclosed conditional character");goto done;}
        c=(unsigned char)s[1];q=s+2;
        if(c=='\\'){c=(unsigned char)*q++;if(c=='n')c='\n';else if(c=='r')c='\r';else if(c=='t')c='\t';else if(c=='0')c=0;else if(c!='\\'&&c!='\'')expr_error(e,"unsupported conditional character escape");}
        if(!s[1]||*q!='\'')expr_error(e,"conditional character requires one byte");else e->s=q+1;result=c;
    }else expr_error(e,"invalid conditional expression token");
done:e->depth--;return eval?result:0;
}
static int operator_info(const char *s,int *len){
    *len=2;
    if(!strncmp(s,"||",2))return 1;
    if(!strncmp(s,"&&",2))return 2;
    if(!strncmp(s,"==",2)||!strncmp(s,"!=",2))return 6;
    if(!strncmp(s,"<=",2)||!strncmp(s,">=",2))return 7;
    if(!strncmp(s,"<<",2)||!strncmp(s,">>",2))return 8;
    *len=1;
    if(*s=='|')return 3;
    if(*s=='^')return 4;
    if(*s=='&')return 5;
    if(*s=='<'||*s=='>')return 7;
    if(*s=='+'||*s=='-')return 9;
    if(*s=='*'||*s=='/'||*s=='%')return 10;
    return 0;
}
static int64_t arithmetic(Expr *e,const char *op,int len,int64_t a,int64_t b){
    if(len==2){
        if(!strncmp(op,"||",2))return a||b;
        if(!strncmp(op,"&&",2))return a&&b;
        if(!strncmp(op,"==",2))return a==b;
        if(!strncmp(op,"!=",2))return a!=b;
        if(!strncmp(op,"<=",2))return a<=b;
        if(!strncmp(op,">=",2))return a>=b;
        if(b<0||b>63){expr_error(e,"conditional shift count out of range");return 0;}
        if(*op=='<'){if(a<0||(uint64_t)a>(uint64_t)INT64_MAX>>(unsigned)b){expr_error(e,"conditional left shift overflow");return 0;}return a<<(unsigned)b;}
        if(!b)return a;
        return a>=0?a>>(unsigned)b:(int64_t)(((uint64_t)a>>(unsigned)b)|(~UINT64_C(0)<<(64-(unsigned)b)));
    }
    switch(*op){
      case '|':return a|b;case '^':return a^b;case '&':return a&b;case '<':return a<b;case '>':return a>b;
      case '+':if((b>0&&a>INT64_MAX-b)||(b<0&&a<INT64_MIN-b)){expr_error(e,"conditional addition overflow");return 0;}return a+b;
      case '-':if((b<0&&a>INT64_MAX+b)||(b>0&&a<INT64_MIN+b)){expr_error(e,"conditional subtraction overflow");return 0;}return a-b;
      case '*':if((a>0&&((b>0&&a>INT64_MAX/b)||(b<0&&b<INT64_MIN/a)))||(a<0&&((b>0&&a<INT64_MIN/b)||(b<0&&a<INT64_MAX/b)))){expr_error(e,"conditional multiplication overflow");return 0;}return a*b;
      case '/':case '%':if(!b){expr_error(e,"division by zero in conditional expression");return 0;}if(a==INT64_MIN&&b==-1){expr_error(e,"conditional division overflow");return 0;}return *op=='/'?a/b:a%b;
    }expr_error(e,"unsupported conditional operator");return 0;
}
static int64_t binary(Expr *e,int min,int eval){
    int64_t left=primary(e,eval);
    while(!e->bad){int len,prec;const char *op;int right_eval=eval;int64_t right;
        e->s=space(e->s);op=e->s;prec=operator_info(op,&len);if(prec<min||!prec)break;
        e->s+=len;if(len==2&&((!strncmp(op,"&&",2)&&!left)||(!strncmp(op,"||",2)&&left)))right_eval=0;
        right=binary(e,prec+1,right_eval);if(eval&&!e->bad)left=arithmetic(e,op,len,left,right);
    }return left;
}
static int64_t expression(Expr *e,int eval){
    int64_t cond;
    if(++e->depth>128){expr_error(e,"conditional expression nesting limit");e->depth--;return 0;}
    cond=binary(e,1,eval);e->s=space(e->s);
    if(!e->bad&&*e->s=='?'){int64_t yes,no;e->s++;yes=expression(e,eval&&cond);e->s=space(e->s);if(*e->s!=':'){expr_error(e,"conditional operator requires ':'");e->depth--;return 0;}e->s++;no=expression(e,eval&&!cond);cond=cond?yes:no;}
    e->depth--;return cond;
}
static int condition(CmPp *p,const char *s,int *value){
    char *expanded=expand(p,s,0,1);Expr e;int64_t v;
    if(!expanded)return -1;
    e=(Expr){p,expanded,0,0};v=expression(&e,1);if(!e.bad&&*space(e.s))expr_error(&e,"trailing text in conditional expression");
    *value=v!=0;free(expanded);return e.bad?-1:0;
}
static int active(const CmPpFile *f){return !f->depth||f->branches[f->depth-1].active;}
static int push(CmPp *p,CmPpFile *f,int kind,int value){
    CmPpBranch *b;int parent=active(f);
    if(f->depth==CM_PP_MAX_CONDITIONS)return error(p,"conditional nesting limit");
    b=&f->branches[f->depth++];*b=(CmPpBranch){kind,parent,parent&&value,value,0};return 0;
}
static int identifier(CmPp *p,const char *s,int *value){
    const char *a;s=space(s);a=s;if(!idfirst((unsigned char)*s))return error(p,"conditional requires a macro identifier");
    while(idnext((unsigned char)*s))s++;
    if(*space(s))return error(p,"unexpected text after macro identifier");
    *value=lookup(p,a,(size_t)(s-a))!=NULL;return 0;
}
static int selector(CmPp *p,const char *s,int evaluate,int *value){
    char key[32],word[64];size_t n=0;const char *a;int matches=0,known;
    s=space(s);a=s;while(idnext((unsigned char)*s))s++;
    if((size_t)(s-a)>=sizeof(key))return error(p,"invalid Plugcase selector");
    while(a<s)key[n++]=(char)toupper((unsigned char)*a++);
    key[n]=0;s=space(s);
    if(*s!=':')return error(p,"Plugcase requires SELECTOR: condition");
    s=space(s+1);
    if(!strcmp(key,"DEFINED")){if(!*s)return error(p,"missing Plugcase expression");return evaluate?condition(p,s,value):0;}
    if(strcmp(key,"OS")&&strcmp(key,"PROCESSOR")&&strcmp(key,"ENDIAN"))return error(p,"unknown Plugcase selector '%s'",key);
    do {
        n=0;a=s;while(idnext((unsigned char)*s))s++;
    if(s==a||(size_t)(s-a)>=sizeof(word))return error(p,"invalid Plugcase platform value");
        while(a<s)word[n++]=(char)toupper((unsigned char)*a++);
        word[n]=0;known=0;
        if(!strcmp(key,"OS")){
            if(!strcmp(word,"WIN32")||!strcmp(word,"WIN64")||!strcmp(word,"WINDOWS")){known=1;
#ifdef _WIN32
                matches=1;
#endif
            }else if(!strcmp(word,"LINUX")){known=1;
#ifdef __linux__
                matches=1;
#endif
            }else if(!strcmp(word,"MACOS")||!strcmp(word,"DARWIN")){known=1;
#ifdef __APPLE__
                matches=1;
#endif
            }else if(!strcmp(word,"UNIX")){known=1;
#ifndef _WIN32
                matches=1;
#endif
            }
        }else if(!strcmp(key,"PROCESSOR")){
            if(!strcmp(word,"X64")||!strcmp(word,"X86_64")||!strcmp(word,"AMD64")){known=1;
#if defined(__x86_64__) || defined(_M_X64)
                matches=1;
#endif
            }else if(!strcmp(word,"X86")||!strcmp(word,"I386")){known=1;
#if defined(__i386__) || defined(_M_IX86)
                matches=1;
#endif
            }else if(!strcmp(word,"ARM64")||!strcmp(word,"AARCH64")){known=1;
#if defined(__aarch64__) || defined(_M_ARM64)
                matches=1;
#endif
            }else if(!strcmp(word,"ARM")||!strcmp(word,"ARM32")){known=1;
#if defined(__arm__) || defined(_M_ARM)
                matches=1;
#endif
            }
        }else{
            const unsigned v=1;int little=*(const unsigned char *)&v;
            if(!strcmp(word,"LITTLE")){known=1;if(little)matches=1;}
            if(!strcmp(word,"BIG")){known=1;if(!little)matches=1;}
        }
        if(!known)return error(p,"unknown Plugcase platform value '%s'",word);
        s=space(s);if(*s!=',')break;s=space(s+1);if(!*s)return error(p,"trailing comma in Plugcase platform list");
    }while(*s);
    if(*s)return error(p,"unexpected text in Plugcase platform list");
    *value=evaluate&&matches;return 0;
}

static char *clean_line(CmPp *p,CmPpFile *f,const char *s,size_t n){
    char *out=copy(p,s,n);size_t i=0;if(!out)return NULL;
    while(i<n){
        if(f->block_comment){out[i]=' ';if(i+1<n&&s[i]=='*'&&s[i+1]=='/'){out[i+1]=' ';i+=2;f->block_comment=0;}else i++;continue;}
        if(s[i]=='"'||s[i]=='\''){char quote=s[i++];while(i<n){if(s[i]=='\\'&&i+1<n)i+=2;else if(s[i++]==quote)break;}continue;}
        if(i+1<n&&s[i]=='/'&&s[i+1]=='/'){memset(out+i,' ',n-i);break;}
        if(i+1<n&&s[i]=='/'&&s[i+1]=='*'){out[i]=out[i+1]=' ';i+=2;f->block_comment=1;continue;}
        i++;
    }return out;
}
CmPp *cm_pp_create(char *message,size_t cap){
    CmPp *p=calloc(1,sizeof(*p));if(!p){if(message&&cap)snprintf(message,cap,"out of memory preprocessing");return NULL;}
    p->error=message;p->error_capacity=cap;p->macros=calloc(PP_MAX_MACROS,sizeof(Macro));
    if(!p->macros){free(p);if(message&&cap)snprintf(message,cap,"out of memory preprocessing");return NULL;}
    if(define(p,"__CMOTIVE_INTERPRETER__ 1",0)||define(p,"__CMOTIVE_EXZ_VERSION__ 2",0)){cm_pp_destroy(p);return NULL;}
    return p;
}
void cm_pp_destroy(CmPp *p){size_t i;if(!p)return;for(i=0;i<p->count;i++)macro_free(&p->macros[i]);free(p->macros);free(p);}
int cm_pp_file_protected(CmPp *p,const CmPpFile *f){
    return f&&(f->once||(f->guard_phase==2&&f->depth&&
        f->branches[0].kind==1&&f->branches[0].active&&lookup(p,f->guard,strlen(f->guard))));
}
int cm_pp_end(CmPp *p,const CmPpFile *f,const char *path){p->path=path;if(f->depth)return error(p,"unterminated preprocessor conditional");if(f->block_comment)return error(p,"unterminated block comment");return 0;}
int cm_pp_line(CmPp *p,CmPpFile *f,const char *path,unsigned line,const char *input,size_t n,int *action,char **text){
    char *clean=NULL,*expanded=NULL;const char *s,*arg,*a;char word[32];size_t z;int hash=0,selected=0,status=-1;CmPpBranch *b;
    *action=CM_PP_SKIP;*text=NULL;p->path=path;p->line=line;
    clean=clean_line(p,f,input,n);if(!clean)return -1;s=space(clean);if(*s=='#'){hash=1;s=space(s+1);}a=s;while(idnext((unsigned char)*s))s++;z=(size_t)(s-a);
    if(z>=sizeof(word)){if(hash){error(p,"unknown preprocessor directive");goto done;}z=0;}memcpy(word,a,z);word[z]=0;arg=space(s);
    if(*space(clean)&&f->guard_phase<2){
        if(!f->guard_phase&&hash&&!strcmp(word,"ifndef")){
            const char *end=arg;while(idnext((unsigned char)*end))end++;
            if(idfirst((unsigned char)*arg)&&(size_t)(end-arg)<=PP_MAX_NAME&&!*space(end)){
                memcpy(f->guard,arg,(size_t)(end-arg));f->guard[end-arg]=0;f->guard_phase=1;
            }else f->guard_phase=3;
        }else if(f->guard_phase==1&&hash&&!strcmp(word,"define")&&!strncmp(arg,f->guard,strlen(f->guard))&&
                 (!arg[strlen(f->guard)]||isspace((unsigned char)arg[strlen(f->guard)])))f->guard_phase=2;
        else f->guard_phase=3;
    }
    if(hash&&(!strcmp(word,"if")||!strcmp(word,"ifdef")||!strcmp(word,"ifndef"))){
        if(!*arg){error(p,"empty conditional directive");goto done;}
        if(active(f)){if(!strcmp(word,"if")){if(condition(p,arg,&selected))goto done;}else{if(identifier(p,arg,&selected))goto done;if(!strcmp(word,"ifndef"))selected=!selected;}}
        status=push(p,f,1,selected);goto done;
    }
    if(!hash&&!strcmp(word,"Plugswitch")){
        if(*arg&&strcmp(arg,".")){error(p,"unexpected Plugswitch text");goto done;}status=push(p,f,2,0);goto done;
    }
    if((hash&&(!strcmp(word,"elif")||!strcmp(word,"else")||!strcmp(word,"endif")))||(!hash&&(!strcmp(word,"Plugcase")||!strcmp(word,"Plugdefault")||!strcmp(word,"Plugend")))){
        if(!f->depth){error(p,"unmatched conditional directive '%s'",word);goto done;}b=&f->branches[f->depth-1];
        if(b->kind!=(hash?1:2)){error(p,"crossed preprocessor conditional blocks");goto done;}
        if(!strcmp(word,"endif")||!strcmp(word,"Plugend")){
            if(*arg){error(p,"unexpected conditional end text");goto done;}
            if(f->depth==1&&f->guard_phase==2)f->guard_phase=3;
            f->depth--;status=0;goto done;
        }
        if(b->alternative){error(p,"conditional branch after else/default");goto done;}
        if(!strcmp(word,"else")||!strcmp(word,"Plugdefault")){if(*arg){error(p,"unexpected else/default text");goto done;}b->alternative=1;selected=!b->taken;}
        else if(!strcmp(word,"elif")){if(!*arg){error(p,"empty #elif expression");goto done;}if(b->parent_active&&!b->taken&&condition(p,arg,&selected))goto done;}
        else if(selector(p,arg,b->parent_active&&!b->taken,&selected))goto done;
        b->active=b->parent_active&&!b->taken&&selected;if(b->active)b->taken=1;status=0;goto done;
    }
    if(!active(f)){status=0;goto done;}
    if((hash&&!strcmp(word,"define"))||(!hash&&!strcmp(word,"Replace"))){status=define(p,arg,!hash);goto done;}
    if(hash&&!strcmp(word,"undef")){status=undefine(p,arg);goto done;}
    if(hash&&!strcmp(word,"pragma")){if(strncmp(arg,"once",4)||*space(arg+4)){error(p,"unsupported pragma or trailing pragma text");goto done;}f->once=1;status=0;goto done;}
    if(hash&&!strcmp(word,"error")){error(p,"#error %s",arg);goto done;}
    if(hash&&!strcmp(word,"include")){
        const char *end;char closing;expanded=expand(p,arg,0,0);if(!expanded)goto done;s=space(expanded);closing=*s=='"'?'"':*s=='<'?'>':0;
        if(!closing){error(p,"include requires a quoted or bracketed filename");goto done;}a=++s;while(*s&&*s!=closing)s++;end=s;
        if(!*s||*space(s+1)||s==a){error(p,"malformed include filename");goto done;}
        *text=copy(p,a,(size_t)(end-a));if(!*text)goto done;*action=CM_PP_INCLUDE;status=0;goto done;
    }
    if(!hash&&!strcmp(word,"Plugin")){
        Buf name={0};s=arg;if(!*s){error(p,"Plugin requires a qualified module name");goto done;}
        for(;;){a=s;if(!idfirst((unsigned char)*s)){error(p,"invalid Plugin module name");free(name.s);goto done;}while(idnext((unsigned char)*s))s++;
    if(put(p,&name,a,(size_t)(s-a))){free(name.s);goto done;}s=space(s);if(strncmp(s,"::",2))break;if(ch(p,&name,'/')){free(name.s);goto done;}s=space(s+2);}
        if(*s==';')s=space(s+1);
        if(*s){error(p,"unexpected Plugin text");free(name.s);goto done;}
        *text=take(p,&name);if(!*text)goto done;*action=CM_PP_PLUGIN;status=0;goto done;
    }
    if(hash){error(p,"unsupported preprocessor directive '%s'",word);goto done;}
    *text=expand(p,clean,0,0);if(!*text)goto done;*action=CM_PP_EMIT;status=0;
done:free(clean);free(expanded);if(status){free(*text);*text=NULL;}return status;
}
