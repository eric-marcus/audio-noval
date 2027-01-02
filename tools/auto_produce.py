"""Checkpointed post-script production. A machine choice is only a listening candidate."""
import json
import math
import os
import uuid
from types import SimpleNamespace

import gemini_audio
import production_takes

from execution_control import Ledger, POLICY, Paused, limits, batch_scope
from local_asr import identify_adapter, validate_command
from pipeline_contract import file_sha256, local_path, read_json, sha256, write_json
from preproduction import file_ref, relative
from revision_control import candidate, checked
from scene_direction import focus_runs
from source_ingest import guard


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode())


def render(project, chapter, plan_sha, *, redo=None, select=None, scope=None, reserve=None, persist=True):
    from audiobook import operate as run_command

    def preflight(result, runs):
        result["keys"] = [[r["id"], r["key"]] for r in runs]
        if reserve:
            reserve(result)
            options.execution_round = result["execution_round"]
        else:
            result["focus"] = focus_runs(read_json(project.plan_path(chapter)), {"runs": runs})
            result["compiled_runs"] = runs

    options = SimpleNamespace(command="render", chapter=chapter["id"], approved_sha256=plan_sha,
                              dry_run=reserve is None, select=select, redo=redo, scope=scope,
                              baseline_version=None, legacy_manifest=None, global_remix=False,
                              batch_preflight=preflight, read_only_preview=not persist)
    result = {"status": "ok", "metrics": {}, "artifacts": {}, "errors": []}
    run_command(options, project, chapter, result)
    if result["status"] not in ("dry_run", "ok"):
        raise ValueError(f"{chapter['id']} render incomplete: " + "; ".join(result["errors"]))
    return result


def evaluate(project, chapter, directory, asr, seconds, reserve=None, *, full_sha=None, technical_only=False, dots=None):
    from machine_quality import assess
    from audiobook import check
    plan = read_json(project.plan_path(chapter))
    check(project, chapter, plan)
    focus = [] if technical_only else focus_runs(plan, read_json(directory / "run.json"))
    report = assess(project, chapter, directory, asr_command=asr, gemini_seconds=seconds,
                    focus=focus, reserve_seconds=reserve, full_sha=full_sha, **({"dots": dots} if dots is not None else {}))
    path = directory / "machine-reviews" / f"{uuid.uuid4().hex}.json"
    write_json(path, report)
    ref = file_ref(project, path)
    if report["technical_status"] == "technical_candidate" and not plan.get("workflow"):
        Ledger(project).outcome(report["technical_status"], chapter["id"], report["run_sha256"],
                                report["tiers"]["objective"]["duration_seconds"], ref["sha256"])
    return report, ref


def preview(project, args, asr, result):
    if len(set(args.members)) != len(args.members):
        raise ValueError("duplicate chapter in production request")
    if args.max_syntheses < 0 or args.max_redos < 0:
        raise ValueError("synthesis and redo budgets must be nonnegative")
    extra_percent = getattr(args, "extra_take_percent", 0)
    if type(extra_percent) is not int or not 0 <= extra_percent <= 15:
        raise ValueError("--extra-take-percent must be an integer from 0 through 15")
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
    if getattr(args, "listening", None):
        if not adapter:
            raise ValueError("production listening requires a fingerprinted local ASR adapter")
        contract.update(version=4, listening=args.listening, gemini_model=None,
                        route=[args.listening[r]["provider"] + "/" + args.listening[r]["model"]
                               for r in ("daily", "expedited")])
        result["metrics"]["listening"] = args.listening
    if getattr(args, "observe_extra_takes", False):
        if not extra_percent or not args.gemini_seconds:
            raise ValueError("--observe-extra-takes needs approved extra takes and Gemini seconds")
        contract["observe_extra_takes"] = True
        result["metrics"]["observe_extra_takes"] = True
    if getattr(args, "successor_of", None):
        contract["successor_of"] = args.successor_of
    previews = []
    for identity in args.members:
        chapter = project.chapter(identity)
        guard(project, chapter, "render")
        path = project.plan_path(chapter)
        plan_sha = file_sha256(path)
        if contract.get("listening"):
            scenes = read_json(path)["scenes"]
            nominated = contract["listening"]["critical_scenes"].get(identity, [])
            if set(nominated) - {scene["id"] for scene in scenes}:
                raise ValueError("unknown critical scene in listening policy")
        dry = render(project, chapter, plan_sha, persist=not getattr(args, "read_only_preview", False))
        metrics = dry["metrics"]
        # Cache availability changes during a job. Bind actual requests, not cache hit counts.
        contract["chapters"].append({"chapter_id": identity, "plan_sha256": plan_sha,
                                     "director_approval": metrics["director_approval"],
                                     "baseline": metrics["baseline"], "requests": dry["keys"],
                                     "locked": metrics.get("audition_selections", [])})
        previews.append({"chapter_id": identity, "requests": dry["artifacts"].get("requests"),
                         "to_synthesize": metrics["to_synthesize"],
                         "focus": dry["focus"]})
        if extra_percent:
            locked = {selection.split("=")[0] for selection in metrics.get("audition_selections", [])}
            take_targets = production_takes.targets(read_json(path), dry["compiled_runs"], locked)
            contract["chapters"][-1]["extra_take_targets"] = take_targets
            previews[-1]["extra_take_targets"] = take_targets
    if extra_percent:
        total_runs = sum(len(spec["requests"]) for spec in contract["chapters"])
        max_takes = total_runs * extra_percent // 100
        contract.update(extra_take_percent=extra_percent, max_extra_takes=max_takes)
        result["metrics"].update(extra_take_percent=extra_percent, max_extra_takes=max_takes)
    key = sha256((json.dumps(contract, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())
    folder = project.output / "auto-production" / key
    if not getattr(args, "read_only_preview", False):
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


def verify_render(spec, preflight):
    metrics = preflight["metrics"]
    if (metrics["baseline"] != spec["baseline"] or metrics["plan_sha256"] != spec["plan_sha256"]
            or metrics["director_approval"] != spec["director_approval"]
            or metrics.get("audition_selections", []) != spec["locked"]
            or preflight["keys"] != spec["requests"]):
        raise ValueError("render inputs changed after approval")
    return metrics


class Production:
    def __init__(self, project, contract, key, folder, asr):
        self.project = project
        self.ledger = Ledger(project)
        self.key = key
        if "successor_of" in contract:
            self.ledger.verify(key, contract)
        self.ledger.approve(key, contract["ceilings"], contract,
                            scopes=["render/" + c["chapter_id"] + "/" + c["plan_sha256"]
                                    for c in contract["chapters"]])
        caps = self.ledger.active(key)["caps"]
        self.policy = {**contract, "max_syntheses": caps["syntheses"], "gemini_seconds": caps["gemini_seconds"]}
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
        if job.get("extra_takes"):
            return
        while True:
            if len(history) > len(reports):
                # The render was persisted before ASR or any metered assessment.
                attempt = history[-1]
                remaining = self.policy["gemini_seconds"] - self.state["gemini_seconds_reserved"]
                directory = local_path(project.root, attempt["directory"])
                if self.policy.get("listening"):
                    if not (adapter := identify_adapter(self.asr)) or adapter[0] != self.policy["asr_adapter"]:
                        raise ValueError("local ASR assets changed since approval")
                    policy = dict(roles=self.policy["listening"], seconds=max(0, remaining),
                                  audio_sha256=read_json(directory / "manifest.json")["audio_sha256"])
                    report, ref = evaluate(project, chapter, directory, self.asr, 0, dots=policy)
                    screen = report["tiers"]["listening"]
                    if screen.get("paused"):
                        job.update(last_error=ref)
                        self.save()
                        raise Paused("listening: " + screen["paused"])
                else:
                    report, ref = evaluate(project, chapter, directory, self.asr, remaining, None)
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
                if len(history) + job.get("prior_redos", 0) + job.get("prior_extra_takes", 0) > self.policy["max_redos"]:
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
                metrics = verify_render(spec, preflight)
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

    def alternate(self, spec, target):
        project = self.project
        identity = spec["chapter_id"]
        chapter = project.chapter(identity)
        job = self.state["chapters"][identity]
        extras = job.setdefault("extra_takes", {})
        pivot = target["run_id"]
        entry = extras.get(pivot)
        if job.get("technical_status") != "technical_candidate":
            return
        locked = {item.split("=")[0] for item in spec["locked"]}
        plan_sha = spec["plan_sha256"]
        plan = read_json(project.plan_path(chapter))
        incumbent = job["attempts"][job["best"]]
        _, run, binding, *_ = candidate(project, chapter, plan, plan_sha, incumbent["directory"])
        from fish_audiobook import RunCache
        cache = RunCache(project.output / ".run-cache", run["config"]["request"]["format"])
        pivot_key = dict(spec["requests"])[pivot]
        if entry is None:
            used = sum(item.get("prior_extra_takes", 0) + len(item.get("extra_takes", {}))
                       for item in self.state["chapters"].values())
            redos = (job.get("prior_redos", 0) + job.get("prior_extra_takes", 0)
                     + sum(bool(attempt["redo"]) for attempt in job["attempts"]))
            if (used >= self.policy["max_extra_takes"] or redos + len(extras) >= self.policy["max_redos"]
                    or self.state["syntheses_reserved"] >= self.policy["max_syntheses"]):
                return
            entry = extras[pivot] = {"status": "pending", "incumbent": incumbent["run"],
                                     "prior_cache_takes": [path.name for path in cache.takes(pivot_key)]}
            self.save()
        if entry["incumbent"] != incumbent["run"]:
            raise ValueError("alternate take incumbent changed")
        if "packet" in entry:
            production_takes.verify_packet(project, entry)
        if "report" in entry:
            checked(project, entry["report"])
        if entry.get("observation", {}).get("stop") and not entry.get("decision"):
            raise Paused(entry["observation"]["stop"])
        if entry["status"] != "pending":
            if "render" in entry:
                checked(project, entry["render"]["run"])
                directory, *_ = candidate(project, chapter, plan, plan_sha, entry["render"]["directory"])
                self.observe_packet(chapter, target, entry, incumbent, directory)
            return

        if "render" not in entry:
            select = production_takes.selectors(run, locked, exclude=pivot)
            effective = ",".join([*spec["locked"], *([select] if select else [])]) or None
            execution_round = f"extra-take:{binding['run_sha256']}"
            task = digest([plan_sha, pivot, effective, execution_round])
            recovered = self.recover_alternate(identity, task, cache, pivot_key, pivot, entry["prior_cache_takes"])
            if recovered is None and self.state["syntheses_reserved"] >= self.policy["max_syntheses"]:
                return
            scope = ",".join(dict.fromkeys([pivot, *run["impact"]["changed_runs"]]))

            def reserve_alternate(preflight):
                metrics = verify_render(spec, preflight)
                if metrics["impact"]["synthesize_runs"] != ([pivot] if recovered is None else []):
                    raise ValueError("alternate synthesis must match exactly the approved pivot budget")
                preflight["execution_round"] = execution_round

            if recovered is not None:
                select = production_takes.selectors(run, locked, {pivot: recovered})
            result = render(project, chapter, plan_sha, redo=pivot if recovered is None else None,
                            select=select, scope=scope, reserve=reserve_alternate)
            directory = result["artifacts"]["run_dir"]
            entry["render"] = {"directory": directory, "run": file_ref(project, local_path(project.root, directory) / "run.json")}
            self.save()

        directory, other, other_binding, *_ = candidate(project, chapter, plan, plan_sha, entry["render"]["directory"])
        checked(project, entry["render"]["run"])
        report, ref = evaluate(project, chapter, directory, self.asr, 0, technical_only=True)
        entry["report"] = ref
        original = {row["id"]: row["raw_sha256"] for row in run["runs"]}
        changed = {row["id"] for row in other["runs"] if row["raw_sha256"] != original[row["id"]]}
        if changed - {pivot}:
            raise ValueError("non-pivot raw audio changed during alternate render")
        if not changed or report["technical_status"] != "technical_candidate":
            entry["status"] = "identical" if not changed else "technically_ineligible"
        else:
            folder = self.path.parent / "take-packets"
            entry["packet"], entry["reveal"] = production_takes.packet(
                project, folder, target, (run, binding), (other, other_binding), plan)
            entry["status"] = "awaiting_decision"
            self.save()
            self.observe_packet(chapter, target, entry, incumbent, directory)
        self.save()

    def observe_packet(self, chapter, target, entry, incumbent, directory):
        if (not self.policy.get("observe_extra_takes") or entry["status"] != "awaiting_decision"
                or "observation" in entry):
            return
        from take_observation import observe_alternative
        remaining = self.policy["gemini_seconds"] - self.state["gemini_seconds_reserved"]
        entry["observation"] = observe_alternative(
            self.project, chapter, target, entry, incumbent, directory, self.asr, remaining)
        self.save()
        if entry["observation"].get("stop"):
            raise Paused(entry["observation"]["stop"])

    def recover_alternate(self, identity, task, cache, key, pivot, prior):
        with self.ledger.db() as db:
            origin = self.ledger.terms(db, self.key)["origin"]
            receipt = db.execute("""SELECT status FROM events JOIN reservations ON events.id=event
                WHERE stage='render' AND scope=? AND task=?
                AND (batch=? OR batch IN (SELECT batch FROM budget_heads WHERE origin=?))
                ORDER BY event DESC LIMIT 1""", (identity, task, origin, origin)).fetchone()
        if receipt and receipt["status"] in {"reserved", "sending", "unknown", "auth", "deferred"}:
            raise Paused(f"alternate synthesis requires reconciliation: {receipt['status']}")
        if not receipt or receipt["status"] != "ok":
            return None
        fresh = [path for path in cache.takes(key) if path.name not in prior
                 and not path.with_suffix(".invalid").exists() and path.with_suffix(".json").exists()]
        matches = [read_json(path.with_suffix(".json"))["take"] for path in fresh
                   if read_json(path.with_suffix(".json"))["run"] == pivot]
        if len(matches) != 1:
            raise ValueError("completed alternate synthesis needs an unambiguous cached take for recovery")
        return matches[0]

    def decide(self, decisions):
        packets = {entry["packet"]["sha256"]: entry for job in self.state["chapters"].values()
                   for entry in job.get("extra_takes", {}).values() if "packet" in entry}
        if set(decisions) - packets.keys():
            raise ValueError("extra take decisions refer to a packet outside this batch")
        for key, choice in decisions.items():
            entry = packets[key]
            production_takes.verify_packet(self.project, entry)
            if entry.get("decision", choice) != choice:
                raise ValueError("extra take packet already has a different decision")
        for key, choice in decisions.items():
            packets[key].update(decision=choice, status="rejected_both" if choice["choice"] == "reject_both" else "selected")
        self.save()

    def assemble_selection(self, spec):
        project = self.project
        job = self.state["chapters"].get(spec["chapter_id"], {})
        if "take_selection" in job:
            selected = job["take_selection"]
            checked(project, selected["run"])
            if "report" in selected:
                checked(project, selected["report"])
        entries = {pivot: entry for pivot, entry in job.get("extra_takes", {}).items() if "packet" in entry}
        if not entries or any(entry["status"] != "selected" for entry in entries.values()):
            return
        chapter = project.chapter(spec["chapter_id"])
        plan_sha = spec["plan_sha256"]
        plan = read_json(project.plan_path(chapter))
        incumbent = job["attempts"][job["best"]]
        _, run, binding, *_ = candidate(project, chapter, plan, plan_sha, incumbent["directory"])
        checked(project, incumbent["run"])
        references = {}
        for pivot, entry in entries.items():
            production_takes.verify_packet(project, entry)
            chosen = entry["reveal"][entry["decision"]["choice"]]
            if entry["incumbent"] != incumbent["run"]:
                raise ValueError("take selection no longer matches the incumbent run")
            if chosen["run_sha256"] != binding["run_sha256"]:
                checked(project, entry["render"]["run"])
                _, _, alternative, *_ = candidate(project, chapter, plan, plan_sha, entry["render"]["directory"])
                if chosen["run_sha256"] != alternative["run_sha256"]:
                    raise ValueError("take selection no longer matches the reviewed alternative")
            references[pivot] = chosen
        selected = job.get("take_selection")
        decision_sha = digest([entry["decision"] for entry in entries.values()])
        if selected and selected.get("decisions_sha256") != decision_sha:
            selected = None
        if selected is None:
            locked = {item.split("=")[0] for item in spec["locked"]}
            select = production_takes.selectors(run, locked, {pivot: ref["take"] for pivot, ref in references.items()})
            scope = ",".join(dict.fromkeys([*references, *run["impact"]["changed_runs"]]))

            def reserve_selection(preflight):
                if verify_render(spec, preflight)["to_synthesize"]:
                    raise ValueError("take selection must use existing audio only")
                preflight["execution_round"] = "selected-takes"

            result = render(project, chapter, plan_sha, select=select, scope=scope, reserve=reserve_selection)
            directory = result["artifacts"]["run_dir"]
            selected = job["take_selection"] = {"directory": directory, "decisions_sha256": decision_sha,
                "run": file_ref(project, local_path(project.root, directory) / "run.json")}
            self.save()
        directory, rendered, *_ = candidate(project, chapter, plan, plan_sha, selected["directory"])
        expected = {row["id"]: references.get(row["id"], row)["raw_sha256"] for row in run["runs"]}
        if {row["id"]: row["raw_sha256"] for row in rendered["runs"]} != expected:
            raise ValueError("selected render audio differs from the reviewed takes")
        if "report" not in selected:
            report, ref = evaluate(project, chapter, directory, self.asr, 0, technical_only=True)
            selected.update(report=ref, technical_status=report["technical_status"])
            self.save()


def operate(project, chapter, args, result):
    if args.command != "machine-qc":
        from quality_routes import production_config
        production_config(args)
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
        dots = getattr(args, "dots_review", None)
        if dots is not None:
            dots = json.loads(dots)
            if not isinstance(dots, dict) or args.codex_review or args.gemini_seconds or args.full_review_audio_sha256:
                raise ValueError("Dots requires a separate scoped machine-qc request")
        if getattr(args, "codex_review", None):
            from intent_review import record
            return record(project, chapter, directory, args, result)
        report, ref = evaluate(project, chapter, directory, asr, args.gemini_seconds, full_sha=args.full_review_audio_sha256, dots=dots)
        result["metrics"]["machine_report_sha256"] = ref["sha256"]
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
    decision_path = getattr(args, "extra_take_decisions", None)
    if decision_path and (not contract.get("max_extra_takes") or not args.approved_batch_sha256):
        raise ValueError("extra take decisions require the approved alternate-take batch")
    if args.approved_batch_sha256 is None:
        result["status"] = "dry_run"
        return
    if args.approved_batch_sha256 != key:
        raise ValueError("batch SHA mismatch; review the current plans, requests and budgets")
    if contract.get("listening") and not (folder / "progress.json").exists() and (
            not contract["gemini_seconds"] or not contract["ceilings"]["calls"]):
        raise Paused("configure listening seconds and model call authorization before approving")
    production = Production(project, contract, key, folder, asr)
    production.save()
    result["artifacts"]["progress"] = relative(project, production.path)
    try:
        with batch_scope(key):
            if decision_path:
                production.decide(production_takes.decisions(local_path(project.root, decision_path)))
            else:
                for spec in contract["chapters"]:
                    try:
                        production.produce(spec)
                    except Paused as exc:
                        production.state["chapters"][spec["chapter_id"]].update(status="paused", reason=str(exc))
                        production.save()
                        raise
                if contract.get("max_extra_takes"):
                    tasks = [(spec, target) for spec in contract["chapters"] for target in spec["extra_take_targets"]]
                    for spec, target in sorted(tasks, key=lambda item: item[1]["beat"] != "climax"):
                        production.alternate(spec, target)
            if contract.get("max_extra_takes"):
                for spec in contract["chapters"]:
                    production.assemble_selection(spec)
    finally:
        production.save()
        result["metrics"].update(syntheses_reserved=production.state["syntheses_reserved"],
                                 gemini_seconds_reserved=production.state["gemini_seconds_reserved"])
    summaries = {name: {"technical_status": job.get("technical_status", "needs_review"), "artistic_status": "pending",
                        "status": job["status"], "candidate": job["candidate"],
                        "attempts": len(job["attempts"]), "unresolved": job.get("unresolved", [])}
                 for name, job in production.state["chapters"].items()}
    result["metrics"]["chapters"] = summaries
    for name, summary in summaries.items():
        job = production.state["chapters"][name]
        if contract.get("listening"):
            summary["evidence"] = job["evidence"]
            result["metrics"]["listening_seconds_reserved"] = production.state["gemini_seconds_reserved"]
        pending = False
        if extras := job.get("extra_takes"):
            summary["extra_takes"] = {pivot: {key: entry[key] for key in ("status", "packet", "observation") if key in entry}
                                      for pivot, entry in extras.items()}
            pending = any(entry["status"] in ("pending", "awaiting_decision", "rejected_both") for entry in extras.values())
            if pending:
                result["status"] = "partial"
        if (selected := job.get("take_selection")) and not pending:
            if selected.get("technical_status") == "technical_candidate":
                summary["candidate"] = selected["directory"]
            else:
                result["status"] = "partial"
            summary["take_selection"] = selected
    if any(job["status"] != "pass" for job in summaries.values()):
        result["status"] = "partial"
