/* Native codec boundary tests. Payloads are synthetic PBC headers, never run. */
#define _POSIX_C_SOURCE 200809L
#include "exz.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static unsigned checks;
#define CHECK(e) do { checks++; if(!(e)) { fprintf(stderr,"FAIL %s:%d: %s\n",__FILE__,__LINE__,#e); return 1; } } while(0)
static void header(unsigned char *p,size_t n) {
    size_t i;
    for(i=0;i<n;i++) p[i]=(unsigned char)((i*73+19)%251);
    memcpy(p,"\376PBC\r\n\032\n",8);
    p[8]=8; p[9]=0; p[10]=0; p[11]=8; p[12]=2; p[13]=0; p[14]=13; p[15]=1; p[16]=0; p[17]=0;
}
int main(void) {
    static const size_t lengths[]={18,31,32,63,64,65,255,4095,4096,4097,8191,8192,8193,65536,1000000};
    char err[256],hex[65]; unsigned char *data,*compressed,*again,*mut; size_t i,j,sz,sz2;
    CmExzArchive a,b; CmExzEntry es[2];
    exz_sha256_hex("",0,hex); CHECK(!strcmp(hex,"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"));
    exz_sha256_hex("abc",3,hex); CHECK(!strcmp(hex,"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"));
    data=(unsigned char *)malloc(1000000); CHECK(data!=NULL); memset(data,'a',1000000);
    exz_sha256_hex(data,1000000,hex); CHECK(!strcmp(hex,"cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0"));
    a.kind=CM_EXZ_EXECUTABLE; a.count=2; a.entries=es;
    es[0].name="z.EXZCMOT"; es[0].data=data; es[0].interface_text="interface 2\nmain I32\n";
    es[1].name="a.LIBCMOT"; es[1].data=data; es[1].interface_text="utf8 \342\202\254 \360\237\230\200\n";
    for(i=0;i<sizeof(lengths)/sizeof(lengths[0]);i++) {
        header(data,lengths[i]); es[0].size=es[1].size=lengths[i];
        CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))==0); CHECK(sz%4096==0);
        CHECK(exz_decode(compressed,sz,&b,err,sizeof(err))==0); CHECK(b.count==2 && b.kind==CM_EXZ_EXECUTABLE);
        CHECK(!strcmp(b.entries[0].name,"a.LIBCMOT")); CHECK(b.entries[0].size==lengths[i]); CHECK(!memcmp(data,b.entries[0].data,lengths[i]));
        CHECK(!strcmp(b.entries[0].interface_text,es[1].interface_text)); CHECK(exz_require_executable(&b,err,sizeof(err))==0);
        CHECK(exz_encode(&b,&again,&sz2,err,sizeof(err))==0); CHECK(sz==sz2&&!memcmp(compressed,again,sz));
        exz_free(&b); CHECK(b.entries==NULL&&b.count==0); free(again); free(compressed);
    }
    es[0].size=es[1].size=4097; header(data,4097);
    CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))==0);
    mut=(unsigned char *)malloc(sz+4096); CHECK(mut!=NULL);
    for(i=0;i<sz;i+=17) {
        memcpy(mut,compressed,sz); mut[i]^=(unsigned char)(1u<<(i%8));
        CHECK(exz_decode(mut,sz,&b,err,sizeof(err))<0); CHECK(b.entries==NULL);
    }
    for(i=0;i<sz;i++) {
        CHECK(exz_decode(compressed,i,&b,err,sizeof(err))<0); CHECK(b.count==0);
    }
    memcpy(mut,compressed,sz); memset(mut+sz,0,4096); CHECK(exz_decode(mut,sz+4096,&b,err,sizeof(err))<0);
    free(compressed); free(mut);
    es[0].name="b.LIBCMOT"; a.kind=CM_EXZ_LIBRARY;
    CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))==0); CHECK(exz_decode(compressed,sz,&b,err,sizeof(err))==0);
    CHECK(exz_require_executable(&b,err,sizeof(err))<0); CHECK(strstr(err,"WARNING")!=NULL); exz_free(&b); free(compressed);
    es[0].name="a.LIBCMOT"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[0].name="../escape.LIBCMOT"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[0].name="x\\escape.LIBCMOT"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[0].name="bad.libcmot"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[0].name="a.EXZCMOT"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    a.kind=CM_EXZ_EXECUTABLE; es[1].name="b.EXZCMOT"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[1].name="a.LIBCMOT";
    for(j=0;j<18;j++) {
        unsigned char saved=data[j];
        if(j==13) continue;
        data[j]=0x7f; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0); data[j]=saved;
    }
    es[0].interface_text="\300\200"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[0].interface_text="\355\240\200"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[0].interface_text="\364\220\200\200"; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    es[0].interface_text=NULL; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))==0);
    CHECK(exz_decode(compressed,sz,&b,err,sizeof(err))==0); exz_free(&b); free(compressed);
    es[0].size=CM_EXZ_MAX_RAW+1; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    a.count=CM_EXZ_MAX_ENTRIES+1; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    a.count=0; CHECK(exz_encode(&a,&compressed,&sz,err,sizeof(err))<0);
    free(data);
    printf("EXZ native tests: %u checks passed\n",checks); return 0;
}
