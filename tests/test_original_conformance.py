#!/usr/bin/env python3
"""Measure baseline acceptance and independent semantic gaps; never declare GA.

The original CMotive frontend source is read unchanged. Temporary copies gain
only mandatory interpreter boundary markers. Rejection of an unsupported
feature is recorded as a coverage gap, not converted into a passing test.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import zipfile

from evidence_helpers import EvidenceRun, run_command

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'vendor/cmotive-frontend-0.3.0-source.zip'


def call(args):
    p = run_command([str(a) for a in args], capture_output=True, text=True, timeout=120)
    return {"exit": p.returncode, "timeout": p.timed_out,
            "stdout": p.stdout[:5000], "stderr": p.stderr[:5000]}


def envelope(data):
    return b"#####CMotive\n" + data.rstrip(b"\r\n") + b"\n#####CMotive-End\n"


PROBES = [
    ("private_field_access", "reject", None, """
Class Secret { Private { value : I32 = 9; } Public { I32 Read () { Return value; } } };
I32 main () { s : Secret; Return s.value == 9 ? 0 : 1; }
"""),
    ("private_method_access", "reject", None, """
Class Secret { Private { I32 Hidden () { Return 9; } } };
I32 main () { s : Secret; Return s.Hidden() == 9 ? 0 : 1; }
"""),
    ("const_assignment", "reject", None, """
I32 main () { value : Const I32 = 3; value = 9; Return value; }
"""),
    ("double_arithmetic", "run", 0, """
I32 main () { a : Double = 0.25; b : Double = 0.5; Return a+b == 0.75 ? 0 : 1; }
"""),
    ("double_return", "run", 0, """
Double Twice x : Double () { Return x*2.0; }
I32 main () { Return Twice(1.25) == 2.5 ? 0 : 1; }
"""),
    ("constructor_destructor", "run", 0, """
Destroyed : I32 = 0;
Class Life { Public { value : I32 = 0; Block
 Life () { value = 42; }
 ~Life () { Destroyed = 7; }
 I32 Value () { Return value; }
} };
I32 main () { p : Life* = New Life(); n : I32 = p->Value(); Delete p;
 Return n == 42 && Destroyed == 7 ? 0 : 1; }
"""),
    ("automatic_destructor_scope_exit", "run", 0, """
Destroyed : I32 = 0;
Class Life { Public { ~Life () { Destroyed += 1; } } };
Void Make () { p : Life; }
I32 main () { Make(); Return Destroyed == 1 ? 0 : 1; }
"""),
    ("inherited_field", "run", 0, """
Class Base { Public { value : I32 = 42; Block I32 Read () { Return value; } } };
Class Child Inherits Base Public { Public { I32 Twice () { Return value*2; } } };
I32 main () { c : Child; Return c.Read() == 42 && c.Twice() == 84 ? 0 : 1; }
"""),
    ("overloaded_function", "run", 0, """
I32 Pick x : I32 () { Return 1; }
I32 Pick x : Double () { Return 2; }
I32 main () { Return Pick((I32)7) == 1 && Pick(7.0) == 2 ? 0 : 1; }
"""),
    ("u64_logical_shift", "run", 0, """
I32 main () { x : U64 = (U64)1 << 63; Return (x >> 63) == 1 ? 0 : 1; }
"""),
    ("int_alias_64bits", "run", 0, """
I32 main () { x : Int = 4294967296; Return x == 4294967296 ? 0 : 1; }
"""),
    ("uint_alias_64bits", "run", 0, """
I32 main () { x : Uint = (Uint)1 << 63; Return (x >> 63) == 1 ? 0 : 1; }
"""),
    ("float_rounding", "run", 0, """
I32 main () { x : Float = 16777217.0; Return x == 16777216.0 ? 0 : 1; }
"""),
    ("i32_signed_narrowing", "run", 0, """
I32 main () { x : I32 = (I32)4294967295; Return x == -1 ? 0 : 1; }
"""),
    ("array_argument_alias", "run", 0, """
Void Store p : I32* () { p[1] = 42; }
I32 main () { a : I32[3] = {0,0,0}; Store(a); Return a[1] == 42 ? 0 : 1; }
"""),
]


def measure(opt, report, evidence):
    with tempfile.TemporaryDirectory(prefix="cmotive-baseline-") as td:
        temp = Path(td)
        originals = {}
        if opt.baseline:
            for folder in ("tests/conformance", "lib"):
                for path in (opt.baseline / folder).rglob("*"):
                    if path.is_file() and path.suffix.upper() in {".CMOT", ".CMTV", ".HMOT", ".HMTV"}:
                        originals[path.relative_to(opt.baseline).as_posix()] = path.read_bytes()
        else:
            with zipfile.ZipFile(VENDOR) as archive:
                prefix = 'cmotive-0.3.0-selfhost/'
                for name in archive.namelist():
                    relative = name.removeprefix(prefix)
                    if name.startswith(prefix) and relative.startswith(('tests/conformance/', 'lib/')) \
                            and Path(relative).suffix.upper() in {".CMOT", ".CMTV", ".HMOT", ".HMTV"}:
                        if Path(relative).is_absolute() or '..' in Path(relative).parts or '\\' in relative:
                            raise ValueError('unsafe baseline archive path')
                        originals[relative] = archive.read(name)
        for relative, raw in originals.items():
            dest = temp / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(envelope(raw))
        for src in sorted((temp / "tests/conformance").iterdir()):
            if src.suffix.upper() not in {".CMOT", ".CMTV"}:
                continue
            outcome = call([opt.compiler, src, "--check", "-I", ROOT / "stdlib/include",
                            "-I", temp / "lib", "-I", src.parent])
            outcome["stderr"] = outcome["stderr"].replace(str(temp), "<temporary marked baseline>")
            report["cases"].append({"name": src.name,
                "baseline_sha256": hashlib.sha256(originals['tests/conformance/' + src.name]).hexdigest(),
                "status": "ACCEPTED_CHECK_ONLY" if outcome["exit"] == 0 else "REJECTED_OR_UNSUPPORTED",
                **outcome})
        for name, mode, expected, body in PROBES:
            src, out = temp / (name + ".CMOT"), temp / (name + ".exz")
            src.write_bytes(envelope(body.encode("utf-8")))
            sentinel = b'previous output must survive failed compilation'
            if mode == 'reject':
                out.write_bytes(sentinel)
            compile_result = call([opt.compiler, src, "-o", out])
            compile_result["stderr"] = compile_result["stderr"].replace(str(temp), "<semantic probe>")
            item = {"name": name, "expected": mode if mode == "reject" else expected,
                    "compile": compile_result}
            if mode == "reject":
                item['output_preserved'] = out.read_bytes() == sentinel
                item["status"] = "PASS" if (0 < compile_result["exit"] < 124 and
                    compile_result['stderr'] and not compile_result['timeout'] and item['output_preserved']) else "SEMANTIC_GAP"
            elif compile_result["exit"] != 0:
                item["status"] = "UNSUPPORTED"
            elif not out.is_file() or not out.stat().st_size:
                item["status"] = "SEMANTIC_GAP"
            else:
                item["run"] = call([opt.vm, out])
                item["status"] = "PASS" if item["run"]["exit"] == expected else "SEMANTIC_GAP"
            report["semantic_probes"].append(item)
            evidence.checkpoint()
    report["summary"] = {"original_source_cases": len(report["cases"]),
        "accepted_checks": sum(x["status"] == "ACCEPTED_CHECK_ONLY" for x in report["cases"]),
        "rejected_or_unsupported": sum(x["status"] != "ACCEPTED_CHECK_ONLY" for x in report["cases"]),
        "semantic_probes": len(report["semantic_probes"]),
        "semantic_pass": sum(x["status"] == "PASS" for x in report["semantic_probes"]),
        "semantic_gaps": [x["name"] for x in report["semantic_probes"] if x["status"] == "SEMANTIC_GAP"],
        "unsupported_probes": [x["name"] for x in report["semantic_probes"] if x["status"] == "UNSUPPORTED"]}
    report["production_ready"] = False
    report["status"] = 'PASS' if report['summary']['semantic_pass'] == len(PROBES) else 'FAIL'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", type=Path, help='optional extracted frontend; default is the unchanged vendored ZIP')
    ap.add_argument("--compiler", type=Path, default=ROOT / "bin/CMotiveBCC")
    ap.add_argument("--vm", type=Path, default=ROOT / "bin/CMotive")
    ap.add_argument("--report", type=Path, default=ROOT / "evidence/original-conformance.json")
    opt = ap.parse_args()
    report = {"compiler_sha256": hashlib.sha256(opt.compiler.read_bytes()).hexdigest(),
              "vm_sha256": hashlib.sha256(opt.vm.read_bytes()).hexdigest(),
              "canonical_commands": opt.compiler.resolve() == (ROOT/'bin/CMotiveBCC').resolve() and opt.vm.resolve() == (ROOT/'bin/CMotive').resolve(),
              "baseline_source": str(opt.baseline.resolve()) if opt.baseline else str(VENDOR),
              "cases": [], "semantic_probes": [],
              "scope": "original acceptance inventory plus fifteen executable independent semantic probes; acceptance alone is not execution coverage"}
    with EvidenceRun(opt.report, report, script=__file__, fixtures=[] if opt.baseline else [VENDOR]) as evidence:
        measure(opt, report, evidence)
    print(json.dumps(report['summary'], indent=2))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == "__main__":
    raise SystemExit(main())
