/* Verify the versions and capabilities of the compiled native dependency set.
 * This probe does not open a network connection. */
#include <stdio.h>
#include <string.h>
#include <curl/curl.h>
#include <openssl/ssl.h>
#include <openssl/crypto.h>
#include <libssh/libssh.h>
#include <nghttp2/nghttp2.h>
#include <nghttp3/nghttp3.h>
#include <ngtcp2/ngtcp2.h>
#include <net-snmp/net-snmp-config.h>
#include <net-snmp/net-snmp-includes.h>
#include <zlib.h>
#include <sqlite3.h>

int main(void) {
    const curl_version_info_data *curl_info;
    const char * const *protocol;
    SSL_CTX *quic_context;
    int failed;
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) {
        fputs("curl global initialization failed\n", stderr);
        return 1;
    }
    curl_info = curl_version_info(CURLVERSION_NOW);
    printf("curl=%s\n", curl_info->version);
    printf("curl_tls=%s\n", curl_info->ssl_version);
    printf("curl_http2=%d\n", !!(curl_info->features & CURL_VERSION_HTTP2));
    printf("curl_http3=%d\n", !!(curl_info->features & CURL_VERSION_HTTP3));
    printf("curl_protocols=");
    for (protocol = curl_info->protocols; *protocol; ++protocol) {
        printf("%s%s", protocol == curl_info->protocols ? "" : ",", *protocol);
    }
    putchar('\n');
    printf("openssl_compiled=%s\n", OPENSSL_VERSION_TEXT);
    printf("openssl_loaded=%s\n", OpenSSL_version(OPENSSL_VERSION));
    printf("libssh=%s\n", ssh_version(0));
    printf("nghttp2=%s\n", nghttp2_version(0)->version_str);
    printf("nghttp3=%s\n", nghttp3_version(0)->version_str);
    printf("ngtcp2=%s\n", ngtcp2_version(0)->version_str);
    printf("net_snmp=%s\n", netsnmp_get_version());
    printf("zlib=%s\n", zlibVersion());
    printf("sqlite_compiled=%s\n", SQLITE_VERSION);
    printf("sqlite_loaded=%s\n", sqlite3_libversion());
    printf("sqlite_source_id=%s\n", sqlite3_sourceid());
    printf("sqlite_threadsafe=%d\n", sqlite3_threadsafe());
    printf("sqlite_omit_load_extension=%d\n", sqlite3_compileoption_used("OMIT_LOAD_EXTENSION"));
    quic_context = SSL_CTX_new(OSSL_QUIC_client_method());
    printf("openssl_quic_context=%s\n", quic_context ? "available" : "unavailable");
    failed = !quic_context || strcmp(OPENSSL_VERSION_TEXT, OpenSSL_version(OPENSSL_VERSION)) != 0
        || !(curl_info->features & CURL_VERSION_HTTP2)
        || !(curl_info->features & CURL_VERSION_HTTP3)
        || strcmp(SQLITE_VERSION, "3.55.0") != 0
        || strcmp(SQLITE_VERSION, sqlite3_libversion()) != 0
        || strcmp(SQLITE_SOURCE_ID, sqlite3_sourceid()) != 0
        || sqlite3_threadsafe() != 1
        || !sqlite3_compileoption_used("OMIT_LOAD_EXTENSION");
    SSL_CTX_free(quic_context);
    curl_global_cleanup();
    return failed;
}
