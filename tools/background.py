"""Run one approved audiobook CLI operation independently of an agent session."""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from execution_control import Ledger, digest, quota
from pipeline_contract import Project, file_sha256, write_json

CLI = Path(__file__).resolve().with_name("audiobook.py")
OPERATIONS = {"analyze", "generate", "batch-run", "render", "machine-qc", "auto-produce", "casting-audition"}
RESUMABLE = {"machine-qc", "auto-produce", "analyze", "generate", "batch-run"}


def supervise(project, folder, argv, interval=60):
    """Only a fresh ready reading permits resumption after a local quota pause."""
    original = file_sha256(project.path)
    ledger = Ledger(project)
    status = folder / "status.json"
    attempt = 0

    def update(state):
        write_json(status, {"pid": os.getpid(), "state": state, "attempt": attempt,
                            "updated_at": time.time(), "usage": ledger.report()["stages"]})

    while True:
        if file_sha256(project.path) != original:
            update("project_changed")
            return 1
        attempt += 1
        update("running")
        with (folder / "task.log").open("ab") as log:
            with subprocess.Popen([sys.executable, str(CLI), *argv], stdout=subprocess.PIPE,
                                  stderr=log, stdin=subprocess.DEVNULL) as proc:
                while True:
                    try:
                        output, _ = proc.communicate(timeout=interval)
                        break
                    except subprocess.TimeoutExpired:
                        update("running")
        try:
            result = json.loads(output)
            write_json(folder / "result.json", result)
        except ValueError:
            update("invalid_result")
            return 1
        metrics = result["metrics"]
        if not (proc.returncode == 3 and metrics.get("quota_pause") and
                os.environ.get("AUDIOBOOK_QUOTA_FILE") and argv[0] in RESUMABLE and
                "--force" not in argv and (argv[0] != "generate" or "--resume-chunks" in argv)):
            update(result["status"])
            return proc.returncode
        update("waiting_for_quota")
        while quota()["state"] != "ready":
            time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--supervise", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("operation", choices=sorted(OPERATIONS))
    parser.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    options = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    options.add_argument("--project", type=Path, required=True)
    project = Project(options.parse_known_args(args.args)[0].project)
    argv = [args.operation, *args.args]
    folder = project.output / ".execution" / "jobs" / digest(argv)
    if args.supervise:
        if folder != args.supervise:
            parser.error("project path changed")
        return supervise(project, folder, argv)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "job.lock").open("a") as lock, (folder / "scheduler.log").open("ab") as log:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("this job is already running")
        write_json(folder / "status.json", {"state": "queued", "updated_at": time.time()})
        child = subprocess.Popen([sys.executable, __file__, "--supervise", str(folder), *argv],
                                 start_new_session=True, pass_fds=(lock.fileno(),),
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    print(json.dumps({"pid": child.pid, "job": str(folder), "state": "queued"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
