#!/usr/bin/env python3
"""Host-independent Windows build-layout and SDK preflight oracles."""
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("windows_vs2022", ROOT / "tools/windows_vs2022.py")
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
NS = {"m": "http://schemas.microsoft.com/developer/msbuild/2003"}


def make_pe(path, machine, dll=True, wrong_width=False):
    # Synthetic structural test fixtures, not loadable programs.
    data = bytearray(256)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<H", data, 68, machine)
    struct.pack_into("<HH", data, 84, 2, 2 | (0x2000 if dll else 0))
    wide = machine in (0x8664, 0xAA64)
    struct.pack_into("<H", data, 88, 0x20B if wide != wrong_width else 0x10B)
    path.write_bytes(data)


def ar_member(name, data):
    assert len(name) <= 16
    header = name.ljust(16) + b"0".ljust(12) + b"0".ljust(6) + b"0".ljust(6) + b"0".ljust(8)
    header += str(len(data)).encode().ljust(10) + b"`\n"
    return header + data + (b"\n" if len(data) % 2 else b"")


def make_lib(path, machines):
    data = bytearray(b"!<arch>\n")
    data += ar_member(b"/", b"table")
    data += ar_member(b"//", b"long-name.obj\n")
    for i, machine in enumerate(machines):
        obj = bytearray(20)
        if i % 2:
            obj[:4] = b"\0\0\xff\xff"
            struct.pack_into("<H", obj, 6, machine)
        else:
            struct.pack_into("<H", obj, 0, machine)
        data += ar_member(b"/0", obj)
    path.write_bytes(data)


class WindowsBuildTests(unittest.TestCase):
    def test_four_pe_machines_and_kinds(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "runtime.dll"
            for name, machine in w.MACHINES.items():
                for dll in (True, False):
                    with self.subTest(platform=name, dll=dll):
                        make_pe(p, machine, dll=dll)
                        self.assertEqual(w.pe_machine(p, dll), machine)
                        with self.assertRaises(ValueError):
                            w.pe_machine(p, not dll)

    def test_reject_elf_malformed_pe_and_wrong_width(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "runtime.dll"
            for data in (b"\x7fELF" + b"\0"*300, b"MZ", b"MZ"+b"\0"*60):
                p.write_bytes(data)
                with self.assertRaises(ValueError):
                    w.pe_machine(p, True)
            make_pe(p, w.MACHINES["ARM64"], wrong_width=True)
            with self.assertRaises(ValueError):
                w.pe_machine(p, True)

    def test_coff_regular_and_import_members(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "runtime.lib"
            for machine in w.MACHINES.values():
                make_lib(p, [machine, machine])
                self.assertEqual(w.archive_machines(p), {machine})
            make_lib(p, [w.MACHINES["Win32"], w.MACHINES["x64"]])
            self.assertEqual(w.archive_machines(p), {w.MACHINES["Win32"], w.MACHINES["x64"]})

    def test_coff_reject_truncated_unknown_empty(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "runtime.lib"
            for data in (b"!<arch>\n", b"not a lib", b"!<arch>\n"+ar_member(b"/0", b"short")):
                p.write_bytes(data)
                with self.assertRaises(ValueError):
                    w.archive_machines(p)
            make_lib(p, [0xFFFE])
            with self.assertRaises(ValueError):
                w.archive_machines(p)

    def test_modes_never_conflate_cross_and_native(self):
        for host in w.MACHINES.values():
            for target in w.MACHINES.values():
                self.assertEqual(w.resolve_mode("auto", host, target),
                                 "native" if host == target else "compile-only")
                self.assertEqual(w.resolve_mode("compile-only", host, target), "compile-only")
                self.assertEqual(w.resolve_mode("runnable", host, target), "runnable")
                if host != target:
                    with self.assertRaises(ValueError):
                        w.resolve_mode("native", host, target)

    def create_sdk(self, root, platform="x64", config="Release", static=False):
        (root / "parrot/include/parrot").mkdir(parents=True)
        (root / "lzma/include/lzma").mkdir(parents=True)
        for f in ("parrot/include/parrot/api.h", "parrot/include/parrot/config.h",
                  "lzma/include/lzma.h", "lzma/include/lzma/version.h"):
            (root / f).write_text("test")
        machine = w.MACHINES[platform]
        make_pe(root / "parrot/libparrot.dll", machine)
        make_pe(root / "parrot/parrot.exe", machine, dll=False)
        make_pe(root / "lzma/liblzma.dll", machine)
        make_lib(root / "parrot/parrot.lib", [machine, machine])
        make_lib(root / "lzma/liblzma.lib", [machine])
        d = {"format":1,"platform":platform,"configuration":config,
             "parrot_source":"parrot","parrot_library":"parrot/parrot.lib",
             "parrot_runtime":"parrot/libparrot.dll","lzma_include":"lzma/include",
             "lzma_library":"lzma/liblzma.lib","lzma_runtime":None if static else "lzma/liblzma.dll",
             "lzma_static":static}
        p = root / "SDK file.json"
        p.write_text(json.dumps(d))
        return p, d

    def test_manifest_all_architectures_with_spaces_and_static(self):
        for platform in w.MACHINES:
            for static in (True, False):
                with self.subTest(platform=platform, static=static), tempfile.TemporaryDirectory(prefix="CMotive SDK ") as td:
                    p, d = self.create_sdk(Path(td), platform, "Debug", static)
                    sdk = w.read_sdk(p, platform, "Debug", "native")
                    self.assertEqual(sdk["lzma_static"], static)
                    self.assertEqual(sdk["manifest"], p.resolve())

    def test_sdk_reject_wrong_machine_and_configuration(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p, d = self.create_sdk(root)
            with self.assertRaises(ValueError):
                w.read_sdk(p, "ARM64", "Release", "compile-only")
            with self.assertRaises(ValueError):
                w.read_sdk(p, "x64", "Debug", "compile-only")
            make_lib(root / "parrot/parrot.lib", [w.MACHINES["x64"], w.MACHINES["ARM64"]])
            with self.assertRaises(ValueError):
                w.read_sdk(p, "x64", "Release", "compile-only")

    def test_sdk_reject_wrong_dll_kind_and_missing_runnable_tool(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p, d = self.create_sdk(root)
            (root / "parrot/parrot.exe").unlink()
            w.read_sdk(p, "x64", "Release", "compile-only")
            with self.assertRaises(ValueError):
                w.read_sdk(p, "x64", "Release", "native")
            make_pe(root / "parrot/libparrot.dll", w.MACHINES["x64"], dll=False)
            with self.assertRaises(ValueError):
                w.read_sdk(p, "x64", "Release", "compile-only")

    def test_sdk_reject_invalid_manifest_and_static_runtime(self):
        with tempfile.TemporaryDirectory() as td:
            p, d = self.create_sdk(Path(td))
            d["lzma_static"] = True
            p.write_text(json.dumps(d))
            with self.assertRaises(ValueError):
                w.read_sdk(p, "x64", "Release", "native")
            p.write_text('{"format":1,"format":1}')
            with self.assertRaises(ValueError):
                w.read_sdk(p, "x64", "Release", "native")

    def test_config_argument_matrix(self):
        for platform, machine in w.MACHINES.items():
            for configuration in w.CONFIGS:
                with self.subTest(platform=platform, configuration=configuration), tempfile.TemporaryDirectory(prefix="SDK with spaces ") as td:
                    p, d = self.create_sdk(Path(td), platform, configuration)
                    sdk = w.read_sdk(p, platform, configuration, "compile-only")
                    for mode in ("native", "compile-only", "runnable"):
                        args = w.config_args(ROOT, Path(td) / "build dir", platform, configuration, mode, sdk, "v143")
                        self.assertEqual(args[args.index("-A")+1], platform)
                        self.assertIn("-DCMAKE_CONFIGURATION_TYPES:STRING="+configuration, args)
                        self.assertIn("-DCMAKE_TRY_COMPILE_CONFIGURATION:STRING="+configuration, args)
                        self.assertIn("-DCMOTIVE_ENABLE_NETWORK:BOOL=OFF", args)
                        self.assertIn("-DCMOTIVE_WINDOWS_COMPILE_ONLY:BOOL="+("ON" if mode=="compile-only" else "OFF"), args)
                        self.assertIn("-DCMOTIVE_ENABLE_TESTS:BOOL="+("OFF" if mode=="compile-only" else "ON"), args)
                        self.assertIn("-DPARROT_LIBRARY:FILEPATH="+str(sdk["parrot_library"]), args)

    def test_solution_matrix_and_project_files(self):
        sln = (ROOT / "CMotive-Interpreter.sln").read_text()
        project = ET.parse(ROOT / "windows/CMotive-Interpreter.vcxproj").getroot()
        found = {n.get("Include") for n in project.findall(".//m:ProjectConfiguration", NS)}
        expected = {f"{c}|{a}" for c in w.CONFIGS for a in w.MACHINES}
        self.assertEqual(found, expected)
        guid = project.findtext(".//m:ProjectGuid", namespaces=NS)
        for item in expected:
            self.assertIn(f"{item} = {item}", sln)
            self.assertIn(f"{guid}.{item}.ActiveCfg = {item}", sln)
            self.assertIn(f"{guid}.{item}.Build.0 = {item}", sln)
        for tag in ("ClCompile", "ClInclude", "None"):
            for n in project.findall(f".//m:{tag}", NS):
                self.assertTrue((ROOT / "windows" / n.get("Include").replace("\\", "/")).resolve().is_file(), n.get("Include"))
        for tag, action in (("NMakeBuildCommandLine","build"),("NMakeReBuildCommandLine","rebuild"),("NMakeCleanCommandLine","clean")):
            cmd = project.findtext(".//m:"+tag, namespaces=NS)
            self.assertIn('--platform "$(Platform)"', cmd)
            self.assertIn('--configuration "$(Configuration)"', cmd)
            self.assertTrue(cmd.endswith("--action "+action))

    def test_presets_cover_all_pairs_and_modes(self):
        data = json.loads((ROOT / "CMakePresets.json").read_text())
        rows = [p for p in data["configurePresets"] if p["name"].startswith("windows-vs2022-")]
        self.assertEqual(len(rows), 32)
        actual = {(p["architecture"], p["cacheVariables"]["CMAKE_CONFIGURATION_TYPES"],
                   p["cacheVariables"]["CMOTIVE_WINDOWS_COMPILE_ONLY"]) for p in rows}
        self.assertEqual(actual, {(a,c,m) for a in w.MACHINES for c in w.CONFIGS for m in ("ON","OFF")})
        names = {p["name"] for p in rows}
        self.assertEqual(len(names), 32)
        builds = {p["configurePreset"] for p in data["buildPresets"] if p["name"].startswith("windows-vs2022-")}
        self.assertEqual(names, builds)
        tests = {p["configurePreset"] for p in data["testPresets"] if p["name"].startswith("windows-vs2022-")}
        self.assertEqual(tests, {p["name"] for p in rows if p["cacheVariables"]["CMOTIVE_WINDOWS_COMPILE_ONLY"] == "OFF"})

    def test_ctest_skip_never_counted_as_pass(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/"ctest.xml"
            p.write_text('<testsuite><testcase name="a"/><testcase name="b"><skipped/></testcase></testsuite>')
            self.assertEqual(w.ctest_results(p), {"executed_passed":1,"skipped":["b"],"total":2})
            p.write_text('<testsuite><testcase name="a"><failure/></testcase></testsuite>')
            with self.assertRaises(ValueError):
                w.ctest_results(p)


if __name__ == "__main__":
    unittest.main(verbosity=2)
