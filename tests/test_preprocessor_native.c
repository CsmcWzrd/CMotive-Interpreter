/* Bounded parser stress suitable for ASan/UBSan; no untrusted VM execution. */
#include "preprocess.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned checked;
static int preprocess(const char *source) {
    char error[512];CmPpFile file={0};CmPp *pp=cm_pp_create(error,sizeof error);
    size_t size=strlen(source),pos=0;unsigned line=2;int status=0;
    if(!pp)return 0;
    while(pos<size){
        size_t used=0;unsigned physical=0;char *logical=NULL,*text=NULL;int action=0;
        status=cm_pp_logical(pp,&file,"mutation.CMOT",line,source+pos,size-pos,&used,&physical,&logical);
        if(status)break;
        if(!used||used>size-pos||!physical){free(logical);fprintf(stderr,"invalid scanner advance\n");abort();}
        status=cm_pp_line(pp,&file,"mutation.CMOT",line,logical,strlen(logical),&action,&text);
        free(logical);free(text);if(status)break;pos+=used;line+=physical;
    }
    if(!status)status=cm_pp_end(pp,&file,"mutation.CMOT");
    cm_pp_destroy(pp);checked++;return status==0;
}
int main(void) {
    static const char *const seeds[]={
        "Replace X 12;\nPlugswitch\nPlugcase DEFINED: (X>=10)&&(X<=100)\nReturn X;\nPlugdefault\nReturn 9;\nPlugend\n",
        "#define INC(x) ((x)+1)\n#if defined(INC) && (1 || 1/0)\nReturn INC(INC(40));\n#endif\n",
        "#define X 42\nPrintln(Contains { X /{escaped/} {nested} //// \\\n#include \"raw.HMOT\"\n/* raw */ });\nReturn X;\n",
        "/* Contains {\n*/\nPrint(\"quoted \\\" // /*\"); // Contains {\nReturn 0;\n",
        "#ifndef GUARD\n#define GUARD\n#pragma once\n#include \"example.HMOT\"\nPlugin example::Tools;\n#endif\n",
        "#define X(a,b,c) ((a)+(b)+(c))\nReturn X(1,(2+3),X(4,5,6));\n"
    };
    static const char alphabet[]="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_#{}[]():;,+-*/%?!~&|^<>='\"\\ \t\n";
    uint32_t random=UINT32_C(0x72d8a00f);char input[2048];size_t i,j;
    for(i=0;i<sizeof(seeds)/sizeof(seeds[0]);i++)if(!preprocess(seeds[i])){
        fprintf(stderr,"valid seed %zu failed\n",i);return 1;
    }
    for(i=0;i<4096;i++){
        const char *seed=seeds[i%(sizeof(seeds)/sizeof(seeds[0]))];size_t n=strlen(seed);
        memcpy(input,seed,n+1);
        for(j=0;j<1+i%13;j++){
            random=random*UINT32_C(1664525)+UINT32_C(1013904223);
            size_t at=random%(n+1);
            random=random*UINT32_C(1664525)+UINT32_C(1013904223);
            if(at==n&&n+1<sizeof(input)){input[n++]=alphabet[random%(sizeof(alphabet)-1)];input[n]=0;}
            else if(at<n)input[at]=alphabet[random%(sizeof(alphabet)-1)];
        }
        (void)preprocess(input);
    }
    if(preprocess("Print(Contains {unterminated\n")||preprocess("#if 1/0\nX\n#endif\n")||
       preprocess("#define A B\n#define B A\nA\n"))return 1;
    printf("preprocessor native boundary stress: %u cases passed\n",checked);return 0;
}
