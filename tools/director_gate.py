"""Director approval shared by the project renderer and automatic production."""
from datetime import datetime, timezone
from pathlib import Path

from execution_control import Ledger
from pilot_production import checked_ref, render_signature, validate_selection
from pipeline_contract import Project, file_sha256, local_path, read_json, validate_schema, write_json
from preproduction import approved_bible, file_ref, relative
from source_ingest import guard, test_mode


def book_direction(project):
    bible, key = approved_bible(project)
    if not bible or "outline" not in bible:
        raise ValueError("formal render requires an approved Final Bible and director outline")
    outline = read_json(checked_ref(project, bible["outline"]))
    if bible.get("basis") == "macro":
        return {"bible_sha256": key, "outline": bible["outline"], "outline_review": bible["outline"]}
    if outline["schema_version"] != "3.0":
        raise ValueError("run build-bible and outline-review before formal rendering")
    return {"bible_sha256": key, "outline": bible["outline"], "outline_review": outline["interpretation"]}


def pilot_direction(project, chapter, plan_sha):
    path = project.root / "sample.json"
    manifest = read_json(path)
    ref = Path(manifest["project"]["path"])
    if ref.is_absolute() or ".." in ref.parts or len(ref.parts) > len(project.path.parents):
        raise ValueError("invalid pilot project path")
    root = project.path.parents[len(ref.parts) - 1]
    parent = Project(local_path(root, manifest["parent_project"]))
    selection_path = checked_ref(parent, manifest["selection"])
    if (not selection_path.is_relative_to(parent.output / "pilots")
            or project.root.parent != selection_path.parent / "samples"
            or checked_ref(parent, manifest["project"]) != project.path
            or checked_ref(parent, manifest["plan"]) != project.plan_path(chapter)
            or manifest["plan"]["sha256"] != plan_sha or chapter["id"] != "sample"):
        raise ValueError("pilot scope or plan changed")
    selection = read_json(selection_path)
    validate_selection(parent, selection)
    sample = next((s for s in selection["samples"] if s["id"] == manifest["sample_id"]), None)
    if not sample or render_signature(project) != selection["render_sha256"]:
        raise ValueError("pilot selection or render settings changed")
    from context_builder import ContextBuilder
    excerpt = ContextBuilder(parent).source_window(parent.chapter(sample["chapter_id"]),
                                                   sample["start_line"], sample["end_line"])[2]
    if project.source(chapter)[1] != excerpt or project.data["rules"][-1] != manifest["style"]["direction"]:
        raise ValueError("pilot source or style changed")
    return {**book_direction(parent), "pilot_sha256": file_sha256(path)}


def binding(project, chapter, plan, plan_sha):
    direction = (pilot_direction(project, chapter, plan_sha)
                 if (project.root / "sample.json").is_file() and not project.data.get("preproduction", {}).get("required")
                 else book_direction(project))
    if "pilot_sha256" not in direction and plan.get("bible_sha256") != direction["bible_sha256"]:
        raise ValueError("director plan Bible mismatch")
    scope = "script/" + direction["bible_sha256"] + "/" + chapter["id"]
    with Ledger(project).db() as db:
        row = db.execute("SELECT batch FROM assignments WHERE scope=?", (scope,)).fetchone()
    owner = row[0] if row else None
    if owner != plan.get("production", {}).get("batch_id"):
        raise ValueError("script batch assignment mismatch, use the assigned batch and batch-review")
    return {**direction, "project_id": project.id, "chapter_id": chapter["id"],
            "plan_sha256": plan_sha, "source_sha256": plan["source"]["sha256"],
            "render_sha256": render_signature(project)}


def pointer(project, chapter, plan_sha):
    return project.plan_path(chapter).parent / "director-reviews" / (plan_sha + ".json")


def standalone_approval(project, path, bound, plan=None):
    ref = read_json(path)
    document = read_json(checked_ref(project, ref))
    review = read_json(checked_ref(project, document["review"]))
    validate_schema(review, "review")
    if plan is not None:
        from performance_design import check_review
        check_review(plan, review)
    if (document["binding"] != bound or not document["note"].strip() or not review["reviewer"].strip()
            or review["decision"] != "approved" or any(i["status"] == "open" for i in review["issues"])
            or any(review[k] != bound[k] for k in ("project_id", "chapter_id", "plan_sha256"))):
        raise ValueError("director review missing, withdrawn or stale")
    return ref


def record(project, chapter, plan, plan_sha, review_path, note):
    if test_mode(project) or "production" in plan:
        raise ValueError("standalone director review requires a non-batch production plan or pilot")
    review = read_json(review_path)
    if review["decision"] == "approved":
        from performance_design import check_review
        check_review(plan, review)
    if not review["reviewer"].strip() or not note.strip():
        raise ValueError("director review requires a named reviewer and --note")
    value = {"binding": binding(project, chapter, plan, plan_sha), "review": file_ref(project, review_path),
             "note": note, "reviewed_at": datetime.now(timezone.utc).isoformat()}
    destination = review_path.with_suffix(".director.json")
    write_json(destination, value)
    path = pointer(project, chapter, plan_sha)
    if review["decision"] == "approved" and path.is_file():
        # Existing runs and execution contracts bind the original approval reference.
        try:
            standalone_approval(project, path, value["binding"], plan)
        except (KeyError, OSError, TypeError, ValueError):
            pass
        else:
            return destination
    write_json(path, file_ref(project, destination))
    return destination


def approval(project, chapter, plan, plan_sha):
    guard(project, chapter, "render")
    if test_mode(project):
        if plan.get("workflow") != project.data["workflow"]:
            raise ValueError("invalid technical test scope")
        return None
    bound = binding(project, chapter, plan, plan_sha)
    origin = plan.get("production")
    if origin:
        from production_batch import approval_ref, load
        batch = origin["batch_id"]
        _, spec, state = load(project, relative(project, project.output / "batches" / batch / "batch.json"))
        entry = state["jobs"].get(origin["job_id"])
        expected = {"path": relative(project, project.plan_path(chapter)), "sha256": plan_sha}
        if (spec["id"] != batch or spec["style_approval"] != origin["style_approval"]
                or not entry or entry["status"] != "approved" or not any(
                    out["chapter_id"] == chapter["id"] and out["plan"] == expected for out in entry["outputs"])):
            raise ValueError("batch chapter requires director review of this plan first")
        ref = approval_ref(project, entry)
        from performance_design import check_review
        review = read_json(checked_ref(project, ref))
        comment = next((c for c in review["chapters"] if c["chapter_id"] == chapter["id"]
                        and c["plan_sha256"] == plan_sha), None)
        if not comment or review["decision"] != "approved":
            raise ValueError("batch review does not cover this script")
        check_review(plan, comment)
        return {**bound, "review": ref}
    path = pointer(project, chapter, plan_sha)
    if not path.is_file():
        raise ValueError("director approval required, use review --director --note for this plan SHA")
    return {**bound, "review": standalone_approval(project, path, bound, plan)}


def verify_run(project, chapter, plan, plan_sha, run, *, pilot=False):
    expected = approval(project, chapter, plan, plan_sha)
    if not expected or ("pilot_sha256" in expected) != pilot or run.get("director_approval") != expected:
        raise ValueError("run lacks matching director approval for this production scope")
