/* CMotive local provider conformance fixture; not an IMAP server or application.
 * Distributed under the project's Boost Software License in LICENSE_1_0.txt.
 */
#define _GNU_SOURCE
#include <curl/curl.h>
#include <dlfcn.h>
#include <link.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { BODY_LIMIT = 8192, HEADER_LIMIT = 32768 };
struct transfer {
    unsigned char body[BODY_LIMIT];
    size_t used, headers;
    int overflow;
};

static int64_t now_ms(void)
{
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void string_json(const char *s)
{
    const unsigned char *p = (const unsigned char *)s;
    putchar('"');
    for(; *p; ++p) {
        if(*p == '"' || *p == '\\') { putchar('\\'); putchar(*p); }
        else if(*p < 32 || *p > 126) printf("\\u%04x", *p);
        else putchar(*p);
    }
    putchar('"');
}

static size_t body_write(char *bytes, size_t unit, size_t count, void *opaque)
{
    struct transfer *t = opaque;
    size_t n;
    if(unit && count > SIZE_MAX / unit) { t->overflow = 1; return 0; }
    n = unit * count;
    if(n > BODY_LIMIT - t->used) { t->overflow = 1; return 0; }
    memcpy(t->body + t->used, bytes, n);
    t->used += n;
    return n;
}

static size_t header_write(char *bytes, size_t unit, size_t count, void *opaque)
{
    struct transfer *t = opaque;
    size_t n;
    (void)bytes;
    if(unit && count > SIZE_MAX / unit) { t->overflow = 1; return 0; }
    n = unit * count;
    if(n > HEADER_LIMIT - t->headers) { t->overflow = 1; return 0; }
    t->headers += n;
    return n;
}

static int loaded_object(struct dl_phdr_info *info, size_t size, void *unused)
{
    (void)size; (void)unused;
    if(info->dlpi_name && *info->dlpi_name) {
        printf("{\"event\":\"loaded_object\",\"path\":");
        string_json(info->dlpi_name);
        puts("}");
    }
    return 0;
}

int main(int argc, char **argv)
{
    CURL *easy = NULL;
    CURLcode code, setup = CURLE_OK, verify_query = CURLE_FAILED_INIT;
    CURLcode connection_query = CURLE_FAILED_INIT;
    struct transfer t = {{0}, 0, 0, 0};
    Dl_info provider;
    char url[128], *end = NULL;
    long port, verify_result = -1;
    curl_off_t connection_id = -1;
    int implicit_tls, sasl_ir;
    int64_t started, transferred, finished;
    size_t i;
    /* Accept only a local ephemeral port, never an arbitrary destination URL. */
    if(argc != 6) return 90;
    port = strtol(argv[1], &end, 10);
    if(!*argv[1] || !end || *end || port < 1 || port > 65535) return 90;
    if(strcmp(argv[3], "default") && strcmp(argv[3], "plain")) return 90;
    if(strcmp(argv[4], "0") && strcmp(argv[4], "1")) return 90;
    if(strcmp(argv[5], "0") && strcmp(argv[5], "1")) return 90;
    sasl_ir = argv[4][0] == '1';
    implicit_tls = argv[5][0] == '1';
    if(snprintf(url, sizeof(url), "%s://127.0.0.1:%ld/INBOX/;UID=7",
                implicit_tls ? "imaps" : "imap", port) >= (int)sizeof(url)) return 90;
    started = now_ms();
    if(started < 0) return 91;
    code = curl_global_init(CURL_GLOBAL_DEFAULT);
    if(code != CURLE_OK) return 92;
    easy = curl_easy_init();
    if(!easy) { curl_global_cleanup(); return 93; }
    printf("{\"event\":\"provider\",\"version\":");
    string_json(curl_version());
    printf(",\"path\":");
    if(dladdr((void *)curl_easy_init, &provider) && provider.dli_fname)
        string_json(provider.dli_fname);
    else string_json("");
    puts("}");
    dl_iterate_phdr(loaded_object, NULL);
    fflush(stdout);
#define SET(option, value) do { \
    setup = curl_easy_setopt(easy, option, value); \
    if(setup != CURLE_OK) goto configured; \
} while(0)
    SET(CURLOPT_URL, url);
    SET(CURLOPT_PROTOCOLS_STR, implicit_tls ? "imaps" : "imap");
    SET(CURLOPT_PROXY, "");
    SET(CURLOPT_NOSIGNAL, 1L);
    SET(CURLOPT_USERNAME, "fixture");
    SET(CURLOPT_PASSWORD, "local-test-password");
    SET(CURLOPT_USE_SSL, (long)CURLUSESSL_ALL);
    SET(CURLOPT_SSL_VERIFYPEER, 1L);
    SET(CURLOPT_SSL_VERIFYHOST, 2L);
    SET(CURLOPT_SSLVERSION, (long)CURL_SSLVERSION_TLSv1_2);
    SET(CURLOPT_CAINFO, argv[2]);
    SET(CURLOPT_SASL_IR, (long)sasl_ir);
    if(!strcmp(argv[3], "plain")) SET(CURLOPT_LOGIN_OPTIONS, "AUTH=PLAIN");
    SET(CURLOPT_TIMEOUT_MS, 2500L);
    SET(CURLOPT_CONNECTTIMEOUT_MS, 1500L);
    SET(CURLOPT_SERVER_RESPONSE_TIMEOUT_MS, 1500L);
    SET(CURLOPT_MAXCONNECTS, 1L);
    SET(CURLOPT_HEADERFUNCTION, header_write);
    SET(CURLOPT_HEADERDATA, &t);
    SET(CURLOPT_WRITEFUNCTION, body_write);
    SET(CURLOPT_WRITEDATA, &t);
configured:
#undef SET
    code = setup == CURLE_OK ? curl_easy_perform(easy) : setup;
    transferred = now_ms();
    verify_query = curl_easy_getinfo(easy, CURLINFO_SSL_VERIFYRESULT, &verify_result);
    connection_query = curl_easy_getinfo(easy, CURLINFO_CONN_ID, &connection_id);
    /* The peer handles LOGOUT promptly. Parent supervision also bounds cleanup;
     * this fixture does not claim that libcurl has a universal cleanup deadline. */
    curl_easy_cleanup(easy);
    curl_global_cleanup();
    finished = now_ms();
    printf("{\"event\":\"result\",\"setup_code\":%d,\"curl_code\":%d,"
           "\"verify_query\":%d,\"ssl_verify_result\":%ld,"
           "\"connection_query\":%d,\"connection_id\":%" CURL_FORMAT_CURL_OFF_T ","
           "\"overflow\":%d,\"header_bytes\":%zu,\"body_hex\":\"",
           (int)setup, (int)code, (int)verify_query, verify_result,
           (int)connection_query, connection_id, t.overflow, t.headers);
    for(i = 0; i < t.used; ++i) printf("%02x", t.body[i]);
    printf("\",\"transfer_ms\":%lld,\"cleanup_ms\":%lld,\"total_ms\":%lld}\n",
           (long long)(transferred - started), (long long)(finished - transferred),
           (long long)(finished - started));
    return setup == CURLE_OK && transferred >= started && finished >= transferred ? 0 : 94;
}
