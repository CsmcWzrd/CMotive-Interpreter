#!/usr/bin/env python3
"""Short real-process controls for the external qualification supervisor."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
STAMP = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
OUT = ROOT / ("controls-" + STAMP)
OUT.mkdir()
FIXTURE = OUT / "owned_group.py"
FIXTURE.write_text('''import json
from pathlib import Path
import subprocess
import sys
import time
tracked = Path(sys.argv[1])
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
tracked.write_text(json.dumps({"status": "RUNNING", "child": child.pid}))
print("READY", flush=True)
try:
    child.wait()
except KeyboardInterrupt:
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    tracked.write_text(json.dumps({"status": "INTERRUPTED", "child_reaped": True}))
    sys.exit(130)
''')
results = []
report = {"format": 1, "status": "RUNNING", "started_utc": STAMP,
          "scope": "External orchestration behavior only; not product qualification",
          "supervisor_sha256": hashlib.sha256((ROOT / "supervise.py").read_bytes()).hexdigest(),
          "cases": results}

try:
    for name, expected, command, timeout in (
            ("success", "PASS", [sys.executable, "-c", "print('success')"], 30),
            ("nonzero", "FAIL", [sys.executable, "-c", "raise SystemExit(7)"], 30),
            ("cooperative_stop", "INTERRUPTED", None, 30),
            ("timeout", "TIMEOUT", None, 1.5)):
        directory = OUT / name
        directory.mkdir()
        receipt = directory / "launch.json"
        log = directory / "launch.log"
        stop = directory / "STOP_REQUESTED.json"
        tracked = directory / "tracked.json"
        command = command or [sys.executable, str(FIXTURE), str(tracked)]
        argv = [sys.executable, str(ROOT / "supervise.py"), "--cwd", str(ROOT),
                "--log", str(log), "--receipt", str(receipt), "--stop-marker", str(stop),
                "--timeout", str(timeout), "--tracked-output", str(tracked), "--", *command]
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        entry = {"name": name, "argv": argv, "expected_status": expected}
        results.append(entry)
        try:
            if name == "cooperative_stop":
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if log.is_file() and b"READY\n" in log.read_bytes():
                        break
                    if process.poll() is not None:
                        raise AssertionError("supervisor exited before owned fixture became ready")
                    time.sleep(.02)
                else:
                    raise AssertionError("fixture readiness timeout")
                stop.write_text(json.dumps({"reason": "deterministic supervisor control"}) + "\n")
            stdout, stderr = process.communicate(timeout=30)
            (directory / "supervisor.stdout").write_bytes(stdout)
            (directory / "supervisor.stderr").write_bytes(stderr)
            observed = json.loads(receipt.read_text())
            assert observed["status"] == expected, observed
            assert observed["owned_group_after_exit"] == [], observed
            assert observed["helper"]["sha256"] == report["supervisor_sha256"]
            assert hashlib.sha256(Path(observed["helper"]["path"]).read_bytes()).hexdigest() == report["supervisor_sha256"]
            if name in ("cooperative_stop", "timeout"):
                assert len(observed["owned_group_at_stop"]) == 2, observed
                assert [event["signal"] for event in observed["signals"]] == ["SIGINT"]
                snapshot = next(item for item in observed["pre_stop_snapshots"]
                                if item["source"] == str(tracked))
                assert json.loads(Path(snapshot["snapshot"]).read_text())["status"] == "RUNNING"
                assert json.loads(tracked.read_text()) == {"status": "INTERRUPTED", "child_reaped": True}
            if name == "nonzero":
                assert observed["exit_code"] == 7
            entry.update(status="PASS", exit_code=process.returncode,
                         receipt=str(receipt), receipt_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest())
            print(name + ": PASS", flush=True)
        finally:
            if process.poll() is None:
                stop.write_text(json.dumps({"reason": "control cleanup"}) + "\n")
                process.wait(timeout=25)
    report["status"] = "PASS"
except BaseException as error:
    report.update(status="FAIL", error=repr(error))
    raise
finally:
    report["finished_utc"] = datetime.now(timezone.utc).isoformat()
    (OUT / "controls.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("CONTROLS=" + str(OUT / "controls.json"), flush=True)
