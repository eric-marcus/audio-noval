"""Offline comparison of disclosure opportunities and ordered thread checkpoints.

Gold rows share id, book, split, sample, at=[chapter,line,offset] (first two
1-based, offset 0-based). A disclosure has audience, channel, reveal (first
allowed position, or null for never), optional required and terms. Predictions
contain id and independently adjudicated disclosed boolean. Optional text is
screened for literal hints only, never used as a semantic verdict.

Thread rows have chain instead. Include the first occurrence of every chain
being compared. Predictions contain id, thread_id and optional ordered ranking
of earlier thread IDs from that same run. Use anonymous book and target IDs.
"""
import argparse
from collections import Counter, defaultdict
import json

from semantic_eval import identifier, index, ratio, read, require


def position(value):
    require(isinstance(value, list) and len(value) == 3 and all(type(x) is int for x in value)
            and value[0] > 0 and value[1] > 0 and value[2] >= 0, "invalid chapter/line/offset")
    return tuple(value)


def disclosure(target, prediction):
    require(prediction.keys() <= {"id", "disclosed", "text"}, "invalid disclosure prediction")
    require(identifier(target.get("audience")) and identifier(target.get("channel"))
            and "reveal" in target, "missing audience, channel or reveal boundary")
    forbidden = target["reveal"] is None or position(target["at"]) < position(target["reveal"])
    required = target.get("required", False)
    require(type(required) is bool and not (forbidden and required), "contradictory disclosure target")
    terms = target.get("terms", [])
    require(isinstance(terms, list) and all(identifier(t) for t in terms), "invalid terms")
    text = prediction.get("text", "")
    require(isinstance(text, str), "invalid text")
    hint = forbidden and any(term in text for term in terms)
    if "disclosed" not in prediction:
        outcome = "unjudged" if text else "missing"
    else:
        shown = prediction["disclosed"]
        require(type(shown) is bool, "expected boolean disclosure verdict")
        outcome = "leak" if forbidden and shown else "omitted" if required and not shown else "correct"
    return dict(outcome=outcome, forbidden=forbidden, required=required, literal_hint=hint)


def thread(target, prediction, anchors, owners, k):
    require(prediction.keys() <= {"id", "thread_id", "ranking"}, "invalid thread prediction")
    chain = target["chain"]
    require(identifier(chain), "invalid chain")
    continuing = chain in anchors
    anchor = anchors.get(chain)
    actual = prediction.get("thread_id")
    require("thread_id" not in prediction or identifier(actual), "invalid thread id")
    hit = None
    if "ranking" in prediction:
        ranking = prediction["ranking"]
        require(isinstance(ranking, list) and all(identifier(v) for v in ranking)
                and len(set(ranking)) == len(ranking), "invalid ranking")
        if anchor is not None:
            hit = anchor in ranking[:k]
    linked = actual in owners
    if actual is None:
        outcome = "missing"
    elif not continuing:
        outcome = "merge" if linked else "correct"
    elif anchor is None:
        outcome = "no_anchor"
    elif not linked:
        outcome = "duplicate"
    elif actual != anchor:
        outcome = "wrong_link"
    else:
        outcome = "correct"
    # Never repair a lost first occurrence using a later answer.
    if not continuing:
        anchors[chain] = actual if not linked else None
    if actual is not None:
        owners.add(actual)
    return dict(outcome=outcome, continuing=continuing, linked=linked, hit=hit)


def metrics(rows, kind):
    counts = Counter(r["outcome"] for r in rows)
    n = len(rows)
    valid = n - sum(counts[v] for v in ("unjudged", "missing", "no_anchor"))
    result = dict(counts=dict(counts), coverage=ratio(valid, n), accuracy=ratio(counts["correct"], n))
    if kind == "disclosure":
        forbidden = [r for r in rows if r["forbidden"]]
        judged = sum(r["outcome"] in ("correct", "leak") for r in forbidden)
        result.update(leak=ratio(counts["leak"], len(forbidden)),
                      judged_leak=ratio(counts["leak"], judged),
                      forbidden_coverage=ratio(judged, len(forbidden)),
                      omission=ratio(counts["omitted"], sum(r["required"] for r in rows)),
                      literal_hints=sum(r["literal_hint"] for r in rows))
    else:
        expected = [r for r in rows if r["continuing"]]
        correct = sum(r["outcome"] == "correct" for r in expected)
        ranked = [r["hit"] for r in expected if r["hit"] is not None]
        result.update(duplicate=ratio(counts["duplicate"], len(expected)),
                      merge=ratio(counts["merge"], n-len(expected)),
                      precision=ratio(correct, sum(r["linked"] for r in rows)),
                      recall=ratio(correct, len(expected)),
                      ranking_coverage=ratio(len(ranked), len(expected)),
                      recall_at_k=ratio(sum(ranked), len(ranked)))
    return result


def evaluate(gold, baseline, candidate=None, k=5):
    require(type(k) is int and k > 0, "invalid k")
    targets = index(gold)
    require(targets, "empty gold")
    runs = {"baseline": index(baseline)}
    if candidate is not None:
        runs["candidate"] = index(candidate)
    for run in runs.values():
        require(run.keys() <= targets.keys(), "unmatched prediction id")
    partitions, coordinates = {}, set()
    history = defaultdict(lambda: ({}, set()))
    chains = defaultdict(list)
    groups = defaultdict(list)
    cases = []
    for target in sorted(targets.values(), key=lambda x: position(x.get("at"))):
        uid, book = target["id"], target.get("book")
        split, sample = target.get("split"), target.get("sample")
        require(identifier(book) and split in ("development", "regression", "holdout")
                and sample in ("random", "challenge"), "invalid stratum")
        require(partitions.setdefault(book, split == "holdout") == (split == "holdout"),
                "holdout contamination")
        kind = "thread" if "chain" in target else "disclosure"
        if kind == "thread":
            require(not {"reveal", "audience", "required", "channel", "terms"}.intersection(target),
                    "mixed target types")
        case = dict(id=uid, kind=kind)
        audience = target.get("audience")
        channel = target.get("channel")
        for name, run in runs.items():
            prediction = run.get(uid, {})
            if kind == "thread":
                anchors, owners = history[book, split, name]
                case[name] = thread(target, prediction, anchors, owners, k)
            else:
                case[name] = disclosure(target, prediction)
        if kind == "thread":
            coord = book, split, position(target["at"])
            require(coord not in coordinates, "ambiguous thread order; use distinct offsets")
            coordinates.add(coord)
            chains[book, split, target["chain"]].append(case)
        cases.append(case)
        groups[book, split, sample, kind, audience, channel].append(case)
    summaries = []
    for (book, split, sample, kind, audience, channel), items in groups.items():
        summary = dict(book=book, split=split, sample=sample, kind=kind,
                       audience=audience, channel=channel)
        for name in runs:
            summary[name] = metrics([case[name] for case in items], kind)
        if candidate is not None:
            pairs = Counter()
            for case in items:
                a, b = case["baseline"]["outcome"], case["candidate"]["outcome"]
                if {a, b}.intersection({"missing", "unjudged", "no_anchor"}):
                    change = "unpaired"
                elif a == b:
                    change = "unchanged"
                else:
                    change = "fixed" if b == "correct" else "regressed" if a == "correct" else "changed_error"
                case["change"] = change
                pairs[change] += 1
            summary["paired"] = dict(pairs)
        summaries.append(summary)
    sequences = []
    for (book, split, _), items in chains.items():
        # Do not count a single observed plant as successful long-range continuity.
        sequence = dict(book=book, split=split, checkpoints=[r["id"] for r in items])
        for name in runs:
            outcomes = [case[name]["outcome"] for case in items]
            sequence[name] = dict(
                complete=not {"missing", "no_anchor"}.intersection(outcomes),
                continuous=all(v == "correct" for v in outcomes) if len(items) > 1 else None)
        sequences.append(sequence)
    return dict(version=1, k=k, groups=summaries, cases=cases, chains=sequences)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gold", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate")
    parser.add_argument("--k", type=int, default=5)
    args = parser.parse_args()
    try:
        candidate = read(args.candidate) if args.candidate is not None else None
        require(args.candidate is None or candidate is not None, "invalid candidate")
        report = evaluate(read(args.gold), read(args.baseline), candidate, args.k)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
