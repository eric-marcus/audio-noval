"""Offline director disposition of scene-level evidence. Cannot approve audio or spend."""
from pipeline_contract import file_sha256, local_path, read_json, write_json
from preproduction import file_ref, relative

ROUTES = {"keep", "rewrite", "retime", "retake", "recast", "defer"}


def validate(report, rows):
    targets = {r["scene_id"]: r for r in report["codex_review"].get("intent_reviews", [])}
    if (not targets or not isinstance(rows, list) or len(rows) != len(targets)
            or any(not isinstance(r, dict) or set(r) != {"scene", "route", "reason", "moment"}
                   or not isinstance(r["scene"], str) for r in rows)
            or {r["scene"] for r in rows} != targets.keys()):
        raise ValueError("review all intent scenes exactly once")
    for row in rows:
        item = targets[row["scene"]]
        route = row["route"]
        if (not isinstance(route, str) or route not in ROUTES
                or not isinstance(row["reason"], str) or not row["reason"].strip()):
            raise ValueError("each route needs a nonblank director reason")
        if route == "defer":
            if row["moment"] is not None:
                raise ValueError("deferred scenes need a null moment")
            continue
        moments = item.get("observed", {}).get("moments", [])
        if (item["evidence_status"] != "observed" or report["technical_status"] != "technical_candidate"
                or type(row["moment"]) is not int or not 1 <= row["moment"] <= len(moments)):
            raise ValueError("cite a valid 1-based blind observation moment or defer")


def record(project, chapter, directory, args, result):
    from machine_quality import current_binding
    if args.asr_command or args.gemini_seconds or args.full_review_audio_sha256:
        raise ValueError("recording a Codex review is offline only")
    source = local_path(project.root, args.codex_review)
    doc = read_json(source)
    if (not isinstance(doc, dict) or set(doc) != {"reviewer", "report", "scenes"}
            or not isinstance(doc["reviewer"], str) or not doc["reviewer"].strip()
            or not isinstance(doc["report"], dict) or set(doc["report"]) != {"path", "sha256"}):
        raise ValueError("provide reviewer, report reference and scenes")
    ref = doc["report"]
    path = local_path(project.root, ref["path"])
    if path.parent != directory / "machine-reviews" or file_sha256(path) != ref["sha256"]:
        raise ValueError("machine report does not match this run or SHA")
    report = read_json(path)
    if any(report.get(k) != v for k, v in current_binding(project, chapter, directory).items()):
        raise ValueError("machine review is stale for this audio")
    validate(report, doc["scenes"])
    destination = directory / "director-listening" / (file_sha256(source) + ".json")
    write_json(destination, doc)
    result["artifacts"]["codex_review"] = relative(project, destination)
    unresolved = [r["scene"] for r in doc["scenes"] if r["route"] != "keep"]
    result["metrics"].update(requests=0, artistic_status="pending", unresolved=unresolved,
                             review_sha256=file_ref(project, destination)["sha256"])
    if unresolved:
        result["status"] = "partial"
