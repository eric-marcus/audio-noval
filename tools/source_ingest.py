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


VOLUME = (r"^[ \t\u3000]*第(?P<number>[0-9０-９零〇一二三四五六七八九十百千万兩两]+)卷"
          r"(?:[ \t\u3000：:]+(?!(?:[（(]?完[）)]?|结束|結束)\s*$)[^\r\n]{1,80})?[ \t\u3000]*$")


def narration_start(lines, source_title_line):
    """Only an explicitly designated, recognized first heading may be silent."""
    if source_title_line is None:
        return 1
    if (type(source_title_line) is not int or source_title_line != 1 or not lines
            or not re.fullmatch(CHAPTER, lines[0].strip())):
        raise ValueError("source_title_line requires a numbered chapter heading at L1")
    for n, line in enumerate(lines[1:], 2):
        if line.strip():
            return n
    raise ValueError("chapter heading without narrative text")


def author_notices(source):
    """Narrow standalone editorial form; never classify quotations or story prose."""
    records = []
    offset = 0
    quote_stack=[];ascii_quote=False
    raw_lines=source.splitlines(keepends=True)
    terminal=next((n for n in range(len(raw_lines),0,-1) if raw_lines[n-1].strip()),0)
    for n, raw in enumerate(raw_lines, 1):
        text = raw.rstrip("\r\n")
        # Whole-line editorial language only: no keyword-wide story filtering.
        count = r"[0-9０-９一二三四五六七八九十两兩]+章"
        schedule = (
            r"(?:稍晚|晚些|今晚|今天|明天|今日|明日)(?:稍晚|晚些)?"
            r"(?:还会有|還會有|还有|還有|还会|還會|会有|會有|会|會)?"
            r"(?:加更"+count+"|"+count+r"加更)[，,]"
            r"(?:大家|请大家|請大家|请|請)稍等[。.!！]?"
        )
        # Unprefixed handles are bounded ASCII account names, not arbitrary prose.
        reader = r'(?:读者[^，,。.!！：:；;“”「」『』\\"\r\n]{1,32}|[A-Za-z][A-Za-z0-9_.-]{0,31})'
        gratitude = (
            r"(?:谢谢|謝謝|感谢|感謝)"+reader+r"的"
            r"[0-9０-９零〇一二三四五六七八九十百千万亿兩两]+个?(?:平台币|起点币)打赏[。.!！]?"
        )
        # Compose only conventional courtesy atoms, never an arbitrary trailing clause.
        courtesy = (r"(?:承蒙(?:关照|關照)|(?:非常|十分|万分|萬分)?"
                    r"(?:谢谢|謝謝|感谢|感謝|多谢|多謝)(?:支持|厚爱|厚愛|关照|關照)?)")
        courtesy_sequence = courtesy+r"(?:[，,]"+courtesy+r"){0,3}[。.!！]{0,8}"
        # Explicit platform currency + reward remains mandatory for this form.
        rank_reward = (
            r"(?:谢谢|謝謝|感谢|感謝)(?:白银|黄金|白銀|黃金)?盟主的"
            r"[0-9０-９零〇一二三四五六七八九十百千万亿兩两]{1,24}(?:个|個)?"
            r"(?:起点币|起點幣)(?:打赏|打賞)[，,]"+courtesy_sequence
        )
        ranked = (not quote_stack and not ascii_quote and re.fullmatch(
            r"[ \t\u3000]*"+rank_reward+r"[ \t\u3000]*",text))
        informal = re.fullmatch(r"[ \t\u3000]*(?:"+schedule+"|"+gratitude+r")[ \t\u3000]*", text)
        closure=(n==terminal and not quote_stack and not ascii_quote and re.fullmatch(
            r"[ \t\u3000]*(?:本章完|章完|\((?:本章完|章完)\)|（(?:本章完|章完)）)[ \t\u3000]*",text))
        if closure or informal or ranked or re.fullmatch(
                r"[ \t\u3000]*作者公告[：:](?:今晚|今天|明天|本章|今日|明日)的?更新"
                r"(?:推迟|推遲|延迟|延遲|暂停|暫停|取消)[，,](?:感谢支持|感謝支持|敬请谅解|敬請諒解)[。.!！]?[ \t\u3000]*", text):
            records.append(dict(line=n, quote=text, char_start=offset, char_end=offset+len(text),
                                kind="chapter_closure" if closure else "author_announcement"))
        # New rank forms inside an open multi-line quotation remain spoken/held.
        for char in text:
            if char=='"':ascii_quote=not ascii_quote
            elif char in '“「『':quote_stack.append({'“':'”','「':'」','『':'』'}[char])
            elif quote_stack and char==quote_stack[-1]:quote_stack.pop()
        offset += len(raw)
    return records


def validate_notice_scope(doc, notices):
    """Never override an accepted local attribution with an editorial heuristic."""
    notice_lines = {r["line"] for r in notices}
    for beat in doc.get("beats", []):
        for row in [*beat.get("spans", []), *beat.get("scene", {}).get("roles", [])]:
            if row["line"] in notice_lines and (row.get("speaker"), row.get("mode")) != ("narrator", "narration"):
                raise ValueError("author announcement conflicts with native attribution; independent scope review required")


def spoken_source(source, source_title_line):
    """Mask metadata only in the validation view, retaining all character offsets."""
    notices = author_notices(source)
    lines = source.splitlines()
    narration_start(lines, source_title_line)
    masked = list(source)
    ranges = [(r["char_start"], r["char_end"]) for r in notices]
    if source_title_line is not None:
        ranges.append((0, len(lines[0])))
    for lo, hi in ranges:
        masked[lo:hi] = " " * (hi-lo)
    return "".join(masked)


def numeric(value):
    if value.isdecimal():
        return int(value)
    digits = dict(zip("零〇一二三四五六七八九兩两", "0012345678922"))
    if all(c in digits for c in value):
        return int("".join(digits[c] for c in value))
    units = {"十": 10, "百": 100, "千": 1000, "万": 10000}
    total = group = pending = 0
    for char in value:
        if char in digits or char.isdecimal():
            pending = pending * 10 + int(digits.get(char, char))
        elif char == "万":
            total += (group + pending or 1) * 10000
            group = pending = 0
        elif char in units:
            group += (pending or 1) * units[char]
            pending = 0
        else:
            return value
    return total + group + pending


def sequence(numbers, label, volume=None):
    values = [numeric(n) for n in numbers if n]
    if any(count > 1 for count in Counter(values).values()):
        raise ValueError(f"duplicate {label} numbers in {volume or 'book'}; check contents and heading patterns")
    if not all(isinstance(v, int) for v in values):
        return []
    if any(b <= a for a, b in pairwise(values)):
        raise ValueError(f"{label} numbers are not in increasing order")
    return [dict({"after": a, "before": b}, **({"volume_id": volume} if volume else {}))
            for a, b in pairwise(values) if b != a + 1]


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
    if command in {"build-bible", "outline-review", "approve-bible", "pilot-select", "pilot-build", "pilot-approve", "batch-create", "batch-run", "batch-review",
                   "quality-template", "listen-review", "quality", "deliver", "revision-accept", "revision-template", "revision-rollback"}:
        raise ValueError("test workflow produces technical samples, not production approvals or deliveries")
    if project.data.get("render", {}).get("model", "s3-pro-free") != "s3-pro-free":
        raise ValueError("test workflow only permits s3-pro-free; no paid model fallback")
    if command in {"summarize-range", "summarize-volume", "index-sources"}:
        raise ValueError("test workflow is chapter-scoped; index sources before selecting test mode")


NOTE = re.compile(r"(?:上架|完[结結]|[结結]卷|作者|完本|完卷)感言|作者[說说]明|作者的[說说]明|作者[說说]|作者有[话話][说說]|[单單]章|[请請]假[条條]?")
CLOSURE = re.compile(r"[（(]?第[0-9０-９零〇一二三四五六七八九十百千万兩两]+卷[：:]?[（(]?(?:完|结束|結束)[）)]?")


def source_overrides(project, args, raw, lines):
    if not getattr(args, "source_overrides", None):
        return {}, {}
    data = read_json(local_path(project.root, args.source_overrides))
    rows = data.get("lines")
    if data.get("sha256") != sha256(raw) or not isinstance(rows, dict):
        raise ValueError("source overrides require original sha256 and lines")
    result = {}
    for key, kind in rows.items():
        line = int(key)
        if (str(line) != key or not 1 <= line <= len(lines) or not lines[line-1].strip()
                or kind not in ("chapter", "extra", "author_note", "closure", "body")):
            raise ValueError("invalid source override line or kind")
        result[line] = kind
    expected = data.get("expected_counts", {})
    if not isinstance(expected, dict) or any(
            k not in ("chapter", "extra", "closure", "author_note") or type(v) is not int or v < 0
            for k, v in expected.items()):
        raise ValueError("invalid source expected_counts")
    return result, expected


def classify(title, chapter, volume):
    if CLOSURE.fullmatch(re.sub(r"\s+", "", title)):
        return "closure"
    if volume:
        return "volume"
    label = (chapter.groupdict().get("title", title) if chapter else title) or ""
    label = label.strip().lstrip("：:").strip()
    if NOTE.fullmatch(label):
        return "author_note"
    if chapter:
        return "extra" if "番外" in label else "chapter"
    if re.fullmatch(r"番外(?:[0-9一二三四五六七八九十]+)?(?:[：: ].*)?", label):
        return "extra"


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
    volume_pattern = re.compile(args.volume_pattern or VOLUME)
    lines = text.splitlines(keepends=True)
    overrides, expected = source_overrides(project, args, raw, lines)
    chunks, headings, volumes, chapters = [], [], [], []
    offset = 3 if raw.startswith(b"\xef\xbb\xbf") else 0
    for number, line in enumerate(lines, 1):
        title = line.rstrip("\r\n")
        chapter = pattern.fullmatch(title)
        volume = volume_pattern.fullmatch(title)
        if chapter and volume:
            raise ValueError(f"ambiguous volume and chapter heading at line {number}")
        kind = overrides.get(number, classify(title.strip(), chapter, volume))
        if kind and kind != "body":
            groups = (chapter or volume).groupdict() if chapter or volume else {}
            headings.append({"line": number, "offset": offset if number > 1 else 0, "title": title.strip(),
                             "kind": kind, "number": groups.get("number"),
                             "missing_title": "title" in groups and not (groups["title"] or "").strip()})
        offset += len(line.encode("utf-8"))
    if not any(h["kind"] in ("chapter", "extra") for h in headings):
        raise ValueError("no chapter headings found; use an explicit anchored --chapter-pattern")
    if headings[0]["offset"]:
        chunks.append({"kind": "front_matter", "start_byte": 0, "end_byte": headings[0]["offset"],
                       "start_line": 1, "end_line": headings[0]["line"] - 1, "path": "front-matter.txt"})
    headings.append({"offset": len(raw), "line": len(lines) + 1, "kind": "end"})
    ungrouped = []
    for heading, following in pairwise(headings):
        chunk = {"kind": heading["kind"], "heading": heading["title"], "number": heading["number"],
                 "start_byte": heading["offset"], "end_byte": following["offset"],
                 "start_line": heading["line"], "end_line": following["line"] - 1}
        if heading["kind"] == "volume":
            if following["kind"] in ("volume", "end"):
                raise ValueError("volume has no chapters; check volume headings")
            identity = f"volume-{len(volumes) + 1:04d}"
            volumes.append({"volume_id": identity, "volume_title": heading["title"], "number": heading["number"],
                            "line": heading["line"], "chapter_numbers": []})
            chunk.update(volume_id=identity, path=f"{identity}/heading.txt")
        elif heading["kind"] in ("author_note", "closure"):
            if heading["kind"] == "closure" and any(
                    line.strip() and not re.fullmatch(r"[（(]?(?:本章完|章完)[）)]?", line.strip())
                    for line in lines[heading["line"]:following["line"]-1]):
                raise ValueError(f"unclassified text after closure L{heading['line']}; review --source-overrides")
            chunk.update(path=f"editorial/span-{len(chunks)+1:04d}.txt")
            if heading["number"]:
                (volumes[-1]["chapter_numbers"] if volumes else ungrouped).append(heading["number"])
        else:
            identity = f"chapter-{len(chapters) + 1:04d}"
            meta = {k: volumes[-1][k] for k in ("volume_id", "volume_title")} if volumes else {}
            if heading["number"]:
                (volumes[-1]["chapter_numbers"] if volumes else ungrouped).append(heading["number"])
            chunk.update(production_index=len(chapters)+1, missing_title=heading["missing_title"])
            prefix = meta["volume_id"] + "/" if volumes else ""
            chunk.update(**meta, chapter_id=identity, path=prefix + identity + ".txt")
            chapters.append({"id": identity, "title": heading["title"], **meta,
                             "source": relative(project, destination / chunk["path"])})
        chunks.append(chunk)
    if any(not any(c.get("volume_id") == v["volume_id"] for c in chapters)
           for v in volumes):
        raise ValueError("volume has no production chapters")
    gaps = sequence(ungrouped, "chapter")
    volume_gaps = sequence([v["number"] for v in volumes], "volume")
    for volume in volumes:
        gaps.extend(sequence(volume["chapter_numbers"], "chapter", volume["volume_id"]))
    for i, chunk in enumerate(chunks, 1):
        chunk["span_id"] = f"S{i:04d}"
        chunk["sha256"] = sha256(raw[chunk["start_byte"]:chunk["end_byte"]])
    if b"".join(raw[c["start_byte"]:c["end_byte"]] for c in chunks) != raw:
        raise ValueError("split preview reconstruction differs from original")
    exceptions = [{k: c[k] for k in ("span_id", "kind", "start_line", "number", "chapter_id", "missing_title") if k in c}
                  for c in chunks if c["kind"] in ("extra", "author_note", "closure") or c.get("missing_title")]
    counts = Counter(c["kind"] for c in chunks)
    result["metrics"].update(source_exceptions=exceptions, source_spans=len(chunks), source_counts=dict(counts))
    if any(counts[k] != v for k, v in expected.items()):
        raise ValueError("source classifications differ from reviewed expected_counts")
    manifest = {"schema_version": "1.1", "expected_counts": expected, "input": {"path": relative(project, path), "sha256": sha256(raw)},
                "chapter_pattern": pattern.pattern, "volume_pattern": volume_pattern.pattern, "volumes": volumes,
                "volumes_inferred": False, "segments": chunks, "overrides": {str(k): v for k,v in overrides.items()},
                "warnings": {"number_gaps": gaps, "volume_gaps": volume_gaps, "exceptions": exceptions}}
    result["metrics"].update(chapters=len(chapters), volumes=len(volumes), volume_preview=volumes, volume_gaps=volume_gaps, lossless=True, number_gaps=gaps,
                              source_sha256=sha256(raw), first_chapter=chapters[0], last_chapter=chapters[-1])
    if not args.apply:
        result["status"] = "dry_run"
        return
    if (gaps or volume_gaps) and not args.allow_number_gaps:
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
