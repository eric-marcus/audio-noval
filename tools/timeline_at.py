#!/usr/bin/env python3
"""Turn listening-note timestamps into run ids + plan segments, in one call.

Instead of reading the whole timeline.md (100+ rows) into the session:

    python3 tools/timeline_at.py audiobooks/<成品目录> 03:21 05:10 12:04.5

prints, for each time, the run playing then (with the previous/next run for
context), its plan segment numbers, speaker, take and text.  Read-only.
"""
import argparse
import json
import sys
from pathlib import Path


def parse_ts(value):
    parts = [float(x) for x in value.split(":")]
    sec = 0.0
    for x in parts:
        sec = sec * 60 + x
    return sec


def fmt(sec):
    return "-" if sec is None else f"{int(sec // 60):02d}:{sec % 60:05.2f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("times", nargs="+", help="mm:ss or hh:mm:ss (decimals ok)")
    ap.add_argument("--context", type=int, default=1, help="neighbour runs to show (default 1)")
    args = ap.parse_args()

    manifest = json.loads((args.out_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("manifest_version") != 2:
        sys.exit("manifest_version 2 required (render with the new fish_audiobook.py)")
    plan = json.loads((args.out_dir / "plan.json").read_text(encoding="utf-8"))
    seg_text = {}
    for scene in plan["scenes"]:
        for i, seg in enumerate(scene["segments"], 1):
            seg_text[(scene["id"], i)] = seg
    runs = [r for r in manifest["scenes"] if r.get("start") is not None]
    print(f"plan sha256 {manifest.get('plan_sha256')}")
    for t in args.times:
        sec = parse_ts(t)
        idx = next((i for i, r in enumerate(runs) if r["start"] <= sec < (r.get("end") or r["start"])), None)
        if idx is None:
            idx = min(range(len(runs)), key=lambda i: abs(runs[i]["start"] - sec)) if runs else None
        print(f"\n@{t}")
        if idx is None:
            print("  (no runs)")
            continue
        for j in range(max(0, idx - args.context), min(len(runs), idx + args.context + 1)):
            r = runs[j]
            mark = "▶" if j == idx else " "
            print(f" {mark} {fmt(r['start'])}–{fmt(r.get('end'))} {r['id']} {r['speaker']} take-{r.get('take')}")
            if j == idx:
                for n in r.get("segments") or []:
                    seg = seg_text.get((r["scene"], n)) or seg_text.get((r["id"].split("#")[0], n))
                    if seg:
                        d = f"（{seg['direction']}）" if seg.get("direction") else ""
                        print(f"     {r['id'].split('#')[0]}#{n}{d}｜{seg['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
