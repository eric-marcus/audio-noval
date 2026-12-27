"""Director-only evidence timelines. Keep the full arcs out of worker prompts."""
from collections import Counter, defaultdict

from context_builder import compact
from director_outline import anchor, snapshot_order
from pipeline_contract import atomic_write, local_path, read_json, sha256, validate_schema
from preproduction import directory, file_ref


def _publish(project, document):
    validate_schema(document, "director-profiles")
    data = compact(document).encode()
    path = directory(project) / "director-profiles" / (sha256(data) + ".json")
    atomic_write(path, data)
    return file_ref(project, path)


def _evidence(item):
    return sorted(item["evidence"], key=lambda ref: (ref["start_line"], ref["end_line"]))


def _voice_arc(stages):
    """Use the most observed description, breaking ties by first appearance."""
    baseline = Counter(stage["voice_profile"] for stage in stages).most_common(1)[0][0]
    previous = stages[0]["voice_profile"]
    for stage in stages:
        stage["voice_change"] = previous != stage["voice_profile"]
        previous = stage["voice_profile"]
    return baseline


def build_profiles(project, chapters, inputs):
    characters = defaultdict(list)
    threads = defaultdict(list)
    for chapter_id, doc in chapters.items():
        for row in sorted(doc["characters"], key=snapshot_order):
            characters[row["name"]].append({
                "chapter_id": chapter_id, "as_of_line": row.get("as_of_line"),
                "before": row["state_before"], "after": row["state_after"],
                "voice_profile": row["voice_profile"], "traits": row["traits"],
                **({"portrait": row["portrait"]} if "portrait" in row else {}),
                "knowledge": row["knowledge"], "relationships": row["relationships"],
                "evidence": _evidence(row),
            })
        for row in sorted(doc["threads"], key=anchor):
            threads[row["name"]].append({
                "chapter_id": chapter_id, "status": row["status"], "note": row["note"],
                "evidence": _evidence(row),
            })
    index = {"schema_version": "1.0", "project_id": project.id, "role": "director_only",
             "inputs_sha256": sha256(compact(inputs).encode()), "characters": {}, "threads": {}}
    for name, stages in characters.items():
        index["characters"][name] = _publish(project, {
            "name": name, "baseline": _voice_arc(stages), "stages": stages,
        })
    for name, history in threads.items():
        index["threads"][name] = _publish(project, {"name": name, "history": history})
    return _publish(project, index)


def _checked_path(project, ref):
    path = local_path(project.root, ref["path"])
    if not path.is_file() or file_ref(project, path) != ref:
        raise ValueError("director profile changed or missing")
    return path


def _index(project, ref):
    index = read_json(_checked_path(project, ref))
    validate_schema(index, "director-profiles")
    if index.get("project_id") != project.id:
        raise ValueError("director profiles belong to another project")
    return index


def _load_profile(project, ref, name, field):
    profile = read_json(_checked_path(project, ref))
    validate_schema(profile, "director-profiles")
    if profile.get("name") != name or field not in profile:
        raise ValueError("director profile does not match the index")
    return profile


def validate_profiles(project, ref, inputs, *, full=False):
    index = _index(project, ref)
    if index["inputs_sha256"] != sha256(compact(inputs).encode()):
        raise ValueError("stale director profiles")
    # Walk the full manifest at approval. Local tasks only load the shards they use.
    if full:
        for group, field in (("characters", "stages"), ("threads", "history")):
            for name, item in index[group].items():
                _load_profile(project, item, name, field)


def _sample(stages, limit):
    """Keep the endpoints, then favor changes spread across the timeline."""
    if len(stages) <= limit:
        return stages
    if limit == 1:
        return stages[:1]
    selected = {0, len(stages) - 1}
    while len(selected) < limit:
        def priority(index):
            stage = stages[index]
            changed = stage["before"] != stage["after"] or stage["after"] != stages[index - 1]["after"]
            distance = min(abs(index - chosen) for chosen in selected)
            return stage["voice_change"], changed, distance

        selected.add(max((i for i in range(len(stages)) if i not in selected), key=priority))
    return [stages[i] for i in sorted(selected)]


def sample_profiles(project, ref, names, limit=3):
    """Load only the requested director cards, merging approved aliases in book order."""
    if limit < 1:
        raise ValueError("director samples require a positive limit")
    index = _index(project, ref)
    wanted = set(names)
    grouped = defaultdict(list)
    for name, item in index["characters"].items():
        role = project.aliases.get(name, name)
        if role not in wanted:
            continue
        profile = _load_profile(project, item, name, "stages")
        grouped[role].extend(profile["stages"])
    order = {chapter["id"]: i for i, chapter in enumerate(project.data["chapters"])}
    result = {}
    for role, stages in grouped.items():
        stages.sort(key=lambda s: (order[s["chapter_id"]], s["as_of_line"] or float("inf"), anchor(s)))
        baseline = _voice_arc(stages)
        result[role] = {"baseline": baseline, "stages": [
            {**stage, "evidence": stage["evidence"][0]} for stage in _sample(stages, limit)
        ]}
    return result
