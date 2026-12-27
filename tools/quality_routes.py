"""Local QC routing and the text-only handoff for declared intent."""

from collections import defaultdict
from statistics import median

from scene_direction import span_runs


def local_risks(rows, objective, asr, issues):
    """Route existing evidence and highlight relative pacing for human judgment."""
    risks = []
    for issue in issues:
        tier, code = issue["tier"], issue["code"]
        if tier not in {"objective", "asr"}:
            continue
        if code == "long_pause":
            area, route = "pacing", "review_delivery"
        elif tier == "asr":
            area, route = "asr", "verify_transcript"
        elif code in {"unreadable_audio", "duration_mismatch", "incomplete_coverage", "seam_jump", "declared_gap_mismatch",
                      "mostly_silent_run"}:
            area, route = "timing", "inspect_timeline"
        else:
            area, route = "acoustics", "inspect_audio"
        automatic = bool(issue["retryable"] and issue["severity"] == "fail" and issue["run_id"])
        risks.append({**issue, "area": area, "route": "retry_run" if automatic else route})

    acoustic = {item["run_id"]: item for item in objective["coverage"]}
    transcript = {item["run_id"]: item for item in asr["coverage"]}
    # Relative heuristics only. A deliberate change of register is not a defect.
    for prev, row in zip(rows, rows[1:]):
        if prev["speaker"] != row["speaker"]:
            continue
        a, b = (acoustic.get(r["id"], {}) for r in (prev, row))
        for field, count, code in (("active_rms_dbfs", "active_frames", "level_step"),
                                   ("f0_median_hz", "voiced_frames", "pitch_step")):
            if min(a.get(count, 0), b.get(count, 0)) < 15:
                continue
            left, right = a.get(field), b.get(field)
            if left is None or right is None:
                continue
            if (abs(left-right) > 8 if field == "active_rms_dbfs" else max(left,right) > 1.6*min(left,right)):
                risks.append(dict(tier="local", area="acoustics", code=code, route="review_delivery",
                                  severity="review", retryable=False, previous_run_id=prev["id"],
                                  run_id=row["id"], start=row["start"], end=round(row["start"] + row["duration"], 6),
                                  metric=field, previous=left, current=right,
                                  reason="Check the same speaker's change of register or level against scene intent."))
    by_speaker = defaultdict(list)
    for row in rows:
        run_id = row["id"]
        profile = acoustic.get(run_id)
        alignment = transcript.get(run_id)
        if (profile and alignment and not alignment["changes"] and alignment["observed_tokens"] >= 8
                and row["duration"] >= 2 and profile["silence_seconds"] < row["duration"] * .25):
            seconds = row["duration"] - profile["silence_seconds"]
            by_speaker[row["speaker"]].append((row, alignment["observed_tokens"] / seconds))
    for group in by_speaker.values():
        if len(group) < 3:
            continue
        rates = [rate for _, rate in group]
        for index, (row, rate) in enumerate(group):
            baseline = median(rates[:index] + rates[index + 1:])
            if not .60 <= rate / baseline <= 1.65:
                risks.append({"tier": "local", "area": "pacing", "code": "relative_speech_rate",
                              "severity": "review", "route": "review_delivery", "retryable": False,
                              "reason": "Speech rate differs from other measured runs by the same speaker.",
                              "run_id": row["id"], "start": row["start"],
                              "end": round(row["start"] + row["duration"], 6),
                              "tokens_per_active_second": round(rate, 2),
                              "peer_median_tokens_per_active_second": round(baseline, 2),
                              "peer_runs": len(group) - 1})
    return risks


def intent_reviews(plan, rows, gemini, local):
    """Provide audibly observed data and planned targets for independent comparison."""
    windows = {item["scene_id"]: item for item in gemini.get("review_windows", [])}
    observations = {item["scene_id"]: item for item in gemini["coverage"]
                    if item.get("mode") == "blind_observation" and "scene_id" in item}
    reviews = []
    for scene in plan["scenes"]:
        performance = scene.get("performance", {})
        if "intent" not in performance:
            continue
        scene_id, span = scene["id"], performance["review_span"]
        window_rows = span_runs(rows, scene_id, span)
        run_ids = [row["id"] for row in window_rows]
        window = windows.get(scene_id, {})
        evidence = observations.get(scene_id)
        evidence_status = window.get("status", "not_selected")
        review = {"scene_id": scene_id, "review_span": span, "run_ids": run_ids,
                  "target": performance["intent"], "evidence_status": evidence_status,
                  "timeline": [{"run_id": row["id"], "speaker": row["speaker"], "segments": row["segments"],
                                "start": row["start"], "end": round(row["start"] + row["duration"], 6)}
                               for row in window_rows],
                  "local_risks": [risk for risk in local if risk["run_id"] in run_ids or risk["run_id"] is None]}
        if evidence:
            review["evidence_status"] = "observed" if evidence["observation"]["moments"] else "insufficient_evidence"
            review["observed"] = {"clip_sha256": evidence["clip_sha256"], "start": evidence["start"],
                                  "end": evidence["end"], "anchor_runs": evidence["anchor_runs"],
                                  "model_version": evidence["model_version"], "moment_times": "clip_relative",
                                  **evidence["observation"]}
        elif "detail" in window:
            review["evidence_limit"] = window["detail"]
        reviews.append(review)
    return reviews
