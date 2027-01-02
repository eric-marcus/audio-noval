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


def scene_screen(project, scope, policy, audio, plan, rows, local, work, issues, ready):
    """One complete scene per request. Only native mix bounds locate the evidence."""
    import audio_measurements
    import dots_audio

    roles = policy.get("roles")
    tier = dict(policy=policy, timing="native_scene_bounds_only", budget_seconds=policy["seconds"],
                charged_seconds=0, coverage=[], status="blocked")
    if not roles:
        tier.update(model=dots_audio.MODEL, astra_queue=[])
    if not ready:
        return tier
    previous = {}
    for scene in plan["scenes"]:
        sid = scene["id"]
        members = [r for r in rows if r["scene"] == sid]
        ids = [r["id"] for r in members]
        start = members[0]["start"]
        end = members[-1]["start"] + members[-1]["duration"]
        arc = scene.get("performance", {})
        entry = dict(scene_id=sid, run_ids=ids, start=start, end=end,
                     local_codes=sorted({r["code"] for r in local if r["run_id"] in [None, *ids]}))
        reasons = []
        nominated = roles.get("critical_scenes", {}).get(scope, []) if roles else policy["critical_scenes"]
        if sid in nominated or arc.get("beat") == "climax":
            reasons.append("critical_scene")
        if set(ids).intersection(policy.get("material_runs", [])):
            reasons.append("material_risk")
        if roles:
            entry["receipts"] = []
            for seg in scene["segments"]:
                speaker = seg["speaker"]
                stage = (seg.get("voice_presentation"), seg.get("voice_id"))
                if speaker in roles["critical_speakers"] and speaker not in previous:
                    reasons.append("critical_speaker")
                if speaker in previous and previous[speaker] != stage:
                    reasons.append("presentation_change")
                previous[speaker] = stage
            if ("asr_mismatch" in entry["local_codes"] and
                    set(entry["local_codes"]) & {"long_pause","relative_speech_rate","level_step"}):
                reasons.append("combined_local_risk")
        if reasons and not roles:
            entry["status"] = "direct_review"
        elif end - start > (roles["max_scene_seconds"] if roles else 60):
            entry["status"] = "context_limit"
        elif tier.get("paused"):
            entry["status"] = "pending"
        else:
            clip = work / "scene.wav"
            try:
                seconds = audio_measurements.extract(audio, clip, start, end)
            except audio_measurements.AudioError:
                entry["status"] = "extraction_hold"
            else:
                context = dict(id=sid, lines=[s["text"] for s in scene["segments"]], intent=arc)
                if roles:
                    context["speakers"] = [s["speaker"] for s in scene["segments"]]
                sequence = ["dots"]
                if roles:
                    sequence = ["expedited"] if reasons else ["daily", "expedited"]
                for role in sequence:
                    receipt = dots_audio.listen(project, scope, context, clip, seconds,
                        policy["seconds"] - tier["charged_seconds"], role=role,
                        route=roles[role] if roles else None)
                    tier["charged_seconds"] += receipt["charged_seconds"]
                    entry["status"] = receipt["status"]
                    if roles:
                        entry["receipts"].append(receipt)
                    else:
                        entry.update(receipt)
                    if receipt["status"] != "observed":
                        tier["paused"] = receipt["status"]
                        break
                    verdict = receipt["observation"]["verdict"]
                    if verdict == "major":
                        reasons.append("major_defect")
                    if role == "daily" and verdict in ("major","uncertain"):
                        reasons.append("daily_" + verdict)
                        continue
                    break
        if reasons and not roles:
            tier["astra_queue"].append(dict(scene_id=sid, run_ids=ids, start=start, end=end, reasons=reasons))
            route = "astra"
        elif entry["status"] != "observed":
            route = "hold"
        elif entry["local_codes"] or verdict != "clear" or "major_defect" in reasons:
            route = "verify_evidence"
        else:
            route = "routine"
        entry["route"] = route
        entry["reasons"] = sorted(set(reasons))
        tier["coverage"].append(entry)
        if route != "routine":
            issues.append(dict(tier="listening" if roles else "dots", severity="review", code=route,
                               reason=entry["status"], run_id=ids[0], start=start, end=end, retryable=False))
    tier["status"] = "review" if any(e["route"] != "routine" for e in tier["coverage"]) else "pass"
    return tier


def production_config(args):
    """Resolve trusted installation settings once per CLI invocation, outside signed book data."""
    import json
    import os
    import re
    import sys
    from pathlib import Path
    import local_asr
    from pipeline_contract import read_json, file_sha256

    if hasattr(args, "listening"):
        return
    args.listening = None
    path = os.getenv("AUDIOBOOK_QUALITY_FILE")
    if not path:
        if getattr(args, "listening_seconds", None) is not None:
            raise ValueError("configure AUDIOBOOK_QUALITY_FILE before allocating listening seconds")
        return
    cfg = read_json(Path(path))
    scenes = cfg.pop("critical_scenes", {}) if isinstance(cfg,dict) else {}
    if not isinstance(scenes, dict) or any(not isinstance(ids, list) or any(
            not isinstance(s, str) or not s.strip() for s in ids) for ids in scenes.values()):
        raise ValueError("expected chapter to scene ID lists")
    maximum = cfg.pop("max_scene_seconds", 60) if isinstance(cfg,dict) else None
    if type(maximum) is not int or not 1 <= maximum <= 600:
        raise ValueError("set a supported complete scene limit in seconds (1..600)")
    if (not isinstance(cfg, dict) or set(cfg) != {"version","tinyasr","daily","expedited","critical_speakers"}
            or cfg["version"] != 1 or not isinstance(cfg["critical_speakers"], list)
            or any(not isinstance(k,str) or not k.strip() for k in cfg["critical_speakers"])):
        raise ValueError("invalid listening configuration")
    if getattr(args, "observe_extra_takes", False) or getattr(args, "extra_take_percent", 0):
        raise ValueError("alternate-take observation uses the legacy contract")
    if args.gemini_seconds and not getattr(args, "task_id", None):
        raise ValueError("use --listening-seconds for configured review roles")
    if getattr(args, "listening_seconds", None) is not None:
        args.gemini_seconds = args.listening_seconds
    for role in ("daily", "expedited"):
        route = cfg[role]
        if (not isinstance(route,dict) or route.get("audio_artistic") is not True
                or any(not isinstance(route.get(k),str) or not re.fullmatch(r"[A-Za-z0-9_.-]+",route[k])
                       for k in ("provider","model"))):
            raise ValueError("each listening role needs an authorized audio-artistic model")
        keys = {"transport","provider","model","audio_artistic"}
        if route.get("transport") == "worker" and set(route) == keys | {"executable"}:
            exe = Path(route["executable"])
            if not exe.is_absolute() or not exe.is_file() or not os.access(exe,os.X_OK):
                raise ValueError("trusted listening worker unavailable")
            route["sha256"] = file_sha256(exe)
        else:
            import dots_audio
            if (set(route) != keys or route["transport"] != "dots" or
                    (route["provider"],route["model"]) != ("dots", dots_audio.MODEL)):
                raise ValueError("unsupported audio transport binding")
    if all(cfg["daily"][k] == cfg["expedited"][k] for k in ("provider","model")):
        raise ValueError("independent escalation requires a different audio model")
    tiny = cfg.pop("tinyasr")
    if not isinstance(tiny,dict) or set(tiny) != {"binary","model","vad"} or any(
            not isinstance(p,str) or not Path(p).is_absolute() for p in tiny.values()):
        raise ValueError("configure absolute TinyASR asset paths")
    if args.asr_command is None:
        args.asr_command = json.dumps([sys.executable, local_asr.__file__, "--engine","tinyasr",
            "--language","zh","--binary",tiny["binary"],"--model",tiny["model"],"--vad",tiny["vad"],"{audio}"])
    cfg["critical_scenes"] = scenes
    cfg["max_scene_seconds"] = maximum
    args.listening = cfg
