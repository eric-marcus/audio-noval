"""Read-only lookup over accepted chapter shards. History never supplies cast IDs."""
from context_builder import compact, matches
from director_threads import thread_identity


def episodes(project_id, chapter, doc):
    for thread in doc["threads"]:
        yield {"kind": "thread", "key": thread_identity(project_id, thread),
               "terms": [thread["name"], *thread.get("triggers", [])],
               "state": thread["status"], "chapter": chapter,
               "certainty": thread.get("certainty", "unspecified"), "source": thread["evidence"][0]}
    for char in doc["characters"]:
        yield {"kind": "character", "key": char["name"], "terms": [char["name"], *char["aliases"]],
               "state": char["state_after"][:100], "relationships": char["relationships"][:3],
               "chapter": chapter, "source": char["evidence"][-1]}
    for beat in doc["beats"]:
        yield {"kind": "event", "key": beat["id"], "state": beat["event"][:120],
               "chapter": chapter, "source": beat["evidence"][0]}


def retrieve(project, history, text, metrics, *, anchors=(), limit=1800):
    from director_synthesis import checked

    if (not isinstance(anchors, (list, tuple)) or len(anchors) > 4 or
            any(not isinstance(t, str) or not 2 <= len(t.strip()) <= 32 or t not in text for t in anchors)):
        raise ValueError("recall anchors must be short literal terms from this chapter")
    groups = {}
    for chapter, doc, ref in history:
        if "semantic_review" in doc:
            receipt = checked(project, doc["semantic_review"])
            rows = checked(project, receipt["episodes"])
        else:
            rows = episodes(project.id, chapter["id"], doc)
        for row in rows:
            if row["kind"] == "event":
                hits = tuple(t for t in anchors if matches(t, row["source"]["quote"]))
                if not hits:
                    continue
                group = ("event", hits)
            else:
                group = (row["kind"], row["key"])
            groups.setdefault(group, []).append(dict(row, analysis_sha256=ref["sha256"]))
    selected, candidates = [], []
    for rows in groups.values():
        if rows[0]["kind"] != "event" and not any(
                matches(term, text) for row in rows for term in row["terms"] if len(term) >= 2):
            continue
        changes = [b for a, b in zip(rows, rows[1:-1]) if
                   a.get("relationships") != b.get("relationships") or a["state"] != b["state"]]
        candidates.append([rows[0], rows[-1], *reversed(changes)])
    candidates.sort(key=lambda rows: (rows[0]["kind"] != "event", rows[0]["kind"] != "thread"))
    for rank in range(3):
        for rows in candidates:
            if rank >= len(rows):
                continue
            item = rows[rank]
            if item not in selected and len(compact([*selected, item])) <= limit:
                selected.append(item)
    metrics.update(recall_candidates=len(candidates), recall_items=len(selected),
                   recall_chars=len(compact(selected)))
    return selected
