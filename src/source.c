/* Strict interpreter source envelopes and bounded local includes.
 * Copyright 2026 CMotive contributors. Boost Software License 1.0.
 */
#define _XOPEN_SOURCE 700
#include "source.h"
#include "preprocess.h"
#include "platform.h"
#include <ctype.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdarg.h>
#include <sys/stat.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#endif
#define MAX_SOURCE (16u * 1024u * 1024u)
#define MAX_FILES 1024
#define MAX_DEPTH 64
#define PATH_CAP 4096
/* Resolve an actual existing object before accepting an include candidate.
 * _fullpath only normalizes a name, even when the file is absent. Windows
 * must follow the opened object's final path (including reparse points), not
 * select the first lexical candidate before searching -I directories. */
static int resolve_existing(const char *path,char out[PATH_CAP],int directory){
#ifdef _WIN32
    wchar_t wide[PATH_CAP],final[PATH_CAP];
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,wide,PATH_CAP);
    if(!n){errno=EINVAL;return 0;}
    for(int i=0;i<n;i++)if(wide[i]==L'/')wide[i]=L'\\';
    HANDLE h=CreateFileW(wide,FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,NULL,OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS,NULL);
    if(h==INVALID_HANDLE_VALUE){
        DWORD e=GetLastError();
        errno=(e==ERROR_FILE_NOT_FOUND||e==ERROR_PATH_NOT_FOUND)?ENOENT:EACCES;
        return 0;
    }
    BY_HANDLE_FILE_INFORMATION info;
    if(GetFileType(h)!=FILE_TYPE_DISK||!GetFileInformationByHandle(h,&info)||
       !!(info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY)!=!!directory){
        CloseHandle(h);errno=directory?ENOTDIR:EINVAL;return 0;
    }
    DWORD len=GetFinalPathNameByHandleW(h,final,PATH_CAP,FILE_NAME_NORMALIZED|VOLUME_NAME_DOS);
    CloseHandle(h);
    if(!len||len>=PATH_CAP){errno=EINVAL;return 0;}
    const wchar_t *normalized=final;
    /* Use a single normalized DOS/UNC spelling for root containment and
       ordinary dot/separator semantics. Long-path support still depends on
       the host process and CRT; do not mix prefixed and unprefixed roots. */
    if(wcsncmp(final,L"\\\\?\\UNC\\",8)==0){
        final[6]=L'\\';final[7]=L'\\';normalized=final+6;
    }else if(wcsncmp(final,L"\\\\?\\",4)==0&&
             len>=7&&final[5]==L':'&&final[6]==L'\\'){
        normalized=final+4;
    }
    if(!WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,normalized,-1,
                            out,PATH_CAP,NULL,NULL)){
        errno=EINVAL;return 0;
    }
    return 1;
#else
    struct stat st;
    char *resolved=realpath(path,NULL);
    if(!resolved)return 0;
    if(stat(resolved,&st)!=0){free(resolved);return 0;}
    if(directory?!S_ISDIR(st.st_mode):!S_ISREG(st.st_mode)){
        free(resolved);errno=directory?ENOTDIR:EINVAL;return 0;
    }
    size_t len=strlen(resolved);
    if(len>=PATH_CAP){free(resolved);errno=ENAMETOOLONG;return 0;}
    memcpy(out,resolved,len+1);free(resolved);return 1;
#endif
}
typedef struct { char *p; size_t n,cap; } Buffer;
typedef struct {
    const char *const *dirs;
    size_t ndirs;
    char **roots; size_t nroots;
    char **files; size_t nfiles;
    const char *stack[MAX_DEPTH]; const CmPpFile *states[MAX_DEPTH]; size_t depth;
    CmPp *pp;
    Buffer output;
    char *error; size_t error_size;
} Reader;
static int fail(Reader *r, const char *fmt, ...) {
    va_list a; va_start(a,fmt); vsnprintf(r->error,r->error_size,fmt,a); va_end(a);
    return -1;
}
static int append(Reader *r,const char *s,size_t n) {
    Buffer *b=&r->output;
    if(n>MAX_SOURCE-b->n) return fail(r,"expanded source exceeds 16 MiB");
    if(b->n+n+1>b->cap){
        size_t c=b->cap?b->cap:4096;
        while(c<b->n+n+1)c*=2;
        char *p=(char *)realloc(b->p,c); if(!p)return fail(r,"out of memory");
        b->p=p;b->cap=c;
    }
    memcpy(b->p+b->n,s,n);b->n+=n;b->p[b->n]=0;return 0;
}
int cm_source_extension(const char *n) {
    const char *d=strrchr(n,'.');if(!d)return 0;
    char ext[8];size_t z=strlen(d);if(z>=sizeof(ext))return 0;
    for(size_t i=0;i<=z;i++)ext[i]=(char)toupper((unsigned char)d[i]);
    return !strcmp(ext,".CMOT")||!strcmp(ext,".CMTV")||!strcmp(ext,".HMOT")||!strcmp(ext,".HMTV");
}
static int utf8(const unsigned char *s,size_t n) {
    size_t i=0;
    while(i<n){unsigned c=s[i++];if(c==0)return 0;if(c<128)continue;
        unsigned v,k,min;
        if(c>=0xc2&&c<=0xdf){v=c&31;k=1;min=128;}
        else if(c>=0xe0&&c<=0xef){v=c&15;k=2;min=2048;}
        else if(c>=0xf0&&c<=0xf4){v=c&7;k=3;min=65536;}
        else return 0;
        if(k>n-i)return 0;
        while(k--){c=s[i++];if((c&192)!=128)return 0;v=(v<<6)|(c&63);}
        if(v<min||v>0x10ffff||(v>=0xd800&&v<=0xdfff))return 0;
    }
    return 1;
}
static char *parent(const char *p){
    char *x=strdup(p);if(!x)return NULL;char *s=strrchr(x,'/');
#ifdef _WIN32
    char *b=strrchr(x,'\\');if(b&&(!s||b>s))s=b;
#endif
    if(!s){free(x);return strdup(".");}
#ifdef _WIN32
    if((s-x==2&&x[1]==':')||(s-x==6&&x[5]==':'&&!strncmp(x,"\\\\?\\",4)))s++;
    else
#endif
    if(s==x)s++;
    *s=0;return x;
}
static int path_sep(char c){
#ifdef _WIN32
    return c=='/'||c=='\\';
#else
    return c=='/';
#endif
}
static int allowed(Reader *r,const char *p){
    for(size_t i=0;i<r->nroots;i++){size_t n=strlen(r->roots[i]);
        if(n&&!strncmp(p,r->roots[i],n)&&
           (path_sep(p[n])||p[n]==0||path_sep(r->roots[i][n-1])))return 1;
    }return 0;
}
static int safe_include(const char *p){
    if(!*p||*p=='/'||*p=='\\'||strchr(p,':'))return 0;
    const char *s=p;
    while(*s){const char *q=s;while(*q&&*q!='/'&&*q!='\\')q++;
        if(q-s==2&&!strncmp(s,"..",2))return 0;
        s=*q?q+1:q;
    }return 1;
}
static int read_one(Reader *,const char *);
static int include_one(Reader *r,const char *including,const char *name){
    if(!safe_include(name)||!cm_source_extension(name))return fail(r,"%s: invalid interpreter include '%s'",including,name);
    char *dir=parent(including);if(!dir)return fail(r,"out of memory");
    char tmp[PATH_CAP],real[PATH_CAP];int found=0;
    for(size_t i=0;i<=r->ndirs;i++){
        const char *base=i?r->dirs[i-1]:dir;
        int n=snprintf(tmp,sizeof(tmp),"%s/%s",base,name);
        if(n<0||(size_t)n>=sizeof(tmp))continue;
        if(resolve_existing(tmp,real,0)&&allowed(r,real)){found=1;break;}
    }
    free(dir);if(!found)return fail(r,"%s: include '%s' not found in allowed roots",including,name);
    return read_one(r,real);
}
static int plugin_one(Reader *r,const char *including,const char *module){
    static const char *extensions[]={".HMOT",".HMTV",".CMOT",".CMTV",".hmot",".hmtv",".cmot",".cmtv"};
    char *dir=parent(including);char candidate[PATH_CAP],real[PATH_CAP];
    if(!dir)return fail(r,"out of memory");
    if(!safe_include(module)){free(dir);return fail(r,"invalid interpreter Plugin path");}
    for(size_t i=0;i<=r->ndirs;i++)for(size_t k=0;k<sizeof(extensions)/sizeof(extensions[0]);k++){
        const char *base=i?r->dirs[i-1]:dir;
        int n=snprintf(candidate,sizeof(candidate),"%s/%s%s",base,module,extensions[k]);
        if(n<0||(size_t)n>=sizeof(candidate))continue;
        if(resolve_existing(candidate,real,0)&&allowed(r,real)){free(dir);return read_one(r,real);}
    }
    free(dir);return fail(r,"%s: marked interpreter Plugin '%s' not found in allowed roots",including,module);
}
static int read_one(Reader *r,const char *path){
    if(!cm_source_extension(path))return fail(r,"%s: expected CMOT, CMTV, HMOT or HMTV source",path);
    for(size_t i=0;i<r->depth;i++)if(!strcmp(path,r->stack[i])){
        if(cm_pp_file_protected(r->pp,r->states[i]))return 0;
        return fail(r,"%s: cyclic include",path);
    }
    for(size_t i=0;i<r->nfiles;i++)if(!strcmp(path,r->files[i]))return 0;
    if(r->depth==MAX_DEPTH||r->nfiles==MAX_FILES)return fail(r,"include depth or file count limit exceeded");
    unsigned char *bytes=NULL;size_t n=0;
    if(!cm_read_file(path,MAX_SOURCE,&bytes,&n,r->error,r->error_size)){
        char detail[256];snprintf(detail,sizeof(detail),"%s",r->error);
        return fail(r,"%s: %s",path,detail);
    }
    char *raw=(char *)bytes;
    if(!utf8((unsigned char *)raw,n)){free(raw);return fail(r,"%s: invalid UTF-8 or NUL byte",path);}
    size_t w=0;
    for(size_t i=0;i<n;i++){
        if(raw[i]=='\r'){if(i+1>=n||raw[i+1]!='\n'){free(raw);return fail(r,"%s: isolated CR is not allowed",path);}continue;}
        raw[w++]=raw[i];
    }
    n=w;raw[n]=0;
    if(n&&raw[n-1]=='\n')raw[--n]=0;
    const char *begin="#####CMotive\n",*end="#####CMotive-End";
    size_t b=strlen(begin),e=strlen(end);
    if(n<b+e||strncmp(raw,begin,b)||strcmp(raw+n-e,end)||raw[n-e-1]!='\n'){
        free(raw);return fail(r,"%s: exact #####CMotive / #####CMotive-End boundary lines required",path);
    }
    char *canonical=strdup(path);if(!canonical){free(raw);return fail(r,"out of memory");}
    CmPpFile ppfile={0};
    r->files[r->nfiles++]=canonical;r->stack[r->depth]=canonical;r->states[r->depth++]=&ppfile;
    size_t last=n-e;int status=0;unsigned line=2;
    for(size_t pos=b;pos<last;){
        size_t consumed=0;unsigned physical=0;char *logical=NULL,*text=NULL;int action=0;
        status=cm_pp_logical(r->pp,&ppfile,path,line,raw+pos,last-pos,&consumed,&physical,&logical);
        if(status)break;
        status=cm_pp_line(r->pp,&ppfile,path,line,logical,strlen(logical),&action,&text);free(logical);
        if(status){free(text);break;}
        if(action==CM_PP_EMIT){if(append(r,text,strlen(text)))status=-1;}
        else if(action==CM_PP_INCLUDE)status=include_one(r,path,text);
        else if(action==CM_PP_PLUGIN)status=plugin_one(r,path,text);
        free(text);
        if(!status)for(unsigned k=0;k<physical;k++)if(append(r,"\n",1)){status=-1;break;}
        if(status)break;
        pos+=consumed;line+=physical;
    }
    if(!status)status=cm_pp_end(r->pp,&ppfile,path);
    r->depth--;free(raw);return status;
}
int cm_source_read(const char *path,const char *const *dirs,size_t ndirs,CmSource *out,char *error,size_t es){
    if(!out||!error||!es)return -1;
    memset(out,0,sizeof(*out));*error=0;
    if(ndirs>MAX_FILES){snprintf(error,es,"too many include directories");return -1;}
    Reader r={0};r.dirs=dirs;r.ndirs=ndirs;r.error=error;r.error_size=es;
    r.pp=cm_pp_create(error,es);if(!r.pp)return -1;
    r.files=(char **)calloc(MAX_FILES,sizeof(char *));r.roots=(char **)calloc(ndirs+1,sizeof(char *));
    char real[PATH_CAP];int rc=-1;
    if(!r.files||!r.roots){fail(&r,"out of memory");goto done;}
    if(!resolve_existing(path,real,0)){fail(&r,"%s: %s",path,strerror(errno));goto done;}
    r.roots[r.nroots++]=parent(real);
    if(!r.roots[0]){fail(&r,"out of memory");goto done;}
    for(size_t i=0;i<ndirs;i++){char d[PATH_CAP];if(!resolve_existing(dirs[i],d,1)){fail(&r,"include directory '%s' is unavailable",dirs[i]);goto done;}
        r.roots[r.nroots]=strdup(d);if(!r.roots[r.nroots++]){fail(&r,"out of memory");goto done;}}
    rc=read_one(&r,real);
    if(!rc){if(!r.output.p)r.output.p=strdup("");if(!r.output.p){rc=fail(&r,"out of memory");goto done;}
        out->text=r.output.p;r.output.p=NULL;out->dependencies=r.files;out->dependency_count=r.nfiles;r.files=NULL;}
done:
    if(r.files){for(size_t i=0;i<r.nfiles;i++)free(r.files[i]);free(r.files);}
    if(r.roots){for(size_t i=0;i<r.nroots;i++)free(r.roots[i]);free(r.roots);}
    free(r.output.p);cm_pp_destroy(r.pp);return rc;
}
void cm_source_free(CmSource *s){if(!s)return;free(s->text);for(size_t i=0;i<s->dependency_count;i++)free(s->dependencies[i]);free(s->dependencies);memset(s,0,sizeof(*s));}
