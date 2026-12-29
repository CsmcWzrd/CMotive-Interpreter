#!/usr/bin/env python3
"""Host-independent launcher/matrix oracles; real Unix smoke lives in run receipts."""
import hashlib
import shutil
import struct
import tarfile
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_cmake as b
import windows_sdk_bootstrap as bootstrap


class BuildLauncherTests(unittest.TestCase):
    def test_architecture_aliases(self):
        for want, aliases in {
            "x86": ("Win32", "i386", "i686", "x86"),
            "x64": ("AMD64", "x86_64", "x64"),
            "arm32": ("ARM", "ARM32", "armv7l", "armhf", "armv8l"),
            "arm64": ("aarch64", "ARM64"),
        }.items():
            for alias in aliases:
                self.assertEqual(b.arch_name(alias), want)
        with self.assertRaises(ValueError):
            b.arch_name("not-a-machine")

    def test_windows_default_native_even_under_emulated_python(self):
        for name, machine in b.w.MACHINES.items():
            self.assertEqual(b.windows_targets("auto", machine), [name])
            self.assertEqual(b.windows_targets("all", machine), list(b.w.MACHINES))
        self.assertEqual(b.windows_targets("arm32", b.w.MACHINES["x64"]), ["ARM"])

    def test_windows_core_matrix_records_each_pair_and_fails_if_any_child_fails(self):
        args = b.parse(["windows", "--platform", "all", "--configuration", "all"])
        class FakeRun:
            def __init__(self, parent, **info):
                self.data = info
                self.commands = []
            def run(self, argv, **kwargs):
                self.commands.append(argv)
                return int(len(self.commands) == 3)
            def save(self): pass
            def close(self, status, **kwargs): self.data["status"] = status
        runs = []
        def make(*args, **kwargs):
            obj = FakeRun(*args, **kwargs)
            runs.append(obj)
            return obj
        with patch.object(b.os, "name", "nt"), patch.object(b.w, "native_machine", return_value=b.w.MACHINES["ARM64"]), patch.object(b, "Run", side_effect=make):
            self.assertEqual(b.windows_build(args), 1)
        r = runs[0]
        self.assertEqual(len(r.commands), 16)
        self.assertEqual(len({(p["platform"], p["configuration"]) for p in r.data["results"]}), 16)
        self.assertEqual(sum(p["effective_mode"] == "native" for p in r.data["results"]), 4)
        self.assertEqual(sum(p["exit"] != 0 for p in r.data["results"]), 1)
        self.assertEqual(r.data["status"], "MATRIX_FAILED")
        self.assertTrue(all("windows_vs2022.py" in str(c[1]) for c in r.commands))

    def test_windows_experimental_request_isolated_and_forwarded(self):
        args=b.parse(["windows","--platform","all","--experimental-portable-ldouble"])
        class FakeRun:
            def __init__(self,parent,**info):
                self.data=info
                self.commands=[]
            def run(self,argv,**kwargs):
                self.commands.append(argv);return 0
            def save(self):pass
            def close(self,status,**kwargs):self.data["status"]=status
        runs=[]
        def make(*args,**kwargs):
            r=FakeRun(*args,**kwargs);runs.append(r);return r
        with patch.object(b.os,"name","nt"),patch.object(b.w,"native_machine",return_value=b.w.MACHINES["ARM64"]),patch.object(b,"Run",side_effect=make):
            self.assertEqual(b.windows_build(args),0)
        r=runs[0]
        self.assertTrue(r.data["experimental_portable_ldouble_requested"])
        self.assertEqual(len(r.commands),4)
        self.assertTrue(all("--experimental-portable-ldouble" in c for c in r.commands))
        self.assertTrue(all("/portable-binary80/windows-build-receipt.json" in x["child_receipt"].replace("\\","/") for x in r.data["results"]))
        self.assertFalse(b.parse(["windows"]).experimental_portable_ldouble)
        self.assertFalse(b.parse(["unix"]).experimental_portable_ldouble)
        self.assertTrue(b.parse(["unix","--experimental-portable-ldouble"]).experimental_portable_ldouble)

    def test_windows_explicit_full_and_foreign_native_refused(self):
        for argv in (["--profile", "full"], ["--platform", "arm64", "--mode", "native"],
                     ["--platform", "all", "--prepare-sdk"], ["--platform", "all", "--manifest", "x.json"]):
            args = b.parse(["windows", *argv])
            with self.subTest(argv=argv), patch.object(b.os, "name", "nt"), patch.object(b.w, "native_machine", return_value=b.w.MACHINES["x64"]), self.assertRaises(ValueError):
                b.windows_build(args)

    def test_windows_prepare_options_and_native_release_gate(self):
        args = b.parse(["windows", "--platform", "ARM64", "--prepare-sdk", "--sdk-root", "SDK",
                        "--xz-archive", "XZ", "--xz-sha256", "a"*64, "--configuration", "Debug"])
        with patch.object(b.os, "name", "nt"), patch.object(b.w, "native_machine", return_value=b.w.MACHINES["ARM64"]):
            with self.assertRaises(ValueError):
                b.windows_build(args)

    def test_unix_arch_mismatch_and_full_macos_refused_before_commands(self):
        with patch.object(b, "unix_host", return_value=("Darwin", "arm64")), patch.object(b, "program") as prog:
            for argv in (["--arch", "x64"], ["--profile", "full"]):
                with self.assertRaises(ValueError):
                    b.unix_build(b.parse(["unix", *argv]))
            prog.assert_not_called()

    def test_linux_arm_full_requires_verified_sdk_input(self):
        with patch.object(b, "unix_host", return_value=("Linux", "arm32")), patch.object(b, "program") as prog:
            with self.assertRaises(ValueError):
                b.unix_build(b.parse(["unix", "--profile", "full"]))
            prog.assert_not_called()

    def test_native_provider_tools_require_fresh_full_linux_native_target(self):
        for system, arch, argv in (("Linux","x64",["--profile","core"]),
                                   ("Linux","x64",["--profile","full","--network-prefix","sdk"]),
                                   ("Linux","arm64",["--profile","full","--network-prefix","sdk"])):
            with self.subTest(system=system,arch=arch,argv=argv), patch.object(b,"unix_host",return_value=(system,arch)), patch.object(b,"program") as prog:
                with self.assertRaisesRegex(ValueError,"fresh Linux x64 or ARM64 full"):
                    b.unix_build(b.parse(["unix","--native-provider-build-tools",*argv]))
                prog.assert_not_called()

    def test_arm64_full_source_build_is_opt_in(self):
        with patch.object(b, "unix_host", return_value=("Linux", "arm64")), patch.object(b, "program", side_effect=RuntimeError("reached native tools")) as prog:
            with self.assertRaisesRegex(ValueError,"opt in"):
                b.unix_build(b.parse(["unix","--profile","full"]))
            prog.assert_not_called()
            with self.assertRaisesRegex(RuntimeError,"reached native tools"):
                b.unix_build(b.parse(["unix","--profile","full","--native-provider-build-tools"]))
            prog.assert_called_once()

    def test_native_provider_tool_selection_forwarded_to_isolated_recipe(self):
        import network_build
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/"3rd_party").mkdir();src=root/"3rd_party/build.py";src.write_text("fixture")
            class Run:
                directory=root/"private"
                commands=[]
                def run(self,argv): self.commands.append(argv)
            run=Run()
            with patch.object(b,"ROOT",root),patch.object(network_build,"source_inputs",return_value=[src]),patch.object(b,"program",side_effect=lambda name: Path("/native/bin/cmake" if name == "cmake" else "/native/bin/cc")):
                for arch in ("x64", "arm64"):
                    got=b.network_sdk(b.parse(["unix","--profile","full","--native-provider-build-tools","--cc","clang"]),run,"Linux",arch)
            self.assertEqual(len(run.commands),2)
            self.assertEqual(run.commands[0],run.commands[1])
            self.assertEqual(got,root/"private/dependencies/3rd_party/install")
            self.assertEqual(run.commands[-1][2:4],["--cc",Path("/native/bin/cc")])
            self.assertEqual(run.commands[-1][-3:],["--native-build-tools","--cmake-executable",Path("/native/bin/cmake")])

    def test_archive_rejects_traversal_and_links(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for i, name in enumerate(("../escape", "/absolute", "source/../escape", "source\\escape")):
                arc = root / f"{i}.zip"
                with zipfile.ZipFile(arc, "w") as z:
                    z.writestr(name, "bad")
                with self.assertRaises(ValueError):
                    b.unpack(arc, root / f"out{i}")
            archive = root / "link.zip"
            with zipfile.ZipFile(archive, "w") as z:
                info = zipfile.ZipInfo("source/link"); info.create_system = 3
                info.external_attr = 0o120777 << 16
                z.writestr(info, "../elsewhere")
            with self.assertRaises(ValueError):
                b.unpack(archive, root / "link")
            self.assertFalse((root / "escape").exists())

    def test_archive_preserves_executable_mode(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "valid.zip"
            info = zipfile.ZipInfo("source/configure"); info.create_system = 3
            info.external_attr = 0o100755 << 16
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr(info, "fixture")
            p = b.unpack(archive, root / "out")
            self.assertEqual((p / "configure").read_text(), "fixture")
            if sys.platform != "win32":
                self.assertEqual((p / "configure").stat().st_mode & 0o777, 0o755)

    def test_native_binary_machine_and_width(self):
        with tempfile.TemporaryDirectory() as td:
            file = Path(td) / "binary"
            for machine, width, arch in ((3, 1, "x86"), (62, 2, "x64"), (40, 1, "arm32"), (183, 2, "arm64")):
                for order in (1, 2):
                    data = bytearray(32); data[:4] = b"\x7fELF"; data[4:6] = bytes((width, order))
                    struct.pack_into(("<" if order == 1 else ">") + "H", data, 18, machine)
                    file.write_bytes(data)
                    self.assertEqual(b.binary_arch(file, "Linux"), arch)
                    data[4] = 3 - width
                    file.write_bytes(data)
                    with self.assertRaises(ValueError):
                        b.binary_arch(file, "Linux")
            for cpu, arch in ((0x01000007, "x64"), (0x0100000c, "arm64")):
                data = bytearray(32); data[:4] = b"\xcf\xfa\xed\xfe"
                struct.pack_into("<I", data, 4, cpu); file.write_bytes(data)
                self.assertEqual(b.binary_arch(file, "Darwin"), arch)
            file.write_bytes(b"MZ" + b"\0"*30)
            with self.assertRaises(ValueError):
                b.binary_arch(file, "Linux")

    def test_unix_offline_missing_xz_fails_without_download(self):
        with tempfile.TemporaryDirectory() as td, patch.object(b, "ROOT", Path(td)), patch.object(bootstrap.urllib.request, "build_opener") as network:
            root=Path(td)
            run=b.Run(root/"run", system="Darwin", architecture="arm64")
            with self.assertRaisesRegex(ValueError,"Offline SDK preparation"):
                b.lzma_sdk(b.parse(["unix","--offline"]),run,"Darwin","cmake","cc")
            self.assertEqual(run.data["commands"],[])
            network.assert_not_called()

    def test_unix_explicit_system_and_diagnostic_sdk_paths_do_not_download(self):
        with tempfile.TemporaryDirectory() as td, patch.object(bootstrap, "get_xz") as fetch:
            root=Path(td)
            for flag, mode in (("--system-lzma","system-sdk"),("--allow-linux-lzma-abi-shim","diagnostic-linux-abi-shim")):
                run=b.Run(root/"runs",system="Linux",architecture="x64")
                self.assertEqual(b.lzma_sdk(b.parse(["unix",flag,"--offline"]),run,"Linux","cmake","cc"),[])
                self.assertEqual(run.data["lzma"]["mode"],mode)
                self.assertFalse(run.data["lzma"]["source_built_this_run"])
                self.assertEqual(run.data["commands"],[])
            for system, args in (("Darwin",["--system-lzma"]), ("Linux",["--system-lzma","--xz-sha256","a"*64]),
                                 ("Linux",["--system-lzma","--allow-linux-lzma-abi-shim"]),
                                 ("Darwin",["--allow-linux-lzma-abi-shim"])):
                run=b.Run(root/"runs",system=system,architecture="arm64")
                with self.assertRaises(ValueError):
                    b.lzma_sdk(b.parse(["unix",*args]),run,system,"cmake","cc")
            fetch.assert_not_called()

    def test_unix_explicit_sdk_does_not_download(self):
        with tempfile.TemporaryDirectory() as td, patch.object(bootstrap,"get_xz") as fetch:
            root=Path(td); inc=root/"include";inc.mkdir()
            (inc/"lzma.h").write_text("fixture")
            lib=root/"liblzma.a";lib.write_bytes(b"fixture")
            run=b.Run(root/"run",system="Darwin",architecture="arm64")
            args=b.parse(["unix","--lzma-include",str(inc),"--lzma-library",str(lib),"--lzma-static"])
            flags=b.lzma_sdk(args,run,"Darwin","cmake","cc")
            self.assertIn("-DCMOTIVE_LZMA_STATIC:BOOL=ON",flags)
            self.assertEqual(run.data["lzma"]["mode"],"explicit-sdk")
            fetch.assert_not_called()

    @unittest.skipUnless(shutil.which("cmake") and shutil.which("cc") and sys.platform != "win32",
                         "native CMake and C compiler required for fixture execution")
    def test_unix_pinned_source_fixture_builds_and_runs_header_library_probe(self):
        # A tiny deliberately synthetic XZ-shaped fixture exercises the real
        # configure/build/install/link/run path, not the upstream XZ library.
        system, arch=b.unix_host()
        with tempfile.TemporaryDirectory(prefix="CMotive SDK fixture ") as td:
            root=Path(td)
            for mismatch in (False, True):
                with self.subTest(mismatch=mismatch):
                    src=root/("mismatch" if mismatch else "match");src.mkdir()
                    include=src/"src/liblzma/api";include.mkdir(parents=True)
                    (include/"lzma.h").write_text("#define LZMA_VERSION 50080052u\nunsigned int lzma_version_number(void);\n")
                    (src/"fixture.c").write_text("unsigned int lzma_version_number(void) { return "+("50080051u" if mismatch else "50080052u")+"; }\n")
                    (src/"CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.21)\nproject(SyntheticXZ C)\n"
                        "add_library(lzma STATIC fixture.c)\ninstall(TARGETS lzma ARCHIVE DESTINATION lib)\n"
                        "install(FILES src/liblzma/api/lzma.h DESTINATION include)\n")
                    cached=root/"build/unix-sdk-downloads";cached.mkdir(parents=True,exist_ok=True)
                    archive=cached/bootstrap.XZ_FILENAME
                    with tarfile.open(archive,"w:bz2") as tar:
                        tar.add(src,arcname="XZ-fixture")
                    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
                    run=b.Run(root/"runs",system=system,architecture=arch)
                    args=b.parse(["unix","--offline","--jobs","1"])
                    with patch.object(b,"ROOT",root), patch.object(bootstrap,"XZ_SHA256",digest), patch.object(bootstrap.urllib.request,"build_opener") as net:
                        if mismatch:
                            with self.assertRaises(RuntimeError):
                                b.lzma_sdk(args,run,system,b.program("cmake"),b.program("cc"))
                            self.assertNotIn("lzma",run.data)
                            self.assertEqual(run.data["commands"][-1]["exit"],1)
                        else:
                            flags=b.lzma_sdk(args,run,system,b.program("cmake"),b.program("cc"))
                            self.assertIn("-DCMOTIVE_LZMA_STATIC:BOOL=ON",flags)
                            self.assertEqual(run.data["lzma"]["mode"],"pinned-source")
                            self.assertTrue(run.data["lzma"]["header_library_version_match"])
                            self.assertEqual(run.data["lzma"]["native_version_number"],50080052)
                            self.assertEqual(len(run.data["commands"]),5)
                            self.assertTrue(all(row["exit"]==0 for row in run.data["commands"]))
                        net.assert_not_called()

    def test_unix_cache_separation_and_mismatch_fail_closed(self):
        with tempfile.TemporaryDirectory() as td, patch.object(bootstrap.urllib.request,"build_opener") as net:
            root=Path(td);win=root/"build/windows-sdk-downloads";unix=root/"build/unix-sdk-downloads"
            for p in (win,unix):p.mkdir(parents=True)
            valid=b"fixture archive";(win/bootstrap.XZ_FILENAME).write_bytes(valid)
            with patch.object(bootstrap,"XZ_SHA256",hashlib.sha256(valid).hexdigest()):
                with self.assertRaisesRegex(ValueError,"Offline SDK preparation"):
                    bootstrap.get_xz(root,True,cache_name="unix-sdk-downloads")
                (unix/bootstrap.XZ_FILENAME).write_bytes(b"corrupted")
                with self.assertRaisesRegex(ValueError,"archive mismatch"):
                    bootstrap.get_xz(root,False,cache_name="unix-sdk-downloads")
                self.assertEqual((unix/bootstrap.XZ_FILENAME).read_bytes(),b"corrupted")
                self.assertEqual(bootstrap.get_xz(root,True), (win/bootstrap.XZ_FILENAME).resolve())
            net.assert_not_called()

    def test_launcher_help_from_other_working_directory(self):
        if sys.platform == "win32":
            self.skipTest("Unix Bash wrapper")
        with tempfile.TemporaryDirectory(prefix="CMotive unrelated directory ") as td:
            child = subprocess.run(["bash", str(ROOT / "build-unix.bash"), "--help"], cwd=td, capture_output=True, text=True)
            self.assertEqual(child.returncode, 0, child.stderr)
            self.assertIn("--network-prefix", child.stdout)
            self.assertIn("--profile", child.stdout)
            self.assertIn("--offline", child.stdout)
            self.assertIn("--system-lzma", child.stdout)

    def test_batch_uses_script_location_and_propagates_exit(self):
        data = (ROOT / "build-windows.bat").read_bytes()
        self.assertIn(b'"%~dp0tools\\build_cmake.py" windows %*', data)
        self.assertIn(b"exit /b %CMOTIVE_EXIT%", data)
        self.assertIn(b"DisableDelayedExpansion", data)


if __name__ == "__main__":
    unittest.main()
