#!/usr/bin/env python3
"""Independent structural and XZ-compatibility tests for the native EXZ codec.

Uses Python's XZ and hashlib as independent oracles; never executes bytecode.
Run python3 tests/test_exz.py from the project root. Native qualification uses
the hash-verified CMake fixture from its actual host toolchain.
"""
import ctypes as C
import hashlib
import lzma
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from native_tools import load_fixture

ROOT = Path(__file__).resolve().parents[1]
lib = load_fixture("fixture_exz")
if lib is None:
    if os.name == "nt" or os.uname().sysname != "Linux":
        raise RuntimeError("Use the configured native CMake EXZ fixture on this host.")
    BUILD = tempfile.TemporaryDirectory(prefix="cmotive-exz-test-")
    LIBRARY = Path(BUILD.name) / "libexz-test.so"
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-DCM_EXZ_LZMA_ABI_SHIM=1", "-shared", "-fPIC", str(ROOT/"src/exz.c"),
                    str(ROOT/"tests/native_codec_fixture.c"),
                    "-Wl,-l:liblzma.so.5", "-o", str(LIBRARY)], check=True)
    lib = C.CDLL(str(LIBRARY))
lib.cmotive_fixture_free.argtypes = [C.c_void_p]
lib.cmotive_fixture_free.restype = None

class Entry(C.Structure):
    _fields_ = [("name", C.c_char_p), ("data", C.c_void_p), ("size", C.c_size_t), ("interface_text", C.c_char_p)]
class Archive(C.Structure):
    _fields_ = [("kind", C.c_int), ("count", C.c_size_t), ("entries", C.POINTER(Entry))]

lib.exz_encode.argtypes = [C.POINTER(Archive), C.POINTER(C.c_void_p), C.POINTER(C.c_size_t), C.c_void_p, C.c_size_t]
lib.exz_decode.argtypes = [C.c_void_p, C.c_size_t, C.POINTER(Archive), C.c_void_p, C.c_size_t]
lib.exz_free.argtypes = [C.POINTER(Archive)]
lib.exz_read.argtypes = [C.c_char_p, C.POINTER(Archive), C.c_void_p, C.c_size_t]
lib.exz_write.argtypes = [C.c_char_p, C.POINTER(Archive), C.c_void_p, C.c_size_t]
lib.exz_require_executable.argtypes = [C.POINTER(Archive), C.c_void_p, C.c_size_t]
lib.exz_sha256_hex.argtypes = [C.c_void_p, C.c_size_t, C.c_void_p]

def align(n): return (n+4095)&~4095
def pad(b): return b + bytes(-len(b)%4096)
def pbc(n=41):
    return b"\xfePBC\r\n\x1a\n" + bytes([8, 0, 0, 8, 2, 0, 13, 1, 0, 0]) + bytes((i*97)%256 for i in range(n-18))

def archive(entries, kind=1):
    buffers = [C.create_string_buffer(data) for _, data, _ in entries]
    array = (Entry*len(entries))(*(Entry(name.encode(), C.cast(buf,C.c_void_p), len(data), metadata.encode())
                                  for (name,data,metadata),buf in zip(entries,buffers)))
    a = Archive(kind,len(array),array)
    a._keep = (array,buffers)
    return a

def encode(a):
    ptr=C.c_void_p(); size=C.c_size_t(); error=C.create_string_buffer(512)
    ret=lib.exz_encode(C.byref(a),C.byref(ptr),C.byref(size),error,len(error))
    if ret: raise ValueError(error.value.decode())
    try: return C.string_at(ptr,size.value)
    finally: lib.cmotive_fixture_free(ptr)

def decode(b):
    a=Archive(); error=C.create_string_buffer(512)
    ret=lib.exz_decode(b,len(b),C.byref(a),error,len(error))
    if ret: raise ValueError(error.value.decode())
    try:
        return a.kind, [(a.entries[i].name.decode(),C.string_at(a.entries[i].data,a.entries[i].size),a.entries[i].interface_text.decode()) for i in range(a.count)]
    finally: lib.exz_free(C.byref(a))

def repackage(raw, repair=True, check=lzma.CHECK_CRC64):
    raw=bytearray(raw)
    if repair and len(raw)>=4096: raw[64:96]=hashlib.sha256(raw[4096:]).digest()
    return pad(lzma.compress(raw,format=lzma.FORMAT_XZ,check=check))

class ExzTests(unittest.TestCase):
    def setUp(self):
        self.entries=[("main.EXZCMOT",pbc(4100),"module main\nexport main\n"),
                      ("algorithms.LIBCMOT",pbc(37),"module algorithms\nexport add I32 I32\n")]
        self.a=archive(self.entries)
        self.blob=encode(self.a)
        decoder=lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
        self.raw=bytearray(decoder.decompress(self.blob))
        self.assertTrue(decoder.eof)
        self.assertEqual(decoder.unused_data,bytes(len(decoder.unused_data)))

    def test_independent_layout(self):
        self.assertEqual(self.raw[:8],b"CMEXZ002")
        version,kind,count,alignment,total=struct.unpack_from("<IIIIQ",self.raw,8)
        self.assertEqual((version,kind,count,alignment,total),(2,1,2,4096,len(self.raw)))
        self.assertEqual(self.raw[64:96],hashlib.sha256(self.raw[4096:]).digest())
        pos=4096
        for name,data,metadata in sorted(self.entries):
            self.assertEqual(pos%4096,0)
            kind,n,ds,ms,dp,mp=struct.unpack_from("<IIQQQQ",self.raw,pos)
            self.assertEqual(kind,1 if name.endswith(".EXZCMOT") else 2)
            self.assertEqual(bytes(self.raw[pos+104:pos+104+n]),name.encode())
            self.assertEqual((ds,ms,dp,mp),(len(data),len(metadata.encode()),align(len(data)),align(len(metadata.encode()))))
            self.assertEqual(self.raw[pos+40:pos+72],hashlib.sha256(data).digest())
            self.assertEqual(self.raw[pos+72:pos+104],hashlib.sha256(metadata.encode()).digest())
            pos+=4096
            self.assertEqual(self.raw[pos:pos+mp],pad(metadata.encode())); pos+=mp
            self.assertEqual(self.raw[pos:pos+dp],pad(data)); pos+=dp
        self.assertEqual(pos,len(self.raw))
        self.assertEqual(decode(self.blob),(1,sorted(self.entries)))
        self.assertEqual(self.blob,encode(archive(list(reversed(self.entries)))))
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"oracle.exz"; file.write_bytes(self.blob)
            # Python/liblzma above is always the independent format oracle.
            # Exercise the separate command-line decoder when it is installed.
            xz = shutil.which("xz")
            if xz:
                subprocess.run([xz,"--test",str(file)],check=True)

    def test_rehashed_malformed_headers(self):
        cases=[(8,"<I",1),(12,"<I",3),(12,"<I",2),(16,"<I",0),(16,"<I",129),
               (16,"<I",1),(20,"<I",512),(24,"<Q",len(self.raw)+4096),(4096,"<I",3),
               (4096,"<I",1),(4100,"<I",0),(4100,"<I",241),
               (4104,"<Q",0),(4104,"<Q",2**64-1),(4112,"<Q",2**64-1),
               (4120,"<Q",0),(4120,"<Q",8192),(4128,"<Q",0)]
        for offset,fmt,value in cases:
            with self.subTest(offset=offset,value=value):
                raw=self.raw.copy(); struct.pack_into(fmt,raw,offset,value)
                with self.assertRaises(ValueError): decode(repackage(raw))
        for offset in [0,32,63,96,4095,4096+104+len("algorithms.LIBCMOT"),8191]:
            with self.subTest(reserved=offset):
                raw=self.raw.copy(); raw[offset]^=1
                with self.assertRaises(ValueError): decode(repackage(raw))

    def test_rehashed_member_corruption(self):
        # Recompute outer directory digest and XZ CRC, so member validation is reached.
        for offset in [4096+40,4096+72,8192,8192+100,12288,12288+11,12288+14,12288+37]:
            with self.subTest(offset=offset):
                raw=self.raw.copy(); raw[offset]^=1
                with self.assertRaises(ValueError): decode(repackage(raw))

    def test_unsupported_pbc_uuid_profile(self):
        # Repair every transport hash: codec must enforce the runtime PBC profile.
        for offset in (16,17):
            raw=self.raw.copy(); raw[12288+offset]=1
            size=struct.unpack_from("<Q",raw,4104)[0]
            raw[4136:4168]=hashlib.sha256(raw[12288:12288+size]).digest()
            with self.subTest(uuid_header_byte=offset):
                with self.assertRaises(ValueError):decode(repackage(raw))

    def test_names_and_utf8(self):
        for name in ["../e.LIBCMOT","x/y.LIBCMOT","x\\y.LIBCMOT",".hidden.LIBCMOT","C:evil.LIBCMOT","bad.libcmot","\u00e9.LIBCMOT"]:
            with self.subTest(name=name):
                raw=self.raw.copy(); size=len(name.encode()); struct.pack_into("<I",raw,4100,size)
                raw[4200:8192]=bytes(8192-4200); raw[4200:4200+size]=name.encode()
                with self.assertRaises(ValueError): decode(repackage(raw))
        for encoded in [b"\xff",b"\xc0\x80",b"\xed\xa0\x80",b"\xf4\x90\x80\x80",b"\x00"]:
            with self.subTest(metadata=encoded):
                raw=self.raw.copy(); struct.pack_into("<Q",raw,4112,len(encoded))
                raw[8192:12288]=bytes(4096); raw[8192:8192+len(encoded)]=encoded
                raw[4168:4200]=hashlib.sha256(encoded).digest()
                with self.assertRaises(ValueError): decode(repackage(raw))

    def test_xz_and_format_mixing(self):
        for blob in [self.blob+self.blob,self.blob+bytes(4096),self.blob[:-1],
                     repackage(self.raw,check=lzma.CHECK_CRC32),repackage(self.raw,check=lzma.CHECK_NONE),
                     bytes(4096),pad(b"\x7fELF"+bytes(100)),pad(b"PK\3\4"+bytes(100))]:
            with self.subTest(prefix=blob[:8],size=len(blob)):
                with self.assertRaises(ValueError): decode(blob)
        raw=self.raw.copy(); raw[:8]=b"CMEXZ001"
        with self.assertRaisesRegex(ValueError,"obsolete"): decode(repackage(raw))
        for pos in range(0,len(self.blob),13):
            bad=bytearray(self.blob); bad[pos]^=1
            with self.subTest(flip=pos):
                with self.assertRaises(ValueError): decode(bytes(bad))

    def test_sha_against_hashlib(self):
        for n in list(range(0,130))+[4095,4096,4097,65536,1000000]:
            data=bytes((i*137)%256 for i in range(n)); out=C.create_string_buffer(65)
            lib.exz_sha256_hex(data,len(data),out)
            self.assertEqual(out.value.decode(),hashlib.sha256(data).hexdigest(),f"size {n}")

    def test_file_io_atomic_failure(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"app.exz"; encoded=os.fsencode(path); error=C.create_string_buffer(512)
            self.assertEqual(lib.exz_write(encoded,C.byref(self.a),error,len(error)),0,error.value)
            self.assertEqual(path.read_bytes(),self.blob)
            invalid=archive([("main.EXZCMOT",pbc(),"")],kind=2)
            self.assertNotEqual(lib.exz_write(encoded,C.byref(invalid),error,len(error)),0)
            self.assertEqual(path.read_bytes(),self.blob)
            loaded=Archive()
            self.assertEqual(lib.exz_read(encoded,C.byref(loaded),error,len(error)),0)
            self.assertEqual(loaded.count,2); lib.exz_free(C.byref(loaded))
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()),["app.exz"])
            self.assertNotEqual(lib.exz_write(os.fsencode(Path(d)/"bad.o"),C.byref(self.a),error,len(error)),0)

if __name__=="__main__": unittest.main(verbosity=2)
