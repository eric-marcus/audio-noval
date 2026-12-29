"""Small disposable production workers, with a separate director review gate."""
import json
import os
import signal
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from context_builder import ContextBuilder, compact, source_chunks
from pilot_production import chapter_range, checked_ref, validate_style
from pipeline_contract import (
    atomic_write,
    file_sha256,
    local_path,
    read_json,
    validate_schema,
    write_json,
)
from preproduction import file_ref, load_chapter, relative


@contextmanager
def exclusive(path):
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("batch/worker is already active")
        yield


def director_packet(project, members, budget, outline=None):
    """More narrative context for the director, never sent to production models."""
    packet = {"role": "director_only", "instruction": "Review story/character continuity and style. Do not produce chapters. Future arcs here must not be forwarded to workers.",
              "materials": [], "references": [], "omitted": 0}
    if outline:
        packet["outline"] = outline
    # Material paths remain available for explicit bounded follow-up. The
    # packet itself, including metadata, has a hard serialized character cap.
    candidates = []
    if outline:
        arc = read_json(checked_ref(project, outline))
        if arc.get("schema_version") == "macro/1":
            from artistic_brief import current
            candidates.append({"kind": "book_direction", **current(project)["macro"]})
        if "interpretation" in arc:
            body = read_json(checked_ref(project, arc["interpretation"]))["body"]
            if arc["schema_version"] == "3.0":
                candidates.append({"kind": "book_direction", "theme": body["theme"],
                                   "narration": body["narration"], "core_roles": arc["core_roles"]})
            positions = {c["id"]: i for i, c in enumerate(project.data["chapters"])}
            first, last = positions[members[0]["id"]], positions[members[-1]["id"]]
            for stage in body["movements"]:
                if positions[stage["from"]] <= last and positions[stage["through"]] >= first:
                    candidates.append({"kind": "director_interpretation", **stage})
    seen_volumes = set()
    for chapter in members:
        volume = chapter.get("volume_id")
        if volume and volume not in seen_volumes:
            seen_volumes.add(volume)
            path = project.output / "preproduction" / "volumes" / f"{volume}.json"
            if path.exists():
                doc = read_json(path)
                candidates.append({"kind": "volume_arc", "volume_id": volume, "summary": doc["summary"]})
        doc, _ref = load_chapter(project, chapter)
        candidates.append({"kind": "chapter", "chapter_id": chapter["id"], "summary": doc["summary"],
                           "beats": [{k: b[k] for k in ("id", "emotion", "tension", "event")} for b in doc["beats"]]})
        for char in doc["characters"]:
            candidates.append({"kind": "character_arc", "chapter_id": chapter["id"],
                               **{k: char[k] for k in ("name", "state_before", "state_after", "relationships", "knowledge")}})
        for thread in doc["threads"]:
            candidates.append({"kind": "thread", "chapter_id": chapter["id"],
                               **{k: thread[k] for k in ("name", "status", "note")}})
        if len(packet["references"]) < 6:
            packet["references"].append(_ref)
            if len(compact(packet)) > budget:
                packet["references"].pop()
    from preproduction import analysis_path, ranges
    ids = {c["id"] for c in members}
    from macro_bible import enabled
    for identity, chapters in ({} if enabled(project) else ranges(project)).items():
        if ids.intersection(c["id"] for c in chapters):
            path = analysis_path(project, "range", identity)
            doc = read_json(path)
            candidates.append({"kind": "range_arc", "range_id": identity, "summary": doc["summary"]})
    # Cover summaries first instead of allowing one chapter's character list
    # to displace the narrative outline of every later chapter.
    candidates.sort(key=lambda c: c["kind"] not in ("director_interpretation", "book_direction",
                                                     "volume_arc", "range_arc", "chapter"))
    packet["omitted"] = len(candidates)
    for item in candidates:
        packet["materials"].append(item)
        if len(compact(packet)) > budget:
            packet["materials"].pop()
        else:
            packet["omitted"] -= 1
    if len(compact(packet)) > budget:
        raise ValueError("director metadata exceeds supervisor character budget")
    return packet


def create(project, args, result):
    if not 1 <= args.chapters_per_worker <= 3 or not 1 <= args.parallel <= 4:
        raise ValueError("workers allow 1..3 chapters per lifetime and parallelism 1..4")
    if not 2000 <= args.worker_input_chars <= 48000 or not 2000 <= args.supervisor_chars <= 16000:
        raise ValueError("worker input budget must be 2000..48000 and director budget 2000..16000 chars")
    if args.chunk_chars <= 0:
        raise ValueError("chunk chars must be positive")
    approval_path = local_path(project.root, args.style_approval)
    approval = read_json(approval_path)
    selection = validate_style(project, approval)
    members = chapter_range(project, args.from_chapter, args.to_chapter)
    if not {c["id"] for c in members}.issubset(selection["chapter_ids"]):
        raise ValueError("batch range lies outside the auditioned style scope")
    batch_id = uuid.uuid4().hex
    folder = project.output / "batches" / batch_id
    builder = ContextBuilder(project, directives=[approval["style"]["direction"]])
    outline = (builder.bible or {}).get("outline")
    if not outline:
        raise ValueError("build and approve a Bible with a director outline before batch creation")
    chapters = []
    for chapter in members:
        chunks = source_chunks(project.source(chapter)[1], args.chunk_chars, chapter.get("source_title_line"))
        prompts = []
        for i, chunk in enumerate(chunks, 1):
            prompt, context = builder.prepare(chapter, chunk["start_line"], chunk["end_line"], i, len(chunks))
            validate_schema(context, "context")
            path = folder / "contexts" / chapter["id"] / f"chunk-{i:03d}.json"
            write_json(path, context)
            prompts.append({"context": file_ref(project, path), "chars": len(prompt), "sha256": context["prompt_sha256"]})
        size = sum(p["chars"] for p in prompts)
        if size > args.worker_input_chars:
            raise ValueError(f"chapter {chapter['id']} exceeds worker lifetime input budget; explicitly adjust the limit")
        chapters.append({"chapter_id": chapter["id"], "volume_id": chapter.get("volume_id"),
                         "input_chars": size, "prompts": prompts})
    jobs, current = [], []
    for chapter in chapters:
        if current and (len(current) >= args.chapters_per_worker or
                        sum(c["input_chars"] for c in current) + chapter["input_chars"] > args.worker_input_chars or
                        chapter["volume_id"] != current[-1]["volume_id"]):
            jobs.append(current)
            current = []
        current.append(chapter)
    if current:
        jobs.append(current)
    from execution_control import limits
    from model_client import route_binding
    spec = {"outline": outline, "text_route": route_binding("auto", None), "ceilings": limits(
                calls=args.max_model_calls, fee=args.max_provider_microusd),
            "schema_version": "1.0", "id": batch_id, "project_id": project.id,
            "style_approval": file_ref(project, approval_path),
            "limits": {"chapters_per_worker": args.chapters_per_worker, "parallel": args.parallel,
                       "worker_input_chars": args.worker_input_chars, "chunk_chars": args.chunk_chars}, "jobs": []}
    for i, members in enumerate(jobs, 1):
        job_id = f"worker-{i:03d}"
        ticket = {"batch_id": batch_id, "job_id": job_id, "chapters": members,
                  "directives": [approval["style"]["direction"]]}
        path = folder / "tickets" / f"{job_id}.json"
        write_json(path, ticket)
        spec["jobs"].append({"id": job_id, "ticket": file_ref(project, path)})
    packet = director_packet(project, chapter_range(project, args.from_chapter, args.to_chapter),
                             args.supervisor_chars, outline)
    atomic_write(folder / "director.json", compact(packet).encode())
    spec["director"] = file_ref(project, folder / "director.json")
    validate_schema(spec, "batch")
    from execution_control import Ledger
    write_json(folder / "batch.json", spec)
    state = {"spec_sha256": file_sha256(folder / "batch.json"),
             "jobs": {job["id"]: {"status": "pending", "attempts": [], "outputs": [], "reviews": []} for job in spec["jobs"]}}
    write_json(folder / "state.json", state)
    Ledger(project).approve(batch_id, spec["ceilings"], spec,
                            scopes=["script/" + builder.bible_sha + "/" + c["chapter_id"] for c in chapters])
    result["artifacts"].update(outline=outline["path"], batch=relative(project, folder / "batch.json"), director=relative(project, folder / "director.json"))
    result["metrics"].update(outline_sha256=outline["sha256"], jobs=len(jobs), chapters=len(chapters), director_chars=len(compact(packet)),
                              max_worker_chapters=max(len(job) for job in jobs),
                              max_worker_input_chars=max(sum(c["input_chars"] for c in job) for job in jobs))


def load(project, value):
    path = local_path(project.root, value)
    if not path.parent.is_relative_to(project.output / "batches") or path.name != "batch.json":
        raise ValueError("batch must be a generated batch.json inside output/batches")
    spec, state = read_json(path), read_json(path.with_name("state.json"))
    validate_schema(spec, "batch")
    if spec["project_id"] != project.id or state["spec_sha256"] != file_sha256(path):
        raise ValueError("batch identity/specification changed")
    validate_style(project, read_json(checked_ref(project, spec["style_approval"])))
    from preproduction import approved_bible
    bible, _ = approved_bible(project)
    if not spec.get("outline") or spec["outline"] != (bible or {}).get("outline"):
        raise ValueError("batch requires the current approved director outline")
    checked_ref(project, spec["director"])
    from execution_control import Ledger
    Ledger(project).verify(spec["id"], spec)
    for job_id, entry in state["jobs"].items():
        review = None
        for review_ref in entry["reviews"]:
            review = read_json(checked_ref(project, review_ref))
            validate_schema(review, "batch-review")
            if review["outline_sha256"] != spec["outline"]["sha256"] or review["job_id"] != job_id:
                raise ValueError("director review is not bound to this outline and job")
        if entry["status"] in ("approved", "withdrawn"):
            expected = {row["chapter_id"]: row["plan"]["sha256"] for row in entry["outputs"]}
            if (not review or review["decision"] != entry["status"] or not expected
                    or expected != reviewed_plans(review)):
                raise ValueError("missing or stale director decision for worker output")
        if entry["status"] in ("approved", "awaiting_supervisor", "withdrawn"):
            for output in entry["outputs"]:
                checked_ref(project, output["plan"])
    return path, spec, state


def reviewed_plans(review):
    return {chapter["chapter_id"]: chapter["plan_sha256"] for chapter in review["chapters"]}


def approval_ref(project, entry):
    """Keep the approval reference stable until the decision or reviewed outputs change."""
    ref = entry["reviews"][-1]
    expected = {output["chapter_id"]: output["plan"]["sha256"] for output in entry["outputs"]}
    for previous in reversed(entry["reviews"][:-1]):
        review = read_json(checked_ref(project, previous))
        if review["decision"] != "approved" or reviewed_plans(review) != expected:
            break
        ref = previous
    return ref


def authorize(project, args, chapter):
    ticket_path = local_path(project.root, args.worker_ticket)
    _batch_path, spec, state = load(project, relative(project, ticket_path.parent.parent / "batch.json"))
    from execution_control import Ledger
    Ledger(project).active(spec["id"])
    ticket = read_json(ticket_path)
    job = next((j for j in spec["jobs"] if j["id"] == ticket["job_id"]), None)
    if job is None or checked_ref(project, job["ticket"]) != ticket_path or ticket["batch_id"] != spec["id"]:
        raise ValueError("worker ticket differs from batch")
    entry = state["jobs"][job["id"]]
    if entry["status"] != "running" or not entry["attempts"] or entry["attempts"][-1]["id"] != args.worker_attempt:
        raise ValueError("worker lifetime has ended or lease is not active; start a fresh worker")
    from model_client import route_binding
    if route_binding(args.engine, args.model) != spec.get("text_route") or spec["text_route"] != state.get("text_route"):
        raise ValueError("worker route differs from batch")
    args.approved_execution_id = spec["id"]
    args.checkpoint_ticket = ticket.get("checkpoint_ticket", args.worker_ticket)
    args.explicit_retry = len(entry["attempts"]) > 1
    dispatched = read_json(checked_ref(project, entry["attempts"][-1]["dispatch"]))
    if dispatched["job_id"] != job["id"] or dispatched["batch_id"] != spec["id"]:
        raise ValueError("worker dispatch identity differs from batch")
    members = dispatched["chapters"]
    if len(members) > spec["limits"]["chapters_per_worker"] or sum(c["input_chars"] for c in members) > spec["limits"]["worker_input_chars"]:
        raise ValueError("worker lifetime budget exceeded")
    member = next((c for c in members if c["chapter_id"] == chapter["id"]), None)
    if member is None or args.chunk_chars != spec["limits"]["chunk_chars"]:
        raise ValueError("chapter/chunk size is outside this worker ticket")
    return {"directives": dispatched["directives"], "corrections": dispatched["corrections"], "prompts": member["prompts"],
            "mode": member.get("mode", "generate"), "base_plan": member.get("base_plan"), "windows": member.get("windows", []),
            "provenance": {"batch_id": spec["id"], "job_id": job["id"], "attempt_id": args.worker_attempt,
                           "style_approval": spec["style_approval"]}}


def verify_prompts(project, authorized, prepared):
    if [p[1]["prompt_sha256"] for p in prepared] != [p["sha256"] for p in authorized["prompts"]]:
        raise ValueError("worker prompt changed after director dispatch; create a new batch")
    for prompt in authorized["prompts"]:
        checked_ref(project, prompt["context"])


def prepare_dispatch(project, folder, spec, job, entry, attempt):
    """Budget corrections before starting any model or worker process."""
    ticket = read_json(checked_ref(project, job["ticket"]))
    corrections = []
    if entry["reviews"]:
        review = read_json(checked_ref(project, entry["reviews"][-1]))
        if review["decision"] == "needs_changes":
            corrections = review.get("corrections", [])
    baseline = ContextBuilder(project, directives=ticket["directives"])
    revised = ContextBuilder(project, directives=ticket["directives"], window_directives=corrections)
    members = []
    for member in ticket["chapters"]:
        chapter = project.chapter(member["chapter_id"])
        prompts = []
        if entry.get("rework") or entry["status"] == "needs_changes":
            from plan_rework import prompt_for, windows
            bases = entry["rework_bases"] if entry.get("rework") else entry["outputs"]
            ref = next(r["plan"] for r in bases if r["chapter_id"] == chapter["id"])
            base = read_json(checked_ref(project, ref))
            local_corrections = [c for c in corrections if c["chapter_id"] == chapter["id"]]
            selected = windows(project, chapter, base, local_corrections, member["prompts"])
            for index, window in enumerate(selected, 1):
                prompt, packet = prompt_for(project, chapter, base, ref["sha256"], window, ticket["directives"])
                path = folder / "attempts" / attempt / chapter["id"] / f"patch-{index:03d}.json"
                write_json(path, packet)
                prompts.append({"context": file_ref(project, path), "chars": len(prompt), "sha256": packet["prompt_sha256"]})
            members.append({**member, "mode": "rework" if selected else "reuse", "base_plan": ref,
                            "windows": selected, "prompts": prompts, "input_chars": sum(p["chars"] for p in prompts)})
            continue
        for index, original in enumerate(member["prompts"], 1):
            context = read_json(checked_ref(project, original["context"]))
            lo, hi = context["source"]["start_line"], context["source"]["end_line"]
            if baseline.prepare(chapter, lo, hi, index, len(member["prompts"]))[1]["prompt_sha256"] != original["sha256"]:
                raise ValueError("worker prompt changed after director dispatch; create a new batch")
            prompt, packet = revised.prepare(chapter, lo, hi, index, len(member["prompts"]))
            path = folder / "attempts" / attempt / chapter["id"] / f"chunk-{index:03d}.json"
            write_json(path, packet)
            prompts.append({"context": file_ref(project, path), "chars": len(prompt), "sha256": packet["prompt_sha256"]})
        members.append({**member, "prompts": prompts, "input_chars": sum(p["chars"] for p in prompts)})
    if sum(c["input_chars"] for c in members) > spec["limits"]["worker_input_chars"]:
        raise ValueError("director corrections exceed worker lifetime input budget")
    dispatch = {**ticket, "chapters": members, "corrections": corrections}
    path = folder / "attempts" / attempt / "dispatch.json"
    write_json(path, dispatch)
    return file_ref(project, path)


def worker_main(project, args):
    """One OS process per ticket/attempt; each model request is also stateless."""
    path, spec, _state = load(project, args.batch)
    from execution_control import Ledger
    Ledger(project).active(spec["id"])
    job = next(j for j in spec["jobs"] if j["id"] == args.job)
    ticket_path = checked_ref(project, job["ticket"])
    ticket = read_json(checked_ref(project, _state["jobs"][args.job]["attempts"][-1]["dispatch"]))
    outputs, errors = [], []
    with exclusive(path.parent / "locks" / f"{args.job}.lock"):
        for member in ticket["chapters"]:
            chapter = project.chapter(member["chapter_id"])
            authorize(project, SimpleNamespace(worker_ticket=relative(project, ticket_path),
                      worker_attempt=args.attempt, engine=args.engine, model=args.model,
                      chunk_chars=spec["limits"]["chunk_chars"]), chapter)
            plan_path = project.plan_path(chapter)
            # A fresh process may recover an already finished chapter from a
            # crashed attempt, but cannot adopt unrelated existing production.
            if member.get("mode") == "reuse":
                if file_sha256(plan_path) != member["base_plan"]["sha256"]:
                    raise ValueError("unaffected chapter changed after review")
                outputs.append({"chapter_id": chapter["id"], "plan": file_ref(project, plan_path)})
                continue
            if plan_path.exists() and (not args.redo or (read_json(plan_path).get("rework_parent_sha256") == member.get("base_plan", {}).get("sha256")
                                                        and read_json(plan_path).get("production", {}).get("batch_id") == spec["id"])):
                from audiobook import check
                plan = read_json(plan_path)
                provenance = plan.get("production", {})
                if provenance.get("batch_id") != spec["id"] or provenance.get("job_id") != args.job:
                    errors.append(f"existing plan outside this batch: {chapter['id']}")
                    break
                check(project, chapter, plan)
                outputs.append({"chapter_id": chapter["id"], "plan": file_ref(project, plan_path)})
                continue
            command = [sys.executable, str(PathHere / "audiobook.py"), "generate", "--project", str(project.path),
                       "--chapter", chapter["id"], "--worker-ticket", relative(project, ticket_path),
                       "--worker-attempt", args.attempt, "--chunk-chars", str(spec["limits"]["chunk_chars"]),
                       "--engine", args.engine, "--timeout", str(args.timeout)]
            if args.model:
                command += ["--model", args.model]
            if args.redo:
                command += ["--force"]
            proc = subprocess.run(command, text=True, capture_output=True, check=False,
                                  timeout=max(60, len(member["prompts"]) * args.timeout * 3 + 60))
            if proc.stderr:
                print(proc.stderr[-3000:], file=sys.stderr)
            try:
                receipt = json.loads(proc.stdout)
            except ValueError:
                errors.append(f"invalid worker result for {chapter['id']}")
                break
            if proc.returncode:
                errors.extend(receipt["errors"])
                break
            outputs.append({"chapter_id": chapter["id"], "plan": file_ref(project, plan_path)})
    return {"job_id": args.job, "attempt_id": args.attempt, "retired": True, "outputs": outputs, "errors": errors}


def run(project, args, result):
    from execution_control import Ledger, Paused, check_quota, digest
    from model_client import route_binding
    path = local_path(project.root, args.batch)
    if not path.parent.is_relative_to(project.output / "batches"):
        raise ValueError("invalid batch location")
    with exclusive(path.parent / "dispatch.lock"):
        path, spec, state = load(project, args.batch)
        Ledger(project).active(spec["id"])
        if any(entry.get("partial") for entry in state["jobs"].values()):
            raise Paused("migrate the unfinished chapters of the partially approved worker")
        # An interrupted coordinator can be retried only once its old worker
        # no longer holds the job lock. Reuse of its attempt/session is forbidden.
        blocked = [k for k, j in state["jobs"].items()
                   if j["status"] in ("running", "failed", "needs_changes", "awaiting_supervisor", "withdrawn")]
        withdrawn = [k for k in blocked if state["jobs"][k]["status"] == "withdrawn"]
        if withdrawn:
            raise ValueError("director approval withdrawn; submit batch-review before the next wave: " + ", ".join(withdrawn))
        if blocked and not args.retry:
            raise ValueError("director review or explicit --retry required before the next wave: " + ", ".join(blocked))
        ready = [j for j in spec["jobs"] if state["jobs"][j["id"]]["status"] in
                 (("failed", "needs_changes", "running") if args.retry else ("pending",))]
        ready = ready[:spec["limits"]["parallel"]]
        if not ready:
            result["metrics"].update(started=0, complete=all(j["status"] == "approved" for j in state["jobs"].values()))
            return
        if args.dry_run:
            for job in ready:
                prepare_dispatch(project, path.parent, spec, job, state["jobs"][job["id"]], "preview-" + uuid.uuid4().hex)
            result["status"] = "dry_run"
            result["metrics"].update(started=0, next_jobs=[j["id"] for j in ready], process_policy="fresh process, no session reuse")
            result["artifacts"]["director"] = spec["director"]["path"]
            return
        if args.timeout <= 0:
            raise ValueError("timeout must be positive")
        binding = route_binding(args.engine, args.model)
        if binding != spec.get("text_route") or state.setdefault("text_route", binding) != binding:
            raise Paused("batch route changed or legacy batch needs new approval")
        args.engine, args.model = binding[:2]
        check_quota()
        ledger = Ledger(project)
        for job in ready:
            if len(state["jobs"][job["id"]]["attempts"]) >= 3:
                raise Paused("worker retry limit reached; unresolved " + job["id"])
        children = []
        try:
            for job in ready:
                entry = state["jobs"][job["id"]]
                with exclusive(path.parent / "locks" / f"{job['id']}.lock"):
                    redo = entry.get("rework", False) or entry["status"] == "needs_changes"
                    entry["rework"] = redo
                    if entry["status"] == "needs_changes":
                        entry["rework_bases"] = []
                        for output in entry["outputs"]:
                            previous = checked_ref(project, output["plan"])
                            snapshot_path = path.parent / "rework-bases" / uuid.uuid4().hex / previous.name
                            atomic_write(snapshot_path, previous.read_bytes())
                            entry["rework_bases"].append({"chapter_id": output["chapter_id"], "plan": file_ref(project, snapshot_path)})
                    attempt = uuid.uuid4().hex
                    dispatch = prepare_dispatch(project, path.parent, spec, job, entry, attempt)
                    task = digest(read_json(checked_ref(project, job["ticket"]))["chapters"])
                    event = ledger.reserve("worker", spec["id"], task, target=job["id"], budget=3,
                                           purpose="rework" if redo else "generate")
                    entry.update(status="running")
                    entry["attempts"].append({"id": attempt, "retired": False, "dispatch": dispatch})
                    write_json(path.with_name("state.json"), state)
                    command = [sys.executable, str(PathHere / "batch_worker.py"), "--project", str(project.path),
                               "--batch", args.batch, "--job", job["id"], "--attempt", attempt,
                               "--engine", args.engine, "--timeout", str(args.timeout)]
                    if args.model:
                        command += ["--model", args.model]
                    if redo:
                        command += ["--redo"]
                    # The per-job lock is released before the worker starts its
                    # own work; the attempt lease is already persisted.
                proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                        start_new_session=True)
                children.append((job, proc, attempt, event))
            for job, proc, attempt, event in children:
                stdout, stderr = proc.communicate()
                entry = state["jobs"][job["id"]]
                try:
                    report = json.loads(stdout)
                    if report["attempt_id"] != attempt or report["job_id"] != job["id"] or not report["retired"]:
                        raise ValueError("worker returned wrong lifetime identity")
                except (ValueError, KeyError):
                    report = {"outputs": [], "errors": ["worker exited without valid retirement report"]}
                if proc.returncode and not report["errors"]:
                    report["errors"].append("worker process failed")
                expected = read_json(checked_ref(project, job["ticket"]))["chapters"]
                if (not report["errors"] and
                        [o["chapter_id"] for o in report["outputs"]] != [c["chapter_id"] for c in expected]):
                    report["errors"].append("worker did not return every assigned chapter in order")
                for output in report["outputs"]:
                    chapter = project.chapter(output["chapter_id"])
                    if file_ref(project, project.plan_path(chapter)) != output["plan"]:
                        report["errors"].append("worker output hash/path differs from current plan")
                ledger.finish(event, len(report["outputs"]), status="failed" if report["errors"] else "ok")
                entry["outputs"] = report["outputs"]
                entry["status"] = "failed" if report["errors"] else "awaiting_supervisor"
                if not report["errors"]:
                    entry["rework"] = False
                entry["attempts"][-1].update(retired=True, exit_code=proc.returncode, errors=report["errors"])
                write_json(path.parent / "reports" / f"{attempt}.json", report)
                if stderr:
                    (path.parent / "reports" / f"{attempt}.log").write_text(stderr, encoding="utf-8")
                write_json(path.with_name("state.json"), state)
        finally:
            for _job, proc, _attempt, _event in children:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
        result["artifacts"].update(state=relative(project, path.with_name("state.json")), director=spec["director"]["path"])
        result["metrics"].update(started=len(children), awaiting_supervisor=[k for k, j in state["jobs"].items() if j["status"] == "awaiting_supervisor"])
        failed = [k for k, j in state["jobs"].items() if j["status"] == "failed"]
        if failed:
            result["status"] = "partial"
            result["errors"].append("worker failures: " + ", ".join(failed))


def review(project, args, result):
    from audiobook import check
    path, spec, state = load(project, args.batch)
    incoming = read_json(local_path(project.root, args.input))
    validate_schema(incoming, "batch-review")
    if incoming.get("outline_sha256") != spec["outline"]["sha256"]:
        raise ValueError("director review must bind the current outline SHA")
    entry = state["jobs"].get(incoming["job_id"])
    decision = incoming["decision"]
    allowed = ("approved",) if decision == "withdrawn" else ("awaiting_supervisor", "approved", "withdrawn", "needs_changes")
    # Review the published prefix without marking the unproduced suffix as done.
    if entry and entry["status"] == "failed" and entry["outputs"] and decision == "approved":
        job = next(j for j in spec["jobs"] if j["id"] == incoming["job_id"])
        members = read_json(checked_ref(project, job["ticket"]))["chapters"]
        completed = [o["chapter_id"] for o in entry["outputs"]]
        if (len(completed) < len(members) and not entry.get("rework")
                and completed == [c["chapter_id"] for c in members[:len(completed)]]):
            entry["partial"] = True
            allowed += ("failed",)
    if entry is None or entry["status"] not in allowed:
        raise ValueError("job status does not allow this director decision")
    if not incoming["reviewer"].strip() or not incoming["note"].strip():
        raise ValueError("director review needs a named reviewer and continuity/style note")
    if len(incoming["chapters"]) != len(entry["outputs"]) or {c["chapter_id"] for c in incoming["chapters"]} != {c["chapter_id"] for c in entry["outputs"]}:
        raise ValueError("director review must cover every chapter in this worker output")
    for item in entry["outputs"]:
        chapter = project.chapter(item["chapter_id"])
        current = project.plan_path(chapter)
        if file_ref(project, current) != item["plan"]:
            raise ValueError("director must review the exact worker output version")
        check(project, chapter, read_json(current))
        comment = next(c for c in incoming["chapters"] if c["chapter_id"] == chapter["id"])
        if decision == "approved":
            from performance_design import check_review
            check_review(read_json(current), comment)
        if comment["plan_sha256"] != item["plan"]["sha256"] or not comment["note"].strip():
            raise ValueError("director chapter note/hash does not match worker output")
    assigned = {item["chapter_id"] for item in entry["outputs"]}
    if decision == "needs_changes" and not incoming.get("corrections"):
        raise ValueError("rework requires explicit bounded corrections, not a request to regenerate chapters")
    if decision == "withdrawn" and incoming.get("corrections"):
        raise ValueError("use needs_changes to submit bounded corrections")
    for correction in incoming.get("corrections", []):
        if correction["chapter_id"] not in assigned or not correction["text"].strip():
            raise ValueError("director correction is outside this worker's chapters")
        lines = project.source(project.chapter(correction["chapter_id"]))[1].splitlines()
        if not 1 <= correction["start_line"] <= correction["end_line"] <= len(lines):
            raise ValueError("director correction source range is invalid")
    destination = path.parent / "director-reviews" / f"{uuid.uuid4().hex}.json"
    write_json(destination, incoming)
    if decision == "needs_changes":
        job = next(j for j in spec["jobs"] if j["id"] == incoming["job_id"])
        # Reject ambiguous targets or oversized patches while the job can still
        # receive corrected director feedback, before changing its state.
        preview = {**entry, "status": "needs_changes", "rework": False,
                   "reviews": [*entry["reviews"], file_ref(project, destination)]}
        prepare_dispatch(project, path.parent, spec, job, preview, "review-preview-" + uuid.uuid4().hex)
    entry["reviews"].append(file_ref(project, destination))
    entry["status"] = decision
    write_json(path.with_name("state.json"), state)
    result["artifacts"]["director_review"] = relative(project, destination)
    result["metrics"].update(job_id=incoming["job_id"], decision=decision,
                             outline_sha256=spec["outline"]["sha256"])


def operate(project, args, result):
    {"batch-create": create, "batch-run": run, "batch-review": review}[args.command](project, args, result)


PathHere = Path(__file__).resolve().parent
