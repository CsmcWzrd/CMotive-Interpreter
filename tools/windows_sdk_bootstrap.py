#!/usr/bin/env python3
"""Missing native Release Windows SDK bootstrap. No installation/elevation.
Downloads only a fixed, checksum-verified XZ release when not offline.
Boost Software License 1.0.
"""
import os
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

import windows_vs2022 as w

XZ_FILENAME = "xz-5.8.5.tar.bz2"
XZ_URL = "https://github.com/tukaani-project/xz/releases/download/v5.8.5/" + XZ_FILENAME
# Cross-checked against upstream release's digest reported in the Buildroot
# 2026-12-06 package update and the upstream SourceForge release file.
XZ_SHA256 = "68510a9bfaf7ab6b76d2020dcbe1500d8d242b2f5fcb1402e18d31e3b8b58273"
MAX_BYTES = 8 * 1024 * 1024
ARCH = {"Win32": "x86", "x64": "amd64", "ARM": "arm", "ARM64": "arm64"}
COMPONENT = {
    "Win32": "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
    "x64": "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
    "ARM": "Microsoft.VisualStudio.Component.VC.Tools.ARM",
    "ARM64": "Microsoft.VisualStudio.Component.VC.Tools.ARM64",
}


class HttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        w.require(urllib.parse.urlparse(newurl).scheme.lower() == "https",
                  "Refusing non-HTTPS source download redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def checked_archive(path):
    w.require(path.is_file() and 0 < path.stat().st_size <= MAX_BYTES and
              w.sha(path) == XZ_SHA256,
              f"Pinned XZ archive mismatch: {path}. Move it aside and retry; do not bypass verification.")
    return path.resolve()


def get_xz(root, offline=False, *, cache_name="windows-sdk-downloads"):
    """Obtain the shared source pin, keeping separate host-specific caches."""
    w.require(cache_name in ("windows-sdk-downloads", "unix-sdk-downloads"), "Unsupported XZ cache name")
    bundled = root / "vendor" / XZ_FILENAME
    cached = root / "build" / cache_name / XZ_FILENAME
    for path in (bundled, cached):
        if path.exists():
            return checked_archive(path)
    w.require(not offline, f"Offline SDK preparation requires verified {bundled} or {cached} (SHA-256 {XZ_SHA256}).")
    cached.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".xz-download-", dir=cached.parent)
    tmp = Path(tmp_name)
    try:
        print(f"Downloading pinned XZ source: {XZ_URL}", flush=True)
        opener = urllib.request.build_opener(HttpsRedirect())
        with os.fdopen(fd, "wb") as out:
            with opener.open(XZ_URL, timeout=60) as response:
                w.require(urllib.parse.urlparse(response.geturl()).scheme.lower() == "https", "XZ source requires HTTPS")
                total = 0
                while True:
                    block = response.read(65536)
                    if not block:
                        break
                    total += len(block)
                    w.require(total <= MAX_BYTES, "XZ source download exceeds the allowed size")
                    out.write(block)
            out.flush()
            os.fsync(out.fileno())
        checked_archive(tmp)
        try:
            os.link(tmp, cached)  # atomic no-clobber on local supporting filesystems
        except FileExistsError:
            pass   # only accept independently checked concurrent winner
        return checked_archive(cached)
    finally:
        tmp.unlink(missing_ok=True)


def safe_sdk_parent(path):
    return not any(c.isspace() or c in '&|<>^%!;()' for c in str(path))


def fresh_sdk_root(env=None):
    env = os.environ if env is None else env
    # No admin requirement and no shared system-wide SDK directory.
    candidates = [Path(env["LOCALAPPDATA"]) / "CMotiveSDK" if env.get("LOCALAPPDATA") else None,
                  Path(tempfile.gettempdir()) / "CMotiveSDK"]
    for parent in candidates:
        if parent is not None and safe_sdk_parent(parent.resolve()):
            try:
                parent.mkdir(parents=True, exist_ok=True)
                # Reserve a unique enclosing directory; child must not exist
                # when the source recipe claims it.
                run = Path(tempfile.mkdtemp(prefix="sdk-", dir=parent))
                return run / "native"
            except OSError:
                continue
    raise ValueError("No writable SDK root without spaces or shell metacharacters. Use --prepare-sdk with a fresh absolute --sdk-root.")


VS_GENERATORS = {17: "Visual Studio 17 2022", 18: "Visual Studio 18 2026"}
TOOLSETS = ("auto", "v143", "v145", "ClangCL")


def numeric_version(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", value) is None:
        return ()
    return tuple(map(int, value.split(".")))


def msvc_family(value):
    version = numeric_version(value)
    if len(version) >= 2 and version[0] == 14:
        if 30 <= version[1] <= 44:
            return "v143"
        if 50 <= version[1] <= 59:
            return "v145"
    return None


def vs_major(env):
    version = numeric_version(env.get("VISUALSTUDIOVERSION", ""))
    return version[0] if version and version[0] in VS_GENERATORS else None


def normalized_environment(env):
    result = {k.upper(): v for k, v in env.items()}
    # Some vcvars scripts leave a trailing slash/space in VCToolsVersion.
    if "VCTOOLSVERSION" in result:
        result["VCTOOLSVERSION"] = result["VCTOOLSVERSION"].strip().rstrip("\\/")
    for key in ("VSCMD_ARG_TGT_ARCH", "VSCMD_ARG_HOST_ARCH"):
        if key in result:
            value = result[key].strip().lower()
            result[key] = {"x64": "amd64", "win32": "x86", "arm32": "arm"}.get(value, value)
    return result


def same_path(left, right):
    return os.path.normcase(os.path.normpath(str(left).rstrip("\\/"))) == os.path.normcase(os.path.normpath(str(right).rstrip("\\/")))


def compiler_location(compiler, installation):
    """Identify real MSVC compiler by selected instance, version, host and target path."""
    root = installation / "VC/Tools/MSVC"
    try:
        parts = Path(compiler).resolve().relative_to(root.resolve()).parts
    except ValueError:
        return None
    if len(parts) != 5 or parts[1].lower() != "bin" or parts[-1].lower() != "cl.exe" or not msvc_family(parts[0]):
        return None
    host = {"hostx86": "x86", "hostx64": "amd64", "hostarm64": "arm64"}.get(parts[2].lower())
    target = {"x86": "x86", "x64": "amd64", "arm": "arm", "arm64": "arm64"}.get(parts[3].lower())
    if not host or not target or not Path(compiler).is_file():
        return None
    return parts[0], host, target


def environment_rejection(env, target, toolset="auto"):
    env = normalized_environment(env)
    arch = env.get("VSCMD_ARG_TGT_ARCH", "").lower()
    if arch == "x64":
        arch = "amd64"
    major = vs_major(env)
    family = msvc_family(env.get("VCTOOLSVERSION"))
    cl = shutil.which("cl.exe", path=env.get("PATH", ""))
    nmake = shutil.which("nmake.exe", path=env.get("PATH", ""))
    bound = env.get("VCTOOLSINSTALLDIR")
    if bound and cl and not Path(cl).resolve().is_relative_to(Path(bound).resolve()):
        return "cl.exe resolved outside VCToolsInstallDir"
    if major is None:
        return "unsupported or missing VisualStudioVersion"
    if family is None:
        return "unsupported or missing VCToolsVersion"
    if major == 17 and family != "v143":
        return "VS 2022 cannot select this toolset family"
    if toolset not in ("auto", "ClangCL", family):
        return "initialized toolset differs from explicit request"
    if arch != ARCH[target]:
        return "initialized target architecture differs from request"
    if not env.get("VSINSTALLDIR"):
        return "VSINSTALLDIR missing"
    if not cl or not nmake:
        return "cl.exe or nmake.exe missing from initialized PATH"
    # shutil.which normally returns a real file. Bind real compiler path to
    # its claimed instance/version/host/target before invoking any generator.
    # The compile/link and PE-machine probe remains mandatory on Windows.
    if Path(cl).is_file():
        loc = compiler_location(cl, Path(env["VSINSTALLDIR"]))
        if not loc:
            return "cl.exe is outside the selected instance's canonical MSVC compiler layout"
        version, actual_host, actual_target = loc
        if version != env["VCTOOLSVERSION"]:
            return "cl.exe path MSVC version differs from VCToolsVersion"
        if actual_target != arch:
            return "cl.exe path target differs from initialized target architecture"
        declared_host = env.get("VSCMD_ARG_HOST_ARCH")
        if declared_host and declared_host != actual_host:
            return "cl.exe path host differs from initialized host architecture"
        if bound and not same_path(bound, Path(env["VSINSTALLDIR"]) / "VC/Tools/MSVC" / version):
            return "VCToolsInstallDir differs from selected compiler version root"
    return None


def valid_dev_env(env, target, toolset="auto"):
    return environment_rejection(env, target, toolset) is None


def selected_toolchain(env, target, requested="auto"):
    env = normalized_environment(env)
    w.require(valid_dev_env(env, target, requested), "Visual Studio developer environment does not match selected architecture/toolset")
    major = vs_major(env)
    family = msvc_family(env["VCTOOLSVERSION"])
    effective = "ClangCL" if requested == "ClangCL" else family
    instance = env["VSINSTALLDIR"].rstrip("\\/")
    w.require(instance and not any(c in instance for c in ';,\r\n'), "Visual Studio installation path is unsupported by CMake")
    # Bind both projects to the *same* compiler family, version and instance.
    host = env.get("VSCMD_ARG_HOST_ARCH", "").lower()
    host = {"amd64": "x64", "x64": "x64", "x86": "x86", "arm64": "ARM64"}.get(host)
    spec = effective
    if effective != "ClangCL":
        spec += ",version=" + env["VCTOOLSVERSION"]
    # x86/x64 preferences are explicit. On native ARM64, CMake uses its
    # ARM64 native-host default where available; target remains explicit -A.
    if host in ("x86", "x64"):
        spec += ",host=" + host
    return {"vs_major": major, "generator": VS_GENERATORS[major], "instance": instance,
            "toolset": effective, "toolset_spec": spec,
            "vc_tools_version": env["VCTOOLSVERSION"], "host_tools": host,
            "target": target}


def generator_args(selection):
    return ["-G", selection["generator"], "-T", selection["toolset_spec"],
            "-DCMAKE_GENERATOR_INSTANCE:PATH=" + selection["instance"]]


ENV_MARKER = "__CMOTIVE_VS_ENV_BEGIN__"


def decode_cmd(raw):
    """cmd /u builtins are UTF-16LE; native child diagnostics can be OEM."""
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16")
    if b"\0" in raw:
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def parse_environment(raw, *, require_marker=False):
    """Parse the cmd built-in set output, preserving equals and Unicode."""
    values = {}
    lines = decode_cmd(raw).splitlines()
    if require_marker:
        try:
            lines = lines[next(i for i, line in enumerate(lines) if line.strip() == ENV_MARKER) + 1:]
        except StopIteration:
            return {}
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key:
            values[key.upper()] = value
    return normalized_environment(values)


def setup_command(command, arguments):
    # Pass a raw Windows command line, NOT a list containing a /c program.
    # subprocess.list2cmdline escapes embedded quotes for CRT argv parsing,
    # but cmd.exe uses its own grammar. /s strips only the outer quotes.
    # The batch path is provided as an environment variable, not interpolated
    # into a command line. Only allow internally generated option tokens.
    w.require(all(re.fullmatch(r"[A-Za-z0-9_.=-]+", arg) for arg in arguments),
              "Unsafe developer command argument")
    w.require(not any(c in str(command) for c in '"\r\n'), "Unsafe cmd.exe path")
    body = 'call "%CMOTIVE_VS_INIT%" ' + " ".join(arguments) + ' 1>&2 && echo ' + ENV_MARKER + ' && set'
    return f'"{command}" /d /u /v:off /s /c "{body}"'


def attempt_setup(command, init, arguments, env):
    # CALL expands its arguments twice; reject shell expansion/metacharacters
    # rather than allowing an installation pathname to inject a command.
    w.require(init.is_file() and not any(c in str(init) for c in '"%&|<>^!\r\n'),
              "Missing or unsupported developer initialization path")
    child = dict(env, CMOTIVE_VS_INIT=str(init))
    result = subprocess.run(setup_command(command, arguments), executable=str(command),
                            env=child, capture_output=True, timeout=90)
    configured = parse_environment(result.stdout, require_marker=True) if result.returncode == 0 else {}
    configured.pop("CMOTIVE_VS_INIT", None)
    return result.returncode, configured, decode_cmd(getattr(result, "stderr", b""))[-3000:]


def clean_developer_base(env):
    """Reinitialize only in a child, from Microsoft's saved pre-init PATH."""
    if not env.get("VSCMD_VER") and not env.get("VSCMD_ARG_TGT_ARCH"):
        return dict(env)
    original = env.get("__VSCMD_PREINIT_PATH")
    w.require(original, "Existing VS developer prompt differs from the requested tools, and has no saved pre-init PATH. Open fresh PowerShell.")
    result = {}
    exact = {"VSINSTALLDIR", "VCINSTALLDIR", "VISUALSTUDIOVERSION", "DEVENVDIR", "INCLUDE", "LIB", "LIBPATH",
             "PLATFORM", "COMMANDPROMPTTYPE", "UNIVERSALCRTSDKDIR", "EXTERNAL_INCLUDE", "EXTENSIONSDKDIR"}
    prefixes = ("VSCMD", "__VSCMD", "VCTOOLS", "WINDOWSSDK", "WINDOWSLIBPATH", "UCRT", "VS170COMNTOOLS", "VS180COMNTOOLS")
    for k, v in env.items():
        if k not in exact and not k.startswith(prefixes):
            result[k] = v
    result["PATH"] = original
    return result


def vswhere_path(env):
    env = normalized_environment(env)
    for key in ("PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432"):
        if env.get(key):
            path = Path(env[key]) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
            if path.is_file():
                return path
    raise ValueError("Visual Studio 2022/2026 Installer/vswhere.exe was not found. Install Desktop development with C++ and matching target compiler tools, or open the matching Developer Command Prompt.")


def with_bundled_cmake(env, installation=None):
    """Expose the complete VS CMake/CTest pair even in an initialized prompt."""
    result = {key.upper(): value for key, value in env.items()}
    installation = installation or result.get("VSINSTALLDIR")
    if not installation:
        return result
    tools = Path(installation) / "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin"
    if all((tools / name).is_file() for name in ("cmake.exe", "ctest.exe")):
        entries = result.get("PATH", "").split(os.pathsep)
        # Keep the pair together and avoid multiplying PATH entries on repeat.
        equivalent = os.path.normcase(os.path.normpath(str(tools)))
        entries = [entry for entry in entries if entry and
                   os.path.normcase(os.path.normpath(entry)) != equivalent]
        result["PATH"] = os.pathsep.join([str(tools), *entries])
    return result


def cmake_pair(target, require_ctest, env, toolset):
    """Find a compatible CMake/CTest pair for this exact selected instance."""
    selection = selected_toolchain(env, target, toolset)
    env = with_bundled_cmake(env)
    candidates = []
    for entry in env.get("PATH", "").split(os.pathsep):
        if entry:
            cmake = shutil.which("cmake", path=entry)
            if cmake and same_path(Path(cmake).parent, Path(entry)) and cmake not in candidates:
                candidates.append(cmake)
    for cmake in candidates:
        ctest = shutil.which("ctest", path=str(Path(cmake).parent))
        if ctest and os.path.normcase(os.path.normpath(str(Path(ctest).parent))) != os.path.normcase(os.path.normpath(str(Path(cmake).parent))):
            ctest = None
        if require_ctest and not ctest:
            continue
        try:
            result = subprocess.run([cmake, "-E", "capabilities"], env=env,
                                    capture_output=True, check=True, timeout=30)
            info = json.loads(result.stdout)
            supported = {g["name"] for g in info.get("generators", [])}
            version = info["version"]
            minimum = (4, 2) if selection["vs_major"] == 18 else (3, 21)
            if (version["major"], version["minor"]) >= minimum and selection["generator"] in supported:
                # Use the selected pair even for subprocesses resolving from PATH.
                selected_dir = str(Path(cmake).parent)
                env = dict(env)
                env["PATH"] = os.pathsep.join([selected_dir, *[p for p in env.get("PATH", "").split(os.pathsep) if p and os.path.normcase(os.path.normpath(p)) != os.path.normcase(os.path.normpath(selected_dir))]])
                return cmake, ctest, env
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
            continue
    minimum = "4.2+" if selection["vs_major"] == 18 else "3.21+"
    raise ValueError(f"CMake {minimum} with generator {selection['generator']} and "
                     f"{'matching CTest' if require_ctest else 'C++ build support'} is required. "
                     "Install/update Visual Studio C++ CMake tools or put a compatible CMake installation on PATH.")


def probe_generator(cmake, env, selection, diagnostics=None):
    """Compile AND link with the selected instance, Windows SDK and PE target.
    Never execute the probe (cross-target builds must not run foreign binaries).
    """
    record = {"stage": "generator-probe", "instance": selection["instance"],
              "target": selection["target"], "toolset_spec": selection["toolset_spec"],
              "cmake": str(cmake), "status": "RUNNING", "commands": []}
    if diagnostics is not None:
        diagnostics.append(record)
    try:
        with tempfile.TemporaryDirectory(prefix="cmotive-vs-probe-") as td:
            root = Path(td)
            source, build = root / "src", root / "build"
            source.mkdir()
            (source / "main.c").write_text("#include <windows.h>\nint main(void) { return GetCurrentProcessId() == 0; }\n", encoding="utf-8")
            (source / "CMakeLists.txt").write_text(
                'cmake_minimum_required(VERSION 3.21)\n'
                'project(CMotiveToolchainProbe LANGUAGES C)\n'
                'add_executable(cmotive_probe main.c)\n'
                'target_link_libraries(cmotive_probe PRIVATE kernel32)\n'
                'set_target_properties(cmotive_probe PROPERTIES RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_BINARY_DIR}/out")\n'
                'file(WRITE "${CMAKE_BINARY_DIR}/probe-metadata.txt" '
                '"${CMAKE_VS_PLATFORM_NAME}\\n${CMAKE_VS_PLATFORM_TOOLSET}\\n${CMAKE_C_COMPILER_ID}\\n${CMAKE_C_COMPILER_VERSION}\\n${CMAKE_C_COMPILER}\\n")\n',
                encoding="utf-8")
            commands = [[cmake, "-S", str(source), "-B", str(build), *generator_args(selection),
                         "-A", selection["target"]],
                        [cmake, "--build", str(build), "--config", "Release", "--target", "cmotive_probe", "--parallel", "1"]]
            for phase, argv in zip(("configure", "compile-link"), commands):
                entry = {"phase": phase, "argv": list(map(str, argv))}
                record["commands"].append(entry)
                result = subprocess.run(argv, env=env, capture_output=True, timeout=180)
                entry.update(exit=result.returncode, stdout=result.stdout.decode("utf-8", errors="replace")[-5000:],
                             stderr=result.stderr.decode("utf-8", errors="replace")[-5000:])
                w.require(result.returncode == 0, f"CMake target {phase} probe failed (exit {result.returncode}); see generator-probe diagnostic")
            meta = (build / "probe-metadata.txt").read_text(encoding="utf-8").splitlines()
            w.require(len(meta) == 5, "CMake probe did not report compiler metadata")
            platform, actual, compiler_id, version, compiler = meta
            record.update(platform=platform, effective_toolset=actual, compiler_id=compiler_id,
                          compiler_version=version, compiler=compiler)
            w.require(platform.lower() == selection["target"].lower() and actual.lower() == selection["toolset"].lower(),
                      "CMake probe selected a different target or toolset")
            expected_id = "Clang" if selection["toolset"] == "ClangCL" else "MSVC"
            w.require(compiler_id == expected_id, "CMake probe selected a different compiler family")
            if expected_id == "MSVC":
                vv, selected = numeric_version(version), numeric_version(selection["vc_tools_version"])
                w.require(len(vv) >= 2 and vv[:2] == (19, selected[1]), "CMake compiler version differs from selected MSVC minor")
                compiler_path = Path(compiler)
                if compiler_path.is_absolute():
                    expected_root = Path(selection["instance"]) / "VC/Tools/MSVC" / selection["vc_tools_version"]
                    # CMake can report a path through a junction; resolve both.
                    w.require(compiler_path.resolve().is_relative_to(expected_root.resolve()),
                              "CMake compiler resolved outside selected MSVC installation")
            exe = build / "out/cmotive_probe.exe"
            machine = w.pe_machine(exe, False)
            w.require(machine == w.MACHINES[selection["target"]], "CMake probe linked wrong PE machine")
            record.update(status="COMPILE_LINK_PASS_NOT_QUALIFIED", machine=f"{machine:#06x}", exe_sha256=w.sha(exe))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        record.update(status="FAIL", reason=str(exc))
        raise ValueError(str(exc)) from exc


def cmake_tools(target, host, require_ctest, env=None, toolset="auto", *, diagnostics=None, preflight=True):
    """Select a usable compiler AND compatible CMake pair, not just newest VS."""
    def choose(candidate):
        pair = cmake_pair(target, require_ctest, candidate, toolset)
        if preflight and os.name == "nt":
            probe_generator(pair[0], pair[2], selected_toolchain(pair[2], target, toolset), diagnostics)
        return pair
    if env is not None:
        return choose(env)
    selected = []
    def accept(candidate):
        try:
            selected[:] = [choose(candidate)]
        except ValueError as exc:
            return str(exc)
        return None
    env = developer_environment(target, host, toolset, diagnostics=diagnostics, accept=accept)
    return selected[0] if selected else choose(env)


def discover_instances(env):
    locator = vswhere_path(env)
    # Component IDs are version-specific. Enumerate completed supported
    # instances; prove their real initialized toolchain rather than relying
    # on the VS2022-only component query (which excludes VS version 18).
    result = subprocess.run([str(locator), "-all", "-products", "*", "-version", "[17.0,19.0)",
                             "-format", "json", "-utf8"], capture_output=True, check=True, timeout=30)
    instances = json.loads(result.stdout.decode("utf-8-sig"))
    w.require(isinstance(instances, list), "Unexpected vswhere installation data")
    found = []
    for row in instances:
        if not isinstance(row, dict):
            continue
        ver = numeric_version(row.get("installationVersion"))
        path = row.get("installationPath")
        if ver and ver[0] in VS_GENERATORS and isinstance(path, str) and path:
            if row.get("isComplete", True) and not row.get("isPrerelease", False):
                found.append((ver, Path(path)))
    # Prefer the VS instance supplied by the IDE (not an unrelated newer VS).
    preferred = next((v for k,v in env.items() if k.upper() == "VSINSTALLDIR"), "")
    norm = lambda x: os.path.normcase(os.path.normpath(str(x)))
    return sorted(found, key=lambda x: (bool(preferred and norm(x[1]) == norm(preferred)), x[0]), reverse=True)


def installed_toolsets(root, major, requested):
    """Pick exact installed MSVC version; auto prefers modern within instance."""
    versions = []
    base = root / "VC/Tools/MSVC"
    if base.is_dir():
        for path in base.iterdir():
            if path.is_dir() and msvc_family(path.name) and (major == 18 or msvc_family(path.name) == "v143"):
                if requested in ("auto", "ClangCL") or msvc_family(path.name) == requested:
                    versions.append(path.name)
    versions.sort(key=numeric_version, reverse=True)
    choices = []
    for version in versions:
        for candidate in (version, ".".join(version.split(".")[:2])):
            if candidate not in choices:
                choices.append(candidate)
    if requested == "v143" and major == 18:
        return choices + ([] if "14.44" in choices else ["14.44"])
    if requested == "v145" and major == 17:
        return []
    return choices + [None]


def setup_variants(installation, target, host_arch, compiler_version):
    opt = ["-vcvars_ver=" + compiler_version] if compiler_version else []
    dev = installation / "Common7/Tools/VsDevCmd.bat"
    vc = installation / "VC/Auxiliary/Build/vcvarsall.bat"
    yield dev, ["-no_logo", "-arch=" + ARCH[target], "-host_arch=" + host_arch, *opt]
    target_arch = ARCH[target]
    # vcvarsall uses combined host_target arguments (native: single token).
    combined = host_arch if target_arch == host_arch else host_arch + "_" + target_arch
    yield vc, [combined, *opt]
    # Some newer scripts use x64 rather than amd64 in host/target arguments.
    alias = combined.replace("amd64", "x64")
    if alias != combined:
        yield vc, [alias, *opt]


def complete_vcvars_environment(configured, installation, major):
    """Fill absent VsDevCmd metadata only from an actual selected cl.exe path."""
    result = normalized_environment(configured)
    compiler = shutil.which("cl.exe", path=result.get("PATH", ""))
    if not compiler:
        return result
    loc = compiler_location(compiler, installation)
    if not loc:
        return result
    version, host, target = loc
    root = installation / "VC/Tools/MSVC"
    for key, value in {"VISUALSTUDIOVERSION": f"{major}.0", "VSINSTALLDIR": str(installation),
                       "VCTOOLSVERSION": version, "VCTOOLSINSTALLDIR": str(root / version),
                       "VSCMD_ARG_HOST_ARCH": host, "VSCMD_ARG_TGT_ARCH": target}.items():
        if not result.get(key):
            result[key] = value
    return result


def candidate_identity(configured, installation, major, target, toolset, compiler_version):
    reason = environment_rejection(configured, target, toolset)
    if reason:
        return reason
    if vs_major(configured) != major or not same_path(configured["VSINSTALLDIR"], installation):
        return "initialized Visual Studio instance/version differs from discovery"
    actual = configured["VCTOOLSVERSION"]
    if compiler_version and not (actual == compiler_version or actual.startswith(compiler_version + ".")):
        return "initialized MSVC version differs from requested version"
    return None


def developer_environment(target, host, toolset="auto", *, diagnostics=None, accept=None):
    env = normalized_environment(os.environ)
    diagnostics = [] if diagnostics is None else diagnostics
    def record(row):
        diagnostics.append(row)
    # Some initialized IDE/Developer Command Prompts omit vcvars metadata.
    # Recover only absent keys from a canonical compiler path under the known
    # instance; conflicting keys must be rejected, never repaired in place.
    if env.get("VSINSTALLDIR") and vs_major(env):
        env = complete_vcvars_environment(env, Path(env["VSINSTALLDIR"]), vs_major(env))
    if valid_dev_env(env, target, toolset):
        candidate = with_bundled_cmake(env)
        reason = accept(candidate) if accept else None
        record({"stage": "existing-environment", "status": "REJECTED" if reason else "SELECTED",
                "instance": env["VSINSTALLDIR"], "vc_tools_version": env["VCTOOLSVERSION"], "reason": reason})
        if not reason:
            return candidate
    else:
        record({"stage": "existing-environment", "status": "REJECTED", "reason": environment_rejection(env, target, toolset)})
    base = clean_developer_base(env)
    instances = discover_instances(os.environ)
    command = Path(env.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "cmd.exe"
    choices = ["arm64", "amd64", "x86"] if host == w.MACHINES["ARM64"] else ["amd64", "x86"] if host == w.MACHINES["x64"] else ["x86"]
    for version, installation in instances:
        major = version[0]
        tool_versions = installed_toolsets(installation, major, toolset)
        record({"stage": "instance", "instance": str(installation), "vs_version": ".".join(map(str, version)),
                "msvc_version_candidates": tool_versions, "host_candidates": choices})
        for compiler_version in tool_versions:
            for host_arch in choices:
                for init, arguments in setup_variants(installation, target, host_arch, compiler_version):
                    row = {"stage": "initialization", "instance": str(installation), "vs_major": major,
                           "requested_vc_version": compiler_version, "host_arch": host_arch, "target": target,
                           "script": str(init), "arguments": arguments}
                    if not init.is_file():
                        record(dict(row, status="REJECTED", reason="initialization script missing"))
                        continue
                    try:
                        exit_code, configured, diagnostic = attempt_setup(command, init, arguments, base)
                        row.update(exit=exit_code, initializer_diagnostic=diagnostic)
                        if not exit_code:
                            # Both VsDevCmd and vcvarsall may omit identity
                            # metadata, especially on native ARM64 hosts.
                            configured = complete_vcvars_environment(configured, installation, major)
                        reason = ("initialization returned nonzero" if exit_code else
                                  candidate_identity(configured, installation, major, target, toolset, compiler_version))
                        if not reason:
                            candidate = with_bundled_cmake(configured, installation)
                            reason = accept(candidate) if accept else None
                        if not reason:
                            selected = selected_toolchain(candidate, target, toolset)
                            record(dict(row, status="SELECTED", toolchain=selected))
                            print(f"VS {major} developer tools configured for {target} ({selected['toolset']}, {selected['vc_tools_version']}; host tools {host_arch})", flush=True)
                            return candidate
                        record(dict(row, status="REJECTED", reason=reason))
                    except (ValueError, OSError, subprocess.SubprocessError) as exc:
                        record(dict(row, status="REJECTED", reason=str(exc)))
    suffix = {"Win32": "x86.x64", "x64": "x86.x64", "ARM": "ARM", "ARM64": "ARM64"}[target]
    old = "Microsoft.VisualStudio.Component.VC.14.44.17.14." + suffix
    recent = [r.get("reason") for r in diagnostics if r.get("reason") and r.get("stage") == "initialization"]
    summary = "; ".join(dict.fromkeys(recent))[-1000:]
    raise ValueError(f"No matching VS 2022/2026 {target} compiler for requested toolset {toolset}. "
                     f"Discovered VS versions: {[v[0] for v,_ in instances]}. "
                     f"Initialization reasons: {summary or 'no usable installations'}. "
                     f"In Visual Studio Installer install Desktop development with C++, {COMPONENT[target]} "
                     f"(latest), or {old} for explicit v143; install a Windows SDK. "
                     "Open fresh PowerShell and retry. VS 2026 requires CMake 4.2+. See toolchain-discovery.json in the run logs.")


def eligible(platform, configuration, mode, toolset, action, host):
    return (w.MACHINES[platform] == host and configuration == "Release" and
            mode in ("native", "runnable") and toolset in ("auto", "v143", "v145") and
            action in ("configure", "build", "rebuild"))


def prepare(manifest, platform, jobs, host, offline, run, *, env=None, toolset="auto"):
    """Called under the Windows build lock. Return the child environment.
    The existing registration script validates PE, COFF and configured headers.
    Never overwrite a manifest and never produce a substitute/fake SDK.
    """
    manifest = manifest.resolve()
    if manifest.exists():
        return None
    env = developer_environment(platform, host, toolset) if env is None else env
    selection = selected_toolchain(env, platform, toolset)
    _, _, env = cmake_tools(platform, host, True, env, toolset)
    missing = [tool for tool in ("cl.exe", "nmake.exe", "perl.exe", "cmake.exe", "ctest.exe")
               if not shutil.which(tool, path=env.get("PATH", ""))]
    w.require(not missing, f"Missing required tools: {', '.join(missing)}. Install Perl and CMake/CTest if absent; use VS 2022/2026 C++ desktop tools.")
    archive = get_xz(w.ROOT, offline)
    workspace = fresh_sdk_root()
    print(f"Preparing native {platform} Release SDK from pinned sources: {workspace}", flush=True)
    print(f"SDK preparation logs: {workspace / 'sdk-preparation-receipt.json'} and numbered .log files", flush=True)
    run(sys.executable, [w.ROOT / "tools/prepare_windows_sdk.py", "build",
                         "--platform", platform, "--configuration", "Release",
                         "--manifest", manifest, "--sdk-root", workspace,
                         "--xz-archive", archive, "--xz-sha256", XZ_SHA256,
                         "--jobs", str(jobs), "--toolset", selection["toolset"]], env=env)
    w.require(manifest.is_file(), "SDK preparation exited but did not publish the required manifest")
    w.read_sdk(manifest, platform, "Release", "native")
    return env
