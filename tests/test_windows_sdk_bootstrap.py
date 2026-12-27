"""Host-independent tests for missing-manifest recovery; not Windows build qualification."""
import hashlib
import json
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock, ANY
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import windows_sdk_bootstrap as b
import build_cmake as c


class BootstrapTests(unittest.TestCase):
    def test_native_release_only_all_machine_combinations(self):
        for platform, target in b.w.MACHINES.items():
            for host in b.w.MACHINES.values():
                for cfg in b.w.CONFIGS:
                    for mode in ("native", "runnable", "compile-only"):
                        for toolset in ("auto", "v143", "v145", "ClangCL"):
                            for action in ("configure", "build", "rebuild", "clean"):
                                self.assertEqual(b.eligible(platform, cfg, mode, toolset, action, host),
                                                 target == host and cfg == "Release" and mode != "compile-only"
                                                 and toolset != "ClangCL" and action != "clean")

    def test_existing_manifest_never_fetches_or_replaces(self):
        with tempfile.TemporaryDirectory() as td:
            manifest = Path(td)/"Release.json"
            manifest.write_text("invalid; not silently overwritten")
            with patch.object(b, "developer_environment") as vs, patch.object(b, "get_xz") as xz:
                self.assertIsNone(b.prepare(manifest, "ARM64", 4, b.w.MACHINES["ARM64"], False, Mock()))
                vs.assert_not_called(); xz.assert_not_called()
            self.assertEqual(manifest.read_text(), "invalid; not silently overwritten")

    def test_offline_missing_archive(self):
        with tempfile.TemporaryDirectory() as td, patch.object(b.urllib.request, "build_opener") as net:
            with self.assertRaisesRegex(ValueError, "Offline SDK preparation"):
                b.get_xz(Path(td), True)
            net.assert_not_called()

    def test_verified_bundled_and_cached_archive(self):
        payload = b"test fixture source bytes"
        with tempfile.TemporaryDirectory() as td, patch.object(b, "XZ_SHA256", hashlib.sha256(payload).hexdigest()), patch.object(b.urllib.request, "build_opener") as net:
            root=Path(td)
            for parent in (root/"vendor", root/"build/windows-sdk-downloads"):
                parent.mkdir(parents=True, exist_ok=True)
                p=parent/b.XZ_FILENAME
                p.write_bytes(payload)
                self.assertEqual(b.get_xz(root, True), p.resolve())
                p.write_bytes(b"corrupt")
                with self.assertRaisesRegex(ValueError, "archive mismatch"):
                    b.get_xz(root, False)
                self.assertEqual(p.read_bytes(), b"corrupt")
                p.unlink()
            net.assert_not_called()

    def download(self, payload, digest, *, maximum=b.MAX_BYTES, final_url=b.XZ_URL):
        class FakeResponse(io.BytesIO):
            def geturl(self): return final_url
        with tempfile.TemporaryDirectory() as td, patch.object(b, "XZ_SHA256", digest), patch.object(b, "MAX_BYTES", maximum):
            root=Path(td)
            resp=FakeResponse(payload)
            net=Mock(); net.open.return_value=resp
            with patch.object(b.urllib.request, "build_opener", return_value=net):
                if final_url.startswith("https:") and len(payload) <= maximum and hashlib.sha256(payload).hexdigest() == digest:
                    p=b.get_xz(root); self.assertEqual(p.read_bytes(), payload)
                    self.assertEqual(b.get_xz(root, True),p)
                    net.open.assert_called_once_with(b.XZ_URL, timeout=60)
                else:
                    with self.assertRaises(ValueError): b.get_xz(root)
                    self.assertFalse((root/"build/windows-sdk-downloads"/b.XZ_FILENAME).exists())
                self.assertFalse(list((root/"build/windows-sdk-downloads").glob(".xz-download-*")))

    def test_download_pin_size_and_https(self):
        payload=b"source"
        digest=hashlib.sha256(payload).hexdigest()
        self.download(payload,digest)
        self.download(payload,"0"*64)
        self.download(payload,digest,maximum=2)
        self.download(payload,digest,final_url="http://example.invalid/file")
        with self.assertRaisesRegex(ValueError,"non-HTTPS"):
            b.HttpsRedirect().redirect_request(urllib.request.Request(b.XZ_URL),None,302,"",{},"http://example.invalid/")

    def test_env_parser_preserves_unicode_equals_and_ignores_drive_entries(self):
        raw="=C:=C:\\foo\r\nPath=C:\\Program Files\\工具;C:\\bin\r\nVCToolsVersion=14.44\r\nX=a=b\r\n".encode("utf-16-le")
        data=b.parse_environment(raw)
        self.assertEqual(data["PATH"],"C:\\Program Files\\工具;C:\\bin")
        self.assertEqual(data["VCTOOLSVERSION"],"14.44")
        self.assertEqual(data["X"],"a=b")
        self.assertNotIn("",data)

    def test_dev_prompt_arch_gate_case_insensitive(self):
        env={"VisualStudioVersion":"17.14","VCToolsVersion":"14.44.35207",
             "VSCMD_ARG_TGT_ARCH":"arm64","PATH":"bin","VSINSTALLDIR":"VS"}
        with patch.object(b.shutil,"which",return_value="tool"):
            self.assertTrue(b.valid_dev_env(env,"ARM64","v143"))
            self.assertFalse(b.valid_dev_env(env,"x64"))
            self.assertFalse(b.valid_dev_env(env,"ARM64","v145"))
            new={**env,"VisualStudioVersion":"18.0","VCToolsVersion":"14.50.35717"}
            self.assertTrue(b.valid_dev_env(new,"ARM64","auto"))
            self.assertTrue(b.valid_dev_env(new,"ARM64","v145"))
            self.assertFalse(b.valid_dev_env(new,"ARM64","v143"))
            legacy={**new,"VCToolsVersion":"14.44.35207"}
            self.assertTrue(b.valid_dev_env(legacy,"ARM64","v143"))
            self.assertFalse(b.valid_dev_env({**new,"VisualStudioVersion":"17.14"},"ARM64"))
            self.assertFalse(b.valid_dev_env({**new,"VCToolsVersion":"14.49"},"ARM64"))
            self.assertFalse(b.valid_dev_env({**new,"VisualStudioVersion":"19.0"},"ARM64"))

    def test_selected_generator_and_toolset_bind_instance(self):
        with patch.object(b.shutil,"which",return_value="tool"):
            for major,compiler,family in ((17,"14.44.35207","v143"), (18,"14.50.35717","v145"),(18,"14.44.35207","v143")):
                for target in b.w.MACHINES:
                    env={"VisualStudioVersion":f"{major}.0","VCToolsVersion":compiler,
                         "VSCMD_ARG_TGT_ARCH":b.ARCH[target],"VSCMD_ARG_HOST_ARCH":"arm64",
                         "PATH":"bin","VSINSTALLDIR":"VS Community"}
                    chosen=b.selected_toolchain(env,target)
                    self.assertEqual(chosen["toolset"],family)
                    self.assertEqual(chosen["generator"], b.VS_GENERATORS[major])
                    self.assertEqual(chosen["toolset_spec"],family+",version="+compiler)
                    self.assertEqual(chosen["target"],target)
                    self.assertIn("-DCMAKE_GENERATOR_INSTANCE:PATH=VS Community", b.generator_args(chosen))

    def test_initialized_vs_prompt_discovers_bundled_complete_cmake_pair(self):
        with tempfile.TemporaryDirectory(prefix="VS bundle ") as td:
            root = Path(td)
            tools = root / "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin"
            tools.mkdir(parents=True)
            (tools / "cmake.exe").touch()
            env = {"VisualStudioVersion": "17.14", "VCToolsVersion": "14.44",
                   "VSCMD_ARG_TGT_ARCH": "arm64", "Path": "fixture", "VSINSTALLDIR": str(root)}
            with patch.dict(os.environ, env, clear=True), patch.object(b.shutil, "which", return_value="tool"), patch.object(b, "vswhere_path") as vswhere:
                self.assertEqual(b.developer_environment("ARM64", b.w.MACHINES["ARM64"])["PATH"], "fixture")
                (tools / "ctest.exe").touch()
                got = b.developer_environment("ARM64", b.w.MACHINES["ARM64"])
                self.assertEqual(got["PATH"], os.pathsep.join([str(tools), "fixture"]))
                self.assertEqual(b.with_bundled_cmake(got)["PATH"], got["PATH"])
                vswhere.assert_not_called()

    @staticmethod
    def dev_env(root, major=18, vc="14.50.35717", host="arm64", path="fixture"):
        return {"VISUALSTUDIOVERSION":f"{major}.0","VCTOOLSVERSION":vc,
                "VSCMD_ARG_TGT_ARCH":"arm64","VSCMD_ARG_HOST_ARCH":host,
                "VSINSTALLDIR":str(root),"PATH":path}

    def test_cmake_2026_rejects_old_generator_and_chooses_matching_pair(self):
        from types import SimpleNamespace
        env=self.dev_env("VS",path=os.pathsep.join(["old","new"]))
        def lookup(name,*,path=None):
            if name in ("cl.exe","nmake.exe"):return "tool"
            return str(Path(path)/name)
        def caps(command,**kw):
            is_new=command[0]=="new/cmake"
            return SimpleNamespace(stdout=json.dumps({"version":{"major":4 if is_new else 3,"minor":2 if is_new else 31},
                "generators":[{"name": b.VS_GENERATORS[18 if is_new else 17]}]}).encode())
        with patch.object(b,"developer_environment",return_value=env) as developer,patch.object(b.shutil,"which",side_effect=lookup),patch.object(b.subprocess,"run",side_effect=caps):
            cmake,ctest,got=b.cmake_tools("ARM64",b.w.MACHINES["ARM64"],True)
            self.assertEqual((cmake,ctest),("new/cmake","new/ctest"))
            developer.assert_called_once_with("ARM64",b.w.MACHINES["ARM64"],"auto",diagnostics=None,accept=ANY)
            self.assertEqual(got["VSINSTALLDIR"],"VS")

    def test_runnable_cmake_lookup_refuses_missing_ctest(self):
        env=self.dev_env("VS")
        with patch.object(b.shutil,"which",side_effect=lambda name, **kwargs: None if name=="ctest" else "tool"), patch.object(b,"developer_environment",return_value=env):
            with self.assertRaisesRegex(ValueError,"matching CTest"):
                b.cmake_tools("ARM64",b.w.MACHINES["ARM64"],True)

    def test_vs_discovery_2026_native_host_then_amd64_host_fallback(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory(prefix="VS test ") as td:
            root=Path(td); init=root/"Common7/Tools/VsDevCmd.bat"
            init.parent.mkdir(parents=True);init.write_text("fixture")
            (root/"VC/Tools/MSVC/14.50.35717").mkdir(parents=True)
            environment=(b.ENV_MARKER+"\r\n"+"\r\n".join(k+"="+v for k,v in self.dev_env(root,host="amd64").items())).encode("utf-16-le")
            metadata=json.dumps([{"installationPath":str(root),"installationVersion":"18.0.0","isComplete":True}]).encode()
            outcomes=[SimpleNamespace(stdout=metadata,returncode=0),
                      SimpleNamespace(stdout=b"",returncode=1),
                      SimpleNamespace(stdout=environment,returncode=0)]
            with patch.dict(os.environ,{"PATH":"test","SystemRoot":"C:/Windows"},clear=True),patch.object(b,"vswhere_path",return_value=root/"vswhere.exe"),patch.object(b.shutil,"which",return_value="tool"),patch.object(b.subprocess,"run",side_effect=outcomes) as run:
                got=b.developer_environment("ARM64",b.w.MACHINES["ARM64"])
                self.assertEqual(got["VSCMD_ARG_TGT_ARCH"],"arm64")
                self.assertEqual(got["VISUALSTUDIOVERSION"],"18.0")
                calls=run.call_args_list
                self.assertIn("[17.0,19.0)",calls[0].args[0])
                self.assertNotIn("-requires",calls[0].args[0])
                self.assertIn("-arch=arm64 -host_arch=arm64 -vcvars_ver=14.50.35717",calls[1].args[0])
                self.assertIn("-arch=arm64 -host_arch=amd64 -vcvars_ver=14.50.35717",calls[2].args[0])

    def test_explicit_v143_on_vs2026_does_not_select_v145(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for version in ("14.44.35207","14.50.35717"):
                (root/"VC/Tools/MSVC"/version).mkdir(parents=True)
            self.assertEqual(b.installed_toolsets(root,18,"v143"),["14.44.35207","14.44"])
            self.assertEqual(b.installed_toolsets(root,18,"v145"),["14.50.35717","14.50",None])
            self.assertEqual(b.installed_toolsets(root,18,"auto"),["14.50.35717","14.50","14.44.35207","14.44",None])
            self.assertEqual(b.installed_toolsets(root,17,"v145"),[])

    def test_discovery_vs2022_and_legacy_v143_on_vs2026(self):
        from types import SimpleNamespace
        for major in (17,18):
            with self.subTest(major=major), tempfile.TemporaryDirectory() as td:
                root=Path(td); init=root/"Common7/Tools/VsDevCmd.bat"
                init.parent.mkdir(parents=True);init.touch()
                (root/"VC/Tools/MSVC/14.44.35207").mkdir(parents=True)
                if major==18:(root/"VC/Tools/MSVC/14.50.35717").mkdir()
                environment=(b.ENV_MARKER+"\r\n"+"\r\n".join(k+"="+v for k,v in self.dev_env(root,major=major,vc="14.44.35207").items())).encode("utf-16-le")
                with patch.dict(os.environ,{"PATH":"test"},clear=True),patch.object(b,"discover_instances",return_value=[((major,0,0),root)]),patch.object(b.shutil,"which",return_value="tool"),patch.object(b.subprocess,"run",return_value=SimpleNamespace(stdout=environment,returncode=0)) as run:
                    got=b.developer_environment("ARM64",b.w.MACHINES["ARM64"],"v143")
                    self.assertIn("-vcvars_ver=14.44.35207",run.call_args.args[0])
                    self.assertEqual(b.selected_toolchain(got,"ARM64","v143")["generator"],b.VS_GENERATORS[major])

    def test_discovery_prefers_ide_instance_if_both_installed(self):
        from types import SimpleNamespace
        rows=[{"installationPath":"new","installationVersion":"18.0.0","isComplete":True,"isLaunchable":False},
              {"installationPath":"old","installationVersion":"17.14.0"},
              {"installationPath":"incomplete","installationVersion":"18.1.0","isComplete":False},
              {"installationPath":"preview","installationVersion":"18.2.0","isPrerelease":True}]
        with patch.object(b,"vswhere_path",return_value=Path("vswhere.exe")),patch.object(b.subprocess,"run",return_value=SimpleNamespace(stdout=json.dumps(rows).encode())):
            self.assertEqual([str(p) for _,p in b.discover_instances({"VSINSTALLDIR":"old"})],["old","new"])
            self.assertEqual([str(p) for _,p in b.discover_instances({})],["new","old"])

    def test_missing_every_compiler_has_actionable_error(self):
        with patch.dict(os.environ,{"PATH":"fixture"},clear=True),patch.object(b,"discover_instances",return_value=[]):
            with self.assertRaisesRegex(ValueError,"VS 2022/2026 ARM64.*Microsoft.VisualStudio.Component.VC.Tools.ARM64"):
                b.developer_environment("ARM64",b.w.MACHINES["ARM64"])


    def test_raw_cmd_quotes_marker_and_diagnostic(self):
        with tempfile.TemporaryDirectory(prefix="VS Unicode 工具 ") as td:
            init=Path(td)/"VsDevCmd.bat";init.touch()
            command=Path(td)/"cmd.exe"
            out=("chatter=fake\r\n"+b.ENV_MARKER+"  \r\nPath=C:\\工具\r\nVCToolsVersion=14.50.1\\\r\n").encode("utf-16-le")
            completed=subprocess.CompletedProcess([],0,out,"developer output".encode("utf-16-le"))
            with patch.object(b.subprocess,"run",return_value=completed) as run:
                code,env,diag=b.attempt_setup(command,init,["-arch=arm64","-host_arch=arm64"],{"PATH":"original"})
                self.assertEqual(code,0); self.assertEqual(env,{"PATH":"C:\\工具","VCTOOLSVERSION":"14.50.1"})
                self.assertEqual(diag,"developer output")
                argv=run.call_args.args[0]
                self.assertIsInstance(argv,str)
                self.assertIn('/s /c "call "%CMOTIVE_VS_INIT%" -arch=arm64 -host_arch=arm64',argv)
                self.assertNotIn(str(init),argv)
                self.assertEqual(run.call_args.kwargs["env"]["CMOTIVE_VS_INIT"],str(init))
                self.assertEqual(run.call_args.kwargs["executable"],str(command))
            self.assertEqual(b.parse_environment(b"PATH=fake",require_marker=True),{})
            with self.assertRaisesRegex(ValueError,"Unsafe developer command"):
                b.setup_command(command,["-arch=arm64&echo"])

    def test_vcvars_fallback_from_native_failure_and_missing_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for init in (root/"Common7/Tools/VsDevCmd.bat",root/"VC/Auxiliary/Build/vcvarsall.bat"):
                init.parent.mkdir(parents=True,exist_ok=True);init.touch()
            compiler=root/"VC/Tools/MSVC/14.50.35717/bin/Hostarm64/arm64/cl.exe"
            compiler.parent.mkdir(parents=True);compiler.touch()
            env={"PATH":str(compiler.parent)}
            records=[]
            def lookup(name,**kw):return str(compiler) if name=="cl.exe" else "nmake"
            with patch.dict(os.environ,{"PATH":"fixture"},clear=True),patch.object(b,"discover_instances",return_value=[((18,0,0),root)]),patch.object(b.shutil,"which",side_effect=lookup),patch.object(b,"attempt_setup",side_effect=[(1,{},"native VsDevCmd failed"),(0,env,"vcvars passed")]) as attempt:
                found=b.developer_environment("ARM64",b.w.MACHINES["ARM64"],diagnostics=records)
                self.assertEqual(found["VCTOOLSVERSION"],"14.50.35717")
                self.assertEqual(found["VSCMD_ARG_TGT_ARCH"],"arm64")
                self.assertEqual(found["VSINSTALLDIR"],str(root))
                self.assertEqual(attempt.call_args_list[1].args[2],["arm64","-vcvars_ver=14.50.35717"])
                self.assertTrue(any(r.get("initializer_diagnostic")=="native VsDevCmd failed" for r in records))
                self.assertEqual(records[-1]["status"],"SELECTED")
                # Conflicting metadata never silently overwritten.
                mismatch=b.complete_vcvars_environment(dict(env,VSCMD_ARG_TGT_ARCH="x86"),root,18)
                self.assertFalse(b.valid_dev_env(mismatch,"ARM64"))
            # Unbound compiler must not be used to manufacture metadata.
            with patch.object(b.shutil,"which",return_value="outside/cl.exe"):
                self.assertEqual(b.complete_vcvars_environment(env,root,18),env)

    def test_real_compiler_path_identity_all_targets(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);version="14.50.35717"
            for hostdir,host in (("Hostarm64","arm64"),("Hostx64","amd64"),("Hostx86","x86")):
                for platform,target in (("ARM64","arm64"),("ARM","arm"),("x64","x64"),("Win32","x86")):
                    with self.subTest(host=host,platform=platform):
                        cl=root/"VC/Tools/MSVC"/version/"bin"/hostdir/target/"cl.exe"
                        cl.parent.mkdir(parents=True,exist_ok=True);cl.touch()
                        env=self.dev_env(root,host=host);env["VSCMD_ARG_TGT_ARCH"]=b.ARCH[platform]
                        def lookup(name,**kw):return str(cl) if name=="cl.exe" else "nmake"
                        with patch.object(b.shutil,"which",side_effect=lookup):
                            self.assertIsNone(b.environment_rejection(env,platform))
                            bad_target="x86" if target!="x86" else "arm64"
                            bad_platform="Win32" if bad_target=="x86" else "ARM64"
                            self.assertIn("path target",b.environment_rejection(dict(env,VSCMD_ARG_TGT_ARCH=bad_target),bad_platform))
                            self.assertIn("path MSVC version",b.environment_rejection(dict(env,VCTOOLSVERSION="14.50.99999"),platform))
                            self.assertIn("path host",b.environment_rejection(dict(env,VSCMD_ARG_HOST_ARCH="x86" if host!="x86" else "arm64"),platform))
                            self.assertIn("canonical MSVC",b.environment_rejection(dict(env,VSINSTALLDIR=str(root/"wrong")),platform))

    def test_vsdevcmd_and_existing_prompt_recover_missing_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);init=root/"Common7/Tools/VsDevCmd.bat";init.parent.mkdir(parents=True);init.touch()
            cl=root/"VC/Tools/MSVC/14.50.35717/bin/Hostarm64/arm64/cl.exe"
            cl.parent.mkdir(parents=True);cl.touch()
            def lookup(name,**kw):return str(cl) if name=="cl.exe" else "nmake"
            with patch.dict(os.environ,{"PATH":"fixture"},clear=True),patch.object(b,"discover_instances",return_value=[((18,0,0),root)]),patch.object(b.shutil,"which",side_effect=lookup),patch.object(b,"attempt_setup",return_value=(0,{"PATH":str(cl.parent)},"ok")) as init_call:
                result=b.developer_environment("ARM64",b.w.MACHINES["ARM64"])
                init_call.assert_called_once()
                self.assertEqual(result["VCTOOLSVERSION"],"14.50.35717")
                self.assertEqual(result["VSCMD_ARG_HOST_ARCH"],"arm64")
                self.assertEqual(result["VSCMD_ARG_TGT_ARCH"],"arm64")
            with patch.dict(os.environ,{"PATH":str(cl.parent),"VSINSTALLDIR":str(root),"VISUALSTUDIOVERSION":"18.0"},clear=True),patch.object(b.shutil,"which",side_effect=lookup),patch.object(b,"discover_instances") as discover:
                result=b.developer_environment("ARM64",b.w.MACHINES["ARM64"])
                self.assertEqual(result["VCTOOLSVERSION"],"14.50.35717")
                discover.assert_not_called()

    def test_vsdevcmd_conflicting_real_target_falls_back(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);ver="14.50.35717"
            for init in (root/"Common7/Tools/VsDevCmd.bat",root/"VC/Auxiliary/Build/vcvarsall.bat"):
                init.parent.mkdir(parents=True,exist_ok=True);init.touch()
            bad=root/"VC/Tools/MSVC"/ver/"bin/Hostarm64/x64/cl.exe"
            good=root/"VC/Tools/MSVC"/ver/"bin/Hostarm64/arm64/cl.exe"
            for cl in (bad,good):cl.parent.mkdir(parents=True);cl.touch()
            def lookup(name,*,path=None):
                if name!="cl.exe":return "nmake"
                if path=="initial":return None
                return str(Path(path)/"cl.exe")
            records=[]
            with patch.dict(os.environ,{"PATH":"initial"},clear=True),patch.object(b,"discover_instances",return_value=[((18,0,0),root)]),patch.object(b.shutil,"which",side_effect=lookup),patch.object(b,"attempt_setup",side_effect=[(0,self.dev_env(root,path=str(bad.parent)),"stale target metadata"),(0,{"PATH":str(good.parent)},"correct target")]):
                result=b.developer_environment("ARM64",b.w.MACHINES["ARM64"],diagnostics=records)
                self.assertEqual(result["VSCMD_ARG_TGT_ARCH"],"arm64")
                self.assertTrue(any("path target" in str(r.get("reason")) for r in records))
                self.assertEqual(records[-1]["status"],"SELECTED")

    def test_minor_selector_timeout_and_alternate_instance(self):
        with tempfile.TemporaryDirectory() as td:
            roots=[Path(td)/name for name in ("VS2026","VS2022")]
            for root,version in zip(roots,("14.50.35717","14.44.35207")):
                init=root/"Common7/Tools/VsDevCmd.bat";init.parent.mkdir(parents=True);init.touch()
                (root/"VC/Tools/MSVC"/version).mkdir(parents=True)
            records=[];attempts=[]
            def initialize(command,init,args,env):
                attempts.append((init,args))
                if roots[0] in init.parents:
                    if "-vcvars_ver=14.50.35717" in args:raise subprocess.TimeoutExpired("fixture",90)
                    return 0,self.dev_env(roots[0]),"ok"
                return 0,self.dev_env(roots[1],major=17,vc="14.44.35207"),"ok"
            def pair(target,ctest,env,toolset):
                if env["VSINSTALLDIR"]==str(roots[0]):raise ValueError("CMake 4.2 missing")
                return "cmake","ctest",env
            with patch.dict(os.environ,{"PATH":"fixture"},clear=True),patch.object(b,"discover_instances",return_value=[((18,0,0),roots[0]),((17,14,0),roots[1])]),patch.object(b.shutil,"which",return_value="tool"),patch.object(b,"attempt_setup",side_effect=initialize),patch.object(b,"cmake_pair",side_effect=pair):
                _,_,env=b.cmake_tools("ARM64",b.w.MACHINES["ARM64"],True,diagnostics=records)
                self.assertEqual(env["VSINSTALLDIR"],str(roots[1]))
                self.assertTrue(any("-vcvars_ver=14.50" in a for _,a in attempts))
                self.assertTrue(any("timed out" in r.get("reason","") for r in records))
                self.assertTrue(any("CMake 4.2 missing"==r.get("reason") for r in records))

    def test_developer_environment_cleanup_and_bound_version(self):
        env=self.dev_env("old",major=17,vc="14.44.35207",path="polluted")
        env.update({"__VSCMD_PREINIT_PATH":"original","INCLUDE":"old","LIB":"old","USERPROFILE":"keep"})
        got=b.clean_developer_base(env)
        self.assertEqual(got,{"PATH":"original","USERPROFILE":"keep"})
        self.assertEqual(env["PATH"],"polluted")
        with patch.object(b.shutil,"which",return_value="tool"):
            self.assertIn("instance",b.candidate_identity(env,Path("new"),17,"ARM64","auto","14.44"))
            self.assertIn("MSVC version",b.candidate_identity(env,Path("old"),17,"ARM64","auto","14.43"))
            self.assertIn("architecture",b.candidate_identity(env,Path("old"),17,"x64","auto","14.44"))

    def test_probe_checks_machine_toolset_compiler_and_no_execution(self):
        import struct
        for target,machine in b.w.MACHINES.items():
            for failure in (None,"wrong-machine","wrong-toolset","compile-link-fail"):
                with self.subTest(target=target,failure=failure):
                    selection={"instance":"fixture","target":target,"toolset":"v145","toolset_spec":"v145,version=14.50.35717","vc_tools_version":"14.50.35717","generator":b.VS_GENERATORS[18]}
                    records=[]
                    def run(argv,**kw):
                        if "-S" in argv:
                            build=Path(argv[argv.index("-B")+1]);build.mkdir()
                            (build/"probe-metadata.txt").write_text("\n".join([target,"v143" if failure=="wrong-toolset" else "v145","MSVC","19.50.35717","cl.exe"])+"\n")
                            return subprocess.CompletedProcess(argv,0,b"configured",b"")
                        self.assertIn("--build",argv)
                        if failure=="compile-link-fail":return subprocess.CompletedProcess(argv,1,b"",b"missing Windows SDK")
                        build=Path(argv[2]);out=build/"out";out.mkdir()
                        wrong=b.w.MACHINES["x64"] if target!="x64" else b.w.MACHINES["ARM64"]
                        m=wrong if failure=="wrong-machine" else machine
                        data=bytearray(128);data[:2]=b"MZ";struct.pack_into("<I",data,60,64)
                        data[64:68]=b"PE\0\0";struct.pack_into("<H",data,68,m)
                        struct.pack_into("<HHH",data,84,2,2,0x20B if m in (0x8664,0xAA64) else 0x10B)
                        (out/"cmotive_probe.exe").write_bytes(data)
                        return subprocess.CompletedProcess(argv,0,b"linked",b"")
                    with patch.object(b.subprocess,"run",side_effect=run) as cmd:
                        if failure:
                            with self.assertRaises(ValueError):b.probe_generator("cmake",{},selection,records)
                            self.assertEqual(records[0]["status"],"FAIL")
                        else:
                            b.probe_generator("cmake",{},selection,records)
                            self.assertEqual(records[0]["status"],"COMPILE_LINK_PASS_NOT_QUALIFIED")
                            self.assertEqual(records[0]["machine"],f"{machine:#06x}")
                        self.assertEqual(cmd.call_count,2)

    def test_diagnose_has_no_dependency_provision_or_product_build(self):
        import types
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);w=b.w
            build=root/"build/windows-vs2022/ARM64/Release/auto"
            env=self.dev_env(root)
            lock=types.SimpleNamespace(locking=lambda *a:None,LK_NBLCK=1,LK_UNLCK=2)
            argv=["windows_vs2022.py","--platform","ARM64","--configuration","Release","--action","diagnose"]
            with patch.object(w,"ROOT",root),patch.object(w,"windows_host",return_value=True),patch.object(w,"native_machine",return_value=w.MACHINES["ARM64"]),patch.dict(sys.modules,{"msvcrt":lock}),patch.object(sys,"argv",argv),patch.object(b,"prepare") as prepare,patch.object(b,"cmake_tools",return_value=("cmake","ctest",env)),patch.object(w,"read_sdk") as sdk,patch.object(w.shutil,"which",return_value="tool"),patch.object(w.subprocess,"run") as run:
                self.assertEqual(w.main(),0)
                prepare.assert_not_called();sdk.assert_not_called();run.assert_not_called()
            receipt=json.loads((build/"windows-build-receipt.json").read_text())
            self.assertEqual(receipt["status"],"TOOLCHAIN_DIAGNOSED_NOT_QUALIFIED")
            self.assertFalse(receipt["production_ready"])
            self.assertTrue(Path(receipt["toolchain_discovery"]).is_file())
            self.assertEqual(c.parse(["windows","--action","diagnose"]).action,"diagnose")

    def test_fresh_root_unique_never_preexisting(self):
        with tempfile.TemporaryDirectory() as td:
            one=b.fresh_sdk_root({"LOCALAPPDATA":td}); two=b.fresh_sdk_root({"LOCALAPPDATA":td})
            self.assertNotEqual(one,two)
            self.assertFalse(one.exists()); self.assertFalse(two.exists())
            self.assertTrue(one.parent.is_dir()); self.assertTrue(two.parent.is_dir())
        for path in ("has spaces","bad%path","(bad)"):
            self.assertFalse(b.safe_sdk_parent(path))

    def test_preparation_runs_then_checks_real_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); manifest=root/"ARM64/Release.json"
            env=self.dev_env(root); archive=root/"source.tar.bz2"; sdk=root/"private/sdk"
            def run(program,args,env):
                self.assertEqual(program,sys.executable)
                self.assertEqual(env,self.dev_env(root)); self.assertIn("v145",args)
                self.assertIn("ARM64",args); self.assertIn(b.XZ_SHA256,args)
                self.assertIn(manifest,args); self.assertIn(sdk,args)
                manifest.parent.mkdir();manifest.write_text("{}")
            with patch.object(b,"developer_environment",return_value=env), patch.object(b,"cmake_tools",return_value=("cmake","ctest",env)), patch.object(b.shutil,"which",return_value="tool"), patch.object(b,"get_xz",return_value=archive), patch.object(b,"fresh_sdk_root",return_value=sdk), patch.object(b.w,"read_sdk") as validate:
                self.assertEqual(b.prepare(manifest,"ARM64",4,b.w.MACHINES["ARM64"],True,run),env)
                validate.assert_called_once_with(manifest,"ARM64","Release","native")

    def test_failed_preparation_does_not_publish_or_continue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); manifest=root/"ARM64/Release.json"
            with patch.object(b,"developer_environment",return_value=self.dev_env(root)), patch.object(b,"cmake_tools",return_value=("cmake","ctest",self.dev_env(root))), patch.object(b.shutil,"which",return_value="tool"), patch.object(b,"get_xz",return_value=root/"archive"), patch.object(b,"fresh_sdk_root",return_value=root/"sdk"), patch.object(b.w,"read_sdk") as validate:
                with self.assertRaisesRegex(RuntimeError,"failed"):
                    b.prepare(manifest,"ARM64",4,b.w.MACHINES["ARM64"],False,Mock(side_effect=RuntimeError("failed")))
                with self.assertRaisesRegex(ValueError,"did not publish"):
                    b.prepare(manifest,"ARM64",4,b.w.MACHINES["ARM64"],False,Mock())
                validate.assert_not_called()
                self.assertFalse(manifest.exists())

    def test_no_download_without_tools(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(b,"developer_environment",return_value=self.dev_env(td)), patch.object(b,"cmake_tools",return_value=("cmake","ctest",self.dev_env(td))), patch.object(b.shutil,"which",side_effect=lambda name, **kw: None if name=="perl.exe" else "tool"), patch.object(b,"get_xz") as net:
                with self.assertRaisesRegex(ValueError,"Missing required tools"):
                    b.prepare(Path(td)/"Release.json","ARM64",4,b.w.MACHINES["ARM64"],False,Mock())
                net.assert_not_called()

    def test_driver_missing_arm64_manifest_bootstraps_before_configure(self):
        # Simulates the actual driver entrypoint, including receipt and lock
        # handling. Synthetic commissioning and CMake; no Windows PASS.
        import types
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); manifest=root/"windows/sdk/ARM64/Release.json"
            w=b.w
            build=root/"build/windows-vs2022/ARM64/Release/auto"
            sdk={"parrot_source":root/"parrot", "parrot_library":root/"libparrot.lib",
                 "parrot_runtime":root/"libparrot.dll", "lzma_include":root/"lzma/include",
                 "lzma_library":root/"liblzma.lib", "lzma_runtime":None, "lzma_static":True, "manifest":manifest}
            env=self.dev_env(root,path="SDK dev env")
            def provision(path,platform,jobs,host,offline,run,**kwargs):
                self.assertEqual(path,manifest);self.assertEqual(platform,"ARM64")
                manifest.parent.mkdir(parents=True);manifest.write_text("{}")
                self.assertEqual(kwargs["toolset"],"v145"); return env
            def fake_run(command,**kw):
                self.assertTrue(manifest.exists())
                self.assertEqual(kw["env"]["PATH"],"SDK dev env")
                (build/"CMotiveInterpreter.sln").write_text("simulation")
                (build/"cmotive-native-config.json").write_text(json.dumps({"cmotive_experimental_portable_ldouble":"OFF"}))
                return types.SimpleNamespace(returncode=0)
            lock=types.SimpleNamespace(locking=lambda *a:None,LK_NBLCK=1,LK_UNLCK=2)
            argv=["windows_vs2022.py","--platform","ARM64","--configuration","Release","--action","configure","--offline"]
            with patch.object(w,"ROOT",root),patch.object(w,"windows_host",return_value=True),patch.object(w,"native_machine",return_value=w.MACHINES["ARM64"]),patch.dict(sys.modules,{"msvcrt":lock}),patch.object(sys,"argv",argv),patch.object(b,"prepare",side_effect=provision) as prepare,patch.object(b,"cmake_tools",return_value=("cmake.exe","ctest.exe",env)),patch.object(w,"read_sdk",return_value=sdk),patch.object(w.shutil,"which",return_value="cmake.exe"),patch.object(w.subprocess,"run",side_effect=fake_run):
                self.assertEqual(w.main(),0)
                prepare.assert_called_once()
            receipt=json.loads((build/"windows-build-receipt.json").read_text())
            self.assertEqual(receipt["sdk_bootstrap"]["status"],"STRUCTURAL_CHECKS_COMPLETED_NOT_QUALIFIED")
            self.assertEqual(receipt["status"],"SOLUTION_GENERATED_NOT_BUILT")
            self.assertEqual(receipt["toolset"],"v145"); self.assertEqual(receipt["toolchain"]["generator"],"Visual Studio 18 2026")
            self.assertIn("Visual Studio 18 2026",receipt["commands"][0]["argv"])
            self.assertFalse(receipt["production_ready"])

    def test_matrix_flags_forward_and_relative_paths_resolve(self):
        args=c.parse(["windows","--platform","ARM64","--offline","--no-auto-sdk","--manifest","relative sdk.json"])
        command=[]
        class FakeRun:
            def __init__(self,parent,**info):self.data=info
            def run(self,argv,**kwargs):command.extend(argv);return 0
            def save(self):pass
            def close(self,*args,**kw):pass
        with patch.object(c.os,"name","nt"), patch.object(c.w,"native_machine",return_value=c.w.MACHINES["ARM64"]), patch.object(c,"Run",FakeRun):
            self.assertEqual(c.windows_build(args),0)
        self.assertIn("--offline",command); self.assertIn("--no-auto-sdk",command)
        self.assertTrue(command[command.index("--manifest")+1].is_absolute())

if __name__=="__main__":unittest.main()
