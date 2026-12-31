"""Experimental offline PRECAST preparation; never publish a production plan."""
import argparse
import json
import re
import sqlite3

from jsonschema import Draft202012Validator

from context_builder import compact
from director_semantic_review import validate_voices
from execution_control import Ledger, READ_ONLY, digest
from pipeline_contract import Project, SCHEMAS, local_path, read_json, sha256, write_json
from preproduction import load_chapter
from source_ingest import CLOSURE, NOTE, narration_start, author_notices

MODES = {"narration", "dialogue", "inner", "reported"}


def editorial(text):
    text = re.sub(r"\s+", "", text).rstrip("：:。.")
    return bool(CLOSURE.fullmatch(text) or NOTE.fullmatch(text) or re.fullmatch(
        r"[（(]?(?:本章完|章完|本卷完|全文完|全书完|全書完|未完待续|未完待續|Endofchapter|作者的话|作者的話|附记|附記)[）)]?", text, re.I))


def chapter_skeleton(project, chapter, grouping, coverage=(), *, allow_unresolved=False):
    doc, analysis = load_chapter(project, chapter)
    if "semantic_review" not in doc:
        raise ValueError("PRECAST requires independently accepted staged director analysis")
    from anonymous_voice import project_document
    doc=project_document(project,chapter,doc,partial=allow_unresolved)
    raw, source = project.source(chapter)
    lines, raw_lines = source.splitlines(), source.splitlines(keepends=True)
    start = narration_start(lines, chapter.get("source_title_line"))
    byte_offset = 3 if raw.startswith(b"\xef\xbb\xbf") else 0
    char_offset, offsets = 0, []
    for text in raw_lines:
        offsets.append((char_offset, byte_offset))
        char_offset += len(text)
        byte_offset += len(text.encode("utf-8"))
    spans, roles = {}, {}
    for beat in doc["beats"]:
        for row in beat.get("spans", []):
            spans.setdefault(row["line"], []).append(row)
        for row in beat.get("scene", {}).get("roles", []):
            roles.setdefault(row["line"], []).append(row)
    known = {"narrator", *(c["name"] for c in doc["characters"] if c.get("identity_status") != "unknown")}
    known.update(s['speaker'] for b in doc['beats'] for s in b.get('spans',[]) if s.get('anonymous_voice_role')==s['speaker'])
    notices = author_notices(source)
    from source_ingest import validate_notice_scope
    validate_notice_scope(doc, notices)
    notice_lines = {r["line"] for r in notices}
    segments, formatting = [], []
    for n, text in enumerate(lines, 1):
        if n < start or not text.strip() or n in notice_lines:
            continue
        assigned = sorted(spans.get(n, []), key=lambda r: r["start"])
        if not assigned:
            cues = roles.get(n, [])
            choices = {(r["speaker"], r.get("mode")) for r in cues}
            if len(choices) > 1 or len(cues) != len(choices):
                raise ValueError(f"ambiguous or duplicate whole-line attribution L{n}")
            if choices:
                speaker, mode = choices.pop()
            elif any(c in text for c in '“”「」『』"'):
                raise ValueError(f"unassigned quoted line L{n}")
            else:
                speaker, mode = "narrator", "narration"
            assigned = [dict(start=0, end=len(text), speaker=speaker, mode=mode)]
        end = 0
        for row in assigned:
            lo, hi = row["start"], row["end"]
            if lo != end or not 0 <= lo < hi <= len(text):
                raise ValueError(f"gapped, duplicate or overlapping spans L{n}")
            end = hi
            unresolved = row["speaker"] not in known or row.get("mode") not in MODES
            if unresolved and not allow_unresolved:
                raise ValueError(f"unknown speaker or mode L{n}")
            value = text[lo:hi]
            char_base, byte_base = offsets[n-1]
            record = dict(id=f"L{n}:{lo}-{hi}", speaker=row["speaker"], mode=row["mode"], text=value,
                source_span=dict(line=n, start=lo, end=hi, char_start=char_base+lo, char_end=char_base+hi,
                                 byte_start=byte_base+len(text[:lo].encode()), byte_end=byte_base+len(text[:hi].encode())))
            if allow_unresolved:
                record.update(renderable=False, status="unresolved_vocalization" if unresolved else "source_grounded_preparation")
            if not value.strip():
                if (row["speaker"], row["mode"]) != ("narrator", "narration") or not text[:hi].isspace():
                    raise ValueError("nonleading or nonnarration whitespace span requires native review")
                formatting.append(dict(record, kind="leading_indentation"))
            else:
                segments.append(record)
        if end != len(text):
            raise ValueError(f"spans do not cover punctuation and Unicode at L{n}")
    beats = {b["id"]: b for b in doc["beats"]}
    groups = grouping if grouping is not None else [[b["id"]] for b in doc["beats"]]
    if (not isinstance(groups, list) or not groups or any(not isinstance(g, list) or not g for g in groups)
            or [key for group in groups for key in group] != list(beats)):
        raise ValueError("grouping must cover every native beat once in native source order")
    scenes, tasks, last = [], [], start-1
    nonspoken_beats = []
    metadata = next((n for n in range(start, len(lines)+1) if editorial(lines[n-1])), len(lines)+1)
    for number, group in enumerate(groups, 1):
        native = [beats[key] for key in group]
        native_ranges = [(max(start, min(r["start_line"] for r in b["evidence"])),
                          max(r["end_line"] for r in b["evidence"])) for b in native]
        lo = max(start, min(r["start_line"] for b in native for r in b["evidence"]))
        hi = max(r["end_line"] for b in native for r in b["evidence"])
        if lo <= last:
            raise ValueError("scene ranges overlap or are out of source order; explicitly group related beats")
        if len(native) > 1 and any(lo <= s["source_span"]["line"] <= hi and not any(
                a <= s["source_span"]["line"] <= b for a, b in native_ranges) for s in segments):
            raise ValueError("grouping crosses a native semantic gap; keep separate groups and supply exact coverage or hold")
        selected = [s for s in segments if lo <= s["source_span"]["line"] <= hi]
        if not selected:
            if all(not lines[n-1].strip() or n in notice_lines for n in range(lo, hi+1)) and any(n in notice_lines for n in range(lo,hi+1)):
                nonspoken_beats.append(dict(beat_ids=group, source_range=dict(start_line=lo,end_line=hi), kind="editorial_metadata_only"))
                last = hi
                continue
            raise ValueError("native beat group has no narrative segments")
        scene_id = f"sc{number:04d}"
        scene = dict(id=scene_id, beat_ids=group, source_range=dict(start_line=lo, end_line=hi), segments=selected)
        scenes.append(scene)
        last = hi
        if allow_unresolved:
            scene["unresolved"] = [s["id"] for s in selected if s["status"] == "unresolved_vocalization"]
            if scene["unresolved"]:
                scene["abstain"] = "unresolved vocalization: independent source/mode decision required"
                continue
        turns = [b["scene"]["turn_line"] for b in native if "turn_line" in b.get("scene", {})]
        reason = "missing or ambiguous native turn_line"
        if len(turns) == 1:
            turn = turns[0]
            cues = [r for b in native for r in b.get("scene", {}).get("roles", []) if r["line"] == turn]
            pivots = [i for i, s in enumerate(selected, 1) if s["source_span"]["line"] == turn and turn < metadata
                      and any((s["speaker"], s["mode"]) == (r["speaker"], r.get("mode")) for r in cues)]
            if len(pivots) == 1:
                pivot = pivots[0]
                before = [i for i, s in enumerate(selected, 1) if i < pivot and s["source_span"]["line"] < metadata
                          and any(c.isalnum() for c in s["text"])]
                after = [i for i, s in enumerate(selected, 1) if i > pivot and s["source_span"]["line"] < metadata
                         and any(c.isalnum() for c in s["text"])]
                reason = "missing setup or post-pivot response; editorial closure is not a response"
                if before and after:
                    anchors = dict(setup_segment=before[0], pivot_segment=pivot, response_segment=after[-1])
                    structure = dict(turn_line=turn, pivot_segment=pivot, review_span=anchors)
                    scene["structure"] = structure
                    def anchor(index):
                        s = selected[index-1]
                        return dict(segment=index, speaker=s["speaker"], mode=s["mode"],
                                    **s["source_span"], text_sha256=sha256(s["text"].encode()))
                    tasks.append(dict(scene_id=chapter["id"]+"/"+scene_id, structure=structure,
                        anchors={key.removesuffix("_segment"): anchor(i) for key, i in anchors.items()},
                        native=[dict(beat_id=b["id"], event=b["event"], emotion=b["emotion"], tension=b["tension"],
                                     turn_line=b.get("scene", {}).get("turn_line"), shift=b.get("scene", {}).get("shift"),
                                     cues=[{k: v for k, v in r.items() if k in {
                                         "line", "speaker", "mode", "want", "obstacle", "subtext", "knows", "play", "avoid"}}
                                           for r in b.get("scene", {}).get("roles", [])]) for b in native],
                        review_required="Verify pivot, full post-pivot response, epistemic limits and literary intent; no automatic acceptance"))
                    continue
            else:
                reason = "native turn_line has no unique cue-aligned segment"
        scene["abstain"] = reason
    covered = {s["id"] for scene in scenes for s in scene["segments"]}
    outside = [s for s in segments if s["id"] not in covered]
    missing = {s["source_span"]["line"] for s in outside if s["source_span"]["line"] < metadata}
    if not isinstance(coverage, (list, tuple)):
        raise ValueError("coverage must be a list of exact unassigned source lines")
    supplied = set()
    for row in coverage:
        if (not isinstance(row, dict) or set(row) != {"line", "quote"} or type(row["line"]) is not int
                or row["line"] in supplied or row["line"] not in missing
                or row["quote"] != lines[row["line"]-1]):
            raise ValueError("coverage map must cite each unassigned narrative line exactly once without semantic overrides")
        supplied.add(row["line"])
    if supplied != missing:
        raise ValueError(f"unassigned narrative coverage lines {sorted(missing-supplied)}; supply exact --coverage or hold")
    coverage_only = [dict(segment_id=s["id"], line=s["source_span"]["line"],
                          kind="editorial" if s["source_span"]["line"] >= metadata else "explicit") for s in outside]
    # Coverage-only text never enters native scene ranges or setup/pivot/response.
    # Strict packets validate the complete voice projection; partial diagnostics
    # validate only unaffected windows and cannot enter patch/export.
    projection = {"scenes": [dict(id="sc0001", segments=[
        dict(speaker=project.aliases.get(r["speaker"], r["speaker"]), text=r["text"]) for r in segments])]}
    if not allow_unresolved:
        Draft202012Validator(read_json(SCHEMAS / "plan.schema.json")["properties"]["scenes"]).validate(projection["scenes"])
    if not allow_unresolved:
        validate_voices(doc, source, projection, project.aliases, source_title_line=chapter.get("source_title_line"))
    else:
        for scene in scenes:
            if not scene["unresolved"]:
                window = scene["source_range"]
                local = {"scenes": [dict(id=scene["id"], segments=[dict(speaker=project.aliases.get(s["speaker"], s["speaker"]), text=s["text"]) for s in scene["segments"]])]}
                validate_voices(doc, source, local, project.aliases, source_title_line=chapter.get("source_title_line"),
                                checkpoint_window=(window["start_line"], window["end_line"]))
    return dict(chapter_id=chapter["id"], source=dict(path=chapter["source"], sha256=sha256(raw)),
                analysis=analysis, source_title_line=chapter.get("source_title_line"), source_text=source,
                bom_bytes=3 if raw.startswith(b"\xef\xbb\xbf") else 0, scenes=scenes,
                source_segments=segments, formatting=formatting, coverage_only=coverage_only,
                **(dict(nonspoken_source=notices) if notices else {}),
                **(dict(nonspoken_beats=nonspoken_beats) if nonspoken_beats else {}),
                **(dict(unresolved=[s["id"] for s in segments if s["status"] == "unresolved_vocalization"]) if allow_unresolved else {})), tasks


def prepare(project, chapter_ids, *, grouping=None, selection=None, coverage=None, allow_unresolved=False):
    if type(allow_unresolved) is not bool:
        raise ValueError("allow_unresolved must be boolean")
    if not 1 <= len(chapter_ids) <= 2 or len(set(chapter_ids)) != len(chapter_ids):
        raise ValueError("PRECAST batches require one or two distinct chapters")
    positions = {c["id"]: i for i, c in enumerate(project.data["chapters"])}
    if any(key not in positions for key in chapter_ids) or chapter_ids != sorted(chapter_ids, key=positions.get):
        raise ValueError("chapter batch must follow project source order")
    if grouping is not None and not isinstance(grouping, dict):
        raise ValueError("grouping must map chapter IDs to consecutive beat groups")
    grouping = grouping or {}
    if set(grouping) - set(chapter_ids):
        raise ValueError("grouping is outside the chapter batch")
    coverage = {} if coverage is None else coverage
    if not isinstance(coverage, dict) or set(coverage) - set(chapter_ids):
        raise ValueError("coverage must map only the requested chapters")
    chapters, tasks = [], []
    for key in chapter_ids:
        chapter, work = chapter_skeleton(project, project.chapter(key), grouping.get(key), coverage.get(key, []), allow_unresolved=allow_unresolved)
        chapters.append(chapter)
        tasks.extend(work)
    eligible = [t["scene_id"] for t in tasks]
    selected = eligible if selection is None else selection
    if (not isinstance(selected, list) or len(selected) > 6 or len(selected) != len(set(selected))
            or set(selected) - set(eligible)):
        raise ValueError("choose at most six distinct scenes with verified pivot and response")
    tasks = [t for t in tasks if t["scene_id"] in selected]
    if len(compact(tasks)) > 12000:
        raise ValueError("intent task exceeds bounded input; select fewer scenes")
    return dict(**(dict(allow_unresolved=True) if allow_unresolved else {}), version="precast-partial/1" if allow_unresolved else "precast/1", status="partial_preparation_only" if allow_unresolved else "unreviewed_preparation", project_id=project.id, project_sha256=digest(project.data),
                chapter_ids=chapter_ids, grouping=grouping, selection=selection, coverage=coverage, chapters=chapters,
                allowed_scene_ids=[t["scene_id"] for t in tasks], tasks=tasks)


def validate_packet(project, packet):
    if packet != prepare(Project(project.path), packet["chapter_ids"], grouping=packet["grouping"], selection=packet["selection"],
                         coverage=packet.get("coverage"), allow_unresolved=packet.get("allow_unresolved", False)):
        raise ValueError("stale or altered PRECAST source, native analysis, heading policy or structure")


def unique_object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k] = v
    return result


def bound_bytes(project, ref):
    path = local_path(project.root, ref["path"])
    if path.stat().st_size > 131072:
        raise ValueError("response/receipt exceeds bounded size")
    raw = path.read_bytes()
    if set(ref) != {"path", "sha256"} or sha256(raw) != ref["sha256"]:
        raise ValueError("raw model response or ledger receipt changed")
    return raw


def apply_patch(project, packet, raw):
    from pipeline_contract import validate_schema
    validate_packet(project, packet)
    if packet.get("allow_unresolved"):
        raise ValueError("partial preparation cannot enter intent patch/export; resolve and re-accept director analysis first")
    if len(raw) > 131072:
        raise ValueError("intent response exceeds bounded size")
    response = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)
    validate_schema(response, "precast-patch")
    ids = [s["scene_id"] for s in response["scenes"]]
    if (response["packet_sha256"] != digest(packet) or len(ids) != len(set(ids))
            or set(ids) != set(packet["allowed_scene_ids"])):
        raise ValueError("patch must bind this packet and cover the exact scene allowlist once")
    for row in response["scenes"]:
        if any(not value.isprintable() for value in [row["opening_emotion"], row["closing_emotion"], *row["intent"].values()]):
            raise ValueError("intent notes must be plain printable text")
        if row["intent"]["audible"].strip() == row["intent"]["avoid"].strip():
            raise ValueError("audible and avoid criteria must differ")
    provenance, model_raw = None, None
    if response["origin"] == "model":
        if response["ledger"] is None:
            raise ValueError("model response requires its existing authorized ledger receipt")
        if not response.get("raw_model"):
            raise ValueError("model import requires immutable original raw response")
        model_raw = bound_bytes(project, response["raw_model"])
        if json.loads(model_raw.decode("utf-8-sig"), object_pairs_hook=unique_object) != {"scenes": response["scenes"]}:
            raise ValueError("raw model output must contain only the exact intent scenes")
        receipt = json.loads(bound_bytes(project, response["ledger"]).decode("utf-8-sig"), object_pairs_hook=unique_object)
        if (set(receipt) != {"event", "task_sha256", "response_sha256"} or type(receipt["event"]) is not int
                or receipt["task_sha256"] != digest(packet["tasks"])
                or receipt["response_sha256"] != digest(response["scenes"])):
            raise ValueError("model receipt does not bind task and response")
        token = READ_ONLY.set(True)
        try:
            with Ledger(project).db() as db:
                event = db.execute("SELECT id,actor,model,status,task,stage FROM events WHERE id=?", (receipt["event"],)).fetchone()
        except sqlite3.Error as exc:
            raise ValueError("existing native ledger is unavailable") from exc
        finally:
            READ_ONLY.reset(token)
        if (not event or event["status"] != "ok" or event["stage"] not in {"analysis", "script", "patch"}
                or event["task"] != digest(packet["tasks"]) or not event["actor"] or not event["model"]
                or response["author"] != event["model"]):
            raise ValueError("model response has no matching completed native text-task ledger event/author")
        provenance = dict(event)
    elif response["ledger"] is not None or "raw_model" in response:
        raise ValueError("manual response must not claim a model ledger")
    return dict(version="precast-candidate/1", status="requires_independent_review", packet_sha256=digest(packet),
                response=response, raw_response=raw.decode("utf-8"), raw_sha256=sha256(raw), ledger=provenance,
                model_raw_response=model_raw.decode("utf-8") if model_raw is not None else None)


def reviewed_export(project, packet, candidate, review):
    if candidate != apply_patch(project, packet, candidate["raw_response"].encode()):
        raise ValueError("candidate or raw response changed")
    expected = {t["scene_id"]: t for t in packet["tasks"]}
    if (set(review) != {"target_sha256", "reviewer", "decision", "structure", "checks"}
            or review["target_sha256"] != digest(candidate) or review["decision"] != "approved"
            or not isinstance(review["reviewer"], str) or not review["reviewer"].strip()
            or review["reviewer"].strip().casefold() == candidate["response"]["author"].strip().casefold()
            or not isinstance(review["structure"], str) or not review["structure"].strip()
            or not isinstance(review["checks"], list)):
        raise ValueError("fresh independent structure and artistic review is required")
    seen = set()
    for row in review["checks"]:
        if (set(row) != {"scene_id", "review_span", "decision", "goal", "audible", "epistemic"}
                or row["scene_id"] in seen or row["scene_id"] not in expected or row["decision"] != "accept"
                or not isinstance(row["review_span"], dict)
                or any(type(v) is not int for v in row["review_span"].values())
                or row["review_span"] != expected[row["scene_id"]]["structure"]["review_span"]
                or any(not isinstance(row[k], str) or not row[k].strip() for k in ("goal", "audible", "epistemic"))):
            raise ValueError("independent review must address actual pivot/response and epistemic consistency")
        seen.add(row["scene_id"])
    if seen != set(expected):
        raise ValueError("independent review misses scenes")
    return dict(version="precast-export/1", status="reviewed_preparation_only", packet=packet,
                candidate=candidate, independent_review=review,
                production_gate="Use existing writer, Final Bible, cast, director and render approvals; not a production plan")


def store(project, kind, value):
    path = project.output / "precast" / kind / (digest(value)+".json")
    write_json(path, value)
    return path.relative_to(project.root).as_posix()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "validate", "patch", "export"))
    parser.add_argument("--project", required=True)
    parser.add_argument("--chapters", help="one or two comma-separated chapter IDs")
    parser.add_argument("--grouping", help="project-relative JSON mapping chapter IDs to consecutive beat groups")
    parser.add_argument("--coverage", help="project-relative JSON mapping chapters to exact unassigned narrative {line,quote} records")
    parser.add_argument("--scenes", help="comma-separated exact chapter/scNNNN task allowlist")
    parser.add_argument("--allow-unresolved", action="store_true", help="diagnostic partial preparation only; held scenes cannot enter patch/export")
    parser.add_argument("--skeleton-only", action="store_true", help="export no optional model tasks")
    for flag in ("packet", "response", "candidate", "review"):
        parser.add_argument("--"+flag, help="project-relative input JSON")
    args = parser.parse_args(argv)
    try:
        project = Project(args.project)
        def read(name):
            value = getattr(args, name)
            if not value:
                raise ValueError("missing --"+name)
            return read_json(local_path(project.root, value))
        if args.command == "prepare":
            if not args.chapters:
                raise ValueError("missing --chapters")
            if args.skeleton_only and args.scenes is not None:
                raise ValueError("choose --skeleton-only or --scenes")
            value = prepare(project, args.chapters.split(","), grouping=read("grouping") if args.grouping else None,
                            selection=[] if args.skeleton_only else args.scenes.split(",") if args.scenes else None,
                            coverage=read("coverage") if args.coverage else None, allow_unresolved=args.allow_unresolved)
            output = store(project, "packets", value)
            tasks = store(project, "tasks", dict(packet_sha256=digest(value), allowed_scene_ids=value["allowed_scene_ids"],
                task_sha256=digest(value["tasks"]),
                **(dict(status="partial_preparation_only", renderable=False) if args.allow_unresolved else {}),
                tasks=value["tasks"], instructions="Return only opening_emotion, closing_emotion and intent task/goal/audible/avoid for each allowed scene; preserve epistemic limits and pivot/response; no text or indices"))
            print(json.dumps(dict(packet=output, packet_sha256=digest(value), tasks=tasks, status=value["status"])))
        else:
            packet = read("packet")
            validate_packet(project, packet)
            if args.command == "validate":
                print(json.dumps(dict(status="valid_partial_preparation_only" if packet.get("allow_unresolved") else "valid_preparation_only", packet_sha256=digest(packet))))
                return 0
            if args.command == "patch":
                if not args.response:
                    raise ValueError("missing --response")
                value = apply_patch(project, packet, local_path(project.root, args.response).read_bytes())
            else:
                value = reviewed_export(project, packet, read("candidate"), read("review"))
            print(json.dumps(dict(output=store(project, "candidates" if args.command == "patch" else "exports", value), status=value["status"])))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps(dict(status="error", error=str(exc)), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
