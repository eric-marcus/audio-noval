"""Local compatibility helper for Codex rollout JSONL. Emits aggregates only."""
import argparse
from collections import Counter
from datetime import date, datetime
import json
from statistics import median
from zoneinfo import ZoneInfo

FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")


def counts(record):
    if not isinstance(record, dict):
        return None
    values = tuple(record.get(k) for k in FIELDS)
    if any(type(v) is not int or v < 0 for v in values) or values[1] > values[0]:
        return None
    return values


def audit(args):
    zone = ZoneInfo(args.tz)
    previous, inputs, times = {}, [], []
    totals, daily, flags = Counter(), Counter(), Counter()
    session = "default"
    with open(args.log, encoding="utf-8") as stream:
        for line in stream:
            try:
                event = json.loads(line)
                body = event.get("payload", event)
                if event.get("type") == "session_meta":
                    session = body["id"]
                    continue
                if body.get("type") != "token_count":
                    continue
                stamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                if not stamp.tzinfo:
                    raise ValueError
                day = stamp.astimezone(zone).date()
                info = body.get("info") or body
                current = counts(info.get("total_token_usage"))
                last = counts(info.get("last_token_usage"))
                key = event.get("session_id", session)
                old = previous.get(key)
            except (ValueError, AttributeError, TypeError, KeyError):
                flags["malformed"] += 1
                continue
            if current:
                previous[key] = current
            if (args.start and day < args.start) or (args.end and day > args.end):
                continue
            if current and current == old:
                flags["duplicate"] += 1
                continue
            delta = tuple(a-b for a,b in zip(current, old)) if current and old else None
            if delta and (min(delta) < 0 or delta[1] > delta[0]):
                flags["reset_or_disorder"] += 1
                delta = None
            if not current:
                flags["no_cumulative"] += 1
                previous.pop(key, None)
            if current and not old and last != current:
                flags["unknown_prior"] += 1
            if delta and last and delta != last:
                flags["gap_or_mismatch"] += 1
            usage = last or delta
            if not usage:
                flags["unresolved"] += 1
                continue
            if not last:
                flags["delta_only"] += 1
            totals.update(dict(zip(FIELDS, usage)))
            inputs.append(usage[0])
            daily[str(day)] += usage[0]
            times.append(stamp.astimezone(zone))
    return dict(timezone=args.tz, observed_events=len(inputs), flags=flags,
                first=min(times).isoformat() if times else None, last=max(times).isoformat() if times else None,
                tokens=totals, uncached_input=totals["input_tokens"]-totals["cached_input_tokens"],
                median_input=median(inputs) if inputs else None, daily_input=daily,
                input_share_at_least_32k=(sum(i for i in inputs if i >= 32000)/sum(inputs) if sum(inputs) else None))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log")
    parser.add_argument("--tz", default="Asia/Shanghai")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    args = parser.parse_args()
    if args.start and args.end and args.start > args.end:
        parser.error("invalid date range")
    print(json.dumps(audit(args), indent=2))
