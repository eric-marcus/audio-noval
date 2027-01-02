"""Preview and commit budget decisions against the same SQLite snapshot as admission."""
import json
import re
import time

from execution_control import Ledger, Paused, digest, limits, provider_quote
from pipeline_contract import file_sha256, read_json


def add_options(args):
    if args.command == "batch-amend":
        delta = limits(args.add_syntheses, args.add_gemini_seconds, args.add_calls, args.add_microusd)
        if not any(delta.values()):
            raise ValueError("specify a positive budget increment")
        return delta
    return limits(calls=0)


def price(route):
    if len(route) == 2 and all("/" in part for part in route):
        return [price([part.partition("/")[0]]) for part in route]
    provider = "gemini" if route[0] == "s3-pro-free" else route[0]
    try:
        fee = provider_quote(provider)[0]
    except Paused:
        fee = None
    return {"provider": provider, "max_request_microusd": fee}


def task_snapshot(project, batch, terms, scopes):
    """Include mutable checkpoint identity in the approval, never raw book text."""
    folder = project.output
    if scopes == ["director"]:
        path = folder / "preproduction" / "director-budgets" / (batch + ".json")
        state = None
    elif scopes and scopes[0].startswith("script/"):
        path = folder / "batches" / batch / "batch.json"
        state = path.with_name("state.json")
    elif scopes and scopes[0].startswith("render/"):
        path = folder / "auto-production" / batch / "contract.json"
        state = path.with_name("progress.json")
    else:
        return {}, {}
    contract = read_json(path)
    if digest(contract) != terms["contract"]:
        raise ValueError("budget contract changed")
    snapshot = {"route": contract.get("text_route") or contract.get("route") or
                ["s3-pro-free", contract.get("gemini_model")]}
    if state and state.exists():
        snapshot["checkpoint_sha256"] = file_sha256(state)
    return snapshot, contract


def operate(project, args, result):
    batch = args.batch_id
    target = getattr(args, "to", None)
    for identity in (batch, target):
        if identity is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identity):
            raise ValueError("invalid batch ID")
    request = {"project_id": project.id, "action": args.command, "batch": batch,
               "operation_id": args.operation_id.strip(), "approver": args.approver.strip(),
               "reason": args.reason.strip(), "delta": add_options(args), "target": target}
    if not all(request[k] for k in ("operation_id", "approver", "reason")):
        raise ValueError("named approver, reason and unique operation ID required")
    ledger = Ledger(project)
    supplied = args.approved_change_sha256
    with ledger.db() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT approval,document FROM budget_changes WHERE operation_id=?",
                         (request["operation_id"],)).fetchone()
        if old:
            previous = json.loads(old["document"])
            if previous["request"] != request or supplied != old["approval"]:
                raise ValueError("operation ID already used, replay the exact approved change")
            result["metrics"].update(change_sha256=old["approval"], change=previous)
            return
        terms = ledger.terms(db, batch, active=False)
        if terms["state"] != "active" and not (args.command == "batch-migrate" and terms["state"] == "cancelled"):
            raise Paused("inactive batch: " + terms["state"])
        scopes = [row[0] for row in db.execute("SELECT scope FROM assignments WHERE batch=? ORDER BY scope", (batch,))]
        snapshot, contract = task_snapshot(project, batch, terms, scopes)
        used = ledger._usage(db, batch)
        pending = ledger._usage(db, batch, pending=True)
        caps = {k: v + request["delta"][k] for k, v in terms["caps"].items()}
        limits(caps["syntheses"], caps["gemini_seconds"], caps["calls"], caps["microusd"])
        change = {"request": request, "previous": terms, "scopes": scopes, **snapshot,
                  "pending": pending, "settled": {k: used[k] - pending[k] for k in used},
                  "ceilings": caps, "available": {k: caps[k] - used[k] for k in used}}
        state = "active"
        if args.command == "batch-cancel":
            state = "cancelled"
        if args.command == "batch-migrate":
            if any(pending.values()):
                raise Paused("pending requests require reconciliation before migration")
            from budget_migration import prepare
            successor, new_contract, publish = prepare(project, change, contract)
            if db.execute("SELECT 1 FROM approvals WHERE batch=?", (successor,)).fetchone():
                raise ValueError("migration target already approved")
            if new_contract.get("successor_of", batch) != batch:
                raise ValueError("replacement preview must name this predecessor")
            if new_contract["ceilings"] != caps:
                raise ValueError("target preview must use the current approved cumulative ceilings")
            change["price"] = price(change["route"])
            change["migration"]["price"] = price(change["migration"]["route"])
            state = "migrated"
        revision = digest(change)
        result["metrics"].update(change_sha256=revision, change=change)
        if supplied is None:
            result["status"] = "dry_run"
            return
        if supplied != revision:
            raise ValueError("budget preview changed, review a fresh change SHA")
        if state == "migrated":
            publish()
            db.execute("INSERT INTO approvals VALUES (?,?,?)",
                       (successor, digest(new_contract), json.dumps(caps, sort_keys=True)))
            db.execute("INSERT INTO budget_heads VALUES (?,?,?,?,?)",
                       (successor, terms["origin"], "active", json.dumps(caps), revision))
            for scope in change["migration"]["scopes"]:
                if db.execute("UPDATE assignments SET batch=? WHERE scope=? AND batch=?",
                              (successor, scope, batch)).rowcount != 1:
                    raise Paused("migration scope changed")
        db.execute("INSERT OR REPLACE INTO budget_heads VALUES (?,?,?,?,?)",
                   (batch, terms["origin"], state, json.dumps(caps), revision))
        db.execute("INSERT INTO budget_changes VALUES (?,?,?,?)",
                   (request["operation_id"], time.time(), revision, json.dumps(change, sort_keys=True)))
