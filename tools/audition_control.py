"""SHA-bound, run-local audition sets and explicit selection promotion."""
import hashlib
import json
import uuid
from pathlib import Path

from pipeline_contract import file_sha256, local_path, read_json, sha256, validate_schema, write_json
from preproduction import relative


def candidate_set(project, chapter, plan, plan_sha, args, result):
    from production_quality import snapshot
    target = args.target_run
    records = []
    ids = set()
    for directory_ref in args.candidate_run_dir:
        directory, run, binding = snapshot(project, chapter, plan, plan_sha, directory_ref)
        matches = [row for row in run["runs"] if row["id"] == target]
        if len(matches) != 1:
            raise ValueError(f"candidate run does not contain target {target}")
        row = matches[0]
        if row["status"] != "ok" or not row.get("output") or not row.get("output_sha256"):
            raise ValueError("audition candidates must have a successful target run with SHA-bound audio")
        audio_path = (directory / row["output"]).resolve()
        if not audio_path.is_relative_to(directory.resolve()) or not audio_path.is_file() or file_sha256(audio_path) != row["output_sha256"]:
            raise ValueError("candidate run audio is missing or its SHA changed")
        candidate_id = args.candidate_id[len(records)] if args.candidate_id else f"candidate-{len(records) + 1}"
        if candidate_id in ids:
            raise ValueError("candidate IDs must be unique")
        ids.add(candidate_id)
        records.append({"id": candidate_id, "run_sha256": binding["run_sha256"],
                        "audio": {"path": relative(project, audio_path), "sha256": row["output_sha256"]},
                        "take": row["take"], "run_id": target, "start": row["start"], "duration": row["duration"]})
    if len(records) < 2:
        raise ValueError("an audition set requires at least two candidates")
    if args.candidate_id and len(args.candidate_id) != len(records):
        raise ValueError("provide exactly one candidate ID per candidate run")
    if len({record["audio"]["sha256"] for record in records}) != len(records):
        raise ValueError("audition candidates must contain distinct target-run audio")
    document = {"schema_version": "1.0", "project_id": project.id, "chapter_id": chapter["id"],
                "plan_sha256": plan_sha, "target_run": target, "candidates": records}
    validate_schema(document, "audition-candidates")
    path = project.plan_path(chapter).parent / "auditions" / f"candidates-{uuid.uuid4().hex}.json"
    write_json(path, document)
    result["artifacts"]["candidate_set"] = relative(project, path)
    result["metrics"].update(target_run=target, candidate_count=len(records), candidate_set_sha256=file_sha256(path))


def compare(project, args, result):
    path = local_path(project.root, args.candidate_set)
    raw = path.read_bytes()
    pool = json.loads(raw)
    validate_schema(pool, "audition-candidates")
    if (pool["project_id"], pool["chapter_id"]) != (project.id, args.chapter):
        raise ValueError("candidate set belongs to another project/chapter")
    if args.target_run != pool["target_run"]:
        raise ValueError("comparison target differs from immutable candidate set")
    if args.left == args.right:
        raise ValueError("pairwise comparison requires distinct candidates")
    if not args.acting_goal.strip() or not args.reviewer.strip():
        raise ValueError("pairwise decision requires a named reviewer and acting goal")
    records = {candidate["id"]: candidate for candidate in pool["candidates"]}
    if args.left not in records or args.right not in records:
        raise ValueError("comparison candidate is not in candidate set")
    compared = []
    for candidate_id in (args.left, args.right):
        record = records[candidate_id]
        audio = local_path(project.root, record["audio"]["path"])
        if file_sha256(audio) != record["audio"]["sha256"]:
            raise ValueError("candidate audio SHA changed after candidate-set creation")
        run_path = audio.parent.parent / "run.json"
        if file_sha256(run_path) != record["run_sha256"]:
            raise ValueError("candidate run SHA changed after candidate-set creation")
        start = args.left_start if candidate_id == args.left else args.right_start
        end = args.left_end if candidate_id == args.left else args.right_end
        if not 0 <= start < end <= record["duration"]:
            raise ValueError("pairwise listening evidence must be timed within candidate audio")
        compared.append({"id": candidate_id, "run_sha256": record["run_sha256"],
                         "audio_sha256": record["audio"]["sha256"], "evidence": [{"start": start, "end": end}]})
    decision = {"schema_version": "1.0", "candidate_set": relative(project, path),
                "candidate_set_sha256": sha256(raw), "target_run": pool["target_run"],
                "acting_goal": args.acting_goal, "reviewer": args.reviewer,
                "decision": args.chosen, "candidates": compared}
    validate_schema(decision, "audition-decision")
    if args.chosen not in (args.left, args.right):
        raise ValueError("chosen candidate must be one of the compared pair")
    decision_path = path.parent / f"decision-{uuid.uuid4().hex}.json"
    write_json(decision_path, decision)
    result["artifacts"]["decision"] = relative(project, decision_path)
    result["metrics"].update(target_run=pool["target_run"], chosen=args.chosen,
                              candidate_set_sha256=decision["candidate_set_sha256"])


def selected_takes(project, chapter, plan_sha, run_ids):
    directory = project.plan_path(chapter).parent / "auditions" / "selections"
    selections = []
    for run_id in run_ids:
        selection_key = hashlib.sha256(run_id.encode()).hexdigest()[:20]
        path = directory / f"{selection_key}.json"
        if not path.exists():
            continue
        receipt = read_json(path)
        if receipt["plan_sha256"] != plan_sha:
            raise ValueError(f"audition selection for {run_id} is stale; re-evaluate against the current plan")
        audio = local_path(project.root, receipt["audio"]["path"])
        if file_sha256(audio) != receipt["audio"]["sha256"]:
            raise ValueError(f"audition selection audio changed for {run_id}")
        selections.append(f"{run_id}={receipt['take']}")
    return selections


def promote(project, args, result):
    decision_path = local_path(project.root, args.decision)
    decision = read_json(decision_path)
    validate_schema(decision, "audition-decision")
    set_path = local_path(project.root, decision["candidate_set"])
    raw = set_path.read_bytes()
    pool = json.loads(raw)
    validate_schema(pool, "audition-candidates")
    if sha256(raw) != decision["candidate_set_sha256"]:
        raise ValueError("candidate set changed after pairwise decision")
    if decision["target_run"] != args.target_run or pool["target_run"] != args.target_run:
        raise ValueError("promotion target differs from evaluated target")
    choices = {c["id"]: c for c in pool["candidates"]}
    if decision["decision"] not in choices:
        raise ValueError("decision did not select a candidate in this set")
    selected = choices[decision["decision"]]
    binding = next((c for c in decision["candidates"] if c["id"] == selected["id"]), None)
    if not binding or binding["run_sha256"] != selected["run_sha256"] or binding["audio_sha256"] != selected["audio"]["sha256"]:
        raise ValueError("chosen candidate is not the SHA-bound candidate evaluated")
    audio = local_path(project.root, selected["audio"]["path"])
    if file_sha256(audio) != selected["audio"]["sha256"]:
        raise ValueError("chosen candidate audio changed after comparison")
    run_path = audio.parent.parent / "run.json"
    if file_sha256(run_path) != selected["run_sha256"]:
        raise ValueError("chosen candidate run changed after comparison")
    selection_key = hashlib.sha256(args.target_run.encode()).hexdigest()[:20]
    target = project.plan_path(project.chapter(args.chapter)).parent / "auditions" / "selections" / f"{selection_key}.json"
    receipt = {"schema_version": "1.0", "project_id": project.id, "chapter_id": args.chapter,
               "target_run": args.target_run, "plan_sha256": pool["plan_sha256"], "candidate_set": decision["candidate_set"],
               "candidate_set_sha256": decision["candidate_set_sha256"], "decision": relative(project, decision_path),
               "decision_sha256": file_sha256(decision_path), "selected_candidate": selected["id"],
               "take": selected["take"], "run_sha256": selected["run_sha256"], "audio": selected["audio"]}
    write_json(target, receipt)
    result["artifacts"]["selection"] = relative(project, target)
    result["metrics"].update(target_run=args.target_run, selected_candidate=selected["id"],
                              selected_audio_sha256=selected["audio"]["sha256"])
