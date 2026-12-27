"""Local blind comparisons for occurrence-scoped production alternatives."""
import math
import re
import secrets
import tempfile
from pathlib import Path

from audio_measurements import extract
from pipeline_contract import atomic_write, file_sha256, read_json, write_json
from preproduction import file_ref, relative
from revision_control import checked
from scene_direction import span_runs


def targets(plan, runs, locked):
    rows = []
    if plan.get("workflow"):
        return rows
    priorities = {"climax": 0, "turn": 1}
    for scene in plan["scenes"]:
        performance = scene.get("performance", {})
        span = performance.get("review_span")
        beat = performance.get("beat")
        if not span or beat not in priorities:
            continue
        window = span_runs(runs, scene["id"], span)
        pivot = next((row["id"] for row in window if span["pivot_segment"] in row["segments"]), None)
        if pivot and pivot not in locked:
            rows.append((priorities[beat], {"scene_id": scene["id"], "run_id": pivot, "beat": beat,
                                           "review_span": span, "run_ids": [row["id"] for row in window]}))
    return [target for _, target in sorted(rows, key=lambda item: item[0])]


def selectors(run, locked, replacements=None, exclude=None):
    replacements = replacements or {}
    return ",".join(f"{row['id']}={replacements.get(row['id'], row['take'])}" for row in run["runs"]
                    if row["id"] not in locked and row["id"] != exclude) or None


def packet(project, folder, target, incumbent, alternative, plan):
    """Extract both full setup-to-response windows from the verified final mixes."""
    folder = folder / secrets.token_hex(16)
    folder.mkdir(parents=True)
    options = [incumbent, alternative]
    if secrets.randbelow(2):
        options.reverse()
    audio, reveal = {}, {}
    for label, (run, binding) in zip(("A", "B"), options):
        rows = span_runs(run["runs"], target["scene_id"], target["review_span"])
        if [row["id"] for row in rows] != target["run_ids"]:
            raise ValueError("take comparison does not cover the compiled review span")
        start, end = rows[0]["start"], rows[-1]["start"] + rows[-1]["duration"]
        path = folder / f"{label}.wav"
        with tempfile.TemporaryDirectory(dir=folder) as work:
            wav = Path(work) / "clip.wav"
            seconds = extract(checked(project, binding["audio"]), wav, start, end)
            if not math.isclose(seconds, end - start, abs_tol=1 / 16000 + 1e-9):
                raise ValueError("take comparison audio does not cover the complete review span")
            atomic_write(path, wav.read_bytes())
        audio[label] = {"file": path.name, "sha256": file_sha256(path)}
        pivot = next(row for row in rows if row["id"] == target["run_id"])
        reveal[label] = {"take": pivot["take"], "raw_sha256": pivot["raw_sha256"],
                         "run_sha256": binding["run_sha256"]}
    scene = next(item for item in plan["scenes"] if item["id"] == target["scene_id"])
    performance = scene["performance"]
    span = target["review_span"]
    path = folder / "packet.json"
    write_json(path, {"version": 1, "chapter_id": plan["chapter_id"], "scene_id": scene["id"],
                      "review_span": span, "beat": target["beat"], "language": plan["language"],
                      "opening_emotion": performance["opening_emotion"],
                      "closing_emotion": performance["closing_emotion"],
                      "segments": [{key: segment[key] for key in ("speaker", "text")}
                                   for segment in scene["segments"][span["setup_segment"] - 1:
                                                                    span["response_segment"]]],
                      "audio": audio, "choices": ["A", "B", "reject_both"]})
    return file_ref(project, path), reveal


def verify_packet(project, entry):
    for key in ("report", "handoff"):
        if ref := entry.get("observation", {}).get(key):
            checked(project, ref)
    path = checked(project, entry["packet"])
    for label, audio in read_json(path)["audio"].items():
        clip = path.with_name(f"{label}.wav")
        checked(project, {"path": relative(project, clip), "sha256": audio["sha256"]})


def decisions(path):
    document = read_json(path)
    rows = document.get("decisions") if isinstance(document, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("extra take decisions must contain a nonempty decisions array")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"packet_sha256", "choice", "reviewer", "note"}:
            raise ValueError("extra take decision requires packet_sha256, choice, reviewer and note")
        key, choice = row["packet_sha256"], row["choice"]
        if (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key) or key in result
                or choice not in ("A", "B", "reject_both")
                or any(not isinstance(row[field], str) or not row[field].strip() for field in ("reviewer", "note"))):
            raise ValueError("invalid or duplicate extra take decision")
        result[key] = row
    return result
