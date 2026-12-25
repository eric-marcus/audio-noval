"""Lossless, book-independent chapter splitting and explicit workflow selection."""
import copy
import re
from collections import Counter
from itertools import pairwise

from pipeline_contract import (
    atomic_write,
    local_path,
    read_json,
    sha256,
    validate_schema,
    write_json,
)
from preproduction import directory, file_ref, relative

CHAPTER = r"^[ \t\u3000]*第(?P<number>[0-9０-９零〇一二三四五六七八九十百千万兩两]+)[章回][ \t\u3000]*(?P<title>[^\r\n]{0,100})[ \t\u3000]*$"


def chapter_range(project, first, last):
    ids = [chapter["id"] for chapter in project.data["chapters"]]
    if first not in ids or last not in ids or ids.index(first) > ids.index(last):
        raise ValueError("chapter range must follow the catalog order")
    return project.data["chapters"][ids.index(first):ids.index(last) + 1]


def test_mode(project):
    return project.data.get("workflow", {}).get("mode") == "test"


def guard(project, chapter=None, command=None):
    if not test_mode(project):
        return
    workflow = project.data["workflow"]
    ids = [c["id"] for c in project.data["chapters"]]
    if any(identity not in ids for identity in workflow["chapter_ids"]):
        raise ValueError("test scope contains unknown chapters")
    if workflow.get("casting"):
        path = local_path(project.root, workflow["casting"]["path"])
        if file_ref(project, path) != workflow["casting"]:
            raise ValueError("test casting provenance changed; run set-workflow again")
        casting = read_json(path)
        if casting["voices"] != project.data.get("voices") or casting["aliases"] != project.data.get("aliases", {}):
            raise ValueError("test casting differs from project; run set-workflow again")
    if chapter and chapter["id"] not in workflow["chapter_ids"]:
        raise ValueError("chapter is outside the configured test scope")
    if command in {"build-bible", "approve-bible", "pilot-select", "pilot-build", "pilot-approve", "batch-create", "batch-run", "batch-review",
                   "quality-template", "listen-review", "quality", "deliver", "revision-accept", "revision-template", "revision-rollback"}:
        raise ValueError("test workflow produces technical samples, not production approvals or deliveries")
    if project.data.get("render", {}).get("model", "s3-pro-free") != "s3-pro-free":
        raise ValueError("test workflow only permits s3-pro-free; no paid model fallback")
    if command in {"summarize-range", "summarize-volume", "index-sources"}:
        raise ValueError("test workflow is chapter-scoped; index sources before selecting test mode")


def split(project, args, result):
    path = local_path(project.root, args.input)
    destination = local_path(project.root, args.destination)
    if path.is_relative_to(project.output) or destination.is_relative_to(project.output):
        raise ValueError("source input/destination must be outside output_dir")
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    if not text.strip():
        raise ValueError("empty full-text input")
    pattern = re.compile(args.chapter_pattern or CHAPTER)
    lines = text.splitlines(keepends=True)
    chunks, headings = [], []
    offset = 3 if raw.startswith(b"\xef\xbb\xbf") else 0
    for number, line in enumerate(lines, 1):
        match = pattern.fullmatch(line.rstrip("\r\n"))
        if match:
            headings.append({"line": number, "offset": offset, "title": line.strip(),
                             "number": match.groupdict().get("number")})
        offset += len(line.encode("utf-8"))
    if not headings:
        raise ValueError("no chapter headings found; use an explicit anchored --chapter-pattern")
    numbers = [h["number"] for h in headings if h["number"] is not None]
    duplicates = sorted(n for n, count in Counter(numbers).items() if count > 1)
    if duplicates:
        raise ValueError("duplicate chapter numbers (possible contents list or volume resets); supply a pattern that identifies unique headings")
    gaps = []
    if numbers and all(n.isdecimal() for n in numbers):
        numeric = list(map(int, numbers))
        if any(b <= a for a, b in pairwise(numeric)):
            raise ValueError("chapter numbers are not in increasing order")
        gaps = [{"after": a, "before": b} for a, b in pairwise(numeric) if b != a + 1]
    if headings[0]["line"] == 1:
        headings[0]["offset"] = 0  # Keep a leading BOM with the first chapter.
    if headings[0]["offset"]:
        chunks.append({"kind": "front_matter", "start_byte": 0, "end_byte": headings[0]["offset"],
                       "start_line": 1, "end_line": headings[0]["line"] - 1, "path": "front-matter.txt"})
    chapters = []
    for i, heading in enumerate(headings):
        identity = f"chapter-{i + 1:04d}"
        end_byte = headings[i + 1]["offset"] if i + 1 < len(headings) else len(raw)
        end_line = headings[i + 1]["line"] - 1 if i + 1 < len(headings) else len(lines)
        chunk = {"kind": "chapter", "chapter_id": identity, "path": identity + ".txt",
                 "start_byte": heading["offset"], "end_byte": end_byte,
                 "start_line": heading["line"], "end_line": end_line, "heading": heading["title"]}
        chunks.append(chunk)
        chapters.append({"id": identity, "title": heading["title"], "source": relative(project, destination / chunk["path"])})
    for chunk in chunks:
        chunk["sha256"] = sha256(raw[chunk["start_byte"]:chunk["end_byte"]])
    assert b"".join(raw[c["start_byte"]:c["end_byte"]] for c in chunks) == raw
    manifest = {"schema_version": "1.0", "input": {"path": relative(project, path), "sha256": sha256(raw)},
                "chapter_pattern": pattern.pattern, "volumes_inferred": False, "segments": chunks,
                "warnings": {"number_gaps": gaps, "editorial_material": "Front matter is separate; notes and extras inside chapter spans remain verbatim. Review boundaries before scripting."}}
    result["metrics"].update(chapters=len(chapters), volumes=0, lossless=True, number_gaps=gaps,
                              source_sha256=sha256(raw), first_chapter=chapters[0], last_chapter=chapters[-1])
    if not args.apply:
        result["status"] = "dry_run"
        return
    if gaps and not args.allow_number_gaps:
        raise ValueError("chapter number gaps require inspection and --allow-number-gaps")
    if destination.exists():
        raise ValueError("destination already exists; preserve it and choose a fresh source destination")
    previous = project.path.read_bytes()
    updated = copy.deepcopy(project.data)
    updated["chapters"] = chapters
    updated["preproduction"] = {"required": True, "bible": relative(project, directory(project) / "final_bible.json")}
    updated.pop("workflow", None)
    validate_schema(updated, "project")
    if path.read_bytes() != raw:
        raise ValueError("source changed during split")
    for chunk in chunks:
        atomic_write(destination / chunk["path"], raw[chunk["start_byte"]:chunk["end_byte"]])
    # Verify bytes from the actual files, not just the planned slices.
    if b"".join((destination / c["path"]).read_bytes() for c in chunks) != raw:
        raise ValueError("split file reconstruction differs from original")
    if path.read_bytes() != raw:
        raise ValueError("source changed while writing chapters; project catalog was not replaced")
    write_json(destination / "source-map.json", manifest)
    atomic_write(directory(project) / "project-history" / f"{sha256(previous)}.json", previous)
    write_json(project.path, updated)
    result["artifacts"].update(project=relative(project, project.path), source_map=relative(project, destination / "source-map.json"))


def set_workflow(project, args, result):
    previous = project.path.read_bytes()
    updated = copy.deepcopy(project.data)
    if args.mode == "production":
        if args.input or args.from_chapter or args.to_chapter:
            raise ValueError("production mode does not accept test casting/range arguments")
        updated.pop("workflow", None)
        updated.setdefault("preproduction", {})["required"] = True
    else:
        if not args.from_chapter or not args.to_chapter:
            raise ValueError("test mode requires explicit --from-chapter and --to-chapter")
        members = chapter_range(project, args.from_chapter, args.to_chapter)
        if len(members) > 2:
            raise ValueError("technical tests allow at most two chapters; use production batches for broader work")
        workflow = {"mode": "test", "chapter_ids": [c["id"] for c in members]}
        if args.input:
            path = local_path(project.root, args.input)
            casting = read_json(path)
            validate_schema(casting, "test-casting")
            updated.pop("voice_catalog", None)
            updated.update(voices=casting["voices"], aliases=casting["aliases"])
            workflow["casting"] = file_ref(project, path)
        elif test_mode(project) and project.data["workflow"].get("casting"):
            workflow["casting"] = project.data["workflow"]["casting"]
            guard(project)
        updated["workflow"] = workflow
        updated.setdefault("render", {})["model"] = "s3-pro-free"
    validate_schema(updated, "project")
    # Validate semantic references without publishing a half-valid config.
    voices = updated.get("voices", project.voices)
    for alias, speaker in updated.get("aliases", {}).items():
        if speaker not in voices or (alias in voices and alias != speaker):
            raise ValueError("test casting has an unknown/ambiguous alias")
    atomic_write(directory(project) / "project-history" / f"{sha256(previous)}.json", previous)
    write_json(project.path, updated)
    result["artifacts"]["project"] = relative(project, project.path)
    result["metrics"].update(mode=args.mode, chapter_ids=updated.get("workflow", {}).get("chapter_ids", []),
                              production_approval=False)
