"""Private disposable worker process entry point; never a persistent chat."""
import argparse
import json
import sys

from pipeline_contract import Project
from production_batch import worker_main


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("project", "batch", "job", "attempt", "engine"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--model")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--redo", action="store_true")
    args = parser.parse_args()
    try:
        report = worker_main(Project(args.project), args)
    except Exception as exc:  # noqa: BLE001 -- private worker always emits a retirement/error report.
        report = {"job_id": args.job, "attempt_id": args.attempt, "retired": True, "outputs": [], "errors": [str(exc)]}
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
