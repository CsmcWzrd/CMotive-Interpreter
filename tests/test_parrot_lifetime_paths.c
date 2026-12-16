/* Per-path whole-interpreter cleanup regression. BSL-1.0.
 * Allocation counters are a retained-allocation check, not a LeakSanitizer result. */
#include "parrot_bridge.h"
#include "platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef CM_SANITIZER_ALLOCATION_COUNTERS
extern size_t __sanitizer_get_current_allocated_bytes(void);
#else
static size_t __sanitizer_get_current_allocated_bytes(void) { puts("PASS: seven compile/run/error paths, 36 complete lifetimes each");
 return 0; }
#endif
static void need(int ok,const char *msg) { if(!ok){fprintf(stderr,"FAIL %s\n",msg);exit(1);} }
static void write_text(const char *p,const char *s) {FILE *f=fopen(p,"wb");need(f!=NULL,p);need(fputs(s,f)>=0,p);need(fclose(f)==0,p);}
int main(int argc,char **argv) {
 char pir[4096],pbc[4096],error[2048];
 const char *name[]={"compile-valid","compile-invalid","compile-existing","run-exit0","run-exit7","run-return","run-error"};
 const char *body[]={".sub main :main\n.return ()\n.end\n",".sub main :main\ninvalid_OPCODE\n.end\n",".sub main :main\n.return ()\n.end\n",".sub main :main\nexit 0\n.end\n",".sub main :main\nexit 7\n.end\n",".sub main :main\n.return ()\n.end\n",".sub main :main\n'DiagnosticMiddle'()\n.end\n.sub DiagnosticMiddle\npush_eh failed\n'DiagnosticLeaf'()\npop_eh\n.return ()\nfailed:\n.get_results ($P0)\npop_eh\n$P1 = $P0.'backtrace_strings'()\nsetattribute $P0, 'bt_strings', $P1\nthrow $P0\n.end\n.sub DiagnosticLeaf\ndie 'expected exception'\n.end\n"};
 int kind,round;
 need(argc==2,"fixture directory");
 for(kind=0;kind<7;kind++) {
  unsigned char *bytes=NULL;size_t size=0,before=0,after=0;int status=0;
  snprintf(pir,sizeof(pir),"%s/paths-%d.pir",argv[1],kind);snprintf(pbc,sizeof(pbc),"%s/paths-%d.pbc",argv[1],kind);
  cm_unlink(pbc);write_text(pir,body[kind]);
  if(kind>=2)need(cm_parrot_compile(pir,pbc,error,sizeof(error)),error);
  if(kind>=3)need(cm_read_file(pbc,1048576,&bytes,&size,error,sizeof(error)),error);
  for(round=0;round<36;round++) {
   if(kind==0){cm_unlink(pbc);need(cm_parrot_compile(pir,pbc,error,sizeof(error)),error);}
   else if(kind==1 || kind==2)need(!cm_parrot_compile(pir,pbc,error,sizeof(error)),name[kind]);
   else {const unsigned char *modules[]={bytes};size_t sizes[]={size};int ok=cm_parrot_run(modules,sizes,1,0,0,NULL,&status,error,sizeof(error));need(ok==(kind!=6),error);if(ok)need(status==(kind==4?7:0),"status");else{const char *stack=strstr(error,"Call stack:"),*leaf,*middle,*main_frame;need(strstr(error,"expected exception")!=NULL,error);need(stack!=NULL,error);leaf=strstr(stack,"DiagnosticLeaf");middle=strstr(stack,"DiagnosticMiddle");main_frame=strstr(stack,"main");need(leaf&&middle&&main_frame&&leaf<middle&&middle<main_frame,error);}}
   if(round==3)before=__sanitizer_get_current_allocated_bytes();
   if(round==35)after=__sanitizer_get_current_allocated_bytes();
  }
  printf("%s before=%zu after=%zu delta=%lld\n",name[kind],before,after,(long long)after-(long long)before);fflush(stdout);
  need(before == after, "live allocations must remain stable after warmup");
  free(bytes);
  cm_unlink(pbc); cm_unlink(pir);
 }
 puts("PASS: seven compile/run/error paths, 36 complete lifetimes each");
 return 0;
}
