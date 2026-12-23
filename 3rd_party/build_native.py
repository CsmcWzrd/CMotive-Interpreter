#!/usr/bin/env python3
"""Build pinned source archives into an isolated prefix; never install globally."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import time
import curl_patch
import backend_providers

BASE = Path(__file__).resolve().parent
PREFIX = BASE / "install"

def run(label, command, cwd, env=None):
    log = BASE / "logs" / (label + ".log")
    started = time.time()
    print("START " + label, flush=True)
    with log.open("wb") as output:
        result = subprocess.run(command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT)
    recorded_keys = ("PATH", "PKG_CONFIG_PATH", "LD_LIBRARY_PATH", "CPPFLAGS", "LDFLAGS", "CC", "CXX", "CFLAGS", "CXXFLAGS", "PYTHON", "PYTHON3", "LANG", "LC_ALL", "TZ", "PKG_CONFIG_LIBDIR", "SNMP_TMPDIR", "SNMP_TEST_DEST", "SNMP_TRANSPORT_SPEC", "SNMP_SNMPD_PORT", "SNMP_SNMPTRAPD_PORT", "SNMP_AGENTX_PORT")
    record = {"label": label, "command": command, "cwd": str(cwd), "environment_overrides": {key: env[key] for key in recorded_keys if env and key in env and env.get(key) != os.environ.get(key)}, "exit_status": result.returncode, "elapsed_seconds": round(time.time()-started, 2), "log": str(log)}
    (BASE / "provenance" / (label + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record), flush=True)
    if result.returncode:
        print(log.read_text(errors="replace")[-12000:], flush=True)
        raise SystemExit(result.returncode)

def extract(name, expected):
    archive = BASE / "downloads" / name
    actual = hashlib.sha256(archive.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(f"SHA256 mismatch for {name}: {actual}")
    source = BASE / "sources"
    source.mkdir(exist_ok=True)
    with tarfile.open(archive) as package:
        roots = {Path(m.name).parts[0] for m in package.getmembers() if Path(m.name).parts}
        if len(roots) != 1:
            raise SystemExit("expected exactly one upstream source root")
        root = source / next(iter(roots))
        if not root.exists():
            package.extractall(source, filter="data")
    return root

def environment():
    env = {key: os.environ[key] for key in ("PATH", "HOME", "CC", "CXX", "AR", "RANLIB") if key in os.environ}
    env.update({"LANG": "C", "LC_ALL": "C"})
    temp = BASE / "build/tmp"
    temp.mkdir(parents=True, exist_ok=True)
    env["TMPDIR"] = str(temp)
    env["PATH"] = str(PREFIX / "bin") + os.pathsep + env["PATH"]
    env["PKG_CONFIG_PATH"] = str(PREFIX / "lib/pkgconfig")
    env["LD_LIBRARY_PATH"] = str(PREFIX / "lib")
    return env

def main():
    name = sys.argv[1]
    PREFIX.mkdir(exist_ok=True)
    for path in (BASE / "logs", BASE / "provenance"):
        path.mkdir(exist_ok=True)
    env = environment()
    if name == "openssl":
        expected = "809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03"
        src = extract("openssl-3.5.10.tar.gz", expected)
        run("openssl-configure", ["perl", "./Configure", "--prefix="+str(PREFIX), "--libdir=lib", "--openssldir="+str(PREFIX / "ssl"), "shared"], src, env)
        run("openssl-make", ["make", "-j4", "build_sw"], src, env)
        run("openssl-install", ["make", "install_sw"], src, env)
        run("openssl-version", [str(PREFIX / "bin/openssl"), "version", "-a"], src, env)
        run("openssl-selected-check", ["make", "test", "TESTS=test_sslapi test_quicapi test_quic_multistream test_quic_tserver"], src, env)
    elif name in ("nghttp2", "nghttp3", "ngtcp2"):
        versions = {"nghttp2": "1.71.0", "nghttp3": "1.18.0", "ngtcp2": "1.26.0"}
        archive = name + "-" + versions[name] + ".tar.xz"
        record = json.loads((BASE / "provenance" / (archive + ".json")).read_text())
        if record["exit_status"] != 0:
            raise SystemExit("upstream source fetch failed")
        src = extract(archive, record["sha256"])
        args = ["./configure", "--prefix="+str(PREFIX), "--libdir="+str(PREFIX / "lib"), "--enable-lib-only", "--enable-shared", "--disable-static"]
        if name == "ngtcp2":
            args += ["--with-openssl", "--without-gnutls", "--without-boringssl", "--without-wolfssl", "--without-picotls"]
        run(name+"-configure", args, src, env)
        run(name+"-make", ["make", "-j3"], src, env)
        run(name+"-check", ["make", "-j3", "check"], src, env)
        run(name+"-install", ["make", "install"], src, env)
    elif name == "zlib":
        src = extract("zlib-1.4.tar.xz", "4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c")
        run("zlib-configure", ["./configure", "--prefix="+str(PREFIX), "--libdir="+str(PREFIX / "lib"), "--shared"], src, env)
        run("zlib-make", ["make", "-j3"], src, env)
        run("zlib-check", ["make", "check"], src, env)
        run("zlib-install", ["make", "install"], src, env)
    elif name == "libssh":
        src = extract("libssh-0.12.2.tar.xz", "49560f677d96e3706a904ac2de1116e25f3680937d51e5c92198fcba4a1c1e9f")
        from build import selected_tool
        cmake = str(selected_tool(BASE,"cmake"))
        build = BASE / "build/libssh"
        build.mkdir(parents=True, exist_ok=True)
        args = [cmake, "-S", str(src), "-B", str(build), "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_INSTALL_PREFIX="+str(PREFIX), "-DCMAKE_INSTALL_LIBDIR=lib", "-DCMAKE_INSTALL_RPATH=$ORIGIN", "-DOPENSSL_ROOT_DIR="+str(PREFIX), "-DOPENSSL_CRYPTO_LIBRARY="+str(PREFIX / "lib/libcrypto.so"), "-DOPENSSL_SSL_LIBRARY="+str(PREFIX / "lib/libssl.so"), "-DZLIB_ROOT="+str(PREFIX), "-DZLIB_LIBRARY="+str(PREFIX / "lib/libz.so"), "-DZLIB_INCLUDE_DIR="+str(PREFIX / "include"), "-DWITH_GSSAPI=OFF", "-DWITH_NACL=OFF", "-DWITH_PCAP=OFF", "-DWITH_EXEC=OFF", "-DWITH_EXAMPLES=OFF", "-DBUILD_SHARED_LIBS=ON", "-DUNIT_TESTING=OFF"]
        run("libssh-configure", args, BASE, env)
        run("libssh-make", [cmake, "--build", str(build), "--parallel", "3"], BASE, env)
        run("libssh-install", [cmake, "--install", str(build)], BASE, env)
    elif name == "net-snmp":
        src = extract("net-snmp-5.9.5.2.tar.gz", "16707719f833184a4b72835dac359ae188123b06b5e42817c00790d7dc1384bf")
        args = ["./configure", "--prefix="+str(PREFIX), "--libdir="+str(PREFIX / "lib"), "--with-openssl="+str(PREFIX), "--enable-shared", "--disable-static", "--disable-embedded-perl", "--without-perl-modules", "--disable-manuals", "--without-rpm", "--with-default-snmp-version=3", "--with-sys-contact=CMotive local administrator", "--with-sys-location=CMotive isolated runtime", "--with-logfile="+str(PREFIX / "var/log/snmpd.log"), "--with-persistent-directory="+str(PREFIX / "var/lib/net-snmp"), "--without-root-access", "--enable-ipv6"]
        run("net-snmp-configure", args, src, env)
        run("net-snmp-make", ["make", "-j3"], src, env)
        test_env = env.copy()
        test_env.update({"SNMP_TMPDIR": str(BASE / "test-state/net-snmp"), "SNMP_TEST_DEST": "127.0.0.1:", "SNMP_TRANSPORT_SPEC": "udp"})
        import socket
        sockets = []
        for key in ("SNMP_SNMPD_PORT", "SNMP_SNMPTRAPD_PORT", "SNMP_AGENTX_PORT"):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", 0))
            test_env[key] = str(sock.getsockname()[1])
            sockets.append(sock)
        for sock in sockets:
            sock.close()
        run("net-snmp-check", ["make", "test"], src, test_env)
        run("net-snmp-install", ["make", "install"], src, env)
    elif name == "sqlite":
        src = extract("sqlite-autoconf-3550000.tar.gz", "1d9c4569215c99f8e8e1c4a8aa405a89105de45bb1ce010a6bfba9dfa74049e8")
        if hashlib.sha3_256((src / "sqlite3.c").read_bytes()).hexdigest() != "0ec0baba5c3f7d2a1b50193495f90d4336bf218d7d10ee29af0c7dedf16d3156":
            raise SystemExit("SQLite amalgamation does not match the official release SHA3-256")
        env["CFLAGS"] = "-O2 -DSQLITE_ENABLE_API_ARMOR=1 -DSQLITE_OMIT_SHARED_CACHE -DSQLITE_DQS=0 -DSQLITE_DEFAULT_FOREIGN_KEYS=1 -DSQLITE_TRUSTED_SCHEMA=0"
        args = ["./configure", "--prefix="+str(PREFIX), "--libdir="+str(PREFIX / "lib"),
                "--disable-static", "--enable-threadsafe", "--disable-load-extension",
                "--disable-readline", "--disable-carray", "--soname=legacy"]
        run("sqlite-configure", args, src, env)
        # Build and install only the library, headers, and pkg-config metadata.
        # The shell (including its builtin file/process/extension machinery)
        # is neither compiled nor distributed by this SDK recipe.
        run("sqlite-make", ["make", "-j3", "libsqlite3.so"], src, env)
        run("sqlite-install", ["make", "install-dll", "install-headers", "install-pc"], src, env)
        test = BASE / "build/sqlite-feature-test"
        command = shlex.split(env.get("CC", "cc")) + ["-std=c11", "-D_POSIX_C_SOURCE=200809L", "-O2", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
                   "-I"+str(PREFIX / "include"), str(BASE / "sqlite-feature-test.c"), "-L"+str(PREFIX / "lib"),
                   "-Wl,-rpath,"+str(PREFIX / "lib"), "-lsqlite3", "-pthread", "-o", str(test)]
        run("sqlite-feature-test-build", command, BASE, env)
        run("sqlite-feature-test", [str(test), str(BASE / "build/tmp")], BASE, env)
    elif name == "curl":
        curl_patch.invalidate_sdk(BASE, PREFIX)
        src, application_receipt = curl_patch.prepare_source(BASE, run, env)
        args = ["./configure", "--prefix="+str(PREFIX), "--libdir="+str(PREFIX / "lib"), "--enable-shared", "--disable-static", "--disable-manual", "--with-openssl="+str(PREFIX), "--with-nghttp2="+str(PREFIX), "--with-nghttp3="+str(PREFIX), "--with-ngtcp2="+str(PREFIX), "--with-libssh="+str(PREFIX), "--without-libssh2", "--with-zlib="+str(PREFIX), "--without-brotli", "--without-zstd", "--without-libpsl", "--without-libidn2", "--disable-ldap", "--disable-ldaps", "--without-librtmp", "--without-gssapi", "--enable-threaded-resolver", "--with-ca-bundle=/etc/ssl/certs/ca-certificates.crt", "--with-ca-path=/etc/ssl/certs"]
        run("curl-configure", args, src, env)
        run("curl-make", ["make", "-j4"], src, env)
        run("curl-install", ["make", "install"], src, env)
        run("curl-version", [str(PREFIX / "bin/curl"), "--version"], src, env)
        curl_patch.record_build(BASE, src, application_receipt)
    elif name in backend_providers.NAMES:
        backend_providers.build_provider(BASE, PREFIX, name, run, env)
    else:
        raise SystemExit("unknown dependency")

if __name__ == "__main__":
    main()
