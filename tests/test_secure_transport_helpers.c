/* Secure transport portability and deadline helper component checks.
 * Boost Software License 1.0. */
#define _POSIX_C_SOURCE 200809L
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE 1
#endif
#include "tls_quic_internal.h"
#include <stdio.h>
static unsigned checks;
#define CHECK(c) do { ++checks; if (!(c)) { fprintf(stderr,"secure helper check failed at %d: %s, errno=%d\n",__LINE__,#c,errno); return 1; } } while(0)
int main(void) {
    int pair[2],sz,signal_number; int64_t now,deadline;
    sigset_t blocked,old,pending;
    cm_sec_sigpipe_guard guard;
    char byte='a';
    CHECK(cm_sec_remaining_at(20,5)==15);
    CHECK(cm_sec_remaining_at(INT64_MAX,0)==INT64_MAX);
    errno=0;CHECK(cm_sec_remaining_at(INT64_MAX,-1)==-1&&errno==EIO);
    errno=EACCES;CHECK(cm_sec_remaining_at(INT64_MAX,-1)==-1&&errno==EACCES);
    errno=0;CHECK(cm_sec_remaining_at(20,20)==0&&errno==ETIMEDOUT);
    errno=0;CHECK(cm_sec_remaining_at(-1,0)==0&&errno==ETIMEDOUT);
    now=cm_sec_now_ms();CHECK(now>=0&&now<INT64_MAX-1000);
    deadline=now+1000;CHECK(cm_sec_remaining(deadline)>0);
    CHECK(socketpair(AF_UNIX,SOCK_STREAM,0,pair)==0);
    CHECK(cm_sec_prepare_fd(pair[0]));
    CHECK((fcntl(pair[0],F_GETFL,0)&O_NONBLOCK)!=0);
    CHECK((fcntl(pair[0],F_GETFD,0)&FD_CLOEXEC)!=0);
    CHECK(!cm_sec_prepare_fd(-1)&&errno==EBADF);
    CHECK(close(pair[1])==0);
    sigemptyset(&blocked);sigaddset(&blocked,SIGPIPE);
    CHECK(pthread_sigmask(SIG_BLOCK,&blocked,&old)==0);
    /* Preserve already-pending SIGPIPE and the caller's mask. */
    CHECK(raise(SIGPIPE)==0);
    CHECK(sigpending(&pending)==0&&sigismember(&pending,SIGPIPE)==1);
    CHECK(cm_sec_sigpipe_begin(&guard));
    errno=0;sz=(int)write(pair[0],&byte,1);CHECK(sz==-1&&errno==EPIPE);
    cm_sec_sigpipe_end(&guard);
    CHECK(sigpending(&pending)==0&&sigismember(&pending,SIGPIPE)==1);
    CHECK(sigwait(&blocked,&signal_number)==0&&signal_number==SIGPIPE);
    CHECK(pthread_sigmask(SIG_SETMASK,&old,NULL)==0);
    /* A newly generated socket SIGPIPE must not escape the guard. */
    CHECK(cm_sec_sigpipe_begin(&guard));
    errno=0;sz=(int)write(pair[0],&byte,1);CHECK(sz==-1&&errno==EPIPE);
    cm_sec_sigpipe_end(&guard);
    CHECK(sigpending(&pending)==0&&sigismember(&pending,SIGPIPE)==0);
    CHECK(close(pair[0])==0);
    printf("secure transport helpers: %u checks passed\n",checks);
    return 0;
}
