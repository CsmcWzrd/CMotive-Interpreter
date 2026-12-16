/* Context-local logging and binary standard I/O contracts. BSL-1.0. */
#define _POSIX_C_SOURCE 200809L
#include "host_services.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if !defined(_WIN32)
#include <unistd.h>
#endif

static unsigned checks;
static char diagnostic[512];
#define NEED(x) do { ++checks; if (!(x)) { fprintf(stderr,"FAIL %s:%d: %s; %s\n",__FILE__,__LINE__,#x,diagnostic); exit(1); } } while (0)
static cm_host_value integer(int64_t n) { cm_host_value v={0}; v.kind=CM_HOST_INTEGER; v.integer=n; return v; }
static cm_host_value string(const char *p) { cm_host_value v={0}; v.kind=CM_HOST_STRING; v.data=(unsigned char *)p; v.size=strlen(p); v.capacity=v.size+1; return v; }
static cm_host_value buffer(void *p,size_t n) { cm_host_value v={0}; v.kind=CM_HOST_BYTES; v.data=p; v.size=v.capacity=n; return v; }
static int64_t invoke(cm_host_context *context,const char *name,cm_host_value *a,size_t n)
{
    cm_host_value value={0}; int64_t result;
    NEED(cm_host_call(context,name,a,n,&value,diagnostic,sizeof(diagnostic)));
    NEED(value.kind==CM_HOST_INTEGER); result=value.integer; cm_host_value_clear(&value); return result;
}
static void reject(cm_host_context *context,const char *name,cm_host_value *a,size_t n)
{
    cm_host_value value={0};
    NEED(!cm_host_call(context,name,a,n,&value,diagnostic,sizeof(diagnostic)));
    NEED(*diagnostic); cm_host_value_clear(&value);
}
static void content(FILE *stream,const void *expected,size_t size)
{
    unsigned char actual[512];
    NEED(size<=sizeof(actual)); NEED(!fflush(stream)); rewind(stream);
    NEED(fread(actual,1,sizeof(actual),stream)==size); NEED(!memcmp(actual,expected,size));
    NEED(!ferror(stream));
}
int main(int argc,char **argv)
{
    FILE *input=tmpfile(),*output=tmpfile(),*errors=tmpfile(),*other_output=tmpfile(),*other_errors=tmpfile(),*file;
    cm_host_context *one,*two; cm_host_value a[2]; char path[4096],missing[4096];
    unsigned char bytes[]={0,255,128,13,10,32,0,42}, received[16];
    NEED(argc==2); NEED(input&&output&&errors&&other_output&&other_errors);
    NEED(snprintf(path,sizeof(path),"%s/native.log",argv[1])>0);
    NEED(snprintf(missing,sizeof(missing),"%s/does-not-exist/native.log",argv[1])>0);
    NEED(fwrite(bytes,1,sizeof(bytes),input)==sizeof(bytes)); rewind(input);
    one=cm_host_create(input,output,errors); two=cm_host_create(NULL,other_output,other_errors); NEED(one&&two);
    memset(received,0xa5,sizeof(received)); a[0]=buffer(received,sizeof(received)); a[1]=integer(0);
    NEED(invoke(one,"cmotive_sys_io_read_bytes",a,2)==0 && received[0]==0xa5);
    a[1]=integer(sizeof(bytes)); NEED(invoke(one,"cmotive_sys_io_read_bytes",a,2)==(int64_t)sizeof(bytes));
    NEED(a[0].size==sizeof(bytes) && !memcmp(received,bytes,sizeof(bytes)) && received[8]==0xa5);
    a[0]=buffer(received,sizeof(received)); a[1]=integer(sizeof(received)); NEED(invoke(one,"cmotive_sys_io_read_bytes",a,2)==0 && a[0].size==0);
    a[0]=buffer(bytes,sizeof(bytes)); a[1]=integer(sizeof(bytes)); NEED(invoke(one,"cmotive_sys_io_write_bytes",a,2)==(int64_t)sizeof(bytes));
    a[1]=integer(-1); reject(one,"cmotive_sys_io_write_bytes",a,2); reject(one,"cmotive_sys_io_read_bytes",a,2);
    a[1]=integer(sizeof(bytes)+1); reject(one,"cmotive_sys_io_write_bytes",a,2); reject(one,"cmotive_sys_io_read_bytes",a,2);
    content(output,bytes,sizeof(bytes));
    a[0]=string("default"); NEED(invoke(one,"cmotive_sys_logging_info",a,1)==15);
    content(errors,"[info] default\n",15);
    a[0]=string(path); a[1]=integer(0); NEED(invoke(one,"cmotive_sys_logging_set_file",a,2)==0);
    a[0]=integer(3); NEED(invoke(one,"cmotive_sys_logging_set_level",a,1)==0);
    a[0]=string("hidden"); NEED(invoke(one,"cmotive_sys_logging_info",a,1)==0);
    a[0]=string("first"); NEED(invoke(one,"cmotive_sys_logging_warn",a,1)==13);
    a[0]=string(missing); a[1]=integer(0); NEED(invoke(one,"cmotive_sys_logging_set_file",a,2)==-1);
    NEED(invoke(one,"cmotive_sys_error_last",NULL,0)==ENOENT);
    a[0]=string("second"); NEED(invoke(one,"cmotive_sys_logging_error",a,1)==15);
    a[0]=string("other"); NEED(invoke(two,"cmotive_sys_logging_info",a,1)==13);
    content(other_errors,"[info] other\n",13); NEED(ftell(other_output)==0);
    NEED(invoke(one,"cmotive_sys_logging_flush",NULL,0)==0);
    a[0]=integer(1); NEED(invoke(one,"cmotive_sys_logging_set_console",a,1)==0);
    file=fopen(path,"rb"); NEED(file); content(file,"[warn] first\n[error] second\n",28); NEED(!fclose(file));
    a[0]=string(path); a[1]=integer(1); NEED(invoke(one,"cmotive_sys_logging_set_file",a,2)==0);
    a[0]=string("third"); NEED(invoke(one,"cmotive_sys_logging_fatal",a,1)==14);
    a[0]=integer(2); NEED(invoke(one,"cmotive_sys_logging_set_console",a,1)==0);
    file=fopen(path,"rb"); NEED(file); content(file,"[warn] first\n[error] second\n[fatal] third\n",42); NEED(!fclose(file));
    a[0]=string(path); a[1]=integer(0); NEED(invoke(one,"cmotive_sys_logging_set_file",a,2)==0);
    a[0]=string("replacement"); NEED(invoke(one,"cmotive_sys_logging_fatal",a,1)==20);
    a[0]=integer(7); reject(one,"cmotive_sys_logging_set_console",a,1); reject(one,"cmotive_sys_logging_set_level",a,1);
    a[0]=string(path); a[1]=integer(2); reject(one,"cmotive_sys_logging_set_file",a,2);
    cm_host_destroy(one); cm_host_destroy(two);
    file=fopen(path,"rb"); NEED(file); content(file,"[fatal] replacement\n",20); NEED(!fclose(file)); NEED(!remove(path));
    NEED(!fclose(input)); NEED(!fclose(output)); NEED(!fclose(errors)); NEED(!fclose(other_output)); NEED(!fclose(other_errors));
#if !defined(_WIN32)
    output=tmpfile(); NEED(output); one=cm_host_create(NULL,output,NULL); NEED(one); NEED(!close(fileno(output)));
    a[0]=integer(1); NEED(invoke(one,"cmotive_sys_logging_set_console",a,1)==0);
    a[0]=string("failed-write"); NEED(invoke(one,"cmotive_sys_logging_error",a,1)==-1);
    NEED(invoke(one,"cmotive_sys_error_last",NULL,0)==EBADF);
    a[0]=buffer(bytes,sizeof(bytes)); a[1]=integer(sizeof(bytes)); NEED(invoke(one,"cmotive_sys_io_write_bytes",a,2)==-1);
    NEED(invoke(one,"cmotive_sys_error_last",NULL,0)==EBADF); cm_host_destroy(one); (void)fclose(output);
    input=tmpfile(); NEED(input); one=cm_host_create(input,NULL,NULL); NEED(one); NEED(!close(fileno(input)));
    a[0]=buffer(received,sizeof(received)); a[1]=integer(sizeof(received)); NEED(invoke(one,"cmotive_sys_io_read_bytes",a,2)==-1);
    NEED(invoke(one,"cmotive_sys_error_last",NULL,0)==EBADF); cm_host_destroy(one); (void)fclose(input);
#endif
    printf("PASS: %u runtime logging and binary I/O checks\n",checks); return 0;
}
