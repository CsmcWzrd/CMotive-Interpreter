/* Native request-process ownership, bounds and concurrency. BSL-1.0. */
#define _GNU_SOURCE
#include "cmotive_process.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifdef CMOTIVE_TEST_ASAN
/* The production adapter intentionally strips inherited environment. Supply
 * instrumentation defaults in this test executable, including its children. */
const char *__asan_default_options(void) { return "detect_leaks=0:halt_on_error=1"; }
const char *__ubsan_default_options(void) { return "halt_on_error=1:print_stacktrace=1"; }
#endif

static unsigned checks;
static char executable[4096];
static const unsigned char private_metadata[] = "{\"authorization\":\"local-metadata-sentinel\",\"cookie\":\"private\"}";
#define NEED(x) do { ++checks; if (!(x)) { fprintf(stderr,"FAIL %s:%d: %s\n",__FILE__,__LINE__,#x); exit(1); } } while (0)
static void write_all(int fd, const void *bytes, size_t size)
{
    const unsigned char *data = bytes;
    while (size) {
        ssize_t wrote = write(fd,data,size);
        if (wrote < 0 && errno == EINTR) continue;
        if (wrote <= 0) _exit(91);
        data += wrote; size -= (size_t)wrote;
    }
}
static void pause_ms(unsigned ms)
{
    struct timespec delay = {ms / 1000, (long)(ms % 1000) * 1000000};
    while (nanosleep(&delay,&delay) && errno == EINTR) {}
}
static int child(const char *mode, const char *argument)
{
    unsigned char data[4096]; size_t round;
    if (!strcmp(mode,"request")) {
        int seals=fcntl(3,F_GET_SEALS), fd=atoi(argument);
        ssize_t size=read(3,data,sizeof(data));
        if (size!=(ssize_t)(sizeof(private_metadata)-1) || memcmp(data,private_metadata,sizeof(private_metadata)-1)) return 97;
        if ((seals&(F_SEAL_WRITE|F_SEAL_GROW|F_SEAL_SHRINK|F_SEAL_SEAL))!=(F_SEAL_WRITE|F_SEAL_GROW|F_SEAL_SHRINK|F_SEAL_SEAL)) return 98;
        errno=0; if (write(3,"X",1)!=-1 || errno!=EPERM) return 99;
        errno=0; if (fcntl(fd,F_GETFD)>=0 || errno!=EBADF) return 100;
        return child("echo",NULL);
    } else if (!strcmp(mode,"echo")) {
        for (;;) {
            ssize_t count = read(STDIN_FILENO,data,sizeof(data));
            if (count < 0 && errno == EINTR) continue;
            if (count < 0) return 92;
            if (!count) break;
            write_all(STDOUT_FILENO,data,(size_t)count);
        }
        write_all(STDERR_FILENO,"diagnostic\n",11);
    } else if (!strcmp(mode,"two-pipes")) {
        memset(data,'O',sizeof(data));
        for (round=0;round<40;++round) {
            data[0]='O'; write_all(STDOUT_FILENO,data,sizeof(data));
            data[0]='E'; write_all(STDERR_FILENO,data,sizeof(data));
        }
    } else if (!strcmp(mode,"sleep")) {
        pause_ms(30000);
    } else if (!strcmp(mode,"exit")) {
        return 7;
    } else if (!strcmp(mode,"signal")) {
        raise(SIGTERM); return 93;
    } else if (!strcmp(mode,"isolation")) {
        int fd = atoi(argument);
        if (fcntl(fd,F_GETFD) >= 0 || errno != EBADF || getenv("CMOTIVE_PARENT_CANARY")) return 94;
        if (!getenv("TZ") || strcmp(getenv("TZ"),"UTC")) return 95;
        write_all(STDOUT_FILENO,"isolated",8);
    } else if (!strcmp(mode,"parallel")) {
        pause_ms(120); write_all(STDOUT_FILENO,argument,strlen(argument));
    } else return 96;
    return 0;
}
static cm_process_result run(const char *mode,const char *argument,
                              const unsigned char *input,size_t size,
                              unsigned timeout,size_t out_limit,size_t err_limit,
                              cm_process_status expected)
{
    cm_process_result result;
    cm_process_limits limits={timeout,out_limit,err_limit};
    const char *args[]={executable,"--child",mode,argument,NULL};
    int ok = cm_process_run(executable,args,input,size,&limits,&result);
    if (result.status != expected) fprintf(stderr,"mode=%s got %s: %s (%d); stderr=%.*s\n",mode,cm_process_status_name(result.status),result.error,result.system_error,(int)result.diagnostic_size,result.diagnostics?(char *)result.diagnostics:"");
    NEED(result.status==expected); NEED(ok==(expected==CM_PROCESS_OK));
    if (result.worker_pid>0) {
        int status;
        errno=0; NEED(waitpid((pid_t)result.worker_pid,&status,WNOHANG)==-1 && errno==ECHILD);
    }
    return result;
}
static size_t fd_count(void)
{
    DIR *directory=opendir("/proc/self/fd"); struct dirent *item; size_t count=0;
    NEED(directory!=NULL);
    while ((item=readdir(directory))) if (strcmp(item->d_name,".") && strcmp(item->d_name,"..")) ++count;
    NEED(!closedir(directory)); return count;
}
typedef struct parallel_case { int number,ok; long pid; } parallel_case;
static void *parallel(void *opaque)
{
    parallel_case *test=opaque;
    char marker[64]; cm_process_result result;
    cm_process_limits limits={3000,1024,1024};
    const char *args[]={executable,"--child","parallel",marker,NULL};
    snprintf(marker,sizeof(marker),"request-%d",test->number);
    test->ok=cm_process_run(executable,args,NULL,0,&limits,&result) &&
        result.output_size==strlen(marker) && !memcmp(result.output,marker,strlen(marker)) &&
        result.diagnostic_size==0;
    test->pid=result.worker_pid;
    cm_process_clear(&result); return NULL;
}
int main(int argc,char **argv)
{
    unsigned char bytes[32771]; size_t index,before; ssize_t length;
    cm_process_result result; pthread_t threads[8]; parallel_case cases[8];
    cm_process_limits invalid={1000,0,32}; const char *args[]={executable,NULL};
    int fd; char descriptor[32];
    if (argc>=3 && !strcmp(argv[1],"--child")) return child(argv[2],argc>3?argv[3]:"");
    length=readlink("/proc/self/exe",executable,sizeof(executable)-1); NEED(length>0 && (size_t)length<sizeof(executable)-1); executable[length]=0;
    before=fd_count();
    for(index=0;index<sizeof(bytes);++index) bytes[index]=(unsigned char)(index*17);
    result=run("echo",NULL,bytes,sizeof(bytes),3000,sizeof(bytes),128,CM_PROCESS_OK);
    NEED(result.output_size==sizeof(bytes) && !memcmp(result.output,bytes,sizeof(bytes)));
    NEED(result.diagnostic_size==11 && !memcmp(result.diagnostics,"diagnostic\n",11)); cm_process_clear(&result);
    result=run("two-pipes",NULL,NULL,0,3000,163840,163840,CM_PROCESS_OK);
    NEED(result.output_size==163840 && result.diagnostic_size==163840);
    for(index=0;index<163840;index+=4096) NEED(result.output[index]=='O' && result.diagnostics[index]=='E');
    cm_process_clear(&result);
    result=run("two-pipes",NULL,NULL,0,3000,163839,163840,CM_PROCESS_OUTPUT_LIMIT); cm_process_clear(&result);
    result=run("two-pipes",NULL,NULL,0,3000,163840,163839,CM_PROCESS_OUTPUT_LIMIT); cm_process_clear(&result);
    result=run("sleep",NULL,NULL,0,75,64,64,CM_PROCESS_TIMEOUT); cm_process_clear(&result);
    result=run("exit",NULL,NULL,0,3000,64,64,CM_PROCESS_EXIT); NEED(result.exit_code==7); cm_process_clear(&result);
    result=run("signal",NULL,NULL,0,3000,64,64,CM_PROCESS_SIGNAL); NEED(result.signal_number==SIGTERM); cm_process_clear(&result);
    fd=open("/dev/null",O_RDONLY); NEED(fd>=3); snprintf(descriptor,sizeof(descriptor),"%d",fd);
    NEED(!setenv("CMOTIVE_PARENT_CANARY","private",1));
    result=run("isolation",descriptor,NULL,0,3000,64,64,CM_PROCESS_OK);
    NEED(result.output_size==8 && !memcmp(result.output,"isolated",8)); cm_process_clear(&result); NEED(!close(fd));
    fd=fcntl(STDOUT_FILENO,F_DUPFD,23); NEED(fd>=23); snprintf(descriptor,sizeof(descriptor),"%d",fd);
    {
        const char *request_args[]={executable,"--child","request",descriptor,NULL};
        cm_process_limits request_limits={3000,sizeof(bytes),128};
        NEED(cm_process_run_request(executable,request_args,bytes,sizeof(bytes),private_metadata,
                                    sizeof(private_metadata)-1,&request_limits,&result));
        NEED(result.output_size==sizeof(bytes) && !memcmp(result.output,bytes,sizeof(bytes)));
        NEED(result.diagnostic_size==11 && !memcmp(result.diagnostics,"diagnostic\n",11));
        cm_process_clear(&result);
        NEED(!cm_process_run_request(executable,request_args,NULL,0,NULL,0,&request_limits,&result));
        NEED(result.status==CM_PROCESS_INVALID); cm_process_clear(&result);
        NEED(!cm_process_run_request(executable,request_args,NULL,0,private_metadata,65536,&request_limits,&result));
        NEED(result.status==CM_PROCESS_INVALID); cm_process_clear(&result);
    }
    NEED(!close(fd));
    for(index=0;index<8;++index) { cases[index].number=(int)index; cases[index].ok=0; NEED(!pthread_create(&threads[index],NULL,parallel,&cases[index])); }
    for(index=0;index<8;++index) { size_t other; NEED(!pthread_join(threads[index],NULL)); NEED(cases[index].ok); for(other=0;other<index;++other) NEED(cases[index].pid!=cases[other].pid); }
    NEED(!cm_process_run(executable,args,NULL,0,&invalid,&result)); NEED(result.status==CM_PROCESS_INVALID); cm_process_clear(&result);
    invalid.output_bytes=64;
    NEED(!cm_process_run("/no-such-cmotive-interpreter",args,NULL,0,&invalid,&result)); NEED(result.status==CM_PROCESS_SPAWN && result.system_error==ENOENT); cm_process_clear(&result);
    NEED(fd_count()==before);
    printf("PASS: %u isolated request-process checks, eight concurrent invocations\n",checks);
    return 0;
}
