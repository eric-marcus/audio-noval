#!/usr/bin/env python3
"""Render a planned chapter to a multi-speaker MP3 with Fish Audio.

Subcommands:

  voices    list public, trained Voice Library voices for a language
  validate  check a plan.json for schema and speaker-attribution errors
  render    synthesize a plan.json into <summary>-<timestamp>/ with
            manifest.json and timeline.md

Render is incremental.  Each speaker run (consecutive segments of one
speaker inside a scene) is cached under a key built from model, compiled
text, voice id and every request parameter.  Re-rendering an edited plan
only synthesizes the runs whose key changed; everything else is reused
byte-for-byte, so untouched lines never get a fresh (different) take.

  --dry-run            show which runs would be synthesized, call nothing
  --redo sc02#12,sc03  new take for runs whose text is fine but audio is not
  --select sc02#12=1   go back to an earlier take
  --config FILE        request/assembly parameters (recorded in manifest)

Run ids are <scene>#<first>-<last> plan segment numbers (1-based).

No third-party dependencies. Requires FISH_API_KEY, ffmpeg and ffprobe.
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

API_TTS = os.environ.get("FISH_API_TTS", "https://api.fish.audio/v1/tts")
API_MODELS = "https://api.fish.audio/model"
DEFAULT_MODEL = "s3-pro-free"
RENDER_PAUSED = 75


class Fatal(Exception):
    pass


class SceneError(Exception):
    pass


class UnknownOutcome(Fatal):
    """Dispatch may have reached the provider; never retry automatically."""


def transport_reason(exc, secret):
    reason = str(exc).replace(secret, "[redacted]") if secret else str(exc)
    reason = re.sub(r"https?://\S+", "[url]", reason)
    reason = re.sub(r"(?i)bearer\s+\S+", "Bearer [redacted]", reason)
    return " ".join(reason.split())[:500]


def log(msg):
    print(msg, flush=True)


def api_key():
    key = os.environ.get("FISH_API_KEY", "")
    if not key:
        raise Fatal("FISH_API_KEY is not set")
    return key


def http_json(url, timeout=60):
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {api_key()}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def base_language(lang):
    return (lang or "en").split("-")[0].split("_")[0].lower()


def fetch_voices(lang, page_size=30):
    """Public, trained voices for a language, most used first."""
    lang = base_language(lang)
    query = urllib.parse.urlencode({
        "language": lang, "sort_by": "task_count", "page_size": page_size,
    })
    try:
        data = http_json(f"{API_MODELS}?{query}")
        items = data.get("items", []) if isinstance(data, dict) else []
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as exc:
        raise Fatal(f"voice lookup failed: {exc}") from exc

    voices = [
        v for v in items
        if v.get("_id")
        and v.get("visibility", "public") == "public"
        and v.get("state", "trained") == "trained"
    ]
    if not voices and lang != "en":
        return fetch_voices("en", page_size)
    return voices


def clean(text):
    """Remove markup, quotes and brackets so only spoken words remain."""
    text = str(text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)   # markdown images
    text = re.sub(r"\[[^\]]*\]\([^)]*\)", "", text)    # markdown links
    text = re.sub(r"<\|[^|]*\|>", "", text)            # reserved / stray tags
    for ch in "“”‘’[]\"":
        text = text.replace(ch, "")
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip("：:，,、 ")



def split_runs(segments):
    """Group consecutive segments by speaker.

    Each group becomes one synthesis request, so a request never sees a
    speaker switch mid-stream: 旁白->郭洵->旁白->郭洵 becomes four runs
    instead of one, which keeps per-role timbre stable.
    """
    runs = []
    for seg in segments:
        if runs and runs[-1]["speaker"] == seg["speaker"]:
            runs[-1]["segments"].append(seg)
        else:
            runs.append({"speaker": seg["speaker"], "segments": [seg]})
    return runs



def compile_run(run, speaker_tag=True, *, mapping=None, first_segment=1):
    """Compile one speaker-contiguous run; a single speaker means one voice."""
    parts = []
    offset = 0
    for number, seg in enumerate(run["segments"], first_segment):
        piece = "<|speaker:0|>" if speaker_tag else ""
        if seg.get("direction"):
            piece += f"[{clean(seg['direction'])}] "
        piece += seg["text"]
        if mapping is not None:
            mapping.append({"segment": number, "start": offset, "end": offset + len(piece)})
            offset += len(piece)
        parts.append(piece)
    return "".join(parts)


def normalize_voice(value):
    if isinstance(value, str):
        return {"id": value, "title": ""}
    if isinstance(value, dict) and value.get("id"):
        return {"id": value["id"], "title": value.get("title", "")}
    return None


def resolve_voices(plan, language, warnings, strict=False):
    """Map every speaker to a voice id, filling gaps from the public library."""
    declared = {name: normalize_voice(v) for name, v in (plan.get("voices") or {}).items()}
    declared = {k: v for k, v in declared.items() if v}
    if strict:
        used = {seg["speaker"] for scene in plan["scenes"] for seg in scene["segments"]}
        if used - declared.keys():
            raise Fatal(f"missing locked voices: {sorted(used - declared.keys())}")
        return declared

    # FISH_VOICE_OVERRIDES="角色=id,角色2=id2" forces a voice for named speakers,
    # e.g. when a locked id turns out muddy or accented in practice.
    for pair in os.environ.get("FISH_VOICE_OVERRIDES", "").split(","):
        pair = pair.strip()
        if "=" not in pair:
            continue
        name, vid = pair.split("=", 1)
        name, vid = name.strip(), vid.strip()
        if vid:
            declared[name] = {"id": vid, "title": ""}
            warnings.append(f"voice overridden for {name!r}: {vid}")

    speakers = []
    for scene in plan["scenes"]:
        for seg in scene["segments"]:
            if seg["speaker"] not in speakers:
                speakers.append(seg["speaker"])

    missing = [s for s in speakers if s not in declared]
    narrator_id = declared.get("narrator", {}).get("id")
    borrow_narrator = [
        name for name, v in declared.items()
        if name != "narrator" and narrator_id and v["id"] == narrator_id
    ]
    if missing or borrow_narrator:
        pool = fetch_voices(language)
        used = {v["id"] for v in declared.values()}
        for name in missing:
            pick = next((v for v in pool if v["_id"] not in used), None)
            if pick is None:
                pick = next((v for v in pool), None)
            if pick is None:
                raise Fatal(f"no public voice available for language {language!r}")
            declared[name] = {"id": pick["_id"], "title": pick.get("title", "")}
            used.add(pick["_id"])
            warnings.append(
                f"voice auto-assigned for {name!r}: {pick.get('title') or pick['_id']}"
            )
        # Bible constraint: the narrator voice must not double for any other
        # speaker (e.g. 群声 borrowing the narrator id); hand them a distinct
        # crowd voice instead.
        for name in borrow_narrator:
            pick = next((v for v in pool if v["_id"] not in used), None)
            if pick is None:
                pick = next((v for v in pool), None)
            if pick is None:
                raise Fatal(f"no public voice available for language {language!r}")
            declared[name] = {"id": pick["_id"], "title": pick.get("title", "")}
            used.add(pick["_id"])
            warnings.append(
                f"voice reassigned for {name!r} (was narrator's id): "
                f"{pick.get('title') or pick['_id']}"
            )

    ids = [v["id"] for v in declared.values()]
    reused = {i for i in ids if ids.count(i) > 1}
    if reused:
        warnings.append(f"voices reused across speakers: {sorted(reused)}")
    return declared


def probe_duration(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, check=True,
        )
        return float(out.stdout.strip() or 0)
    except Exception:
        return 0.0



def slugify(text):
    text = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
    text = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", text)
    text = re.sub(r"-+", "-", text).strip("-_")
    return text[:48] or "chapter"


def unique_dir(root, name):
    candidate = root / name
    n = 2
    while candidate.exists():
        candidate = root / f"{name}-{n}"
        n += 1
    return candidate


def load_plan(path, raw_bytes=None, strict=False):
    try:
        plan = json.loads(raw_bytes if raw_bytes is not None else Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Fatal(f"cannot read plan: {exc}") from exc
    if not isinstance(plan, dict) or not isinstance(plan.get("scenes"), list):
        raise Fatal("plan must be an object with a scenes array")
    if not plan["scenes"]:
        raise Fatal("plan has no scenes")

    for i, scene in enumerate(plan["scenes"], 1):
        segs = scene.get("segments")
        if not isinstance(segs, list) or not segs:
            raise Fatal(f"scene {i} has no segments")
        for seg in segs:
            if not isinstance(seg.get("speaker"), str) or not isinstance(seg.get("text"), str):
                raise Fatal(f"scene {i}: each segment needs speaker and text")
            if strict:
                continue
            seg["text"] = clean(seg["text"])
            seg["direction"] = clean(seg["direction"]) if seg.get("direction") else None
            if not seg["text"]:
                raise Fatal(f"scene {i}: empty text after sanitizing")
        scene.setdefault("id", f"sc{i:02d}")
    plan.setdefault("language", "en")
    plan.setdefault("title", "Chapter")
    plan.setdefault("summary", plan.get("title") or "chapter")
    return plan


NARRATOR_DIALOGUE = re.compile(
    r"[“”\"「」『』]|(问道|说道|喊道|答道|said|asked|replied)[：:]"
)


def norm_text(text):
    """Whitespace- and punctuation-free form, for duplicate detection."""
    return re.sub(r"[\s\W_]+", "", str(text))


QUOTED = re.compile(r"[“「『]([^”」』]*)[”」』]")


def source_unit_counts(source_text):
    """How many times each spoken unit appears in the source chapter.

    Units are whole source lines (quotes removed), sentence-sized parts of
    multi-sentence lines, and every quoted span.  This is the source of truth
    for "真实重复": the book may repeat
    a line on purpose (笔谈旁白、两声「宝无全！」), so a plan may never carry a
    unit more often than the author does.
    """
    counts = {}
    for line in str(source_text).splitlines():
        line = line.strip()
        if not line:
            continue
        bare_text = QUOTED.sub("", line)
        bare = norm_text(bare_text)
        if bare:
            counts[bare] = counts.get(bare, 0) + 1
        # Plans often split a source paragraph into sentence-sized narration
        # runs. Count those exact units too, while avoiding double-counting a
        # one-sentence line as both a full line and a sentence.
        for sentence in re.split(r"(?<=[。！？；…])", bare_text):
            unit = norm_text(sentence)
            if unit and unit != bare:
                counts[unit] = counts.get(unit, 0) + 1
        for span in QUOTED.findall(line):
            unit = norm_text(span)
            if unit:
                counts[unit] = counts.get(unit, 0) + 1
    return counts


def repeated_beyond_source(plan, source_text):
    """Errors for text the plan repeats more often than the source does.

    Rule (A): a normalized text may appear in the plan at most as many times
    as it appears in the source.  Comparison is exact, not containment, so a
    narration line that merely mentions a phrase is not counted as a repeat.
    Text that never occurs in the source (polished dialogue) cannot be judged
    and is skipped.
    """
    source_counts = source_unit_counts(source_text)
    counts = {}
    first = {}
    for i, scene in enumerate(plan.get("scenes") or [], 1):
        sid = scene.get("id") or f"sc{i:02d}"
        for j, seg in enumerate(scene.get("segments") or [], 1):
            # Audited dialogue edits consume the same source occurrence as verbatim speech.
            unit = norm_text(seg.get("particle", {}).get("original", seg.get("text", "")))
            if unit:
                counts[unit] = counts.get(unit, 0) + 1
                first.setdefault(unit, []).append(f"{sid}#{j}")

    reported = []
    for unit, seen in counts.items():
        if len(unit) < 3 or seen < 2:
            continue
        # Match complete source units only.  Counting substrings in the
        # punctuation-free chapter text can mistake a phrase mentioned inside
        # a longer narration line for a repeated source line or quoted span.
        limit = source_counts.get(unit, 0)
        if limit and seen > limit:
            reported.append(f"重复超出原文次数（原文 {limit} 次，plan {seen} 次）: "
                            f"{', '.join(first[unit][:3])} {unit[:30]}")
    return reported


def check_plan(plan, source_text=None):
    """Collect schema and attribution problems from a raw, unsanitized plan.

    source_text enables the repeat rule (A): the plan may not carry a source
    unit more often than the author did.  Without it, repeats are unchecked
    (the renderer has no access to the novel).
    """
    errors, warnings = [], []

    for key in ("title", "summary", "language", "voices", "scenes"):
        if key not in plan:
            errors.append(f"missing field: {key}")

    scenes = plan.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        errors.append("scenes must be a non-empty array")
        return errors, warnings

    voices = plan.get("voices")
    if voices is not None and not isinstance(voices, dict):
        errors.append("voices must be an object keyed by speaker")
        voices = None
    voice_keys = set(voices or {})

    # Repeats are not errors by themselves: the book repeats lines on purpose
    # (笔谈旁白、两声「宝无全！」).  repeated_beyond_source() compares
    # against the source chapter; see A.
    used = set()
    for i, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            errors.append(f"scene {i}: not an object")
            continue
        sid = scene.get("id") or f"sc{i:02d}"
        segments = scene.get("segments")
        if not isinstance(segments, list) or not segments:
            errors.append(f"{sid}: no segments")
            continue

        scene_chars = 0
        for j, seg in enumerate(segments, 1):
            where = f"{sid}#{j}"
            if not isinstance(seg, dict):
                errors.append(f"{where}: segment is not an object")
                continue
            speaker, text = seg.get("speaker"), seg.get("text")
            if not isinstance(speaker, str) or not speaker:
                errors.append(f"{where}: missing speaker")
            else:
                used.add(speaker)
            if not isinstance(text, str) or not text.strip():
                errors.append(f"{where}: empty text")
                continue

            scene_chars += len(text)
            if speaker == "narrator" and NARRATOR_DIALOGUE.search(text):
                errors.append(f"{where}: narrator may contain dialogue: {text[:60]}")
            if "[" in text or "]" in text:
                errors.append(f"{where}: bracket in text: {text[:60]}")
            if len(text) > 1000:
                warnings.append(f"{where}: {len(text)} chars in one segment (over 1000)")

        if scene_chars > 3000:
            warnings.append(f"{sid}: {scene_chars} chars in one scene (over 3000)")

    for speaker in sorted(used - voice_keys):
        errors.append(f"speaker not in voices: {speaker}")
    for speaker in sorted(voice_keys - used):
        errors.append(f"voice declared but unused: {speaker}")
    if source_text is not None:
        errors.extend(repeated_beyond_source(plan, source_text))
    return errors, warnings


def cmd_voices(args):
    lang = base_language(args.language)
    voices = fetch_voices(lang, args.count)
    if not voices:
        log(f"No public voices found for {lang!r}")
        return 1
    print(f"{'_id':34} {'title':28} {'task_count':>10} {'language':18} state")
    for v in voices:
        langs = ",".join(v.get("languages") or [])
        print(f"{v['_id']:34} {v.get('title', ''):28} "
              f"{v.get('task_count', 0):>10} {langs:18} {v.get('state', '')}")
    return 0


def _source_beside_plan(plan_path):
    """The chapter .txt next to the plan directory (<vol>/chaps/<stem>.txt).

    The renderer does not need it; the repeat rule does.  Missing file just
    turns that one check off."""
    for parent in plan_path.parents:
        candidate = parent / "chaps" / (plan_path.stem + ".txt")
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    return None


def cmd_validate(args):
    path = Path(args.plan).resolve()
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Fatal(f"cannot read plan: {exc}") from exc
    if not isinstance(plan, dict):
        raise Fatal("plan must be a JSON object")

    errors, warnings = check_plan(plan, _source_beside_plan(path))
    if not errors and any("review_span" in (scene.get("performance") or {})
                          or "delivery_exception" in (scene.get("performance") or {})
                          for scene in plan["scenes"]):
        try:
            compile_options = load_config(getattr(args, "config", None))[0]["compile"]
            plan_runs(plan, compile_options)
        except ValueError as exc:
            errors.append(str(exc))
    for w in warnings:
        log(f"WARN {w}")
    for e in errors:
        log(f"ERROR {e}")
    if errors:
        log(f"FAILED: {len(errors)} error(s), {len(warnings)} warning(s)")
        return 1
    log(f"PLAN OK ({len(warnings)} warning(s))")
    return 0


# ---------------------------------------------------------------------------
# Render config, run-level cache and takes
# ---------------------------------------------------------------------------

# Every value here is sent to Fish (request) or shapes assembly (assembly).
# All of it is recorded in the manifest; request values are part of each
# run's cache key, so changing them never silently reuses old audio.
DEFAULT_CONFIG = {
    "request": {
        "format": "wav",
        "sample_rate": 44100,
        "latency": "normal",
        "temperature": 0.7,
        "top_p": 0.7,
        "chunk_length": 300,
        "normalize": True,
        "condition_on_previous_chunks": True,
    },
    "compile": {
        # Prefix each segment with <|speaker:0|>.  Fish documents the tag for
        # multi-speaker requests; runs here are single-speaker.  Kept on by
        # default to match earlier renders; A/B before turning it off.
        "speaker_tag": True,
    },
    "assembly": {
        "target_lufs": -16.0,
        "true_peak": -1.0,
        "per_speaker_gain": True,
        "trim_silence_db": -50,
        "gap_ms": {"same_speaker_type": 250, "narration_dialogue": 350, "scene": 1200},
        "mp3_bitrate": "192k",
    },
}


def deep_merge(base, extra):
    out = dict(base)
    for k, v in (extra or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


def load_config(path):
    if not path:
        return DEFAULT_CONFIG, None
    p = Path(path).resolve()
    try:
        user = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Fatal(f"cannot read config {p}: {exc}") from exc
    unknown = set(user) - set(DEFAULT_CONFIG) - {"_comment"}
    if unknown:
        raise Fatal(f"unknown config sections: {sorted(unknown)}")
    cfg = deep_merge(DEFAULT_CONFIG, {k: v for k, v in user.items() if k != "_comment"})
    fmt = cfg["request"].get("format")
    if fmt not in ("wav", "mp3"):
        raise Fatal("request.format must be wav or mp3")
    profile = cfg["compile"].get("profile", "legacy")
    if profile not in ("legacy", "s3-pro-free"):
        raise Fatal("compile.profile must be legacy or s3-pro-free")
    if profile == "s3-pro-free":
        import s3_free
        cfg["request"], cfg["compile"] = s3_free.settings(user)
    return cfg, p


def synthesize(text, ref_ids, language, model, request_cfg, *, max_attempts=6):
    if model != DEFAULT_MODEL:
        raise Fatal("only s3-pro-free is permitted")
    payload = dict(request_cfg)
    payload.update({"text": text, "reference_id": ref_ids, "language": language})
    key = api_key()
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "model": model,
    }
    attempts = []
    for attempt in range(1, max_attempts + 1):
        attempts.append(attempt)
        req = urllib.request.Request(
            API_TTS, data=json.dumps(payload).encode("utf-8"),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                body = resp.read()
            if body:
                return body, attempts
            raise SceneError("HTTP 200 with empty body")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            if exc.code in (401, 402, 403):
                raise Fatal(f"HTTP {exc.code}: {detail[:300]}") from exc
            if exc.code == 400:
                raise SceneError(f"HTTP 400: {detail[:500]}") from exc
            if (exc.code == 429 or exc.code >= 500) and attempt < max_attempts:
                time.sleep(2 ** (attempt - 1))
                continue
            raise SceneError(f"HTTP {exc.code}: {detail[:300]}") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise UnknownOutcome(f"unknown transport outcome: {transport_reason(exc, key)}") from exc
    raise SceneError("retries exhausted")


def plan_runs(plan, speaker_tag):
    """Split every scene into speaker runs with stable, human-readable ids.

    A run id is <scene>#<first segment>-<last segment> (1-based plan segment
    numbers), so review notes and --redo map straight back to the plan.
    """
    from delivery_trace import build
    from scene_direction import boundaries

    original = plan
    joins = {scene["id"]: points for scene in plan["scenes"] if (points := boundaries(scene))}
    staged = any('voice_id' in seg for sc in plan['scenes'] for seg in sc['segments'])
    if joins or staged:
        # The compilers already split on speaker changes. Identify each
        # speaker within its boundary-delimited section during compilation.
        scenes = []
        for scene in plan["scenes"]:
            points = joins.get(scene["id"])
            if points is None and not staged:
                scenes.append(scene)
                continue
            group = 0
            segments = []
            for number, seg in enumerate(scene["segments"], 1):
                group = number if number in (points or {}) else group
                segments.append(dict(seg, speaker=(seg["speaker"], group, seg.get('voice_id'))))
            scenes.append(dict(scene, segments=segments))
        plan = dict(plan, scenes=scenes)
    runs, profile = _compile_plan_runs(plan, speaker_tag)
    for run in runs:
        if staged or joins.get(run['scene']):
            if run['speaker'][2] is not None:
                run['voice_id']=run['speaker'][2]
            run["speaker"] = run["speaker"][0]
        if points := joins.get(run["scene"]):
            if boundary := points.get(run["segments"][0]):
                run["boundary_before"] = boundary
    build(original, runs, profile)
    return runs


def _compile_plan_runs(plan, speaker_tag):
    if isinstance(speaker_tag, dict):
        if speaker_tag.get("profile") == DEFAULT_MODEL:
            import s3_free
            return s3_free.runs(plan, speaker_tag), DEFAULT_MODEL
        speaker_tag = speaker_tag["speaker_tag"]
    if any(seg.get("delivery") for sc in plan["scenes"] for seg in sc["segments"]):
        raise ValueError("delivery requires s3-pro-free profile")
    runs = []
    for scene in plan["scenes"]:
        sid = scene["id"]
        idx = 0
        for run in split_runs(scene["segments"]):
            n = len(run["segments"])
            first, last = idx + 1, idx + n
            idx += n
            rid = f"{sid}#{first}" if n == 1 else f"{sid}#{first}-{last}"
            mapping = [] if "review_span" in (scene.get("performance") or {}) else None
            row = {
                "id": rid, "scene": sid, "speaker": run["speaker"],
                "segments": list(range(first, last + 1)),
                "compiled": compile_run(run, speaker_tag, mapping=mapping, first_segment=first),
                "text": "".join(s["text"] for s in run["segments"]),
            }
            if mapping is not None:
                row["mapping"] = mapping
            runs.append(row)
    return runs, "legacy"


def run_key(model, compiled, voice_id, request_cfg, language="zh", compile_profile="legacy"):
    material = {"model": model, "text": compiled, "voice": voice_id, "request": request_cfg}
    if compile_profile != "legacy":
        material["compile_profile"] = compile_profile
    # Preserve the legacy Chinese cache; other languages must not reuse takes
    # whose text/voice happen to match but whose normalization language differs.
    if language != "zh":
        material["language"] = language
    blob = json.dumps(material, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:20]


class RunCache:
    """Append-only content takes; occurrence choices live in render manifests."""

    def __init__(self, root, ext):
        self.root, self.ext = Path(root), ext

    def takes(self, key):
        d = self.root / key
        return sorted(d.glob(f"take-*.{self.ext}"), key=lambda p: int(p.stem.split("-")[1])) if d.is_dir() else []

    def selected(self, key):
        d = self.root / key
        takes = self.takes(key)
        if not takes:
            return None
        sel = d / "selected"
        if sel.exists():
            name = sel.read_text().strip()
            hit = d / name
            if hit.exists() and not hit.with_suffix(".invalid").exists():
                return hit
        # Fresh candidates never become an implicit confirmed choice. Legacy
        # explicit selections are read only; accepted versions pin occurrences.
        return next((p for p in takes if not p.with_suffix(".invalid").exists()), None)

    def reusable(self, key):
        """Stable content reuse never inherits another occurrence's selection."""
        import fcntl

        from pipeline_contract import file_sha256
        directory = self.root / key
        if not directory.exists():
            return None
        with (directory / ".write.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            for path in self.takes(key):
                if path.with_suffix(".invalid").exists():
                    continue
                metadata = path.with_suffix(".json")
                # Historical takes have no individual metadata. They remain
                # available through explicit --select, never implicit adoption.
                if not metadata.exists():
                    continue
                if file_sha256(path) != json.loads(metadata.read_bytes())["sha256"]:
                    raise Fatal(f"cached take changed: {path.name}")
                return path
        return None

    def add(self, key, audio, meta):
        import fcntl
        d = self.root / key
        d.mkdir(parents=True, exist_ok=True)
        with (d / ".write.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            numbers = [int(m[1]) for p in d.glob("take-*.*") if (m := re.fullmatch(r"take-([0-9]+)\.[^.]+", p.name))]
            n = max(numbers, default=0) + 1
            path = d / f"take-{n}.{self.ext}"
            with path.open("xb") as stream:
                stream.write(audio)
            metadata = {**meta, "take": n, "sha256": hashlib.sha256(audio).hexdigest()}
            with path.with_suffix(".json").open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(metadata, ensure_ascii=False, indent=2))
        return path

    def select(self, key, n):
        path = self.root / key / f"take-{n}.{self.ext}"
        if not path.exists():
            raise Fatal(f"no take {n} for run key {key}")
        (self.root / key / "selected").write_text(path.name)
        return path


def match_runs(runs, specs):
    """Resolve --redo/--select specs (sc02#12, sc02#12-14, sc02) to run ids."""
    out = []
    for spec in specs:
        spec = spec.strip()
        if not spec:
            continue
        if "#" not in spec:
            hits = [r for r in runs if r["scene"] == spec]
        else:
            sid, rng = spec.split("#", 1)
            a, _, b = rng.partition("-")
            lo, hi = int(a), int(b or a)
            hits = [r for r in runs if r["scene"] == sid and r["segments"][0] <= hi and r["segments"][-1] >= lo]
        if not hits:
            raise Fatal(f"no run matches {spec!r}")
        out.extend(r["id"] for r in hits if r["id"] not in out)
    return out


# ---------------------------------------------------------------------------
# Assembly helpers
# ---------------------------------------------------------------------------

def ff(args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-y"] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise Fatal(f"ffmpeg failed: {' '.join(args)[:200]}\n{r.stderr[-800:]}")
    return r


def measure_lufs(path):
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True)
    try:
        j = json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S).group(0))
        return j
    except (AttributeError, ValueError):
        return None


def prepare_clip(src, dst, sample_rate, trim_db, gain_db):
    filters = []
    if trim_db is not None:
        t = f"silenceremove=start_periods=1:start_threshold={trim_db}dB:start_silence=0.05"
        filters += [t, "areverse", t, "areverse"]
    if gain_db:
        filters.append(f"volume={gain_db:.2f}dB")
    args = ["-i", str(src)]
    if filters:
        args += ["-af", ",".join(filters)]
    ff(args + ["-ar", str(sample_rate), "-ac", "1", "-c:a", "pcm_s16le", str(dst)])


def make_silence(dst, ms, sample_rate):
    ff(["-f", "lavfi", "-i", f"anullsrc=r={sample_rate}:cl=mono", "-t", f"{ms / 1000:.3f}",
        "-c:a", "pcm_s16le", str(dst)])


def fmt_ts(sec):
    m, s = divmod(sec, 60)
    return f"{int(m):02d}:{s:05.2f}"


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------

def cmd_render(args):
    # Cache assets and occurrence selections are separate in manifest v3.
    from execution_control import Paused
    from render_revision import render
    try:
        return render(args)
    except (Paused, UnknownOutcome) as exc:
        log(f"PAUSED={exc}")
        return RENDER_PAUSED
    except (ValueError, OSError) as exc:
        raise Fatal(str(exc)) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_voices = sub.add_parser("voices", help="list public voices for a language")
    p_voices.add_argument("--language", default="en")
    p_voices.add_argument("--count", type=int, default=30)
    p_voices.set_defaults(func=cmd_voices)

    p_validate = sub.add_parser("validate", help="check a plan before rendering")
    p_validate.add_argument("--plan", required=True)
    p_validate.add_argument("--config", help="render config JSON for explicit delivery review")
    p_validate.set_defaults(func=cmd_validate)

    p_render = sub.add_parser("render", help="synthesize a plan (cached per run)")
    p_render.add_argument("--plan", required=True)
    p_render.add_argument("--input", help="source .txt (recorded in manifest)")
    p_render.add_argument("--out-root", help="parent folder for the output folder")
    p_render.add_argument("--model", default=DEFAULT_MODEL)
    p_render.add_argument("--config", help="render config JSON (request/compile/assembly)")
    p_render.add_argument("--cache-dir", help="run cache (default <out-root>/.run-cache)")
    p_render.add_argument("--redo", help="force a new take for these runs: sc02#12,sc04#3-5,sc03")
    p_render.add_argument("--select", help="use an earlier take: sc02#12=1,sc04#3=2")
    p_render.add_argument("--baseline-manifest", help="immutable baseline manifest; selections are inherited per occurrence")
    p_render.add_argument("--legacy-manifest", help="initial adoption of complete manifest v2 choices; requires --global-remix")
    p_render.add_argument("--scope", help="allowed changed scene/run IDs; required for baseline changes")
    p_render.add_argument("--global-remix", action="store_true", help="explicitly expand mixing and review to the whole chapter")
    p_render.add_argument("--verbose", action="store_true",
                          help="print every run (default: compact summary; failures always shown)")
    p_render.add_argument("--dry-run", action="store_true",
                          help="list which runs would be synthesized; no API calls, no output")
    p_render.add_argument("--strict-voices", action="store_true",
                          help="use only declared voices; disable automatic casting and env overrides")
    p_render.add_argument("--project", help="project configuration for approved audiobook plans")
    p_render.add_argument("--director-sha256", help="director approval digest from the project preflight")
    p_render.add_argument("--expected-requests")
    p_render.add_argument("--expected-plan-sha256", help="refuse a plan different from the approved SHA-256")
    p_render.add_argument("--render-reservation", type=int, help=argparse.SUPPRESS)
    p_render.set_defaults(func=cmd_render)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Fatal as exc:
        log(f"FATAL: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
