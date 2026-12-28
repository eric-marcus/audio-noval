"""Local single-factor preflight for two approved research copies. Never dispatch or approve."""
import argparse
import json
from pathlib import Path

from auto_produce import render
from chapter_comparison import coverage
from context_builder import compact
from execution_control import READ_ONLY, digest
from fish_audiobook import load_config
from pipeline_contract import Project, file_sha256, local_path, read_json
from render_revision import run_joins
from source_ingest import test_mode

# Preserve cast, identity cutoffs, negative cues, source facts and mandatory structure.
OPTIONAL = {"E": ("event_context", ("goals",)),
            "C": ("scene_direction", ("play",)),
            "R": ("performance_memory", ("carry",))}


def reduced(prompt, support, factor, chapter):
    kind, fields = OPTIONAL[factor]
    before = "SUPPORT\n" + compact(support) + "\n"
    if prompt.count(before) != 1:
        raise ValueError("expected one matching writer SUPPORT block")
    changed = []
    for item in support:
        row = dict(item)
        if row["kind"] == kind and (factor != "R" or row["chapter_id"] != chapter):
            for field in fields:
                if row.get(field):
                    del row[field]
        changed.append(row)
    if changed == support:
        raise ValueError("factor absent from delivered writer input")
    return prompt.replace(before, "SUPPORT\n" + compact(changed) + "\n", 1)


def side(base, spec, name, chapter_id):
    entry = spec[name]
    project = Project(local_path(base, entry["project"]))
    chapter = project.chapter(chapter_id)
    if test_mode(project):
        raise ValueError("use approval-bound research copies")
    path = project.plan_path(chapter)
    plan = read_json(path)
    _, text = project.source(chapter)
    coverage(text, plan)
    prompt_path = local_path(project.root, entry["prompt"])
    prompt = prompt_path.read_bytes().decode()
    context = read_json(prompt_path.with_suffix(".context.json"))
    if (context["prompt_sha256"] != file_sha256(prompt_path) or context["chapter_id"] != chapter_id
            or context["project_id"] != project.id or context["source"]["sha256"] != plan["source"]["sha256"]):
        raise ValueError("stale writer context")
    settings = project.data.get("render", {})
    cfg = load_config(local_path(project.root, settings["config"]) if settings.get("config") else None)[0]
    dry = render(project, chapter, file_sha256(path), persist=False)
    runs = dry["compiled_runs"]
    gaps = run_joins(runs, cfg["assembly"]["gap_ms"])
    missing = set(dry["metrics"]["impact"]["synthesize_runs"])
    return dict(prompt=prompt, support=context["support"], script=digest(plan["scenes"]),
                approval=digest(dry["metrics"]["director_approval"]),
                controls=digest([plan["source"]["sha256"], plan["language"], cfg, dry["metrics"]["model"],
                                 {k: v["id"] for k, v in plan["voices"].items()}]),
                requests=[r["key"] for r in runs],
                assembly=[(r["speaker"], gaps.get(r["id"], {}).get("gap_ms")) for r in runs],
                missing=len(missing), characters=sum(len(r["compiled"]) for r in runs if r["id"] in missing))


def compare(spec, base):
    factor, chapter = spec["factor"], spec["chapter"]
    if factor not in OPTIONAL or type(spec["max_redos"]) is not int or spec["max_redos"] < 0:
        raise ValueError("provide E/C/R and nonnegative shared redo limit")
    token = READ_ONLY.set(True)
    try:
        a, b = (side(base, spec, name, chapter) for name in ("full", "reduced"))
    finally:
        READ_ONLY.reset(token)
    if a["controls"] != b["controls"]:
        raise ValueError("source, voice, model or mix changed")
    if reduced(a["prompt"], a["support"], factor, chapter) != b["prompt"]:
        raise ValueError("writer input differs beyond selected optional field")
    changes = {k: a[k] != b[k] for k in ("script", "requests", "assembly")}
    if not changes["script"]:
        decision = "stop_at_script"
    elif not changes["requests"]:
        decision = "local_remix_only" if changes["assembly"] else "stop_at_compiler"
    else:
        decision = "review_budget"
    planned = a["missing"] + b["missing"] if decision == "review_budget" else 0
    maximum = planned+2*spec["max_redos"] if decision == "review_budget" else 0
    quote = spec.get("max_microusd_per_run")
    if quote is not None and (type(quote) is not int or quote < 0 or not spec.get("quote_reference")):
        raise ValueError("require an explicit nonnegative per-run quote and reference")
    return dict(factor=factor, next=decision, changes=changes, planned_new_runs=planned,
                max_new_runs=maximum,
                initial_characters=a["characters"]+b["characters"] if planned else 0,
                estimated_ceiling_microusd=maximum*quote if quote is not None else None,
                authorized=False, dispatched=0,
                evidence={name: {k: digest(row[k]) for k in ("prompt", "script", "approval", "requests", "assembly")}
                          for name, row in (("full", a), ("reduced", b))})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="JSON with chapter, factor, max_redos, full/reduced {project,prompt}")
    args = parser.parse_args()
    try:
        print(json.dumps(compare(read_json(args.spec), args.spec.resolve().parent), indent=2))
    except (ValueError, KeyError, OSError, TypeError) as exc:
        parser.error(str(exc))
