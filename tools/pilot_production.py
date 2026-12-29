"""Evidence-based pilot excerpts and audio-bound style approval before batches."""
import copy
import uuid

from context_builder import ContextBuilder, evidence_range
from pipeline_contract import (
    Project,
    atomic_write,
    file_sha256,
    local_path,
    read_json,
    sha256,
    validate_schema,
    write_json,
)
from preproduction import approved_bible, file_ref, load_chapter, relative, signature


def render_signature(project):
    from fish_audiobook import DEFAULT_MODEL, load_config
    render = project.data.get("render", {})
    path = local_path(project.root, render["config"]) if render.get("config") else None
    config, _digest = load_config(path)
    from context_builder import compact
    return sha256(compact({"model": render.get("model", DEFAULT_MODEL), "config": config}).encode())


def chapter_range(project, first, last):
    ids = [c["id"] for c in project.data["chapters"]]
    if first not in ids or last not in ids or ids.index(first) > ids.index(last):
        raise ValueError("range must follow the project's chapter order")
    return project.data["chapters"][ids.index(first):ids.index(last) + 1]


def checked_ref(project, ref):
    path = local_path(project.root, ref["path"])
    if file_sha256(path) != ref["sha256"]:
        raise ValueError(f"production reference changed: {ref['path']}")
    return path


def validate_selection(project, selection):
    validate_schema(selection, "pilot-selection")
    if selection["project_id"] != project.id or selection["production_sha256"] != signature(project):
        raise ValueError("pilot selection differs from current project settings")
    if selection["bible_sha256"] != approved_bible(project)[1]:
        raise ValueError("pilot selection Bible changed")
    if selection["render_sha256"] != render_signature(project):
        raise ValueError("pilot rendering model/configuration changed; re-audition the new setup")
    for ref in selection["inputs"]:
        checked_ref(project, ref)
    for source in selection["sources"]:
        chapter = project.chapter(source["chapter_id"])
        if source["path"] != chapter["source"] or file_sha256(local_path(project.root, chapter["source"])) != source["sha256"]:
            raise ValueError("pilot selection source changed")


def select(project, args, result):
    if not 2 <= args.count <= 8 or not 100 <= args.sample_chars <= 4000:
        raise ValueError("pilot count must be 2..8; sample chars must be 100..4000")
    bible_sha = approved_bible(project)[1]
    members = chapter_range(project, args.from_chapter, args.to_chapter)
    candidates, inputs, sources, skipped = [], [], [], 0
    for chapter in members:
        doc, ref = load_chapter(project, chapter)
        inputs.append(ref)
        sources.append({"chapter_id": chapter["id"], **doc["sources"][0]})
        lines = project.source(chapter)[1].splitlines(keepends=True)
        previous = 1
        for beat in doc["beats"]:
            span = evidence_range(beat, chapter["id"])
            delta = beat["tension"] - previous
            previous = beat["tension"]
            if not span:
                skipped += 1
                continue
            lo, hi = span
            if len("".join(lines[lo - 1:hi])) > args.sample_chars:
                skipped += 1
                continue
            # Keep the complete evidence span, then add bounded context on both
            # sides. Never take a quote out of a long line by silently cutting it.
            for side in ("before", "after"):
                target = lo - 1 if side == "before" else hi + 1
                if 1 <= target <= len(lines):
                    start, end = min(lo, target), max(hi, target)
                    if len("".join(lines[start - 1:end])) <= args.sample_chars:
                        lo, hi = start, end
            candidates.append({"chapter_id": chapter["id"], "beat_id": beat["id"],
                               "start_line": lo, "end_line": hi, "tension": beat["tension"],
                               "rise": delta, "emotion": beat["emotion"], "event": beat["event"],
                               "evidence": beat["evidence"]})
    if not candidates:
        raise ValueError("no evidence-backed pilot windows fit; review analysis or increase sample chars")
    chosen = []

    def add(items, label):
        for candidate in items:
            if any(candidate["chapter_id"] == other["chapter_id"] and
                   candidate["start_line"] <= other["end_line"] and candidate["end_line"] >= other["start_line"]
                   for other in chosen):
                continue
            chosen.append({**candidate, "id": f"sample-{len(chosen) + 1:02d}", "reason": label})
            return

    add(sorted(candidates, key=lambda c: (-c["tension"], -c["rise"])), "highest_tension")
    if args.count >= 3:
        add(sorted(candidates, key=lambda c: (-c["rise"], -c["tension"])), "largest_rise")
    add(sorted(candidates, key=lambda c: (c["tension"], c["rise"])), "quiet_contrast")
    while len(chosen) < args.count:
        before = len(chosen)
        emotions = {c["emotion"] for c in chosen}
        chapters = {c["chapter_id"] for c in chosen}
        add(sorted(candidates, key=lambda c: (c["emotion"] in emotions, c["chapter_id"] in chapters,
                                             -c["rise"], -c["tension"])), "rise_or_emotional_contrast")
        if len(chosen) == before:
            break
    document = {"schema_version": "1.0", "project_id": project.id, "production_sha256": signature(project),
                "bible_sha256": bible_sha, "chapter_ids": [c["id"] for c in members],
                "render_sha256": render_signature(project),
                "sources": sources, "inputs": inputs, "samples": chosen,
                "requested_count": args.count, "sample_chars": args.sample_chars}
    validate_schema(document, "pilot-selection")
    path = project.output / "pilots" / uuid.uuid4().hex / "selection.json"
    write_json(path, document)
    result["artifacts"]["selection"] = relative(project, path)
    result["metrics"].update(samples=len(chosen), skipped=skipped, shortfall=args.count - len(chosen))


def style_profile(value):
    if set(value) != {"id", "direction"} or any(not isinstance(value[k], str) or not value[k].strip() for k in value):
        raise ValueError("style needs nonblank id/direction only")
    if len(value["id"]) > 80 or len(value["direction"]) > 800:
        raise ValueError("style ID exceeds 80 or direction exceeds 800 chars")
    return value


def build(project, args, result):
    from audiobook import check, normalize_body, starter
    from preproduction import ask
    selection_path = local_path(project.root, args.selection)
    selection = read_json(selection_path)
    validate_selection(project, selection)
    sample = next((s for s in selection["samples"] if s["id"] == args.sample), None)
    if sample is None:
        raise ValueError("sample ID not found in pilot selection")
    style = style_profile(read_json(local_path(project.root, args.style)))
    chapter = project.chapter(sample["chapter_id"])
    builder = ContextBuilder(project, directives=[style["direction"]])
    prompt, packet = builder.prepare(chapter, sample["start_line"], sample["end_line"])
    validate_schema(packet, "context")
    folder = selection_path.parent / "samples" / uuid.uuid4().hex
    # An isolated sample project uses the regular render/listen workflow. Its
    # source is the exact excerpt, never the entire production chapter.
    source = builder.source_window(chapter, sample["start_line"], sample["end_line"])[2]
    data = starter("pilot-" + uuid.uuid4().hex[:12], chapter["title"] + " / " + args.sample, project.data["language"])
    from voice_stages import at
    sample_voices={}
    for name in packet['speakers']:
        lock=project.voices[name]
        chosen=at(project,lock,chapter['id'],sample['start_line'])
        if 'stages' in lock and any(at(project,lock,chapter['id'],n)['id']!=chosen['id']
                                   for n in range(sample['start_line'],sample['end_line']+1)):
            raise ValueError('pilot sample crosses an approved voice change; select a smaller source window')
        sample_voices[name]=chosen
    data.update(preproduction={"required": False}, context="", voices=sample_voices,
                aliases={a: n for a, n in project.aliases.items() if n in packet["speakers"]},
                rules=[*project.data.get("rules", []), style["direction"]],
                context_budget=copy.deepcopy(project.data.get("context_budget", {})),
                chapters=[{"id": "sample", "title": data["title"], "source": "source.txt"}])
    render = copy.deepcopy(project.data.get("render", {}))
    if render.get("config"):
        atomic_write(folder / "render-config.json", local_path(project.root, render["config"]).read_bytes())
        render["config"] = "render-config.json"
    data["render"] = render
    atomic_write(folder / "source.txt", source.encode())
    write_json(folder / "project.json", data)
    atomic_write(folder / "prompt.txt", prompt.encode())
    write_json(folder / "context.json", packet)
    sample_project = Project(folder / "project.json")
    manifest = {"schema_version": "1.0", "parent_project": relative(project, project.path),
                "selection": file_ref(project, selection_path), "sample_id": sample["id"],
                "style": style, "project": file_ref(project, folder / "project.json"),
                "context": file_ref(project, folder / "context.json"), "prompt": file_ref(project, folder / "prompt.txt")}
    if not args.dry_run:
        if args.timeout <= 0:
            raise ValueError("model timeout must be positive")
        body = read_json(local_path(project.root, args.input)) if args.input else ask(project, args, prompt, f"pilot/{sample['id']}/{style['id']}")
        validate_selection(project, selection)
        plan = sample_project.envelope(normalize_body(sample_project, body), data["chapters"][0])
        check(sample_project, data["chapters"][0], plan)
        sample_project.publish(plan, data["chapters"][0])
        manifest["plan"] = file_ref(project, sample_project.plan_path(data["chapters"][0]))
        result["metrics"]["plan_sha256"] = manifest["plan"]["sha256"]
    else:
        result["status"] = "dry_run"
    path = folder / "sample.json"
    write_json(path, manifest)
    result["artifacts"].update(sample=relative(project, path), sample_project=relative(project, folder / "project.json"),
                                prompt=relative(project, folder / "prompt.txt"))
    result["metrics"].update(packet["metrics"], sample_id=sample["id"], style_id=style["id"])


def validate_style(project, approval):
    from audiobook import check
    from production_quality import snapshot, validate_review
    validate_schema(approval, "style-approval")
    selection_path = checked_ref(project, approval["selection"])
    selection = read_json(selection_path)
    validate_selection(project, selection)
    if approval["project_id"] != project.id or not approval["reviewer"].strip() or not approval["note"].strip():
        raise ValueError("style approval needs matching project, named reviewer and comparison note")
    style_profile(approval["style"])
    seen = set()
    for item in approval["samples"]:
        manifest = read_json(checked_ref(project, item["sample"]))
        if manifest["selection"] != approval["selection"] or manifest["style"] != approval["style"]:
            raise ValueError("style sample belongs to another selection/style")
        if manifest["sample_id"] in seen:
            raise ValueError("style approval repeats a sample")
        seen.add(manifest["sample_id"])
        for key in ("context", "prompt", "plan"):
            checked_ref(project, manifest[key])
        sample_project = Project(checked_ref(project, manifest["project"]))
        if render_signature(sample_project) != selection["render_sha256"]:
            raise ValueError("pilot project rendering settings differ from selected production setup")
        chapter = sample_project.chapter("sample")
        plan_path = sample_project.plan_path(chapter)
        if file_ref(project, plan_path) != manifest["plan"]:
            raise ValueError("pilot plan changed after sample production")
        plan = read_json(plan_path)
        check(sample_project, chapter, plan)
        review = read_json(checked_ref(project, item["review"]))
        run_dir = relative(sample_project, local_path(sample_project.root, review["audio"]["path"]).parent)
        _folder, run, binding = snapshot(sample_project, chapter, plan, manifest["plan"]["sha256"], run_dir)
        from fish_audiobook import DEFAULT_MODEL, load_config
        render = sample_project.data.get("render", {})
        config_path = local_path(sample_project.root, render["config"]) if render.get("config") else None
        from director_gate import verify_run
        verify_run(sample_project, chapter, plan, manifest["plan"]["sha256"], run, pilot=True)
        if run["model"] != render.get("model", DEFAULT_MODEL) or run["config"] != load_config(config_path)[0]:
            raise ValueError("pilot audio was rendered with another model/configuration")
        if validate_review(review, binding, run, plan):
            raise ValueError("style sample has not passed full listening approval")
    if seen != {s["id"] for s in selection["samples"]}:
        raise ValueError("style approval must cover every selected pilot sample")
    return selection


def approve(project, args, result):
    incoming = read_json(local_path(project.root, args.input))
    selection_path = local_path(project.root, args.selection)
    # Input is deliberately small: named human, chosen style, comparison note,
    # and paths to the chosen samples and their actual listening reviews.
    if set(incoming) != {"reviewer", "style", "note", "samples"}:
        raise ValueError("style approval input needs reviewer/style/note/samples")
    document = {"schema_version": "1.0", "project_id": project.id, "selection": file_ref(project, selection_path),
                **incoming}
    document["samples"] = [{"sample": file_ref(project, local_path(project.root, row["sample"])),
                             "review": file_ref(project, local_path(project.root, row["review"]))}
                            for row in incoming["samples"]]
    validate_style(project, document)
    path = selection_path.parent / "approvals" / f"{uuid.uuid4().hex}.json"
    write_json(path, document)
    result["artifacts"]["style_approval"] = relative(project, path)
    result["metrics"].update(style_id=document["style"]["id"], samples=len(document["samples"]))


def operate(project, args, result):
    {"pilot-select": select, "pilot-build": build, "pilot-approve": approve}[args.command](project, args, result)
