#!/usr/bin/env python3
"""Compile and run the HMAC regression harness against both prepared vendor backends.

The generated translation units contain the exact HMAC implementation blocks
from the patched WAPP and 1905daemon production sources. Only platform glue
(allocation, the algorithm enum, and deterministic EVP_MAC_update fault
injection) is supplied here; cryptographic operations remain OpenSSL EVP_MAC.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shlex
import subprocess
import sys
from pathlib import Path

FUNCTIONS = (
    "openssl_hmac_ctx_new",
    "crypto_hash_init",
    "crypto_hash_update",
    "crypto_hash_finish",
    "openssl_hmac_vector",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_block(source: str, pattern: str, label: str) -> str:
    match = re.search(pattern, source, re.MULTILINE)
    if not match:
        raise ValueError(f"production source is missing {label}")
    start = source.rfind("\n", 0, match.start()) + 1
    brace = match.end() - 1 if source[match.end() - 1:match.end()] == "{" else source.find("{", match.end())
    if brace < 0:
        raise ValueError(f"production source has no body for {label}")

    depth = 0
    i = brace
    state = "code"
    while i < len(source):
        ch = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if state == "code":
            if ch == "/" and nxt == "*":
                state = "block-comment"
                i += 2
                continue
            if ch == "/" and nxt == "/":
                state = "line-comment"
                i += 2
                continue
            if ch == '"':
                state = "string"
            elif ch == "'":
                state = "char"
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return source[start:i + 1]
        elif state == "block-comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
                continue
        elif state == "line-comment":
            if ch == "\n":
                state = "code"
        elif state in ("string", "char"):
            if ch == "\\":
                i += 2
                continue
            if (state == "string" and ch == '"') or (state == "char" and ch == "'"):
                state = "code"
        i += 1
    raise ValueError(f"unterminated C block for {label}")


def extract_backend(source_path: Path) -> str:
    source = source_path.read_text(encoding="utf-8", errors="strict")
    # find_block() returns the balanced-brace body; retain the C declaration terminator.
    struct = find_block(source, r"\bstruct\s+crypto_hash\s*\{", "struct crypto_hash") + ";"
    blocks = [
        find_block(source, rf"\b{re.escape(name)}\s*\(", name)
        for name in FUNCTIONS
    ]
    extracted = "\n\n".join([struct, *blocks])
    if "EVP_MAC_CTX" not in extracted or "EVP_MAC_fetch" not in extracted:
        raise ValueError(f"{source_path} HMAC functions are not the patched EVP_MAC implementation")
    if "HMAC_CTX" in extracted:
        raise ValueError(f"{source_path} HMAC functions still use legacy HMAC_CTX")
    return extracted


PRELUDE = r"""
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/macros.h>
#include <openssl/core_names.h>
#include <openssl/params.h>

typedef unsigned char u8;

enum crypto_hash_alg {
    CRYPTO_HASH_ALG_HMAC_MD5 = 1,
    CRYPTO_HASH_ALG_HMAC_SHA1 = 2,
    CRYPTO_HASH_ALG_HMAC_SHA256 = 3
};

#define CONFIG_SHA256 1
#define TEST_FAIL() 0

static int test_fail_next_mac_update;

static int test_EVP_MAC_update(EVP_MAC_CTX *ctx, const unsigned char *data,
                               size_t data_len)
{
    if (test_fail_next_mac_update) {
        test_fail_next_mac_update = 0;
        return 0;
    }
    return EVP_MAC_update(ctx, data, data_len);
}

/* Redirect only production update calls; the wrapper above calls libcrypto. */
#define EVP_MAC_update test_EVP_MAC_update

static void *os_zalloc(size_t size)
{
    return calloc(1, size);
}

static void bin_clear_free(void *ptr, size_t size)
{
    if (ptr) {
        OPENSSL_cleanse(ptr, size);
        free(ptr);
    }
}
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--openssl-include", required=True, type=Path)
    parser.add_argument("--openssl-lib-dir", required=True, type=Path)
    parser.add_argument("--test-harness", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--compiler", default="cc")
    args = parser.parse_args()

    source_root = args.source_root.resolve()
    include_dir = args.openssl_include.resolve()
    lib_dir = args.openssl_lib_dir.resolve()
    harness = args.test_harness.resolve()
    out = args.output_dir.resolve()

    wapp = source_root / "wappd/crypto/crypto_openssl.c"
    p1905 = source_root / "1905daemon/src/crypto_openssl.c"
    for path in (wapp, p1905, include_dir / "openssl/evp.h",
                 include_dir / "openssl/core_names.h", harness):
        if not path.is_file():
            raise SystemExit(f"FAIL: required HMAC regression input is missing: {path}")
    if not (lib_dir / "libcrypto.so").exists() and not list(lib_dir.glob("libcrypto.so.*")):
        raise SystemExit(f"FAIL: OpenSSL libcrypto is missing from {lib_dir}")

    out.mkdir(parents=True, exist_ok=True)
    compiler = shlex.split(args.compiler)
    if not compiler:
        raise SystemExit("FAIL: compiler command is empty")

    sources = (
        ("wappd", wapp, "wappd-hmac-production-regression.c",
         "wappd-hmac-production-regression-test"),
        ("1905daemon", p1905, "1905daemon-hmac-production-regression.c",
         "1905daemon-hmac-production-regression-test"),
    )

    for label, production, generated_name, binary_name in sources:
        extracted = extract_backend(production)
        generated = out / generated_name
        binary = out / binary_name
        generated.write_text(
            PRELUDE
            + "\n/* Exact production blocks extracted from "
            + str(production)
            + " (SHA256 "
            + sha256(production)
            + "). */\n"
            + extracted
            + "\n\n/* Shared behavioral regression harness. */\n"
            + harness.read_text(encoding="utf-8")
            + "\n",
            encoding="utf-8",
        )
        command = compiler + [
            "-std=c11", "-Wall", "-Wextra", "-Werror",
            "-I", str(include_dir),
            str(generated),
            "-L", str(lib_dir),
            f"-Wl,-rpath,{lib_dir}",
            "-lcrypto", "-ldl", "-pthread",
            "-o", str(binary),
        ]
        print(f"BUILD {label}: {shlex.join(command)}", flush=True)
        subprocess.run(command, check=True)
        print(f"RUN {label}: {binary}", flush=True)
        subprocess.run([str(binary)],
                       env={**__import__("os").environ,
                            "LD_LIBRARY_PATH": str(lib_dir)
                            + (":" + __import__("os").environ["LD_LIBRARY_PATH"]
                               if __import__("os").environ.get("LD_LIBRARY_PATH") else ""),
                            "OPENSSL_CONF": "/dev/null"},
                       text=True, check=True)

        print(f"PASS: {label} production EVP_MAC HMAC regression", flush=True)
        print(f"PASS_TEST_ID:hmac_{label}_production_backend", flush=True)

    print("PASS: WAPP and 1905daemon production HMAC backends passed the shared regression harness.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"FAIL: HMAC production regression: {exc}", file=sys.stderr)
        raise SystemExit(1)
