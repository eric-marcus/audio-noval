"""Offline, single-book accounting. Export a ledger, complete the JSON locally, then report."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3

SCOPES = ("setup", "production", "experiment")
FISH = {"render", "benchmark", "audition", "auto-audition"}
GEMINI = {"art", "relisten", "full", "auto-blind"}
UNITS = ("credits", "tokens", "fish_syntheses", "gemini_seconds")


def snapshot(path, book, scope):
    """Export only accounting fields. Old ledgers lack outcomes, labor and receipts."""
    data = dict(book=book, scope=scope, labor_complete=False, fees_complete=False,
                activities=[], charges=[], outcomes=[], waits=[], revisions=[])
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        data["missing_tables"] = sorted({"labor", "actual_fees", "outcomes", "improvements"} - tables)
        if "labor" in tables:
            for review, seconds in db.execute("SELECT review,seconds FROM labor"):
                data["activities"].append(dict(id=review, source="ledger", stage="listening", seconds=seconds))
        if "outcomes" in tables:
            data["outcomes"] = [dict(r) for r in db.execute(
                "SELECT stage, chapter, run_sha AS version, seconds FROM outcomes")]
        if "improvements" in tables:
            data["revisions"] = [dict(r) for r in db.execute(
                "SELECT batch, chapter, attempt FROM improvements")]
        fees = dict(db.execute("SELECT event,microusd FROM actual_fees")) if "actual_fees" in tables else {}
        batches = dict(db.execute("SELECT event,batch FROM reservations")) if "reservations" in tables else {}
        for event, stage, status, amount, credits in db.execute(
                "SELECT id,stage,status,amount,credits FROM events ORDER BY id"):
            if status in ("cached", "paused", "unsent") or stage in ("worker", "objective", "asr", "repair"):
                continue
            row = dict(id=str(event), stage=stage, batch=batches.get(event), status=status,
                       currency="USD", micros=fees.get(event), credits=credits)
            if event in fees:
                row["receipt"] = f"ledger:{event}"
            if stage == "benchmark":
                row["scope"] = "experiment"
            if status == "ok":
                if stage in FISH:
                    row["fish_syntheses"] = amount
                elif stage in GEMINI:
                    row["gemini_seconds"] = amount
            data["charges"].append(row)
    return data


def identifier(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing identifier")
    return value


def number(value):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError("expected nonnegative finite number")
    return value


def unique(rows, key):
    index = {}
    for row in rows:
        identity = key(row)
        if index.setdefault(identity, row) != row:
            raise ValueError("conflicting records for the same key")
    return list(index.values())


def allocate(activities):
    """Split each person's active time equally among simultaneous tasks."""
    points = defaultdict(list)
    for key, row in activities.items():
        if "start" in row or "end" in row:
            start, end = number(row["start"]), number(row["end"])
            events = points[identifier(row["operator"])]
            events.extend([(start, 1, key), (end, -1, key)])
            row["seconds"] = 0
        elif row.get("seconds") is not None:
            number(row["seconds"])
    for events in points.values():
        active = set()
        last = 0
        for t, direction, key in sorted(events):
            if active:
                share = (t-last)/len(active)
                for item in active:
                    activities[item]["seconds"] += share
            (active.add if direction == 1 else active.remove)(key)
            last = t


def normalize_labor(rows):
    grouped = defaultdict(list)
    for row in rows:
        identifier(row["stage"])
        identifier(row["source"])
        grouped[identifier(row["id"])].append(row)
    activities, conflicts = {}, []
    for key, group in grouped.items():
        # A bare ledger ticket may be supplemented with chapter metadata and a timer.
        row = dict(group[0])
        for field in ("scope", "stage", "chapter", "batch", "version", "touch"):
            values = {identifier(r[field]) for r in group if r.get(field) is not None}
            if len(values) > 1:
                raise ValueError("inconsistent activity attribution")
            if values:
                row[field] = values.pop()
        intervals, durations, operators = set(), set(), set()
        for item in group:
            if item.get("seconds") is not None:
                durations.add(number(item["seconds"]))
            if item.get("operator") is not None:
                operators.add(identifier(item["operator"]))
            if "start" in item or "end" in item:
                start, end = number(item.get("start")), number(item.get("end"))
                if end <= start:
                    raise ValueError("expected positive active interval")
                identifier(item.get("operator"))
                intervals.add((start, end))
                durations.add(end-start)
        if max(len(intervals), len(durations), len(operators)) > 1:
            conflicts.append(dict(id=key, sources=sorted({r["source"] for r in group})))
            for field in ("seconds", "start", "end"):
                row.pop(field, None)
        elif intervals:
            row["operator"] = operators.pop()
            row["start"], row["end"] = intervals.pop()
            row["seconds"] = durations.pop()
        elif durations:
            row["seconds"] = durations.pop()
        activities[key] = row
    allocate(activities)
    return list(activities.values()), conflicts


def latest(rows):
    current = {}
    for row in rows:  # chronological history, including version-specific withdrawals
        stage = row["stage"]
        if stage not in ("artistic_accepted", "technical_candidate"):
            raise ValueError("unknown outcome")
        key = stage, identifier(row["chapter"])
        version = identifier(row["version"])
        if row.get("revoked", False) is True:
            if key in current and current[key]["version"] == version:
                del current[key]
        elif row.get("revoked", False) is not False or not number(row["seconds"]):
            raise ValueError("invalid outcome")
        else:
            current[key] = row
    return current


def percentile(values, fraction):
    ordered = sorted(values)
    pos = (len(values)-1)*fraction
    left = math.floor(pos)
    return ordered[left] + (pos-left)*(ordered[math.ceil(pos)]-ordered[left])


def summarize(data, scopes):
    def selected(name):
        return [r for r in data[name] if r["scope"] in scopes]

    current = latest(selected("outcomes"))
    accepted = {ch: r for (stage, ch), r in current.items() if stage == "artistic_accepted"}
    hours = sum(r["seconds"] for r in accepted.values())/3600

    def rate(total):
        return round(total/hours, 9) if hours and total is not None else None

    activities = selected("activities")
    minutes, touches, chapter_minutes = Counter(), defaultdict(set), Counter()
    missing = []
    for row in activities:
        ch = row.get("chapter")
        if ch and row.get("touch"):
            touches[ch].add(identifier(row["touch"]))
        if row.get("seconds") is None:
            missing.append(row["id"])
        else:
            minutes[row["stage"]] += row["seconds"]/60
            if ch:
                chapter_minutes[ch] += row["seconds"]/60
    known = sum(minutes.values())
    complete = data.get("labor_complete") is True and not missing
    waits = defaultdict(list)
    for row in selected("waits"):
        waits[identifier(row["kind"])].append(number(row["seconds"]))
    revisions = Counter(identifier(r["chapter"]) for r in selected("revisions"))
    chapters = set(accepted) | set(revisions) | {r["chapter"] for r in activities if r.get("chapter")}
    charges = selected("charges")
    fees, unpriced, usage = Counter(), [], Counter()
    for row in charges:
        currency = identifier(row["currency"])
        amount = row.get("micros")
        if len(currency) != 3 or not currency.isascii() or not currency.isalpha() or not currency.isupper():
            raise ValueError("expected three-letter currency code")
        if amount is None:
            unpriced.append(row["id"])
        else:
            identifier(row.get("receipt"))
            if type(amount) is not int:
                raise ValueError("expected receipt and integer micro-units")
            fees[currency] += amount
        for unit in UNITS:
            if row.get(unit) is not None:
                usage[unit] += number(row[unit])
    paid = {k: v/1_000_000 for k, v in fees.items()}
    priced = data.get("fees_complete") is True and not unpriced
    return dict(
        accepted_hours=hours,
        technical_hours=sum(r["seconds"] for (s, _), r in current.items() if s == "technical_candidate")/3600,
        known_minutes=known, minutes=known if complete else None,
        minutes_per_hour=rate(known) if complete else None,
        handoff_minutes_per_hour=rate(minutes["handoff"]) if complete else None,
        duration_only=[r["id"] for r in activities if "start" not in r and r.get("seconds") is not None],
        known_minutes_by_stage=dict(minutes), missing_activities=missing,
        coverage=(len(activities)-len(missing))/len(activities) if activities and data.get("labor_complete") is True else None,
        known_paid=paid, paid=paid if priced else None,
        paid_per_hour={k: rate(v) for k, v in paid.items()} if priced and hours else None,
        unpriced_requests=unpriced, known_usage=dict(usage),
        waits_seconds={k: dict(count=len(v), median=percentile(v, .5), p90=percentile(v, .9))
                       for k, v in waits.items()},
        chapters={ch: dict(known_minutes=chapter_minutes[ch], touches=len(touches[ch]),
                           revisions=revisions[ch]) for ch in sorted(chapters)},
        first_pass_fraction=sum(not revisions[ch] for ch in accepted)/len(accepted)
        if accepted and data.get("revisions_complete") is True else None)


def report(data):
    book = identifier(data["book"])
    default = data["scope"]
    if default not in SCOPES:
        raise ValueError("invalid default scope")
    data = dict(data)
    for flag in ("labor_complete", "fees_complete", "revisions_complete"):
        if type(data.get(flag, False)) is not bool:
            raise ValueError("expected boolean completeness flag")
    for name in ("activities", "outcomes", "charges", "waits", "revisions"):
        data[name] = [{"scope": default, **r} for r in data.get(name, [])]
        if any(r["scope"] not in SCOPES for r in data[name]):
            raise ValueError("invalid scope")
    data["activities"], conflicts = normalize_labor(data["activities"])
    for key in ("charges", "waits"):
        data[key] = unique(data[key], lambda r: identifier(r["id"]))
    unique([r for r in data["charges"] if r.get("receipt")], lambda r: identifier(r["receipt"]))
    data["revisions"] = unique(data["revisions"], lambda r: (r["batch"], r["chapter"], r["attempt"]))
    return dict(book=book, conflicts=conflicts, missing_tables=data.get("missing_tables", []),
                project=summarize(data, {"setup", "production"}),
                **{s: summarize(data, {s}) for s in SCOPES})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("ledger", type=Path)
    export.add_argument("--book", required=True)
    export.add_argument("--scope", choices=SCOPES, required=True)
    commands.add_parser("report").add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        result = (snapshot(args.ledger, args.book, args.scope) if args.command == "export"
                  else report(json.loads(args.manifest.read_text(encoding="utf-8"))))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
