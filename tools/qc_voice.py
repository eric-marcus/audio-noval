#!/usr/bin/env python3
"""Flag render runs whose voice drifts from the rest of that character.

Reads <output dir>/manifest.json (manifest_version 2 or 3 from fish_audiobook.py
render), embeds every run with Resemblyzer, and scores each run against the
centroid of that speaker's long runs (>= --base-sec), which are the most
stable takes.  Also flags speaking-rate outliers.

Embeddings are cached by audio content hash in a sibling hidden directory, so
re-running QC after a local redo does not re-embed unchanged audio.

    pip install resemblyzer librosa
    python3 tools/qc_voice.py audiobooks/<chapter-dir>
    python3 tools/qc_voice.py audiobooks/<chapter-dir> --takes   # rank cached takes too

Writes qc.md and qc.json into the output dir and prints the --redo / --select
arguments for the flagged runs.  Thresholds are starting points from chapter
001 (long runs 0.96-0.99, drifting short runs 0.67-0.81); tune by ear.
Embeddings of clips under ~2 s are noisy, so short runs get a looser bar.
"""
import argparse
import hashlib
import json
import statistics
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

try:
    import librosa
    import numpy as np
    from resemblyzer import VoiceEncoder, preprocess_wav
except ImportError as exc:
    sys.exit(f"missing dependency ({exc}); pip install resemblyzer librosa")

EMBED_CACHE_VERSION = b"resemblyzer-embedding-v1\0"


def embed(enc, path):
    wav, _ = librosa.load(str(path), sr=16000)
    wav = preprocess_wav(wav, source_sr=16000)
    if len(wav) < 1600:
        return None
    return enc.embed_utterance(wav)


def embed_cached(enc, path, cache_dir):
    """Reuse embeddings for byte-identical audio across QC reruns."""
    digest = hashlib.sha256(EMBED_CACHE_VERSION)
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    cache_dir = Path(cache_dir)
    cache_path = cache_dir / f"{digest.hexdigest()}.npy"
    try:
        vector = np.load(cache_path, allow_pickle=False)
        if vector.ndim == 1 and np.isfinite(vector).all():
            return vector
    except (EOFError, OSError, ValueError):
        pass

    vector = embed(enc, path)
    if vector is None:
        return None

    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return vector
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=cache_dir, prefix=".embedding-", suffix=".npy",
                                         delete=False) as temp:
            temp_path = Path(temp.name)
            np.save(temp, vector, allow_pickle=False)
        temp_path.replace(cache_path)
    except OSError:
        pass
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return vector


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--base-sec", type=float, default=6.0, help="runs at least this long form the reference")
    ap.add_argument("--short-sec", type=float, default=2.5)
    ap.add_argument("--min-short", type=float, default=0.75, help="threshold for runs < short-sec")
    ap.add_argument("--min-long", type=float, default=0.85, help="threshold for longer runs")
    ap.add_argument("--rate-tol", type=float, default=0.35, help="flag chars/sec this far from the speaker median")
    ap.add_argument("--takes", action="store_true", help="also score every cached take of flagged runs")
    ap.add_argument("--cache-dir", type=Path, help="default <out_dir>/../.run-cache")
    args = ap.parse_args()

    manifest = json.loads((args.out_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("manifest_version") not in (2, 3):
        sys.exit("needs a render manifest v2 or v3")
    if manifest["manifest_version"] == 3:
        from render_revision import inside, verify
        for row in manifest["scenes"]:
            if row.get("status") == "ok":
                verify(inside(args.out_dir, row["output"]), row["output_sha256"])
                verify(inside(args.out_dir, row["raw_asset"]), row["raw_sha256"])
    runs = [r for r in manifest["scenes"] if r.get("status") == "ok"]
    enc = VoiceEncoder(verbose=False)
    embedding_cache = args.out_dir.parent / ".qc-embedding-cache"
    for r in runs:
        r["_emb"] = embed_cached(enc, args.out_dir / r["output"], embedding_cache)

    by_spk = {}
    for r in runs:
        by_spk.setdefault(r["speaker"], []).append(r)

    rows, flagged, centroids = [], [], {}
    for spk, rs in by_spk.items():
        base = [r for r in rs if r["duration"] >= args.base_sec and r["_emb"] is not None]
        if not base:
            base = sorted([r for r in rs if r["_emb"] is not None], key=lambda r: -r["duration"])[:1]
        if not base:
            continue
        c = np.mean([r["_emb"] for r in base], axis=0)
        c /= np.linalg.norm(c)
        centroids[spk] = c
        rates = [r["text_chars"] / r["duration"] for r in rs if r["duration"] >= 3]
        med = statistics.median(rates) if rates else None
        for r in rs:
            sim = float(r["_emb"] @ c) if r["_emb"] is not None else None
            short = r["duration"] < args.short_sec
            bar = args.min_short if short else args.min_long
            rate = r["text_chars"] / r["duration"] if r["duration"] else 0
            issues = []
            if sim is None:
                issues.append("too short to embed")
            elif sim < bar:
                issues.append(f"voice {sim:.2f} < {bar}")
            if med and r["duration"] >= 1.0 and abs(rate - med) / med > args.rate_tol:
                issues.append(f"rate {rate:.1f}/s vs {med:.1f}")
            row = {"id": r["id"], "speaker": spk, "start": r.get("start"), "duration": r["duration"],
                   "similarity": None if sim is None else round(sim, 3), "base": r in base,
                   "rate": round(rate, 2), "issues": issues, "key": r["key"], "take": r["take"],
                   "text": r["text"][:40]}
            rows.append(row)
            if issues and r["speaker"] != "群声":
                flagged.append(row)

    if args.takes and flagged:
        cache = args.cache_dir or args.out_dir.parent / ".run-cache"
        for row in flagged:
            c = centroids.get(row["speaker"])
            scores = []
            for take in sorted((cache / row["key"]).glob(f"take-*.{manifest['config']['request']['format']}")):
                if take.with_suffix(".invalid").exists():
                    continue
                metadata = take.with_suffix(".json")
                if metadata.exists() and hashlib.sha256(take.read_bytes()).hexdigest() != json.loads(metadata.read_bytes())["sha256"]:
                    sys.exit(f"cached take SHA changed: {take.name}")
                e = embed_cached(enc, take, embedding_cache)
                if e is not None and c is not None:
                    scores.append((int(take.stem.split("-")[1]), round(float(e @ c), 3)))
            row["takes"] = scores
            if len(scores) > 1:
                row["best_take"] = max(scores, key=lambda x: x[1])[0]

    # cross-speaker similarity: voices that may be hard to tell apart
    names = sorted(centroids)
    close = sorted(((float(centroids[a] @ centroids[b]), a, b) for i, a in enumerate(names) for b in names[i + 1:]
                    if "narrator" not in (a, b)), reverse=True)[:5]

    out = {"out_dir": str(args.out_dir), "plan_sha256": manifest.get("plan_sha256"),
           "thresholds": {"short_sec": args.short_sec, "min_short": args.min_short, "min_long": args.min_long},
           "runs": rows, "flagged": [r["id"] for r in flagged],
           "closest_speakers": [{"a": a, "b": b, "similarity": round(s, 3)} for s, a, b in close]}
    (args.out_dir / "qc.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    def ts(v):
        return "-" if v is None else f"{int(v // 60):02d}:{v % 60:05.2f}"
    md = [f"# 音色 QC — {manifest['title']}", "",
          f"plan `{(manifest.get('plan_sha256') or '')[:12]}` ｜ run {len(rows)} ｜ 标记 {len(flagged)}", "",
          "| 时间 | run | 说话人 | 时长 | 相似度 | take | 问题 | 文本 |", "|---|---|---|---|---|---|---|---|"]
    for r in flagged:
        tk = r.get("takes")
        tk_s = f"{r['take']}" + (f"（各 take：{tk}）" if tk else "")
        md.append(f"| {ts(r['start'])} | `{r['id']}` | {r['speaker']} | {r['duration']:.1f}s | {r['similarity']} | "
                  f"{tk_s} | {'；'.join(r['issues'])} | {r['text']} |")
    md += ["", "## 最接近的角色对（同场时容易听混）", ""]
    md += [f"- {c['a']} / {c['b']}：{c['similarity']}" for c in out["closest_speakers"]]
    (args.out_dir / "qc.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print("\n".join(md))
    redo = [r["id"] for r in flagged if "best_take" not in r or r["best_take"] == r["take"]]
    select = [f"{r['id']}={r['best_take']}" for r in flagged if r.get("best_take") and r["best_take"] != r["take"]]
    print("")
    if select:
        print(f"SELECT={','.join(select)}")
    if redo:
        print(f"REDO={','.join(redo)}")
    if not flagged:
        print("QC OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
