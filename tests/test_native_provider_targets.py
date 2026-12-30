#!/usr/bin/env python3
"""Native target contract tests; ARM64 header fixtures are not executed."""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "3rd_party"))
import backend_providers as b
import build
import relocate

NATIVE = {"target":"linux-x86_64", "native_targets":["linux-x86_64","linux-aarch64"]}
X64 = relocate.architecture_profile("x86_64",8,{"machine":62,"class":2,"encoding":1,"flags":0})
ARM64 = relocate.architecture_profile("aarch64",8,{"machine":183,"class":2,"encoding":1,"flags":0})

def argv(**kwargs):
    return argparse.Namespace(**({"native_build_tools":False,"fetch_only":False,"audit_sdk":None}|kwargs))

def mock_elf(path,machine,kind=3):
    # Header only. Never execute or distribute this as a compiled binary.
    h=bytearray(64)
    h[:7]=b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHI",h,16,kind,machine,1)
    struct.pack_into("<H",h,52,64)
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(h)

class NativeTargetTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('c++'), 'native C++ compiler unavailable')
    def test_icu_macro_prefix_avoids_assertion_path_false_positives(self):
        # Execute a real native C++ probe with the same recipe flag, preserving
        # the original file/line diagnostic macro and an independent data path.
        import shlex
        with tempfile.TemporaryDirectory(prefix='path-41-25-65-') as tmp:
            source = Path(tmp) / 'icu'
            unit = source / 'source/test/intltest/probe.cpp'
            unit.parent.mkdir(parents=True)
            unit.write_text('#include <cstdio>\nint main(){std::puts(__FILE__); return 0;}\n')
            exe = Path(tmp) / 'probe'
            flag = shlex.split(b.icu_macro_prefix_flag(source))
            self.assertEqual(len(flag), 1)
            subprocess.run(['c++', *flag, str(unit), '-o', str(exe)], check=True,
                           capture_output=True, timeout=30)
            out = subprocess.run([str(exe)], check=True, capture_output=True,
                                 text=True, timeout=10).stdout.strip()
            self.assertEqual(out, 'icu-source/test/intltest/probe.cpp')
            self.assertNotIn('41', out)
            self.assertNotIn('25', out)
            self.assertNotIn('65', out)

    def test_real_source_contract_matches_pinned_profiles(self):
        profile,_=b.contract(ROOT/"3rd_party")
        lock=json.loads((ROOT/"3rd_party/lock.json").read_text())
        self.assertEqual(b.target_contract(lock,profile),tuple(NATIVE["native_targets"]))

    def test_legacy_x64_and_malformed_dual_contract(self):
        self.assertEqual(b.target_contract({},{"target":"linux-x86_64"}),("linux-x86_64",))
        for lock,profile in [(NATIVE,{"target":"linux-x86_64"}),({"target":"linux-x86_64"},NATIVE),
                             (NATIVE,NATIVE|{"native_targets":["linux-aarch64"]}),
                             (NATIVE,NATIVE|{"target":"linux-aarch64"})]:
            with self.subTest(lock=lock,profile=profile), self.assertRaises(RuntimeError):
                b.target_contract(lock,profile)

    def test_opt_in_required_for_arm64_compilation(self):
        with patch.object(relocate,"native_profile",return_value=ARM64):
            with self.assertRaisesRegex(RuntimeError,"require --native-build-tools"):
                build.check_provider_target(NATIVE,NATIVE,argv())
            self.assertEqual(build.check_provider_target(NATIVE,NATIVE,argv(native_build_tools=True)),("linux-aarch64",ARM64))
            self.assertEqual(build.check_provider_target(NATIVE,NATIVE,argv(fetch_only=True))[0],"linux-aarch64")
            self.assertEqual(build.check_provider_target(NATIVE,NATIVE,argv(audit_sdk=Path("sdk")))[0],"linux-aarch64")
            with self.assertRaisesRegex(RuntimeError,"unsupported"):
                build.check_provider_target({},{"target":"linux-x86_64"},argv(native_build_tools=True))

    def test_x64_default_unchanged_and_other_arch_refused(self):
        with patch.object(relocate,"native_profile",return_value=X64):
            self.assertEqual(build.check_provider_target(NATIVE,NATIVE,argv()),("linux-x86_64",X64))
        profile=relocate.architecture_profile("armv7l",4,{"machine":40,"class":1,"encoding":1,"flags":0x5000400})
        with patch.object(relocate,"native_profile",return_value=profile), self.assertRaisesRegex(RuntimeError,"unsupported"):
            build.check_provider_target(NATIVE,NATIVE,argv(native_build_tools=True))

    def test_mixed_machine_and_malformed_payload_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            prefix=Path(td)
            lib="lib/libicuuc.so.79";inventory={lib:"not-used"}
            names=[lib,"bin/cmotive-backend-probe","bin/cmotive-network-probe","bin/curl","bin/openssl","lib/libcurl.so","lib/libsqlite3.so"]
            for name in names: mock_elf(prefix/name,183)
            self.assertEqual(b.verify_native_payload(prefix,inventory,{"native_elf_profile":ARM64},ARM64),ARM64)
            with self.assertRaisesRegex(RuntimeError,"loader ABI"):
                b.verify_native_payload(prefix,inventory,{"native_elf_profile":X64},ARM64)
            for name in [lib,"lib/libsqlite3.so","bin/curl","lib/libextra.so"]:
                with self.subTest(name=name):
                    mock_elf(prefix/name,62)
                    with self.assertRaisesRegex(RuntimeError,"differs from native host"):
                        b.verify_native_payload(prefix,inventory,{"native_elf_profile":ARM64},ARM64)
                    mock_elf(prefix/name,183)
            (prefix/lib).write_bytes(b"not an ELF")
            with self.assertRaisesRegex(RuntimeError,"ELF header"):
                b.verify_native_payload(prefix,inventory,{"native_elf_profile":ARM64},ARM64)

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("cc"),"needs native Linux C compiler")
    def test_actual_native_compiler_output_and_foreign_header(self):
        measured=relocate.native_profile()
        with tempfile.TemporaryDirectory() as td:
            prefix=Path(td);src=prefix/"main.c";src.write_text("int main(void){return 0;}\n")
            exe=prefix/"native"
            subprocess.run(["cc",str(src),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True)
            names=["lib/libxml2.so.16","bin/cmotive-backend-probe","bin/cmotive-network-probe","bin/curl","bin/openssl","lib/libcurl.so","lib/libsqlite3.so"]
            for name in names:
                p=prefix/name;p.parent.mkdir(exist_ok=True);shutil.copyfile(exe,p)
            inv={names[0]: "fixture"}
            self.assertEqual(b.verify_native_payload(prefix,inv,{"native_elf_profile":measured},measured),measured)
            mock_elf(prefix/names[0],183 if measured["machine"]==62 else 62)
            with self.assertRaisesRegex(RuntimeError,"differs from native host"):
                b.verify_native_payload(prefix,inv,{"native_elf_profile":measured},measured)
if __name__=="__main__": unittest.main()
