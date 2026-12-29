"""Project-scoped repeated Fish controls. Only a signed-off preview can synthesize."""
import json
import wave
from pathlib import Path

import fish_audiobook as fish
import s3_free
from execution_control import Ledger, Paused, digest, limits
from pipeline_contract import atomic_write, file_sha256, local_path, read_json, sha256, write_json
from preproduction import file_ref, relative

SCRIPTS = {
    "zh": [("先别开门，外面还有人在等。", "外面还有人在等"),
           ("你再听一遍，这次千万别弄错了。", "这次千万别弄错了")],
    "en": [("Wait here. Someone is still outside.", "Someone is still outside"),
           ("Listen again. We can't get this wrong.", "We can't get this wrong")],
}
EXPERIMENTS = ("break", "long-break", "inline-emphasis", "inline-whisper")
CONTROLS = (*s3_free.TAGS, *s3_free.ACTIONS, *EXPERIMENTS)
# These are alternate scripts, never compiler cues or edits to a book.
PARTICLES = {
    "bridge": ["先别开门，呃，外面还有人在等。", "你再听一遍，嗯，这次千万别弄错了。"],
    "ending": ["先别开门，外面还有人在等呢。", "你再听一遍，这次千万别弄错啦。"],
}


def compile_case(line, focus, control):
    if control == "plain":
        return line
    if control in EXPERIMENTS:
        cue = control.removeprefix("inline-")
        return line.replace(focus, f"[{cue}] " + focus)
    delivery = {"action": control} if control in s3_free.ACTIONS else {"effect": control, "focus": focus}
    return s3_free.segment({"text": line, "delivery": delivery}, {})


def protocol(project, speaker):
    language = project.data["language"]
    lock = project.voices.get(speaker, {})
    if 'stages' in lock:
        raise ValueError('stage-specific controls require separate exact voice evidence; canonical first-stage benchmarks cannot authorize later stages')
    voice = lock.get("id")
    base = fish.base_language(language)
    if not voice or base not in SCRIPTS:
        raise ValueError("benchmark needs a selected voice and a supported script language (zh/en)")
    versions = project.data.get('benchmark_versions')
    revisions = {}
    if versions and voice in versions['voices']:
        revisions = {'model_version': versions['model'], 'voice_version': versions['voices'][voice]}
    return {**revisions, "model": s3_free.MODEL, "voice": voice, "language": language,
            "request": s3_free.settings({})[0], "endpoint_sha256": digest(fish.API_TTS),
            "compiler": file_sha256(Path(s3_free.__file__)), "version": 1,
            "scripts": SCRIPTS[base], "controls": list(CONTROLS)}


def cache_key(profile, text, take):
    key = fish.run_key(profile["model"], text, profile["voice"], profile["request"],
                       profile["language"], s3_free.MODEL)
    if 'voice_version' in profile:
        key = digest([key, profile['model_version'], profile['voice_version']])
    return digest([profile["endpoint_sha256"], key, take])


def matrix(profile, controls, repeats):
    for take in range(1, repeats + 1):
        for n, (line, focus) in enumerate(profile["scripts"]):
            for name in ("plain", *controls):
                text = (profile["variants"][name][n] if name != "plain" and "variants" in profile
                        else compile_case(line, focus, name))
                yield {"line": n, "take": take, "control": name, "compiled": text,
                       "key": cache_key(profile, text, take)}


def pcm_hash(project, clip):
    with wave.open(str(local_path(project.root, clip["audio"]["path"])), "rb") as wav:
        return sha256(wav.readframes(wav.getnframes()))


def cached(project, row, *, verify_duration=True):
    base = project.output / "benchmark" / "cache" / row["key"]
    path, receipt = base.with_suffix(".wav"), base.with_suffix(".json")
    if not receipt.exists() and not path.exists():
        return None
    doc = read_json(receipt)
    if (doc["audio"] != file_ref(project, path) or doc["key"] != row["key"]
            or (verify_duration and doc["duration"] != s3_free.check_audio(path.read_bytes()))):
        raise ValueError("benchmark audio or receipt changed")
    return doc


def render(project, profile, row, ledger, batch, metrics):
    credential = fish.api_key()
    event = ledger.reserve("benchmark", profile["voice"], row["key"], batch=batch,
                           target=row["control"] or "plain", input_size=len(row["compiled"]))
    ledger.sending(event)
    metrics["requests"] += 1
    try:
        audio, _ = fish.synthesize(row["compiled"], profile["voice"], profile["language"],
                                   profile["model"], profile["request"], max_attempts=1)
        duration = s3_free.check_audio(audio)
        path = project.output / "benchmark" / "cache" / (row["key"] + ".wav")
        atomic_write(path, audio)
        clip = {"key": row["key"], "audio": file_ref(project, path), "duration": duration}
        write_json(path.with_suffix(".json"), clip)
    except (fish.Fatal, fish.SceneError, ValueError, OSError) as exc:
        ledger.finish(event, status="unknown")
        raise Paused(f"request_unknown: benchmark event {event} " + str(exc).replace(credential, "[redacted]")) from exc
    ledger.finish(event, len(audio))
    return clip


def paired_rows(profile, args):
    if args.listen_only:
        raise ValueError("--listen-only requires --dialogue-factorial")
    controls = args.controls.split(",") if args.controls else list(CONTROLS)
    if set(controls) - set(CONTROLS) or len(set(controls)) != len(controls):
        raise ValueError("unknown or repeated benchmark control")
    if args.dialogue_particles:
        if args.controls is not None or fish.base_language(profile["language"]) != "zh":
            raise ValueError("dialogue particles require Chinese and cannot be mixed with delivery controls")
        controls = list(PARTICLES)
        profile.update(variants=PARTICLES, controls=controls)
    withheld = set(args.withhold.split(",")) if args.withhold else set()
    if withheld and (not args.review or args.dialogue_particles or withheld - set(controls)):
        raise ValueError("withhold only tested controls during a delivery review")
    if not 2 <= args.repeats <= 5 or args.max_requests < 0:
        raise ValueError("use 2..5 repeats and a nonnegative synthesis budget")
    return list(matrix(profile, controls, args.repeats)), withheld


def operate(project, args, result):
    profile = protocol(project, args.speaker)
    if project.data.get('benchmark_versions') and 'voice_version' not in profile:
        raise ValueError('verify this voice version before benchmarking')
    if args.dialogue_factorial:
        import benchmark_factorial
        profile, rows = benchmark_factorial.protocol(project, args, profile)
        result["metrics"].update(max_requests=args.max_requests, controls=profile["controls"], repeats=2)
    else:
        rows, withheld = paired_rows(profile, args)
    contract = {"profile": profile, "project": project.id, "rows": rows, "max_requests": args.max_requests}
    batch = digest(contract)
    folder = project.output / "benchmark" / batch
    protocol_path = folder / "protocol.json"
    if protocol_path.exists() and digest(read_json(protocol_path)) != batch:
        raise ValueError("stored benchmark protocol changed")
    write_json(protocol_path, contract)
    clips = {row["key"]: cached(project, row) for row in rows}
    missing = sum(not clip for clip in clips.values())
    result["artifacts"]["protocol"] = relative(project, folder / "protocol.json")
    result["metrics"].update(approval_sha256=batch, model=profile["model"], trials=len(rows),
                             cache_hits=len(rows) - missing, missing=missing, requests=0)
    if args.measure or args.review is not None or args.listen_only:
        if missing:
            raise ValueError("measurement or review requires the complete cached matrix")
        ledger = Ledger(project)
    elif not args.approved_sha256:
        result["status"] = "dry_run"
        return
    else:
        if args.approved_sha256 != batch or args.max_requests < missing:
            raise ValueError("approve this exact protocol and provide enough requests for missing takes")
        ledger = Ledger(project)
        ledger.approve(batch, limits(syntheses=args.max_requests, calls=0), contract)
        if args.dialogue_factorial and ledger.usage(batch)["syntheses"] + missing > args.max_requests:
            raise Paused("insufficient remaining synthesis budget: check previous reservations before retrying")
    for row in rows:
        if clips[row["key"]]:
            ledger.reserve("benchmark", profile["voice"], row["key"], target=row["control"] or "plain", cached=True)
        else:
            clips[row["key"]] = render(project, profile, row, ledger, batch, result["metrics"])
            result["metrics"]["missing"] -= 1
    if args.dialogue_factorial:
        return benchmark_factorial.evaluate(project, args, folder, batch, rows, clips, result)
    evaluate(project, args, folder, batch, profile, rows, clips, result, withheld)
    if args.measure:
        from benchmark_measurements import measure_trials
        measure_trials(project, folder, rows, clips, result)


def evaluate(project, args, folder, batch, profile, rows, clips, result, withheld):
    sheet, key = pair_sheet(profile, batch, rows, clips)
    if not (folder / "blind.json").exists():
        write_json(folder / "blind.json", sheet)
    result["artifacts"]["blind"] = relative(project, folder / "blind.json")
    from benchmark_listening import write_page
    result["artifacts"]["listening_page"] = relative(project, write_page(project, folder, sheet))
    if args.review:
        score(project, args, folder, profile, rows, clips, sheet, key, result, withheld)
    else:
        result["metrics"]["evidence"] = "pending_blind_review"


def pair_sheet(profile, batch, rows, clips):
    pairs, key = [], {}
    for row in rows:
        clip = clips[row["key"]]
        name = row["control"]
        if name == "plain":
            plain = clip
            continue
        identity = digest([batch, plain, clip])
        left, right = (clip, plain) if int(identity[0], 16) % 2 else (plain, clip)
        key[identity] = ("A" if left == clip else "B", name)
        pairs.append({"pair": identity, "A": left["audio"], "B": right["audio"],
                      "line": profile["scripts"][row["line"]][0], "target": s3_free.ACTIONS.get(name, name),
                      "preferred": "", "natural_and_verbatim": None, "note": ""})
        if "variants" in profile:
            pairs[-1]["alternative"] = row["compiled"]
    sheet = {"protocol_sha256": batch, "reviewer": "", "pairs": sorted(pairs, key=lambda r: r["pair"])}
    return sheet, key


def count_votes(review, sheet, key, profile):
    if (not isinstance(review, dict) or review.get("protocol_sha256") != sheet["protocol_sha256"]
            or not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip()
            or not isinstance(review.get("pairs"), list) or len(review["pairs"]) != len(sheet["pairs"])):
        raise ValueError("named review of the complete protocol required")
    scores = {}
    for row, original in zip(review["pairs"], sheet["pairs"]):
        if (not isinstance(row, dict) or set(row) != set(original)
                or {**row, "preferred": "", "natural_and_verbatim": None, "note": ""} != original
                or row["preferred"] not in ("A", "B", "tie", "uncertain")
                or type(row["natural_and_verbatim"]) is not bool
                or not isinstance(row["note"], str) or not row["note"].strip()):
            raise ValueError("invalid or incomplete blind pair")
        answer, name = key[row["pair"]]
        record = scores.setdefault(name, {"wins": 0, "pairs": 0, "preferred": 0, "plain": 0,
                                          "tie": 0, "uncertain": 0})
        choice = row["preferred"]
        vote = ("preferred" if choice == answer else "plain") if choice in ("A", "B") else choice
        record[vote] += 1
        record["pairs"] += 1
        record["wins"] += int(choice == answer and row["natural_and_verbatim"])
        if "variants" in profile:
            detail = record.setdefault("by_text", {}).setdefault(row["alternative"], {"pairs": 0, "wins": 0})
            detail["pairs"] += 1
            detail["wins"] += int(choice == answer and row["natural_and_verbatim"])
    return scores


def score(project, args, folder, profile, rows, clips, sheet, key, result, withheld):
    review = read_json(local_path(project.root, args.review))
    scores = count_votes(review, sheet, key, profile)
    path = folder / ("review-" + digest(review) + ".json")
    # Replaying the same review without flags must not undo an editorial hold.
    if 'variants' not in profile:
        from control_library import Library, checked
        library = Library(project, profile)
        for ref in library.data['local']:
            previous = checked(project, ref)
            if previous['review']['path'] == relative(project, path):
                withheld.update(name for name, entry in previous['scores'].items() if entry.get('withheld'))
    for name, record in scores.items():
        takes = [pcm_hash(project, clips[r["key"]]) for r in rows if r["control"] in ("plain", name)]
        record["independent"] = len(set(takes)) == len(takes)
        if "variants" not in profile:
            record["withheld"] = name in withheld
            record["effective"] = record["independent"] and record["wins"] == record["pairs"] and name not in withheld
    if path.exists() and read_json(path) != review:
        raise ValueError("archived review changed")
    write_json(path, review)
    result["metrics"]["votes"] = {field: sum(row[field] for row in scores.values())
                                  for field in ("preferred", "plain", "tie", "uncertain")}
    doc = {"profile": profile, "review": file_ref(project, path), "scores": scores}
    if "variants" in profile:
        table = folder / ("dialogue-" + digest(doc) + ".json")
        write_json(table, doc)
        result["artifacts"]["dialogue_review"] = relative(project, table)
        result["metrics"]["dialogue_scores"] = scores
        return
    table = folder / ("capabilities-" + digest(doc) + ".json")
    write_json(table, doc)
    library.add('local', file_ref(project, table))
    library.save()
    result['artifacts']['library'] = relative(project, library.path)
    result["artifacts"]["capabilities"] = relative(project, table)
    result["metrics"]["effective"] = [n for n, v in scores.items() if v["effective"]]
    result["metrics"]["withheld"] = sorted(withheld)
    result["metrics"]["writer_controls"] = verified(project, args.speaker)
    from benchmark_report import review_summary
    review_summary(project, folder, doc, result)


def verified(project, speaker):
    settings = project.data.get("render", {})
    if 'stages' in project.voices.get(speaker, {}):
        return []
    if (settings.get("provider", "fish") != "fish" or settings.get("model", s3_free.MODEL) != s3_free.MODEL
            or not project.voices.get(speaker, {}).get("id") or fish.base_language(project.data["language"]) not in SCRIPTS):
        return []
    profile = protocol(project, speaker)
    from control_library import Library
    return Library(project, profile).allowed()


def writer_prompt(project, active):
    allowed = {}
    for speaker in sorted(active):
        controls = verified(project, speaker)
        if controls:
            allowed[speaker] = {"action": [c for c in controls if c in s3_free.ACTIONS],
                                "effect": [c for c in controls if c in s3_free.TAGS]}
    advisory = ""
    from director_reading import uses_chinese_s3
    if uses_chinese_s3(project):
        from listening_baseline import writer_guidance
        advisory = ("Advisory only: source, line-specific approved cues, "
                    "the per-speaker allowlist and the dialogue-edit switch remain authoritative. "
                    + writer_guidance(allowed, particles=bool(project.data.get("dialogue_particles"))) + "\n")
        from performance_design import history
        # Only aggregates, never personal review notes or experimental dialogue.
        risks, references = [], []
        for speaker in sorted(active):
            if 'stages' in project.voices.get(speaker, {}):
                continue
            if not project.voices.get(speaker, {}).get("id"):
                continue
            for task, methods in history(project, protocol(project, speaker)).items():
                for method, counts in methods.items():
                    if method != "plain" and not any(method in names for names in allowed.get(speaker, {}).values()):
                        continue
                    if counts.get("fail") or counts.get("uncertain"):
                        risks.append([speaker, task, method])
                    elif counts.get("pass"):
                        references.append([speaker, task, method, counts["pass"]])
        if risks:
            advisory += "Local listening concerns (speaker/task/method), review before reuse: " + json.dumps(
                risks[:6], ensure_ascii=False) + "\n"
        if references:
            advisory += "Local examples only (speaker/task/method/count), never a prescription: " + json.dumps(
                references[:3], ensure_ascii=False) + "\n"
    return ("No direction, intensity, provider tags or phonemes. Omit delivery unless verified for this speaker. "
            "Use only one allowed action OR one allowed effect with focus (unique exact substring). "
            "Allowed delivery by speaker: " + json.dumps(allowed, ensure_ascii=False) + ". "
            "For an audible arc add performance.review_span {setup_segment,pivot_segment,response_segment} "
            "in increasing 1-based scene order. For a pivot without delivery explain performance.delivery_exception. "
            "Keep segments under 1200 UTF-8 bytes.\n" + advisory)


def check_generated(project, segments):
    config = project.data.get("render", {}).get("config")
    if not config or read_json(local_path(project.root, config)).get("compile", {}).get("profile") != s3_free.MODEL:
        return
    allowed = {}
    for segment in segments:
        cue = segment.get("delivery") or {}
        speaker = segment["speaker"]
        if cue and speaker not in allowed:
            allowed[speaker] = verified(project, speaker)
        if segment.get("direction") or cue and (
                set(cue) not in ({"action"}, {"focus", "effect"}) or
                cue.get("action", cue.get("effect")) not in allowed[speaker]):
            raise ValueError("unverified generated S3 delivery for " + segment["speaker"])
