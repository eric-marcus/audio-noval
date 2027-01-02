"""Stage a successor without granting it execution rights until the ledger commits."""
import json

from execution_control import Paused, digest
from pipeline_contract import file_sha256, read_json, sha256, validate_schema, write_json
from preproduction import relative


def json_sha(value):
    return sha256((json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def script(project, change, old):
    from model_client import route_binding
    from pilot_production import checked_ref
    from production_batch import load
    source = change["request"]["batch"]
    path = project.output / "batches" / source / "batch.json"
    _, _, state = load(project, relative(project, path))
    route = route_binding("auto", None)
    key = digest([change, route])[:32]
    folder = project.output / "batches" / key
    successor = {**old, "id": key, "text_route": route, "ceilings": change["ceilings"], "jobs": []}
    entries, files, scopes = {}, {}, []
    by_chapter = {s.rsplit("/", 1)[1]: s for s in change["scopes"]}
    for job in old["jobs"]:
        identity = job["id"]
        entry = state["jobs"][identity]
        status = entry["status"]
        if status in ("running", "awaiting_supervisor", "withdrawn") or (
                status == "failed" and entry["outputs"]):
            raise Paused("retire the worker and review outstanding outputs first: " + identity)
        ticket = read_json(checked_ref(project, job["ticket"]))
        finished = {o["chapter_id"] for o in entry["outputs"]} if status == "approved" else set()
        members = [c for c in ticket["chapters"] if c["chapter_id"] not in finished]
        if not members:
            continue
        if status not in ("pending", "failed", "approved", "needs_changes"):
            raise ValueError("unrecognized migration job state")
        if entry.get("rework") or status == "needs_changes":
            review = read_json(checked_ref(project, entry["reviews"][-1]))
            corrected = {c["chapter_id"] for c in review["corrections"]}
            if any(c["chapter_id"] not in corrected for c in members):
                raise Paused("finish mixed reuse/rework on the original worker before migration")
            for row in entry.get("rework_bases") or entry["outputs"]:
                base = checked_ref(project, row["plan"])
                if file_sha256(project.plan_path(project.chapter(row["chapter_id"]))) != file_sha256(base):
                    raise Paused("review the changed rework base before migration")
        elif any(project.plan_path(project.chapter(c["chapter_id"])).exists() for c in members):
            raise Paused("recover existing worker output before migrating unfinished chapters")
        scopes.extend(by_chapter[m["chapter_id"]] for m in members)
        new_ticket = {**ticket, "batch_id": key, "chapters": members}
        # Prompt hash, route and source still gate any resumed chapter chunk.
        if route == old["text_route"]:
            new_ticket["checkpoint_ticket"] = ticket.get("checkpoint_ticket", job["ticket"]["path"])
        ticket_path = folder / "tickets" / (identity + ".json")
        files[ticket_path] = new_ticket
        successor["jobs"].append({"id": identity, "ticket": {
            "path": relative(project, ticket_path), "sha256": json_sha(new_ticket)}})
        entries[identity] = dict(entry)
        if status == "approved":
            entries[identity].pop("partial", None)
            entries[identity].update(status="failed", outputs=[], reviews=[], rework=False)
    if not scopes:
        raise ValueError("no unfinished script chapters")
    validate_schema(successor, "batch")
    files[folder / "batch.json"] = successor
    new_state = {"spec_sha256": json_sha(successor), "jobs": entries, "text_route": route}
    files[folder / "state.json"] = new_state
    change["migration"] = {"batch": key, "route": route, "scopes": sorted(scopes),
                           "contract": relative(project, folder / "batch.json"),
                           "snapshot_sha256": digest(new_state)}

    def publish():
        for path, document in files.items():
            write_json(path, document)

    return key, successor, publish


def render(project, change, old, key):
    from director_gate import approval
    from revision_control import checked
    folder = project.output / "auto-production" / key
    path = folder / "contract.json"
    target = read_json(path)
    if file_sha256(path) != key or json_sha(target) != key:
        raise ValueError("invalid auto-production preview SHA")
    if target.get("listening") != old.get("listening"):
        raise ValueError("cannot transfer listening decisions across different review settings")
    if target.get("observe_extra_takes", False) != old.get("observe_extra_takes", False):
        raise ValueError("migration cannot change alternate listening authorization")
    if (target.get("extra_take_percent", 0) != old.get("extra_take_percent", 0)
            or target.get("max_extra_takes", 0) > old.get("max_extra_takes", 0)):
        raise ValueError("migration cannot change the extra take percentage or increase its cap")
    old_specs = {row["chapter_id"]: row for row in old["chapters"]}
    progress = path.parent.parent / change["request"]["batch"] / "progress.json"
    jobs = {}
    if progress.exists():
        data = read_json(progress)
        if data.pop("checkpoint_sha256", None) != digest(data) or data["batch_sha256"] != change["request"]["batch"]:
            raise ValueError("invalid production checkpoint")
        jobs = data["chapters"]
    scopes, resume, carry = [], {}, {}
    for row in target["chapters"]:
        name = row["chapter_id"]
        chapter = project.chapter(name)
        plan = project.plan_path(chapter)
        scope = "render/" + name + "/" + row["plan_sha256"]
        if scope not in change["scopes"] or file_sha256(plan) != row["plan_sha256"]:
            raise ValueError("migration requires an existing, unchanged plan scope")
        if approval(project, chapter, read_json(plan), row["plan_sha256"]) != row["director_approval"]:
            raise ValueError("stale target director approval")
        scopes.append(scope)
        job = jobs.get(name)
        if not job:
            continue
        if old_specs[name] == row:
            if any(old[k] != target[k] for k in ("config_sha256", "asr_argv_sha256", "asr_adapter",
                                                  "voice_qc", "gemini_model", "policy", "project_sha256")):
                raise Paused("checkpoint settings changed, review prior outputs first")
            for attempt in job["attempts"]:
                checked(project, attempt["run"])
                if "report" in attempt:
                    checked(project, attempt["report"])
            resume[name] = job
        else:
            # Revoked proof cannot authorize an old run. Carry attempted repairs,
            # while allowing the new approval to assemble from the asset cache.
            extras = job.get("prior_extra_takes", 0) + len(job.get("extra_takes", {}))
            count = job.get("prior_redos", 0) + sum(bool(a["redo"]) for a in job["attempts"])
            resume[name] = {"attempts": [], "best": None, "prior_redos": count}
            if extras:
                resume[name]["prior_extra_takes"] = extras
            carry[name] = count
    if not scopes or len(scopes) != len(set(scopes)):
        raise ValueError("invalid target render scope")
    if set(scopes) != set(change["scopes"]):
        raise ValueError("preview the same render chapters to preserve all assignments")
    if target["max_redos"] > old["max_redos"]:
        raise ValueError("migration cannot increase the retry policy")
    new_state = {"batch_sha256": key, "syntheses_reserved": 0, "gemini_seconds_reserved": 0,
                 "chapters": resume}
    change["migration"] = {"batch": key, "route": target.get("route") or ["s3-pro-free", target["gemini_model"]],
                           "scopes": scopes, "contract": relative(project, path),
                           "resumed": sorted(set(resume) - set(carry)), "prior_redos": carry,
                           "snapshot_sha256": digest(new_state)}

    def publish():
        write_json(folder / "progress.json", {**new_state, "checkpoint_sha256": digest(new_state)})

    return key, target, publish


def prepare(project, change, old):
    scopes = change["scopes"]
    key = change["request"]["target"]
    if scopes and scopes[0].startswith("script/") and key is None:
        return script(project, change, old)
    if not key:
        raise ValueError("provide the reviewed successor preview SHA with --to")
    if scopes and scopes[0].startswith("render/"):
        return render(project, change, old, key)
    if scopes != ["director"]:
        raise ValueError("unsupported migration scope or target")
    path = project.output / "preproduction" / "director-budgets" / (key + ".json")
    target = read_json(path)
    if digest(target) != key or target["project_id"] != project.id:
        raise ValueError("invalid director preview SHA")
    change["migration"] = {"batch": key, "route": target["route"], "scopes": scopes,
                           "contract": relative(project, path)}
    return key, target, lambda: None
