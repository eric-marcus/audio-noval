"""Scene performance notes, bounded character memory, and priority QC runs."""

from collections import defaultdict

from pipeline_contract import file_sha256, local_path, read_json, sha256, validate_schema


MAX_FOCUS_RUNS = 6
MAX_MEMORY_CHARS = 180
REVIEW_ANCHORS = ("setup", "pivot", "response")
SCENE_PROMPT = (
    "For a meaningful arc add scene performance: {beat:calm|rise|turn|climax|release,"
    "opening_emotion,closing_emotion,tension_start:1..5,tension_end:1..5,"
    "pivot_segment?:1-based,roles?:[{speaker,subtext,continuity?}]}. "
    "Give up to 8 speaking roles distinct unspoken intents and stable vocal habits. "
    "Carry vocal identity forward, let emotion evolve with SOURCE, and cue only meaningful changes. "
    "Prior performance memory is historical reference. "
)


def normalize_scene(project, scene):
    performance = scene.get("performance")
    if not isinstance(performance, dict) or not isinstance(performance.get("roles"), list):
        return
    for role in performance["roles"]:
        speaker = role.get("speaker") if isinstance(role, dict) else None
        if isinstance(speaker, str):
            role["speaker"] = project.aliases.get(speaker, speaker)


def prune_roles(scene):
    performance = scene.get("performance", {})
    if "roles" not in performance:
        return
    speakers = {segment["speaker"] for segment in scene["segments"]}
    roles = [role for role in performance["roles"] if role["speaker"] in speakers]
    if roles:
        performance["roles"] = roles
    else:
        del performance["roles"]


def boundaries(scene):
    """Return the explicit join just before each requested segment."""
    raw = (scene.get("performance") or {}).get("boundaries", [])
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError("invalid performance boundaries")
    joins = {}
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"before_segment", "kind", "gap_ms"}:
            raise ValueError("invalid performance boundary fields")
        index = item["before_segment"]
        if (type(index) is not int or not 2 <= index <= len(scene["segments"]) or index in joins
                or type(item["gap_ms"]) is not int or not 40 <= item["gap_ms"] <= 1500
                or item["kind"] not in ("reaction", "turn", "pace")):
            raise ValueError("invalid or duplicate performance boundary")
        joins[index] = item
    return joins


def validate_scene(scene):
    performance = scene.get("performance")
    if performance is None:
        return
    boundaries(scene)
    roles = performance.get("roles", [])
    pivot = performance.get("pivot_segment")
    if pivot is not None and pivot > len(scene["segments"]):
        raise ValueError(f"{scene['id']} performance pivot is outside the scene's segments")
    if "review_span" in performance:
        span = performance["review_span"]
        keys = [f"{anchor}_segment" for anchor in REVIEW_ANCHORS]
        if not isinstance(span, dict) or set(span) != set(keys):
            raise ValueError(f"{scene['id']} review_span requires setup, pivot and response anchors")
        setup, turning_point, response = (span[key] for key in keys)
        if (any(type(number) is not int for number in (setup, turning_point, response)) or
                not 1 <= setup < turning_point < response <= len(scene["segments"])):
            raise ValueError(f"{scene['id']} review_span anchors must be in bounds and ordered setup < pivot < response")
        if pivot is not None and pivot != turning_point:
            raise ValueError(f"{scene['id']} performance pivot_segment disagrees with review_span")
    roster = {segment["speaker"] for segment in scene["segments"]}
    speakers = {role["speaker"] for role in roles}
    if speakers - roster or len(speakers) != len(roles):
        raise ValueError(f"{scene['id']} performance roles must be unique speakers in the scene")
    notes = [performance[key] for key in ("opening_emotion", "closing_emotion")]
    if "intent" in performance:
        intent = performance["intent"]
        if ("review_span" not in performance or not isinstance(intent, dict)
                or set(intent) != {"task", "goal", "audible", "avoid"}
                or any(not isinstance(v, str) or not v.isprintable() for v in intent.values())
                or intent["audible"].strip() == intent["avoid"].strip()):
            raise ValueError("performance intent requires a review_span and distinct audible and avoid criteria")
        notes.extend(intent.values())
    if "delivery_exception" in performance:
        if "review_span" not in performance:
            raise ValueError(f"{scene['id']} delivery_exception requires review_span")
        exception = performance["delivery_exception"]
        if not isinstance(exception, str) or not exception.isprintable() or len(exception) > 180:
            raise ValueError(f"{scene['id']} delivery_exception must be plain text of at most 180 characters")
        notes.append(exception)
    for role in roles:
        notes.extend(role[key] for key in ("subtext", "continuity") if key in role)
    if any(not isinstance(note, str) or not note.strip() or
           any(mark in note for mark in ("\n", "\r", "<", ">", "[", "]")) for note in notes):
        raise ValueError(f"{scene['id']} performance notes must be nonblank plain text on one line")


def span_runs(rows, scene_id, span):
    """Find the runs that intersect the inclusive setup-to-response segment range."""
    return [row for row in rows if row["id"].split("#", 1)[0] == scene_id
            and any(span["setup_segment"] <= index <= span["response_segment"] for index in row["segments"])]


def _listening_sensitive(segment):
    """Recognize actual structured controls and a validated dialogue edit, not intent alone."""
    delivery = segment.get("delivery") or {}
    if set(delivery) == {"action"} and delivery["action"] in ("warn", "urgent"):
        return True
    if set(delivery) == {"focus", "effect"} and delivery["effect"] in ("fast", "soft"):
        focus = delivery["focus"]
        text = segment.get("text", "")
        if (isinstance(focus, str) and focus.strip() and text.find(focus) >= 0
                and text.find(focus) == text.rfind(focus)):
            return True
    edit = segment.get("particle")
    # The caller's plan validation has already checked source and authorization.
    return (isinstance(edit, dict) and segment.get("speaker") != "narrator"
            and isinstance(edit.get("original"), str) and bool(edit["original"])
            and edit["original"] != segment.get("text"))


def focus_runs(plan, manifest):
    """Select one review target for each priority scene, up to the chapter cap."""
    rows = defaultdict(list)
    for run in manifest.get("runs", manifest.get("scenes", [])):
        rows[run["id"].split("#", 1)[0]].append(run)

    priorities = {"climax": 0, "turn": 1, "rising_tension": 2,
                  "emotional_shift": 3, "expressive_delivery": 4, "review_span": 5,
                  "listening_sensitive": 6}
    # The listening study covered Chinese dialogue. Preflight and final renders
    # use the same approved plan and segment mapping (not new voice permissions).
    chinese = (plan.get("language") or "").replace("_", "-").split("-")[0].lower() == "zh"
    selected = []
    for position, scene in enumerate(plan["scenes"]):
        scene_runs = rows[scene["id"]]
        eligible = [run for run in scene_runs if run.get("status", "ok") == "ok"
                    and run.get("rework_status", "complete") == "complete"]
        arc = scene.get("performance", {})
        span = arc.get("review_span")
        if not eligible and span is None:
            continue
        beat = arc.get("beat")
        reason = None
        if beat in ("climax", "turn"):
            reason = beat
        elif beat == "rise" or arc.get("tension_end", 0) > arc.get("tension_start", 0):
            reason = "rising_tension"
        elif arc and arc["opening_emotion"].strip().casefold() != arc["closing_emotion"].strip().casefold():
            reason = "emotional_shift"

        cue_strength = {}
        for index, segment in enumerate(scene["segments"], 1):
            delivery = segment.get("delivery", {})
            cue_strength[index] = 2 if delivery.get("intensity") == "strong" else bool(delivery)
        strongest = max((cue_strength.get(index, 0) for run in eligible for index in run["segments"]), default=0)
        if reason is None and strongest == 2:
            reason = "expressive_delivery"
        if span is not None:
            reason = reason or "review_span"
            selected.append((priorities[reason], position, {
                "scene_id": scene["id"], "review_span": dict(span), "reason": reason,
                "run_ids": [run["id"] for run in span_runs(scene_runs, scene["id"], span)],
            }))
            continue
        if reason is None and chinese:
            sensitive = {index for index, segment in enumerate(scene["segments"], 1)
                         if _listening_sensitive(segment)}
            # Do not spend a focus slot on an unrelated pivot or failed take.
            # This is lower priority than every existing focus and explicit span.
            eligible = [run for run in eligible if sensitive.intersection(run["segments"])]
            if eligible:
                reason = "listening_sensitive"
        if reason is None:
            continue

        pivot = arc.get("pivot_segment")
        if pivot is None:
            pivot = ((len(scene["segments"]) + 1) // 2
                     if reason in ("climax", "turn") else len(scene["segments"]))
            run = min(eligible, key=lambda row: (
                -max(cue_strength.get(index, 0) for index in row["segments"]),
                min(abs(index - pivot) for index in row["segments"]),
            ))
        else:
            run = min(eligible, key=lambda row: min(abs(index - pivot) for index in row["segments"]))
        selected.append((priorities[reason], position, {"run_id": run["id"], "reason": reason}))
    focus = [item for _, _, item in sorted(selected)[:MAX_FOCUS_RUNS]]
    # Only new intent-aware Chinese plans. No displacement of required windows,
    # no dependence on timing (preview and the final mix must agree).
    if chinese and len(focus) < MAX_FOCUS_RUNS and any(
            "intent" in s.get("performance", {}) for s in plan["scenes"]):
        occupied = {pos for _, pos, _ in selected}
        ordinary = [(row, sum(len(scene["segments"][i-1]["text"]) for i in row["segments"]))
                    for pos, scene in enumerate(plan["scenes"]) if pos not in occupied
                    for row in rows[scene["id"]] if row.get("status", "ok") == "ok"
                    and row.get("rework_status", "complete") == "complete"]
        narration = [(r, size) for r, size in ordinary if r.get("speaker") == "narrator"]
        if narration:
            longest = max(narration, key=lambda pair: pair[1])
            focus.append({"run_id": longest[0]["id"], "reason": "narration_stamina"})
            ordinary.remove(longest)
        if ordinary and len(focus) < MAX_FOCUS_RUNS:
            seed = plan.get("source", {}).get("sha256", "")
            row, _ = min(ordinary, key=lambda pair: sha256((seed + pair[0]["id"]).encode()))
            focus.append({"run_id": row["id"], "reason": "ordinary_sample"})
    return focus


def approved_chapter(builder, chapter):
    """Read only a current accepted revision, with its asset and input bindings."""
    from revision_control import checked, current, version

    project = builder.project
    reference = current(project, chapter)
    if not reference:
        return None
    accepted = version(project, chapter, reference)
    plan = read_json(checked(project, accepted["plan"]))
    validate_schema(plan, "plan")
    raw, _ = project.source(chapter)
    expected_source = {"path": chapter["source"], "sha256": sha256(raw)}
    if (plan.get("project_id") != project.id or plan.get("chapter_id") != chapter["id"] or
            plan.get("source") != expected_source or plan.get("bible_sha256") != builder.bible_sha or
            "workflow" in plan):
        raise ValueError("accepted performance was produced for different source, Bible or workflow")
    review = read_json(checked(project, accepted["review"]))
    if (review.get("decision") != "approved" or
            review.get("plan_sha256") != accepted["plan"]["sha256"] or
            review.get("run_sha256") != accepted["run"]["sha256"] or
            review.get("audio", {}).get("sha256") != accepted["audio"]["sha256"]):
        raise ValueError("accepted performance review does not bind the plan, run and audio")
    return plan, reference


def load_accepted(builder, chapter):
    member = chapter["id"]
    if member not in builder.performance_assets:
        try:
            builder.performance_assets[member] = approved_chapter(builder, chapter), False
        except (OSError, ValueError, KeyError, TypeError):
            builder.performance_assets[member] = None, True
    return builder.performance_assets[member]


def analysis_entry(builder, member, speaker, verified, before_line=None):
    document = builder.analysis(member)
    if not document:
        return None
    project = builder.project
    chapter_id = member["id"]
    snapshots = []
    for snapshot in document["characters"]:
        if project.aliases.get(snapshot["name"], snapshot["name"]) != speaker:
            continue
        at = snapshot.get("as_of_line")
        if before_line is not None and (at is None or at >= before_line):
            continue
        if len(snapshot["voice_profile"]) > MAX_MEMORY_CHARS:
            continue
        evidence = snapshot["evidence"]
        if not evidence or any(ref["chapter_id"] != chapter_id for ref in evidence):
            continue
        snapshots.append((at if at is not None else float("inf"), snapshot))
    if not snapshots:
        return None
    _, snapshot = max(snapshots, key=lambda item: item[0])
    reference = builder.analysis_refs[chapter_id]
    if chapter_id not in verified:
        if file_sha256(local_path(project.root, reference["path"])) != reference["sha256"]:
            raise ValueError("performance analysis changed while preparing context")
        bible_reference = (builder.bible or {}).get("chapters", {}).get(chapter_id, {})
        if "sha256" in bible_reference and reference != bible_reference:
            raise ValueError("performance analysis differs from the approved Bible")
        verified.add(chapter_id)
    at = snapshot.get("as_of_line")
    return {"basis": "source_analysis", "carry": snapshot["voice_profile"], "as_of_line": at}, reference


def accepted_entry(project, asset, speaker):
    plan, reference = asset
    voice = plan["voices"].get(speaker)
    if 'stages' in project.voices[speaker]:
        # A prior actor's vocal habits cannot become a later-stage instruction.
        return None
    if not voice or voice["id"] != project.voices[speaker]["id"]:
        return None
    for scene in reversed(plan["scenes"]):
        arc = scene.get("performance", {})
        for role in arc.get("roles", []):
            if (role["speaker"] == speaker and role.get("continuity") and
                    len(role["continuity"]) <= MAX_MEMORY_CHARS):
                return {"basis": "accepted_audio", "carry": role["continuity"],
                        "as_of_line": scene.get("source_range", {}).get("end_line")}, reference
    return None


def memory_support(builder, chapter, active, start):
    """Find one evidence-backed performance memory per currently active role."""
    if not builder.budget["max_support_chars"]:
        return [], [], {}
    project = builder.project
    chapters = project.data["chapters"]
    order = {item["id"]: index for index, item in enumerate(chapters)}
    position = order[chapter["id"]]
    lookback = builder.budget["previous_chapters"]
    latest = chapters[max(0, position - lookback):position]
    profile_refs = defaultdict(set)
    if lookback:
        for name, profile in (builder.bible or {}).get("characters", {}).items():
            speaker = project.aliases.get(name, name)
            if speaker in active:
                profile_refs[speaker].update(member for member in profile.get("profile_refs", [])
                                             if member in order and order[member] < position)

    items, references, skipped, verified = [], [], set(), set()
    for speaker in sorted(active):
        earlier = {member["id"] for member in latest}
        earlier.update(sorted(profile_refs[speaker], key=order.__getitem__, reverse=True)[:lookback])
        prior = [chapters[order[member]] for member in sorted(earlier, key=order.__getitem__, reverse=True)]
        # Favor listening-approved continuity over inferred delivery. Current
        # chapter approvals are excluded, even when a prior revision exists.
        entry = None
        for member in prior:
            asset, stale = load_accepted(builder, member)
            if stale:
                skipped.add(member["id"])
            if asset:
                entry = accepted_entry(project, asset, speaker)
            if entry:
                break
        if entry is None:
            for member in [chapter, *prior]:
                try:
                    entry = analysis_entry(builder, member, speaker, verified, start if member == chapter else None)
                except (OSError, ValueError):
                    skipped.add(member["id"])
                if entry:
                    break
        if entry:
            memory, reference = entry
            items.append({"kind": "performance_memory", "speaker": speaker, "chapter_id": member["id"],
                          **memory, "evidence": reference})
            evidence = {"kind": "performance_memory", "chapter_id": member["id"], **reference}
            if evidence not in references:
                references.append(evidence)
    omitted = {"stale_performance_memory": len(skipped)} if skipped else {}
    return items, references, omitted
