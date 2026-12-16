#!/usr/bin/env python3
"""CLI numeric oracles using Python big integers and binary64.

Finite Double results require exact VM equality to a round-trip decimal
oracle, as well as tolerant comparison of the VM's printed representation.
These host semantics do not prove upstream Parrot C undefined-behavior free.
"""
from __future__ import annotations
import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SEED = 0x434D4F544E554D


@dataclass(frozen=True)
class Probe:
    name: str
    category: str
    setup: str
    expression: str
    expected: int | float
    kind: str = "integer"


@dataclass(frozen=True)
class Trap:
    name: str
    setup: str
    expression: str
    diagnostic: str


def ilit(n):
    return "(-9223372036854775807 - 1)" if n == -(1 << 63) else str(n)


def flit(n):
    assert math.isfinite(n)
    text = repr(n)
    return text if "." in text or "e" in text.lower() else text + ".0"


def info(t):
    return int(t[1:]), t.startswith("U")


def narrow(n, t):
    w, u = info(t)
    n %= 1 << w
    return n - (1 << w) if not u and n >= 1 << (w-1) else n


def promoted(t):
    return "I32" if info(t)[0] < 32 else t


def common(a, b):
    a, b = promoted(a), promoted(b)
    aw, au = info(a)
    bw, bu = info(b)
    if aw == bw:
        return ("U" if au or bu else "I") + str(aw)
    return a if aw > bw else b


def cdiv(a, b):
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def build_probes():
    rng, probes, traps = random.Random(SEED), [], []
    types = [p+str(w) for w in (8, 16, 32, 64) for p in ("I", "U")]
    boundaries = [-(1 << 63), -(1 << 32)-1, -(1 << 31), -65537, -32769,
                  -129, -128, -1, 0, 1, 127, 128, 255, 256, 32767, 32768,
                  65535, 65536, (1 << 31)-1, 1 << 31, (1 << 32)-1,
                  1 << 32, (1 << 63)-1, 1 << 63, (1 << 64)-1]
    for target in types:
        values = boundaries + [rng.randrange(-(1 << 63), 1 << 64) for _ in range(6)]
        for i, n in enumerate(values):
            source = "I64" if n < 0 else "U64"
            probes.append(Probe(f"narrow_{target}_{i}", "integer_narrowing",
                f"a : {source} = {ilit(n)}; b : {target} = ({target})a;", "b", narrow(n, target)))
    for left in types:
        for right in types:
            lw, lu = info(left)
            rw, ru = info(right)
            av, bv = ((1 << lw)-1 if lu else -1), 1
            setup = f"a : {left} = {ilit(av)}; b : {right} = {ilit(bv)};"
            t = common(left, right)
            a, b = narrow(av, t), narrow(bv, t)
            probes.append(Probe(f"mixed_lt_{left}_{right}", "integer_promotions", setup, "a < b", int(a < b)))
            probes.append(Probe(f"mixed_sub_{left}_{right}", "integer_promotions", setup, "a - b", narrow(a-b, t)))
            av = rng.randrange(0, min(1 << (lw-1), 1000))
            bv = rng.randrange(0, min(1 << (rw-1), 1000))
            if not lu and rng.getrandbits(1): av = -av
            if not ru and rng.getrandbits(1): bv = -bv
            setup = f"a : {left} = {ilit(av)}; b : {right} = {ilit(bv)};"
            probes.append(Probe(f"mixed_add_{left}_{right}", "integer_promotions", setup,
                "a + b", narrow(narrow(av, t)+narrow(bv, t), t)))
    for t in types:
        w, u = info(t)
        pt = promoted(t)
        pw, pu = info(pt)
        values = [0, 1, (1 << w)-1] if u else [0, 1, -1, -(1 << (w-1))]
        for j, n in enumerate(values):
            a, setup = narrow(n, pt), f"a : {t} = {ilit(n)};"
            probes.append(Probe(f"complement_{t}_{j}", "integer_unary", setup, "~a", narrow(~a, pt)))
            if not (not pu and a == -(1 << (pw-1))):
                probes.append(Probe(f"negative_{t}_{j}", "integer_unary", setup, "-a", narrow(-a, pt)))
            for count in sorted({0, 1, pw-1}):
                probes.append(Probe(f"right_shift_{t}_{j}_{count}", "integer_shifts", setup, f"a >> {count}", a >> count))
        for count in sorted({0, 1, pw-1 if pu else pw-2}):
            probes.append(Probe(f"left_shift_{t}_{count}", "integer_shifts", f"a : {t} = 1;", f"a << {count}", narrow(1 << count, pt)))
    values = [-(1 << 63), -(1 << 63)+1, -(1 << 53)-1, -17, -1, 0, 1, 17, (1 << 53)+1, (1 << 63)-1]
    divisors = [-(1 << 63)+1, -17, -3, -1, 1, 3, 17, (1 << 63)-1]
    pairs = [(a,b) for a in values for b in divisors if (a,b) != (-(1 << 63),-1)]
    pairs += [(rng.randrange(-(1 << 63),1 << 63),rng.choice([-1,1])*rng.randrange(1,1 << 63)) for _ in range(30)]
    for i, (a,b) in enumerate(pairs):
        q, setup = cdiv(a,b), f"a : I64 = {ilit(a)}; b : I64 = {ilit(b)};"
        probes += [Probe(f"signed_div_{i}","signed_division",setup,"a / b",q),
                   Probe(f"signed_rem_{i}","signed_division",setup,"a % b",a-q*b)]
    values = [0,1,2,(1 << 32)-1,1 << 32,(1 << 63)-1,1 << 63,(1 << 63)+1,(1 << 64)-1]
    divisors = [1,2,3,(1 << 32)-1,1 << 32,(1 << 63)-1,1 << 63,(1 << 64)-1]
    pairs = [(a,b) for a in values for b in divisors]
    pairs += [(rng.randrange(1 << 64),rng.randrange(1,1 << 64)) for _ in range(35)]
    for i, (a,b) in enumerate(pairs):
        setup = f"a : U64 = {a}; b : U64 = {b};"
        probes += [Probe(f"unsigned_div_{i}","unsigned_division",setup,"a / b",a//b),
                   Probe(f"unsigned_rem_{i}","unsigned_division",setup,"a % b",a%b)]
    values = sorted({0,1,-1,-(1 << 63),-(1 << 63)+1024,*range((1 << 53)-3,(1 << 53)+5),
        *[(1 << 63)+d for d in (-2049,-1025,-1024,-1,0,1,1023,1024,1025,2047,2048,2049)],
        *[(1 << 64)+d for d in (-4097,-3073,-3072,-2049,-2048,-2047,-1025,-1024,-1023,-1)]})
    values += [rng.randrange(-(1 << 63),1 << 64) for _ in range(25)]
    for i,n in enumerate(values):
        source = "I64" if n < (1 << 63) else "U64"
        probes.append(Probe(f"integer_double_{i}","integer_to_double",f"a : {source} = {ilit(n)};","(Double)a",float(n),"double"))
    for i,n in enumerate([0,1,(1 << 53)-1,(1 << 53)+1,(1 << 63)-1]):
        probes.append(Probe(f"u64_low_double_{i}","integer_to_double",f"a : U64 = {n};","(Double)a",float(n),"double"))
    for t in types:
        w,u = info(t)
        low, high = (0 if u else -(1 << (w-1))), (1 << w if u else 1 << (w-1))
        values = [0.0,-0.0,-0.5,0.5,1.75,math.nextafter(float(high),-math.inf)]
        if not u: values += [-1.75,float(low),math.nextafter(float(low),math.inf)]
        if w < 64: values += [float(high)-0.25,float(low)-0.75]
        for j,n in enumerate(values):
            if low <= math.trunc(n) < high:
                probes.append(Probe(f"double_integer_{t}_{j}","double_to_integer",f"a : Double = {flit(n)}; b : {t} = ({t})a;","b",math.trunc(n)))
        for j,n in enumerate([float(high),math.nextafter(float(low)-1.0,-math.inf)]):
            traps.append(Trap(f"double_range_{t}_{j}",f"a : Double = {flit(n)};",f"({t})a","floating-point value cannot be represented by integer type"))
    for i,n in enumerate([float(1 << 63),math.nextafter(float(1 << 63),math.inf),float(3 << 62),math.nextafter(float(1 << 64),-math.inf)]):
        probes.append(Probe(f"double_u64_high_{i}","double_to_integer",f"a : Double = {flit(n)}; b : U64 = (U64)a;","b",int(n)))
    pairs = [(0.1,0.2),(0.25,0.5),(-1.5,2.75),(1e308,0.5),(1e-200,1e-100),(1e-200,1e-200),
             (float(1 << 53),1.0),(float(1 << 53),3.0),(math.nextafter(1.0,math.inf),1.0)]
    pairs += [(math.ldexp(rng.uniform(-1,1),rng.randrange(-200,201)),math.ldexp(rng.uniform(0.5,1),rng.randrange(-200,201))) for _ in range(20)]
    for i,(a,b) in enumerate(pairs):
        for op,label,expected in [("+","add",a+b),("-","sub",a-b),("*","mul",a*b),("/","div",a/b)]:
            if math.isfinite(expected):
                probes.append(Probe(f"double_{i}_{label}","double_arithmetic",f"a : Double = {flit(a)}; b : Double = {flit(b)};",f"a {op} b",expected,"double"))
    smallest,normal = math.ldexp(1.0,-1074),math.ldexp(1.0,-1022)
    for label,n in [("smallest_subnormal",smallest),("largest_subnormal",math.nextafter(normal,0.0)),("smallest_normal",normal)]:
        probes.append(Probe(label,"double_subnormal",f"a : Double = {flit(n)};","a",n,"double"))
    probes += [Probe("normal_into_subnormal","double_subnormal",f"a : Double = {flit(normal)};","a / 2.0",normal/2,"double"),
               Probe("subnormal_times_two","double_subnormal",f"a : Double = {flit(smallest)};","a * 2.0",smallest*2,"double")]
    for i,(t,n,literal) in enumerate([("Double",0,"0.0"),("Double",0,"-0.0"),("Double",1,"0.5"),
        ("Double",1,"-0.5"),("I64",1,"-2"),("U64",1,str(1 << 63)),("U64",0,"0")]):
        probes.append(Probe(f"boolean_{i}","boolean_conversion",f"a : {t} = {literal}; b : Bool = (Bool)a;","b",n))
    for t in ["I32","U32","I64","U64"]:
        w,u = info(t)
        for op,label in [("/","div"),("%","rem")]:
            traps.append(Trap(f"zero_{label}_{t}",f"a : {t} = 7; b : {t} = 0;","a "+op+" b","division by zero"))
        for count in [-1,w]:
            traps.append(Trap(f"invalid_shift_{t}_{count}",f"a : {t} = 1; b : I32 = {count};","a << b","shift count out of range"))
        if not u:
            for op,label in [("/","div"),("%","rem")]:
                traps.append(Trap(f"signed_min_overflow_{label}_{t}",f"a : {t} = {ilit(-(1 << (w-1)))}; b : {t} = -1;","a "+op+" b","integer division overflow"))
    for t in ["I64","U64"]:
        for label,setup in [("infinity","a : Double = 1e308; a *= 2.0;"),("nan","a : Double = 1e308; a *= 2.0; a = a-a;")]:
            traps.append(Trap(f"{label}_integer_{t}",setup,f"({t})a","floating-point value cannot be represented by integer type"))
    return probes,traps


def command(args):
    try:
        p = subprocess.run([str(a) for a in args],capture_output=True,text=True,timeout=30)
        return {"exit":p.returncode,"stdout":p.stdout,"stderr":p.stderr}
    except subprocess.TimeoutExpired:
        return {"exit":None,"stdout":"","stderr":"TIMEOUT after 30 seconds"}


def write_source(path,body):
    path.write_text("#####CMotive\nI32 main () {\n"+body+"\nReturn 0;\n}\n#####CMotive-End\n")


def run_suite(compiler,vm,folder):
    probes,traps = build_probes()
    results,failures = [],[]
    for offset in range(0,len(probes),32):
        batch,body = probes[offset:offset+32],[]
        for p in batch:
            body += ["{ "+p.setup, f'Println("CASE:{p.name}");']
            if p.kind == "double":
                body += ["numeric_result : Double = "+p.expression+";", "Println(numeric_result);",
                         "Println(numeric_result == "+flit(float(p.expected))+");"]
            else:
                body += ["Println("+p.expression+");"]
            body += ["}"]
        src = folder/f"numeric_{offset:04d}.CMOT"
        archive = src.with_suffix(".exz")
        write_source(src,"\n".join(body))
        compiled = command([compiler,src,"-o",archive])
        run = command([vm,archive]) if compiled["exit"] == 0 else None
        observed,current = {},None
        for line in (run["stdout"] if run else "").splitlines():
            if line.startswith("CASE:"):
                current = []
                observed[line[5:]] = current
            elif current is not None:
                current.append(line)
        for p in batch:
            item = {"name":p.name,"category":p.category,"expected":p.expected,
                    "actual":observed.get(p.name),"status":"FAIL"}
            values = observed.get(p.name,[])
            try:
                if p.kind == "double":
                    close = math.isclose(float(values[0]),float(p.expected),rel_tol=2e-14,abs_tol=0.0)
                    passed = len(values) == 2 and close and values[1] == "1"
                else:
                    passed = len(values) == 1 and int(values[0]) == p.expected
            except (ValueError,IndexError):
                passed = False
            if compiled["exit"] == 0 and run and run["exit"] == 0 and not run["stderr"] and passed:
                item["status"] = "PASS"
            else:
                item.update(source=p.setup+" Println("+p.expression+");",compile=compiled,run=run)
                failures.append(item)
            results.append(item)
        if any(x["status"] != "PASS" for x in results[-len(batch):]):
            print(f"Batch {offset}: failures",flush=True)
    for i,t in enumerate(traps):
        src = folder/f"trap_{i:03d}.CMOT"
        archive = src.with_suffix(".exz")
        write_source(src,t.setup+" Println("+t.expression+");")
        compiled = command([compiler,src,"-o",archive])
        run = command([vm,archive]) if compiled["exit"] == 0 else None
        passed = compiled["exit"] == 0 and run is not None and run["exit"] == 1 and t.diagnostic in run["stderr"]
        item = {"name":t.name,"category":"runtime_numeric_traps","status":"PASS" if passed else "FAIL",
                "expected_diagnostic":t.diagnostic}
        if not passed:
            item.update(source=t.setup+" Println("+t.expression+");",compile=compiled,run=run)
            failures.append(item)
        results.append(item)
    return results,failures


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler",type=Path,default=ROOT/"bin/CMotiveBCC")
    parser.add_argument("--vm",type=Path,default=ROOT/"bin/CMotive")
    parser.add_argument("--report",type=Path,default=ROOT/"evidence/numeric-edges.json")
    args = parser.parse_args()
    if (sys.float_info.radix,sys.float_info.mant_dig,sys.float_info.max_exp) != (2,53,1024):
        raise RuntimeError("This oracle requires an IEEE binary64 Python float host")
    args.compiler,args.vm = args.compiler.resolve(),args.vm.resolve()
    binary_hashes = {"compiler_sha256":hashlib.sha256(args.compiler.read_bytes()).hexdigest(),
                     "vm_sha256":hashlib.sha256(args.vm.read_bytes()).hexdigest()}
    source_hashes = {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in [ROOT/"src/compiler.c",ROOT/"src/compiler.h",ROOT/"src/parrot_bridge.c",
                              ROOT/"src/platform.c",Path(__file__).resolve()]}
    with tempfile.TemporaryDirectory(prefix="cmotive-numeric-") as td:
        results,failures = run_suite(args.compiler,args.vm,Path(td))
    stable = (binary_hashes["compiler_sha256"] == hashlib.sha256(args.compiler.read_bytes()).hexdigest()
              and binary_hashes["vm_sha256"] == hashlib.sha256(args.vm.read_bytes()).hexdigest())
    report = {"status":"FAIL" if failures else "PASS","seed":hex(SEED),
        **binary_hashes,"source_sha256":source_hashes,"binary_snapshot_stable":stable,
        "host":{"system":platform.system(),"machine":platform.machine(),"python":platform.python_version()},
        "oracle":"Python big integer arithmetic and binary64; finite Double exact VM comparison plus 2e-14 printed relative tolerance",
        "cases":len(results),"passed":len(results)-len(failures),"failed":len(failures),
        "categories":dict(Counter(x["category"] for x in results)),"results":results,
        "scope":"Host-specific CLI semantic tests; no proof of absent upstream C undefined behavior"}
    if not stable:
        report["status"] = "INCONCLUSIVE_BINARIES_CHANGED"
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:report[k] for k in ["status","cases","passed","failed","categories"]},indent=2))
    for item in failures[:10]:
        print(json.dumps({k:item[k] for k in ["name","category","expected","actual","source"] if k in item},ensure_ascii=False))
    return 2 if not stable else int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
