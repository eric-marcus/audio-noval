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
            # Only three ranks fit the recall policy. Retain the latest interior
            # change, even if the term that matched came from a discarded row.
            item = dict(row, analysis_sha256=ref["sha256"])
            state = groups.setdefault(group, {"first": item, "last": None, "matched": False})
            if not state["matched"]:
                state["matched"] = row["kind"] == "event" or any(
                    matches(term, text) for term in row["terms"] if len(term) >= 2)
            previous = state["last"]
            if state.get("changed"):
                state["middle"] = previous
            state["changed"] = previous is not None and (
                previous.get("relationships") != row.get("relationships") or previous["state"] != row["state"])
            state["last"] = item
    selected = []
    candidates = [[state[k] for k in ("first", "last", "middle") if k in state]
                  for state in groups.values() if state["matched"]]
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
