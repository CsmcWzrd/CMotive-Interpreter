/* Private provider build/relocation probe. Boost Software License 1.0.
 * UNEXECUTED candidate: printed versions must come from the loaded providers.
 * This process owns ICU initialization; it is not an embedding initialization API.
 */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <libxml/parser.h>
#include <libxml/tree.h>
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>
#include <unicode/uchar.h>
#include <unicode/uclean.h>
#include <unicode/udata.h>
#include <unicode/uloc.h>
#include <unicode/icudataver.h>
#include <unicode/unorm2.h>
#include <unicode/ustring.h>
#include <unicode/uversion.h>

#if LIBXML_VERSION != 21504 || PCRE2_MAJOR != 10 || PCRE2_MINOR != 49
#error "The backend probe requires the pinned XML and PCRE2 headers"
#endif
#if U_ICU_VERSION_MAJOR_NUM != 79 || U_ICU_VERSION_MINOR_NUM != 1
#error "The backend probe requires the pinned ICU79.1 headers"
#endif

static int failure(const char *what) {
    fprintf(stderr,"backend feature probe failed: %s\n",what);
    return 1;
}
static int version_text(const char *text) {
    size_t i,n=strlen(text);
    if(!n||n>31||text[0]<'0'||text[0]>'9')return 0;
    for(i=0;i<n;i++)if((text[i]<'0'||text[i]>'9')&&text[i]!='.')return 0;
    return 1;
}

int main(void) {
    static const char document[]="<root answer='42'>ok</root>";
    static const PCRE2_UCHAR expression[]="(a)?(b)";
    xmlDocPtr doc=NULL;
    xmlNodePtr root;
    pcre2_code *code=NULL;
    pcre2_match_data *match=NULL;
    PCRE2_SIZE offset=0,*ovector;
    PCRE2_UCHAR regex_version[128]={0},regex_unicode[64]={0};
    uint32_t unicode=0,jit=0,never_c=0,newline=0,bsr=0;
    int error=0,matched;
    char *space;
    UErrorCode status=U_ZERO_ERROR;
    UVersionInfo icu_version,unicode_version,data_version;
    char icu_text[U_MAX_VERSION_STRING_LENGTH],unicode_text[U_MAX_VERSION_STRING_LENGTH],data_text[U_MAX_VERSION_STRING_LENGTH];
    const UNormalizer2 *normalizers[4];
    const UChar decomposed[]={0x0065,0x0301},composed[]={0x00e9},compatibility[]={0xfb03},sharp_s[]={0x00df},capital_i[]={0x0049};
    UChar output[16];
    int32_t count,parsed;
    char converted[256],locale[256];
    unsigned i;

    if(!xmlParserVersion||strcmp(xmlParserVersion,"21504")||
       !xmlHasFeature(XML_WITH_THREAD)||!xmlHasFeature(XML_WITH_PUSH)||!xmlHasFeature(XML_WITH_READER)||
       xmlHasFeature(XML_WITH_CATALOG)||xmlHasFeature(XML_WITH_ICONV)||xmlHasFeature(XML_WITH_ICU)||
       xmlHasFeature(XML_WITH_MODULES)||xmlHasFeature(XML_WITH_ZLIB)||xmlHasFeature(XML_WITH_XINCLUDE))
        return failure("XML version or required feature profile");
    doc=xmlReadMemory(document,(int)(sizeof(document)-1),NULL,"UTF-8",XML_PARSE_NONET|XML_PARSE_NO_XXE|XML_PARSE_NO_SYS_CATALOG);
    if(!doc)return failure("XML parser availability");
    root=xmlDocGetRootElement(doc);
    if(!root||xmlStrcmp(root->name,(const xmlChar *)"root")){
        xmlFreeDoc(doc);return failure("XML parser result");
    }
    xmlFreeDoc(doc);

    if(pcre2_config(PCRE2_CONFIG_VERSION,regex_version)<=0||
       pcre2_config(PCRE2_CONFIG_UNICODE_VERSION,regex_unicode)<=0||
       pcre2_config(PCRE2_CONFIG_UNICODE,&unicode)||pcre2_config(PCRE2_CONFIG_JIT,&jit)||
       pcre2_config(PCRE2_CONFIG_NEVER_BACKSLASH_C,&never_c)||
       pcre2_config(PCRE2_CONFIG_NEWLINE,&newline)||pcre2_config(PCRE2_CONFIG_BSR,&bsr))
        return failure("PCRE2 configuration query");
    space=strchr((char *)regex_version,' ');if(space)*space=0;
    if(strcmp((char *)regex_version,"10.49")||strcmp((char *)regex_unicode,"17.0.0")||
       unicode!=1||jit!=0||never_c!=1||newline!=PCRE2_NEWLINE_LF||bsr!=PCRE2_BSR_UNICODE)
        return failure("PCRE2 version or required feature profile");
    code=pcre2_compile(expression,sizeof(expression)-1,PCRE2_UTF|PCRE2_UCP,&error,&offset,NULL);
    if(!code)return failure("PCRE2 compile");
    match=pcre2_match_data_create_from_pattern(code,NULL);
    if(!match){pcre2_code_free(code);return failure("PCRE2 match allocation");}
    matched=pcre2_match(code,(PCRE2_SPTR)"b",1,0,0,match,NULL);
    ovector=pcre2_get_ovector_pointer(match);
    if(matched!=3||!ovector||ovector[0]!=0||ovector[1]!=1||
       ovector[2]!=PCRE2_UNSET||ovector[3]!=PCRE2_UNSET||ovector[4]!=0||ovector[5]!=1){
        pcre2_match_data_free(match);pcre2_code_free(code);return failure("PCRE2 capture semantics");
    }
    pcre2_match_data_free(match);pcre2_code_free(code);

    /* This must precede every ICU data-using operation in this fresh process. */
    udata_setFileAccess(UDATA_NO_FILES,&status);
    if(status!=U_ZERO_ERROR)return failure("ICU no-files initialization");
    status=U_ZERO_ERROR;
    u_init(&status);
    if(status!=U_ZERO_ERROR)return failure("ICU real-data initialization");
    u_getVersion(icu_version);u_getUnicodeVersion(unicode_version);
    status=U_ZERO_ERROR;
    u_getDataVersion(data_version,&status);
    if(status!=U_ZERO_ERROR)return failure("ICU observed data version");
    u_versionToString(icu_version,icu_text);u_versionToString(unicode_version,unicode_text);
    u_versionToString(data_version,data_text);
    if(strcmp(icu_text,"79.1")||strcmp(unicode_text,"18.0")||strcmp(unicode_text,U_UNICODE_VERSION)||
       !version_text(icu_text)||!version_text(unicode_text)||!version_text(data_text))
        return failure("ICU library/Unicode versions or invalid observed data version");
    for(i=0;i<4;i++){
        const UChar *input=i==0?decomposed:i==1?composed:compatibility;
        status=U_ZERO_ERROR;
        normalizers[i]=i==0?unorm2_getNFCInstance(&status):i==1?unorm2_getNFDInstance(&status):
                       i==2?unorm2_getNFKCInstance(&status):unorm2_getNFKDInstance(&status);
        if(status!=U_ZERO_ERROR||!normalizers[i])return failure("ICU normalization data");
        status=U_ZERO_ERROR;
        count=unorm2_normalize(normalizers[i],input,i==0?2:1,output,16,&status);
        if(status!=U_ZERO_ERROR||(i==0?(count!=1||output[0]!=0x00e9):
           i==1?(count!=2||output[0]!=0x0065||output[1]!=0x0301):
                (count!=3||output[0]!=0x0066||output[1]!=0x0066||output[2]!=0x0069)))
            return failure("ICU normalization result");
    }
    status=U_ZERO_ERROR;
    count=u_strFoldCase(output,16,sharp_s,1,U_FOLD_CASE_DEFAULT,&status);
    if(status!=U_ZERO_ERROR||count!=2||output[0]!=0x0073||output[1]!=0x0073)
        return failure("ICU case folding result");
    memset(converted,0xa5,sizeof(converted));status=U_ZERO_ERROR;parsed=-1;
    count=uloc_forLanguageTag("en-u-ca-gregory",converted,sizeof(converted),&parsed,&status);
    if(status!=U_ZERO_ERROR||parsed!=(int32_t)(sizeof("en-u-ca-gregory")-1u)||count<=0||count>=(int32_t)sizeof(converted)||
       converted[count]!=0||strcmp(converted,"en@calendar=gregorian"))
        return failure("ICU keyTypeData mapping");
    memset(converted,0xa5,sizeof(converted));status=U_ZERO_ERROR;parsed=-1;
    count=uloc_forLanguageTag("tr-u-ca-gregory",converted,sizeof(converted),&parsed,&status);
    if(status!=U_ZERO_ERROR||parsed!=(int32_t)(sizeof("tr-u-ca-gregory")-1u)||count<=0||count>=(int32_t)sizeof(converted)||converted[count]!=0)
        return failure("ICU explicit language tag");
    memset(locale,0xa5,sizeof(locale));status=U_ZERO_ERROR;
    count=uloc_getBaseName(converted,locale,sizeof(locale),&status);
    if(status!=U_ZERO_ERROR||count!=2||locale[count]!=0||strcmp(locale,"tr"))
        return failure("ICU locale base-name composition");
    status=U_ZERO_ERROR;count=u_strToLower(output,16,capital_i,1,locale,&status);
    if(status!=U_ZERO_ERROR||count!=1||output[0]!=0x0131)
        return failure("ICU explicit-locale casing");

    printf("{\"format\":1,\"status\":\"PASS\",\"libxml2\":{\"version\":\"%s\",\"encoded_version\":\"%s\",\"required_features\":true},"
           "\"pcre2\":{\"version\":\"%s\",\"unicode_version\":\"%s\",\"unicode\":1,\"jit\":0,\"never_backslash_c\":1,\"newline\":2,\"bsr\":1,\"captures\":true},"
           "\"icu\":{\"version\":\"%s\",\"unicode_version\":\"%s\",\"data_version\":\"%s\",\"no_files\":true,\"normalization_and_fold\":true,\"locale_data_and_casing\":true}}\n",
           LIBXML_DOTTED_VERSION,xmlParserVersion,(char *)regex_version,(char *)regex_unicode,
           icu_text,unicode_text,data_text);
    return 0;
}
