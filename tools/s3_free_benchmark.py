"""Eight fixed Chinese speech samples using a locally authorized Fish voice."""
import argparse
import hashlib
import json
import time
from pathlib import Path

import fish_audiobook as fish
import s3_free
from pipeline_contract import atomic_write, write_json

LINE = "灯先别关，我马上回来。"
CASES = {
    "01-plain": (LINE, {}, False),
    "02-chinese-cue": (LINE, {"direction": "轻声叮嘱，语气克制"}, False),
    "03-english-cue": (LINE, {"delivery": {"action": "remind"}}, False),
    "04-focus": (LINE, {"delivery": {"focus": "别", "effect": "emphasis"}}, False),
    "05-tone3": ("他沿着河岸找到了那家银行。", {}, False),
    "06-speaker": (LINE, {}, True),
    "07-narration": ("傍晚，雨停了。她把木门推开一条缝。门外的石板还湿着。"
                     "她没有马上出去，站在门边听了一会儿。远处有人走过，"
                     "脚步声一下一下，最后消失在街角。", {}, False),
    "08-pause": ("听……门口有脚步。先别出声。", {"delivery": {"action": "warn"}}, False),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--speaker", default="narrator")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    voice = json.loads(args.project.read_bytes())["voices"][args.speaker]["id"]
    cfg = fish.load_config(Path(__file__).resolve().parents[1] / "config/s3_free.json")[0]
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for name, (line, direction, tagged) in CASES.items():
        table = {"银行": ["yin2", "hang2"]} if name == "05-tone3" else {}
        compiled = s3_free.segment(dict(direction, text=line), table)
        if tagged:
            compiled = "<|speaker:0|>" + compiled
        ref = [voice] if tagged else voice
        payload = dict(cfg["request"], text=compiled, reference_id=ref, language="zh")
        key = fish.run_key(s3_free.MODEL, compiled, voice, cfg["request"], compile_profile=s3_free.MODEL)
        out = args.output / f"{name}-{key}.wav"
        row = {"case": name, "model": s3_free.MODEL, "payload": payload, "file": out.name}
        started = time.monotonic()
        try:
            cached = out.exists()
            audio = out.read_bytes() if cached else fish.synthesize(
                compiled, ref, "zh", s3_free.MODEL, cfg["request"], max_attempts=1)[0]
            row.update(status="ok", cached=cached, seconds=s3_free.check_audio(audio),
                       sha256=hashlib.sha256(audio).hexdigest())
            if not cached:
                atomic_write(out, audio)
        except (ValueError, fish.SceneError, fish.Fatal) as exc:
            row.update(status="failed", error=str(exc))
        row["wall_seconds"] = round(time.monotonic() - started, 3)
        results.append(row)
        write_json(args.output / "results.json", results)
        print(name, row["status"], row.get("seconds", row.get("error")), flush=True)
        if row["status"] == "failed" and any(x in row["error"] for x in ("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 429")):
            break
    return 0 if len(results) == len(CASES) and all(r["status"] == "ok" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
