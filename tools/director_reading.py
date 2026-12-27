"""A private scene reading and a separately reviewed, line-bound writer projection."""

from pipeline_contract import file_sha256, local_path, read_json

PUBLIC = ("speaker", "to", "line", "intent", "play", "avoid")
MEMORY_LIMIT = 1800
CHAPTER_GUIDE = """
Read chronologically. Earlier memory is fallible context, never evidence for this chapter.
Match people by supported names/aliases. Track what changes and what remains unknown.
Record a portrait on character snapshots when supported: persistent wants and fears,
social mask, breakdown, speech habits, how speech changes by addressee, trigger for change.
Cite the source for each snapshot. Do not invent traits to fill gaps.
Keep the nuanced emotion text, also classify emotion_class and intensity (1-5) separately from tension.
For exchanges with a reversal, subtext, unequal knowledge, or changed relationship, add a scene
to a chapter beat. Use the narrator's viewpoint and distance. Identify who wants what from whom,
the obstacle, surface meaning vs private intent, knowledge gap and exact line where leverage shifts.
Use a separate role entry per change of tactic. Cite each cue and turn with a single-line beat quote.
Use the exact character names from this chapter or narrator. Only name participants already
established by those lines. Omit uncertain attributions and report uncertainty.
Give an optional public intent (the immediate outward tactic, never the secret want).
play and avoid are public, concrete audible actions valid on that line alone, with no reasons,
hidden identities, future knowledge, provider tags, or invented dialogue. Other fields are private.
"""


def proposals(chapters):
    notes = {}
    for key, doc in chapters.items():
        rows = [{"beat_id": beat["id"], **{k: role[k] for k in PUBLIC if k in role}}
                for beat in doc["beats"] for role in beat.get("scene", {}).get("roles", [])]
        if rows:
            notes[key] = rows
    return notes


def validate_notes(notes, chapters, citations):
    index = {key: i for i, key in enumerate(chapters)}
    for key, rows in notes.items():
        if key not in chapters:
            raise ValueError("unknown chapter in director scene notes")
        chapter = chapters[key]
        beats = {b["id"]: b for b in chapter["beats"]}
        present = {"narrator": 0}
        for char in chapter["characters"]:
            name = char["name"]
            first = min(r["end_line"] for r in char["evidence"])
            present[name] = min(first, present.get(name, first))
        seen = set()
        for row in rows:
            line, speaker = row["line"], row["speaker"]
            if (line, speaker) in seen:
                raise ValueError("duplicate director cue for speaker and line")
            seen.add((line, speaker))
            beat = beats.get(row["beat_id"])
            if not beat or line not in anchors(beat):
                raise ValueError("director cue requires a single-line quote in the cited beat")
            if "scene" in beat and not any(
                    (line, speaker, row.get("to")) == (r["line"], r["speaker"], r.get("to"))
                    for r in beat["scene"]["roles"]):
                raise ValueError("director cue conflicts with the scene participants")
            for name in (speaker, row.get("to", "narrator")):
                if name not in present or present[name] > line:
                    raise ValueError("scene role unknown at cue line")
            revisit = row.get("revisit")
            if revisit and not set(revisit["evidence"]) <= citations.keys():
                raise ValueError("director revisit cites unknown evidence")
            if revisit:
                require_later(index, key, line, revisit["evidence"], citations)


def require_later(index, chapter, line, ids, evidence):
    if not any((index[r["chapter_id"]], r["start_line"]) > (index[chapter], line)
               for key in ids for r in evidence[key]["sources"]):
        raise ValueError("revisit requires later evidence")


def anchors(beat):
    return {r["start_line"] for r in beat["evidence"] if r["start_line"] == r["end_line"]}


def validate_scenes(doc):
    for beat in doc["beats"]:
        scene = beat.get("scene")
        if scene and "turn_line" in scene and scene["turn_line"] not in anchors(beat):
            raise ValueError("scene turn needs a single-line beat quote")
    chapters = {doc["scope_id"]: doc}
    validate_notes(proposals(chapters), chapters, {})


def visible_cues(notes, chapter, start, end, aliases, active):
    result = []
    seen = set()
    for note in notes.get(chapter, []):
        if not start <= note["line"] <= end:
            continue
        cue = {k: note[k] for k in PUBLIC if k in note}
        for field in ("speaker", "to"):
            if field in cue:
                name = aliases.get(cue[field], cue[field])
                if name not in active:
                    raise ValueError("reviewed scene participant missing from cast")
                cue[field] = name
        key = (cue["line"], cue["speaker"])
        if key in seen:
            raise ValueError("aliases collapse distinct director cues at one line")
        seen.add(key)
        result.append({"kind": "scene_direction", **cue})
    return sorted(result, key=lambda c: c["line"])


def prior_chapters(project, chapter):
    from source_ingest import test_mode
    allowed = set(project.data["workflow"]["chapter_ids"]) if test_mode(project) else None
    for member in project.data["chapters"]:
        if member["id"] == chapter["id"]:
            break
        if allowed is None or member["id"] in allowed:
            yield member


def validate_memory(project, chapter, refs):
    from preproduction import analysis_path, sources
    if not refs:
        return
    allowed = {m["id"]: m for m in prior_chapters(project, chapter)}
    for ref in refs:
        path = local_path(project.root, ref["path"])
        member = allowed.get(path.stem)
        if (not member or path != analysis_path(project, "chapter", member["id"])
                or not path.is_file() or file_sha256(path) != ref["sha256"]
                or read_json(path)["sources"] != sources(project, [member])):
            raise ValueError("earlier chapter memory changed or out of scope; re-analyze in order")


def rolling_memory(project, chapter):
    """Use completed chapters only. Keep newest snapshots and suppress resolved threads."""
    from context_builder import compact, matches
    from director_outline import snapshot_order
    from preproduction import analysis_path, load_chapter
    text = project.source(chapter)[1]
    latest, characters, threads = None, {}, {}
    portraits, mentions = {}, {}
    for member in prior_chapters(project, chapter):
        key = member["id"]
        if not analysis_path(project, "chapter", key).is_file():
            continue
        doc, ref = load_chapter(project, member)
        latest = key, doc["summary"], ref
        for char in sorted(doc["characters"], key=snapshot_order):
            name = char["name"]
            characters.pop(name, None)
            characters[name] = (key, char, ref)
            if name not in mentions:
                match = next((a for a in [name, *char["aliases"]] if matches(a, text)), None)
                if match:
                    mentions[name] = (match, key, ref)
            for field, value in char.get("portrait", {}).items():
                portraits.setdefault(name, {})[field] = (value, key, ref)
        for thread in sorted(doc["threads"], key=lambda t: max(r["end_line"] for r in t["evidence"])):
            threads.pop(thread["name"], None)
            if thread["status"] != "resolved":
                threads[thread["name"]] = (key, thread, ref)

    entries, used = [], {}
    def add(key, ref, **fields):
        entry = {"chapter": key, **fields}
        if (key in used or len(used) < 16) and len(compact([*entries, entry])) <= MEMORY_LIMIT:
            entries.append(entry)
            used[key] = ref
            return True
        return False

    if latest:
        key, summary, ref = latest
        add(key, ref, summary=summary[:400])
    relevant = []
    for name, (key, char, ref) in reversed(characters.items()):
        if name not in mentions:
            continue
        alias, origin, source = mentions[name]
        if alias != name and alias not in char["aliases"][:3] and not add(origin, source, name=name, aliases=[alias]):
            continue
        if add(key, ref, name=name, aliases=char["aliases"][:3],
               state=char["state_after"], traits=char["traits"][:3]):
            relevant.append((key, char, ref))
    for key, thread, ref in list(threads.values())[-3:][::-1]:
        add(key, ref, open_thread=thread["name"], note=thread["note"])
    for key, char, ref in relevant:
        name = char["name"]
        for field in ("relationships", "knowledge"):
            if char.get(field):
                add(key, ref, name=name, **{field:char[field][:2]})
        for field, (value, origin, source) in portraits.get(name, {}).items():
            if field == "address":
                value = [a for a in value if a["to"] in mentions or matches(a["to"], text)]
                if not value:
                    continue
            add(origin, source, name=name, portrait={field: value})
    return entries, list(used.values())


def add_revisit_targets(groups, movement, chapters):
    """Keep one source-anchored exchange per movement, within a fixed final-prompt allowance."""
    from context_builder import compact
    positions = {c["id"]: i for i, c in enumerate(chapters)}
    choices = {}
    for group in groups:
        for row in group:
            scope, key = row["scope"]
            if scope != "chapter" or row["kind"] != "beats":
                continue
            beat = row["item"]
            scene = beat.get("scene")
            if not scene:
                continue
            part = next(i for i, m in enumerate(movement)
                        if positions[m["from"]] <= positions[key] <= positions[m["through"]])
            priority = ("turn_line" in scene, beat["tension"])
            if part in choices and priority <= choices[part][0]:
                continue
            role = next((r for r in scene["roles"] if r["line"] == scene.get("turn_line")), scene["roles"][0])
            line = role["line"]
            quote = next(r["quote"] for r in beat["evidence"] if r["start_line"] == r["end_line"] == line)
            choices[part] = (priority, {"id": row["id"], "chapter": key, "beat_id": beat["id"],
                                        "quote": quote[:90], "subtext": role["subtext"][:70],
                                        **{k: role[k] for k in ("speaker", "line", "to", "play") if k in role}})
    remaining = 3200
    targets = {}
    for part, (_, cue) in sorted(choices.items()):
        cost = len(compact(cue)) + 16
        if cost <= remaining:
            movement[part]["look_back"] = cue
            targets[cue["id"]] = cue
            remaining -= cost
    return targets


def validate_revisits(chapters, targets, revisions, evidence):
    from pipeline_contract import validate_schema
    validate_schema(revisions, "director-revisits")
    index = {c["id"]: i for i, c in enumerate(chapters)}
    for target, change in revisions.items():
        if target not in targets or not set(change["evidence"]) <= evidence.keys():
            raise ValueError("revisit must cite a supplied target and visible evidence")
        cue = targets[target]
        require_later(index, cue["chapter"], cue["line"], set(change["evidence"]) - {target}, evidence)


def apply_revisits(notes, revisions):
    for row in revisions:
        target = row["target"]
        cue = next((item for item in notes.get(target["chapter"], [])
                    if all(item[k] == target[k] for k in ("line", "speaker", "beat_id"))), None)
        if cue is None:
            raise ValueError("revisit no longer matches the chapter scene")
        cue.update(play=row["play"], avoid=row["avoid"], intent=row["intent"],
                   revisit={"reason":row["reason"], "evidence":row["evidence"]})


def cue_text(cue):
    actor = cue["speaker"] + (" → " + cue["to"] if cue.get("to") else "")
    return " · ".join(filter(None, [f"L{cue['line']}", actor, cue.get("intent"), cue["play"], cue["avoid"]]))


def scene_book(chapters, notes):
    """A private reading copy. Only the separate review JSON can authorize a cue."""
    lines = ["# 分场导演手册 · 初稿", "", "含后文和未审推断。请在总纲审核 JSON 中逐条核改公开指令。", ""]
    labels = {"want":"目标", "fear":"恐惧", "mask":"伪装", "breakdown":"失控表现", "trigger":"改变契机",
              "speech":"说话习惯", "obstacle":"阻碍", "surface":"表面意思", "subtext":"潜台词", "knows":"知情范围"}

    def details(row):
        return " · ".join(f"{label} {row[k]}" for k, label in labels.items() if k in row)

    def quotes(row):
        for ref in row["evidence"]:
            lines.extend([f"> L{ref['start_line']}–{ref['end_line']} " + ref["quote"].replace("\n", "\n> "), ""])

    for chapter, doc in chapters.items():
        if not notes.get(chapter) and not any("portrait" in c for c in doc["characters"]):
            continue
        lines.extend([f"## {chapter}", ""])
        for char in doc["characters"]:
            if "portrait" in char:
                profile = char["portrait"]
                lines.extend([f"**{char['name']}** {details(profile)}", ""])
                for address in profile.get("address", []):
                    lines.extend([f"对 {address['to']} · {address['style']}", ""])
                quotes(char)
        cues = {(c["beat_id"], c["line"], c["speaker"]): c for c in notes.get(chapter, [])}
        for beat in doc["beats"]:
            if "scene" not in beat:
                continue
            scene = beat["scene"]
            lines.extend([f"### {beat['id']} · {beat['event']}", "",
                          f"叙事视角 {scene['pov']} · 距离 {scene['distance']}", ""])
            if "turn_line" in scene:
                lines.extend([f"L{scene['turn_line']} 主动权变化 · {scene['shift']}", ""])
            quotes(beat)
            for role in scene["roles"]:
                cue = cues[beat["id"], role["line"], role["speaker"]]
                lines.extend([f"**{role['speaker']}** {details(role)}", ""])
                if "revisit" in cue:
                    revisit = cue["revisit"]
                    lines.extend([f"顺读 · {cue_text(role)}", "",
                                  f"回看 · {revisit['reason']} · {' '.join(revisit['evidence'])}", ""])
                lines.extend([f"拟传编剧 · {cue_text(cue)}", ""])
    return "\n".join(lines)
