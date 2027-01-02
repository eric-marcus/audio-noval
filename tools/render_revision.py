"""Content assets, occurrence-local candidates, and baseline-preserving assembly."""
import copy
import json
import math
import shutil
import struct
import wave
from datetime import datetime
from pathlib import Path

from pipeline_contract import atomic_write, file_sha256, sha256, write_json


def ref(path):
    # Identity is portable; the generic run pins the project-relative version.
    return {"sha256": file_sha256(path)}


def inside(directory, name):
    path = (directory / name).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise ValueError("render asset escapes its version directory")
    return path


def verify(path, digest):
    if file_sha256(path) != digest:
        raise ValueError(f"render asset SHA changed: {path.name}")
    return path


def baseline(path):
    if not path:
        return None, None
    path = Path(path).resolve()
    document = json.loads(path.read_bytes())
    if document.get("manifest_version") != 3 or document.get("rework_status") != "complete":
        raise ValueError("baseline must be a complete manifest v3; explicitly select legacy cached takes in a new render first")
    verify(path.parent / "plan.json", document["plan_sha256"])
    verify(inside(path.parent, document["audio_file"]), document["audio_sha256"])
    verify(path.parent / "master.wav", document["master_sha256"])
    for row in document["scenes"]:
        verify(inside(path.parent, row["raw_asset"]), row["raw_sha256"])
        verify(inside(path.parent, row["output"]), row["output_sha256"])
    return document, path


def scope_ids(runs, old_runs, value):
    import fish_audiobook as fish
    combined = {r["id"]: r for r in [*old_runs, *runs]}
    return set(fish.match_runs(list(combined.values()), value.split(","))) if value else set()


def seam_duration(assembly, frozen_manifest=None):
    # Preserve the assembly of versions made before seam processing existed.
    if frozen_manifest is not None:
        return frozen_manifest.get("seam_fade", {}).get("milliseconds", 0)
    ms = assembly.get("seam_fade_ms", 2)
    if type(ms) not in (float, int) or not 0 <= ms <= 5:
        raise ValueError("assembly.seam_fade_ms must be between 0 and 5")
    return ms


def smooth_joins(joined, parts, rate, ms):
    """Apply raised-cosine half windows only to speech edges on the scratch mix."""
    report = dict(milliseconds=ms, curve="half_cosine_v1", sample_rate=rate, edits=[])
    if not ms or len(parts) < 2:
        return report
    # Use decoded frame counts, never the rounded run timeline or assumed WAV header size.
    spans = []
    cursor = 0
    for path, silence in parts:
        with wave.open(str(path), "rb") as src:
            frames = src.getnframes()
        if frames:
            spans.append((cursor, frames, silence))
            cursor += frames
    width = max(2, round(rate * ms / 1000))
    with joined.open("r+b") as stream, wave.open(stream, "rb") as audio:
        if audio.getparams()[:4] != (1, 2, rate, cursor):
            raise ValueError("unexpected PCM format or length in scratch mix")

        def samples(start, count):
            audio.setpos(start)
            raw = audio.readframes(count)
            return struct.unpack(f"<{count}h", raw), stream.tell() - len(raw)

        for left, right in zip(spans, spans[1:]):
            at = right[0]
            if min(left[1], right[1]) < 2:
                continue
            (a, b, c, d), _ = samples(at - 2, 4)
            # Ignore near-zero joins and ordinary continuing slopes between touching clips.
            if abs(b-c) <= 32 or (not left[2] and not right[2] and
                                  abs(b-c) <= 2 * max(abs(b-a), abs(d-c))):
                continue
            for incoming, (_, length, silence) in enumerate((left, right)):
                count = min(width, length // 2)
                if silence or count < 2:
                    continue
                start = at if incoming else at - count
                block, offset = samples(start, count)
                ramp = [0.5 - 0.5 * math.cos(math.pi * i / (count - 1)) for i in range(count)]
                if not incoming:
                    ramp.reverse()
                stream.seek(offset)
                stream.write(struct.pack(f"<{count}h", *(round(v*g) for v,g in zip(block,ramp))))
                report["edits"].append(dict(start_frame=start, frames=count,
                                            direction="in" if incoming else "out"))
    return report


def gap_before(previous, current, defaults):
    if previous["scene"] != current["scene"]:
        return defaults["scene"], None
    boundary = current.get("boundary_before")
    if boundary and previous["segments"][-1] + 1 == current["segments"][0]:
        return boundary["gap_ms"], boundary
    switches_narrator = (previous["speaker"] == "narrator") != (current["speaker"] == "narrator")
    return defaults["narration_dialogue" if switches_narrator else "same_speaker_type"], None


def run_joins(rows, defaults):
    joins = {}
    for previous, current in zip(rows, rows[1:]):
        gap_ms, boundary = gap_before(previous, current, defaults)
        joins[current["id"]] = {"previous_run_id": previous["id"], "gap_ms": gap_ms, "boundary": boundary}
    return joins


def prepare(args):
    import fish_audiobook as fish
    path = Path(args.plan).resolve()
    raw = path.read_bytes()
    plan_sha = sha256(raw)
    if getattr(args, "expected_plan_sha256", None) and plan_sha != args.expected_plan_sha256:
        raise ValueError("plan SHA-256 differs from approved version")
    cfg = copy.deepcopy(fish.load_config(args.config)[0])
    if args.model != fish.DEFAULT_MODEL:
        raise ValueError("only s3-pro-free is permitted")
    special = cfg["compile"].get("profile") == fish.DEFAULT_MODEL
    plan = fish.load_plan(path, raw, strict=special)
    old, old_path = baseline(getattr(args, "baseline_manifest", None))
    if old:
        prior_plan = json.loads((old_path.parent / "plan.json").read_bytes())
        for key in ("project_id", "chapter_id", "source"):
            if prior_plan.get(key) != json.loads(raw).get(key):
                raise ValueError(f"baseline {key} differs from current plan")
    legacy_path = getattr(args, "legacy_manifest", None)
    legacy = None
    if legacy_path:
        if old or not getattr(args, "global_remix", False):
            raise ValueError("legacy adoption requires --global-remix and no accepted baseline")
        legacy_path = Path(legacy_path).resolve()
        legacy = json.loads(legacy_path.read_bytes())
        if legacy.get("manifest_version") != 2 or any(r.get("status") != "ok" or not r.get("take") for r in legacy["scenes"]):
            raise ValueError("legacy adoption requires a complete manifest v2")
    warnings = []
    runs = fish.plan_runs(plan, cfg["compile"])
    project_plan = is_project_plan(args, json.loads(raw))
    voices = fish.resolve_voices(plan, fish.base_language(plan["language"]), warnings,
                                 strict=project_plan or special or getattr(args, "strict_voices", False))
    if legacy and [r["id"] for r in legacy["scenes"]] != [r["id"] for r in runs]:
        raise ValueError("legacy run occurrence order differs from current plan")
    cache = fish.RunCache(Path(args.cache_dir).resolve(), cfg["request"]["format"])
    previous = {r["id"]: r for r in old["scenes"]} if old else {}
    redo = set(fish.match_runs(runs, args.redo.split(","))) if args.redo else set()
    selects = {}
    for item in (args.select or "").split(","):
        if item.strip():
            spec, sep, number = item.rpartition("=")
            if not sep or not number.isdigit() or int(number) < 1:
                raise ValueError("take selection must be scene/run=N with N >= 1")
            for identity in fish.match_runs(runs, [spec]):
                selects[identity] = int(number)
    if redo.intersection(selects):
        raise ValueError("a run cannot be both re-recorded and explicitly selected")
    legacy_rows = {r["id"]: r for r in legacy["scenes"]} if legacy else {}
    changed, reused, synth, pending = [], [], [], {}
    for row in runs:
        row["voice"] = row.get('voice_id', voices[row["speaker"]]["id"])
        row["key"] = fish.run_key(args.model, row["compiled"], row["voice"], cfg["request"],
                                  fish.base_language(plan["language"]), cfg["compile"].get("profile","legacy"))
        prior = previous.get(row["id"])
        same = bool(prior and all(row[k] == prior[k] for k in ("key", "speaker", "segments")))
        source = inside(old_path.parent, prior["raw_asset"]) if same else (
            None if row["id"] in selects or row["id"] in legacy_rows else cache.reusable(row["key"]))
        take = prior["take"] if same else int(source.stem.split("-")[1]) if source else None
        historical = legacy_rows.get(row["id"])
        if historical:
            if any(historical[k] != row[k] for k in ("key", "speaker", "segments")):
                raise ValueError(f"legacy content/voice/request differs for {row['id']}")
            if row["id"] not in redo and row["id"] not in selects:
                selects[row["id"]] = historical["take"]
        if row["id"] in selects:
            take = selects[row["id"]]
            source = cache.root / row["key"] / f"take-{take}.{cache.ext}"
            if same and take == prior["take"]:
                source = inside(old_path.parent, prior["raw_asset"])
            if not source.is_file():
                raise ValueError(f"missing take {take} for {row['id']}")
            if source.with_suffix(".invalid").exists():
                raise ValueError(f"take {take} is invalid for {row['id']}")
            meta = source.with_suffix(".json")
            if meta.exists() and source.parent == cache.root / row["key"]:
                verify(source, json.loads(meta.read_bytes())["sha256"])
        needs_synth = row["id"] in redo or source is None
        if needs_synth and row["id"] not in redo and row["key"] in pending:
            row["_reuse_from"] = pending[row["key"]]
            needs_synth = False
        elif needs_synth:
            pending.setdefault(row["key"], row["id"])
        different = not same or needs_synth or take != prior["take"] or (source is not None and file_sha256(source) != prior["raw_sha256"])
        row.update(_source=source, take=take, _same=same, _needs_synth=needs_synth)
        (changed if different else reused).append(row["id"])
        if needs_synth:
            synth.append(row["id"])
    removed = sorted(set(previous) - {r["id"] for r in runs})
    postprocess = changed.copy()
    timing_changes = []
    if any("boundary_before" in row for row in [*runs, *previous.values()]):
        prior_joins = run_joins(old["scenes"], old["config"]["assembly"]["gap_ms"]) if old else {}
        joins = run_joins(runs, cfg["assembly"]["gap_ms"])
        timing_targets = set()
        for identity in dict.fromkeys([*joins, *prior_joins]):
            before, after = prior_joins.get(identity), joins.get(identity)
            if before == after or not any(join and join["boundary"] for join in (before, after)):
                continue
            if before and after and before["boundary"] == after["boundary"]:
                continue
            timing_changes.append({"run_id": identity, "before": before, "after": after})
            if after is not None:
                timing_targets.add(identity)
        changed_targets = set(changed) | timing_targets
        changed = [r["id"] for r in runs if r["id"] in changed_targets]
        reused = [identity for identity in reused if identity not in timing_targets]
    allowed = scope_ids(runs, list(previous.values()), getattr(args, "scope", None))
    global_mix = bool(getattr(args, "global_remix", False))
    seam_duration(cfg["assembly"])
    if old:
        if (set(changed) | set(removed)) - allowed:
            raise ValueError("changes outside explicit --scope: " + ", ".join(sorted((set(changed) | set(removed)) - allowed)))
        if not global_mix and (cfg["assembly"] != old["config"]["assembly"] or
                               cfg["request"]["sample_rate"] != old["config"]["request"]["sample_rate"]):
            raise ValueError("assembly/sample-rate changed; explicitly request --global-remix")
        if not global_mix and {r["speaker"] for r in runs} - old["speaker_gain_db"].keys():
            raise ValueError("new speaker requires explicit global remix and full review")
    review = set(changed)
    for sequence in ([r["id"] for r in runs], list(previous)):
        for i, identity in enumerate(sequence):
            if identity in changed or identity in removed:
                review.update(sequence[max(0, i - 1):i + 2])
    impact = {"changed_runs": changed, "removed_runs": removed, "reused_runs": reused,
              "synthesize_runs": synth, "postprocess_runs": [r["id"] for r in runs] if global_mix or not old else postprocess,
              "review_runs": sorted({r["id"] for r in runs} if global_mix or not old else review),
              "global_remix": global_mix, "scope": sorted(allowed), "full_export": True}
    if timing_changes:
        impact["timing_changes"] = timing_changes
    if legacy:
        impact["legacy_source_sha256"] = file_sha256(legacy_path)
    if special:
        for r in runs:
            r["payload"] = dict(cfg["request"], text=r["compiled"], language=fish.base_language(plan["language"]),
                                reference_id=[r["voice"]] if cfg["compile"]["speaker_tag"] else r["voice"])
    return path, raw, plan, cfg, voices, runs, cache, old, old_path, impact, warnings


def request_list(runs, cfg, model, plan, impact, *, plan_sha256=None):
    import fish_audiobook as fish
    from delivery_trace import build

    profile = cfg["compile"].get("profile", "legacy")
    document = {"compiler": profile + "/1", "model": model,
            "runs": [{"id": r["id"], "key": r["key"], "take": r["take"],
                      "synthesize": r["id"] in impact["synthesize_runs"],
                      "mapping": r.get("mapping", []),
                      "payload": r.get("payload") or dict(cfg["request"], text=r["compiled"],
                          reference_id=[r["voice"]], language=fish.base_language(plan["language"]))} for r in runs]}
    for run, request in zip(runs, document["runs"]):
        if boundary := run.get("boundary_before"):
            request["boundary_before"] = boundary
    if timing_changes := impact.get("timing_changes"):
        document["timing_changes"] = timing_changes
    if trace := build(plan, runs, profile):
        document["delivery_trace"] = trace
    if plan_sha256 and (trace or timing_changes or any("boundary_before" in run for run in runs)):
        document["plan_sha256"] = plan_sha256
    return document


def is_project_plan(args, original):
    return bool(getattr(args, "project", None) or getattr(args, "render_reservation", None) is not None
                or {"project_id", "bible_sha256", "workflow"} & original.keys())


def render(args):
    import fish_audiobook as fish
    # Preserve CLI defaults for direct/legacy callers as well as the generic adapter.
    out_root = Path(args.out_root).resolve() if args.out_root else Path(args.input).resolve().parent if args.input else Path.cwd()
    args = copy.copy(args)
    args.cache_dir = args.cache_dir or str(out_root / ".run-cache")
    path, raw, plan, cfg, voices, runs, cache, old, old_path, impact, warnings = prepare(args)
    plan_sha = sha256(raw)
    requests = request_list(runs, cfg, args.model, plan, impact, plan_sha256=plan_sha)
    if getattr(args, "expected_requests", None) and requests != json.loads(Path(args.expected_requests).read_bytes()):
        raise ValueError("render requests changed since preflight")
    fish.log("IMPACT=" + json.dumps(impact, ensure_ascii=False))
    fish.log(f"plan: {path.name} runs: {len(runs)} to synthesize: {len(impact['synthesize_runs'])}")
    if args.dry_run:
        fish.log("DRY RUN: nothing synthesized")
        return 0
    # A started receipt without a terminal response also covers abrupt process
    # or platform termination. Check the entire queue before any new dispatch.
    receipts = cache.root / ".dispatch"
    for request in requests["runs"]:
        receipt_path = receipts / (request["key"] + ".json")
        if receipt_path.exists() and json.loads(receipt_path.read_bytes())["status"] in ("started", "unknown"):
            raise fish.UnknownOutcome("render request pending reconciliation: " + request["key"])
    original = json.loads(raw)
    reservation = None
    if is_project_plan(args, original):
        from director_gate import approval
        from execution_control import Ledger, Paused, digest
        from pipeline_contract import Project, local_path
        from render_budget import dispatch, render_binding
        if not getattr(args, "project", None):
            raise ValueError("project plans require the audiobook render approval workflow")
        project = Project(args.project)
        chapter = project.chapter(original.get("chapter_id"))
        project.validate_plan(original, chapter)
        from processed_casting import guard_future_use
        guard_future_use(project,original)
        config = project.data.get("render", {}).get("config")
        expected = fish.load_config(local_path(project.root, config) if config else None)[0]
        if (project.plan_path(chapter) != path.resolve() or not args.strict_voices or cfg != expected
                or args.model != project.data.get("render", {}).get("model", fish.DEFAULT_MODEL)
                or args.expected_plan_sha256 != plan_sha
                or digest(approval(project, chapter, original, plan_sha)) != args.director_sha256):
            raise ValueError("project, rendering setup or director approval changed")
        count = len(impact["synthesize_runs"])
        if count:
            reservation = getattr(args, "render_reservation", None)
            if type(reservation) is not int or not 0 < reservation <= 2**63 - 1:
                raise Paused("project Fish synthesis requires a render cost reservation")
            binding = render_binding(project, args, plan_sha, requests, impact, cfg, old)
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("ffmpeg and ffprobe are required for rendering")
    out = fish.unique_dir(out_root, f"{fish.slugify(plan['summary'])}-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    (out / "assets").mkdir(parents=True)
    (out / "scenes").mkdir()
    atomic_write(out / "plan.json", raw)
    write_json(out / "requests.json", requests)
    if "delivery_trace" in requests:
        from delivery_trace import review_markdown

        atomic_write(out / "delivery-trace.md", review_markdown(requests, plan_sha).encode())
    failures, ok, produced = [], [], {}
    previous = {r["id"]: r for r in old["scenes"]} if old else {}
    frozen = bool(old and not impact["global_remix"])
    gains = copy.deepcopy(old["speaker_gain_db"]) if frozen else {}
    if frozen and {r["speaker"] for r in runs} - gains.keys():
        raise ValueError("new speaker requires explicit global remix and full review")
    for row, request in zip(runs, requests["runs"]):
        row.update(status="ok", attempts=[], cached=not row["_needs_synth"], rework_status="complete")
        src = row.pop("_source")
        reused_from = row.pop("_reuse_from", None)
        if reused_from:
            src = produced.get(reused_from)
            if src:
                row["take"] = int(src.stem.split("-")[1])
            else:
                row.update(rework_status="failed", error="shared content synthesis failed")
                failures.append({"run_id": row["id"], "error": row["error"]})
        if row["_needs_synth"]:
            if reservation is not None:
                dispatch(Ledger(project), reservation, chapter["id"], plan_sha, args.model, binding, count)
                reservation = None
            receipt_path = receipts / (row["key"] + ".json")
            receipt = {"status": "started", "request": request, "model": args.model,
                       "plan_sha256": plan_sha, "reservation": getattr(args, "render_reservation", None)}
            try:
                write_json(receipt_path, receipt)
                payload = request["payload"]
                audio, attempts = fish.synthesize(payload["text"], payload["reference_id"], payload["language"],
                                                  args.model, cfg["request"], max_attempts=1)
                write_json(receipt_path, dict(receipt, status="response_received", attempts=attempts))
                if "payload" in row:
                    import s3_free
                    try:
                        row["wav_seconds"] = s3_free.check_audio(audio)
                    except ValueError as exc:
                        raise fish.SceneError(str(exc)) from exc
                candidate = cache.add(row["key"], audio, {"run": row["id"], "speaker": row["speaker"],
                                      "voice": row["voice"], "model": args.model, "request": cfg["request"], "compiled": row["compiled"]})
                if fish.probe_duration(candidate) <= 0.3:
                    candidate.with_suffix(".invalid").touch(exist_ok=False)
                    raise fish.SceneError("candidate audio is invalid/too short")
                src = candidate
                row.update(take=int(candidate.stem.split("-")[1]), attempts=attempts)
            except fish.UnknownOutcome as exc:
                write_json(receipt_path, dict(receipt, status="unknown", reason=str(exc)))
                write_json(out / "failure.json", {"rework_status": "failed", "outcome": "unknown",
                           "run_id": row["id"], "request_key": row["key"], "error": str(exc)})
                raise
            except (fish.SceneError, fish.Fatal) as exc:
                write_json(receipt_path, dict(receipt, status="known_error", error=str(exc)))
                if isinstance(exc, fish.Fatal):
                    raise
                row.update(rework_status="failed", error=str(exc), cached=src is not None)
                failures.append({"run_id": row["id"], "error": str(exc)})
        if src is None:
            row.update(status="failed", output=None, start=None, duration=None, raw_asset=None)
            continue
        produced[row["id"]] = src
        raw_asset = out / "assets" / f"{row['id'].replace('#', '_')}.{cache.ext}"
        shutil.copyfile(src, raw_asset)
        row.update(raw_asset=str(raw_asset.relative_to(out)), raw_sha256=file_sha256(raw_asset))
        prior = previous.get(row["id"])
        unchanged = bool(frozen and prior and row["_same"] and row["raw_sha256"] == prior["raw_sha256"])
        row["_reuse_clip"] = unchanged
        trimmed = out / "scenes" / f".raw-{row['id'].replace('#', '_')}.wav"
        if unchanged:
            shutil.copyfile(inside(old_path.parent, prior["output"]), trimmed)
        else:
            fish.prepare_clip(raw_asset, trimmed, cfg["request"]["sample_rate"], cfg["assembly"].get("trim_silence_db"), 0)
        if fish.probe_duration(trimmed) <= 0.3:
            row.update(status="failed", rework_status="failed", error="invalid processed clip", output=None, start=None, duration=None)
            failures.append({"run_id": row["id"], "error": "invalid processed clip"})
            continue
        row["_trimmed"] = trimmed
        ok.append(row)
    if not ok:
        write_json(out / "failure.json", {"rework_status": "failed", "failures": failures})
        raise ValueError("all runs failed; baseline is unchanged")
    if not frozen:
        for speaker in {r["speaker"] for r in ok}:
            files = [r["_trimmed"] for r in ok if r["speaker"] == speaker]
            listing = out / ".speaker.txt"
            listing.write_text("".join(f"file '{p}'\n" for p in files))
            pooled = out / ".speaker.wav"
            fish.ff(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(pooled)])
            measured = fish.measure_lufs(pooled)
            gains[speaker] = round(cfg["assembly"]["target_lufs"] - float(measured["input_i"]), 2) if (
                cfg["assembly"].get("per_speaker_gain") and measured and math.isfinite(float(measured["input_i"]))) else 0.0
            listing.unlink(missing_ok=True)
            pooled.unlink(missing_ok=True)
    concat, clock, prev = [], 0.0, None
    sr = cfg["request"]["sample_rate"]
    gaps = {}
    for row in ok:
        clip = out / "scenes" / f"{row['id'].replace('#', '_')}.wav"
        if row["_reuse_clip"]:
            shutil.copyfile(row["_trimmed"], clip)
        else:
            fish.prepare_clip(row["_trimmed"], clip, sr, None, gains.get(row["speaker"], 0.0))
        row["_trimmed"].unlink(missing_ok=True)
        if prev:
            gap_ms, boundary = gap_before(prev, row, cfg["assembly"]["gap_ms"])
            if gap_ms and gap_ms not in gaps:
                gaps[gap_ms] = out / "scenes" / f".gap-{len(gaps)}.wav"
                fish.make_silence(gaps[gap_ms], gap_ms, sr)
            if gap_ms:
                concat.append((gaps[gap_ms], True))
            clock += gap_ms / 1000
            if boundary:
                row["applied_boundary_before"] = boundary
        duration = fish.probe_duration(clip)
        row.update(output=str(clip.relative_to(out)), output_sha256=file_sha256(clip),
                   duration=round(duration, 3), start=round(clock, 3), end=round(clock + duration, 3))
        clock += duration
        concat.append((clip, False))
        prev = row
    listing, joined = out / ".concat.txt", out / ".joined.wav"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p, _ in concat))
    fish.ff(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)])
    fade = smooth_joins(joined, concat, sr, seam_duration(cfg["assembly"], old if frozen else None))
    measured = fish.measure_lufs(joined)
    if not measured or not all(math.isfinite(float(measured[k])) for k in ("input_i", "input_tp")):
        raise ValueError("cannot measure mix loudness/peak; candidate cannot be completed")
    master_gain = old["master_gain_db"] if frozen else round(min(
        cfg["assembly"]["target_lufs"] - float(measured["input_i"]),
        cfg["assembly"]["true_peak"] - float(measured["input_tp"])), 4)
    if float(measured["input_tp"]) + master_gain > cfg["assembly"]["true_peak"] + 0.1:
        raise ValueError("candidate exceeds baseline peak headroom; adjust local take or explicitly request global remix")
    master, audio = out / "master.wav", out / f"{fish.slugify(plan['summary'])}.mp3"
    fish.ff(["-i", str(joined), "-af", f"volume={master_gain:.4f}dB", "-ar", str(sr), "-c:a", "pcm_s24le", str(master)])
    bitrate = cfg["assembly"]["mp3_bitrate"]
    first_pass_cmd = ["ffmpeg", "-hide_banner", "-nostats", "-y", "-i", str(master), "-c:a", "libmp3lame", "-b:a", bitrate, str(audio)]
    fish.ff(first_pass_cmd[1:])
    before_measurement = fish.measure_lufs(audio)
    if not before_measurement or not all(math.isfinite(float(before_measurement[k])) for k in ("input_i", "input_tp", "input_lra", "input_thresh")):
        raise ValueError("cannot measure first encoded audio loudness/peak")
    before_audio = out / f"{audio.stem}.pre-correction.mp3"
    shutil.copyfile(audio, before_audio)
    target, ceiling = cfg["assembly"]["target_lufs"], cfg["assembly"]["true_peak"]
    # Leave encoding headroom: MP3 reconstruction can exceed loudnorm's pre-encode true-peak estimate.
    correction_tp = ceiling - 0.5
    correction_filter = (f"loudnorm=I={target}:TP={correction_tp}:LRA=20:linear=true:"
                         f"measured_I={before_measurement['input_i']}:"
                         f"measured_TP={before_measurement['input_tp']}:"
                         f"measured_LRA={before_measurement['input_lra']}:"
                         f"measured_thresh={before_measurement['input_thresh']}")
    correction_cmd = ["ffmpeg", "-hide_banner", "-nostats", "-y", "-i", str(before_audio), "-af", correction_filter,
                      "-ar", str(sr), "-c:a", "libmp3lame", "-b:a", bitrate, str(audio)]
    fish.ff(correction_cmd[1:])
    final_lufs = fish.measure_lufs(audio)
    if not final_lufs or not all(math.isfinite(float(final_lufs[k])) for k in ("input_i", "input_tp")):
        raise ValueError("cannot measure final encoded audio loudness/peak")
    if float(final_lufs["input_tp"]) > ceiling + 0.1:
        raise ValueError("corrected encoded candidate exceeds true-peak ceiling")
    def clipping_samples(file):
        import array
        import subprocess
        decoder = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-i", str(file), "-f", "f32le", "-acodec", "pcm_f32le", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        count = 0
        while chunk := decoder.stdout.read(1024 * 1024):
            samples = array.array("f")
            samples.frombytes(chunk[:len(chunk) - len(chunk) % samples.itemsize])
            count += sum(abs(sample) >= 1.0 for sample in samples)
        _, error = decoder.communicate()
        if decoder.returncode:
            raise ValueError(f"cannot decode audio for clipping count: {error.decode(errors='replace')[-500:]}")
        return count
    before_clip, final_clip = clipping_samples(before_audio), clipping_samples(audio)
    before_duration, final_duration = fish.probe_duration(before_audio), fish.probe_duration(audio)
    for temporary in [listing, joined, *gaps.values()]:
        temporary.unlink(missing_ok=True)
    rows = [{**{k: v for k, v in r.items() if not k.startswith("_") and k != "compiled"}, "text_chars": len(r["text"])} for r in runs]
    document = {"manifest_version": 3, "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "plan_sha256": sha256(raw), "title": plan["title"], "summary": plan["summary"], "language": plan["language"],
                "model": args.model, "config": cfg, "voice_map": voices, "speaker_gain_db": gains, "master_gain_db": master_gain,
                "baseline": ref(old_path) if old_path else None, "impact": impact, "rework_status": "failed" if failures else "complete",
                "seam_fade": fade, "failures": failures, "scenes": rows, "runs_total": len(rows),
                "runs_synthesized": sum(r["_needs_synth"] and r["rework_status"] == "complete" for r in runs),
                "runs_from_cache": sum(r["cached"] for r in runs), "final_output": str(audio),
                "audio_file": audio.name, "audio_sha256": file_sha256(audio), "master_sha256": file_sha256(master),
                "final_duration": round(final_duration, 3),
                "final_lufs": float(final_lufs["input_i"]), "final_true_peak_dbtp": float(final_lufs["input_tp"]),
                "loudness_feedback": {
                    "target_lufs": target, "true_peak_ceiling_dbtp": ceiling,
                    "before": {"file": before_audio.name, "sha256": file_sha256(before_audio),
                               "integrated_lufs": float(before_measurement["input_i"]),
                               "true_peak_dbtp": float(before_measurement["input_tp"]),
                               "duration_seconds": round(before_duration, 3), "clipped_samples": before_clip},
                    "after": {"file": audio.name, "sha256": file_sha256(audio),
                              "integrated_lufs": float(final_lufs["input_i"]),
                              "true_peak_dbtp": float(final_lufs["input_tp"]),
                              "duration_seconds": round(final_duration, 3), "clipped_samples": final_clip},
                    "commands": [first_pass_cmd, correction_cmd]}, "warnings": warnings}
    write_json(out / "manifest.json", document)
    report = [f"# B_dev 音频质量报告：{plan['title']}", "",
              f"- 计划 SHA-256：`{document['plan_sha256']}`", f"- 合成模型：`{args.model}`",
              f"- 运行完整率：{len(ok)}/{len(rows)} ({len(ok) / len(rows) * 100:.1f}%)",
              f"- 前测文件：`{before_audio}` (SHA-256 `{file_sha256(before_audio)}`)",
              f"- 修正文件：`{audio}` (SHA-256 `{file_sha256(audio)}`)", "",
              "## 客观编码音频测量", "",
              "| 项目 | 修正前 MP3 | 修正后 MP3 |", "|---|---:|---:|",
              f"| Integrated loudness | {float(before_measurement['input_i']):.2f} LUFS | {float(final_lufs['input_i']):.2f} LUFS |",
              f"| True peak | {float(before_measurement['input_tp']):.2f} dBTP | {float(final_lufs['input_tp']):.2f} dBTP (ceiling {ceiling:.2f}) |",
              f"| Clipped samples (FFmpeg astats) | {before_clip if before_clip is not None else '未能解析'} | {final_clip if final_clip is not None else '未能解析'} |",
              f"| Duration | {before_duration:.3f} s | {final_duration:.3f} s |",
              f"| 目标偏差 | {abs(float(before_measurement['input_i']) - target):.2f} dB | {abs(float(final_lufs['input_i']) - target):.2f} dB |",
              "", "## 需人工听审（均为 PENDING，不以响度测量代替）", "",
              "- 文本遗漏/新增/重复：PENDING；逐段对照 plan 文本与音频。", "- 角色归属与音色一致性：PENDING；按 timeline 的角色/run 逐项核听。",
              "- 表演、情绪、停顿：PENDING；核对各 run 的表达与段间停顿。", "- 自然度与整体可听性：PENDING。", "",
              "## 试听步骤", "", "1. 使用 `ffplay -nodisp -autoexit '<音频路径>'` 分别播放以上修正前、修正后 MP3。",
              "2. 对照同目录 `timeline.md`，按时间戳定位每个 run；记录遗漏、重复、错配、表演和停顿问题。",
              "3. 重点比较响度一致性、峰值失真及长期聆听舒适度；将听审结果另行记录，不推断为自动指标。", "",
              "## 可复现命令", "", "两次 FFmpeg 导出命令及参数记录于同目录 `manifest.json` 的 `loudness_feedback.commands`。",
              "修正阶段先在最终编码 MP3 上测量 integrated loudness/true peak，再以 measured_* 值驱动 loudnorm 并重新编码。", ""]
    atomic_write(out / "audio_quality_report.md", "\n".join(report).encode())
    atomic_write(out / "timeline.md", ("# Candidate timeline\n\n" + "\n".join(
        f"{r.get('start')} | {r['id']} | {r['speaker']} | take-{r['take']} | {r['rework_status']}"
        + (f" | {boundary['kind']} gap {boundary['gap_ms']} ms" if (boundary := r.get("applied_boundary_before")) else "")
        for r in rows)).encode())
    for label, value in (("OUTPUT_DIR", out), ("FINAL", audio), ("DURATION", document["final_duration"]), ("LUFS", document["final_lufs"]),
                         ("RUNS_OK", f"{len(ok)}/{len(rows)}"), ("REWORK_STATUS", document["rework_status"])):
        fish.log(f"{label}={value}")
    return 3 if failures else 0
