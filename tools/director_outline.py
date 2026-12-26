"""Extract a bounded, evidence-linked book arc without calling a model."""
from collections import Counter, defaultdict

from context_builder import compact
from pipeline_contract import atomic_write, local_path, read_json, sha256, validate_schema
from preproduction import directory, file_ref

LIMIT = 10_000


def anchor(item):
    ref = item["evidence"][0]
    return [ref["chapter_id"], ref["start_line"], ref["end_line"]]


def synthesize(project, chapters, inputs):
    beats, roles, threads = [], defaultdict(list), defaultdict(list)
    for doc in chapters.values():
        beats.extend(sorted(doc["beats"], key=lambda b: anchor(b)[1]))
        for role in sorted(doc["characters"], key=lambda c: c.get("as_of_line", anchor(c)[2])):
            roles[role["name"]].append(role)
        for thread in sorted(doc["threads"], key=lambda t: anchor(t)[1]):
            threads[thread["name"]].append(thread)
    if not beats:
        raise ValueError("director outline needs evidence-backed story beats")
    # Preserve bookends and the strongest turn even when the book is very long.
    peak = max(beats, key=lambda b: b["tension"])
    low = min(beats, key=lambda b: b["tension"])

    def beat(item):
        return {"at": anchor(item), "event": item["event"][:150],
                "emotion": item["emotion"][:60], "tension": item["tension"]}

    outline = {"schema_version": "1.0", "project_id": project.id, "role": "director_only",
               "inputs_sha256": sha256(compact(inputs).encode()), "chapters": len(chapters),
               "narration": {"opening": beat(beats[0]), "quiet": beat(low), "peak": beat(peak),
                             "ending": beat(beats[-1]),
                             "direction": "Reserve vocal headroom for the peak. Contrast quiet passages with the turn. "
                                          "Keep each role's baseline distinct from temporary changes of state."},
               "movement": [], "characters": [], "threads": [],
               "omitted": {"movement": 0, "characters": 0, "threads": 0}}
    sections = min(10, len(chapters))
    docs = list(chapters.items())
    movements = []
    for index in range(sections):
        part = docs[index * len(docs) // sections:(index + 1) * len(docs) // sections]
        events = [b for _, doc in part for b in doc["beats"]]
        if not events:
            continue
        strongest = max(events, key=lambda b: b["tension"])
        movements.append({"from": part[0][0], "through": part[-1][0],
                          "tension_range": [min(b["tension"] for b in events), strongest["tension"]],
                          "dominant": Counter(b["emotion"] for b in events).most_common(1)[0][0][:60],
                          "turn": beat(strongest)})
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
    # Round robin keeps a long list of minor characters from crowding out motifs.
    groups = {"movement": movements, "characters": characters, "threads": motifs}
    for key, rows in groups.items():
        outline["omitted"][key] = len(rows)
    for i in range(max(map(len, groups.values()))):
        for key, rows in groups.items():
            if i < len(rows):
                outline[key].append(rows[i])
                if len(compact(outline)) > LIMIT:
                    outline[key].pop()
                else:
                    outline["omitted"][key] -= 1
    text = compact(outline)
    if len(text) > LIMIT:
        raise ValueError("director outline metadata exceeds 10000 characters")
    validate_schema(outline, "director-outline")
    raw = text.encode()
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
