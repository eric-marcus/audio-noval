"""Offline impact reports and immutable, source-bound reading decisions."""
from datetime import datetime, timezone

from pipeline_contract import file_sha256, read_json, write_json


def projection_hashes(memory, index):
    from director_reading import memory_digest

    return {"memory_sha256": memory_digest(memory), "thread_sha256": memory_digest(index)}


def old_hashes(doc):
    return {key: doc[key] for key in ("memory_sha256", "thread_sha256") if key in doc}


def binding(project, chapter, doc, current):
    from preproduction import analysis_path

    return {"project_id": project.id, "chapter_id": chapter["id"],
            "analysis_sha256": file_sha256(analysis_path(project, "chapter", chapter["id"])),
            "before": old_hashes(doc), "after": {key: current[key] for key in old_hashes(doc)}}


def decision_path(project, identity):
    from execution_control import digest
    from preproduction import directory

    return directory(project) / "memory-acceptances" / (digest(identity) + ".json")


def accepted(project, chapter, doc, memory, index):
    from execution_control import digest

    identity = binding(project, chapter, doc, projection_hashes(memory, index))
    path = decision_path(project, identity)
    if not path.is_file():
        return False
    record = read_json(path)
    review = record["review"]
    if (record["checksum"] != digest(review) or review["binding"] != identity
            or not review["reviewer"].strip()):
        raise ValueError("memory acceptance receipt changed")
    return True


def differences(project, doc, memory, index):
    from director_synthesis import checked

    before = old_hashes(doc)
    current = projection_hashes(memory, index)
    fields = []
    if "memory_sha256" in before and before["memory_sha256"] != current["memory_sha256"]:
        old = None
        if "memory_snapshot" in doc:
            try:
                snapshot = checked(project, doc["memory_snapshot"])
                if projection_hashes(snapshot["memory"], snapshot["thread_index"])["memory_sha256"] == before["memory_sha256"]:
                    old = snapshot["memory"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if old is None:
            fields.append("memory (old fields unavailable)")
        else:
            def projected_fields(rows):
                by_field = {}
                for row in rows:
                    for key, value in row.items():
                        by_field.setdefault(key, []).append([row["chapter"], row.get("name"), value])
                return by_field
            before_fields = projected_fields(old)
            after_fields = projected_fields(memory)
            fields.extend("memory." + key for key in sorted(before_fields.keys() | after_fields.keys())
                          if before_fields.get(key) != after_fields.get(key))
            if not fields:
                fields.append("memory.order")
    if "thread_sha256" in before and before["thread_sha256"] != current["thread_sha256"]:
        fields.append("thread_index")
    return fields


def report(project, args, result):
    from director_reading import prior_chapters, project_memory, reviewed_changes
    from director_synthesis import store
    from director_threads import thread_index
    from execution_control import digest
    from preproduction import analysis_path, load_chapter, sources, text_chunks

    target = project.chapter(args.chapter) if args.chapter else None
    members = project.data["chapters"]
    if target:
        members = [*prior_chapters(project, target), target]
    elif project.data.get("workflow", {}).get("mode") == "test":
        allowed = set(project.data["workflow"]["chapter_ids"])
        members = [member for member in members if member["id"] in allowed]
    history, rows, damaged = [], [], []
    outstanding = []
    for chapter in members:
        key = chapter["id"]
        path = analysis_path(project, "chapter", key)
        if not path.is_file():
            continue
        source = project.source(chapter)[1]
        estimated = len(text_chunks(source, args.chunk_chars))
        raw = read_json(path)
        if raw["sources"] != sources(project, [chapter]):
            rows.append({"chapter_id": key, "status": "source_changed", "estimated_calls": estimated})
            damaged.append(key)
            outstanding.append(key)
            continue
        doc, ref = load_chapter(project, chapter, check_memory=False)
        if old_hashes(doc):
            if damaged:
                rows.append({"chapter_id": key, "status": "blocked_by_source_changes",
                             "earlier_chapters": damaged[:], "estimated_calls": None})
            else:
                memory, _ = project_memory(project, chapter, history)
                index, _ = thread_index(project.id, history, source)
                fields = differences(project, doc, memory, index)
                evidence = reviewed_changes(project, chapter, doc, history)
                if evidence:
                    rows.append({"chapter_id": key, "status": "reconcile_required",
                                 "changed_fields": fields + evidence, "estimated_calls": estimated})
                    outstanding.append(key)
                elif fields:
                    done = accepted(project, chapter, doc, memory, index)
                    item = {"chapter_id": key, "status": "accepted" if done else "memory_changed",
                            "changed_fields": fields, "estimated_calls": 0 if done else estimated}
                    if not done:
                        if outstanding:
                            item["earlier_chapters"] = outstanding[:]
                        else:
                            item["decision_sha256"] = digest(binding(project, chapter, doc, projection_hashes(memory, index)))
                        outstanding.append(key)
                    rows.append(item)
        elif doc.get("memory_inputs"):
            current_refs = {ref["path"]: ref for _, _, ref in history}
            if any(current_refs.get(ref["path"]) != ref for ref in doc["memory_inputs"]):
                rows.append({"chapter_id": key, "status": "legacy_memory_changed",
                             "changed_fields": ["memory (old projection unavailable)"],
                             "estimated_calls": estimated})
                outstanding.append(key)
        history.append((chapter, doc, ref))
    if target:
        rows = [row for row in rows if row["chapter_id"] == target["id"]]
    payload = {"project_id": project.id, "chapters": rows, "chunk_chars": args.chunk_chars}
    result["artifacts"]["memory_impact"] = store(project, "memory-impacts", payload)["path"]
    result["metrics"].update(affected_chapters=len(rows),
                             estimated_calls=sum(row["estimated_calls"] or 0 for row in rows),
                             unknown_estimates=sum(row["estimated_calls"] is None for row in rows))


def accept(project, chapter, args, result):
    from director_reading import memory_snapshot, checked_history, prior_chapters, reviewed_changes
    from execution_control import digest
    from preproduction import load_chapter, relative

    reviewer = (args.memory_reviewer or "").strip()
    if not reviewer or not args.memory_decision_sha256:
        raise ValueError("accepting stale memory requires a reviewer and decision SHA from --memory-impact")
    # Check the current manuscript and every earlier dependency before authorizing.
    doc, _ = load_chapter(project, chapter, check_memory=False)
    if "semantic_review" in doc:
        history, _ = checked_history(project, prior_chapters(project, chapter), require_all=True)
        if reviewed_changes(project, chapter, doc, history.values()):
            raise ValueError("reviewed evidence changed; reconcile again")
    memory, _, _, index, _, _ = memory_snapshot(project, chapter)
    fields = differences(project, doc, memory, index)
    if not fields:
        raise ValueError("no verifiable stale projected memory to accept")
    identity = binding(project, chapter, doc, projection_hashes(memory, index))
    if digest(identity) != args.memory_decision_sha256:
        raise ValueError("memory decision changed; run --memory-impact again")
    path = decision_path(project, identity)
    if not accepted(project, chapter, doc, memory, index):
        review = {"binding": identity, "reviewer": reviewer, "changed_fields": fields,
                  "accepted_at": datetime.now(timezone.utc).isoformat()}
        write_json(path, {"review": review, "checksum": digest(review)})
    result["artifacts"]["memory_acceptance"] = relative(project, path)
    result["metrics"].update(memory_accepted=True, estimated_calls=0)
