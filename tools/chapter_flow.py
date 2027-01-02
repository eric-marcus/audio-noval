"""Offline chapter handoff and exact-contract resume through the existing production gates."""
import json
from pathlib import Path
import re
from types import SimpleNamespace

from execution_control import Ledger, READ_ONLY, Paused, check_quota, digest, provider_quote
from pipeline_contract import atomic_write, file_sha256, local_path, read_json, validate_schema, write_json
from source_ingest import guard, test_mode


def options(cmd):
    cmd.add_argument("--project", required=True, type=Path)
    cmd.add_argument("--action", choices=("status", "prepare", "resume", "cancel"), default="status")
    cmd.add_argument("--chapter", dest="members", action="append", help="repeat in source order")
    cmd.add_argument("--source", help="preview a full TXT before split-source")
    cmd.add_argument("--source-overrides")
    cmd.add_argument("--inputs", help="local JSON mapping chapter IDs to source/order/review/accept/plan input paths")
    cmd.add_argument("--chunk-chars", type=int, default=8000)
    cmd.add_argument("--task-id", help="existing auto-production contract SHA")
    cmd.add_argument("--approved-batch-sha256", help="explicit approval required for resume")
    cmd.add_argument("--listening-seconds", type=int)
    cmd.add_argument("--asr-command", help="trusted local ASR argv JSON, repeat on resume")
    for key in ("max-syntheses", "max-redos", "gemini-seconds", "max-model-calls", "max-provider-microusd"):
        cmd.add_argument("--" + key, type=int)
    for key in ("operation-id", "approver", "reason", "approved-change-sha256"):
        cmd.add_argument("--" + key, help="batch-cancel option")


def blank():
    return dict(metrics={}, artifacts={}, errors=[], status="ok")


def writer_packets(project, chapter, chunks):
    from context_builder import ContextBuilder
    from preproduction import relative
    builder = ContextBuilder(project)
    packets = [builder.prepare(chapter, c["start_line"], c["end_line"], i, len(chunks))
               for i, c in enumerate(chunks, 1)]
    folder = project.plan_path(chapter).parent / "prompts" / digest([p for _, p in packets])
    for i, (prompt, packet) in enumerate(packets, 1):
        validate_schema(packet, "context")
        path = folder / f"chunk-{i:03d}.txt"
        meta = path.with_suffix(".context.json")
        if not path.exists() or file_sha256(path) != packet["prompt_sha256"]:
            atomic_write(path, prompt.encode())
        if not meta.exists() or read_json(meta) != packet:
            write_json(meta, packet)
    return relative(project, folder)


def prepare_analysis(project, chapter, inputs, row, args):
    import preproduction as prep
    from director_reconcile import run_stage, source_packet
    name = chapter["id"]
    path = prep.analysis_path(project, "chapter", name)
    prepare = args.action == "prepare"
    if not path.exists():
        source = source_packet(project, chapter)
        row["source_key"] = digest(source)
        stages = ("source", "order", "review", "accept")
        # Later native packets recursively verify their predecessors. Resume at the
        # earliest supplied stage, and refuse to splice two different chains.
        first = next((i for i, k in enumerate(stages) if inputs.get(k)), 0)
        previous = None
        for stage in stages[first:]:
            row["next"] = stage
            if not prepare or not inputs.get(stage):
                if prepare and stage == "source":
                    from director_synthesis import store
                    from context_builder import source_chunks
                    windows = source_chunks(project.source(chapter)[1], args.chunk_chars)
                    row["evidence"]["draft_windows"] = [store(project, "draft-windows", {
                        "chapter": name, "source_key": row["source_key"], "window": window,
                        "instructions": prep.instruction(project, chapter=True),
                        "mode": "source only, no thread IDs, retain absolute line numbers"
                    }) for window in windows]
                return False
            request = read_json(local_path(project.root, inputs[stage]))
            if previous and request.get({"order": "draft", "review": "order", "accept": "packet"}[stage]) != previous:
                raise ValueError("stage references a different predecessor")
            if stage != "source":
                from director_reading import checked_history, prior_chapters
                checked_history(project, prior_chapters(project, chapter), require_all=True)
            opts = SimpleNamespace(chapter=name, stage=stage, input=inputs[stage], force=False,
                                   dry_run=False, memory_impact=False, accept_stale_memory=False,
                                   memory_reviewer=None, memory_decision_sha256=None)
            result = blank()
            run_stage(project, opts, result)
            row["evidence"].update(result["artifacts"])
            previous = result["metrics"].get("packet")
    row["next"] = "verify_analysis"
    _, ref = prep.load_chapter(project, chapter)
    row["evidence"]["analysis"] = ref["path"]
    return True


def inspect_chapter(project, chapter, args, inputs, row):
    import audiobook
    from context_builder import source_chunks
    from director_gate import book_direction, approval
    from preproduction import relative

    guard(project, chapter, "render")
    text = project.source(chapter)[1]
    chunks = source_chunks(text, args.chunk_chars, chapter.get("source_title_line"))
    row["windows"] = [[c["start_line"], c["end_line"]] for c in chunks]
    prepare = args.action == "prepare"
    if not test_mode(project) and (project.data.get("preproduction", {}).get("required")
                                   or not (project.root / "sample.json").is_file()):
        if project.data.get("preproduction", {}).get("required"):
            if not prepare_analysis(project, chapter, inputs, row, args):
                return
        row["next"] = "book_direction_and_casting"
        book_direction(project)
    path = project.plan_path(chapter)
    if path.exists() and inputs.get("plan"):
        row["next"] = "check_import"
        incoming = read_json(local_path(project.root, inputs["plan"]))
        if "schema_version" in incoming:
            audiobook.check(project, chapter, incoming)
        if project.envelope(audiobook.normalize_body(project, incoming, chapter), chapter) != read_json(path):
            raise ValueError("different plan exists, review and explicitly replace it via import-plan")
    if not path.exists():
        row["next"] = "writer"
        if not prepare:
            return
        if not inputs.get("plan"):
            row["evidence"]["prompts"] = writer_packets(project, chapter, chunks)
            return
        opts = SimpleNamespace(command="import-plan", input=inputs["plan"], force=False)
        result = blank()
        audiobook.operate(opts, project, chapter, result)
        row["evidence"].update(result["artifacts"])
    row["next"] = "verify_plan_and_voices"
    row["evidence"]["plan"] = relative(project, path)
    plan = read_json(path)
    audiobook.check(project, chapter, plan)
    row["next"] = "director_review"
    approval(project, chapter, plan, file_sha256(path))
    row["next"] = "preview"


LIMITS = {"max_syntheses": "syntheses", "gemini_seconds": "gemini_seconds",
          "max_model_calls": "calls", "max_provider_microusd": "microusd"}


def load_task(project, args, metrics):
    key = args.task_id
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid task ID")
    folder = project.output / "auto-production" / key
    path = folder / "contract.json"
    if file_sha256(path) != key:
        raise ValueError("task contract changed")
    contract = read_json(path)
    if args.members or args.listening_seconds is not None or any(getattr(args, k) is not None for k in (*LIMITS, "max_redos")):
        raise ValueError("task scope and ceilings are fixed")
    args.members = [row["chapter_id"] for row in contract["chapters"]]
    args.max_redos = contract["max_redos"]
    for field, name in LIMITS.items():
        setattr(args, field, contract["ceilings"][name])
    metrics.update(task_id=key, ceilings=contract["ceilings"])
    if args.action == "cancel":
        return contract
    ledger = Ledger(project)
    if ledger.path.exists():
        with ledger.db() as db:
            db.execute("BEGIN")
            if db.execute("SELECT 1 FROM approvals WHERE batch=?", (key,)).fetchone():
                terms = ledger.terms(db, key, active=False)
                metrics.update(budget_state=terms["state"], ceilings=terms["caps"],
                               used=ledger._usage(db, key))
                metrics["pending"] = [dict(r) for r in db.execute("""
                    SELECT event,status FROM reservations JOIN events ON id=event
                    WHERE (batch=? OR batch IN (SELECT batch FROM budget_heads WHERE origin=?))
                    AND status IN ('reserved','sending','unknown','auth','deferred')""",
                    (terms["origin"], terms["origin"]))]
    progress = folder / "progress.json"
    if progress.exists():
        state = read_json(progress)
        checksum = state.pop("checkpoint_sha256", None)
        if state["batch_sha256"] != key or checksum != digest(state):
            raise ValueError("task checkpoint changed")
        metrics["progress"] = {name: {k: job[k] for k in ("candidate", "technical_status", "status", "evidence")
                                      if k in job} for name, job in state["chapters"].items()}
    return contract


def route(jobs, technical):
    for job in jobs.values():
        if job.get("technical_status") != "technical_candidate" or job.get("status") != "pass":
            return "technical_review"
    return "technical_sample" if technical else "human_listening"


def flow(project, args, result):
    import auto_produce
    from local_asr import validate_command
    m = result["metrics"]
    mode = "test" if test_mode(project) else "production"
    if (project.root / "sample.json").is_file() and not project.data.get("preproduction", {}).get("required"):
        mode = "pilot"
    m.update(next="inspect", mode=mode)
    if args.source_overrides and not args.source:
        raise ValueError("--source-overrides requires --source")
    if args.source:
        if args.action != "status" or args.members or args.task_id:
            raise ValueError("--source is a standalone read-only preview")
        from source_ingest import split
        args.input, args.destination, args.apply = args.source, "sources", False
        args.chapter_pattern = args.volume_pattern = None
        split(project, args, result)
        m.update(next="review_source" if m["source_exceptions"] or m["number_gaps"] or m["volume_gaps"]
                 else "split-source", mode="source_preview")
        return
    if args.inputs and args.action != "prepare":
        raise ValueError("--inputs requires prepare")
    if args.action in ("resume", "cancel") and not args.task_id:
        raise ValueError("provide --task-id from prepare")
    if args.action == "prepare" and args.task_id:
        raise ValueError("prepare uses an explicit chapter scope")
    if args.approved_batch_sha256 and args.action != "resume":
        raise ValueError("approval is valid only with resume")
    contract = load_task(project, args, m) if args.task_id else None
    if args.action == "cancel":
        import budget_control
        if not all((args.approver, args.reason, args.operation_id)):
            raise ValueError("cancel needs --approver, --reason and --operation-id")
        args.command, args.batch_id = "batch-cancel", args.task_id
        budget_control.operate(project, args, result)
        m["next"] = "confirm_cancel" if result["status"] == "dry_run" else "cancelled"
        return
    if not args.members or args.members != [c["id"] for c in project.data["chapters"] if c["id"] in args.members]:
        raise ValueError("select unique chapters in catalog order")
    if args.action == "resume" and args.approved_batch_sha256 != args.task_id:
        raise ValueError("resume requires matching --approved-batch-sha256")
    if m.get("pending") or m.get("budget_state", "active") != "active":
        m["next"] = "reconcile" if m.get("pending") else "inactive"
        result["status"] = "partial"
        return
    inputs = read_json(local_path(project.root, args.inputs)) if args.inputs else {}
    if not isinstance(inputs, dict) or set(inputs) - set(args.members):
        raise ValueError("inputs outside task scope")
    rows = m["steps"] = {}
    for name in args.members:
        row = rows[name] = dict(next="source_check", evidence={})
        files = inputs.get(name, {})
        if not isinstance(files, dict) or set(files) - {"source", "order", "review", "accept", "plan"}:
            raise ValueError("unexpected stage input")
        try:
            inspect_chapter(project, project.chapter(name), args, files, row)
        except (OSError, ValueError, KeyError) as exc:
            row["reason"] = str(exc)
    m["ready"] = [k for k, row in rows.items() if row["next"] == "preview" and "reason" not in row]
    result["status"] = "dry_run" if args.action == "status" else "partial"
    if m["ready"] != args.members:
        m["next"] = next(r["next"] for r in rows.values() if r["next"] != "preview")
        return
    for field in (*LIMITS, "max_redos"):
        if getattr(args, field) is None:
            setattr(args, field, 0)
    from quality_routes import production_config
    production_config(args)
    asr = json.loads(args.asr_command) if args.asr_command else None
    validate_command(asr)
    progress = m.get("progress", {})
    if (contract and args.action == "status" and set(progress) == set(args.members)
            and all(job.get("status") in ("pass", "review", "fail") for job in progress.values())):
        from revision_control import checked, candidate
        from director_gate import approval
        if file_sha256(project.path) != contract["project_sha256"]:
            raise ValueError("project changed after preparation")
        for spec in contract["chapters"]:
            name = spec["chapter_id"]
            chapter = project.chapter(name)
            path = project.plan_path(chapter)
            if file_sha256(path) != spec["plan_sha256"]:
                raise ValueError("plan changed after preparation")
            checked(project, progress[name]["evidence"])
            plan = read_json(path)
            if approval(project, chapter, plan, spec["plan_sha256"]) != spec["director_approval"]:
                raise ValueError("director approval changed after preparation")
            _, run, *_ = candidate(project, chapter, plan, spec["plan_sha256"], progress[name]["candidate"])
            if run.get("director_approval") != spec["director_approval"]:
                raise ValueError("candidate director approval changed")
        m["next"] = route(progress, mode != "production")
        return
    if contract and digest(asr) != contract["asr_argv_sha256"]:
        m["next"] = "supply_original_asr_command"
        return
    args.read_only_preview = args.action != "prepare"
    m["next"] = "verify_contract"
    current, key, _ = auto_produce.preview(project, args, asr, result)
    if contract and key != args.task_id:
        raise ValueError("production inputs changed, prepare a new contract")
    m.update(ceilings=m.get("ceilings", current["ceilings"]), task_id=key,
             estimated_syntheses=sum(p["to_synthesize"] for p in m["preview"]),
             cached_runs=sum(len(c["requests"]) for c in current["chapters"]) -
                         sum(p["to_synthesize"] for p in m["preview"]))
    if args.action != "resume":
        result["status"] = "dry_run"
        m["next"] = "prepare" if args.action == "status" and not contract else "approve_or_resume"
        if not asr:
            m["next"] = "configure_local_asr"
        elif current.get("listening") and (not m["ceilings"]["gemini_seconds"] or not m["ceilings"]["calls"]):
            m["next"] = "review_budget"
        elif m["estimated_syntheses"] > m["ceilings"]["syntheses"] - m.get("used", {}).get("syntheses", 0):
            m["next"] = "review_budget"
        return
    if not asr:
        raise ValueError("configure local ASR before production")
    if m["ceilings"]["gemini_seconds"] and not current.get("listening"):
        m["next"] = "verify_quota"
        check_quota()
        fee, _remaining, _stamp = provider_quote("gemini")
        if fee > m["ceilings"]["microusd"] or not m["ceilings"]["calls"]:
            raise Paused("Gemini exceeds authorized budget")
    m["next"] = "auto-produce"
    args.read_only_preview = False
    result["status"] = "ok"
    auto_produce.operate(project, None, args, result)
    m["next"] = route(m["chapters"], mode != "production")


def operate(project, args, result):
    token = READ_ONLY.set(args.action == "status")
    try:
        flow(project, args, result)
    finally:
        READ_ONLY.reset(token)
