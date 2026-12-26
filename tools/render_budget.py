"""Bind a Fish dispatch to a single reservation in its project's ledger."""

from pathlib import Path

from execution_control import Paused, digest


def render_binding(project, args, plan_sha, requests, impact, config, baseline):
    paths = {}
    for option in ("plan", "input", "config", "cache_dir", "out_root", "expected_requests",
                   "baseline_manifest", "legacy_manifest"):
        value = getattr(args, option, None)
        paths[option] = str(Path(value).resolve()) if value else None
    return digest({
        "project": str(project.path), "project_config": project.data, "paths": paths,
        "plan_sha256": plan_sha, "director_sha256": args.director_sha256,
        "redo": args.redo, "select": args.select, "scope": args.scope,
        "global_remix": args.global_remix, "renderer_config": config,
        "baseline": baseline, "requests": requests, "impact": impact,
        "syntheses": len(impact["synthesize_runs"]),
    })


def check_assignment(db, chapter, plan_sha, batch):
    row = db.execute("SELECT batch FROM assignments WHERE scope=?",
                     (f"render/{chapter}/{plan_sha}",)).fetchone()
    owner = row["batch"] if row else None
    if owner == batch:
        return
    if owner:
        raise Paused(f"scope already assigned: resume batch {owner}")
    raise Paused("render scope is not assigned to this batch")


def dispatch(ledger, event, chapter, plan_sha, model, binding, count):
    def validate(db):
        row = db.execute("""SELECT batch FROM events JOIN reservations ON event=id
            WHERE id=? AND stage='render' AND scope=? AND model=? AND amount=? AND syntheses=? AND detail=?""",
                         (event, chapter, model, count, count, binding)).fetchone()
        if not row:
            raise Paused("render cost reservation does not match these requests")
        check_assignment(db, chapter, plan_sha, row["batch"])

    ledger.sending(event, validate=validate)
