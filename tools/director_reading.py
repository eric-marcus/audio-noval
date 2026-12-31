"""A private scene reading and a separately reviewed, line-bound writer projection."""

import re

from pipeline_contract import file_sha256, local_path, read_json, sha256
from director_threads import index_from_open_threads, open_threads, thread_identity, thread_index, unique_open_name

PUBLIC = ("speaker", "to", "line", "intent", "play", "avoid")
MEMORY_LIMIT = 1800
CHAPTER_GUIDE = """
Read chronologically. Earlier memory is fallible context, never evidence for this chapter.
A carryover entry only describes the previous scene. Pronouns alone cannot establish a speaker.
Return closing_state with a concise text describing the situation at the end of THIS chunk,
including the last change and any immediate consequence. Cite the source near the end of the
chunk. List closing_state.participants only for characters demonstrably present in that scene.
For each listed person, include a character snapshot with evidence ending within the closing excerpt.
Describe state transitions in sentences of up to 55 characters and one relationship per entry
of up to 70 characters. Write short complete thoughts that do not need to be clipped. For a continuing thread, copy its thread_id from OPEN THREAD INDEX only when the evidence supports it.
For a new or unlisted continuing thread, omit thread_id. Keep an established name where supported.
Add up to four useful triggers such as a person, place or distinctive object literally in the cited excerpt.
Never invent IDs or use generic pronouns as triggers. Match people by supported names/aliases. Track what changes and what remains unknown.
Record a portrait on character snapshots when supported: persistent wants and fears,
social mask, breakdown, speech habits, how speech changes by addressee, trigger for change.
Cite the source for each snapshot. Do not invent traits to fill gaps.
Keep the nuanced emotion text, also classify emotion_class and intensity (1-5) separately from tension.
For exchanges with a reversal, subtext, unequal knowledge, or changed relationship, add a scene
to a chapter beat. Use the narrator's viewpoint and distance. Identify who wants what from whom,
the obstacle, surface meaning vs private intent, knowledge gap and exact line where leverage shifts.
Use a separate role entry per change of tactic. Cite each cue and turn with a single-line beat quote.
Use the exact character names from this chapter or narrator. Only name participants already
established by those lines. Use speaker="unknown" for unresolved speakers and omit to for unknown recipients.
Set listener_status and mode explicitly. When naming to, cite recipient_evidence through the cue line. Never turn thoughts into dialogue. For mixed lines use
beat.spans covering the entire line in zero-based Unicode [start,end) slices, one per voice/mode.
Use identity=continue only with cited continuity, identity=new for distinct threads even if names match.
Separate status (planted/developing/resolved) from certainty (confirmed/inferred/uncertain).
Set identity_status=unknown for unnamed snapshots (use a neutral description, no guessed aliases).
Mark focal snapshots with focal_actor=true. Set scene.focus_status=unknown and use a neutral POV for an unresolved focal actor,
even if another named person speaks. Keep event attribution neutral when speaker is unknown.
Split beats at identity revelations. Evidence must establish each name before use.
Confirmed listeners need a single-line direct address quote on the cue line. Otherwise omit to.
Without spans, a cue with mode assigns its speaker the entire line. Use full spans for mixed voices.
Preserve bare numbers without guessing a unit. Never mention future facts even in negative instructions. Voice traits require evidence by as_of_line.
Give an optional public intent (the immediate outward tactic, never the secret want).
play and avoid are public, concrete audible actions valid on that line alone, with no reasons,
hidden identities, future knowledge, provider tags, or invented dialogue. Other fields are private.
"""


def uses_chinese_s3(project):
    """Limit the listening baseline to its tested language and explicit compiler profile."""
    import fish_audiobook as fish
    import s3_free

    render = project.data.get("render", {})
    config = render.get("config")
    if (not config or fish.base_language(project.data["language"]) != "zh"
            or render.get("provider", "fish") != "fish"
            or render.get("model", s3_free.MODEL) != s3_free.MODEL):
        return False
    # A book can be analyzed before its renderer is configured. Do not turn
    # an invalid/unavailable rendering config into a new analysis prerequisite.
    # The production writer and renderer still validate the config normally.
    try:
        resolved = local_path(project.root, config)
        return fish.load_config(resolved)[0]["compile"].get("profile") == s3_free.MODEL
    except (OSError, ValueError, fish.Fatal):
        return False


def listening_director_guidance(project):
    if not uses_chinese_s3(project):
        return ""
    from listening_baseline import director_guidance
    return "Performance advice is advisory; the cited source remains authoritative. " + director_guidance() + "\n"


def chapter_guide(project):
    return CHAPTER_GUIDE + listening_director_guidance(project)


def proposals(chapters):
    notes = {}
    for key, doc in chapters.items():
        rows = [{"beat_id": beat["id"], **{k: role[k] for k in PUBLIC if k in role}}
                for beat in doc["beats"] for role in beat.get("scene", {}).get("roles", [])]
        if rows:
            notes[key] = rows
    return notes


def validate_notes(notes, chapters, citations, *, source_lines=None):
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
            participants = [] if speaker == "unknown" else [speaker]
            if "to" in row:
                participants.append(row["to"])
            for name in participants:
                if name not in present or present[name] > line:
                    from postposed_attribution import candidate
                    if (name == speaker and row.get("to") != name and source_lines and key in source_lines
                            and candidate(chapter, source_lines[key], row)):
                        continue  # Structural eligibility only; staged semantic review is still compulsory.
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


def validate_scenes(doc, lines=None):
    for beat in doc["beats"]:
        scene = beat.get("scene")
        if scene and "turn_line" in scene and scene["turn_line"] not in anchors(beat):
            raise ValueError("scene turn needs a single-line beat quote")
    chapters = {doc["scope_id"]: doc}
    source_lines = {doc["scope_id"]: lines} if lines is not None else None
    validate_notes(proposals(chapters), chapters, {}, source_lines=source_lines)


def visible_cues(notes, chapter, start, end, aliases, active):
    result = []
    seen = set()
    for note in notes.get(chapter, []):
        if not start <= note["line"] <= end:
            continue
        cue = {k: note[k] for k in PUBLIC if k in note}
        name=aliases.get(cue["speaker"],cue["speaker"])
        if name not in active:
            raise ValueError("reviewed scene participant missing from cast")
        cue["speaker"]=name
        if "to" in cue:
            # Reviewed source addressee only: no voice/identity allocation.
            cue["to"]=aliases.get(cue["to"],cue["to"])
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


def memory_digest(entries):
    from context_builder import compact
    return sha256(compact(entries).encode())


def reviewed_changes(project, chapter, doc, history):
    """Compare evidence delivered outside the two bounded projections."""
    if "semantic_review" not in doc:
        return []
    from director_episodes import retrieve
    from director_synthesis import checked

    receipt = checked(project, doc["semantic_review"])
    packet = checked(project, receipt["packet"])
    order = checked(project, packet["request"]["order"])
    changed = []
    if order["request"].get("recall"):
        current = retrieve(project, history, project.source(chapter)[1], {},
                           anchors=order["request"].get("anchors", []))

        def content(rows):
            return [{k: v for k, v in row.items() if k != "analysis_sha256"} for row in rows]

        if content(current) != content(order["episodes"]):
            changed.append("episodes")
    active = open_threads(project.id, history)
    links = [(r["thread_id"], active[r["thread_id"]][1], active[r["thread_id"]][2])
             for r in doc["threads"] if r["thread_id"] in active]
    if links != [(r["id"], r["chapter"], r["previous"]) for r in packet["links"]]:
        changed.append("links")
    return changed


def validate_memory(project, chapter, document, *, prefix=None, prefix_sha=None):
    from preproduction import analysis_path, sources

    if "semantic_review" in document:
        if prefix is None:
            prefix, prefix_sha = checked_history(project, prior_chapters(project, chapter), require_all=True)
        if not all(k in document for k in ("memory_sha256", "thread_sha256", "memory_prefix_sha256")):
            raise ValueError("incomplete reviewed memory")
    refs = [*document.get("memory_inputs", []), *document.get("thread_inputs", [])]
    saved = document.get("memory_sha256")
    if not refs and saved is None:
        return
    allowed = ({member["id"]: member for member in prior_chapters(project, chapter)}
               if prefix is None else prefix)
    changed = (prefix is not None and "memory_prefix_sha256" in document
               and document["memory_prefix_sha256"] != prefix_sha)
    for ref in refs:
        path = local_path(project.root, ref["path"])
        key = path.stem
        if path != analysis_path(project, "chapter", key) or key not in allowed:
            raise ValueError("earlier chapter memory reference out of scope")
        if prefix is None:
            changed |= (not path.is_file() or file_sha256(path) != ref["sha256"]
                        or read_json(path)["sources"] != sources(project, [allowed[key]]))
        else:
            changed |= prefix[key][2] != ref
    if not changed:
        return
    if "semantic_review" in document:
        if list(prefix) != [m["id"] for m in prior_chapters(project, chapter)]:
            raise ValueError("incomplete reviewed history")
        fields = reviewed_changes(project, chapter, document, prefix.values())
        if fields:
            raise ValueError(f"earlier chapter memory changed for {chapter['id']}: {fields}; reconcile again")
    if saved is not None:
        if prefix is None:
            current, _, _, index, _, _ = memory_snapshot(project, chapter)
        else:
            current, _ = project_memory(project, chapter, prefix.values())
            index, _ = thread_index(project.id, prefix.values(), project.source(chapter)[1])
        if (memory_digest(current) == saved and
                ("thread_sha256" not in document or memory_digest(index) == document["thread_sha256"])):
            return
        from director_memory_review import accepted
        if accepted(project, chapter, document, current, index):
            return
    raise ValueError(f"earlier chapter memory changed for {chapter['id']}; re-analyze in order")


def checked_history(project, members, *, require_all=False):
    """Check prefix freshness in one ordered pass, including unselected dependencies."""
    from preproduction import analysis_path, load_chapter

    prefix = {}
    prefix_sha = sha256(b"director memory prefix v1")
    for member in members:
        key = member["id"]
        if not require_all and not analysis_path(project, "chapter", key).is_file():
            continue
        doc, ref = load_chapter(project, member, check_memory=False)
        validate_memory(project, member, doc, prefix=prefix, prefix_sha=prefix_sha)
        prefix[key] = member, doc, ref
        prefix_sha = sha256((prefix_sha + ref["sha256"]).encode())
    return prefix, prefix_sha


def memory_snapshot(project, chapter, *, metrics=None):
    prefix, prefix_sha = checked_history(project, prior_chapters(project, chapter))
    entries, used = project_memory(project, chapter, prefix.values(), metrics=metrics)
    unresolved = open_threads(project.id, prefix.values())
    index, thread_refs = index_from_open_threads(unresolved, project.source(chapter)[1])
    return entries, used, prefix_sha, index, thread_refs, unresolved


def rolling_memory(project, chapter):
    entries, used, *_ = memory_snapshot(project, chapter)
    return entries, used


def count_mentions(text, forms):
    """Match the longest spelling at a position without counting embedded aliases twice."""
    patterns = []
    for form in sorted(forms, key=lambda value: (-len(value), value)):
        escaped = re.escape(form)
        if re.fullmatch(r"[\w -]+", form, re.ASCII):
            escaped = rf"(?i:(?<!\w){escaped}(?!\w))"
        patterns.append(escaped)
    return len(re.findall("|".join(patterns), text))


def project_memory(project, chapter, history, *, metrics=None):
    from context_builder import compact, matches
    from director_outline import snapshot_order

    text = project.source(chapter)[1]
    aliases = project.aliases
    latest, characters = None, {}
    history = tuple(history)
    threads = open_threads(project.id, history)
    portraits, forms = {}, {}
    for member, doc, ref in history:
        key = member["id"]
        if "closing_state" in doc:
            closing = doc["closing_state"]["text"]
        else:
            # Legacy summaries join chunks in source order.
            closing = doc["summary"][-360:]
        latest = key, closing, ref
        for char in sorted(doc["characters"], key=snapshot_order):
            name = aliases.get(char["name"], char["name"])
            characters.pop(name, None)
            characters[name] = (key, char, ref)
            names = forms.setdefault(name, {})
            for form in (char["name"], *char["aliases"]):
                if form and (form == name or aliases.get(form, name) == name):
                    names[form] = (key, ref)
            for field, value in char.get("portrait", {}).items():
                portraits.setdefault(name, {})[field] = (value, key, ref)

    positions = {member["id"]: index for index, member in enumerate(project.data["chapters"])}
    for alias, name in aliases.items():
        if name in characters:
            key, _, ref = characters[name]
            forms[name][alias] = (key, ref)
    mentions, scores = {}, {}
    for name, (key, _, ref) in characters.items():
        forms[name][name] = (key, ref)
        matched = {form: source for form, source in forms[name].items() if matches(form, text)}
        if matched:
            scores[name] = count_mentions(text, matched)
            mentions[name] = matched

    entries, used = [], {}
    def section(limit):
        rows = []
        def add(key, ref, *, dependencies=(), **fields):
            entry = {"chapter": key, **fields}
            refs = {key: ref, **dict(dependencies)}
            if (len(used.keys() | refs.keys()) > 16
                    or len(compact([*rows, entry])) > limit
                    or len(compact([*entries, entry])) > MEMORY_LIMIT):
                return False
            rows.append(entry)
            entries.append(entry)
            used.update(refs)
            return True
        return add

    if latest:
        key, closing, ref = latest
        add_closing = section(440)
        if not add_closing(key, ref, summary=closing):
            add_closing(key, ref, summary=closing[-140:])

    def relevant_thread(item):
        _, _, thread, _ = item
        return int(matches(thread["name"], text) or any(
            matches(name, thread["note"]) for name in mentions))

    # Reserve a place for an old unresolved thread even when recent ones are relevant.
    long_running = sorted(threads.values(), key=lambda item: (item[0], -relevant_thread(item)))
    topical = sorted(threads.values(), key=lambda item: (-relevant_thread(item), item[0]))
    add_thread = section(480)
    selected = set()
    for _, key, thread, ref in [*long_running[:1], *topical]:
        name = thread["name"]
        identity = thread_identity(project.id, thread)
        if identity not in selected and add_thread(key, ref, open_thread=name[:45], note=thread["note"][:80]):
            selected.add(identity)
        if len(selected) == 3:
            break

    add_person = section(650)
    add_detail = section(230)
    ranked = sorted(scores, key=lambda name: (-scores[name],
                                               -positions[characters[name][0]], name))
    current = positions[chapter["id"]]
    returning = next((name for name in ranked[1:]
                      if current - positions[characters[name][0]] - 1 >= 5), None)
    if returning is not None:
        ranked.remove(returning)
        ranked.insert(1, returning)

    carry = set()
    if history:
        previous, previous_doc, _ = history[-1]
        opening = "\n".join([line for line in text.splitlines() if line.strip()][:6])
        pronominal = bool(re.search(r"(?<!其)[他她]", opening)) or any(
            matches(pronoun, opening) for pronoun in ("he", "she", "they"))
        named_opening = any(matches(form, opening) for names in mentions.values() for form in names)
        if positions[previous["id"]] == current - 1 and pronominal and not named_opening:
            participants = previous_doc.get("closing_state", {}).get("participants", [])
            returning_names = [aliases.get(name, name) for name in participants]
            prior_scene = [name for name in dict.fromkeys(returning_names)
                           if name in characters and characters[name][0] == previous["id"]][:2]
            carry = set(prior_scene)
            ranked = prior_scene + [name for name in ranked if name not in carry]

    relevant = []
    for name in ranked:
        key, char, ref = characters[name]
        fields = {"name": name, "state": char["state_after"][:55]}
        if name in carry:
            fields["carryover"] = "previous_scene"
        relationships = char["relationships"]
        if relationships:
            others = (form for other, names in mentions.items() if other != name for form in names)
            names_in_scene = tuple(others)
            relationship = next((fact for fact in relationships
                                 if any(matches(form, fact) for form in names_in_scene)), relationships[0])
            if len(relationship) <= 70:
                fields["relationships"] = [relationship]
        alias = next((form for form in mentions.get(name, {}) if form != name), None)
        dependencies = []
        if alias:
            fields["aliases"] = [alias]
            dependencies.append(mentions[name][alias])
        if add_person(key, ref, dependencies=dependencies, **fields):
            relevant.append((key, name, char, ref))
    if metrics is not None:
        metrics["memory_dropped_people"] = len(ranked) - len(relevant)
    for key, name, char, ref in relevant:
        if char["traits"]:
            add_detail(key, ref, name=name, traits=[trait[:20] for trait in char["traits"][:2]])
        for field, (value, origin, source) in portraits.get(name, {}).items():
            if field == "address":
                value = [a for a in value if aliases.get(a["to"], a["to"]) in mentions or matches(a["to"], text)]
                if not value:
                    continue
                value = value[:1]
            else:
                value = value[:65]
            add_detail(origin, source, name=name, portrait={field: value})
        if char["knowledge"] and len(char["knowledge"][0]) <= 100:
            add_detail(key, ref, name=name, knowledge=char["knowledge"][:1])
    return entries, list(used.values())


def scene_target(row, role):
    beat = row["item"]
    line = role["line"]
    quote = next(r["quote"] for r in beat["evidence"] if r["start_line"] == r["end_line"] == line)
    return {"id": row["id"], "chapter": row["scope"][1], "beat_id": beat["id"],
            "quote": quote[:90], "subtext": role["subtext"][:70], "speaker": role["speaker"],
            "line": line, "play": role.get("play", ""), "avoid": role.get("avoid", "")}


def payoff_targets(rows, scenes, chapters, *, project_id, merges, metrics=None):
    """Pair later payoffs with source-anchored openings, keeping unsigned cues private."""
    positions = {c["id"]: i for i, c in enumerate(chapters)}
    plants, targets = {}, {}
    unlinked = shared = 0

    def disclosure(row):
        resolved = row["item"]["status"] == "resolved"
        lines = [ref["start_line"] for ref in row["item"]["evidence"]]
        return positions[row["scope"][1]], max(lines) if resolved else min(lines), resolved

    for row in sorted((r for r in rows if r["kind"] == "threads"), key=disclosure):
        thread = row["item"]
        key = thread_identity(project_id, thread)
        key = merges.get(key, key)
        if thread["status"] in ("planted", "developing", "uncertain"):
            plants.setdefault(key, row)
            continue
        if thread["status"] != "resolved":
            continue
        if key not in plants:
            # Repair older, already-numbered orphan resolutions when there is
            # exactly one open line with the same name.
            key = unique_open_name(thread["name"], ((k, item["item"]) for k, item in plants.items()))
        if key not in plants:
            unlinked += 1
            continue
        plant = plants[key]
        chapter = plant["scope"][1]
        opening_refs = plant["item"]["evidence"]
        fallback = min(opening_refs, key=lambda ref: (ref["start_line"], ref["end_line"]))
        cue = None
        for item in scenes.get(chapter, []):
            for role in item["item"]["scene"]["roles"]:
                if any(ref["start_line"] <= role["line"] <= ref["end_line"] for ref in opening_refs):
                    cue = scene_target(item, role)
                    break
            if cue is not None:
                break
        def later_than(candidate):
            return next((ref for ref in thread["evidence"]
                         if (positions[ref["chapter_id"]], ref["start_line"])
                         > (positions[chapter], candidate["line"])), None)

        later = later_than(cue) if cue else None
        if later is None:
            cue = {"id": plant["id"], "chapter": chapter, "line": fallback["start_line"],
                   "end_line": fallback["end_line"], "quote": fallback["quote"][:90], "director_only": True}
            later = later_than(cue)
        if later is None:
            unlinked += 1
            continue
        plants.pop(key)
        cue["payoff"] = {"id": row["id"], "thread": thread["name"][:55], "chapter": later["chapter_id"],
                         "line": later["start_line"], "end_line": later["end_line"],
                         "quote": later["quote"][:90], "thread_id": key}
        previous = targets.get(cue["id"])
        if previous is not None:
            shared += 1
        if previous is None or payoff_distance(cue, positions) > payoff_distance(previous, positions):
            targets[cue["id"]] = cue
    if metrics is not None:
        metrics.update(payoff_unlinked=unlinked, payoff_shared_anchor=shared,
                       payoff_director_only=sum(cue.get("director_only", False) for cue in targets.values()))
    return targets


def payoff_distance(cue, positions):
    return positions[cue["payoff"]["chapter"]] - positions[cue["chapter"]]


def select_payoffs(targets, chapters, limit):
    from collections import deque

    if limit < 0:
        raise ValueError("payoff limit must be non-negative")
    positions = {chapter["id"]: i for i, chapter in enumerate(chapters)}
    thirds = [deque() for _ in range(3)]
    ranked = sorted(targets.values(), key=lambda cue: (
        -payoff_distance(cue, positions), positions[cue["chapter"]], cue["line"], cue["id"]))
    for cue in ranked:
        part = positions[cue["chapter"]] * 3 // len(chapters)
        thirds[part].append(cue)
    # Start with the section of the longest-spanning payoff, then rotate.
    if ranked:
        start = positions[ranked[0]["chapter"]] * 3 // len(chapters)
        thirds = thirds[start:] + thirds[:start]
    selected = {}
    while len(selected) < limit and any(thirds):
        for bucket in thirds:
            if bucket and len(selected) < limit:
                cue = bucket.popleft()
                selected[cue["id"]] = cue
    return selected


def payoff_batches(targets, *, limit=8500):
    from context_builder import compact

    batch = []
    size = 2
    for cue in targets.values():
        cost = len(compact(cue)) + 1
        if cost + 2 > limit:
            raise ValueError("payoff evidence exceeds director packet limit")
        if batch and (len(batch) == 8 or size + cost > limit):
            yield batch
            batch, size = [], 2
        batch.append(cue)
        size += cost
    if batch:
        yield batch


def add_revisit_targets(groups, movement, chapters, *, project_id="", merges=None, payoff_limit=40, metrics=None):
    """Allocate separate space to evidenced payoffs and dramatic exchanges."""
    from collections import defaultdict
    from context_builder import compact

    positions = {c["id"]: i for i, c in enumerate(chapters)}
    rows = [row for group in groups for row in group if row["scope"][0] == "chapter"]
    rows.sort(key=lambda row: (positions[row["scope"][1]],
                              min(ref["start_line"] for ref in row["item"]["evidence"])))
    scenes = defaultdict(list)
    for row in rows:
        if row["kind"] == "beats" and "scene" in row["item"]:
            scenes[row["scope"][1]].append(row)
    candidates = payoff_targets(rows, scenes, chapters, project_id=project_id, merges=merges or {}, metrics=metrics)
    targets = select_payoffs(candidates, chapters, payoff_limit)
    if metrics is not None:
        metrics.update(payoff_total=len(candidates), payoff_selected=len(targets),
                       payoff_skipped=len(candidates) - len(targets))
    choices = {}
    for key, items in scenes.items():
        part = next(i for i, m in enumerate(movement)
                    if positions[m["from"]] <= positions[key] <= positions[m["through"]])
        for row in items:
            if row["id"] in targets:
                continue
            beat = row["item"]
            scene = beat["scene"]
            priority = ("turn_line" in scene, beat["tension"], positions[key])
            if part not in choices or priority > choices[part][0]:
                role = next((r for r in scene["roles"] if r["line"] == scene.get("turn_line")), scene["roles"][0])
                choices[part] = priority, scene_target(row, role)
    remaining = 1600
    dramatic = 0
    for part, (_, cue) in sorted(choices.items()):
        cost = len(compact(cue)) + 16
        if cost <= remaining and dramatic < 10:
            dramatic += 1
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
        if target.get("director_only"):
            continue
        cue = next((item for item in notes.get(target["chapter"], [])
                    if all(item[k] == target[k] for k in ("line", "speaker", "beat_id"))), None)
        if cue is None:
            raise ValueError("revisit no longer matches the chapter scene")
        cue.update(play=row["play"], avoid=row["avoid"], intent=row["intent"],
                   revisit={"reason":row["reason"], "evidence":row["evidence"]})


def cue_text(cue):
    actor = cue["speaker"] + (" → " + cue["to"] if cue.get("to") else "")
    return " · ".join(filter(None, [f"L{cue['line']}", actor, cue.get("intent"), cue["play"], cue["avoid"]]))


def scene_book(chapters, notes, private_revisits=()):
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
    if private_revisits:
        lines.extend(["## 缺少已定位场景卡的伏笔回看", "",
                      "以下建议只供导演查阅。仍需核实具体发话者和原文行后另行编写场景指令。", ""])
        for row in private_revisits:
            target = row["target"]
            payoff = target["payoff"]
            lines.extend([f"### {target['chapter']} L{target['line']}–{target['end_line']}", "",
                          f"> {target['quote']}", "",
                          f"回收证据 {payoff['chapter']} L{payoff['line']}–{payoff['end_line']} · `{payoff['id']}`", "",
                          row["reason"], "", row["play"], "", row["avoid"], ""])
    return "\n".join(lines)
