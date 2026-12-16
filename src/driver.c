/* Native CMotive / CMotiveBCC drivers. Boost Software License 1.0. */
#define _POSIX_C_SOURCE 200809L
#include "source.h"
#include "compiler.h"
#include "exz.h"
#include "parrot_bridge.h"
#include "platform.h"
#include "driver.h"
#include "host_bridge.h"
#include "tool_services.h"
#include "tool_images.h"
#include "version.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <errno.h>
#include <ctype.h>
#define VERSION CMOTIVE_VERSION
#define MAX_OPTIONS 128
#define ERROR_SIZE 4096
typedef struct {char *name;size_t module;} Symbol;
typedef struct {Symbol *v;size_t n,cap;} Symbols;
static int suffix(const char *s,const char *x){size_t n=strlen(s),m=strlen(x);return n>=m&&!strcmp(s+n-m,x);}
static void symbols_free(Symbols *s){for(size_t i=0;i<s->n;i++)free(s->v[i].name);free(s->v);memset(s,0,sizeof(*s));}
static int symbol_add(Symbols *s,const char *name,size_t n,size_t module,char *err){
    if(!n||n>1024){snprintf(err,ERROR_SIZE,"invalid module symbol length");return -1;}
    for(size_t i=0;i<n;i++)if(!isalnum((unsigned char)name[i])&&name[i]!='_'&&name[i]!=':'&&name[i]!='.'){
        snprintf(err,ERROR_SIZE,"invalid character in module symbol");return -1;}
    if(s->n>=32768){snprintf(err,ERROR_SIZE,"module symbol limit exceeded");return -1;}
    if(s->n==s->cap){size_t c=s->cap?s->cap*2:64;Symbol *v=realloc(s->v,c*sizeof(*v));if(!v)return -1;s->v=v;s->cap=c;}
    s->v[s->n].name=malloc(n+1);if(!s->v[s->n].name)return -1;
    memcpy(s->v[s->n].name,name,n);s->v[s->n].name[n]=0;s->v[s->n++].module=module;return 0;
}
static int parse_symbols(const char *text,size_t module,Symbols *exports,Symbols *imports,char *err){
    const char *p=text;int version=0,engine=0,source=0;
    while(*p){const char *e=strchr(p,'\n');if(!e)e=p+strlen(p);Symbols *set=NULL;size_t off=0;
        if((size_t)(e-p)==19&&!memcmp(p,CMOTIVE_MODULE_HEADER,19))version++;
        if((size_t)(e-p)==12+strlen(CM_EXZ_ENGINE)&&!memcmp(p,"// CMENGINE ",12)&&!memcmp(p+12,CM_EXZ_ENGINE,strlen(CM_EXZ_ENGINE)))engine++;
        if((size_t)(e-p)==76&&!memcmp(p,"// CMSOURCE ",12)){
            int good=1;for(size_t k=12;k<76;k++)if(!isxdigit((unsigned char)p[k]))good=0;
            if(good)source++;
        }
        if((size_t)(e-p)>12&&!memcmp(p,"// CMEXPORT ",12)){set=exports;off=12;}
        if((size_t)(e-p)>12&&!memcmp(p,"// CMIMPORT ",12)){set=imports;off=12;}
        if(set&&symbol_add(set,p+off,(size_t)(e-p)-off,module,err))return -1;
        p=*e?e+1:e;
    }
    if(version!=1||engine!=1||source!=1){snprintf(err,ERROR_SIZE,"module metadata requires one supported compiler version, engine and source digest");return -1;}
    return 0;
}
static int verify_symbols(const CmExzArchive *a,int require_resolved,char *err){
    Symbols ex={0},im={0};int rc=-1;size_t entry_count=0;
    for(size_t i=0;i<a->count;i++)if(parse_symbols(a->entries[i].interface_text,i,&ex,&im,err))goto done;
    for(size_t i=0;i<ex.n;i++){
        if(!strcmp(ex.v[i].name,"cmotive_entry")){
            entry_count++;
            if(!suffix(a->entries[ex.v[i].module].name,".EXZCMOT")){snprintf(err,ERROR_SIZE,"library exports executable entry point");goto done;}
        }
        for(size_t j=0;j<i;j++)if(!strcmp(ex.v[i].name,ex.v[j].name)){
            snprintf(err,ERROR_SIZE,"duplicate symbol '%s' in '%s' and '%s'",ex.v[i].name,a->entries[ex.v[i].module].name,a->entries[ex.v[j].module].name);goto done;}
    }
    if(entry_count!=(size_t)(a->kind==CM_EXZ_EXECUTABLE)){snprintf(err,ERROR_SIZE,"archive entry-point metadata is inconsistent");goto done;}
    if(require_resolved)for(size_t i=0;i<im.n;i++){
        size_t j=0;for(;j<ex.n;j++)if(!strcmp(im.v[i].name,ex.v[j].name))break;
        if(j==ex.n){snprintf(err,ERROR_SIZE,"unresolved interpreted symbol '%s' required by '%s'",im.v[i].name,a->entries[im.v[i].module].name);goto done;}
    }
    rc=0;
done:symbols_free(&ex);symbols_free(&im);return rc;
}
/* A library may initialize globals through an imported function. Load all PBC
 * first (the bridge does that), then ready dependencies before dependants.
 * Cyclic cross-module initialization is rejected until separate initialization
 * phases are supported; recursion within one module remains valid. */
static int module_order(const CmExzArchive *a,size_t *order,char *err){
    Symbols ex={0},im={0};int rc=-1;
    unsigned char edges[CM_EXZ_MAX_ENTRIES][CM_EXZ_MAX_ENTRIES]={{0}};
    unsigned char seen[CM_EXZ_MAX_ENTRIES]={0};size_t indegree[CM_EXZ_MAX_ENTRIES]={0};
    for(size_t i=0;i<a->count;i++)if(parse_symbols(a->entries[i].interface_text,i,&ex,&im,err))goto done;
    for(size_t i=0;i<im.n;i++)for(size_t j=0;j<ex.n;j++)if(!strcmp(im.v[i].name,ex.v[j].name)){
        size_t before=ex.v[j].module,after=im.v[i].module;
        if(before!=after&&!edges[before][after]){edges[before][after]=1;indegree[after]++;}break;
    }
    for(size_t at=0;at<a->count;at++){
        size_t next=0;for(;next<a->count;next++)if(!seen[next]&&!indegree[next])break;
        if(next==a->count){snprintf(err,ERROR_SIZE,"cyclic interpreted module dependencies; combine mutually dependent definitions into one module");goto done;}
        seen[next]=1;order[at]=next;
        for(size_t j=0;j<a->count;j++)if(edges[next][j])indegree[j]--;
    }
    rc=0;
done:symbols_free(&ex);symbols_free(&im);return rc;
}
static int add_archive(CmExzArchive *to,CmExzArchive *from,char *err){
    if(from->kind!=CM_EXZ_LIBRARY){snprintf(err,ERROR_SIZE,"--link accepts library-only .exz archives");return -1;}
    for(size_t i=0;i<from->count;i++){
        CmExzEntry *e=&from->entries[i];size_t j=0;
        for(;j<to->count;j++)if(!strcmp(e->name,to->entries[j].name))break;
        if(j<to->count){CmExzEntry *old=&to->entries[j];
            if(e->size!=old->size||memcmp(e->data,old->data,e->size)||strcmp(e->interface_text,old->interface_text)){
                snprintf(err,ERROR_SIZE,"conflicting module '%s'",e->name);return -1;}
            continue;
        }
        if(to->count>=CM_EXZ_MAX_ENTRIES){snprintf(err,ERROR_SIZE,"too many linked modules");return -1;}
        CmExzEntry *v=realloc(to->entries,(to->count+1)*sizeof(*v));if(!v)return -1;
        to->entries=v;to->entries[to->count++]=*e;memset(e,0,sizeof(*e));
    }
    return 0;
}
static char *interfaces(const CmExzArchive *a,char *err){
    size_t n=1;for(size_t i=0;i<a->count;i++){
        size_t z=strlen(a->entries[i].interface_text);
        if(n>=CM_EXZ_MAX_RAW||z>=CM_EXZ_MAX_RAW-n){
            snprintf(err,ERROR_SIZE,"combined interface limit exceeded");return NULL;
        }
        n+=z+1;
    }
    char *p=malloc(n);if(!p)return NULL;p[0]=0;size_t off=0;
    for(size_t i=0;i<a->count;i++){size_t z=strlen(a->entries[i].interface_text);memcpy(p+off,a->entries[i].interface_text,z);off+=z;p[off++]='\n';}p[off]=0;return p;
}
static char *module_name(const char *path,const char *override,int lib){
    const char *s=override;
    if(!s){const char *a=strrchr(path,'/'),*b=strrchr(path,'\\');s=a;if(b&&(!s||b>s))s=b;s=s?s+1:path;}
    size_t n=strlen(s);if(!override){const char *d=strrchr(s,'.');if(d)n=(size_t)(d-s);}
    if(!n||n>160)return NULL;
    char *p=malloc(n+16);if(!p)return NULL;
    for(size_t i=0;i<n;i++){
        unsigned char c=(unsigned char)s[i];
        if(!isalnum(c)&&c!='_'&&c!='-'){if(override){free(p);return NULL;}c='_';}
        p[i]=(char)c;
    }
    strcpy(p+n,lib?".LIBCMOT":".EXZCMOT");return p;
}
#ifdef CMOTIVE_BOOTSTRAP
static void compiler_help(void){
    puts("CMotiveBCC " VERSION " - CMotive source to interpreted Parrot EXZ\n"
         "Usage: CMotiveBCC source.CMOT -o program.exz [options]\n"
         "  --library             Create a library-only archive\n"
         "  --link library.exz    Bundle separately compiled interpreted modules\n"
         "  -I directory         Search marked interpreter headers\n"
         "  --module name        Set internal module basename\n"
         "  --check              Check source, declarations and linked symbols\n"
         "  --emit-pir path       Save generated PIR to a new diagnostic file\n"
         "  -E                   Print validated, expanded source\n"
         "  --version / --help\n"
         "CMOT, CMTV, HMOT and HMTV inputs are accepted (case-insensitive extensions).\n"
         "Source boundary markers are case-sensitive. Native object/link flags are rejected.");
}
static int compiler_main(int argc,char **argv){
    const char *src=NULL,*output=NULL,*module=NULL,*pir_output=NULL;
    const char *inc[MAX_OPTIONS],*links[MAX_OPTIONS];size_t ni=0,nl=0;
    int lib=0,check=0,pre=0;
    for(int i=1;i<argc;i++){
        const char *a=argv[i];
        if(!strcmp(a,"--help")||!strcmp(a,"-h")){compiler_help();return 0;}
        if(!strcmp(a,"--version")){printf("CMotiveBCC %s; %s; EXZ format 2\n",VERSION,cm_parrot_version());return 0;}
        if(!strcmp(a,"--library")){lib=1;continue;}
        if(!strcmp(a,"--check")){check=1;continue;}
        if(!strcmp(a,"-E")){pre=1;continue;}
        if(!strcmp(a,"-o")||!strcmp(a,"--module")||!strcmp(a,"--emit-pir")||!strcmp(a,"--link")||!strcmp(a,"-I")){
            if(++i==argc){fprintf(stderr,"CMotiveBCC: %s requires a value\n",a);return 2;}
            if(!strcmp(a,"-o"))output=argv[i];else if(!strcmp(a,"--module"))module=argv[i];
            else if(!strcmp(a,"--emit-pir"))pir_output=argv[i];
            else if(!strcmp(a,"--link")){if(nl==MAX_OPTIONS)return 2;links[nl++]=argv[i];}
            else{if(ni==MAX_OPTIONS)return 2;inc[ni++]=argv[i];}continue;
        }
        if(!strncmp(a,"-I",2)&&a[2]){if(ni==MAX_OPTIONS)return 2;inc[ni++]=a+2;continue;}
        if(a[0]=='-'||src){fprintf(stderr,"CMotiveBCC: unknown option or extra input '%s'\n",a);return 2;}
        src=a;
    }
    if(!src||(!pre&&!check&&!output)){compiler_help();return 2;}
    if(!cm_source_extension(src)){fprintf(stderr,"CMotiveBCC: only marked CMotive source/header files are accepted\n");return 2;}
    if(output&&!suffix(output,".exz")){fprintf(stderr,"CMotiveBCC: output must end in .exz\n");return 2;}
    CmCompileOptions options={src,output,module,pir_output,inc,links,ni,nl,lib,check,pre};
    return cm_driver_compile(&options);
}
#endif
int cm_driver_compile(const CmCompileOptions *options){
    if(!options||!options->source||options->include_count>MAX_OPTIONS||options->link_count>MAX_OPTIONS||
       (options->include_count&&!options->includes)||(options->link_count&&!options->links)){
        fputs("CMotiveBCC: invalid compilation request\n",stderr);return 2;}
    const char *src=options->source,*output=options->output,*module=options->module,*pir_output=options->emit_pir;
    const char *const *inc=options->includes,*const *links=options->links;
    size_t ni=options->include_count,nl=options->link_count;
    int lib=options->library,check=options->check,pre=options->preprocess,rc=1;
    char err[ERROR_SIZE]="out of memory";
    CmSource source={0};CmCompileResult result={0};CmExzArchive archive={CM_EXZ_LIBRARY,0,NULL};
    char *ifaces=NULL,*name=NULL,*meta=NULL;unsigned char *pbc=NULL;size_t pbc_size=0;
    char temp[4096]={0},pir_path[8192]={0},pbc_path[8192]={0};int has_temp=0;
    if(!pre&&!check&&!output){fputs("CMotiveBCC: output path required\n",stderr);return 2;}
    if(!cm_source_extension(src)){fputs("CMotiveBCC: only marked CMotive source/header files are accepted\n",stderr);return 2;}
    if(output&&!suffix(output,".exz")){fputs("CMotiveBCC: output must end in .exz\n",stderr);return 2;}
    /* All envelope validation happens before loading link inputs or invoking IMCC. */
    if(cm_source_read(src,inc,ni,&source,err,sizeof(err)))goto done;
    if(pre){fputs(source.text,stdout);rc=0;goto done;}
    for(size_t i=0;i<nl;i++){
        CmExzArchive add={0};
        if(!suffix(links[i],".exz")){snprintf(err,sizeof(err),"--link accepts only .exz libraries");goto done;}
        if(exz_read(links[i],&add,err,sizeof(err)))goto done;
        int bad=add_archive(&archive,&add,err);exz_free(&add);if(bad)goto done;
    }
    if(verify_symbols(&archive,0,err))goto done;
    ifaces=interfaces(&archive,err);if(!ifaces)goto done;
    if(cm_compile(source.text,src,ifaces,lib,&result,err,sizeof(err)))goto done;
    name=module_name(src,module,lib);if(!name){snprintf(err,sizeof(err),"invalid module basename");goto done;}
    for(size_t i=0;i<archive.count;i++)if(!strcmp(archive.entries[i].name,name)){snprintf(err,sizeof(err),"source module conflicts with linked module '%s'",name);goto done;}
    char hash[65];exz_sha256_hex(source.text,strlen(source.text),hash);
    size_t msize=strlen(result.interface_text)+256;
    meta=malloc(msize);if(!meta)goto done;
    snprintf(meta,msize,CMOTIVE_MODULE_HEADER "\n// CMENGINE %s\n// CMSOURCE %s\n%s",CM_EXZ_ENGINE,hash,result.interface_text);
    if(archive.count>=CM_EXZ_MAX_ENTRIES){snprintf(err,sizeof(err),"too many modules including source");goto done;}
    CmExzEntry *v=realloc(archive.entries,(archive.count+1)*sizeof(*v));if(!v)goto done;
    archive.entries=v;archive.entries[archive.count++]=(CmExzEntry){name,NULL,0,meta};name=NULL;meta=NULL;
    archive.kind=lib?CM_EXZ_LIBRARY:CM_EXZ_EXECUTABLE;
    if(verify_symbols(&archive,!lib,err))goto done;
    size_t order[CM_EXZ_MAX_ENTRIES];
    if(module_order(&archive,order,err))goto done;
    if(check){rc=0;goto done;}
    if(pir_output){
        if(!strcmp(pir_output,src)||!strcmp(pir_output,output)){snprintf(err,sizeof(err),"diagnostic PIR output must not overwrite source or archive");goto done;}
        if(!cm_write_file_private(pir_output,result.pir,strlen(result.pir),err,sizeof(err)))goto done;
    }
    if(!cm_temp_dir(temp,sizeof(temp),err,sizeof(err)))goto done;
    has_temp=1;
    snprintf(pir_path,sizeof(pir_path),"%s/generated.pir",temp);snprintf(pbc_path,sizeof(pbc_path),"%s/generated.pbc",temp);
    if(!cm_write_file_private(pir_path,result.pir,strlen(result.pir),err,sizeof(err)))goto done;
    if(!cm_parrot_compile(pir_path,pbc_path,err,sizeof(err)))goto done;
    if(!cm_read_file(pbc_path,CM_EXZ_MAX_RAW,&pbc,&pbc_size,err,sizeof(err)))goto done;
    archive.entries[archive.count-1].data=pbc;archive.entries[archive.count-1].size=pbc_size;pbc=NULL;
    if(exz_write(output,&archive,err,sizeof(err)))goto done;
    rc=0;
done:
    if(rc)fprintf(stderr,"CMotiveBCC: %s\n",err[0]?err:"compilation failed");
    if(has_temp){cm_unlink(pir_path);cm_unlink(pbc_path);cm_rmdir(temp);}
    free(pbc);free(name);free(meta);free(ifaces);exz_free(&archive);cm_compile_free(&result);cm_source_free(&source);return rc;
}
static void json_string(const char *p){
    putchar('"');for(;*p;p++){unsigned char c=(unsigned char)*p;
        if(c=='"'||c=='\\')printf("\\%c",c);else if(c<32)printf("\\u%04x",c);else putchar(c);}putchar('"');
}
static int run_archive(const CmRunOptions *options){
    if(!options||!options->path||options->argc<0||(options->argc&&!options->argv)){
        fputs("CMotive: invalid execution request\n",stderr);return 2;}
    const char *path=options->path;
    int inspect=options->inspect,verify=options->verify;
    char err[ERROR_SIZE]="out of memory";
    if(!suffix(path,".exz")){fputs("CMotive: expected a .exz archive; use --help for usage\n",stderr);return 2;}
    CmExzArchive a={0};int rc=1;CmToolTask *task=NULL;
    if(exz_read(path,&a,err,sizeof(err)))goto done;
    for(size_t i=0;i<a.count;i++)if(!cm_parrot_validate(a.entries[i].data,a.entries[i].size,err,sizeof(err)))goto done;
    if(verify_symbols(&a,a.kind==CM_EXZ_EXECUTABLE,err))goto done;
    size_t order[CM_EXZ_MAX_ENTRIES];
    if(module_order(&a,order,err))goto done;
    if(inspect){
        printf("{\"format\":2,\"engine\":\"%s\",\"kind\":\"%s\",\"entries\":[",CM_EXZ_ENGINE,a.kind==CM_EXZ_EXECUTABLE?"executable":"library");
        for(size_t i=0;i<a.count;i++){if(i)putchar(',');printf("{\"name\":");json_string(a.entries[i].name);char hash[65];exz_sha256_hex(a.entries[i].data,a.entries[i].size,hash);
            printf(",\"size\":%zu,\"sha256\":\"%s\"}",a.entries[i].size,hash);}
        puts("]}");rc=0;goto done;
    }
    if(verify){printf("Verified %zu module%s, EXZ format 2, %s.\n",a.count,a.count==1?"":"s",a.kind==CM_EXZ_EXECUTABLE?"executable":"library");rc=0;goto done;}
    if(exz_require_executable(&a,err,sizeof(err)))goto done;
    const unsigned char *modules[CM_EXZ_MAX_ENTRIES];size_t sizes[CM_EXZ_MAX_ENTRIES],main_index=0;
    for(size_t i=0;i<a.count;i++){size_t j=order[i];modules[i]=a.entries[j].data;sizes[i]=a.entries[j].size;if(suffix(a.entries[j].name,".EXZCMOT"))main_index=i;}
    int status=0;
    task=cm_tool_task_create();if(!task)goto done;
    CmHostOptions host={cm_tool_dispatch,task,path};
    if(!cm_parrot_run_host(modules,sizes,a.count,main_index,options->argc,options->argv,&host,&status,err,sizeof(err)))goto done;
    rc=status?status:cm_tool_task_execute(task);
    cm_tool_task_free(task);
    exz_free(&a);return rc;
done:
    if(rc)fprintf(stderr,"CMotive: %s\n",err[0]?err:"execution failed");
    cm_tool_task_free(task);exz_free(&a);return rc;
}
int cm_driver_run(const CmRunOptions *options){
#if defined(_MSC_VER)
    static __declspec(thread) unsigned depth;
#else
    static _Thread_local unsigned depth;
#endif
    if(depth>=16){fputs("CMotive: nested command image limit exceeded\n",stderr);return 1;}
    ++depth;int status=run_archive(options);--depth;return status;
}
int cm_driver_launch(const char *image,int argc,const char *const *argv){
    char executable[32768],path[32768],error[ERROR_SIZE];
    if(!cm_executable_path(executable,sizeof(executable),error,sizeof(error))){fprintf(stderr,"CMotive bootstrap: %s\n",error);return 1;}
    char *slash=strrchr(executable,'/'),*back=strrchr(executable,'\\');
    if(back&&(!slash||back>slash))slash=back;
    if(!slash){fputs("CMotive bootstrap: executable has no absolute directory\n",stderr);return 1;}
    *slash=0;
    int n=snprintf(path,sizeof(path),"%s/../libexec/%s.exz",executable,image);
    if(n<0||(size_t)n>=sizeof(path)){fputs("CMotive bootstrap: image path too long\n",stderr);return 1;}
    CmRunOptions options={path,0,0,argc,argv};
    return cm_driver_run(&options);
}

int main(int argc,char **argv){
    char error[ERROR_SIZE];int actual_count=0,status;char **actual=NULL;
    if(!cm_process_arguments(argc,argv,&actual_count,&actual,error,sizeof(error))){fprintf(stderr,"CMotive bootstrap: %s\n",error);return 1;}
#ifdef CMOTIVE_IMAGE_BUILDER
    if(actual_count!=2){fputs("Usage: build-tool-images output-directory\n",stderr);status=2;}
    else {status=cm_tool_images_build(actual[1],error,sizeof(error))?0:1;if(status)fprintf(stderr,"Tool images: %s\n",error);}
#elif defined(CMOTIVE_BOOTSTRAP)
    status=compiler_main(actual_count,actual);
#elif defined(CMOTIVE_BCC)
    status=cm_driver_launch("CMotiveBCC",actual_count-1,(const char *const *)(actual+1));
#else
    status=cm_driver_launch("CMotive",actual_count-1,(const char *const *)(actual+1));
#endif
    cm_process_arguments_free(actual_count,actual);
    return status;
}
