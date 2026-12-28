"""Read private chapter snapshots and export pseudonymous semantic_eval predictions."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

from semantic_eval import MODES, STAGES, identifier, read, require, unique_object


def token(value):
    return identifier(value) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value) and value not in (
        "unknown", "disputed", "not_applicable")


def verify_source(source, manifest):
    require(isinstance(source, dict) and source.get("project") == manifest["project"]
            and source.get("chapter") == manifest["chapter"], "wrong project or chapter")
    refs = source.get("sources")
    require(isinstance(refs, list) and len(refs) == 1 and isinstance(refs[0], dict)
            and refs[0].get("chapter_id") == manifest["chapter"]
            and refs[0].get("sha256") == manifest["source_sha256"], "wrong source reference")


def snapshot(doc, stage, spec, manifest):
    require(isinstance(doc, dict), "expected snapshot object")
    if stage == "first":
        if "stage" in doc:
            require(doc["stage"] == "source", "expected source packet")
            verify_source(doc.get("source"), manifest)
        else:
            # A raw draft has no chapter metadata. Require explicit key from its original task.
            require(identifier(spec.get("source_key")) and doc.get("source_key") == spec["source_key"],
                    "raw draft requires matching source_key")
        doc = doc.get("body")
    else:
        ref = doc.get("semantic_review")
        require(isinstance(ref, dict) and identifier(ref.get("path"))
                and identifier(ref.get("sha256")) and re.fullmatch("[a-f0-9]{64}", ref["sha256"]),
                "missing semantic review reference")
        require(doc.get("scope") == "chapter"
                and "stage" not in doc, "expected accepted chapter with semantic review reference")
        verify_source(dict(project=doc.get("project_id"), chapter=doc.get("scope_id"),
                           sources=doc.get("sources")), manifest)
    require(isinstance(doc, dict) and isinstance(doc.get("beats"), list), "missing beats")
    return doc["beats"]


def locations(beats, lines):
    entries = defaultdict(list)
    for beat in beats:
        require(isinstance(beat, dict) and isinstance(beat.get("scene", {}), dict), "invalid beat")
        for kind, rows in (("cue", beat.get("scene", {}).get("roles", [])),
                           ("span", beat.get("spans", []))):
            require(isinstance(rows, list), "expected list of cues or spans")
            for row in rows:
                require(isinstance(row, dict), "invalid row")
                line = row.get("line")
                require(type(line) is int and 1 <= line <= len(lines), "invalid snapshot line")
                if kind == "cue":
                    entries[line, None, None].append(row)
                else:
                    start, end = row.get("start"), row.get("end")
                    require(type(start) is int and type(end) is int and
                            0 <= start < end <= len(lines[line-1]), "invalid snapshot span")
                    entries[line, start, end].append(row)
    return entries


def convert(row, aliases, group, span, issues):
    result = {}

    def entity(field, value):
        if identifier(value) and value in aliases:
            result[field] = {"state": "known", "ids": [aliases[value]]}
        else:
            issues[field + "_unmapped"] += 1

    mode = row.get("mode")
    if mode in MODES:
        result["mode"] = mode
    else:
        issues["mode_missing_or_invalid"] += 1
    if row.get("speaker") == "unknown":
        result["speaker"] = {"state": "unknown"}
    else:
        entity("speaker", row.get("speaker"))
    if span:
        return result  # Production spans have no listener. Never borrow it from a cue.
    status = row.get("listener_status")
    if status == "confirmed" and mode in MODES and mode not in ("inner", "unknown"):
        entity("listener", row.get("to"))
    elif "to" in row or row.get("recipient_evidence"):
        issues["listener_conflict"] += 1
    elif status == "unknown":
        result["listener"] = {"state": "unknown"}
    elif status in ("none", "self"):
        result["listener"] = {"state": "not_applicable"}
    elif status == "group" and group:
        result["listener"] = {"state": "known", "ids": sorted(group)}
    else:
        issues["group_unmapped" if status == "group" else "listener_missing_or_invalid"] += 1
    return result


def export(manifest, base):
    require(isinstance(manifest, dict) and all(identifier(manifest.get(k)) for k in
            ("project", "chapter", "source", "source_sha256")), "invalid chapter manifest")
    raw = (base / manifest["source"]).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == manifest["source_sha256"], "source changed")
    lines = raw.decode("utf-8-sig").splitlines()
    targets = manifest.get("targets")
    stages = manifest.get("stages")
    require(isinstance(targets, list) and targets and isinstance(stages, dict) and stages
            and stages.keys() <= set(STAGES), "invalid targets or stages")
    indexes = {}
    issues = {stage: Counter() for stage in stages}
    for stage, spec in stages.items():
        require(isinstance(spec, dict) and identifier(spec.get("path")), "invalid stage path")
        data = (base / spec["path"]).read_bytes()
        require(hashlib.sha256(data).hexdigest() == spec.get("sha256"), "snapshot changed")
        doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object)
        indexes[stage] = locations(snapshot(doc, stage, spec, manifest), lines)
    result, seen, coords = [], set(), set()
    for target in targets:
        require(isinstance(target, dict) and target.keys() <= {"id", "line", "start", "end", "aliases", "groups"},
                "invalid target fields")
        uid, line = target.get("id"), target.get("line")
        require(token(uid) and uid not in seen, "invalid or duplicate target id")
        seen.add(uid)
        require(type(line) is int and 1 <= line <= len(lines), "invalid target line")
        start, end = target.get("start"), target.get("end")
        span = "start" in target or "end" in target
        if span:
            require(type(start) is int and type(end) is int and
                    0 <= start < end <= len(lines[line-1]), "invalid target span")
        coord = line, start, end
        require(coord not in coords, "duplicate target coordinate")
        coords.add(coord)
        aliases, groups = target.get("aliases", {}), target.get("groups", {})
        require(isinstance(aliases, dict) and all(identifier(k) and k != "unknown" and token(v)
                for k, v in aliases.items()), "invalid local aliases")
        require(isinstance(groups, dict) and groups.keys() <= stages.keys() and not (span and groups)
                and all(isinstance(g, list) and g and all(token(v) for v in g)
                        and len(set(g)) == len(g) for g in groups.values()), "invalid group mapping")
        item = {"id": uid}
        for stage, index in indexes.items():
            matches = index.get(coord, [])
            if len(matches) != 1:
                issues[stage]["ambiguous" if matches else "missing"] += 1
                continue
            item[stage] = convert(matches[0], aliases, groups.get(stage), span, issues[stage])
        result.append(item)
    return result, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        rows, issues = export(read(args.manifest), args.manifest.parent)
    except OSError:
        parser.error("cannot read local inputs")
    except UnicodeError:
        parser.error("expected UTF-8 input")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps({"targets": len(rows), "issues": issues}), file=sys.stderr)
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
