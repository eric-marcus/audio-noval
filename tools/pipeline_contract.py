"""Versioned contracts and file operations shared by the generic CLI."""
import hashlib
import json
import re
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate_schema(value, name):
    validator = Draft202012Validator(read_json(SCHEMAS / f"{name}.schema.json"))
    errors = sorted(validator.iter_errors(value), key=lambda e: str(e.json_path))
    if errors:
        raise ValueError("; ".join(f"{e.json_path}: {e.message}" for e in errors[:10]))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
        temp.replace(path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def write_json(path, value):
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def local_path(root, value):
    """All project file paths are relative to the config's directory.

    The root is resolved exactly once so macOS symlinked locations (for
    example /var vs /private/var) compare consistently.
    """
    if Path(value).is_absolute():
        raise ValueError(f"path must be relative to project: {value}")
    root = Path(root).resolve()
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"path escapes project: {value}")
    return path


class Project:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.root = self.path.parent
        self.data = read_json(self.path)
        validate_schema(self.data, "project")
        if self.data.get("dialogue_particles") and self.data["language"].split("-")[0] != "zh":
            raise ValueError("dialogue_particles requires Chinese (zh)")
        self.id = self.data["id"]
        self.output = local_path(self.root, self.data["output_dir"])
        if self.output == self.root:
            raise ValueError("output_dir must be a dedicated subdirectory")
        ids = [c["id"] for c in self.data["chapters"]]
        if len(set(ids)) != len(ids):
            raise ValueError("chapter IDs must be unique")
        ranges = self.data.get("preproduction", {}).get("ranges", [])
        if len({r["id"] for r in ranges}) != len(ranges):
            raise ValueError("analysis range IDs must be unique")
        for item in ranges:
            if item["from_chapter"] not in ids or item["to_chapter"] not in ids or ids.index(item["from_chapter"]) > ids.index(item["to_chapter"]):
                raise ValueError("analysis range must follow the catalog order")
        inputs = [self.path]
        for chapter in self.data["chapters"]:
            for key in ("source", "legacy_plan"):
                if key in chapter:
                    inputs.append(local_path(self.root, chapter[key]))
        config = self.data.get("render", {}).get("config")
        if config:
            inputs.append(local_path(self.root, config))
        if any(p.is_relative_to(self.output) for p in inputs):
            raise ValueError("output_dir must not contain project inputs")
        if "voice_catalog" in self.data:
            from voice_catalog import VoiceCatalog
            self.voices = VoiceCatalog(self, self.data["voice_catalog"])
            self.aliases = self.voices.aliases
        else:
            self.voices = self.data["voices"]
            self.aliases = self.data.get("aliases", {})
        for alias, speaker in self.aliases.items():
            if speaker not in self.voices or (alias in self.voices and alias != speaker):
                raise ValueError(f"alias {alias!r} points to unknown speaker {speaker!r}")
        preparation = self.data.get("preproduction", {})
        if preparation.get("bible"):
            bible = local_path(self.root, preparation["bible"])
            if not bible.is_relative_to(self.output):
                raise ValueError("derived bible must be stored inside output_dir")

    def chapter(self, chapter_id):
        for chapter in self.data["chapters"]:
            if chapter["id"] == chapter_id:
                return chapter
        raise ValueError(f"unknown chapter: {chapter_id}")

    def source(self, chapter):
        path = local_path(self.root, chapter["source"])
        if not path.is_file():
            raise ValueError(f"missing source file for chapter {chapter['id']!r}: {chapter['source']}")
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
        if not text.strip():
            raise ValueError(f"empty source: {chapter['source']}")
        return raw, text

    def plan_path(self, chapter):
        return local_path(self.root, f"{self.data['output_dir']}/{chapter['id']}/plan.json")

    def validate_plan(self, plan, chapter, *, checkpoint_window=None):
        validate_schema(plan, "plan")
        from artistic_brief import current
        current(self)
        if self.data.get("artistic_brief") or "artistic_brief" in plan:
            if plan.get("artistic_brief") != self.data.get("artistic_brief"):
                raise ValueError("plan artistic brief differs from current scoped guidance")
        from source_ingest import guard, test_mode
        guard(self, chapter)
        if test_mode(self):
            if plan.get("workflow") != self.data["workflow"]:
                raise ValueError("plan does not match the current test workflow/scope/casting")
        elif "workflow" in plan:
            raise ValueError("test plan requires production analysis and a new plan; it cannot be promoted as approved")
        from preproduction import approved_bible
        _bible, bible_sha = approved_bible(self)
        if bible_sha is not None and plan.get("bible_sha256") != bible_sha:
            raise ValueError("plan is not based on the currently approved Final Bible")
        joint = "joint_writer" in plan
        from macro_bible import enabled, local_ref
        if not joint and enabled(self) and plan.get("local_analysis") != local_ref(self, chapter):
            raise ValueError("plan local analysis changed or missing")
        raw, source = self.source(chapter)
        expected = {"project_id": self.id, "chapter_id": chapter["id"], "language": self.data["language"],
                    "source": {"path": chapter["source"], "sha256": sha256(raw)}}
        for key, value in expected.items():
            if plan[key] != value:
                raise ValueError(f"plan {key} does not match project/current source")
        from source_ingest import author_notices
        notices = author_notices(source)
        if not joint and plan.get("nonspoken_source", []) != notices:
            raise ValueError("plan nonspoken source coverage differs from exact author notices")
        title_line = chapter.get("source_title_line")
        if plan.get("source_title_line") != title_line:
            raise ValueError("plan heading policy differs from chapter")
        scene_ids = [s["id"] for s in plan["scenes"]]
        if len(scene_ids) != len(set(scene_ids)):
            raise ValueError("scene IDs must be unique")
        from scene_direction import validate_scene
        used = set()
        for scene in plan["scenes"]:
            validate_scene(scene)
            span = scene.get("source_range")
            if span and not 1 <= span["start_line"] <= span["end_line"] <= len(raw.decode("utf-8").splitlines()):
                raise ValueError("scene source range is invalid")
            for segment in scene["segments"]:
                used.add(segment["speaker"])
                if not segment["text"].strip():
                    raise ValueError("segment text must not be blank")
                # Renderers own provider tags, not the spoken text contract.
                if re.search(r"<\|.*?\|>|[\[\]]", segment["text"]):
                    raise ValueError("spoken text must not contain provider control tags or brackets")
                if segment.get("direction") and re.search(r"[\[\]<>]", segment["direction"]):
                    raise ValueError("direction must be plain text")
        if used != set(plan["voices"]):
            raise ValueError("plan voices must exactly cover used speakers")
        from preproduction import analysis_path, load_chapter
        from director_semantic_review import required, validate_voices
        doc = None
        if joint:
            if checkpoint_window is not None:raise ValueError("joint plan requires its full reviewed source scope")
            from local_writer import validate_native
            validate_native(self,chapter,plan)
        if not joint and (required(self, chapter) or analysis_path(self, "chapter", chapter["id"]).exists()):
            # approved_bible already verified the exact input bytes, including the prefix.
            doc, _ = load_chapter(self, chapter, check_memory=bible_sha is None or self.data.get("preproduction", {}).get("basis") == "macro")
        if doc is not None:
            from source_ingest import validate_notice_scope
            validate_notice_scope(doc, notices)
        if not joint and (doc is not None or title_line is not None or notices):
            from anonymous_voice import project_document,validate_scope
            if doc is not None:doc=project_document(self,chapter,doc)
            validate_scope(self,chapter,plan,checkpoint_window)
            validate_voices(doc if doc is not None else {"beats": []}, source, plan, self.aliases,
                            source_title_line=title_line, checkpoint_window=checkpoint_window)
        from source_ingest import spoken_source
        if joint:
            from local_writer import spoken_source as joint_source
            source=joint_source(self,chapter,plan)
        else:source = spoken_source(source, title_line)
        from dialogue_particles import validate_dialogue
        validate_dialogue(plan, source, self.data.get("dialogue_particles", False))
        for speaker, voice in plan["voices"].items():
            locked = self.voices.get(speaker)
            if not locked or not locked["id"]:
                raise ValueError(f"missing approved voice ID for {speaker}")
            if voice["id"] != locked["id"]:
                raise ValueError(f"voice differs from project: {speaker}")
        from voice_stages import bind
        if not joint:bind(self,chapter,plan,window=checkpoint_window,validate=True,doc=doc)

    def envelope(self, body, chapter):
        raw, source = self.source(chapter)
        result = {**body, "schema_version": "1.0", "project_id": self.id, "chapter_id": chapter["id"],
                  "source": {"path": chapter["source"], "sha256": sha256(raw)}}
        from preproduction import approved_bible
        _bible, bible_sha = approved_bible(self)
        if "source_title_line" in chapter:
            result["source_title_line"] = chapter["source_title_line"]
        from source_ingest import author_notices
        notices = author_notices(source)
        if notices:
            result["nonspoken_source"] = notices
        if bible_sha:
            result["bible_sha256"] = bible_sha
        from macro_bible import enabled, local_ref
        if enabled(self) and "joint_writer" not in body:
            result["local_analysis"] = local_ref(self, chapter)
        from source_ingest import guard, test_mode
        guard(self, chapter)
        if test_mode(self):
            result["workflow"] = self.data["workflow"]
        from artistic_brief import current
        if current(self) is not None:
            result["artistic_brief"] = self.data["artistic_brief"]
        return result

    def publish(self, plan, chapter, force=False):
        self.validate_plan(plan, chapter)
        path = self.plan_path(chapter)
        if path.exists():
            if not force:
                raise ValueError("plan already exists; use --force to archive and replace it")
            old = path.read_bytes()
            atomic_write(path.parent / "history" / f"{sha256(old)}.json", old)
        lines = [f"# {plan['title']}", "", f"Project: {self.id} | Chapter: {chapter['id']}", ""]
        for scene in plan["scenes"]:
            lines.extend([f"## {scene['id']}", ""])
            if performance := scene.get("performance"):
                lines.append(f"{performance['beat']} · {performance['opening_emotion']} → "
                             f"{performance['closing_emotion']} · "
                             f"{performance['tension_start']} → {performance['tension_end']}/5")
                if intent := performance.get("intent"):
                    lines.extend(["", f"Task · {intent['task']} · {intent['goal']}",
                                  f"Listen for · {intent['audible']}", f"Avoid · {intent['avoid']}"])
                for join in performance.get("boundaries", []):
                    lines.append(f"Before segment {join['before_segment']} · {join['kind']} · {join['gap_ms']} ms")
                if "pivot_segment" in performance:
                    lines.append(f"Pivot segment {performance['pivot_segment']}")
                if span := performance.get("review_span"):
                    lines.append(f"Review span · Setup {span['setup_segment']} · Pivot {span['pivot_segment']} · "
                                 f"Response {span['response_segment']}")
                    if exception := performance.get("delivery_exception"):
                        lines.extend(["", "Editorial delivery exception", "", f"    {exception}"])
                for role in performance.get("roles", []):
                    note = f"- **{role['speaker']}** · {role['subtext']}"
                    if "continuity" in role:
                        note += f" · {role['continuity']}"
                    lines.append(note)
                lines.append("")
            for number, seg in enumerate(scene["segments"], 1):
                cue = seg.get("direction") or ""
                if seg.get("delivery"):
                    cue = json.dumps(seg["delivery"], ensure_ascii=False, separators=(",", ":"))
                lines.append(f"{number}. **{seg['speaker']}** ({cue}): {seg['text']}")
                if edit := seg.get("particle"):
                    lines.append(f"   - 语气词复核 {scene['id']}#{number} · L{edit['line']} "
                                 f"原句「{edit['original']}」 → 实读「{seg['text']}」 · {edit['reason']}")
        atomic_write(path.with_name("review.md"), ("\n".join(lines) + "\n").encode())
        write_json(path, plan)
        return path
