"""Map explicit scene review anchors to the text sent to TTS."""
import json

import s3_free
from scene_direction import REVIEW_ANCHORS, validate_scene


def build(plan, runs, profile):
    scenes = [scene for scene in plan["scenes"]
              if isinstance(scene.get("performance"), dict)
              and {"review_span", "delivery_exception"}.intersection(scene["performance"])]
    if not scenes:
        return []
    scene_ids = {scene["id"] for scene in scenes}
    positions = {(run["scene"], item["segment"]): (run, item)
                 for run in runs if run["scene"] in scene_ids for item in run.get("mapping", [])}
    trace = []
    for scene in scenes:
        validate_scene(scene)
        performance = scene["performance"]
        span = performance["review_span"]
        pivot = span["pivot_segment"]
        at = f"{scene['id']}#{pivot}"
        exception = performance.get("delivery_exception")
        delivery = scene["segments"][pivot - 1].get("delivery")
        if exception and delivery:
            raise ValueError(f"{at}: use structured pivot delivery or delivery_exception")
        if not exception and (profile != s3_free.MODEL or not delivery):
            raise ValueError(f"{at}: review_span pivot needs structured delivery compiled by "
                             f"{s3_free.MODEL} or an editorial delivery_exception")
        record = {"scene_id": scene["id"], "status": "editorial_exception" if exception else "compiled",
                  "anchors": {}}
        if exception:
            record["delivery_exception"] = exception
        for role in REVIEW_ANCHORS:
            number = span[f"{role}_segment"]
            segment = scene["segments"][number - 1]
            anchor_at = f"{scene['id']}#{number}"
            occurrence = positions.get((scene["id"], number))
            if occurrence is None:
                raise ValueError(f"{anchor_at}: review_span anchor has no compiled run mapping")
            run, position = occurrence
            start, end = position["start"], position["end"]
            payload_text = run.get("payload", {}).get("text", run["compiled"])
            if (run["speaker"] != segment["speaker"] or number not in run["segments"]
                    or not 0 <= start < end <= len(payload_text)):
                raise ValueError(f"{anchor_at}: review_span anchor has an invalid compiled run mapping")
            compiled = payload_text[start:end]
            anchor = {"segment": number, "speaker": run["speaker"], "run_id": run["id"],
                      "compiled_range": {"start": start, "end": end}, "compiled_text": compiled}
            if direction := segment.get("direction"):
                anchor["direction"] = direction
            if cue := segment.get("delivery"):
                anchor["delivery"] = cue
                anchor["compiled_cue"] = compiled_cue(compiled, cue, anchor_at)
            record["anchors"][role] = anchor
        trace.append(record)
    return trace


def compiled_cue(compiled, delivery, at):
    cue = {}
    if action := s3_free.action_cue(delivery):
        if not compiled.startswith(action):
            raise ValueError(f"{at}: structured delivery action is missing from the compiled request")
        cue["action_prefix"] = action
    if effect := delivery.get("effect"):
        opening, closing = f"<{effect}>", f"</{effect}>"
        start = compiled.find(opening)
        end = compiled.find(closing, start + len(opening))
        if start < 0 or end <= start + len(opening):
            raise ValueError(f"{at}: structured delivery effect is missing from the compiled request")
        cue["effect_span"] = compiled[start:end + len(closing)]
    if not cue:
        raise ValueError(f"{at}: structured delivery produced no cue in the compiled request")
    return cue


def review_markdown(requests, plan_sha256):
    lines = ["# TTS delivery trace", "", f"Plan SHA-256 `{plan_sha256}`",
             f"Model `{requests['model']}` · Compiler `{requests['compiler']}`", ""]
    for scene in requests.get("delivery_trace", []):
        lines += [f"## {scene['scene_id']}", ""]
        if scene["status"] == "editorial_exception":
            lines += ["Editorial exception", "", f"    {scene['delivery_exception']}", ""]
        for role, anchor in scene["anchors"].items():
            span = anchor["compiled_range"]
            lines += [f"### {role.capitalize()} · Segment {anchor['segment']} · Run `{anchor['run_id']}`", "",
                      f"Speaker {anchor['speaker']} · Request text characters {span['start']}–{span['end']}", "",
                      "    " + json.dumps(anchor["compiled_text"], ensure_ascii=False), ""]
            if cue := anchor.get("compiled_cue"):
                lines += ["Compiled cue", "", "    " + json.dumps(cue, ensure_ascii=False), ""]
    return "\n".join(lines)
