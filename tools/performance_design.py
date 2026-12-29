"""Audible scene targets, director checks and project-local listening evidence."""
from collections import Counter

from execution_control import digest
from pipeline_contract import file_sha256, local_path, read_json, write_json


# R3 edges are direct comparisons only. No transitive ranking or voice permission.
LESSONS = {
    "pressure": ("keep the pressured phrase clear", "rushed ending", "fast", 0),
    "comfort": ("steady reassurance", "weakness", None, 1),
    "danger": ("decisive warning", "softened danger", "warn", 2),
    "bad_news": ("hesitation then gravity", "cheerful lift", None, 3),
    "warmth": ("familiar request", "complaint", None, 4),
    "urgent_question": ("urgent but intelligible", "dropped words", "urgent", 5),
}
NARRATION = ("objective", "perception", "suspense", "action", "reveal", "aftermath")
DESIGN_PROMPT = (
    "For each turn/climax keep the setup, pivot and response together. Give every review_span a "
    "performance.intent {task,goal,audible,avoid}: immediate objective, audible change and specific misreading "
    "to avoid. task: " + "|".join((*LESSONS, *NARRATION, "other")) +
    ". Narration: preserve flowing prose, change perspective or pace at discoveries, settle after impact. "
    "Only at meaningful joins set performance.boundaries [{before_segment:2 or later,kind:reaction|turn|pace,"
    "gap_ms:40..1500}] to split even one speaker and replace the inserted gap. Never speak notes.\n"
)


def check_generated_design(project, body):
    from director_reading import uses_chinese_s3
    if not uses_chinese_s3(project):
        return
    for scene in body["scenes"]:
        arc = scene.get("performance") or {}
        if (arc.get("beat") in ("turn", "climax") or "review_span" in arc) and not (
                arc.get("intent") and arc.get("review_span")):
            raise ValueError("generated turn/climax or review_span requires performance intent and three anchors")


def checklist(plan):
    result = []
    for scene in plan["scenes"]:
        arc = scene.get("performance", {})
        if "intent" not in arc:
            continue
        span = arc["review_span"]
        pivot = scene["segments"][span["pivot_segment"] - 1]
        result.append(dict(scene=scene["id"], intent=arc["intent"], review_span=span,
                           speaker=pivot["speaker"], delivery=pivot.get("delivery"),
                           plain_reason=arc.get("delivery_exception"), boundaries=arc.get("boundaries", [])))
    return result


def check_review(plan, review):
    expected = {row["scene"] for row in checklist(plan)}
    rows = review.get("performance_checks", [])
    if (len(rows) != len(expected) or {r["scene"] for r in rows} != expected or
            any(not r[key].strip() for r in rows for key in ("story", "audibility", "execution"))):
        raise ValueError("director performance_checks must explain story, audibility and execution once per intent scene")


def windows(plan, run):
    from scene_direction import span_runs
    output = {}
    for row in checklist(plan):
        group = span_runs(run["runs"], row["scene"], row["review_span"])
        if not group:
            raise ValueError("missing performance window")
        output[row["scene"]] = {**row, "start": group[0]["start"],
                                "end": min(run["duration"], round(group[-1]["start"] + group[-1]["duration"], 3))}
    return output


def validate_outcomes(plan, review, run):
    from production_quality import covered
    targets = windows(plan, run)
    heard = review.get("scene_outcomes", [])
    seen = set()
    for item in heard:
        scene = item["scene"]
        if scene not in targets or scene in seen:
            raise ValueError("unknown or duplicate listening scene")
        seen.add(scene)
        target = targets[scene]
        if item["fit"] != "pending" and (not item["evidence"].strip() or not covered(
                review["listened_ranges"], target["start"], target["end"])):
            raise ValueError("scene outcomes need evidence and full setup to response listening coverage")
    if review["decision"] == "approved" and (seen != targets.keys() or any(r["fit"] != "pass" for r in heard)):
        raise ValueError("audio approval requires confirmed scene outcomes for each performance intent")


def scene_cards(allowed, archive):
    cards = {}
    for task, (goal, avoid, control, line) in LESSONS.items():
        edges = [r["edge"] + "→" + r["version"] for r in archive["candidates"] if r["line"] == line]
        cards[task] = dict(goal=goal, avoid=avoid, direct_edges=edges,
                           eligible_control=control if control in allowed else None,
                           status="local_only" if edges else "inconclusive")
    for task in NARRATION:
        cards[task] = dict(status="untested", eligible_control=None)
    return cards


def record_outcomes(project, plan, run, review, path):
    """Only named, audio-bound human reviews. Never add a control to an allowlist."""
    from director_reading import uses_chinese_s3
    if not review.get("scene_outcomes") or not uses_chinese_s3(project):
        return
    from s3_free_benchmark import protocol
    from preproduction import file_ref
    for target in windows(plan, run).values():
        row = next((r for r in review["scene_outcomes"] if r["scene"] == target["scene"]), None)
        if not row or row["fit"] == "pending":
            continue
        if target["intent"]["task"] not in (*LESSONS, *NARRATION, "other"):
            continue
        speaker = target["speaker"]
        if 'stages' in project.voices.get(speaker, {}):
            # Do not attribute a later actor's evidence to the first-stage ID.
            continue
        profile = protocol(project, speaker)
        if (plan["voices"][speaker]["id"] != profile["voice"] or run["model"] != profile["model"]
                or run["config"].get("compile", {}).get("profile") != profile["model"]
                or run["config"].get("request") != profile["request"]):
            continue
        cue = target["delivery"] or {}
        data = dict(profile=digest(profile), review=file_ref(project, path), scene=row["scene"],
                    audio=review["audio"], task=target["intent"]["task"], fit=row["fit"],
                    control=cue.get("effect") or cue.get("action") or "plain",
                    start=target["start"], end=target["end"])
        write_json(project.output / "scene-evidence" / data["profile"] / (digest(data) + ".json"), data)


def history(project, profile):
    """Count distinct audio observations, treating conflicting decisions as uncertain."""
    key = digest(profile)
    seen = {}
    for path in sorted((project.output / "scene-evidence" / key).glob("*.json")):
        item = read_json(path)
        if digest(item) != path.stem or item["profile"] != key:
            raise ValueError("scene evidence changed")
        ref = item["review"]
        review_path = local_path(project.root, ref["path"])
        if file_sha256(review_path) != ref["sha256"]:
            raise ValueError("scene listening review changed")
        review = read_json(review_path)
        if (review["audio"] != item["audio"] or not any(
                r["scene"] == item["scene"] and r["fit"] == item["fit"] for r in review["scene_outcomes"])):
            raise ValueError("mismatched scene evidence")
        identity = (item["audio"]["sha256"], item["start"], item["end"], item["task"], item["control"])
        seen.setdefault(identity, set()).add(item["fit"])
    totals = {}
    for (_, _, _, task, control), values in seen.items():
        verdict = next(iter(values)) if len(values) == 1 else "uncertain"
        totals.setdefault(task, {}).setdefault(control, Counter())[verdict] += 1
    return totals
