"""Stable thread identities and limited, source-backed analysis input."""
from pipeline_contract import sha256


def thread_identity(project_id, thread):
    """Old analyses with the same name still share a book-scoped identity."""
    return thread.get("thread_id") or "t-" + sha256(f"legacy\0{project_id}\0{thread['name']}".encode())[:20]


def unique_open_name(name, candidates):
    keys = [key for key, thread in candidates if thread["name"] == name]
    return keys[0] if len(keys) == 1 else None


def assign_thread_ids(project_id, chapter_id, threads, *, unresolved=None, metrics=None, strict=False):
    active = {key: item[2] for key, item in (unresolved or {}).items()}
    # Anchor a new identity to its first cited line, not model wording.
    slots, result = {}, []
    metrics = metrics if metrics is not None else {}
    for thread in threads:
        row = dict(thread)
        identity = row.get("identity")
        if identity == "new" and ("thread_id" in row or row["status"] == "resolved"):
            raise ValueError("new thread cannot reuse or resolve an existing ID")
        if "thread_id" in row and row["thread_id"] not in active:
            raise ValueError("thread_id is no longer active")
        if "thread_id" not in row:
            matches = [k for k, old in active.items() if old["name"] == row["name"]]
            continuing = identity == "continue" or (
                identity is None and row["status"] in ("developing", "resolved"))
            if identity is None and row["status"] == "uncertain" and matches:
                # Legacy rows can establish continuity with a shared literal anchor.
                continuing = len(matches) == 1 and any(
                    term in ref["quote"] for term in active[matches[0]].get("triggers", [])
                    for ref in row["evidence"])
                if not continuing and strict and len(matches) == 1:
                    # Propose the link only in the independently reviewed path.
                    continuing = True
                    metrics["thread_review_required"] = metrics.get("thread_review_required", 0) + 1
                if not continuing:
                    raise ValueError("ambiguous uncertain thread: specify new or continue with evidence")
            if matches and not continuing:
                metrics["same_name_plants"] = metrics.get("same_name_plants", 0) + 1
            if continuing and len(matches) == 1:
                row["thread_id"] = matches[0]
                metrics["thread_reused"] = metrics.get("thread_reused", 0) + 1
            else:
                if continuing:
                    reason = "ambiguous" if matches else "unlinked"
                    metrics[reason] = metrics.get(reason, 0) + 1
                    if strict or identity == "continue":
                        raise ValueError(f"{reason} continuation: review thread identity")
                line = min(ref["start_line"] for ref in row["evidence"])
                slot = slots.get(line, 0)
                slots[line] = slot + 1
                key = f"chapter\0{project_id}\0{chapter_id}\0{line}\0{slot}"
                row["thread_id"] = "t-" + sha256(key.encode())[:20]
        key = row["thread_id"]
        if row["status"] == "resolved":
            active.pop(key, None)
        else:
            active[key] = row
        result.append(row)
    return result


def validate_returned_ids(threads, offered):
    for thread in threads:
        if "thread_id" in thread and thread["thread_id"] not in offered:
            raise ValueError("thread_id was not supplied in this chapter's open thread index")


def open_threads(project_id, history):
    active = {}
    for i, (member, doc, ref) in enumerate(history):
        for thread in sorted(doc["threads"], key=lambda row: max(r["end_line"] for r in row["evidence"])):
            key = thread_identity(project_id, thread)
            if thread["status"] == "resolved":
                if key not in active:
                    key = unique_open_name(thread["name"], ((k, item[2]) for k, item in active.items()))
                active.pop(key, None)
            else:
                previous = active.pop(key, None)
                first = previous[0] if previous else (i, thread["evidence"][0]["start_line"])
                active[key] = (first, member["id"], thread, ref)
    return active


def index_from_open_threads(unresolved, text):
    from collections import deque
    from context_builder import compact, matches

    def relevance(key):
        thread = unresolved[key][2]
        return 2 * int(matches(thread["name"], text)) + sum(matches(term, text) for term in thread.get("triggers", []))

    oldest = sorted(unresolved, key=lambda key: unresolved[key][0])
    recent = list(reversed(unresolved))
    topical = [key for key in sorted(recent, key=lambda key: -relevance(key)) if relevance(key)]
    queues = [deque(keys) for keys in (topical, oldest, recent)]
    index, refs, considered = [], {}, set()
    while any(queues):
        for queue in queues:
            while queue and queue[0] in considered:
                queue.popleft()
            if not queue:
                continue
            key = queue.popleft()
            considered.add(key)
            _, chapter, thread, ref = unresolved[key]
            row = {"thread_id": key, "name": thread["name"][:50], "note": thread["note"][:65]}
            if len(compact([*index, row])) <= 600:
                index.append(row)
                refs[chapter] = ref
    return index, list(refs.values())


def thread_index(project_id, history, text):
    return index_from_open_threads(open_threads(project_id, history), text)


def thread_catalog(project_id, chapters):
    catalog = {}
    for chapter, document in chapters.items():
        for thread in document["threads"]:
            key = thread_identity(project_id, thread)
            catalog.setdefault(key, []).append({"chapter_id": chapter, "name": thread["name"],
                                                "status": thread["status"], "evidence": thread["evidence"]})
    return catalog


def validate_merges(merges, catalog):
    if not (merges.keys() | set(merges.values())) <= catalog.keys():
        raise ValueError("thread_merges must use IDs in this draft's thread catalog")
    if merges.keys() & set(merges.values()):
        raise ValueError("thread_merges cannot contain self-links, chains or cycles; use the final target ID")
