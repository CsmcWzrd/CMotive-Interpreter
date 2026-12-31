#!/usr/bin/env python3
"""Validate retained native qualification evidence and native test bindings.

No receipt label establishes execution by itself. The verifier reads retained
inputs, object headers, configurations, results and raw logs. It does not
attest an external machine or substitute for sanitizer/race qualification.
Boost Software License 1.0.
"""
import ast
import hashlib
import importlib.util
import json
import lzma
import os
from pathlib import Path, PurePosixPath
import platform
import posixpath
import re
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET


FORMAT = 2
SCHEMA = "cmotive-native-evidence"
REQUIRED_ARTIFACTS = frozenset({
    "compiler", "vm", "image_builder", "parrot_runtime", "compiler_image",
    "vm_image", "stdlib_core", "stdlib_sys", "stdlib_stl",
    "fixture_preprocessor", "fixture_exz",
})
BINARY_ROLES = frozenset({
    "compiler", "vm", "image_builder", "parrot_runtime",
    "fixture_preprocessor", "fixture_exz",
})
SUITES = {
    "integration": ("tests/test_integration.py", "integration-report.json"),
    "driver-hardening": ("tests/test_driver_hardening.py", None),
    "compiler-semantics": ("tests/test_compiler_semantics.py", None),
    "preprocessor": ("tests/test_preprocessor.py", None),
    "exz-independent": ("tests/test_exz.py", None),
    "numeric-edges": ("tests/test_numeric_edges.py", "numeric-edges.json"),
    "original-preprocessor-replay": ("tests/replay_original_preprocessor.py", "original-preprocessor-replay.json"),
    "original-semantic-probes": ("tests/test_original_conformance.py", "original-conformance.json"),
    "original-language-replay": ("tests/replay_original_language.py", "original-language-replay.json"),
    "original-examples-inventory": ("tests/inventory_original_examples.py", "original-examples-inventory.json"),
    "tool-images": ("tests/test_tool_images.py", "tool-bytecode-images.json"),
    "language-completion": ("tests/test_language_completion.py", None),
    "sys-stdlib": ("tests/test_sys_stdlib.py", None),
    "sys-stl": ("tests/test_sys_stl.py", None),
    "sys-compatibility": ("tests/test_sys_compatibility.py", None),
    "sys-extended": ("tests/test_sys_extended.py", None),
    "main-arguments": ("tests/test_main_arguments.py", None),
    "parrot-patches": ("tests/test_parrot_patches.py", None),
    "stdlib-replay": ("tests/test_stdlib_replay.py", "stdlib-replay-report.json"),
    "stdlib-models": ("tests/test_stdlib_models.py", "stdlib-models-report.json"),
    "class-value-arrays": ("tests/test_class_value_arrays.py", None),
    "legacy-compatibility": ("tests/test_legacy_compatibility.py", None),
    "array-value-models": ("tests/test_array_value_models.py", None),
    "formatted-output": ("tests/test_formatted_output.py", None),
    "format-library": ("tests/test_format_library.py", None),
    "network-transfer": ("tests/test_network_transfer.py", None),
    "ssh-snmp": ("tests/test_ssh_snmp.py", None),
    "tls-quic": ("tests/test_tls_quic.py", None),
    "web-backend": ("tests/test_web_backend.py", None),
    "backend-services": ("tests/test_backend_services.py", None),
    "database": ("tests/test_database.py", None),
    "noncopyable": ("tests/test_noncopyable.py", None),
    "xml": ("tests/test_xml.py", None),
    "regex": ("tests/test_regex.py", None),
    "unicode": ("tests/test_unicode.py", None),
    "native-evidence": ("tests/test_native_evidence.py", None),
    "runtime-diagnostics": ("tests/test_runtime_diagnostics.py", None),
    "sorting-diagnostic": ("tests/test_sorting_diagnostic.py", None),
    "provider-imap-evidence": ("tests/test_provider_imap_evidence.py", None),
    "provider-build-records": ("tests/test_provider_build_records.py", None),
    "adapter-bindings": ("tests/test_adapter_bindings.py", None),
}
# Strict LSan has a separate gate. These exact ordinary TLS cases include the
# declared ASan/UBSan run, but never silently count the strict detector as PASS.
SUITE_SELECTORS = {"tls-quic": (
    "TLSQUIC.test_native_binary_streams_lifetimes_and_rejections",
    "TLSQUIC.test_native_address_and_undefined_sanitizers",
    "TLSQUIC.test_interpreted_tls_classes",
    "TLSQUIC.test_interpreted_quic_classes",
)}
REQUIRED_CTEST = frozenset({
    "platform", "native_launch", "parrot_integer_opcodes", "parrot_bridge",
    "extended_bridge", "format_bridge", "parrot_bridge_lifetime", "parrot_lifetime_paths",
    "parrot_offsets", "parrot_random", "parrot_alarm", "parrot_callback",
    "exz", "compiler_fuzz", "extended_carrier",
    *("extended80_" + name for name in ("portable", "parse", "format", "fma", "integral", "decimal", "hex", "sqrt_rem", "status", "algebra", "trig", "pow", "erf", "erfc")),
})
SNAPSHOT_EXCLUSIONS = (
    "Existing native binaries and generated EXZ/PBC files",
    "Existing configured vendor SDK and build directories",
    "Previous evidence, test-generated outputs, caches and temporary files",
    "Documentation not used as a build or test input",
)
QUALIFICATION_EXCLUSIONS = {
    "linux-native-components": "The Linux-only runner is replaced here by native CMake/CTest and the required native fixture suites.",
    "linux-clean-build": "Two offline Linux Make builds do not qualify another native platform; this receipt proves the recorded native CMake build and relocation only.",
    "linux-distribution-tools": "Linux release-archive infrastructure is qualified separately; it does not execute this native installation.",
    "sanitizers-and-races": "Independent ASan/UBSan/LSan/TSan qualification remains a separate production requirement; this receipt makes no detector claim.",
}
BASE_COMMANDS = frozenset({
    "cmake-version", "ctest-version", "python-version",
    "native-configure", "native-build", "native-ctest", "native-install",
    "host-probe-configure", "host-probe-build", "host-probe-run",
    "installed-vm-version", "installed-compiler-version",
    "relocated-vm-version", "relocated-compiler-version",
    "image-rebuild-first", "image-rebuild-second",
    "stdlib-CMotiveAndObjective", "stdlib-Sys", "stdlib-SysSTL",
    "boundary-start", "boundary-end", "library-compile", "library-refuse",
    "linked-compile", "linked-run", "inspect", "verify", "direct-image",
    "missing-image-version", "missing-image-compile", "damaged-image",
    *("source-" + str(number) + "-" + phase
      for number in range(8) for phase in ("build", "run")),
})
NEGATIVE_COMMANDS = frozenset({
    "boundary-start", "boundary-end", "library-refuse",
    "missing-image-version", "missing-image-compile", "damaged-image",
})
NUMERIC_PROFILE = {
    "char_bit": 8, "parrot_int_bytes": 8, "parrot_float_bytes": 8,
    "long_double_bytes": 16, "long_double_mant_dig": 64,
    "long_double_max_exp": 16384, "long_double_min_exp": -16381,
    "little_endian": True, "long_double_binary80_layout": True,
}


def numeric_profile_supported(identity):
    """Check native binary80 representation separately from the fixed VM wire width."""
    if not isinstance(identity, dict):
        return False
    storage = identity.get("long_double_bytes")
    if type(storage) is not int or storage not in (12, 16):
        return False
    if storage == 12 and identity.get("architecture") != "x86":
        return False
    return all(type(identity.get(key)) is type(expected) and identity[key] == expected
               for key, expected in NUMERIC_PROFILE.items() if key != "long_double_bytes")


HOST_PROBE_SOURCE_SHA256 = "022d4e9dc0aa5bd7c0c60b658bf457ad2cf9cdbfb61cbddac9f8dd4fcfcbe06d"
SYSTEM_RUNTIME_LIBRARIES = frozenset({
    "libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1",
    "libresolv.so.2", "libgcc_s.so.1", "libstdc++.so.6", "liblzma.so.5",
    # Parrot inherits -lcrypt from Perl; sanitizer links can retain this OS ABI
    # even when ordinary --as-needed linking drops it. It is not libcrypto.
    "libcrypt.so.1",
    "ld-linux-x86-64.so.2", "ld-linux.so.2", "ld-linux-aarch64.so.1",
    "ld-linux-armhf.so.3",
})
PRIVATE_LIBRARY_STEMS = {
    "openssl": ("libssl.so", "libcrypto.so"), "curl": ("libcurl.so",),
    "nghttp2": ("libnghttp2.so",), "nghttp3": ("libnghttp3.so",),
    "ngtcp2": ("libngtcp2.so", "libngtcp2_crypto_ossl.so"), "libssh": ("libssh.so",),
    "net-snmp": ("libnetsnmp.so",), "zlib": ("libz.so",), "sqlite": ("libsqlite3.so",),
    "libxml2": ("libxml2.so",), "pcre2": ("libpcre2-8.so",), "icu": ("libicuuc.so", "libicudata.so"),
}
SANITIZER_RUNTIME_SONAMES = {
    "libasan.so": "libasan.so.8", "libubsan.so": "libubsan.so.1", "libtsan.so": "libtsan.so.2",
}
EVIDENCE_SUITES = frozenset({
    "integration", "tool-images", "original-preprocessor-replay",
    "original-semantic-probes", "original-language-replay", "stdlib-replay", "stdlib-models",
})


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def clean_loader_environment(environment=None):
    """Remove loader overrides without changing the caller's environment."""
    result = dict(os.environ if environment is None else environment)
    for name in list(result):
        if name.startswith(("LD_", "DYLD_")) or name in {
                "PARROT_RUNTIME", "OPENSSL_CONF", "OPENSSL_CONF_INCLUDE", "OPENSSL_MODULES"}:
            result.pop(name, None)
    return result


def runtime_library(path):
    name = Path(path).name.lower()
    return name.endswith((".dll", ".dylib")) or re.search(r"\.so(?:\.\d+)*$", name) is not None


def runtime_libraries(directory):
    """Retain SONAME aliases and nested provider modules as distinct files."""
    directory = Path(directory)
    return sorted(path for path in directory.rglob("*") if path.is_file() and runtime_library(path))


def _sanitizer_runtime_inventory(pins):
    if not isinstance(pins, dict) or not pins or len(pins) > len(SANITIZER_RUNTIME_SONAMES):
        raise ValueError("Diagnostic sanitizer pins must name one to three exact runtimes")
    result = {}
    host = host_identity()
    for name, expected in pins.items():
        if not isinstance(name, str) or not valid_digest(expected):
            raise ValueError("Invalid diagnostic sanitizer runtime pin")
        path = Path(name)
        if not path.is_absolute() or path.is_symlink() or not path.is_file() or str(path.resolve(strict=True)) != name:
            raise ValueError("Sanitizer runtime pin must be a canonical absolute regular file")
        if sha(path) != expected:
            raise ValueError("Pinned sanitizer runtime hash changed")
        identity = native_binary_identity(path)
        if identity["system"] != "Linux" or any(identity[key] != host[key] for key in ("architecture", "pointer_bytes")):
            raise ValueError("Pinned sanitizer runtime targets another host")
        soname = elf_dynamic(path)["soname"]
        if soname not in SANITIZER_RUNTIME_SONAMES.values() or soname in result:
            raise ValueError("Only distinct supported sanitizer runtime SONAMEs may be pinned")
        result[soname] = {"path": name, "sha256": expected}
    return result


def sanitizer_runtime_pins(compiler, libraries=("libasan.so", "libubsan.so")):
    """Pin compiler-selected diagnostic runtimes; production audits never use these."""
    if (not isinstance(compiler, (str, os.PathLike)) or not libraries or
            len(libraries) != len(set(libraries)) or any(name not in SANITIZER_RUNTIME_SONAMES for name in libraries)):
        raise ValueError("Unsupported compiler or sanitizer runtime selection")
    pins = {}
    for name in libraries:
        result = subprocess.run([str(compiler), "-print-file-name=" + name],
                                env=clean_loader_environment(), capture_output=True, text=True, timeout=30)
        output = result.stdout.strip()
        if result.returncode or result.stderr.strip() or not output or len(output.splitlines()) != 1:
            raise ValueError("Compiler did not identify its diagnostic sanitizer runtime")
        path = Path(output)
        if not path.is_absolute():
            raise ValueError("Compiler sanitizer runtime location is unavailable or not absolute")
        path = path.resolve(strict=True)
        if elf_dynamic(path)["soname"] != SANITIZER_RUNTIME_SONAMES[name]:
            raise ValueError("Compiler selected an unsupported sanitizer runtime ABI")
        pins[str(path)] = sha(path)
    _sanitizer_runtime_inventory(pins)
    return pins


def elf_dynamic(path):
    """Read ELF dynamic metadata directly; no developer tool on PATH is needed."""
    data = Path(path).read_bytes()
    if data[:4] != b"\x7fELF" or len(data) < 52 or data[4] not in (1, 2) or data[5] not in (1, 2):
        raise ValueError("Expected a supported ELF object: " + str(path))
    endian = "<" if data[5] == 1 else ">"
    wide = data[4] == 2
    if wide:
        if len(data) < 64:
            raise ValueError("Truncated ELF header")
        offset = struct.unpack_from(endian + "Q", data, 32)[0]
        entry_size, count = struct.unpack_from(endian + "HH", data, 54)
        layout, minimum = "IIQQQQQQ", 56
    else:
        offset = struct.unpack_from(endian + "I", data, 28)[0]
        entry_size, count = struct.unpack_from(endian + "HH", data, 42)
        layout, minimum = "IIIIIIII", 32
    if count > 4096 or count and (entry_size < minimum or offset + entry_size * count > len(data)):
        raise ValueError("Invalid ELF program-header bounds")
    segments, dynamic, interpreter = [], None, None
    for index in range(count):
        row = struct.unpack_from(endian + layout, data, offset + index * entry_size)
        kind = row[0]
        file_offset, address, size = (row[2], row[3], row[5]) if wide else (row[1], row[2], row[4])
        if file_offset + size > len(data):
            raise ValueError("ELF segment exceeds its file")
        if kind == 1:
            segments.append((address, file_offset, size))
        elif kind == 2:
            dynamic = (file_offset, size)
        elif kind == 3:
            encoded = data[file_offset:file_offset + size]
            if not encoded.endswith(b"\0") or b"\0" in encoded[:-1]:
                raise ValueError("Invalid ELF interpreter string")
            interpreter = encoded[:-1].decode("utf-8")
    result = {"needed": [], "rpath": [], "runpath": [], "soname": None, "interpreter": interpreter}
    if dynamic is None:
        return result
    fields, string_address, string_size = [], None, None
    width, value_layout = (16, "qQ") if wide else (8, "iI")
    start, length = dynamic
    if length % width:
        raise ValueError("Invalid ELF dynamic-table size")
    for position in range(start, start + length, width):
        tag, value = struct.unpack_from(endian + value_layout, data, position)
        if tag == 0:
            break
        if tag == 5:
            string_address = value
        elif tag == 10:
            string_size = value
        elif tag in (1, 14, 15, 29):
            fields.append((tag, value))
    if not fields:
        return result
    if string_address is None or string_size is None:
        raise ValueError("ELF dynamic strings have no bounded string table")
    matches = [file_offset + string_address - address for address, file_offset, size in segments
               if address <= string_address and string_address + string_size <= address + size]
    if len(matches) != 1:
        raise ValueError("ELF string table is not contained in one file-backed segment")
    table = data[matches[0]:matches[0] + string_size]
    for tag, value in fields:
        if value >= len(table) or b"\0" not in table[value:]:
            raise ValueError("ELF dynamic string exceeds its table")
        text = table[value:table.index(b"\0", value)].decode("utf-8")
        if any(ord(character) < 32 or ord(character) == 127 for character in text):
            raise ValueError("Control character in ELF dynamic metadata")
        if tag == 1:
            if not text or "/" in text or "\\" in text:
                raise ValueError("ELF dependency must name a relocatable SONAME")
            result["needed"].append(text)
        elif tag == 14:
            result["soname"] = text
        else:
            result["rpath" if tag == 15 else "runpath"].append(text)
    return result


def audit_linux_runtime(root, programs, libraries=None, *, sanitizer_pins=None):
    """Measure private ELF resolution after relocation, with no loader overrides.

    Receipts contain root-relative filenames and hashes, never ASLR addresses
    or the old SDK/build prefix. The OS C/C++ runtime and exact baseline
    liblzma/libcrypt ABIs are allowed; SDK curl/SSH/SNMP/TLS/QUIC/zlib/SQLite/XML/PCRE2/ICU
    may not fall back.
    """
    root = Path(root).resolve()
    sanitizer_inventory = _sanitizer_runtime_inventory(sanitizer_pins) if sanitizer_pins is not None else {}
    used_sanitizers = set()
    programs = [Path(path).absolute() for path in programs]
    if libraries is None:
        libraries = [path for directory in (root / "lib", root / "bin", root / "3rd_party/install/lib")
                     for path in runtime_libraries(directory)]
    files = sorted(set(programs + [Path(path).absolute() for path in libraries]))
    metadata = {}
    for path in files:
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
            raise ValueError("Runtime artifacts must be regular files inside their installation: " + str(path))
        identity = native_binary_identity(path)
        host = host_identity()
        if identity["system"] != "Linux" or any(identity[key] != host[key] for key in ("architecture", "pointer_bytes")):
            raise ValueError("Linux runtime audit encountered another native target")
        metadata[path] = elf_dynamic(path)
    interpreters = {metadata[path]["interpreter"] for path in programs if metadata[path]["interpreter"]}
    if len(interpreters) != 1:
        raise ValueError("Runtime audit requires one actual system ELF interpreter")
    interpreter = Path(interpreters.pop())
    if not interpreter.is_absolute() or interpreter.name not in SYSTEM_RUNTIME_LIBRARIES or not interpreter.is_file():
        raise ValueError("Unsupported system ELF interpreter")
    environment = clean_loader_environment()
    environment["PATH"] = ""
    available = {path.resolve() for path in files}
    rows = []
    for path in files:
        values = metadata[path]
        for search in values["rpath"] + values["runpath"]:
            for item in search.split(":"):
                if item.startswith("${ORIGIN}"):
                    tail = item[len("${ORIGIN}"):]
                elif item.startswith("$ORIGIN"):
                    tail = item[len("$ORIGIN"):]
                else:
                    raise ValueError("Runtime search path is not relative to its object: " + str(path))
                if tail and not tail.startswith("/") or "$" in tail:
                    raise ValueError("Invalid relative runtime search path")
                if not (path.parent / tail.lstrip("/")).resolve().is_relative_to(root):
                    raise ValueError("Runtime search path escapes its installation")
        loaded = []
        if values["needed"]:
            command = subprocess.run([str(interpreter), "--list", str(path)], env=environment,
                                     cwd=root, capture_output=True, text=True, timeout=30)
            if command.returncode or "not found" in command.stdout or command.stderr.strip():
                raise ValueError("Unresolved relocated runtime: " + path.relative_to(root).as_posix() +
                                 "\n" + command.stdout + command.stderr)
            for name, destination in re.findall(r"^\s*(\S+)\s+=>\s+(.+?)\s+\(0x[0-9a-fA-F]+\)\s*$", command.stdout, re.M):
                target = Path(destination).resolve(strict=True)
                if target.is_relative_to(root):
                    if target not in available:
                        raise ValueError("Resolved private library was not retained in the runtime inventory: " + name)
                    loaded.append({"name": name, "path": target.relative_to(root).as_posix(), "sha256": sha(target)})
                elif name in sanitizer_inventory:
                    pin = sanitizer_inventory[name]
                    if str(target) != pin["path"] or sha(target) != pin["sha256"]:
                        raise ValueError("Loaded diagnostic sanitizer runtime differs from its exact pin: " + name)
                    used_sanitizers.add(name)
                    loaded.append({"name": name, "system": True, "sanitizer": True,
                                   "system_path": pin["path"], "sha256": pin["sha256"]})
                elif name in SYSTEM_RUNTIME_LIBRARIES:
                    loaded.append({"name": name, "system": True})
                else:
                    raise ValueError("Private SDK dependency fell back outside its installation: " + name)
            resolved = {item["name"] for item in loaded}
            if set(values["needed"]) - resolved - {interpreter.name}:
                raise ValueError("Loader output did not establish every direct dependency")
        rows.append({"path": path.relative_to(root).as_posix(), "sha256": sha(path),
                     "needed": values["needed"], "rpath": values["rpath"], "runpath": values["runpath"],
                     "loaded": sorted(loaded, key=lambda item: item["name"])})
    if set(sanitizer_inventory) != used_sanitizers:
        raise ValueError("Pinned diagnostic sanitizer runtimes were not observed by the loader")
    result = {"format": 1, "system": "Linux", "loader": interpreter.name,
              "loader_overrides_removed": True, "system_allowlist": sorted(SYSTEM_RUNTIME_LIBRARIES), "objects": rows}
    if sanitizer_inventory:
        result["sanitizer_runtime_sha256"] = dict(sanitizer_pins)
    return result


def _network_build_module():
    # release_gate also loads this verifier by explicit file location. Resolve
    # the sibling helper independently of the caller's package/sys.path setup.
    spec = importlib.util.spec_from_file_location("cmotive_native_network_inputs", Path(__file__).with_name("network_build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def valid_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def architecture(value):
    if not isinstance(value, str):
        return ""
    return {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64",
            "i386": "x86", "i486": "x86", "i586": "x86", "i686": "x86",
            "win32": "x86", "armv6l": "arm", "armv7l": "arm",
            "armv8l": "arm", "arm32": "arm"}.get(value.lower(), value.lower())


def windows_os_architecture():
    """Measure native Windows OS architecture, not an emulated process."""
    spec = importlib.util.spec_from_file_location(
        "cmotive_native_windows_machine", Path(__file__).with_name("windows_vs2022.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    host = module.native_machine()
    return {module.MACHINES["Win32"]: "x86", module.MACHINES["x64"]: "x86_64",
            module.MACHINES["ARM"]: "arm", module.MACHINES["ARM64"]: "aarch64"}[host]


def host_identity():
    machine = platform.machine()
    host = {"system": platform.system(), "machine": machine,
            "architecture": architecture(machine), "pointer_bytes": struct.calcsize("P")}
    if host["system"] == "Windows":
        try:
            host["os_native_architecture"] = windows_os_architecture()
        except (OSError, ValueError, KeyError):
            # Unavailable OS identity cannot establish native execution.
            host["os_native_architecture"] = ""
    return host


def target_id(host):
    return str(host.get("system", "")) + "-" + architecture(host.get("architecture", ""))


def safe_path(root, name, *, directory=False):
    """Resolve only canonical POSIX-relative paths within a retained root."""
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("Invalid retained relative path: " + repr(name))
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or str(relative) != name:
        raise ValueError("Invalid retained relative path: " + repr(name))
    root = Path(root).resolve()
    result = root.joinpath(*relative.parts)
    try:
        result.resolve(strict=True).relative_to(root)
    except (OSError, ValueError) as error:
        raise ValueError("Retained path is absent or escapes its root: " + name) from error
    if directory and not result.is_dir() or not directory and not result.is_file():
        raise ValueError("Retained path has the wrong file type: " + name)
    return result


def native_binary_identity(path):
    """Read a thin ELF, PE or Mach-O object's declared target without executing it."""
    data = Path(path).read_bytes()
    if data[:4] == b"\x7fELF":
        if len(data) < 64 or data[4] not in (1, 2) or data[5] not in (1, 2):
            raise ValueError("Invalid ELF object header")
        order = "<" if data[5] == 1 else ">"
        machine = struct.unpack_from(order + "H", data, 18)[0]
        arch = {3: "x86", 40: "arm", 62: "x86_64", 183: "aarch64"}.get(machine)
        pointer = 4 if data[4] == 1 else 8
        system, kind = "Linux", "ELF"
    elif data[:2] == b"MZ":
        if len(data) < 64:
            raise ValueError("Invalid PE DOS header")
        offset = struct.unpack_from("<I", data, 60)[0]
        if offset > len(data) - 26 or data[offset:offset + 4] != b"PE\0\0":
            raise ValueError("Invalid PE object header")
        machine = struct.unpack_from("<H", data, offset + 4)[0]
        magic = struct.unpack_from("<H", data, offset + 24)[0]
        arch = {0x14c: "x86", 0x1c4: "arm", 0x8664: "x86_64", 0xaa64: "aarch64"}.get(machine)
        pointer = {0x10b: 4, 0x20b: 8}.get(magic)
        system, kind = "Windows", "PE"
    elif data[:4] in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
                       b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xce"):
        if len(data) < 32:
            raise ValueError("Invalid Mach-O object header")
        order = "<" if data[0] in (0xce, 0xcf) else ">"
        magic, machine = struct.unpack_from(order + "II", data)
        arch = {7: "x86", 12: "arm", 0x1000007: "x86_64", 0x100000c: "aarch64"}.get(machine)
        pointer = 8 if magic == 0xfeedfacf else 4
        system, kind = "Darwin", "Mach-O"
    else:
        raise ValueError("Expected a native thin ELF, PE or Mach-O binary: " + str(path))
    if arch is None or pointer is None or pointer != (4 if arch in {"x86", "arm"} else 8):
        raise ValueError("Unsupported or inconsistent native object architecture")
    return {"format": kind, "system": system, "architecture": arch, "pointer_bytes": pointer}


def exz_identity(path):
    """Check the stored command/library kind without loading its bytecode."""
    data = Path(path).read_bytes()
    if not data or len(data) % 4096:
        raise ValueError("Native bytecode archive is not physically padded")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    raw = decoder.decompress(data, max_length=256 * 1024 * 1024)
    if (not decoder.eof or decoder.check != lzma.CHECK_CRC64 or
            any(decoder.unused_data) or len(raw) < 4096 or raw[:8] != b"CMEXZ002"):
        raise ValueError("Native bytecode archive has an invalid XZ/container envelope")
    version, kind, count, alignment, length = struct.unpack_from("<IIIIQ", raw, 8)
    if (version, alignment, length) != (2, 4096, len(raw)) or kind not in (1, 2) or not count:
        raise ValueError("Native bytecode archive dimensions are invalid")
    if raw[64:96] != hashlib.sha256(raw[4096:]).digest():
        raise ValueError("Native bytecode archive payload hash differs")
    offset, names = 4096, []
    for _ in range(count):
        header = raw[offset:offset + 4096]
        if len(header) != 4096:
            raise ValueError("Native bytecode member header is truncated")
        role, name_size, data_size, text_size, data_pad, text_pad = struct.unpack_from("<IIQQQQ", header)
        if not 0 < name_size <= 3992 or data_pad != (data_size + 4095) // 4096 * 4096 or text_pad != (text_size + 4095) // 4096 * 4096:
            raise ValueError("Native bytecode member dimensions are invalid")
        name = header[104:104 + name_size].decode("ascii")
        if any(header[104 + name_size:]):
            raise ValueError("Native bytecode member header padding is nonzero")
        offset += 4096
        text, payload = raw[offset:offset + text_size], raw[offset + text_pad:offset + text_pad + data_size]
        if (len(text) != text_size or len(payload) != data_size or
                any(raw[offset + text_size:offset + text_pad]) or
                any(raw[offset + text_pad + data_size:offset + text_pad + data_pad])):
            raise ValueError("Native bytecode member data or padding is invalid")
        if hashlib.sha256(payload).digest() != header[40:72] or hashlib.sha256(text).digest() != header[72:104]:
            raise ValueError("Native bytecode member hash differs")
        if not payload.startswith(b"\xfePBC\r\n\x1a\n"):
            raise ValueError("Native bytecode member is not Parrot PBC")
        if role not in (1, 2) or name in names:
            raise ValueError("Native bytecode member role/name is invalid")
        if role == 1 and not name.endswith(".EXZCMOT") or role == 2 and not name.endswith(".LIBCMOT"):
            raise ValueError("Native bytecode member suffix differs from its role")
        names.append(name)
        offset += text_pad + data_pad
    if offset != len(raw) or kind == 1 and sum(name.endswith(".EXZCMOT") for name in names) != 1 or kind == 2 and any(name.endswith(".EXZCMOT") for name in names):
        raise ValueError("Native bytecode entry point or trailing extent is invalid")
    return {"kind": "executable" if kind == 1 else "library", "members": names}


def host_errors(host):
    if not isinstance(host, dict):
        return ["Native host metadata is absent"]
    errors = []
    if host.get("system") not in {"Linux", "Darwin", "Windows"}:
        errors.append("Unsupported native host system")
    arch = host.get("architecture")
    if arch not in {"x86", "arm", "x86_64", "aarch64"} or architecture(host.get("machine")) != arch:
        errors.append("Native machine and architecture differ")
    if host.get("system") == "Windows" and host.get("os_native_architecture") != arch:
        errors.append("Windows native OS architecture is unavailable or differs from the executing process")
    pointer = host.get("pointer_bytes")
    if type(pointer) is not int or pointer != (4 if arch in {"x86", "arm"} else 8):
        errors.append("Native pointer width differs from the machine architecture")
    return errors


def load_artifact_manifest(root, manifest_path, require_host=True):
    """Load explicit native test bindings using actual native filenames and bytes."""
    root = Path(root).resolve()
    manifest_path = Path(manifest_path)
    if not manifest_path.is_absolute():
        manifest_path = root / manifest_path
    try:
        relative = manifest_path.resolve(strict=True).relative_to(root).as_posix()
    except (OSError, ValueError) as error:
        raise ValueError("Native artifact manifest must be retained inside its snapshot") from error
    manifest_path = safe_path(root, relative)
    value = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("format") != 1 or value.get("scope") != "native-test-artifacts":
        raise ValueError("Invalid native artifact manifest schema")
    errors = host_errors(value.get("host"))
    if require_host and value.get("host") != host_identity():
        errors.append("Native artifact manifest does not match the executing host")
    items = value.get("artifacts")
    if not isinstance(items, dict) or not REQUIRED_ARTIFACTS.issubset(items):
        errors.append("Native artifact manifest lacks required roles")
        items = {}
    paths = []
    for role, row in items.items():
        if role not in REQUIRED_ARTIFACTS and not role.startswith("runtime_dependency_"):
            errors.append("Unknown native artifact role: " + str(role))
        if not isinstance(row, dict):
            errors.append("Invalid native artifact entry: " + str(role))
            continue
        try:
            path = safe_path(root, row.get("path"))
            if not valid_digest(row.get("sha256")) or sha(path) != row["sha256"]:
                raise ValueError("Native artifact bytes changed: " + role)
            paths.append(row["path"])
            if role in BINARY_ROLES or role.startswith("runtime_dependency_"):
                identity = native_binary_identity(path)
                if any(identity[key] != value["host"].get(key)
                       for key in ("system", "architecture", "pointer_bytes")):
                    raise ValueError("Native artifact target differs: " + role)
            else:
                identity = exz_identity(path)
                expected = "executable" if role in {"compiler_image", "vm_image"} else "library"
                if identity["kind"] != expected:
                    raise ValueError("Native artifact archive kind differs: " + role)
        except (OSError, ValueError, TypeError) as error:
            errors.append(str(error))
    if len(paths) != len(set(paths)):
        errors.append("Distinct native artifact roles alias the same path")
    if errors:
        raise ValueError("; ".join(errors))
    return value


def save_json(path, report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".native-receipt-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def phase2_product_inputs(root):
    """Apache source/recipes and corresponding sources, excluding build output."""
    root = Path(root)
    module = root / "apache"
    paths = [p for p in module.rglob("*") if p.is_file()
             and "__pycache__" not in p.parts and "build" not in p.relative_to(module).parts
             and (p.suffix in {".c", ".h", ".py", ".json", ".md", ".in", ".conf"} or p.name == "Makefile")]
    for name in ("downloads", "licenses"):
        paths += [p for p in (root / "3rd_party/apache" / name).rglob("*") if p.is_file()]
    return sorted(set(paths))


def phase2_test_inputs(root):
    """Retain the nested public-provider harness without generated caches."""
    base = Path(root) / "tests/provider_imap"
    return sorted(p for p in base.rglob("*") if p.is_file()
                  and p.suffix not in {".pyc", ".pyo"} and "__pycache__" not in p.parts)


def windows_layout_inputs(root):
    """Checked-in build entry points and Windows layout; never retain local SDK manifests."""
    root = Path(root)
    names = ("CMotive-Interpreter.sln", "build-windows.bat", "build-windows-portable-binary80.bat", "build-unix.bash", "BUILDING.md",
             "windows/CMotive-Interpreter.vcxproj",
             "windows/CMotive-Interpreter.vcxproj.filters", "windows/README.md",
             "windows/sdk/SDK.template.json", "windows/sdk/.gitignore",
             "windows/runtime/initialize-runtime.bat", "windows/runtime/run-sample.bat",
             "windows/runtime/test-numbered-examples.bat")
    return [root / name for name in names]


def input_files(root):
    """The retained source/test snapshot deliberately excludes generated products."""
    root = Path(root)
    paths = []
    for directory in ("src", "stdlib", "tools", "examples", "licenses"):
        paths += [path for path in (root / directory).rglob("*")
                  if path.is_file() and path.suffix not in {".exz", ".pyc"}
                  and "__pycache__" not in path.parts]
    paths += [path for path in (root / "tests").glob("*")
              if path.is_file() and path.suffix in {".py", ".c"}]
    paths += [path for path in (root / "tests/fixtures").rglob("*")
              if path.is_file() and path.suffix not in {".pyc", ".pyo"}
              and "__pycache__" not in path.relative_to(root / "tests/fixtures").parts[:-1]]
    paths += [path for path in (root / "vendor").glob("*")
              if path.is_file() and path.suffix in {".zip", ".patch", ".json"}]
    paths += [root / name for name in ("Makefile", "CMakeLists.txt", "CMakePresets.json", "LICENSE")]
    # Locked upstream sources, recipes and license notices are inputs. Build
    # logs/provenance contain old absolute paths and are separate evidence;
    # generated SDK binaries receive their own measured identity below.
    paths += _network_build_module().source_inputs(root)
    paths += phase2_product_inputs(root) + phase2_test_inputs(root) + windows_layout_inputs(root)
    return sorted(set(path for path in paths if path.is_file()))


def declared_curl_modification_inputs(root, base, licenses, library):
    """Inspect declared local patch inputs as data; never execute bundle recipes."""
    pin = library.get("source_modifications")
    filename_pattern = r"[A-Za-z0-9][A-Za-z0-9_.+-]*"
    def leaf(value):
        return isinstance(value, str) and re.fullmatch(filename_pattern, value) is not None
    if (not isinstance(pin, dict) or not leaf(pin.get("manifest")) or
            not valid_digest(pin.get("sha256")) or not leaf(pin.get("id"))):
        raise ValueError("Invalid local curl modification pin")
    manifest_path = safe_path(root, (base / pin["manifest"]).as_posix())
    if manifest_path.stat().st_size > 65536 or sha(manifest_path) != pin["sha256"]:
        raise ValueError("Local curl modification manifest hash/size mismatch")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("format") != 1 or
            manifest.get("provider") != "curl" or manifest.get("version") != library["version"] or
            manifest.get("modification_id") != pin["id"]):
        raise ValueError("Local curl modification identity mismatch")
    original = manifest.get("upstream_archive")
    if (not isinstance(original, dict) or original.get("filename") != library["filename"] or
            original.get("sha256") != library["sha256"] or not leaf(original.get("root"))):
        raise ValueError("Modified provider changed the original archive pin")
    patches = manifest.get("patches")
    if not isinstance(patches, list) or len(patches) != 1 or not isinstance(patches[0], dict):
        raise ValueError("Expected one full local curl patch")
    patch = patches[0]; targets = patch.get("targets")
    if (not leaf(patch.get("file")) or not valid_digest(patch.get("sha256")) or
            patch.get("strip") != 1 or not isinstance(targets, list) or len(targets) != 1 or
            not isinstance(targets[0], dict) or targets[0].get("path") != "lib/imap.c"):
        raise ValueError("Invalid local curl patch scope")
    target = targets[0]
    for stage in ("preimage", "postimage"):
        size = target.get(stage + "_bytes")
        if not valid_digest(target.get(stage + "_sha256")) or type(size) is not int or not 0 < size <= 2097152:
            raise ValueError("Invalid curl source-target identity")
    patch_path = safe_path(root, (base / patch["file"]).as_posix())
    if patch_path.stat().st_size > 2097152 or sha(patch_path) != patch["sha256"]:
        raise ValueError("Local curl patch digest/size mismatch")
    headers = [line for line in patch_path.read_text(encoding="utf-8").splitlines()
               if line.startswith(("--- ", "+++ "))]
    if headers != ["--- a/lib/imap.c", "+++ b/lib/imap.c"]:
        raise ValueError("Local curl patch names an unexpected target")
    notice = manifest.get("license_notice")
    if not isinstance(notice, str) or not notice.startswith("licenses/") or not leaf(notice[len("licenses/"):]):
        raise ValueError("Invalid local curl modification notice path")
    notice_path = safe_path(root, (licenses / notice[len("licenses/"):]).as_posix())
    if not notice_path.stat().st_size:
        raise ValueError("Empty local curl modification notice")
    # The Python helper is retained/hashed as source data, never imported here.
    safe_path(root, (base / "curl_patch.py").as_posix())
    return ["curl_patch.py", pin["manifest"], patch["file"]]


def dependency_sources(root):
    """Validate retained locked archives/notices for Make or CMake layouts."""
    root = Path(root).resolve()
    if (root / "3rd_party/lock.json").is_file():
        base, licenses = Path("3rd_party"), Path("3rd_party/licenses")
    elif (root / "share/cmotive/3rd_party/lock.json").is_file():
        base = Path("share/cmotive/3rd_party")
        licenses = Path("share/cmotive/licenses/third_party")
    else:
        raise ValueError("Private dependency source lock is missing")
    lock_path = safe_path(root, (base / "lock.json").as_posix())
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if lock.get("schema_version") != 1 or not isinstance(lock.get("libraries"), list) or not lock["libraries"]:
        raise ValueError("Invalid private dependency source lock")
    archives, notices, names, versions = {}, {}, set(), {}
    for category in ("libraries", "build_tools", "build_tool_sources"):
        rows = lock.get(category, [])
        if not isinstance(rows, list) or len(rows) > 128:
            raise ValueError("Invalid locked dependency inventory")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Invalid locked dependency entry")
            filename, expected = row.get("filename"), row.get("sha256")
            if (not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", filename)
                    or not valid_digest(expected)):
                raise ValueError("Invalid locked dependency filename or digest")
            relative = (base / "downloads" / filename).as_posix()
            if relative in archives:
                raise ValueError("Duplicate locked source archive")
            path = safe_path(root, relative)
            if sha(path) != expected:
                raise ValueError("Locked dependency source hash mismatch: " + filename)
            archives[relative] = expected
            if category == "libraries":
                name = row.get("name")
                if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name) or name in names:
                    raise ValueError("Invalid or duplicate locked library name")
                names.add(name)
                if (row.get("source_build_required") is not True or row.get("linkage") != "shared"
                        or not isinstance(row.get("version"), str) or not row["version"] or len(row["version"]) > 128):
                    raise ValueError("Private library must retain its source-built shared profile")
                versions[name] = row["version"]
                notice = (licenses / (name + "-LICENSE.txt")).as_posix()
                notice_path = safe_path(root, notice)
                if not notice_path.stat().st_size:
                    raise ValueError("Empty dependency license notice: " + name)
                notices[notice] = sha(notice_path)
    # Preserve every auxiliary copyright/exception notice in addition to the
    # mandatory top-level notice for each locked library.
    for path in (root / licenses).rglob("*"):
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            notices[relative] = sha(safe_path(root, relative))
    recipes = {}
    filenames = ["build.py", "build_native.py", "relocate.py", "runtime-feature-probe.c", "README.md"]
    if "sqlite" in names:
        filenames.append("sqlite-feature-test.c")
    curl_rows = [row for row in lock["libraries"] if row.get("name") == "curl"]
    if curl_rows and curl_rows[0].get("source_modifications") is not None:
        filenames += declared_curl_modification_inputs(root, base, licenses, curl_rows[0])
    backend_names = {"libxml2", "pcre2", "icu"}
    if names & backend_names:
        if not backend_names <= names:
            raise ValueError("The backend provider source inventory is partial")
        profile_path = safe_path(root, (base / "backend-profiles.json").as_posix())
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        providers = profile.get("providers", [])
        targets = ["linux-x86_64", "linux-aarch64"]
        if ("native_targets" in lock or "native_targets" in profile) and (
                lock.get("target") != "linux-x86_64" or
                lock.get("native_targets") != targets or profile.get("native_targets") != targets):
            raise ValueError("The backend native target contract differs from the source lock")
        if (profile.get("format") != 1 or profile.get("target") != "linux-x86_64" or
                not isinstance(providers, list) or
                [p.get("name") for p in providers if isinstance(p, dict)] != ["libxml2", "pcre2", "icu"] or len(providers) != 3):
            raise ValueError("The backend provider profile is incomplete or malformed")
        for provider in providers:
            locked = [row for row in lock["libraries"] if row.get("name") == provider["name"]][0]
            if (provider.get("version") != locked["version"] or provider.get("archive") !=
                    {key: locked[key] for key in ("filename", "sha256")}):
                raise ValueError("A backend provider profile differs from the retained source lock")
            required_notices = provider.get("notice_files")
            if not isinstance(required_notices, list) or not required_notices:
                raise ValueError("Backend per-file notice inventory is absent")
            for notice in required_notices:
                relative = PurePosixPath(notice) if isinstance(notice, str) else PurePosixPath()
                if relative.parts[:1] != ("licenses",):
                    raise ValueError("Unsafe backend notice inventory")
                path = safe_path(root, (base / relative).as_posix())
                if not path.stat().st_size:
                    raise ValueError("An additional backend notice is empty")
                # Verify that the conventional install copy retains the same
                # bytes; no helper from a subject source bundle is imported.
                conventional = safe_path(root, (licenses / Path(*relative.parts[1:])).as_posix())
                if sha(path) != sha(conventional):
                    raise ValueError("Backend recipe/install notice copies differ")
        filenames += ["backend_providers.py", "backend-profiles.json", "backend-feature-probe.c"]
        verification = root / base / "source-verification"
        retained = [p for p in verification.rglob("*") if p.is_file()]
        if not retained or len(retained) > 1024:
            raise ValueError("Backend acquisition evidence is absent or unbounded")
        for path in retained:
            relative = path.relative_to(root).as_posix()
            recipes[relative] = sha(safe_path(root, relative))
    for filename in filenames:
        relative = (base / filename).as_posix()
        recipes[relative] = sha(safe_path(root, relative))
    return {"format": 1, "source_root": base.as_posix(), "notice_root": licenses.as_posix(),
            "lock": lock_path.relative_to(root).as_posix(), "lock_sha256": sha(lock_path),
            "libraries": sorted(names), "versions": versions, "archives": archives, "notices": notices, "recipes": recipes}


def dependency_identity(sources):
    """Compare source bundles across Make and CMake installation layouts."""
    result = {name: sources[name] for name in ("lock_sha256", "libraries", "versions")}
    for name in ("archives", "notices", "recipes"):
        base = PurePosixPath(sources["notice_root" if name == "notices" else "source_root"])
        result[name] = {str(PurePosixPath(path).relative_to(base)): value
                        for path, value in sources[name].items()}
    return result


def private_runtime_inventory(root, sources):
    """Require a retained SONAME-bearing DSO for every locked Linux library."""
    root = Path(root).resolve()
    objects = [path for directory in (root / "lib", root / "3rd_party/install/lib")
               for path in runtime_libraries(directory)]
    sonames = {path: elf_dynamic(path)["soname"] for path in objects}
    result = {}
    for name in sources["libraries"]:
        if name not in PRIVATE_LIBRARY_STEMS:
            raise ValueError("No runtime inventory rule for locked private library: " + name)
        for stem in PRIVATE_LIBRARY_STEMS[name]:
            candidates = [path for path, soname in sonames.items()
                          if soname and (soname == stem or soname.startswith(stem + "."))]
            if not candidates:
                raise ValueError("Locked private library has no retained runtime DSO: " + stem)
            for path in candidates:
                result[path.relative_to(root).as_posix()] = sha(path)
    return result


def private_runtime_probe(libraries):
    """Local interpreted exercise of the enabled SDK, without network traffic."""
    database = ""
    if "sqlite" in libraries:
        database = '''  If (cmotive_sys_db_available() != 1) { Return 4; }
  database : Void* = cmotive_sys_db_connection_new();
  If (database == Null || cmotive_sys_db_connection_open(database,":memory:",1) != 1) { Return 5; }
  If (cmotive_sys_db_connection_exec(database,"CREATE TABLE staging(value INTEGER)") != 1 ||
      cmotive_sys_db_connection_exec(database,"INSERT INTO staging VALUES(42)") != 1 ||
      cmotive_sys_db_connection_changes(database) != 1 || cmotive_sys_db_connection_close(database) != 1) { Return 6; }
  Println(cmotive_sys_db_version());
'''
    backend = ""
    if "libxml2" in libraries:
        backend += '''  If (cmotive_sys_xml_available() != 1) { Return 7; }
  document : Void* = cmotive_sys_xml_document_new();
  If (document == Null || cmotive_sys_xml_document_parse(document,"<r><a/></r>",11) != 1 ||
      cmotive_sys_xml_document_element_count(document) != 2 || cmotive_sys_xml_document_close(document) != 1) { Return 8; }
  Println(cmotive_sys_xml_version());
'''
    if "pcre2" in libraries:
        backend += '''  If (cmotive_sys_regex_available() != 1) { Return 9; }
  code : Int = 0; offset : Int = -1;
  pattern : Void* = cmotive_sys_regex_compile("(a)?(b)",7,0,0,&code,&offset);
  If (pattern == Null || code != 0) { Return 10; }
  capture : Void* = cmotive_sys_regex_match(pattern,"b",1,0,0,&code);
  If (capture == Null || code != 0 || cmotive_sys_regex_match_matched(capture) != 1 ||
      cmotive_sys_regex_match_group_matched(capture,1) != 0 || cmotive_sys_regex_match_group_matched(capture,2) != 1 ||
      cmotive_sys_regex_match_start(capture,2) != 0 || cmotive_sys_regex_match_end(capture,2) != 1 ||
      cmotive_sys_regex_match_close(capture) != 1 || cmotive_sys_regex_pattern_close(pattern) != 1) { Return 11; }
  Println(cmotive_sys_regex_version()); Println(cmotive_sys_regex_unicode_version());
'''
    if "icu" in libraries:
        backend += '''  If (cmotive_sys_unicode_available() != 1) { Return 12; }
  combining : Uchar[3]; normalized : Uchar[8];
  combining[0] = 101; combining[1] = 204; combining[2] = 129;
  If (cmotive_sys_unicode_validate(combining,3) != 0 ||
      cmotive_sys_unicode_normalize(combining,3,0,normalized,8) != 2 || normalized[0] != 195 || normalized[1] != 169 ||
      cmotive_sys_unicode_lower("I",1,"tr",normalized,8) != 2 || normalized[0] != 196 || normalized[1] != 177) { Return 13; }
  Println(cmotive_sys_unicode_version()); Println(cmotive_sys_unicode_unicode_version()); Println(cmotive_sys_unicode_data_version());
'''
    return '''#####CMotive
Int32 main () {
  If (cmotive_sys_ssh_available() != 1 || cmotive_sys_snmp_available() != 1 || cmotive_sys_backend_available() != 1) { Return 1; }
  compressed : Char[64]; plain : Char[8];
  count : Int = cmotive_sys_backend_zlib_compress("abc",3,compressed,6);
  If (count <= 0 || cmotive_sys_backend_zlib_decompress(compressed,count,plain,8) != 3 ||
      plain[0] != 'a' || plain[1] != 'b' || plain[2] != 'c') { Return 2; }
  Println(cmotive_sys_backend_crypto_sha256("abc",3));
  Println(cmotive_sys_ssh_version());
  Println(cmotive_sys_snmp_version());
  Println(cmotive_sys_backend_crypto_version());
  Println(cmotive_sys_backend_compression_version());
  Println(cmotive_sys_transfer_capabilities());
''' + database + backend + '''  Return 0;
}
#####CMotive-End
'''


def verify_private_runtime_output(stdout, sources):
    rows = stdout.splitlines()
    versions = sources["versions"]
    libraries = sources["libraries"]
    expected_rows = 6 + int("sqlite" in libraries) + int("libxml2" in libraries) + 2 * int("pcre2" in libraries) + 3 * int("icu" in libraries)
    if len(rows) != expected_rows:
        raise ValueError("Interpreted private-runtime probe produced incomplete output")
    expected = hashlib.sha256(b"abc").hexdigest()
    if (rows[0] != expected or rows[1].split("/", 1)[0] != versions["libssh"] or
            rows[2] != versions["net-snmp"] or not rows[3].startswith("OpenSSL " + versions["openssl"] + " ") or
            rows[4] != versions["zlib"]):
        raise ValueError("Interpreted private-runtime versions or cryptographic result differ from the lock")
    for name, prefix in (("curl", "libcurl/"), ("openssl", "OpenSSL/"), ("libssh", "libssh/"),
                         ("nghttp2", "nghttp2/"), ("nghttp3", "nghttp3/"), ("ngtcp2", "ngtcp2/")):
        if re.search(re.escape(prefix + versions[name]) + r"(?=$|[ /])", rows[5]) is None:
            raise ValueError("Relocated curl did not use the locked private dependency: " + name)
    if "sqlite" in sources["libraries"] and rows[6] != versions["sqlite"]:
        raise ValueError("Interpreted SQLite differs from the locked private library")
    cursor = 6 + int("sqlite" in libraries)
    if "libxml2" in libraries:
        if rows[cursor] != versions["libxml2"]:
            raise ValueError("Interpreted XML differs from the locked private library")
        cursor += 1
    if "pcre2" in libraries:
        if rows[cursor:cursor+2] != [versions["pcre2"], "17.0.0"]:
            raise ValueError("Interpreted PCRE2 code/Unicode versions differ from the pinned profile")
        cursor += 2
    if "icu" in libraries:
        if rows[cursor:cursor+2] != [versions["icu"], "18.0"] or re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,3}", rows[cursor+2]) is None:
            raise ValueError("Interpreted ICU code/Unicode versions or observed DataVersion are invalid")
        # DataVersion is an observed value from the loaded data resource. It is
        # not inferred from the library release or treated as a guessed pin.
    return True


def tree_manifest(root):
    root = Path(root)
    return {path.relative_to(root).as_posix(): sha(path)
            for path in sorted(root.rglob("*")) if path.is_file()}


def test_peer_manifest(root):
    """Measure retained loopback peers without Python's generated caches."""
    base = Path(root) / "3rd_party/test-tools"
    return {path.relative_to(base).as_posix(): sha(path) for path in sorted(base.rglob("*"))
            if path.is_file() and path.suffix != ".pyc" and "__pycache__" not in path.parts}


def manifest_errors(root, manifest, label, *, exact=False, required=()):
    errors = []
    if not isinstance(manifest, dict) or not manifest or not set(required).issubset(manifest):
        return [label + ": required retained files are absent"]
    for name, value in manifest.items():
        try:
            path = safe_path(root, name)
            if not valid_digest(value) or sha(path) != value:
                errors.append(label + ": file changed: " + str(name))
        except (OSError, ValueError) as error:
            errors.append(label + ": " + str(error))
    if exact and set(tree_manifest(root)) != set(manifest):
        errors.append(label + ": retained file inventory changed")
    return errors


def ctest_errors(path):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as error:
        return ["CTest result XML is invalid: " + str(error)]
    cases = root.findall(".//testcase")
    names = [row.get("name") for row in cases]
    errors = []
    if not cases or len(names) != len(set(names)) or not REQUIRED_CTEST.issubset(names):
        errors.append("CTest result lacks distinct required native components")
    for row in cases:
        if (row.find("skipped") is not None or row.find("failure") is not None or
                row.find("error") is not None or row.get("status") in {"notrun", "disabled"}):
            errors.append("CTest component did not execute successfully: " + str(row.get("name")))
    return errors


def unittest_count(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return sum(1 for item in tree.body if isinstance(item, ast.ClassDef)
               for node in item.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
               and node.name.startswith("test_"))


def suite_test_count(name, path):
    selectors = SUITE_SELECTORS.get(name)
    if not selectors:
        return unittest_count(path)
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    methods = {item.name + "." + node.name for item in tree.body if isinstance(item, ast.ClassDef)
               for node in item.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if len(selectors) != len(set(selectors)) or not set(selectors).issubset(methods):
        raise ValueError("Explicit native suite selectors do not exist in the retained test source: " + name)
    return len(selectors)


def unittest_result(text):
    matches = re.findall(r"(?m)^Ran ([0-9]+) tests? in [0-9.]+s\s*$", text)
    if not matches or int(matches[-1]) < 1 or not re.search(r"(?m)^OK\s*$", text):
        raise ValueError("The suite lacks a completed unittest success result")
    if re.search(r"(?m)^(?:FAILED\b|OK\s+\()", text) or re.search(r"\.\.\. skipped\b", text):
        raise ValueError("Skipped/expected-failure tests cannot qualify a native target")
    return {"status": "PASS", "tests": int(matches[-1]), "failures": 0, "errors": 0, "skipped": 0}


def _host_relative(report, value, cwd="."):
    if not isinstance(value, str) or not value:
        raise ValueError("Executed command path is absent")
    base = report.get("workspace_at_execution")
    if not isinstance(base, str) or not base:
        raise ValueError("Executed native workspace identity is absent")
    windows = report.get("host", {}).get("system") == "Windows"
    if windows:
        value, base = value.replace("\\", "/"), base.replace("\\", "/")
    absolute = value.startswith("/") or windows and re.match(r"^[A-Za-z]:/", value)
    resolved = posixpath.normpath(value if absolute else posixpath.join(base, cwd, value))
    prefix = posixpath.normpath(base).rstrip("/") + "/"
    comparison, check_prefix = (resolved.casefold(), prefix.casefold()) if windows else (resolved, prefix)
    if comparison == check_prefix.rstrip("/"):
        return "."
    if not comparison.startswith(check_prefix):
        raise ValueError("Executed file path is outside the native workspace")
    return resolved[len(prefix):]


def _report_json_errors(name, result, artifacts):
    errors = []
    if not isinstance(result, dict):
        return [name + ": suite result is not an object"]
    expected_status = "COMPLETE" if name == "original-examples-inventory" else "PASS"
    if result.get("status") != expected_status:
        errors.append(name + ": required suite result is incomplete")
    for key in ("skipped", "errors", "failed", "failures", "failing_programs"):
        if result.get(key):
            errors.append(name + ": suite contains failures or skipped cases")
    if result.get("evidence_errors"):
        errors.append(name + ": suite identity verification failed")
    for key, role in (("compiler_sha256", "compiler"), ("vm_sha256", "vm"), ("runtime_sha256", "vm")):
        if key in result and result[key] != artifacts[role]["sha256"]:
            errors.append(name + ": suite executed a different " + role)
    if "binary_sha256" in result and result["binary_sha256"] != {
            row["path"]: row["sha256"] for row in artifacts.values()}:
        errors.append(name + ": suite used a different native artifact manifest")
    if "evidence_schema" in result:
        if result.get("build_identity_unchanged") is not True or result.get("input_identity_unchanged") is not True:
            errors.append(name + ": suite did not establish stable inputs")
    if name == "numeric-edges":
        if not isinstance(result.get("cases"), int) or result["cases"] < 1 or result.get("passed") != result["cases"] or result.get("binary_snapshot_stable") is not True:
            errors.append(name + ": numeric cases were not completely executed")
    elif name == "original-preprocessor-replay":
        if result.get("passing_programs") != 24 or result.get("passing_original_assertion_markers") != 192:
            errors.append(name + ": original preprocessor inventory is incomplete")
    elif name == "original-semantic-probes":
        summary = result.get("summary", {})
        if summary.get("semantic_probes") != 15 or summary.get("semantic_pass") != 15 or summary.get("semantic_gaps") or summary.get("unsupported_probes"):
            errors.append(name + ": original semantic probes are incomplete")
    elif name == "original-language-replay":
        summary = result.get("summary", {})
        for total, passed, count in (("positive_groups", "positive_groups_passed", 44),
                                     ("original_assertions", "original_assertions_in_passed_groups", 736),
                                     ("negative_cases", "negative_cases_passed", 48)):
            if summary.get(total) != count or summary.get(passed) != count:
                errors.append(name + ": original language inventory is incomplete")
        if summary.get("gaps"):
            errors.append(name + ": original language execution has gaps")
    elif name == "original-examples-inventory":
        if result.get("executed_examples") != 0 or result.get("claims_runtime_parity") is not False or result.get("identity_unchanged") is not True:
            errors.append(name + ": check-only inventory was mislabeled or changed")
        if result.get("summary", {}).get("total_sources") != 165:
            errors.append(name + ": original example inventory is incomplete")
    elif name == "stdlib-replay":
        if result.get("case_count") != 1776 or result.get("passed_batches") != 74 or not result.get("assertions"):
            errors.append(name + ": full standard-library vector replay is incomplete")
    elif name == "stdlib-models":
        if result.get("case_groups") != 13 or not result.get("assertions"):
            errors.append(name + ": stateful standard-library models are incomplete")
    return errors


def native_lzma_configuration_errors(config, cache):
    """A native production receipt requires affirmative non-diagnostic evidence.

    A successful executable test with the Linux ABI declaration shim does not
    qualify this native product. Require the generated *effective* CMake
    configuration and the user's cache option to agree that the shim is off.
    This does not itself establish pinned XZ source provenance.
    """
    errors = []
    false_values = {"OFF", "FALSE", "NO", "0"}
    if str(config.get("cmotive_lzma_abi_shim", "")).upper() not in false_values:
        errors.append("Native effective liblzma ABI shim state is enabled or missing; diagnostic builds cannot qualify")
    if str(cache.get("CMOTIVE_ALLOW_LZMA_ABI_SHIM", "")).upper() not in false_values:
        errors.append("Native CMake liblzma ABI shim option is enabled or missing; diagnostic builds cannot qualify")
    return errors


def experimental_binary80_configuration_errors(config, cache):
    """Neither an absent flag nor an opt-in experimental backend can qualify."""
    off = {"OFF", "FALSE", "NO", "0"}
    errors = []
    if str(config.get("cmotive_experimental_portable_ldouble", "")).upper() not in off:
        errors.append("Native effective experimental portable Ldouble state is enabled or missing")
    if str(cache.get("CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE", "")).upper() not in off:
        errors.append("Native CMake experimental portable Ldouble option is enabled or missing")
    return errors


def native_receipt_errors(report, root, source_id, test_id, expected_target=None, *, allow_synthetic=False):
    """Validate retained evidence; loader queries never invoke program entrypoints."""
    try:
        return _native_receipt_errors(report, Path(root).resolve(), source_id, test_id,
                                      expected_target, allow_synthetic)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, struct.error,
            lzma.LZMAError, subprocess.TimeoutExpired) as error:
        return ["Malformed/inaccessible native evidence: " + str(error)]


def _native_receipt_errors(report, root, source_id, test_id, expected_target, allow_synthetic):
    errors = []
    external_enabled = (Path(root) / "3rd_party/lock.json").is_file()
    external_sources = dependency_sources(root) if external_enabled else None
    if not isinstance(report, dict):
        return ["Native receipt is absent"]
    if report.get("format") != FORMAT or report.get("schema") != SCHEMA or report.get("status") != "PASS":
        errors.append("Native receipt schema is invalid or execution is not PASS")
    if report.get("synthetic_fixture") is True and not allow_synthetic:
        errors.append("Synthetic validator fixtures cannot qualify a native target")
    if report.get("source_fingerprint") != source_id or report.get("test_fingerprint") != test_id:
        errors.append("Native receipt source/test fingerprints are stale")
    host = report.get("host", {})
    errors += host_errors(host)
    if report.get("target") != target_id(host) or expected_target is not None and report.get("target") != expected_target:
        errors.append("Native receipt target differs from the required native host")
    for flag in ("source_identity_unchanged", "test_identity_unchanged",
                 "snapshot_identity_unchanged", "artifact_identity_unchanged",
                 "installed_identity_unchanged", "build_identity_unchanged"):
        if report.get(flag) is not True:
            errors.append("Native receipt did not establish " + flag)
    if report.get("qualification_exclusions") != QUALIFICATION_EXCLUSIONS:
        errors.append("Native qualification exclusions differ or silently omit required work")
    work_name = report.get("work_directory")
    work = safe_path(root, work_name, directory=True)
    if not str(work_name).startswith("build/"):
        errors.append("Native retained work is not in the project build directory")
    snapshot_row = report.get("snapshot", {})
    snapshot_name = snapshot_row.get("directory")
    snapshot = safe_path(root, snapshot_name, directory=True)
    if not snapshot.resolve().is_relative_to(work.resolve()) or snapshot_row.get("exclusions") != list(SNAPSHOT_EXCLUSIONS):
        errors.append("Native source snapshot location or exclusions differ")
    inputs = snapshot_row.get("input_sha256")
    canonical = {path.relative_to(root).as_posix(): sha(path) for path in input_files(root)}
    if inputs != canonical:
        errors.append("Native source/test snapshot does not contain the complete current inputs")
    errors += manifest_errors(snapshot, inputs, "Native source snapshot",
                              required=("CMakeLists.txt", "tools/qualify_native.py", "tools/native_evidence.py",
                                        "tests/evidence_helpers.py", "tests/native_tools.py", *[x[0] for x in SUITES.values()]))
    if external_enabled:
        network_build = _network_build_module()
        external = report.get("external_sdk", {})
        measured_sdk = network_build.sdk_manifest(root)
        if (external.get("directory") != snapshot_name or not measured_sdk or
                external.get("files_sha256") != measured_sdk or network_build.sdk_manifest(snapshot) != measured_sdk):
            errors.append("Native private SDK identity or retained snapshot is incomplete or changed")
        if (external.get("sources") != external_sources or dependency_sources(snapshot) != external_sources or
                report.get("external_sdk_identity_unchanged") is not True):
            errors.append("Native private SDK sources/lock or stable identity are not established")
        peer_name = snapshot_name + "/3rd_party/test-tools"
        peer_manifest = test_peer_manifest(root)
        if (external.get("test_peer_directory") != peer_name or not peer_manifest or
                external.get("test_peer_sha256") != peer_manifest or test_peer_manifest(snapshot) != peer_manifest):
            errors.append("Native private loopback peer identity is incomplete or changed")
    binding = report.get("native_artifacts", {})
    binding_path = safe_path(root, binding.get("path"))
    if not binding_path.resolve().is_relative_to(snapshot.resolve()) or sha(binding_path) != binding.get("sha256"):
        errors.append("Native artifact manifest is outside its snapshot or changed")
    manifest = load_artifact_manifest(snapshot, binding_path, require_host=False)
    if manifest["host"] != host:
        errors.append("Native artifact manifest belongs to another host")
    artifacts = manifest["artifacts"]
    origins = report.get("artifact_origins", {})
    if set(origins) != set(artifacts):
        errors.append("Native artifacts lack complete build/install origins")
    for role, origin in origins.items():
        if role not in artifacts:
            continue
        path = safe_path(root, origin.get("path"))
        if not path.resolve().is_relative_to(work.resolve()) or sha(path) != origin.get("sha256") or origin.get("sha256") != artifacts[role]["sha256"]:
            errors.append("Native artifact differs from its retained build/install origin: " + role)
    installations = report.get("installations")
    if not isinstance(installations, dict) or set(installations) != {"initial", "relocated"}:
        return errors + ["Both original and relocated installations must be retained"]
    install_paths = {}
    for name, row in installations.items():
        directory = safe_path(root, row.get("directory"), directory=True)
        install_paths[name] = row["directory"]
        if not directory.resolve().is_relative_to(work.resolve()):
            errors.append("Native installation is outside retained work")
        errors += manifest_errors(directory, row.get("files_sha256"), name + " installation", exact=True)
    if (install_paths["initial"] == install_paths["relocated"] or
            installations["initial"]["files_sha256"] != installations["relocated"]["files_sha256"]):
        errors.append("Relocated installation is not a separate byte-identical copy")
    if external_enabled:
        resolution = report.get("runtime_resolution", {})
        if not isinstance(resolution, dict) or set(resolution) != {"initial", "relocated"}:
            errors.append("Both private runtime loader audits must be retained")
            resolution = {}
        dependency_roles = {item["path"] for role, item in artifacts.items()
                            if role == "parrot_runtime" or role.startswith("runtime_dependency_")}
        expected_sdk = {"lib/" + path.relative_to(Path(root) / "3rd_party/install/lib").as_posix(): sha(path)
                        for path in runtime_libraries(Path(root) / "3rd_party/install/lib")}
        for name, directory_name in install_paths.items():
            directory = safe_path(root, directory_name, directory=True)
            retained_sources = dependency_sources(directory)
            if dependency_identity(retained_sources) != dependency_identity(external_sources):
                errors.append("Native installed dependency archives/notices differ from their source lock")
            private_runtime_inventory(directory, retained_sources)
            errors += manifest_errors(directory, expected_sdk, "Native installed private SDK libraries")
            retained_runtime = {path.relative_to(directory).as_posix() for path in runtime_libraries(directory)}
            if retained_runtime != dependency_roles:
                errors.append("Native installed runtime libraries are not fully bound to artifact roles")
            if host.get("system") != "Linux" or any(host.get(key) != host_identity()[key] for key in ("system", "architecture", "pointer_bytes")):
                errors.append("Private runtime loader audit requires the matching native Linux host")
                continue
            actual = audit_linux_runtime(directory, [directory / artifacts[role]["path"] for role in ("compiler", "vm")])
            if resolution.get(name) != actual:
                errors.append("Native private runtime loader resolution is incomplete, changed or uses a fallback")
        if resolution.get("initial") != resolution.get("relocated"):
            errors.append("Native private runtime resolution differs after relocation")
    build = report.get("build", {})
    proof = safe_path(root, build.get("directory"), directory=True)
    if not proof.resolve().is_relative_to(work.resolve()):
        errors.append("Native build proof is outside retained work")
    errors += manifest_errors(proof, build.get("files_sha256"), "Native build configuration", exact=True,
                              required=("cmotive-native-config.json", "CMakeCache.txt", "ctest-results.xml", "native-fixtures.json"))
    config = json.loads((proof / "cmotive-native-config.json").read_text(encoding="utf-8-sig"))
    if str(config.get("cross_compiling")).lower() not in {"false", "off", "0"}:
        errors.append("Cross-compiled configuration cannot qualify a native target")
    if config.get("system") != host.get("system") or architecture(config.get("generator_platform") or config.get("processor")) != host.get("architecture") or config.get("pointer_bytes") != host.get("pointer_bytes"):
        errors.append("CMake native configuration does not match the executing host")
    errors += ctest_errors(proof / "ctest-results.xml")
    cache = {}
    for line in (proof / "CMakeCache.txt").read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith(("//", "#")) and "=" in line and ":" in line.split("=", 1)[0]:
            key, value = line.split("=", 1)
            cache[key.split(":", 1)[0]] = value
    errors += native_lzma_configuration_errors(config, cache)
    errors += experimental_binary80_configuration_errors(config, cache)
    if (cache.get("CMAKE_HOME_DIRECTORY", "").replace("\\", "/").rstrip("/") !=
            str(report.get("workspace_at_execution", "")).replace("\\", "/").rstrip("/")):
        errors.append("CMake build used a different source checkout")
    if str(cache.get("CMOTIVE_ENABLE_TESTS", "")).upper() not in {"ON", "YES", "TRUE", "1"}:
        errors.append("CMake native tests were disabled")
    if external_enabled:
        if str(cache.get("CMOTIVE_ENABLE_NETWORK", "")).upper() not in {"ON", "YES", "TRUE", "1"}:
            errors.append("CMake private networking profile was disabled")
        if _host_relative(report, cache.get("CMOTIVE_NETWORK_PREFIX"), ".") != "3rd_party/install":
            errors.append("CMake did not use the measured private SDK")
    sdk = report.get("sdk", {})
    sdk_root = safe_path(root, sdk.get("directory"), directory=True)
    if not sdk_root.resolve().is_relative_to(work.resolve()):
        errors.append("Native SDK proof is outside retained work")
    errors += manifest_errors(sdk_root, sdk.get("files_sha256"), "Native SDK proof", exact=True,
                              required=("include/parrot/config.h",))
    patches = json.loads((snapshot / "vendor/parrot-runtime-patches.json").read_text())
    if sdk.get("patch_manifest_sha256") != sha(snapshot / "vendor/parrot-runtime-patches.json"):
        errors.append("Native SDK patch chain differs")
    final_targets = {item["path"]: item["patched_sha256"] for patch in patches["patches"] for item in patch["files"]}
    errors += manifest_errors(sdk_root, final_targets, "Native SDK final patch targets")
    probe = report.get("host_probe", {})
    probe_path = safe_path(root, probe.get("binary"))
    if not probe_path.resolve().is_relative_to(work.resolve()) or sha(probe_path) != probe.get("binary_sha256"):
        errors.append("Executed native host probe changed")
    identity = native_binary_identity(probe_path)
    if any(identity[key] != host.get(key) for key in ("system", "architecture", "pointer_bytes")):
        errors.append("Host probe object does not target the claimed native host")
    probe_source = safe_path(root, probe.get("source"))
    if (not probe_source.resolve().is_relative_to(work.resolve()) or
            sha(probe_source) != probe.get("source_sha256") or
            probe.get("source_sha256") != HOST_PROBE_SOURCE_SHA256):
        errors.append("Native host probe source changed")
    tools = report.get("tools", {})
    if set(tools) != {"cmake", "ctest", "python"}:
        errors.append("Native build/test tool identities are incomplete")
    for name, row in tools.items():
        path = safe_path(root, row.get("path"))
        if not path.resolve().is_relative_to(work.resolve()) or sha(path) != row.get("sha256"):
            errors.append("Retained native execution tool changed: " + name)
    scenario_row = report.get("scenarios", {})
    scenario_root = safe_path(root, scenario_row.get("directory"), directory=True)
    if not scenario_root.resolve().is_relative_to(work.resolve()):
        errors.append("Native installed-command scenarios are outside retained work")
    errors += manifest_errors(scenario_root, scenario_row.get("files_sha256"),
                              "Native installed-command scenario files", exact=True)
    if (scenario_root / "must-not-exist.exz").exists():
        errors.append("A missing or damaged native command image executed a request")
    if external_enabled:
        private_source = scenario_root / "private-runtime.CMOT"
        if private_source.read_text(encoding="utf-8") != private_runtime_probe(external_sources["libraries"]):
            errors.append("Native private-runtime functional probe source changed")
        if exz_identity(scenario_root / "private-runtime.exz")["kind"] != "executable":
            errors.append("Native private-runtime probe archive is not executable")
    rebuilds = report.get("image_rebuilds", [])
    if not isinstance(rebuilds, list) or len(rebuilds) != 2:
        errors.append("Both independent native command-image rebuilds must be retained")
        rebuilds = []
    rebuild_names = []
    for item in rebuilds:
        directory = safe_path(root, item.get("directory"), directory=True)
        rebuild_names.append(item["directory"])
        errors += manifest_errors(directory, item.get("files_sha256"), "Native command-image rebuild", exact=True,
                                  required=("CMotive.exz", "CMotiveBCC.exz"))
        if (not directory.resolve().is_relative_to(work.resolve()) or
                item["files_sha256"].get("CMotive.exz") != artifacts["vm_image"]["sha256"] or
                item["files_sha256"].get("CMotiveBCC.exz") != artifacts["compiler_image"]["sha256"]):
            errors.append("Native rebuilt command images differ from installed images")
    if rebuilds and len(set(rebuild_names)) != 2:
        errors.append("Native command-image rebuild directories are duplicated")
    command_rows = report.get("commands", [])
    commands = {row.get("name"): row for row in command_rows if isinstance(row, dict)}
    required = BASE_COMMANDS | {"suite-" + name for name in SUITES}
    if external_enabled:
        required |= {"private-runtime-compile", "private-runtime-run"}
    if len(commands) != len(command_rows) or set(commands) != required:
        errors.append("Required native commands are missing, duplicated or unexpected")
    log_paths = []
    for name, row in commands.items():
        if row.get("status") != "PASS" or type(row.get("exit")) is not int:
            errors.append("Native command is incomplete: " + str(name))
        code = row.get("exit")
        expected_seven = name == "linked-run" or name == "direct-image" or re.fullmatch(r"source-[0-7]-run", str(name))
        if name in NEGATIVE_COMMANDS:
            if type(code) is not int or not 0 < code < 124:
                errors.append("Expected native refusal did not occur: " + name)
        elif code != (7 if expected_seven else 0):
            errors.append("Native command exited unexpectedly: " + str(name))
        texts = {}
        for stream in ("stdout", "stderr"):
            log_name, expected = row.get(stream), row.get(stream + "_sha256")
            path = safe_path(root, log_name)
            if not str(log_name).startswith(str(work_name) + "/logs/") or sha(path) != expected:
                errors.append("Native command log changed or escaped retained logs: " + str(name))
            texts[stream] = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
            log_paths.append(log_name)
        argv = row.get("command")
        if not isinstance(argv, list) or not argv or any(not isinstance(value, str) for value in argv):
            errors.append("Native command argument vector is invalid")
            continue
        cwd = safe_path(root, row.get("cwd"), directory=True)
        tool = row.get("tool")
        program = row.get("program")
        if tool in tools and program is None:
            if argv[0] != tools[tool].get("invocation"):
                errors.append("Native command executed a different host tool: " + str(name))
        elif isinstance(program, dict) and tool is None:
            path = safe_path(root, program.get("path"))
            if sha(path) != program.get("sha256") or _host_relative(report, argv[0], row["cwd"]) != program["path"]:
                errors.append("Native command executed a different retained binary: " + str(name))
        else:
            errors.append("Native command executable identity is ambiguous: " + str(name))
        expected_tool, expected_program = None, None
        if name.startswith("suite-") or name == "python-version":
            expected_tool = "python"
        elif name in {"ctest-version", "native-ctest"}:
            expected_tool = "ctest"
        elif name in {"cmake-version", "native-configure", "native-build", "native-install",
                      "host-probe-configure", "host-probe-build"}:
            expected_tool = "cmake"
        elif name == "host-probe-run":
            expected_program = probe["binary"]
        elif name.startswith("image-rebuild-"):
            expected_program = snapshot_name + "/" + artifacts["image_builder"]["path"]
        elif name.startswith("stdlib-"):
            expected_program = snapshot_name + "/" + artifacts["compiler"]["path"]
        elif name.startswith("installed-"):
            role = "compiler" if "compiler" in name else "vm"
            expected_program = install_paths["initial"] + "/" + artifacts[role]["path"]
        else:
            is_compiler = (name.endswith(("-build", "-compile")) or
                           name.startswith(("boundary-", "missing-image", "damaged-image")) or
                           "compiler-version" in name)
            expected_program = install_paths["relocated"] + "/" + artifacts["compiler" if is_compiler else "vm"]["path"]
        if expected_tool is not None and tool != expected_tool:
            errors.append("Native command used the wrong execution tool: " + str(name))
        if expected_program is not None and (not isinstance(program, dict) or program.get("path") != expected_program):
            errors.append("Native command did not execute its exact installed/staged binary: " + str(name))
        for index, item in row.get("input_files", {}).items():
            path = safe_path(root, item.get("path"))
            if not str(index).isdigit() or int(index) >= len(argv) or sha(path) != item.get("sha256") or _host_relative(report, argv[int(index)], row["cwd"]) != item["path"]:
                errors.append("Native command input identity differs: " + str(name))
        if expected_seven and (texts["stdout"] != "42\n" or texts["stderr"]):
            errors.append("Native interpreted program did not produce its expected output/status: " + str(name))
        if name in {"boundary-start", "boundary-end"} and "boundary" not in texts["stderr"].lower():
            errors.append("Native source-boundary refusal lacks its diagnostic")
        if name == "library-refuse" and ("warning" not in texts["stderr"].lower() or texts["stdout"]):
            errors.append("Native library execution was not refused correctly")
        if name in {"missing-image-version", "missing-image-compile"} and (
                texts["stdout"] or "cannot open" not in texts["stderr"].lower()):
            errors.append("Missing native command image lacks its no-fallback diagnostic")
        if name == "damaged-image" and (texts["stdout"] or not texts["stderr"].strip()):
            errors.append("Damaged native command image was not rejected observably")
        if name == "inspect" and json.loads(texts["stdout"]).get("kind") != "executable":
            errors.append("Native inspect result identifies the wrong archive kind")
        if name.startswith(("installed-", "relocated-")) and name.endswith("-version") and ("CMotive" not in texts["stdout"] or "Parrot" not in texts["stdout"]):
            errors.append("Native installed command did not execute its version frontend")
        if name.startswith(("installed-", "relocated-")) and name.endswith("-version") and argv[1:] != ["--version"]:
            errors.append("Native version result is not correlated with a version command")
        if name == "host-probe-run":
            value = json.loads(texts["stdout"])
            if value != probe.get("identity") or texts["stderr"]:
                errors.append("Native host probe output differs from the claimed metadata")
            if any(value.get(key) != host.get(key) for key in ("system", "architecture", "pointer_bytes")):
                errors.append("Executed host probe identifies another native target")
            if not numeric_profile_supported(value):
                errors.append("Canonical Ldouble/Parrot numeric profile is unsupported on this native target")
        if external_enabled and name in {"private-runtime-compile", "private-runtime-run"}:
            expected_input = scenario_row["directory"] + ("/private-runtime.CMOT" if name.endswith("-compile") else "/private-runtime.exz")
            if len(argv) != (4 if name.endswith("-compile") else 2) or row.get("input_files", {}).get("1", {}).get("path") != expected_input:
                errors.append("Native private-runtime probe did not execute the exact required input")
            if name.endswith("-compile") and (argv[2] != "-o" or _host_relative(report, argv[3], row["cwd"]) != scenario_row["directory"] + "/private-runtime.exz"):
                errors.append("Native private-runtime probe compiler output differs")
            if texts["stderr"]:
                errors.append("Native private-runtime probe produced unexpected diagnostics")
            if name.endswith("-run"):
                verify_private_runtime_output(texts["stdout"], external_sources)
        if name.startswith("suite-"):
            manifest_argument = row.get("environment", {}).get("CMOTIVE_NATIVE_ARTIFACT_MANIFEST")
            if _host_relative(report, manifest_argument, row["cwd"]) != binding["path"]:
                errors.append("Native suite lacks the exact staged artifact binding")
            if row["cwd"] != snapshot_name:
                errors.append("Native suite ran outside the retained source snapshot")
            for variable, role in (("CMOTIVE_BCC", "compiler"), ("CMOTIVE_TEST_BCC", "compiler"),
                                   ("CMOTIVE_TEST_COMPILER", "compiler"), ("CMOTIVE_VM", "vm"),
                                   ("CMOTIVE_TEST_VM", "vm")):
                if _host_relative(report, row.get("environment", {}).get(variable), row["cwd"]) != snapshot_name + "/" + artifacts[role]["path"]:
                    errors.append("Native suite command override differs from its bound artifact: " + variable)
        if expected_program is not None and expected_program.startswith((
                install_paths["initial"] + "/", install_paths["relocated"] + "/")):
            if row.get("environment", {}).get("PATH") != "":
                errors.append("Installed native command was not tested with an empty search path")
        if name == "native-configure":
            if "-S" not in argv or "-B" not in argv or _host_relative(report, argv[argv.index("-S") + 1], row["cwd"]) != ".":
                errors.append("Native configure command did not use the bound source checkout")
            if "-DCMOTIVE_ENABLE_TESTS=ON" not in argv:
                errors.append("Native configure command did not enable required tests")
            if external_enabled:
                options = [value.split("=", 1)[1] for value in argv if value.startswith("-DCMOTIVE_NETWORK_PREFIX=")]
                if ("-DCMOTIVE_ENABLE_NETWORK=ON" not in argv or len(options) != 1 or
                        _host_relative(report, options[0], row["cwd"]) != "3rd_party/install"):
                    errors.append("Native configure did not select the measured enabled private SDK")
        if name in {"native-build", "native-install"}:
            operation = "--build" if name == "native-build" else "--install"
            if operation not in argv or argv[argv.index(operation) + 1] != build.get("input_build_directory"):
                errors.append("Native build/install command used a different configured build")
        if name == "native-install":
            if "--prefix" not in argv or _host_relative(report, argv[argv.index("--prefix") + 1], row["cwd"]) != install_paths["initial"]:
                errors.append("Native install command did not produce the retained installation")
        if name == "native-ctest":
            if ("--test-dir" not in argv or "--output-junit" not in argv or "--no-tests=error" not in argv or
                    argv[argv.index("--test-dir") + 1] != build.get("input_build_directory") or
                    _host_relative(report, argv[argv.index("--output-junit") + 1], row["cwd"]) != build["directory"] + "/ctest-results.xml"):
                errors.append("Native CTest command is not correlated with retained build/results")
    if len(log_paths) != len(set(log_paths)):
        errors.append("Native command raw logs were reused instead of retained distinctly")
    suite_rows = report.get("suites", [])
    suites = {row.get("name"): row for row in suite_rows if isinstance(row, dict)}
    if len(suites) != len(suite_rows) or set(suites) != set(SUITES):
        errors.append("Complete applicable native language/model/stdlib suite set is absent")
    for name, row in suites.items():
        if name not in SUITES:
            continue
        script, result_file = SUITES[name]
        command = commands.get("suite-" + name, {})
        if row.get("status") != "PASS" or row.get("command_name") != "suite-" + name or row.get("script") != script or row.get("script_sha256") != sha(snapshot / script):
            errors.append("Native suite result does not match the required source/command: " + name)
        if command.get("tool") != "python" or len(command.get("command", [])) < 2 or command["command"][1] != script:
            errors.append("Native suite command did not execute its required script: " + name)
        arguments = command.get("command", [])
        if name in SUITE_SELECTORS:
            if arguments[2:] != list(SUITE_SELECTORS[name]):
                errors.append("Native suite did not execute every required explicit selector: " + name)
        elif name in {"numeric-edges", "original-language-replay", "original-semantic-probes"}:
            if (len(arguments) != 6 or arguments[2] != "--compiler" or arguments[4] != "--vm" or
                    _host_relative(report, arguments[3], snapshot_name) != snapshot_name + "/" + artifacts["compiler"]["path"] or
                    _host_relative(report, arguments[5], snapshot_name) != snapshot_name + "/" + artifacts["vm"]["path"]):
                errors.append("Native suite did not execute its full default workload against the bound tools: " + name)
        elif name == "original-examples-inventory":
            if len(arguments) != 4 or arguments[2] != "--compiler" or _host_relative(report, arguments[3], snapshot_name) != snapshot_name + "/" + artifacts["compiler"]["path"]:
                errors.append("Native example inventory did not use its bound compiler")
        elif len(arguments) != 2:
            errors.append("Native suite arguments could select an incomplete workload: " + name)
        raw = "".join(safe_path(root, command.get(stream)).read_text(encoding="utf-8", errors="replace")
                      for stream in ("stdout", "stderr"))
        count = suite_test_count(name, snapshot / script)
        if count:
            observed = unittest_result(raw)
            if row.get("unittest") != observed or observed["tests"] != count:
                errors.append("Native suite did not execute every declared unittest case: " + name)
        elif result_file is None:
            errors.append("Native suite has no independently checked completion oracle: " + name)
        if result_file:
            result_row = row.get("result", {})
            path = safe_path(root, result_row.get("path"))
            expected_path = str(snapshot_name) + "/evidence/" + result_file
            if result_row.get("path") != expected_path or sha(path) != result_row.get("sha256"):
                errors.append("Native suite structured result changed: " + name)
            result = json.loads(path.read_text())
            errors += _report_json_errors(name, result, artifacts)
            if name in EVIDENCE_SUITES:
                if (result.get("evidence_schema") != 1 or result.get("source_fingerprint") != source_id or
                        result.get("binary_sha256") != {item["path"]: item["sha256"] for item in artifacts.values()}):
                    errors.append("Native structured suite lacks its full source/artifact binding: " + name)
                inner_inputs = result.get("input_sha256")
                errors += manifest_errors(snapshot, inner_inputs, name + " recorded inputs",
                                          required=(script, "tests/evidence_helpers.py", "native-artifacts.json"))
            elif name == "numeric-edges":
                if result.get("compiler_sha256") != artifacts["compiler"]["sha256"] or result.get("vm_sha256") != artifacts["vm"]["sha256"]:
                    errors.append("Native numeric suite lacks exact command identities")
            elif name == "original-examples-inventory":
                previous = result.get("identity_before", {})
                if previous.get("compiler_sha256") != artifacts["compiler"]["sha256"] or previous.get("source_fingerprint") != source_id:
                    errors.append("Native original-example inventory lacks source/compiler identity")
    return errors
