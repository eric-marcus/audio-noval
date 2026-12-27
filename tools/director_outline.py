"""Compile a bounded, evidence-linked book arc and director-only references."""
from collections import Counter, defaultdict

from context_builder import compact
from pipeline_contract import atomic_write, local_path, read_json, sha256, validate_schema
from preproduction import directory, file_ref

LIMIT = 10_000
MAX_MOVEMENTS = 10


def anchor(item):
    refs = item["evidence"]
    return [refs[0]["chapter_id"], min(ref["start_line"] for ref in refs),
            max(ref["end_line"] for ref in refs)]


def snapshot_order(item):
    # Legacy chapter-wide states represent the completed chapter, as in ContextBuilder.
    return item.get("as_of_line", float("inf")), *anchor(item)[1:]


def beat_order(item):
    return (*anchor(item)[1:], item["id"])


def beat(item, width=150):
    return {"at": anchor(item), "event": item["event"][:width],
            "emotion": item["emotion"][:min(width, 60)], "tension": item["tension"]}


def emotion_group(item):
    return item.get("emotion_class", item["emotion"])


def stage_boundaries(docs):
    """Rank actual transitions. Spread equally strong cuts across the remaining arc."""
    candidates = {}
    for i in range(1, len(docs)):
        previous_beats = docs[i - 1][1]
        previous = previous_beats[-1]
        _, beats, threads = docs[i]
        opening = beats[0]
        peak_change = max(b["tension"] for b in beats) - max(b["tension"] for b in previous_beats)
        change = max(abs(opening["tension"] - previous["tension"]), abs(peak_change))
        payoff = any(thread["status"] == "resolved" for thread in threads)
        shift = emotion_group(opening) != emotion_group(previous)
        if "intensity" in opening and "intensity" in previous:
            shift = shift or abs(opening["intensity"] - previous["intensity"]) >= 2
        if change or payoff or shift:
            candidates[i] = (change, payoff, shift)
    selected = []
    while candidates and len(selected) < MAX_MOVEMENTS - 1:
        edges = [0, *selected, len(docs)]
        index = max(candidates, key=lambda i: (candidates[i], min(abs(i - edge) for edge in edges)))
        selected.append(index)
        del candidates[index]
    return selected


def movements(docs, cuts):
    edges = [0, *sorted(cuts), len(docs)]
    stages = []
    for start, stop in zip(edges, edges[1:]):
        events = [b for _, beats, _ in docs[start:stop] for b in beats]
        strongest = max(events, key=lambda b: b["tension"])
        group = Counter(map(emotion_group, events)).most_common(1)[0][0]
        dominant = Counter(b["emotion"] for b in events if emotion_group(b) == group).most_common(1)[0][0]
        stages.append({"from": docs[start][0], "through": docs[stop - 1][0],
                       "tension_range": [min(b["tension"] for b in events), strongest["tension"]],
                       "dominant": dominant[:32], "turn": beat(strongest, 72),
                       "entry": beat(events[0], 30), "exit": beat(events[-1], 30)})
    return stages


def direction(chinese, opening, peak, ending, low):
    start, high, close = (b["emotion"][:40] for b in (opening, peak, ending))
    if low["tension"] == peak["tension"]:
        if chinese:
            return f"张力持平。开场以「{start}」定调，收尾落在「{close}」，靠语气和停连区分情绪，避免刻意抬高音量。"
        return (f"Keep intensity level from {start} to {close}. "
                "Use phrasing and pauses to mark emotional shifts.")
    cue = peak["event"][:60]
    if chinese:
        return f"以「{start}」开场。将力度集中在「{cue}」的「{high}」，与「{low['emotion'][:40]}」低谷形成反差。以「{close}」收尾。"
    return (f"Open with {start}. Focus intensity on {high} at “{cue}”, "
            f"in contrast to the quiet {low['emotion'][:40]} passage. Close with {close}.")


def fill_details(outline, characters, motifs):
    # Reserve space for both kinds of evidence, then share any unused allowance.
    groups = {"characters": characters, "threads": motifs}
    remaining = LIMIT - len(compact(outline))
    for key, weight in (("characters", 5), ("threads", 3)):
        allowance = remaining * weight // 8
        for row in groups[key]:
            cost = len(compact(row)) + bool(outline[key])
            if cost > allowance:
                break
            outline[key].append(row)
            allowance -= cost
            outline["omitted"][key] -= 1
    available = LIMIT - len(compact(outline))
    for key, rows in groups.items():
        for row in rows[len(outline[key]):]:
            cost = len(compact(row)) + bool(outline[key])
            if cost <= available:
                outline[key].append(row)
                available -= cost
                outline["omitted"][key] -= 1


def assemble(project, chapters, inputs, profiles, interpretation=None):
    docs = []
    roles, threads = defaultdict(list), defaultdict(list)
    for chapter_id, doc in chapters.items():
        docs.append((chapter_id, sorted(doc["beats"], key=beat_order), doc["threads"]))
        for role in sorted(doc["characters"], key=snapshot_order):
            roles[role["name"]].append(role)
        for thread in sorted(doc["threads"], key=anchor):
            threads[thread["name"]].append(thread)
    beats = [b for _, events, _ in docs for b in events]
    if not beats:
        raise ValueError("director outline needs evidence-backed story beats")
    peak = max(beats, key=lambda b: b["tension"])
    low = min(beats, key=lambda b: b["tension"])
    chinese = project.data["language"].split("-")[0] == "zh"
    outline = {"schema_version": "2.0", "project_id": project.id, "role": "director_only",
               "inputs_sha256": sha256(compact(inputs).encode()), "chapters": len(chapters),
               "profiles": profiles,
               "narration": {"opening": beat(beats[0]), "quiet": beat(low), "peak": beat(peak),
                             "ending": beat(beats[-1]),
                             "direction": direction(chinese, beats[0], peak, beats[-1], low)},
               "movement": [], "characters": [], "threads": [],
               "omitted": {"movement": 0, "characters": len(roles), "threads": len(threads)}}
    if interpretation is not None:
        outline["interpretation"] = interpretation

    # Merge the weakest cut first. Never truncate the last chapters to fit the budget.
    cuts = stage_boundaries(docs)
    while True:
        outline["movement"] = movements(docs, cuts)
        if not cuts or len(compact(outline)) <= LIMIT - 4000:
            break
        cuts.pop()
    characters = []
    counts = {name: len({anchor(state)[0] for state in states}) for name, states in roles.items()}
    for name in sorted(roles, key=lambda n: (-counts[n], -len(roles[n]))):
        first, last = roles[name][0], roles[name][-1]
        characters.append({"name": name, "appearances": counts[name],
                           "from": [anchor(first), first["state_before"][:100]],
                           "to": [anchor(last), last["state_after"][:100]],
                           "voice": [p[:100] for p in dict.fromkeys([first["voice_profile"], last["voice_profile"]])]})
    motifs = [{"name": name, "from": [anchor(rows[0]), rows[0]["status"]],
               "to": [anchor(rows[-1]), rows[-1]["status"], rows[-1]["note"][:120]]}
              for name, rows in sorted(threads.items(), key=lambda pair: -len(pair[1]))]
    fill_details(outline, characters, motifs)
    validated_text(outline)
    return outline


def validated_text(outline):
    text = compact(outline)
    if len(text) > LIMIT:
        raise ValueError("director outline metadata exceeds 10000 characters")
    validate_schema(outline, "director-outline")
    return text


def synthesize(project, chapters, inputs, interpretation=None):
    from director_profiles import build_profiles
    profiles = build_profiles(project, chapters, inputs)
    outline = assemble(project, chapters, inputs, profiles, interpretation)
    return publish_outline(project, outline)


def publish_outline(project, outline):
    raw = validated_text(outline).encode()
    path = directory(project) / "outlines" / (sha256(raw) + ".json")
    atomic_write(path, raw)
    return file_ref(project, path)


def validate_outline(project, ref, inputs):
    path = local_path(project.root, ref["path"])
    if file_ref(project, path) != ref or len(path.read_text(encoding="utf-8")) > LIMIT:
        raise ValueError("director outline changed or exceeds character limit")
    outline = read_json(path)
    validate_schema(outline, "director-outline")
    if (outline["project_id"] != project.id or outline["chapters"] != len(project.data["chapters"])
            or outline["inputs_sha256"] != sha256(compact(inputs).encode())):
        raise ValueError("stale director outline")
    if outline["schema_version"] in ("2.0", "3.0"):
        from director_profiles import validate_profiles
        validate_profiles(project, outline["profiles"], inputs)
        previous = 0
        positions = {chapter["id"]: i for i, chapter in enumerate(project.data["chapters"])}
        for stage in outline["movement"]:
            start = positions.get(stage["from"])
            end = positions.get(stage["through"])
            if start != previous or end is None or end < start:
                raise ValueError("director outline movement does not cover consecutive chapters")
            previous = end + 1
        if previous != len(positions):
            raise ValueError("director outline movement missing ending")
    if "event_chain" in outline:
        from director_events import checked_chain
        checked_chain(project, outline)
    return outline
