#!/usr/bin/env python3
"""Run a qualification command with a cooperative stop marker and owned PGID.

Reconstructed reusable equivalent of the inline native-attempt-3 supervisor.
This is an external orchestration helper, not product or qualification source.
It only signals the fresh process group it created. A child that deliberately
starts another session is outside this supervisor's recorded group boundary.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def sha(data):
    return hashlib.sha256(data).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def group_members(group):
    """Read only members of our created group in this invocation's namespace."""
    members = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
            if int(fields[2]) != group:
                continue
            command = (entry / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
            members.append({"pid": int(entry.name), "state": fields[0],
                            "argv": [os.fsdecode(part) for part in command if part]})
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return sorted(members, key=lambda member: member["pid"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--stop-marker", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=7200)
    parser.add_argument("--path-prefix", type=Path, action="append", default=[])
    parser.add_argument("--tracked-output", type=Path, action="append", default=[])
    parser.add_argument("--label", default="qualification")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or args.timeout <= 0:
        parser.error("a command and positive timeout are required")
    args.cwd = args.cwd.resolve(strict=True)
    args.log = args.log.resolve()
    args.receipt = args.receipt.resolve()
    args.stop_marker = args.stop_marker.resolve()
    if not args.cwd.is_dir():
        parser.error("cwd must be a directory")
    if len({args.log, args.receipt, args.stop_marker}) != 3:
        parser.error("log, receipt, and stop marker must be different paths")
    retained_helper = args.receipt.with_suffix(args.receipt.suffix + ".supervisor.py")
    for path in (args.log, args.receipt, retained_helper, args.stop_marker):
        if path.exists():
            parser.error("refusing to overwrite or reuse an existing run artifact: " + str(path))
    for path in (args.log, args.receipt, args.stop_marker):
        path.parent.mkdir(parents=True, exist_ok=True)
    helper = Path(__file__).resolve().read_bytes()
    with retained_helper.open("xb") as stream:
        stream.write(helper)
    environment = os.environ.copy()
    if args.path_prefix:
        environment["PATH"] = os.pathsep.join(
            [str(path.resolve()) for path in args.path_prefix] + [environment.get("PATH", "")])
    record = {
        "format": 1, "status": "RUNNING", "label": args.label,
        "provenance": "Reusable reconstruction of the native-attempt-3 inline supervisor; not a recovered historical script",
        "production_ready": False, "started_utc": utc(), "argv": command,
        "cwd": str(args.cwd), "path": environment.get("PATH", ""),
        "timeout_seconds": args.timeout, "log": str(args.log),
        "stop_request_path": str(args.stop_marker),
        "pid_namespace": os.readlink("/proc/self/ns/pid"),
        "helper": {"path": str(retained_helper), "sha256": sha(helper)},
        "tracked_outputs": [str(path.resolve()) for path in args.tracked_output],
        "signals": [],
        "ownership_scope": "Only the process group created by start_new_session=True; no global process search or unrelated signals",
    }
    with args.receipt.open("x") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")

    def persist():
        temporary = args.receipt.with_suffix(args.receipt.suffix + ".tmp")
        temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
        os.replace(temporary, args.receipt)

    process = None
    group = None
    external_signal = []
    started = time.monotonic()

    def note_signal(number, frame):
        del frame
        if not external_signal:
            external_signal.append(number)

    previous_handlers = {number: signal.signal(number, note_signal)
                         for number in (signal.SIGINT, signal.SIGTERM)}

    def stop_owned_group(reason):
        record["stop_reason"] = reason
        record["owned_group_at_stop"] = group_members(group)
        snapshots = []
        stop_attempt = record.get("stop_attempt_count", 0) + 1
        record["stop_attempt_count"] = stop_attempt
        for index, path in enumerate([args.receipt, *args.tracked_output]):
            path = path.resolve()
            if not path.is_file():
                snapshots.append({"source": str(path), "present": False})
                continue
            data = path.read_bytes()
            target = args.receipt.parent / (args.receipt.stem + f".pre-stop-{stop_attempt:02d}-{index:02d}-" + path.name)
            with target.open("xb") as stream:
                stream.write(data)
            snapshots.append({"source": str(path), "snapshot": str(target),
                              "bytes": len(data), "sha256": sha(data)})
        record["pre_stop_snapshots"] = snapshots
        if args.stop_marker.is_file():
            data = args.stop_marker.read_bytes()
            record["stop_marker"] = {"sha256": sha(data), "bytes": len(data)}
        persist()
        print("Stopping owned process group " + str(group) + ": " + reason, flush=True)
        for number, grace in ((signal.SIGINT, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            process.poll()
            members = group_members(group)
            live = [member for member in members if member["state"] != "Z"]
            if process.returncode is not None and not live:
                break
            try:
                os.killpg(group, number)
                record["signals"].append({"group": group, "signal": signal.Signals(number).name})
            except ProcessLookupError:
                record["signals"].append({"group": group, "signal": signal.Signals(number).name,
                                          "already_exited": True})
            persist()
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline:
                process.poll()
                if process.returncode is not None and not any(
                        member["state"] != "Z" for member in group_members(group)):
                    break
                time.sleep(.05)
        process.wait(timeout=5)
        # Reaping of orphaned descendants belongs to the namespace's init.
        # Record rather than conceal any remaining zombie or live group entry.
        deadline = time.monotonic() + 1
        while group_members(group) and time.monotonic() < deadline:
            time.sleep(.05)
        record["owned_group_after_exit"] = group_members(group)
        persist()

    try:
        with args.log.open("xb") as stream:
            process = subprocess.Popen(command, cwd=args.cwd, env=environment,
                                       stdout=stream, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            group = process.pid
            # start_new_session establishes this group before Popen returns.
            # Do not race an already-finished short command with getpgid().
            assert group > 0 and group != os.getpgrp()
            record.update(owned_pid=process.pid, owned_process_group=group)
            persist()
            print("RUNNING: " + str(args.receipt), flush=True)
            while True:
                reason = None
                if args.stop_marker.exists():
                    reason = "cooperative stop request"
                elif external_signal:
                    reason = "supervisor received " + signal.Signals(external_signal[0]).name
                elif time.monotonic() - started >= args.timeout:
                    reason = "execution timeout"
                if reason:
                    stop_owned_group(reason)
                    record["status"] = "TIMEOUT" if reason == "execution timeout" else "INTERRUPTED"
                    break
                try:
                    process.wait(timeout=.5)
                    record["owned_group_after_exit"] = group_members(group)
                    if record["owned_group_after_exit"]:
                        stop_owned_group("command exited with surviving owned group members")
                        record["status"] = "FAIL"
                    else:
                        record["status"] = "PASS" if process.returncode == 0 else "FAIL"
                    break
                except subprocess.TimeoutExpired:
                    pass
            record["exit_code"] = process.returncode
    except BaseException as error:
        record["status"] = "FAIL"
        record["supervisor_error"] = repr(error)
        if process is not None and group is not None:
            try:
                stop_owned_group("supervisor exception")
                record["exit_code"] = process.returncode
            except BaseException as cleanup_error:
                record["cleanup_error"] = repr(cleanup_error)
    finally:
        record["seconds"] = time.monotonic() - started
        record["finished_utc"] = utc()
        if args.log.is_file():
            record["log_sha256"] = sha(args.log.read_bytes())
        record["tracked_output_sha256"] = {
            str(path.resolve()): sha(path.read_bytes()) for path in args.tracked_output if path.is_file()}
        persist()
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
    print(record["status"] + ": " + str(args.receipt), flush=True)
    if record["status"] == "PASS":
        return 0
    if record["status"] == "INTERRUPTED":
        return 130
    if record["status"] == "TIMEOUT":
        return 124
    return 1


if __name__ == "__main__":
    sys.exit(main())
