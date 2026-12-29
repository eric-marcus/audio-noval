"""Book-independent, SHA-bound, exact-segment rework; never regenerate a chapter."""
import copy
import json
import re
import uuid

from context_builder import ContextBuilder, compact
from pipeline_contract import read_json, sha256, validate_schema, write_json
from preproduction import relative

AT = re.compile(r"^(sc[0-9]+)#([1-9][0-9]*)$")


def target(plan, identity):
    match = AT.fullmatch(identity)
    if not match:
        raise ValueError("patch target must be a single scene#segment")
    scene = next((s for s in plan["scenes"] if s["id"] == match[1]), None)
    index = int(match[2]) - 1
    if scene is None or not 0 <= index < len(scene["segments"]):
        raise ValueError(f"patch target does not exist: {identity}")
    return scene, index


def apply(project, chapter, base, base_sha, patch, allowed=None):
    from audiobook import check
    from scene_direction import prune_roles
    validate_schema(patch, "plan-patch")
    if patch["base_plan_sha256"] != base_sha:
        raise ValueError("patch base SHA differs from current plan")
    whitelist = set(patch["allowed"])
    if not whitelist or (allowed is not None and whitelist != set(allowed)):
        raise ValueError("patch editing whitelist differs from dispatched targets")
    for identity in whitelist:
        target(base, identity)
    result, seen, speaker_edits = copy.deepcopy(base), set(), {}
    for operation in patch["edits"]:
        identity = operation["at"]
        if identity not in whitelist or identity in seen:
            raise ValueError("patch edits a target outside its whitelist or edits it twice")
        seen.add(identity)
        scene, index = target(result, identity)
        original, anchor = scene["segments"][index], operation["anchor"]
        if not anchor.strip() or anchor not in original["text"]:
            raise ValueError("patch anchor does not match the exact base text")
        changed = dict(original)
        for key, value in operation["changes"].items():
            if key in ("direction", "delivery", "particle") and value is None:
                changed.pop(key, None)
            else:
                changed[key] = value
        if "particle" in original or "particle" in changed:
            if (original.get("particle", {}).get("original", original["text"]) !=
                    changed.get("particle", {}).get("original", changed["text"])):
                raise ValueError("particle patch must preserve the original dialogue")
        if changed == original:
            raise ValueError("patch edit changes nothing; retain the base instead")
        if allowed is not None and {"speaker", "direction", "delivery"} & operation["changes"].keys():
            from s3_free_benchmark import check_generated
            check_generated(project, [changed])
        if allowed is not None and {"text", "particle"} & operation["changes"].keys():
            from render_listening import validate_generated_particles
            validate_generated_particles(project, [changed])
        scene["segments"][index] = changed
        if changed["speaker"] != original["speaker"]:
            speaker_edits[scene["id"]] = scene
    # No scene insertion/reindexing or implicit content rewrite is supported.
    if not seen:
        raise ValueError("rework did not produce any concrete edits")
    for scene in speaker_edits.values():
        prune_roles(scene)
    used = {seg["speaker"] for scene in result["scenes"] for seg in scene["segments"]}
    result["voices"] = {name: copy.deepcopy(base["voices"][name]) if name in base["voices"] else
                        {k: v for k, v in project.voices[name].items() if k in ("id", "title")} for name in sorted(used)}
    check(project, chapter, result)
    import fish_audiobook as fish
    from pipeline_contract import local_path
    config = project.data.get("render", {}).get("config")
    cfg, _path = fish.load_config(local_path(project.root, config) if config else None)
    def keys(value):
        return {r["id"]: fish.run_key("impact", r["compiled"], r.get('voice_id', value["voices"][r["speaker"]]["id"]),
                                      cfg["request"], fish.base_language(value["language"]),
                                      cfg["compile"].get("profile", "legacy"))
                for r in fish.plan_runs(value, cfg["compile"])}
    old, new = keys(base), keys(result)
    impact = {"edited_segments": sorted(seen), "changed_runs": sorted(k for k in new if new[k] != old.get(k)),
              "removed_runs": sorted(set(old) - set(new)), "unchanged_runs": sorted(k for k in new if new[k] == old.get(k))}
    return result, impact


def patch_command(project, chapter, plan, plan_sha, args, result):
    from pipeline_contract import local_path
    patch = read_json(local_path(project.root, args.input))
    updated, impact = apply(project, chapter, plan, plan_sha, patch)
    folder = project.plan_path(chapter).parent / "patches" / uuid.uuid4().hex
    write_json(folder / "patch.json", patch)
    write_json(folder / "candidate.json", updated)
    result["artifacts"].update(patch=relative(project, folder / "patch.json"), candidate=relative(project, folder / "candidate.json"))
    result["metrics"].update(impact=impact, base_plan_sha256=plan_sha)
    if args.apply:
        if sha256(project.plan_path(chapter).read_bytes()) != plan_sha:
            raise ValueError("plan changed before patch publication")
        path = project.publish(updated, chapter, force=True)
        result["artifacts"]["plan"] = relative(project, path)
        result["metrics"]["plan_sha256"] = sha256(path.read_bytes())
    else:
        result["status"] = "dry_run"


def windows(project, chapter, base, corrections, prompts):
    """Convert source-position corrections into bounded editable segment sets."""
    groups = {}
    for correction in corrections:
        identity = correction.get("at")
        if identity:
            scene, _index = target(base, identity)
            span = scene.get("source_range")
            if span and not (span["start_line"] <= correction["end_line"] and span["end_line"] >= correction["start_line"]):
                raise ValueError("correction source range does not overlap its target")
            selected = [identity]
        else:
            selected = [f"{s['id']}#{i}" for s in base["scenes"] if s.get("source_range") and
                        correction["start_line"] <= s["source_range"]["start_line"] and
                        s["source_range"]["end_line"] <= correction["end_line"]
                        for i in range(1, len(s["segments"]) + 1)]
        if not selected:
            raise ValueError("correction has no fully source-mapped scene; provide an explicit at target")
        from production_batch import checked_ref
        contexts = [read_json(checked_ref(project, p["context"]))["source"] for p in prompts]
        containing = [c for c in contexts if c["start_line"] <= correction["start_line"] <= correction["end_line"] <= c["end_line"]]
        if len(containing) != 1:
            raise ValueError("correction must fit in exactly one source chunk")
        span = containing[0]
        key = (span["start_line"], span["end_line"])
        group = groups.setdefault(key, {"start_line": key[0], "end_line": key[1], "allowed": [], "corrections": []})
        group["allowed"] = sorted(set(group["allowed"]) | set(selected))
        group["corrections"].append(correction)
    return list(groups.values())


def prompt_for(project, chapter, base, base_sha, window, directives):
    editable = []
    for identity in window["allowed"]:
        scene, index = target(base, identity)
        item = {"at": identity, **scene["segments"][index]}
        if intent := scene.get("performance", {}).get("intent"):
            item["read_only_intent"] = intent
        editable.append(item)
    instructions = (
        "PATCH_OUTPUT: Return JSON {base_plan_sha256,allowed,edits:[{at,anchor,changes:{speaker?,text?,direction?,delivery?}}]}. "
        "Only edit listed segment fields. Preserve unedited text/speaker/direction exactly. "
        "Do not regenerate scenes or return a chapter plan. Use exact text anchors. Narration stays verbatim. "
        "Fix the stated problems only; no-op edits and edits outside allowed are rejected.\n"
        + compact({"base_plan_sha256": base_sha, "allowed": window["allowed"], "editable": editable,
                   "corrections": window["corrections"]}))
    if project.data.get("dialogue_particles"):
        instructions = instructions.replace("changes:{speaker?,text?", "changes:{speaker?,text?,particle?", 1)
        instructions += "\nTo undo a particle, set particle to null and restore the original text."
    builder = ContextBuilder(project, directives=[*directives, instructions])
    return builder.prepare(chapter, window["start_line"], window["end_line"], output_mode="patch")


def produce(project, chapter, args, authorized, result):
    from preproduction import ask
    from production_batch import authorize
    from revision_control import checked
    base_path = checked(project, authorized["base_plan"])
    base_bytes = base_path.read_bytes()
    base, base_sha = json.loads(base_bytes), sha256(base_bytes)
    if project.plan_path(chapter).read_bytes() != base_bytes:
        raise ValueError("rework base changed; refusing to overwrite another edit")
    edits, allowed = [], []
    folder = project.plan_path(chapter).parent / "patches" / uuid.uuid4().hex
    for index, window in enumerate(authorized["windows"], 1):
        prompt, packet = prompt_for(project, chapter, base, base_sha, window, authorized["directives"])
        if packet["prompt_sha256"] != authorized["prompts"][index - 1]["sha256"]:
            raise ValueError("rework prompt changed after bounded dispatch")
        write_json(folder / f"context-{index:03d}.json", packet)
        body = ask(project, args, prompt, f"{project.id}/{chapter['id']} patch {index}")
        apply(project, chapter, base, base_sha, body, allowed=window["allowed"])
        edits.extend(body["edits"])
        allowed.extend(window["allowed"])
    document = {"base_plan_sha256": base_sha, "allowed": sorted(set(allowed)), "edits": edits}
    updated, impact = apply(project, chapter, base, base_sha, document, allowed=allowed)
    updated["production"] = authorized["provenance"]
    updated["rework_parent_sha256"] = base_sha
    write_json(folder / "patch.json", document)
    if authorize(project, args, chapter) != authorized or project.plan_path(chapter).read_bytes() != base_bytes:
        raise ValueError("rework lease/base changed during processing")
    path = project.publish(updated, chapter, force=True)
    result["artifacts"].update(plan=relative(project, path), patch=relative(project, folder / "patch.json"))
    result["metrics"].update(plan_sha256=sha256(path.read_bytes()), impact=impact, mode="bounded_patch")
