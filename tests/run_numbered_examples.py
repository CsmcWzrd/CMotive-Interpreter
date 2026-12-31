#!/usr/bin/env python3
"""Run all 158 numbered examples; distinguish runnable successes from expected rejections."""
import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import subprocess
import tempfile
import time
import zipfile

P = pathlib.Path

def sha(data):
    return hashlib.sha256(data).hexdigest()

def file_sha(path):
    return sha(path.read_bytes())

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("examples", "headers", "stdlib-include", "bin", "out"):
        p.add_argument("--" + name, type=P, required=True)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--unique-output", action="store_true", help="retain a new receipt directory per run")
    a = p.parse_args()
    if not 1 <= a.jobs <= 16:
        p.error("--jobs must be between 1 and 16")
    ex, headers, inc, b = (path.resolve(strict=True) for path in
                           (a.examples, a.headers, a.stdlib_include, a.bin))
    if headers != ex / "headers":
        p.error("--headers must identify the corpus's hash-bound headers")
    out = a.out.resolve()
    if a.unique_output:
        out.mkdir(parents=True, exist_ok=True)
        out = P(tempfile.mkdtemp(prefix="run-", dir=out))
    else:
        out.mkdir(parents=True, exist_ok=False)
    print("Numbered example receipts:", out, flush=True)
    ext = ".exe" if os.name == "nt" else ""
    bcc, vm = b / ("CMotiveBCC" + ext), b / ("CMotive" + ext)
    manifest_path = ex / "expectations.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = sorted(f.name for f in ex.iterdir() if f.is_file() and
                   re.fullmatch(r"[0-9]{3}_.+\.(?i:cmot|cmtv)", f.name))
    rows = manifest["examples"]
    if (manifest["schema"] != 1 or files != [row["file"] for row in rows] or
            [int(name[:3]) for name in files] != list(range(1, 159))):
        raise RuntimeError("Expected exactly one file per number 001–158")
    header_paths = sorted(p.relative_to(ex).as_posix() for p in headers.rglob("*") if p.is_file())
    if header_paths != sorted(row["file"] for row in manifest["headers"]):
        raise RuntimeError("Header inventory mismatch")
    archive = ex / "upstream-originals.zip"
    if file_sha(archive) != manifest["originals_archive_sha256"]:
        raise RuntimeError("Upstream archive hash mismatch")
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise RuntimeError("Corrupt upstream archive")
        for row in rows + manifest["headers"]:
            path = ex / row["file"]
            if file_sha(path) != row["source_sha256"]:
                raise RuntimeError("Corpus source hash mismatch: " + row["file"])
            if "upstream_path" in row:
                raw = z.read(row["upstream_path"])
                blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
                if (row["file"].startswith("030_") and path.read_bytes() !=
                        b"#####CMotive\n" + raw.rstrip(b"\r\n") + b"\n#####CMotive-End\n"):
                    raise RuntimeError("Extern example must retain exact envelope-only upstream source")
                if sha(raw) != row["upstream_sha256"] or blob != row["git_blob"]:
                    raise RuntimeError("Upstream source hash mismatch: " + row["file"])
    original_probes = manifest.get("original_compile_rejections", [])
    by_file = {row["file"]: row for row in rows}
    if ([int(row["file"][:3]) for row in original_probes] != [79, 89, 96, 104] or
            any(row["file"] not in by_file or not row["diagnostic"] for row in original_probes)):
        raise RuntimeError("Original unsupported-syntax probe inventory mismatch")
    for row in rows:
        if (row["expected"] not in ("run", "reject") or
                (row["expected"] == "reject") != bool(row["diagnostic"])):
            raise RuntimeError("Invalid outcome specification")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("LD_", "DYLD_", "CMOTIVE_", "PARROT_"))}
    env.update(LC_ALL="C", LANG="C", TZ="UTC")

    def one(row):
        src = ex / row["file"]
        d = out / src.stem
        d.mkdir()
        localenv = dict(env, HOME=str(d), USERPROFILE=str(d), TMPDIR=str(d),
                        TEMP=str(d), TMP=str(d))
        receipt = {"example": src.name, "source_sha256": file_sha(src),
                   "expected": row["expected"], "commands": []}

        def cmd(phase, argv):
            t = time.monotonic()
            argv = list(map(str, argv))
            try:
                c = subprocess.run(argv, cwd=d, env=localenv, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
                code, stdout, stderr = c.returncode, c.stdout, c.stderr
            except subprocess.TimeoutExpired as e:
                code, stdout, stderr = None, e.stdout or b"", (e.stderr or b"") + b"\nTIMEOUT\n"
            except OSError as e:
                code, stdout, stderr = None, b"", str(e).encode("utf-8")
            (d / (phase + ".stdout")).write_bytes(stdout)
            (d / (phase + ".stderr")).write_bytes(stderr)
            receipt["commands"].append({
                "phase": phase, "argv": argv, "exit": code,
                "seconds": round(time.monotonic() - t, 3),
                "stdout_sha256": sha(stdout), "stderr_sha256": sha(stderr),
                "stdout": stdout.decode("utf-8", "replace")[:4000],
                "stderr": stderr.decode("utf-8", "replace")[:4000]})
            return code, stdout, stderr

        image = d / "program.exz"
        code, _, stderr = cmd("compile", [bcc, src, "-I", inc, "-I", headers, "-o", image])
        if row["expected"] == "reject":
            receipt["status"] = ("EXPECTED_REJECTION" if code == 1 and not image.exists()
                                 and row["diagnostic"].encode() in stderr else "UNEXPECTED_REJECTION_RESULT")
        elif code != 0 or not image.is_file():
            receipt["status"] = "COMPILE_FAIL"
        else:
            receipt["compiled_exz_sha256"] = file_sha(image)
            code, _, _ = cmd("verify", [vm, "--verify", image])
            if code != 0:
                receipt["status"] = "VERIFY_FAIL"
            else:
                args = ["--", "sample", "argument"] if src.name.startswith("002_") else []
                code, stdout, _ = cmd("execute", [vm, image, *args])
                matched = all(mark.encode() in stdout for mark in row["markers"])
                receipt["expected_markers"] = row["markers"]
                receipt["markers_matched"] = matched
                receipt["status"] = ("PASS" if code == 0 and matched else
                                      "RUNTIME_FAIL" if code != 0 else "OUTPUT_MISMATCH")
        (d / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        return receipt

    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        results = list(pool.map(one, rows))
    totals = {k: sum(r["status"] == k for r in results) for k in sorted({r["status"] for r in results})}
    # Independently compile pinned originals with only the interpreter envelope.
    # These are negative language-boundary assertions, not numbered runnable examples.
    original_results = []
    with zipfile.ZipFile(archive) as z:
        for probe in original_probes:
            src_row = by_file[probe["file"]]
            d = out / "original-syntax-rejections" / pathlib.Path(probe["file"]).stem
            d.mkdir(parents=True)
            src = d / probe["file"]
            raw = z.read(src_row["upstream_path"])
            src.write_bytes(b"#####CMotive\n" + raw.rstrip(b"\r\n") + b"\n#####CMotive-End\n")
            image = d / "program.exz"
            argv = [str(bcc), str(src), "-I", str(inc), "-I", str(headers), "-o", str(image)]
            localenv = dict(env, HOME=str(d), USERPROFILE=str(d), TMPDIR=str(d), TEMP=str(d), TMP=str(d))
            t = time.monotonic()
            try:
                result = subprocess.run(argv, cwd=d, env=localenv, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
                code, stdout, stderr = result.returncode, result.stdout, result.stderr
            except subprocess.TimeoutExpired as e:
                code, stdout, stderr = None, e.stdout or b"", (e.stderr or b"") + b"\nTIMEOUT\n"
            except OSError as e:
                code, stdout, stderr = None, b"", str(e).encode("utf-8")
            (d / "compile.stdout").write_bytes(stdout)
            (d / "compile.stderr").write_bytes(stderr)
            row = dict(probe, argv=argv, exit=code, seconds=round(time.monotonic()-t, 3),
                       marked_sha256=file_sha(src), upstream_sha256=sha(raw),
                       stdout_sha256=sha(stdout), stderr_sha256=sha(stderr),
                       status=("EXPECTED_REJECTION" if code == 1 and not image.exists() and
                               probe["diagnostic"].encode() in stderr else "UNEXPECTED_RESULT"))
            (d / "receipt.json").write_text(json.dumps(row, indent=2)+"\n", encoding="utf-8")
            original_results.append(row)
    log = {"status_counts": totals, "original_syntax_probes": original_results,
           "compiler_sha256": file_sha(bcc), "vm_sha256": file_sha(vm),
           "expectations_sha256": file_sha(manifest_path), "example_count": len(files), "results": results}
    (out / "summary.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(totals), flush=True)
    for r in results:
        if r["status"] not in ("PASS", "EXPECTED_REJECTION"):
            error = r["commands"][-1]
            print(r["example"], r["status"], (error["stderr"] or error["stdout"]).strip().splitlines()[:2])
    return int(totals.get("PASS", 0) != sum(r["expected"] == "run" for r in rows) or
               totals.get("EXPECTED_REJECTION", 0) != sum(r["expected"] == "reject" for r in rows) or
               any(r["status"] != "EXPECTED_REJECTION" for r in original_results))

if __name__ == "__main__":
    raise SystemExit(main())
