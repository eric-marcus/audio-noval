"""Stable thread identities and limited, source-backed analysis input."""
from pipeline_contract import sha256


def thread_identity(project_id, thread):
    """Old analyses with the same name still share a book-scoped identity."""
    return thread.get("thread_id") or "t-" + sha256(f"legacy\0{project_id}\0{thread['name']}".encode())[:20]


def assign_thread_ids(project_id, chapter_id, threads):
    # Anchor a new identity to its first cited line, not model wording.
    slots, new_by_name, result = {}, {}, []
    for thread in threads:
        row = dict(thread)
        if "thread_id" not in row:
            name = row["name"]
            if name not in new_by_name:
                line = min(ref["start_line"] for ref in row["evidence"])
                slot = slots.get(line, 0)
                slots[line] = slot + 1
                key = f"chapter\0{project_id}\0{chapter_id}\0{line}\0{slot}"
                new_by_name[name] = "t-" + sha256(key.encode())[:20]
            row["thread_id"] = new_by_name[name]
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
                active.pop(key, None)
            else:
                first = active[key][0] if key in active else (i, thread["evidence"][0]["start_line"])
                active[key] = (first, member["id"], thread, ref)
    return active


def thread_index(project_id, history, text):
    from context_builder import compact, matches

    unresolved = open_threads(project_id, history)
    oldest = sorted(unresolved, key=lambda key: unresolved[key][0])
    topical = sorted(oldest, key=lambda key: not matches(unresolved[key][2]["name"], text))
    index, refs, selected = [], {}, set()
    for key in [*oldest[:2], *topical]:
        if key in selected:
            continue
        _, chapter, thread, ref = unresolved[key]
        row = {"thread_id": key, "name": thread["name"][:50], "note": thread["note"][:65]}
        if len(compact([*index, row])) <= 600:
            index.append(row)
            refs[chapter] = ref
            selected.add(key)
    return index, list(refs.values())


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
