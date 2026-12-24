#include <limits.h>
#include <stdio.h>
#include <string.h>

#include <openssl/core_names.h>
#include <openssl/crypto.h>
#include <openssl/encoder.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/params.h>
#include <openssl/provider.h>
#include <openssl/ssl.h>
#include <openssl/x509.h>

/* Test-only symbol alias: exercise the deprecated reference implementation
 * without suppressing compiler diagnostics for deprecated declarations. */
extern int test_only_SSL_use_RSAPrivateKey_ASN1(SSL *ssl,
                                                const unsigned char *d,
                                                long len)
    __asm__("SSL_use_RSAPrivateKey_ASN1");

#define C(x) do { if (!(x)) { fprintf(stderr, "FAIL: %s\\n", #x); goto out; } } while (0)

static int test_rsa_asn1_mapping(void)
{
    EVP_PKEY_CTX *kg = NULL;
    EVP_PKEY *rsa = NULL, *legacy_decoded = NULL;
    OSSL_ENCODER_CTX *encoder = NULL;
    unsigned char *der = NULL;
    const unsigned char *cursor;
    size_t der_len = 0;
    unsigned int bits = 2048;
    OSSL_PARAM params[2];
    SSL_CTX *ctx = NULL;
    SSL *generic_ssl = NULL, *legacy_ssl = NULL, *legacy_generic_ssl = NULL;
    OSSL_LIB_CTX *legacy_libctx = NULL;
    OSSL_PROVIDER *null_provider = NULL;
    EVP_PKEY *generic_key, *legacy_key;
    int old_ret, new_bad, old_bad, ok = 0;
    unsigned long new_error, old_error;

    kg = EVP_PKEY_CTX_new_from_name(NULL, "RSA", "provider=default");
    C(kg != NULL && EVP_PKEY_keygen_init(kg) > 0);
    params[0] = OSSL_PARAM_construct_uint(OSSL_PKEY_PARAM_RSA_BITS, &bits);
    params[1] = OSSL_PARAM_construct_end();
    C(EVP_PKEY_CTX_set_params(kg, params) > 0);
    C(EVP_PKEY_generate(kg, &rsa) > 0 && rsa != NULL);

    encoder = OSSL_ENCODER_CTX_new_for_pkey(rsa, EVP_PKEY_KEYPAIR,
                                             "DER", "type-specific",
                                             "provider=default");
    C(encoder != NULL && OSSL_ENCODER_to_data(encoder, &der, &der_len) > 0);
    C(der != NULL && der_len > 8 && der_len <= (size_t)LONG_MAX);

    /* Provider-decoder path: compare the generic API with the deprecated
     * RSA-specific reference API. Warning suppression is local to this
     * test-only reference call; production sources retain -Werror. */
    ctx = SSL_CTX_new(TLS_method());
    C(ctx != NULL);
    generic_ssl = SSL_new(ctx);
    legacy_ssl = SSL_new(ctx);
    C(generic_ssl != NULL && legacy_ssl != NULL);
    C(SSL_use_PrivateKey_ASN1(EVP_PKEY_RSA, generic_ssl, der,
                              (long)der_len) == 1);
old_ret = test_only_SSL_use_RSAPrivateKey_ASN1(legacy_ssl, der, (long)der_len);
    C(old_ret == 1);
    generic_key = SSL_get_privatekey(generic_ssl);
    legacy_key = SSL_get_privatekey(legacy_ssl);
    C(generic_key != NULL && legacy_key != NULL);
    C(EVP_PKEY_eq(generic_key, legacy_key) == 1);
    C(EVP_PKEY_get_bits(generic_key) == 2048 &&
      EVP_PKEY_get_bits(legacy_key) == 2048);

    /* Force the generic decoder's legacy fallback by loading only the null
     * provider in a separate library context. Then install that legacy key
     * through SSL_use_PrivateKey and compare it with the old RSA wrapper. */
    legacy_libctx = OSSL_LIB_CTX_new();
    C(legacy_libctx != NULL);
    null_provider = OSSL_PROVIDER_load(legacy_libctx, "null");
    C(null_provider != NULL);
    cursor = der;
    legacy_decoded = d2i_PrivateKey_ex(EVP_PKEY_RSA, NULL, &cursor,
                                      (long)der_len, legacy_libctx, NULL);
    C(legacy_decoded != NULL && cursor == der + der_len);
    legacy_generic_ssl = SSL_new(ctx);
    C(legacy_generic_ssl != NULL);
    C(SSL_use_PrivateKey(legacy_generic_ssl, legacy_decoded) == 1);
    legacy_key = SSL_get_privatekey(legacy_generic_ssl);
    C(legacy_key != NULL && EVP_PKEY_eq(legacy_decoded, legacy_key) == 1);
    C(EVP_PKEY_eq(legacy_key, SSL_get_privatekey(legacy_ssl)) == 1);

    /* Both APIs must reject truncated DER and leave an error on the queue. */
    ERR_clear_error();
    new_bad = SSL_use_PrivateKey_ASN1(EVP_PKEY_RSA, generic_ssl, der,
                                      (long)der_len - 1);
    new_error = ERR_peek_last_error();
    ERR_clear_error();
old_bad = test_only_SSL_use_RSAPrivateKey_ASN1(legacy_ssl, der,
                                                   (long)der_len - 1);
    old_error = ERR_peek_last_error();
    C(new_bad == 0 && old_bad == 0 && new_error != 0 && old_error != 0);

    ERR_clear_error();
    new_bad = SSL_use_PrivateKey_ASN1(EVP_PKEY_RSA, generic_ssl, NULL, 0);
    new_error = ERR_peek_last_error();
    ERR_clear_error();
    old_bad = test_only_SSL_use_RSAPrivateKey_ASN1(legacy_ssl, NULL, 0);
    old_error = ERR_peek_last_error();
    C(new_bad == 0 && old_bad == 0 && new_error != 0 && old_error != 0);
    puts("PASS: RSA PKCS#1 DER provider decode, legacy decoder fallback, key installation, and NULL/truncated-input failures.");
    ok = 1;
out:
    ERR_clear_error();
    SSL_free(generic_ssl);
    SSL_free(legacy_ssl);
    SSL_free(legacy_generic_ssl);
    SSL_CTX_free(ctx);
    if (null_provider != NULL)
        OSSL_PROVIDER_unload(null_provider);
    OSSL_LIB_CTX_free(legacy_libctx);
    OSSL_ENCODER_CTX_free(encoder);
    OPENSSL_free(der);
    EVP_PKEY_free(legacy_decoded);
    EVP_PKEY_free(rsa);
    EVP_PKEY_CTX_free(kg);
    return ok;
}


static EVP_PKEY *make_p384_key(void)
{
    EVP_PKEY_CTX *ctx = NULL;
    EVP_PKEY *key = NULL;
    char group[] = "secp384r1";
    OSSL_PARAM params[2];

    ctx = EVP_PKEY_CTX_new_from_name(NULL, "EC", "provider=default");
    if (ctx == NULL || EVP_PKEY_keygen_init(ctx) <= 0)
        goto out;
    params[0] = OSSL_PARAM_construct_utf8_string(OSSL_PKEY_PARAM_GROUP_NAME,
                                                  group, 0);
    params[1] = OSSL_PARAM_construct_end();
    if (EVP_PKEY_CTX_set_params(ctx, params) <= 0 ||
        EVP_PKEY_generate(ctx, &key) <= 0) {
        EVP_PKEY_free(key);
        key = NULL;
    }
out:
    EVP_PKEY_CTX_free(ctx);
    return key;
}

static X509 *make_p384_certificate(EVP_PKEY *key)
{
    X509 *cert = X509_new();

    if (cert == NULL ||
        X509_set_version(cert, 2) != 1 ||
        ASN1_INTEGER_set(X509_get_serialNumber(cert), 1) != 1 ||
        X509_gmtime_adj(X509_getm_notBefore(cert), 0) == NULL ||
        X509_gmtime_adj(X509_getm_notAfter(cert), 3600) == NULL ||
        X509_set_pubkey(cert, key) != 1 ||
        X509_sign(cert, key, EVP_sha384()) <= 0) {
        X509_free(cert);
        return NULL;
    }
    return cert;
}

/* Return 1 for a completed handshake, 0 for a protocol-level fatal alert,
 * and -1 if the in-memory handshake cannot make progress. */
static int drive_tls_handshake(SSL *client, SSL *server)
{
    int i, cr, sr, ce = SSL_ERROR_NONE, se = SSL_ERROR_NONE;

    for (i = 0; i < 1000; i++) {
        cr = SSL_do_handshake(client);
        if (cr <= 0)
            ce = SSL_get_error(client, cr);
        sr = SSL_do_handshake(server);
        if (sr <= 0)
            se = SSL_get_error(server, sr);

        if (SSL_is_init_finished(client) && SSL_is_init_finished(server))
            return 1;
        if ((cr <= 0 && ce != SSL_ERROR_WANT_READ &&
             ce != SSL_ERROR_WANT_WRITE) ||
            (sr <= 0 && se != SSL_ERROR_WANT_READ &&
             se != SSL_ERROR_WANT_WRITE))
            return 0;
    }
    return -1;
}

static int test_tls13_handshake_case(const char *name,
                                     const char *client_groups,
                                     const char *server_groups,
                                     int expect_success)
{
    SSL_CTX *client_ctx = NULL, *server_ctx = NULL;
    SSL *client = NULL, *server = NULL;
    BIO *client_bio = NULL, *server_bio = NULL;
    EVP_PKEY *key = NULL;
    X509 *cert = NULL;
    int result, ok = 0;

    ERR_clear_error();
    key = make_p384_key();
    C(key != NULL);
    cert = make_p384_certificate(key);
    C(cert != NULL);

    client_ctx = SSL_CTX_new(TLS_client_method());
    server_ctx = SSL_CTX_new(TLS_server_method());
    C(client_ctx != NULL && server_ctx != NULL);
    C(SSL_CTX_set_min_proto_version(client_ctx, TLS1_3_VERSION) == 1);
    C(SSL_CTX_set_max_proto_version(client_ctx, TLS1_3_VERSION) == 1);
    C(SSL_CTX_set_min_proto_version(server_ctx, TLS1_3_VERSION) == 1);
    C(SSL_CTX_set_max_proto_version(server_ctx, TLS1_3_VERSION) == 1);
    C(SSL_CTX_set_ciphersuites(client_ctx, "TLS_AES_256_GCM_SHA384") == 1);
    C(SSL_CTX_set_ciphersuites(server_ctx, "TLS_AES_256_GCM_SHA384") == 1);
    C(SSL_CTX_set1_groups_list(client_ctx, client_groups) == 1);
    C(SSL_CTX_set1_groups_list(server_ctx, server_groups) == 1);
    C(SSL_CTX_set1_sigalgs_list(client_ctx,
                                "ecdsa_secp384r1_sha384") == 1);
    C(SSL_CTX_set1_sigalgs_list(server_ctx,
                                "ecdsa_secp384r1_sha384") == 1);
    C(SSL_CTX_use_certificate(server_ctx, cert) == 1);
    C(SSL_CTX_use_PrivateKey(server_ctx, key) == 1);
    C(SSL_CTX_check_private_key(server_ctx) == 1);
    SSL_CTX_set_verify(client_ctx, SSL_VERIFY_NONE, NULL);

    client = SSL_new(client_ctx);
    server = SSL_new(server_ctx);
    C(client != NULL && server != NULL);
    C(BIO_new_bio_pair(&client_bio, 0, &server_bio, 0) == 1);
    SSL_set_bio(client, client_bio, client_bio);
    client_bio = NULL;
    SSL_set_bio(server, server_bio, server_bio);
    server_bio = NULL;
    SSL_set_connect_state(client);
    SSL_set_accept_state(server);

    result = drive_tls_handshake(client, server);
    if (expect_success) {
        C(result == 1);
        C(SSL_version(client) == TLS1_3_VERSION);
        C(SSL_version(server) == TLS1_3_VERSION);
        C(SSL_get_negotiated_group(client) == NID_secp384r1);
        C(SSL_get_negotiated_group(server) == NID_secp384r1);
        printf("PASS: TLS 1.3 %s negotiated secp384r1 with TLS_AES_256_GCM_SHA384.\n",
               name);
    } else {
        C(result == 0);
        C(ERR_peek_last_error() != 0);
        printf("PASS: TLS 1.3 %s was rejected with a protocol error (no common group).\n",
               name);
    }
    ok = 1;
out:
    if (!ok)
        fprintf(stderr, "FAIL: TLS 1.3 handshake case: %s\n", name);
    BIO_free(client_bio);
    BIO_free(server_bio);
    SSL_free(client);
    SSL_free(server);
    SSL_CTX_free(client_ctx);
    SSL_CTX_free(server_ctx);
    X509_free(cert);
    EVP_PKEY_free(key);
    ERR_clear_error();
    return ok;
}

static int test_tls13_suite_b_handshakes(void)
{
    /* Exact TLS 1.3 Suite B 192-bit profile: P-384, ECDSA P-384/SHA-384,
     * and TLS_AES_256_GCM_SHA384. The second case forces a HelloRetryRequest
     * from an initial P-256 key share to the mutually supported P-384 group. */
    C(test_tls13_handshake_case("Suite B P-384",
                                "secp384r1", "secp384r1", 1));
    C(test_tls13_handshake_case("P-384 key-share retry",
                                "prime256v1:secp384r1", "secp384r1", 1));
    C(test_tls13_handshake_case("client without Suite B group",
                                "prime256v1", "secp384r1", 0));
    return 1;
out:
    return 0;
}

int main(void)
{
    OSSL_PROVIDER *p = NULL;
    EVP_MD *md = NULL;
    EVP_CIPHER *ci = NULL;
    EVP_PKEY_CTX *kg = NULL, *sp = NULL, *vp = NULL;
    EVP_PKEY *key = NULL;
    EVP_MD_CTX *s = NULL, *v = NULL;
    EVP_CIPHER_CTX *e = NULL, *d = NULL;
    unsigned char *sig = NULL;
    size_t sl = 0;
    unsigned char k[16] = {0}, iv[12] = {0}, tag[16];
    unsigned char msg[] = "N60 OpenSSL 3 Provider regression", ct[128], pt[128];
    int n = 0, total = 0, tail = 0, rc = 1;
    char group[] = "prime256v1";
    OSSL_PARAM ps[2];

    p = OSSL_PROVIDER_load(NULL, "default");
    C(p != NULL);
    md = EVP_MD_fetch(NULL, "SHA256", "provider=default");
    ci = EVP_CIPHER_fetch(NULL, "AES-128-GCM", "provider=default");
    C(md != NULL && ci != NULL);
    kg = EVP_PKEY_CTX_new_from_name(NULL, "EC", "provider=default");
    C(kg != NULL && EVP_PKEY_keygen_init(kg) > 0);
    ps[0] = OSSL_PARAM_construct_utf8_string(OSSL_PKEY_PARAM_GROUP_NAME,
                                              group, 0);
    ps[1] = OSSL_PARAM_construct_end();
    C(EVP_PKEY_CTX_set_params(kg, ps) > 0 &&
      EVP_PKEY_generate(kg, &key) > 0);
    s = EVP_MD_CTX_new();
    v = EVP_MD_CTX_new();
    C(s != NULL && v != NULL &&
      EVP_DigestSignInit(s, &sp, md, NULL, key) > 0 &&
      EVP_DigestSignUpdate(s, msg, sizeof(msg) - 1) > 0 &&
      EVP_DigestSignFinal(s, NULL, &sl) > 0);
    sig = OPENSSL_malloc(sl);
    C(sig != NULL && EVP_DigestSignFinal(s, sig, &sl) > 0);
    C(EVP_DigestVerifyInit(v, &vp, md, NULL, key) > 0 &&
      EVP_DigestVerifyUpdate(v, msg, sizeof(msg) - 1) > 0 &&
      EVP_DigestVerifyFinal(v, sig, sl) == 1);
    e = EVP_CIPHER_CTX_new();
    d = EVP_CIPHER_CTX_new();
    C(e != NULL && d != NULL &&
      EVP_EncryptInit_ex2(e, ci, k, iv, NULL) > 0 &&
      EVP_EncryptUpdate(e, ct, &n, msg, sizeof(msg) - 1) > 0);
    total = n;
    C(EVP_EncryptFinal_ex(e, ct + total, &tail) > 0 &&
      EVP_CIPHER_CTX_ctrl(e, EVP_CTRL_AEAD_GET_TAG, sizeof(tag), tag) > 0);
    total += tail;
    C(EVP_DecryptInit_ex2(d, ci, k, iv, NULL) > 0 &&
      EVP_DecryptUpdate(d, pt, &n, ct, total) > 0 &&
      EVP_CIPHER_CTX_ctrl(d, EVP_CTRL_AEAD_SET_TAG, sizeof(tag), tag) > 0 &&
      EVP_DecryptFinal_ex(d, pt + n, &tail) > 0);
    C((size_t)(n + tail) == sizeof(msg) - 1 &&
      memcmp(pt, msg, sizeof(msg) - 1) == 0);
    C(test_rsa_asn1_mapping());
    C(test_tls13_suite_b_handshakes());
    puts("PASS: default Provider SHA256/AES-GCM, P-256 keygen and ECDSA sign/verify.");
    rc = 0;
out:
    OPENSSL_free(sig);
    EVP_CIPHER_CTX_free(e);
    EVP_CIPHER_CTX_free(d);
    EVP_MD_CTX_free(s);
    EVP_MD_CTX_free(v);
    EVP_PKEY_free(key);
    EVP_PKEY_CTX_free(kg);
    EVP_MD_free(md);
    EVP_CIPHER_free(ci);
    OSSL_PROVIDER_unload(p);
    return rc;
}
