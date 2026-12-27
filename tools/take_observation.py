"""Pair two blind observations without repeating the incumbent audio upload."""
from machine_quality import assess
from pipeline_contract import read_json, write_json
from preproduction import file_ref
from revision_control import checked


def observed(report, scene):
    return next((row for row in report.get("codex_review", {}).get("intent_reviews", [])
                 if row["scene_id"] == scene and row["evidence_status"] == "observed"), None)


def observe_alternative(project, chapter, target, entry, incumbent, directory, asr, remaining):
    unavailable = {"status": "insufficient_evidence"}
    if remaining <= 0:
        return unavailable
    scene = target["scene_id"]
    before = read_json(checked(project, incumbent["report"]))
    first = observed(before, scene)
    if first is None or before["run_sha256"] != incumbent["run"]["sha256"]:
        return unavailable
    packet_path = checked(project, entry["packet"])
    packet = read_json(packet_path)
    if not any(r["sha256"] == first["observed"]["clip_sha256"] for r in packet["audio"].values()):
        return unavailable
    # The normal ledger, post-mix ASR, window coverage and cache apply unchanged.
    after = assess(project, chapter, directory, asr_command=asr, gemini_seconds=remaining,
                   focus=[{key: target[key] for key in ("scene_id", "review_span", "run_ids")} |
                          {"reason": "alternate_pivot"}])
    report_path = directory / "machine-reviews" / ("alternate-" + entry["packet"]["sha256"] + ".json")
    write_json(report_path, after)
    result = {**unavailable, "report": file_ref(project, report_path)}
    tier = after["tiers"]["gemini"]
    if tier.get("paused"):
        return {**result, "stop": tier["paused"]}
    for issue in after["issues"]:
        if issue["tier"] == "gemini" and issue["code"] in {
                "gemini_auth", "gemini_quota", "gemini_unavailable", "gemini_invalid_response",
                "gemini_invalid_request", "gemini_rate_limit", "gemini_audio_error"}:
            return {**result, "stop": issue["code"]}
    second = observed(after, scene)
    if not second or second["target"] != first["target"] or after["run_sha256"] != entry["render"]["run"]["sha256"]:
        return result
    by_hash = {item["observed"]["clip_sha256"]: item["observed"] for item in (first, second)}
    if len(by_hash) != 2 or set(by_hash) != {row["sha256"] for row in packet["audio"].values()}:
        return result
    fields = ("summary", "moments", "limits", "moment_times", "clip_sha256")
    handoff = {"packet_sha256": entry["packet"]["sha256"], "target": first["target"],
               "choices": packet["choices"], "observations": {
                   label: {k: by_hash[row["sha256"]][k] for k in fields}
                   for label, row in packet["audio"].items()}}
    path = packet_path.with_name("observations.json")
    write_json(path, handoff)
    return {**result, "status": "awaiting_decision", "handoff": file_ref(project, path)}
