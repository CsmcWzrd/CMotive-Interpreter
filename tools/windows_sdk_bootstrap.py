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


def valid_dev_env(env, target, toolset="auto"):
    env = {k.upper(): v for k, v in env.items()}
    arch = env.get("VSCMD_ARG_TGT_ARCH", "").lower()
    if arch == "x64":
        arch = "amd64"
    major = vs_major(env)
    family = msvc_family(env.get("VCTOOLSVERSION"))
    cl = shutil.which("cl.exe", path=env.get("PATH", ""))
    nmake = shutil.which("nmake.exe", path=env.get("PATH", ""))
    bound = env.get("VCTOOLSINSTALLDIR")
    if bound and cl and not Path(cl).resolve().is_relative_to(Path(bound).resolve()):
        return False
    return (major is not None and family is not None and
            (major == 18 or family == "v143") and
            (toolset in ("auto", "ClangCL") or toolset == family) and
            arch == ARCH[target] and bool(env.get("VSINSTALLDIR")) and
            bool(cl and nmake))


def selected_toolchain(env, target, requested="auto"):
    env = {k.upper(): v for k, v in env.items()}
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


def parse_environment(raw):
    """cmd /u set writes UTF-16LE. Do not expose environment values in logs."""
    values = {}
    for line in raw.decode("utf-16-le").splitlines():
        key, sep, value = line.partition("=")
        if sep and key:
            values[key.upper()] = value
    return values


def vswhere_path(env):
    for key in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432"):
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


def cmake_tools(target, host, require_ctest, env=None, toolset="auto"):
    """Initialize the chosen VS once and verify CMake supports its generator.

    Try the bundled pair first, then other entries on PATH. A VS 2026
    installation must not run an older CMake which only supports VS 2022.
    """
    env = developer_environment(target, host, toolset) if env is None else env
    selection = selected_toolchain(env, target, toolset)
    env = with_bundled_cmake(env)
    candidates = []
    for entry in env.get("PATH", "").split(os.pathsep):
        if entry:
            cmake = shutil.which("cmake", path=entry)
            if cmake and cmake not in candidates:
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


def discover_instances(env):
    locator = vswhere_path(env)
    # Component IDs are version-specific. Enumerate completed supported
    # instances; prove their real initialized toolchain rather than relying
    # on the VS2022-only component query (which excludes VS version 18).
    result = subprocess.run([str(locator), "-products", "*", "-version", "[17.0,19.0)",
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
            if row.get("isComplete", True) and row.get("isLaunchable", True) and not row.get("isPrerelease", False):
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
    # Default developer environment is a safe final probe when discovery
    # metadata is incomplete, except explicit v143 on VS18: must request it.
    if requested == "v143" and major == 18:
        return versions + ([] if "14.44" in versions else ["14.44"])
    if requested == "v145" and major == 17:
        return []
    return versions + [None]


def developer_environment(target, host, toolset="auto"):
    env = {k.upper(): v for k,v in os.environ.items()}
    if valid_dev_env(env, target, toolset):
        return with_bundled_cmake(env)
    # Do not run a second setup on top of a mismatched developer prompt;
    # Microsoft's tools do not support arbitrary reinitialization.
    w.require(not env.get("VSCMD_VER"), "Existing VS developer prompt targets another architecture or toolset. Open a fresh PowerShell or matching VS 2022/2026 Developer Command Prompt.")
    instances = discover_instances(os.environ)
    command = Path(env.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "cmd.exe"
    choices = ["arm64", "amd64", "x86"] if host == w.MACHINES["ARM64"] else ["amd64", "x86"] if host == w.MACHINES["x64"] else ["x86"]
    for version, installation in instances:
        major = version[0]
        init = installation / "Common7/Tools/VsDevCmd.bat"
        if not init.is_file() or any(c in str(init) for c in '"%&|<>^!\r\n'):
            continue
        for compiler_version in installed_toolsets(installation, major, toolset):
            for host_arch in choices:
                opt = f" -vcvars_ver={compiler_version}" if compiler_version else ""
                cmd = f'call "{init}" -no_logo -arch={ARCH[target]} -host_arch={host_arch}{opt} >nul 2>&1 && set'
                result = subprocess.run([str(command), "/d", "/u", "/v:off", "/c", cmd], env=env,
                                        capture_output=True, timeout=90)
                if result.returncode:
                    continue
                configured = parse_environment(result.stdout)
                if (valid_dev_env(configured, target, toolset) and vs_major(configured) == major and
                        os.path.normcase(os.path.normpath(configured["VSINSTALLDIR"])) == os.path.normcase(os.path.normpath(str(installation))) and
                        (compiler_version is None or configured["VCTOOLSVERSION"] == compiler_version or
                         configured["VCTOOLSVERSION"].startswith(compiler_version + "."))):
                    selected = selected_toolchain(configured, target, toolset)
                    print(f"VS {major} developer tools configured for {target} ({selected['toolset']}, {selected['vc_tools_version']}; host tools {host_arch})", flush=True)
                    return with_bundled_cmake(configured, installation)
    suffix = {"Win32": "x86.x64", "x64": "x86.x64", "ARM": "ARM", "ARM64": "ARM64"}[target]
    old = "Microsoft.VisualStudio.Component.VC.14.44.17.14." + suffix
    raise ValueError(f"No matching VS 2022/2026 {target} compiler for requested toolset {toolset}. "
                     f"Discovered VS versions: {[v[0] for v,_ in instances]}. "
                     f"In Visual Studio Installer install Desktop development with C++, {COMPONENT[target]} "
                     f"(latest), or {old} for explicit v143; install a Windows SDK. "
                     "Open fresh PowerShell and retry. VS 2026 requires CMake 4.2+.")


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
