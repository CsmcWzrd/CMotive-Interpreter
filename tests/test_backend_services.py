#!/usr/bin/env python3
"""Real CMotive EXZ/Parrot crypto and compression interoperability tests.

Expected digests/MACs/derived keys and compressed streams come from Python's
independent host runtime. No Python interpreter executes the CMotive programs.
The full suite requires the separately source-built native dependency profile.
"""
import gzip
import hashlib
import hmac
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest
import zlib


ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get("CMOTIVE_TEST_COMPILER", os.environ.get("CMOTIVE_BCC", str(ROOT / "bin/CMotiveBCC"))))
VM = Path(os.environ.get("CMOTIVE_TEST_VM", os.environ.get("CMOTIVE_VM", str(ROOT / "bin/CMotive"))))
INCLUDE = ROOT / "stdlib/include"


class BackendServices(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-backend-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.serial = 0

    def compile(self, body):
        self.serial += 1
        source = self.directory / f"backend-{self.serial}.CMOT"
        archive = self.directory / f"backend-{self.serial}.exz"
        source.write_text("#####CMotive\nPlugin Sys::Backend;\nPlugin Sys::String;\nPlugin Sys::File;\n" +
                          body + "\n#####CMotive-End\n", encoding="utf-8")
        result = subprocess.run([str(BCC), str(source), "-I", str(INCLUDE), "-o", str(archive)],
                                capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode("utf-8", "replace"))
        self.assertTrue(archive.is_file())
        self.assertGreater(archive.stat().st_size, 0)
        return archive

    def execute(self, archive, arguments=(), *, accepted=True, diagnostic=None, timeout=45):
        result = subprocess.run([str(VM), str(archive), "--", *map(str, arguments)], capture_output=True, timeout=timeout)
        output = result.stdout.decode("utf-8", "strict")
        errors = result.stderr.decode("utf-8", "replace")
        if accepted:
            self.assertEqual(result.returncode, 0, output + errors)
        else:
            self.assertGreater(result.returncode, 0, output + errors)
            self.assertLess(result.returncode, 128, output + errors)
            if diagnostic:
                self.assertIn(diagnostic, errors)
        return output, errors

    def run_source(self, body, **kwargs):
        return self.execute(self.compile(body), **kwargs)

    def test_dependency_profile_and_loaded_versions(self):
        output, _ = self.run_source("""I32 main () {
            crypto:Crypto; compression:Compression;
            If(!crypto.Available() || !compression.Available()) {Return 1;}
            Println(crypto.Version()); Println(compression.Version()); Return 0;
        }""")
        lines = output.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r"^OpenSSL 3\.")
        self.assertRegex(lines[1], r"^\d+\.\d+(?:\.\d+)?(?:[a-z0-9.-]*)$")

    def test_binary_digest_and_hmac_against_independent_runtime(self):
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            crypto:Crypto; file:File; data:Uchar[65536]; key:Uchar[65536];
            If(!file.open(argv[1],"rb")) {Return 1;} count:Int=file.read(data,65536); file.close();
            If(!file.open(argv[2],"rb")) {Return 2;} key_count:Int=file.read(key,65536); file.close();
            If(count<0 || key_count<0) {Return 3;}
            Println(crypto.Sha256(data,count)); Println(crypto.Sha512(data,count));
            Println(crypto.HmacSha256(key,key_count,data,count)); Println(crypto.HmacSha512(key,key_count,data,count));
            Return 0;
        }""")
        rng = random.Random(0x4352595054)
        cases = [(b"", b""), (b"abc", b"key"), (b"a\0b\xff\x80", b"k\0ey"),
                 (bytes(range(256)), bytes([0xAA])*131), (b"Hi There", bytes([0x0B])*20)]
        cases += [(rng.randbytes(length), rng.randbytes(key_length)) for length, key_length in [(1, 1), (63, 64), (64, 65), (65, 127), (4096, 257), (16000, 4096)]]
        for data, key in cases:
            with self.subTest(data_length=len(data), key_length=len(key)):
                data_path, key_path = self.directory / "data.bin", self.directory / "key.bin"
                data_path.write_bytes(data)
                key_path.write_bytes(key)
                output, _ = self.execute(archive, [data_path, key_path])
                self.assertEqual(output.splitlines(), [hashlib.sha256(data).hexdigest(), hashlib.sha512(data).hexdigest(),
                    hmac.digest(key, data, "sha256").hex(), hmac.digest(key, data, "sha512").hex()])

    def pbkdf_program(self):
        return self.compile("""I32 main argc:I32 argv:Char** () {
            crypto:Crypto; file:File; password:Uchar[4096]; salt:Uchar[2048]; output:Uchar[1025];
            If(!file.open(argv[1],"rb")) {Return 1;} pn:Int=file.read(password,4096); file.close();
            If(!file.open(argv[2],"rb")) {Return 2;} sn:Int=file.read(salt,2048); file.close();
            iterations:Int=atoll(argv[3]); length:Int=atoll(argv[4]);
            written:Int=crypto.Pbkdf2Sha256(password,pn,salt,sn,iterations,output,length); Println(written);
            index:Int=0; While(index<written) {Println((Uint)output[index]); index++;} Return 0;
        }""")

    def test_pbkdf2_binary_salt_password_and_multiple_blocks(self):
        archive = self.pbkdf_program()
        cases = [(b"passwd", b"salt", 1, 64), (b"Password", b"NaCl", 80000, 64),
                 (b"", bytes(range(16)), 2, 1), (b"p\0a\xff", b"s\0alt", 1000, 33),
                 (b"password", bytes(range(256))*4, 2, 1024)]
        password_path, salt_path = self.directory / "password.bin", self.directory / "salt.bin"
        for password, salt, iterations, length in cases:
            with self.subTest(iterations=iterations, length=length):
                password_path.write_bytes(password)
                salt_path.write_bytes(salt)
                output, _ = self.execute(archive, [password_path, salt_path, iterations, length])
                rows = [int(value) for value in output.splitlines()]
                self.assertEqual(rows[0], length)
                self.assertEqual(bytes(rows[1:]), hashlib.pbkdf2_hmac("sha256", password, salt, iterations, length))

    def test_pbkdf2_invalid_bounds_stop_before_output(self):
        archive = self.pbkdf_program()
        password_path, salt_path = self.directory / "password.bin", self.directory / "salt.bin"
        password_path.write_bytes(b"test")
        for salt, iterations, length in [(b"salt", 0, 32), (b"salt", 1000001, 32), (b"salt", 1, 0),
                                          (b"salt", 1, 1025), (b"", 1, 32), (b"x"*1025, 1, 32),
                                          (b"salt", 1000000, 1024)]:
            with self.subTest(salt_length=len(salt), iterations=iterations, length=length):
                salt_path.write_bytes(salt)
                output, _ = self.execute(archive, [password_path, salt_path, iterations, length], accepted=False, diagnostic="backend PBKDF2")
                self.assertEqual(output, "")

    def test_secure_random_prefix_copyback_and_comparison(self):
        output, _ = self.run_source("""I32 main () {
            crypto:Crypto; output:Uchar[48]; saved:Uchar[32]; index:Int=0;
            While(index<48) {output[index]=165; index++;}
            If(crypto.RandomBytes(output,32)!=32) {Return 1;}
            index=0; While(index<32) {saved[index]=output[index]; index++;}
            If(!crypto.ConstantTimeEqual(output,32,saved,32)) {Return 2;}
            saved[31]=saved[31] ^ 1;
            If(crypto.ConstantTimeEqual(output,32,saved,32) || crypto.ConstantTimeEqual(output,31,saved,32)) {Return 3;}
            If(!crypto.ConstantTimeEqual(output,0,saved,0) || crypto.RandomBytes(output,0)!=0) {Return 4;}
            index=32; While(index<48) {If(output[index]!=165) {Return 5;} index++;}
            Println("random and comparison contracts passed"); Return 0;
        }""")
        self.assertEqual(output, "random and comparison contracts passed\n")

    def compression_program(self):
        return self.compile("""I32 main argc:I32 argv:Char** () {
            compression:Compression; file:File; input:Uchar[65536]; output:Uchar[65536];
            If(!file.open(argv[2],"rb")) {Return 1;} count:Int=file.read(input,65536); file.close();
            If(count<0) {Return 2;} written:Int=0; option:Int=atoll(argv[4]);
            If(argv[1][1]=='c') {
                If(argv[1][0]=='g') {written=compression.GzipCompress(input,count,output,option);}
                Else {written=compression.ZlibCompress(input,count,output,option);}
            } Else {
                If(argv[1][0]=='g') {written=compression.GzipDecompress(input,count,output,option);}
                Else {written=compression.ZlibDecompress(input,count,output,option);}
            }
            If(!file.open(argv[3],"wb")) {Return 3;}
            If(file.write(output,written)!=written || file.close()!=0) {Return 4;}
            Println(written); Return 0;
        }""")

    def test_zlib_and_gzip_interoperate_both_directions(self):
        archive = self.compression_program()
        rng = random.Random(0x5A4C4942)
        payloads = [b"", b"a", b"binary\0data\xff\x80", bytes(range(256))*16,
                    b"repeated data"*1000, rng.randbytes(16384)]
        source, encoded_path, decoded_path = self.directory / "input.bin", self.directory / "encoded.bin", self.directory / "decoded.bin"
        for payload in payloads:
            for kind in ("z", "g"):
                for level in (0, 6, 9):
                    with self.subTest(length=len(payload), kind=kind, level=level):
                        source.write_bytes(payload)
                        output, _ = self.execute(archive, [kind+"c", source, encoded_path, level])
                        encoded = encoded_path.read_bytes()
                        self.assertEqual(int(output), len(encoded))
                        self.assertEqual(gzip.decompress(encoded) if kind == "g" else zlib.decompress(encoded), payload)
                        if kind == "g":
                            self.assertEqual(encoded[4:8], b"\0\0\0\0")
                            self.assertEqual(encoded[9], 255)
                        external = gzip.compress(payload, compresslevel=level, mtime=0) if kind == "g" else zlib.compress(payload, level=level)
                        encoded_path.write_bytes(external)
                        output, _ = self.execute(archive, [kind+"d", encoded_path, decoded_path, len(payload)])
                        self.assertEqual(int(output), len(payload))
                        self.assertEqual(decoded_path.read_bytes(), payload)

    def test_decompression_requires_one_complete_bounded_stream(self):
        archive = self.compression_program()
        source, destination = self.directory / "encoded.bin", self.directory / "decoded.bin"
        for kind in ("z", "g"):
            valid = gzip.compress(b"bounded data", mtime=0) if kind == "g" else zlib.compress(b"bounded data")
            malformed = [b"", valid[:-1], valid+b"trailing", valid+valid,
                         valid[:-1]+bytes([valid[-1]^1])]
            for encoded in malformed:
                with self.subTest(kind=kind, encoded_length=len(encoded)):
                    source.write_bytes(encoded)
                    destination.unlink(missing_ok=True)
                    output, _ = self.execute(archive, [kind+"d", source, destination, 64], accepted=False, diagnostic="backend decompression")
                    self.assertEqual(output, "")
                    self.assertFalse(destination.exists())
            source.write_bytes(valid)
            destination.unlink(missing_ok=True)
            self.execute(archive, [kind+"d", source, destination, 3], accepted=False, diagnostic="output limit")
            self.assertFalse(destination.exists())
            self.execute(archive, [("z" if kind == "g" else "g")+"d", source, destination, 64], accepted=False, diagnostic="backend decompression")
        encoder = zlib.compressobj(zdict=b"shared dictionary")
        source.write_bytes(encoder.compress(b"shared dictionary shared dictionary") + encoder.flush())
        self.execute(archive, ["zd", source, destination, 128], accepted=False, diagnostic="preset dictionaries")

    def test_explicit_compression_levels_and_bounds(self):
        output, _ = self.run_source("""I32 main () {
            compression:Compression;
            If(compression.ZlibBound(0)<8 || compression.GzipBound(0)<20) {Return 1;}
            If(compression.ZlibBound(1000)<1000 || compression.GzipBound(1000)<1000) {Return 2;}
            Println("bounds passed"); Return 0;
        }""")
        self.assertEqual(output, "bounds passed\n")
        archive = self.compression_program()
        source, destination = self.directory / "input.bin", self.directory / "output.bin"
        source.write_bytes(b"data")
        for level in (-2, 10):
            self.execute(archive, ["zc", source, destination, level], accepted=False, diagnostic="level must be")

    def test_managed_byte_bounds_and_result_ownership(self):
        cases = [
            ('crypto:Crypto; data:Uchar[8]; crypto.Sha256(data,9);', "backend byte count"),
            ('crypto:Crypto; data:Uchar[8]; crypto.RandomBytes(data,-1);', "backend byte count"),
            ('crypto:Crypto; data:Uchar[8]; crypto.HmacSha256(data,9,data,1);', "backend byte count"),
            ('crypto:Crypto; data:Uchar[8]; freePtr(crypto.Sha256(data,8));', "allocation"),
            ('compression:Compression; data:Uchar[8]; output:Uchar[1]; compression.ZlibCompress(data,8,output,6);', "complete stream"),
            ('compression:Compression; compression.ZlibBound(-1);', "compression input bound"),
        ]
        for body, diagnostic in cases:
            with self.subTest(body=body):
                self.run_source("I32 main () {"+body+" Return 0;}", accepted=False, diagnostic=diagnostic)


if __name__ == "__main__":
    unittest.main()
