"""Immutable accepted audio versions and explicit comparative promotion/rollback."""
import json
import shutil
import uuid

from pipeline_contract import (
    atomic_write,
    file_sha256,
    local_path,
    read_json,
    validate_schema,
    write_json,
)
from preproduction import file_ref, relative


def checked(project, reference):
    path = local_path(project.root, reference["path"])
    if file_sha256(path) != reference["sha256"]:
        raise ValueError(f"accepted version artifact changed: {reference['path']}")
    return path


def pointer_path(project, chapter):
    return project.plan_path(chapter).parent / "versions" / "current.json"


def current(project, chapter):
    path = pointer_path(project, chapter)
    return read_json(path)["version"] if path.exists() else None


def version(project, chapter, reference):
    from render_revision import baseline
    document = read_json(checked(project, reference))
    validate_schema(document, "audio-version")
    if document["project_id"] != project.id or document["chapter_id"] != chapter["id"]:
        raise ValueError("accepted version belongs to another project/chapter")
    for key in ("plan", "run", "manifest", "audio", "review", "acceptance"):
        checked(project, document[key])
    baseline(checked(project, document["manifest"]))
    return document


def baseline_for_render(project, chapter, requested=None):
    active = current(project, chapter)
    if requested:
        reference = file_ref(project, local_path(project.root, requested))
        if reference != active:
            raise ValueError("render baseline is not current; explicitly roll back first")
    else:
        reference = active
    document = version(project, chapter, reference) if reference else None
    return reference, document


def candidate(project, chapter, plan, plan_sha, run_dir):
    from production_quality import snapshot
    from render_revision import baseline
    directory, run, binding = snapshot(project, chapter, plan, plan_sha, run_dir)
    path = directory / "manifest.json"
    manifest, _path = baseline(path)
    if manifest["plan_sha256"] != plan_sha or binding["audio"]["sha256"] != manifest["audio_sha256"]:
        raise ValueError("candidate manifest differs from current run/plan/audio")
    if run.get("render_manifest_sha256") != file_sha256(path):
        raise ValueError("candidate run is not bound to the render manifest")
    parent, prior = baseline_for_render(project, chapter)
    expected = {"sha256": prior["manifest"]["sha256"]} if prior else None
    if manifest["baseline"] != expected or run.get("baseline_version") != parent:
        raise ValueError("candidate baseline is stale; render against the current accepted version")
    if prior:
        old_plan = read_json(checked(project, prior["plan"]))
        for key in ("project_id", "chapter_id", "source"):
            if old_plan[key] != plan[key]:
                raise ValueError("candidate source/identity differs from baseline")
    return directory, run, binding, manifest, parent, prior


def acceptance_template(project, chapter, plan, plan_sha, args, result):
    directory, _run, _binding, manifest, parent, _prior = candidate(project, chapter, plan, plan_sha, args.run_dir)
    document = {"baseline": parent, "candidate": file_ref(project, directory / "run.json"),
                "review": "", "reviewer": "", "decision": "pending", "note": "", "comparisons": [],
                "unaffected_verified": False, "neighbor_verified": False}
    for identity in sorted(set(manifest["impact"]["changed_runs"] + manifest["impact"]["removed_runs"] +
                               (manifest["impact"]["postprocess_runs"] if manifest["impact"]["global_remix"] else []))):
        document["comparisons"].append({"run_id": identity, "problem": "", "criterion": "", "result": "pending", "note": "",
                                        "baseline_evidence": [], "candidate_evidence": []})
    path = directory / "comparisons" / f"{uuid.uuid4().hex}.json"
    write_json(path, document)
    result["artifacts"]["acceptance"] = relative(project, path)
    result["metrics"].update(baseline=parent, impact=manifest["impact"])


def accept(project, chapter, plan, plan_sha, args, result):
    from production_quality import covered, validate_review
    directory, run, binding, manifest, parent, prior = candidate(project, chapter, plan, plan_sha, args.run_dir)
    path = local_path(project.root, args.input)
    acceptance_bytes = path.read_bytes()
    value = json.loads(acceptance_bytes)
    validate_schema(value, "revision-acceptance")
    if value["baseline"] != parent or value["candidate"] != file_ref(project, directory / "run.json"):
        raise ValueError("comparison baseline/candidate changed")
    if not value["reviewer"].strip() or not value["note"].strip():
        raise ValueError("promotion requires named reviewer and comparison note")
    if value["decision"] != "approved" or not value["unaffected_verified"] or not value["neighbor_verified"]:
        raise ValueError("candidate must pass comparison, unaffected and neighbor checks before promotion")
    review_path = local_path(project.root, value["review"])
    review_bytes = review_path.read_bytes()
    review = json.loads(review_bytes)
    if validate_review(review, binding, run, plan):
        raise ValueError("candidate must pass full production listening review")
    targets = set(manifest["impact"]["changed_runs"] + manifest["impact"]["removed_runs"] +
                  (manifest["impact"]["postprocess_runs"] if manifest["impact"]["global_remix"] else []))
    comparisons = value["comparisons"]
    if len(comparisons) != len(targets) or {c["run_id"] for c in comparisons} != targets:
        raise ValueError("comparisons must cover every affected/removed run exactly once")
    old_manifest = read_json(checked(project, prior["manifest"])) if prior else None
    old_rows = {r["id"]: r for r in old_manifest["scenes"]} if prior else {}
    new_rows = {r["id"]: r for r in manifest["scenes"]}
    for item in comparisons:
        if item["result"] not in ("improved", "accepted_tradeoff") or any(not item[k].strip() for k in ("problem", "criterion", "note")):
            raise ValueError("each target needs problem, criterion and accepted A/B outcome")
        for field, rows, duration in (("baseline_evidence", old_rows, old_manifest["final_duration"] if prior else 0),
                                      ("candidate_evidence", new_rows, manifest["final_duration"])):
            row = rows.get(item["run_id"])
            if row is None:
                if item[field]:
                    raise ValueError("comparison evidence supplied for an absent run")
                continue
            if not item[field] or not any(0 <= e["start"] < e["end"] <= duration and
                e["end"] > row["start"] and e["start"] < row["start"] + row["duration"] for e in item[field]):
                raise ValueError("A/B evidence must overlap its run in the correct version")
            if any(not 0 <= e["start"] < e["end"] <= duration for e in item[field]):
                raise ValueError("comparison evidence is outside audio duration")
            if field == "candidate_evidence" and any(not covered(review["listened_ranges"], e["start"], e["end"]) for e in item[field]):
                raise ValueError("candidate A/B evidence was not listened to")
    # The renderer's SHA proof, not a checkbox alone, protects unchanged stems.
    if prior and not manifest["impact"]["global_remix"]:
        if any(manifest[k] != old_manifest[k] for k in ("speaker_gain_db", "master_gain_db")):
            raise ValueError("local revision changed baseline gains")
        for identity in manifest["impact"]["reused_runs"]:
            if new_rows[identity]["output_sha256"] != old_rows[identity]["output_sha256"]:
                raise ValueError("unaffected processed audio changed")
    target = project.plan_path(chapter).parent / "versions" / uuid.uuid4().hex
    shutil.copytree(directory, target / "render")
    atomic_write(target / "review.json", review_bytes)
    atomic_write(target / "acceptance.json", acceptance_bytes)
    document = {"schema_version": "1.0", "project_id": project.id, "chapter_id": chapter["id"], "parent": parent,
                "plan": file_ref(project, target / "render" / "plan.json"),
                "run": file_ref(project, target / "render" / "run.json"),
                "manifest": file_ref(project, target / "render" / "manifest.json"),
                "audio": file_ref(project, target / "render" / manifest["audio_file"]),
                "review": file_ref(project, target / "review.json"), "acceptance": file_ref(project, target / "acceptance.json")}
    validate_schema(document, "audio-version")
    if document["plan"]["sha256"] != plan_sha or document["run"]["sha256"] != value["candidate"]["sha256"] or document["audio"]["sha256"] != binding["audio"]["sha256"]:
        raise ValueError("candidate changed during promotion")
    write_json(target / "version.json", document)
    reference = file_ref(project, target / "version.json")
    version(project, chapter, reference)
    # The chapter lock serializes this compare-and-swap with render/promotion.
    if current(project, chapter) != parent:
        raise ValueError("accepted version changed during comparison")
    write_json(pointer_path(project, chapter), {"version": reference})
    result["artifacts"].update(version=reference["path"], audio=document["audio"]["path"])
    result["metrics"].update(accepted=True, version_sha256=reference["sha256"])


def rollback(project, chapter, args, result):
    if not args.note.strip():
        raise ValueError("rollback requires a reason")
    selected = file_ref(project, local_path(project.root, args.version))
    active = current(project, chapter)
    cursor, seen = active, set()
    while cursor and cursor != selected:
        if cursor["sha256"] in seen:
            raise ValueError("version ancestry cycle")
        seen.add(cursor["sha256"])
        cursor = version(project, chapter, cursor)["parent"]
    if cursor is None:
        raise ValueError("rollback target is not an accepted ancestor of current")
    document = version(project, chapter, selected)
    old_plan = checked(project, document["plan"]).read_bytes()
    from audiobook import check
    restored = json.loads(old_plan)
    check(project, chapter, restored)
    project.publish(restored, chapter, force=True)
    # Publish preserves the old exact bytes so accepted plan SHA stays stable.
    atomic_write(project.plan_path(chapter), old_plan)
    event = {"from": active, "to": selected, "note": args.note}
    write_json(pointer_path(project, chapter).parent / "events" / f"{uuid.uuid4().hex}.json", event)
    write_json(pointer_path(project, chapter), {"version": selected})
    result["artifacts"].update(version=selected["path"], audio=document["audio"]["path"],
                               plan=relative(project, project.plan_path(chapter)))
    result["metrics"]["plan_sha256"] = document["plan"]["sha256"]


def operate(project, chapter, plan, plan_sha, args, result):
    if args.command == "revision-template":
        acceptance_template(project, chapter, plan, plan_sha, args, result)
    elif args.command == "revision-accept":
        accept(project, chapter, plan, plan_sha, args, result)
    elif args.command == "revision-rollback":
        rollback(project, chapter, args, result)
    else:
        reference = current(project, chapter)
        if reference:
            document = version(project, chapter, reference)
            result["artifacts"].update(version=reference["path"], audio=document["audio"]["path"])
        result["metrics"].update(current=reference)
