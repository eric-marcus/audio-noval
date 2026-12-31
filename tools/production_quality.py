"""Human production acceptance bound to exact delivered audio and selected takes.

These checks validate evidence and versions, not subjective acoustic quality.
No model or voice-similarity score can fill in a human listening decision.
"""
import json
import shutil
import uuid
from pathlib import Path

from pipeline_contract import (
    atomic_write,
    file_sha256,
    local_path,
    sha256,
    validate_schema,
    write_json,
)
from preproduction import relative

CRITERIA = {
    "fidelity": "逐句对照原文与剧本：内容、发话归属、重复、漏字及多字。",
    "identity": "角色辨识度、声音锁和口音稳定；情绪变化时仍能辨认角色。",
    "acting": "表演意图、潜台词、情绪递进与收放；避免平读、机械模仿和全程用力。",
    "pronunciation": "专名、多音字、断句、重音和清晰度符合已确认口径。",
    "pacing": "场景推进、呼吸、停顿和张弛；连接处不生硬，长听不疲劳。",
    "continuity": "跨 run/场景的情绪、距离、音量和声线衔接；说明与既有章节/参考的比较。",
    "sound_design": "空间、环境、音乐和留白服务叙事；可有意采用干声，说明选择及听感。",
    "mix": "最终文件可播放；响度、峰值、噪声、削波、接缝、声像和人声可懂度。",
}


def snapshot(project, chapter, plan, plan_sha, run_dir):
    from processed_casting import guard_future_use
    guard_future_use(project,plan)
    directory = local_path(project.root, run_dir)
    accepted_copy = False
    if not directory.is_relative_to(project.plan_path(chapter).parent / "renders"):
        from revision_control import checked, current, version
        reference = current(project, chapter)
        approved = version(project, chapter, reference) if reference else None
        if not approved or directory != checked(project, approved["manifest"]).parent:
            raise ValueError("quality run directory must belong to this chapter's renders or current accepted version")
        accepted_copy = True
    raw = (directory / "run.json").read_bytes()
    run = json.loads(raw)
    validate_schema(run, "run")
    for key, value in (("project_id", project.id), ("chapter_id", chapter["id"]),
                       ("plan_sha256", plan_sha), ("source_sha256", plan["source"]["sha256"])):
        if run[key] != value:
            raise ValueError(f"audio run {key} does not match current plan")
    if run["status"] != "ok" or run["duration"] <= 0:
        raise ValueError("quality requires a complete successful render")
    if run.get("rework_status", "complete") != "complete":
        raise ValueError("requested rework is incomplete even though fallback audio is playable")
    if run.get("render_manifest_sha256") and file_sha256(directory / "manifest.json") != run["render_manifest_sha256"]:
        raise ValueError("render manifest changed after run publication")
    from fish_audiobook import plan_runs
    expected = plan_runs(plan, run["config"].get("compile", {"speaker_tag":True}))
    rows = run["runs"]
    if len(rows) != len(expected):
        raise ValueError("render does not cover every plan run")
    previous_end = 0
    for row, wanted in zip(rows, expected):
        if any(row[k] != wanted[k] for k in ("id", "speaker", "segments")):
            raise ValueError("render run order/speakers/segments differ from plan")
        if row["status"] != "ok" or not row["take"] or row["take"] < 1:
            raise ValueError("quality requires a selected successful take for every run")
        if row["start"] is None or row["duration"] is None or row["duration"] <= 0:
            raise ValueError("render run has no valid audio timeline")
        if row["start"] < previous_end - 0.002:
            raise ValueError("render run timeline overlaps or is out of order")
        previous_end = row["start"] + row["duration"]
        if previous_end > run["duration"] + 0.15:
            raise ValueError("render run extends beyond final audio duration")
    audio = local_path(project.root, run["audio"])
    if accepted_copy:
        audio = directory / Path(run["audio"]).name
    if not audio.is_relative_to(directory) or not audio.is_file() or audio.stat().st_size == 0:
        raise ValueError("final audio must be a nonempty file inside this render directory")
    binding = {"project_id": project.id, "chapter_id": chapter["id"], "plan_sha256": plan_sha,
               "run_sha256": sha256(raw), "audio": {"path": run["audio"], "sha256": file_sha256(audio)}}
    return directory, run, binding


def check_range(item, duration):
    if not 0 <= item["start"] < item["end"] <= duration:
        raise ValueError("listening evidence range is outside final audio")


def covered(ranges, start, end):
    cursor = start
    for item in sorted(ranges, key=lambda r: (r["start"], r["end"])):
        if item["start"] > cursor + 0.001:
            break
        cursor = max(cursor, item["end"])
        if cursor >= end - 0.001:
            return True
    return False


def validate_review(review, binding, run, plan=None):
    validate_schema(review, "listening-review")
    for key, value in binding.items():
        if review[key] != value:
            raise ValueError(f"listening review {key} changed; review this audio version again")
    if not review["reviewer"].strip():
        raise ValueError("listening review requires a named human reviewer")
    for item in review["listened_ranges"]:
        check_range(item, run["duration"])
    for name, check in review["checks"].items():
        for evidence in check["evidence"]:
            check_range(evidence, run["duration"])
            if not covered(review["listened_ranges"], evidence["start"], evidence["end"]):
                raise ValueError(f"{name} evidence was not included in listened_ranges")
        if check["status"] != "pending" and (not check["note"].strip() or not check["evidence"]):
            raise ValueError(f"{name} needs a listening note and timed evidence")
    rows = {row["id"]: row for row in run["runs"]}
    for issue in review["issues"]:
        check_range(issue, run["duration"])
        row = rows.get(issue["run_id"])
        if row is None:
            raise ValueError("listening issue points to a missing run")
        if issue["end"] <= row["start"] or issue["start"] >= row["start"] + row["duration"]:
            raise ValueError("listening issue time does not overlap its run")
    if plan is not None:
        from performance_design import validate_outcomes
        validate_outcomes(plan, review, run)
    blockers = [name for name, check in review["checks"].items() if check["status"] != "pass"]
    if not covered(review["listened_ranges"], 0, run["duration"]):
        blockers.append("full_listen")
    if any(issue["status"] == "open" for issue in review["issues"]):
        blockers.append("open_issues")
    if review["decision"] == "approved" and blockers:
        raise ValueError("audio approval blocked by: " + ", ".join(blockers))
    if review["decision"] != "approved":
        blockers.append("human_approval")
    return blockers


def operate(project, chapter, plan, plan_sha, args, result):
    directory, run, binding = snapshot(project, chapter, plan, plan_sha, args.run_dir)
    if args.command == "quality-template":
        review = {"schema_version": "1.0", **binding, "reviewer": "", "decision": "pending",
                  "listened_ranges": [], "checks": {name: {"status": "pending", "note": "", "evidence": []}
                                                    for name in CRITERIA}, "issues": []}
        from performance_design import windows
        targets = windows(plan, run)
        if targets:
            review["scene_outcomes"] = [dict(scene=scene, fit="pending", evidence="") for scene in targets]
        validate_schema(review, "listening-review")
        path = directory / "listening" / f"template-{uuid.uuid4().hex}.json"
        write_json(path, review)
        guide = path.with_suffix(".guide.json")
        write_json(guide, {"performance_windows": targets, "criteria": CRITERIA, "duration": run["duration"],
                          "runs": [{k: row[k] for k in ("id", "speaker", "take", "start", "duration")}
                                   for row in run["runs"]]})
        result["artifacts"].update(review=relative(project, path), guide=relative(project, guide),
                                    audio=binding["audio"]["path"])
        result["metrics"].update(ready=False, duration=run["duration"], run_sha256=binding["run_sha256"])
        return
    path = local_path(project.root, args.input)
    raw = path.read_bytes()
    review = json.loads(raw)
    blockers = validate_review(review, binding, run, plan)
    result["metrics"]["artistic_status"] = "pending" if blockers else "artistic_accepted"
    result["metrics"].update(ready=not blockers, blockers=blockers, decision=review["decision"],
                              audio_sha256=binding["audio"]["sha256"], run_sha256=binding["run_sha256"])
    if args.command in ("listen-review", "deliver"):
        from execution_control import Ledger, digest
        ledger = Ledger(project)
        ledger.effort(digest(review), review.get("effort_seconds"))
        if not blockers:
            ledger.outcome("artistic_accepted", chapter["id"], binding["run_sha256"], run["duration"], sha256(raw))
    if args.command == "listen-review":
        saved = directory / "listening" / f"review-{sha256(raw)}.json"
        write_json(saved, review)
        from performance_design import record_outcomes
        record_outcomes(project, plan, run, review, saved)
        result["artifacts"]["review"] = relative(project, saved)
    elif args.command == "deliver":
        if blockers:
            raise ValueError("delivery requires approved full listening review: " + ", ".join(blockers))
        if run.get("render_manifest_sha256"):
            from revision_control import current, version
            accepted = current(project, chapter)
            if not accepted or version(project, chapter, accepted)["run"]["sha256"] != binding["run_sha256"]:
                raise ValueError("candidate must be promoted with revision-accept before delivery")
        target = project.plan_path(chapter).parent / "deliveries" / uuid.uuid4().hex
        target.mkdir(parents=True)
        audio = local_path(project.root, binding["audio"]["path"])
        if run.get("render_manifest_sha256"):
            from revision_control import checked
            audio = checked(project, version(project, chapter, accepted)["audio"])
        destination = target / audio.name
        shutil.copyfile(audio, destination)
        # Re-check after copying so concurrent external edits cannot be accepted
        # using an earlier listening binding.
        if file_sha256(destination) != binding["audio"]["sha256"] or snapshot(
                project, chapter, plan, plan_sha, args.run_dir)[2] != binding:
            destination.unlink(missing_ok=True)
            raise ValueError("audio/run changed while preparing delivery")
        atomic_write(target / "listening-review.json", raw)
        shutil.copyfile(directory / "run.json", target / "run.json")
        source_plan = directory / "plan.json" if run.get("render_manifest_sha256") else project.plan_path(chapter)
        shutil.copyfile(source_plan, target / "plan.json")
        if (file_sha256(target / "run.json") != binding["run_sha256"]
                or file_sha256(target / "plan.json") != plan_sha):
            destination.unlink(missing_ok=True)
            raise ValueError("plan/run changed while preparing delivery")
        manifest = {"schema_version": "1.0", **binding, "review_sha256": sha256(raw),
                    "delivered_audio": relative(project, destination), "reviewer": review["reviewer"],
                    "acceptance": "human production listening", "criteria": list(CRITERIA)}
        write_json(target / "delivery.json", manifest)
        result["artifacts"].update(delivery=relative(project, target / "delivery.json"),
                                    audio=relative(project, destination))
