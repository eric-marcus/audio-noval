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
from pipeline_contract import Project, file_sha256, write_json, read_json

CLI = Path(__file__).resolve().with_name("audiobook.py")
OPERATIONS = {"analyze", "generate", "batch-run", "render", "machine-qc", "auto-produce", "casting-audition", "tts-benchmark"}
RESUMABLE = {"machine-qc", "auto-produce", "analyze", "generate", "batch-run"}


def route_fingerprint(operation):
    """Never persist credentials or raw endpoint URLs."""
    if operation in {"generate", "batch-run", "analyze"}:
        from model_client import assignment
        provider, settings = assignment("analysis" if operation == "analyze" else "script")
        role = provider.upper()
        return digest([role, settings, os.getenv(role + "_MODEL"), os.getenv(role + "_BASE_URL"),
                       os.getenv("AUDIOBOOK_MAX_TOKENS"), os.getenv("AUDIOBOOK_TEMPERATURE")])
    if operation in {"machine-qc", "auto-produce"}:
        from gemini_audio import MODEL, URL
        return digest([MODEL, URL])
    return digest(["s3-pro-free"])


def supervise(project, folder, argv, interval=60, retry=False):
    """Only a fresh ready reading permits resumption after a local quota pause."""
    original = file_sha256(project.path)
    ledger = Ledger(project)
    status = folder / "status.json"
    identity = digest(argv)
    route = route_fingerprint(argv[0])
    saved = read_json(status) if status.exists() else {}
    if saved and (saved.get("task") != identity or saved.get("project") != original):
        return 1
    if saved.get("route", route) != route:
        write_json(status, {**saved, "last_error": "route changed", "resume_when": "restore_approved_route",
                            "updated_at": time.time()})
        return 3
    attempt = saved.get("attempt", 0)
    error = saved.get("last_error")
    condition = saved.get("resume_when")
    if saved.get("state") in {"ok", "dry_run"}:
        return 0

    def update(state):
        write_json(status, {"task": identity, "project": original, "route": route, "last_error": error,
                            "resume_when": condition, "pid": os.getpid(), "state": state, "attempt": attempt,
                            "updated_at": time.time(), "usage": ledger.report()["stages"]})

    if saved.get("state") == "running":
        error, condition = "interrupted dispatch", "reconcile"
        update("unknown")
        return 3
    if not retry and saved.get("state") in {"unknown", "auth", "invalid_result", "retry_limit", "deferred", "error", "partial"}:
        return 3
    if saved.get("state") == "waiting_for_quota":
        while quota()["state"] != "ready":
            time.sleep(interval)
    while True:
        if attempt >= 3:
            condition = "manual_review"
            update("retry_limit")
            return 3
        if file_sha256(project.path) != original:
            update("project_changed")
            return 1
        attempt += 1
        condition = None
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
            error, condition = "missing receipt", "reconcile"
            update("invalid_result")
            return 1
        metrics = result["metrics"]
        error = (result.get("errors") or [None])[0]
        reason = metrics.get("pause_reason", "")
        condition = None
        if reason == "request_auth":
            condition = "restore_credentials"
            update("auth")
            return 3
        if reason.startswith("provider_") or reason == "request_deferred":
            condition = "verify_provider"
            update("deferred")
            return 3
        if reason in {"request_unknown", "request pending reconciliation"} or proc.returncode < 0:
            condition = "reconcile"
            update("unknown")
            return 3
        if not (proc.returncode == 3 and metrics.get("quota_pause") and
                os.environ.get("AUDIOBOOK_QUOTA_FILE") and argv[0] in RESUMABLE and
                "--force" not in argv and (argv[0] != "generate" or "--resume-chunks" in argv)):
            update(result["status"])
            return proc.returncode
        condition = "fresh_quota"
        update("waiting_for_quota")
        while quota()["state"] != "ready":
            time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--retry-job", action="store_true")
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
        return supervise(project, folder, argv, retry=args.retry_job)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "job.lock").open("a") as lock, (folder / "scheduler.log").open("ab") as log:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("this job is already running")
        if not (folder / "status.json").exists():
            write_json(folder / "status.json", {"state": "queued", "updated_at": time.time(),
                       "task": digest(argv), "route": route_fingerprint(argv[0]), "project": file_sha256(project.path)})
        child = subprocess.Popen([sys.executable, __file__, "--supervise", str(folder), *(["--retry-job"] if args.retry_job else []), *argv],
                                 start_new_session=True, pass_fds=(lock.fileno(),),
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    print(json.dumps({"pid": child.pid, "job": str(folder), "state": "queued"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
