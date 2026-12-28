"""Offline paired evaluation of adjudicated dialogue targets. No production writes."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

FIELDS = ("speaker", "listener", "mode")
MODES = ("dialogue", "inner", "narration", "reported", "unknown")
STAGES = ("first", "final")
MISSING = object()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def identifier(value):
    return isinstance(value, str) and bool(value) and value.strip() == value


def entity_set(values):
    require(isinstance(values, list) and values and all(identifier(v) for v in values),
            "expected a non-empty entity array")
    require(len(set(values)) == len(values) and not set(values).intersection(
        {"unknown", "disputed", "not_applicable"}), "duplicate or reserved entity")
    return frozenset(values)


def normalize(field, value, gold=False):
    if gold and value == "disputed":
        return "disputed", None
    if field == "mode":
        require(value in MODES, "invalid mode")
        return ("unknown" if value == "unknown" else "known"), value
    require(isinstance(value, dict), "expected entity state")
    state = value.get("state")
    if state in ("unknown", "not_applicable"):
        require(set(value) == {"state"}, "unexpected entities")
        return state, None
    key = "sets" if gold else "ids"
    require(state == "known" and set(value) == {"state", key}, "invalid known state")
    if not gold:
        return state, entity_set(value[key])
    choices = value[key]
    require(isinstance(choices, list) and choices, "missing gold alternatives")
    return state, {entity_set(choice) for choice in choices}


def index(rows):
    require(isinstance(rows, list), "expected JSON array")
    result = {}
    for row in rows:
        require(isinstance(row, dict) and identifier(row.get("id")), "invalid target id")
        require(row["id"] not in result, "duplicate target id")
        result[row["id"]] = row
    return result


def classify(field, truth, raw):
    state, accepted = truth
    if raw is MISSING:
        return "missing"
    try:
        predicted, answer = normalize(field, raw)
    except ValueError:
        return "invalid"
    if state == "disputed":
        return "disputed"
    if state == "unknown" and predicted == "known":
        return "unsupported"
    if state == "known" and predicted == "unknown":
        return "abstained"
    if state != predicted:
        return "wrong_state"
    if field == "mode":
        return "correct" if answer == accepted else "wrong_mode"
    if state == "known" and answer not in accepted:
        return "wrong_entity"
    return "correct"


def ratio(n, d):
    return {"n": n, "d": d, "rate": n / d if d else None}


def compare(rows, left, right):
    # Do not credit a missing answer as an error corrected by an editor.
    pairs = [(r[left], r[right]) for r in rows
             if not {r[left], r[right]}.intersection({"missing", "invalid"})]
    gains = sum(a != "correct" and b == "correct" for a, b in pairs)
    losses = sum(a == "correct" and b != "correct" for a, b in pairs)
    return {"fixed": gains, "regressed": losses, "unpaired": len(rows) - len(pairs),
            "net": ratio(gains - losses, len(pairs))}


def summarize(rows, runs):
    scored = [r for r in rows if r["truth"] != "disputed"]
    n = len(scored)
    truth = Counter(r["truth"] for r in scored)
    result = {"targets": len(rows), "disputed": len(rows) - n}
    for name in runs:
        metrics = {}
        for stage in STAGES:
            counts = Counter(r[name + "_" + stage] for r in scored)
            metrics[stage] = {
                "counts": dict(counts), "accuracy": ratio(counts["correct"], n),
                "valid": ratio(n - counts["missing"] - counts["invalid"], n),
                "unsupported": ratio(counts["unsupported"], truth["unknown"]),
                "abstained": ratio(counts["abstained"], truth["known"])}
        metrics["revision"] = compare(scored, name + "_first", name + "_final")
        eligible = [r for r in scored if r[name + "_first"] not in ("invalid", "missing")]
        reviewed = [r for r in eligible if r[name + "_review"] is not None]
        metrics["review_coverage"] = ratio(len(reviewed), len(eligible))
        for key, good in (("false_block", True), ("detected", False)):
            subset = [r for r in reviewed if (r[name + "_first"] == "correct") == good]
            metrics[key] = ratio(sum(r[name + "_review"] == "reject" for r in subset), len(subset))
        result[name] = metrics
    if "candidate" in runs:
        result["paired"] = {stage: compare(scored, "baseline_" + stage, "candidate_" + stage)
                            for stage in STAGES}
    return result


def macro_accuracy(report, runs):
    """Each book with adjudicated targets contributes once within a stratum."""
    rates = defaultdict(list)
    for group in report:
        if group["dimension"] != "book":
            continue
        for run in runs:
            for stage in STAGES:
                key = (group["split"], group["sample"], group["field"], run, stage)
                value = group[run][stage]["accuracy"]["rate"]
                if value is not None:
                    rates[key].append(value)
    return [dict(split=s, sample=t, field=f, run=r, stage=a, books=len(values),
                 accuracy=sum(values) / len(values))
            for (s, t, f, r, a), values in sorted(rates.items())]


def evaluate(gold, baseline, candidate=None):
    targets = index(gold)
    require(targets, "empty gold")
    runs = {"baseline": index(baseline)}
    if candidate is not None:
        runs["candidate"] = index(candidate)
    for run in runs.values():
        require(run.keys() <= targets.keys(), "unmatched prediction id")
        for row in run.values():
            require(row.keys() <= {"id", "first", "final", "review"}, "unexpected run key")
            for key in (*STAGES, "review"):
                data = row.get(key, {})
                require(isinstance(data, dict) and data.keys() <= set(FIELDS), "invalid stage fields")
            require(all(v in ("accept", "reject") for v in row.get("review", {}).values()),
                    "invalid review decision")

    cases, groups, partitions = [], defaultdict(list), {}
    completion = defaultdict(Counter)
    for uid, target in targets.items():
        book, split = target.get("book"), target.get("split")
        require(identifier(book) and split in ("development", "holdout", "regression"),
                "invalid book or split")
        require(identifier(target.get("genre")) and target.get("sample") in ("random", "challenge"),
                "invalid genre or sample")
        require(partitions.setdefault(book, split == "holdout") == (split == "holdout"),
                "holdout book also used outside holdout")
        labels = target.get("gold")
        require(isinstance(labels, dict) and labels and labels.keys() <= set(FIELDS), "invalid gold fields")
        target_cases = []
        for field, label in labels.items():
            truth = normalize(field, label, gold=True)
            case = {"id": uid, "field": field, "truth": truth[0]}
            for name, run in runs.items():
                prediction = run.get(uid, {})
                for stage in STAGES:
                    raw = prediction.get(stage, {}).get(field, MISSING)
                    case[name + "_" + stage] = classify(field, truth, raw)
                case[name + "_review"] = prediction.get("review", {}).get(field)
            cases.append(case)
            target_cases.append(case)
            for dimension in ("all", "book", "genre"):
                key = (split, target["sample"], field, dimension, target.get(dimension) if dimension != "all" else None)
                groups[key].append(case)
        for name in runs:
            for stage in STAGES:
                key = (split, target["sample"], name, stage)
                complete = all(r[name + "_" + stage] not in ("invalid", "missing") for r in target_cases)
                completion[key]["targets"] += 1
                completion[key]["valid"] += int(complete)
    report = []
    for (split, sample, field, dimension, value), items in sorted(groups.items()):
        report.append(dict(split=split, sample=sample, field=field, dimension=dimension,
                           value=value, **summarize(items, runs)))
    coverage = [dict(split=s, sample=t, run=r, stage=a,
                     complete=ratio(v["valid"], v["targets"]))
                for (s, t, r, a), v in sorted(completion.items())]
    return {"version": 1, "groups": report, "cases": cases, "coverage": coverage,
            "macro": macro_accuracy(report, runs)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate")
    args = parser.parse_args()
    try:
        candidate = read(args.candidate) if args.candidate is not None else None
        require(args.candidate is None or candidate is not None, "expected candidate array")
        report = evaluate(read(args.gold), read(args.baseline), candidate)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
