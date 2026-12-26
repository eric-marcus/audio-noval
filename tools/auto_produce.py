"""Checkpointed post-script production. A machine choice is only a listening candidate."""
import json
import math
import os
import uuid

import gemini_audio
from types import SimpleNamespace

from execution_control import Ledger, POLICY, Paused, limits, batch_scope
from local_asr import identify_adapter, validate_command
from pipeline_contract import file_sha256, local_path, read_json, sha256, write_json
from preproduction import file_ref, relative
from revision_control import candidate, checked
from scene_direction import focus_runs
from source_ingest import guard


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode())


def render(project, chapter, plan_sha, *, redo=None, select=None, scope=None, reserve=None):
    from audiobook import operate as run_command

    def preflight(result, runs):
        result["keys"] = [[r["id"], r["key"]] for r in runs]
        if reserve:
            reserve(result)
            options.execution_round = result["execution_round"]
        else:
            result["focus"] = focus_runs(read_json(project.plan_path(chapter)), {"runs": runs})

    options = SimpleNamespace(command="render", chapter=chapter["id"], approved_sha256=plan_sha,
                              dry_run=reserve is None, select=select, redo=redo, scope=scope,
                              baseline_version=None, legacy_manifest=None, global_remix=False,
                              batch_preflight=preflight)
    result = {"status": "ok", "metrics": {}, "artifacts": {}, "errors": []}
    run_command(options, project, chapter, result)
    if result["status"] not in ("dry_run", "ok"):
        raise ValueError(f"{chapter['id']} render incomplete: " + "; ".join(result["errors"]))
    return result


def evaluate(project, chapter, directory, asr, seconds, reserve=None, *, full_sha=None):
    from machine_quality import assess
    from audiobook import check
    plan = read_json(project.plan_path(chapter))
    check(project, chapter, plan)
    focus = focus_runs(plan, read_json(directory / "run.json"))
    report = assess(project, chapter, directory, asr_command=asr, gemini_seconds=seconds,
                    focus=focus, reserve_seconds=reserve, full_sha=full_sha)
    path = directory / "machine-reviews" / f"{uuid.uuid4().hex}.json"
    write_json(path, report)
    ref = file_ref(project, path)
    if report["technical_status"] == "technical_candidate" and not plan.get("workflow"):
        Ledger(project).outcome(report["technical_status"], chapter["id"], report["run_sha256"],
                                report["tiers"]["objective"]["duration_seconds"], ref["sha256"])
    return report, ref


def approved_worker(project, plan, chapter, path, batches):
    """Only use batch output after its director has accepted the exact version."""
    from production_batch import load
    origin = plan.get("production")
    if not origin:
        return
    batch_id = origin["batch_id"]
    if batch_id not in batches:
        location = project.output / "batches" / batch_id / "batch.json"
        _, spec, state = load(project, relative(project, location))
        batches[batch_id] = spec, state["jobs"]
    spec, jobs = batches[batch_id]
    if spec["id"] != batch_id or spec["style_approval"] != origin["style_approval"]:
        raise ValueError("production batch or style mismatch")
    entry = jobs[origin["job_id"]]
    if entry["status"] != "approved" or not any(
            out["chapter_id"] == chapter["id"] and out["plan"] == file_ref(project, path)
            for out in entry["outputs"]):
        raise ValueError("batch chapter requires director review of this plan first")


def preview(project, args, asr, result):
    if len(set(args.members)) != len(args.members):
        raise ValueError("duplicate chapter in production request")
    if args.max_syntheses < 0 or args.max_redos < 0:
        raise ValueError("synthesis and redo budgets must be nonnegative")
    config = project.data.get("render", {}).get("config")
    adapter = identify_adapter(asr) if asr else None
    contract = {"ceilings": limits(args.max_syntheses, args.gemini_seconds, args.max_model_calls,
                                   args.max_provider_microusd),
                "asr_adapter": adapter[0] if adapter else None, "version": 3, "policy": POLICY,
                "voice_qc": os.environ.get("AUDIOBOOK_VOICE_QC") == "1",
                "project_sha256": file_sha256(project.path),
                "config_sha256": file_sha256(local_path(project.root, config)) if config else None,
                "max_syntheses": args.max_syntheses, "max_redos": args.max_redos,
                "gemini_model": gemini_audio.MODEL, "gemini_seconds": args.gemini_seconds, "asr_argv_sha256": digest(asr), "chapters": []}
    batches = {}
    previews = []
    for identity in args.members:
        chapter = project.chapter(identity)
        guard(project, chapter, "render")
        path = project.plan_path(chapter)
        plan = read_json(path)
        approved_worker(project, plan, chapter, path, batches)
        plan_sha = file_sha256(path)
        dry = render(project, chapter, plan_sha)
        metrics = dry["metrics"]
        # Cache availability changes during a job. Bind actual requests, not cache hit counts.
        contract["chapters"].append({"chapter_id": identity, "plan_sha256": plan_sha,
                                     "baseline": metrics["baseline"], "requests": dry["keys"],
                                     "locked": metrics.get("audition_selections", [])})
        previews.append({"chapter_id": identity, "requests": dry["artifacts"]["requests"],
                         "to_synthesize": metrics["to_synthesize"],
                         "focus": dry["focus"]})
    key = sha256((json.dumps(contract, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())
    folder = project.output / "auto-production" / key
    write_json(folder / "contract.json", contract)
    result["artifacts"]["contract"] = relative(project, folder / "contract.json")
    result["metrics"].update(batch_sha256=key, preview=previews)
    return contract, key, folder


def issue_rank(report):
    """Prefer fewer severe findings, then fewer warnings. Keep the incumbent on ties."""
    return ({"pass": 0, "review": 1, "fail": 2}[report["status"]],
            sum(i["severity"] == "fail" for i in report["issues"]), len(report["issues"]))


def repair_target(report, locked, attempts):
    """Retry only evidence of a localized performance or recording defect."""
    candidates = [i for i in report["issues"] if i.get("run_id") and
                  i["run_id"] not in locked and attempts.count(i["run_id"]) < POLICY["repairs_per_issue"]
                  and i.get("retryable", False)]
    if candidates:
        return min(candidates, key=lambda i: (i["severity"] != "fail",
                   attempts.count(i["run_id"])))["run_id"]


class Production:
    def __init__(self, project, contract, key, folder, asr):
        self.project = project
        self.ledger = Ledger(project)
        self.key = key
        self.ledger.approve(key, contract["ceilings"], contract,
                            scopes=["render/" + c["chapter_id"] + "/" + c["plan_sha256"]
                                    for c in contract["chapters"]])
        self.policy = contract
        self.asr = asr
        self.path = folder / "progress.json"
        self.state = read_json(self.path) if self.path.exists() else {
            "batch_sha256": key, "syntheses_reserved": 0, "gemini_seconds_reserved": 0, "chapters": {}}
        if self.path.exists():
            checksum = self.state.pop("checkpoint_sha256", None)
            if checksum != digest(self.state) or self.state["batch_sha256"] != key:
                raise ValueError("production checkpoint changed or belongs to another contract")

    def save(self):
        used = self.ledger.usage(self.key)
        self.state.update(syntheses_reserved=used["syntheses"], gemini_seconds_reserved=used["gemini_seconds"])
        write_json(self.path, {**self.state, "checkpoint_sha256": digest(self.state)})

    def produce(self, spec):
        project = self.project
        identity = spec["chapter_id"]
        chapter = project.chapter(identity)
        plan = read_json(project.plan_path(chapter))
        job = self.state["chapters"].setdefault(identity, {"attempts": [], "best": None})
        locked = {s.split("=")[0] for s in spec["locked"]}
        history = job["attempts"]
        reports = []
        for attempt in history:
            checked(project, attempt["run"])
            candidate(project, chapter, plan, spec["plan_sha256"], attempt["directory"])
            if "report" in attempt:
                reports.append(read_json(checked(project, attempt["report"])))
        if job.get("status") == "paused":
            job.pop("reason", None)
            if reports:
                job["status"] = reports[job["best"]]["status"]
        while True:
            if len(history) > len(reports):
                # The render was persisted before ASR or any metered assessment.
                attempt = history[-1]
                remaining = self.policy["gemini_seconds"] - self.state["gemini_seconds_reserved"]
                report, ref = evaluate(project, chapter, local_path(project.root, attempt["directory"]),
                                       self.asr, remaining, None)
                if report.get("tiers", {}).get("gemini", {}).get("paused"):
                    job.update(last_error=ref)
                    self.save()
                    raise Paused(report["tiers"]["gemini"]["paused"])
                blocked = {issue["code"] for issue in report["issues"] if issue.get("code") in {
                    "gemini_auth", "gemini_quota", "gemini_rate_limit", "gemini_unavailable",
                    "gemini_invalid_response", "gemini_invalid_request", "gemini_audio_error", "asr_unavailable"}}
                if blocked:
                    job.update(status="blocked", last_error=ref)
                    self.save()
                    raise ValueError(f"{identity} paused before further calls: " + ", ".join(sorted(blocked)))
                job.pop("last_error", None)
                attempt["report"] = ref
                reports.append(report)
                best = min(range(len(reports)), key=lambda n: issue_rank(reports[n]))
                if len(reports) > 1:
                    self.ledger.improvement(self.key, identity, len(reports) - 1, best == len(reports) - 1)
                job.update(best=best, status=reports[best]["status"],
                           technical_status=reports[best].get("technical_status", "needs_review"),
                           candidate=history[best]["directory"], evidence=history[best]["report"])
                self.save()
            redo = select = scope = repair_event = None
            if history:
                job["unresolved"] = sorted({i["run_id"] for i in reports[job["best"]]["issues"]
                                             if i.get("retryable") and i.get("run_id")})
                self.save()
                if len(history) > self.policy["max_redos"]:
                    return
                best = job["best"]
                redo = repair_target(reports[best], locked, [a["redo"] for a in history])
                if not redo or self.state["syntheses_reserved"] >= self.policy["max_syntheses"]:
                    return
                incumbent = read_json(checked(project, history[best]["run"]))
                # Pin all other occurrences, including prior successful repairs of duplicate text.
                select = ",".join(f"{row['id']}={row['take']}" for row in incumbent["runs"]
                                  if row["id"] != redo and row["id"] not in locked)
                scope = ",".join(dict.fromkeys([redo, *incumbent["impact"]["changed_runs"]]))

            def reserve_render(preflight):
                nonlocal repair_event
                metrics = preflight["metrics"]
                if (metrics["baseline"] != spec["baseline"] or metrics["plan_sha256"] != spec["plan_sha256"]
                        or metrics.get("audition_selections", []) != spec["locked"]
                        or preflight["keys"] != spec["requests"]):
                    raise ValueError("render inputs changed after approval")
                if redo and metrics["impact"]["synthesize_runs"] != [redo]:
                    raise ValueError("repair must synthesize only the requested occurrence")
                total = self.state["syntheses_reserved"] + metrics["to_synthesize"]
                if total > self.policy["max_syntheses"]:
                    raise ValueError(f"synthesis budget insufficient for chapter {identity}")
                if redo:
                    reason = next(i["code"] for i in reports[best]["issues"]
                                  if i.get("retryable") and i.get("run_id") == redo)
                    repair_event = self.ledger.reserve("repair", identity, spec["plan_sha256"],
                                                       target=redo, purpose=reason)
                preflight["execution_round"] = len(history)

            try:
                rendered = render(project, chapter, spec["plan_sha256"], redo=redo, select=select,
                                  scope=scope, reserve=reserve_render)
            except Exception:
                if repair_event:
                    self.ledger.finish(repair_event, status="failed")
                raise
            if repair_event:
                self.ledger.finish(repair_event)
            directory = rendered["artifacts"]["run_dir"]
            run = local_path(project.root, directory) / "run.json"
            history.append({"directory": directory, "run": file_ref(project, run), "redo": redo})
            self.save()


def operate(project, chapter, args, result):
    asr = json.loads(args.asr_command) if args.asr_command is not None else None
    if args.asr_command is not None and asr is None:
        raise ValueError("--asr-command must be a JSON array")
    validate_command(asr)
    if args.gemini_seconds < 0:
        raise ValueError("--gemini-seconds must be nonnegative")
    if args.command == "machine-qc":
        directory = local_path(project.root, args.run_dir)
        if not directory.is_relative_to(project.plan_path(chapter).parent / "renders"):
            raise ValueError("machine QC requires this chapter's render")
        report, ref = evaluate(project, chapter, directory, asr, args.gemini_seconds, full_sha=args.full_review_audio_sha256)
        result["artifacts"]["machine_review"] = ref["path"]
        result["metrics"].update(technical_status=report["technical_status"], artistic_status="pending",
                                 machine_status=report["status"], issues=len(report["issues"]),
                                 gemini_seconds=report["tiers"]["gemini"]["charged_seconds"])
        if report["tiers"]["gemini"].get("paused"):
            raise Paused(report["tiers"]["gemini"]["paused"])
        if report["status"] != "pass":
            result["status"] = "partial"
        return

    contract, key, folder = preview(project, args, asr, result)
    if args.approved_batch_sha256 is None:
        result["status"] = "dry_run"
        return
    if args.approved_batch_sha256 != key:
        raise ValueError("batch SHA mismatch; review the current plans, requests and budgets")
    production = Production(project, contract, key, folder, asr)
    production.save()
    result["artifacts"]["progress"] = relative(project, production.path)
    try:
        for spec in contract["chapters"]:
            try:
                with batch_scope(key):
                    production.produce(spec)
            except Paused as exc:
                production.state["chapters"][spec["chapter_id"]].update(status="paused", reason=str(exc))
                production.save()
                raise
    finally:
        production.save()
        result["metrics"].update(syntheses_reserved=production.state["syntheses_reserved"],
                                 gemini_seconds_reserved=production.state["gemini_seconds_reserved"])
    summaries = {name: {"technical_status": job.get("technical_status", "needs_review"), "artistic_status": "pending",
                        "status": job["status"], "candidate": job["candidate"],
                        "attempts": len(job["attempts"]), "unresolved": job.get("unresolved", [])}
                 for name, job in production.state["chapters"].items()}
    result["metrics"]["chapters"] = summaries
    if any(job["status"] != "pass" for job in summaries.values()):
        result["status"] = "partial"
