"""Explicit approval of book-wide direction before production casting."""
from datetime import datetime, timezone

from context_builder import compact
from director_outline import LIMIT, publish_outline
from director_profiles import validate_profiles
from director_reading import apply_revisits, cue_text, proposals, scene_book, validate_notes
from director_synthesis import checked, materials, store, validate_book
from director_threads import thread_catalog, validate_merges
from local_direction import APPROVED_CUES
from pipeline_contract import atomic_write, file_sha256, local_path, read_json, validate_schema, write_json
from preproduction import all_inputs, bible_path, directory, relative, validate_bible


def accepted_thread_merges(project, inputs_sha256):
    path = bible_path(project)
    if not path.is_file():
        return {}
    bible = read_json(path)
    if "outline" not in bible:
        return {}
    outline = checked(project, bible["outline"])
    if outline["schema_version"] != "3.0" or outline["inputs_sha256"] != inputs_sha256:
        return {}
    review = checked(project, outline["interpretation"])["review"]
    merges = review.get("thread_merges", {})
    if merges:
        validate_approval(project, bible, outline)
    return merges


def template(project, bible, outline, result, chapters, thread_merges=None):
    draft = file_sha256(bible_path(project))
    notes = proposals(chapters)
    private_revisits = []
    if "interpretation" in outline:
        proposal = checked(project, outline["interpretation"])
        body = proposal["body"]
        revisions = proposal.get("revisits", [])
        apply_revisits(notes, revisions)
        private_revisits = [row for row in revisions if row["target"].get("director_only")]
    else:
        body = {"theme": "", "narration": "", "findings": [], "uncertainties": [],
                "movements": [{"from": m["from"], "through": m["through"],
                               "subtext": "", "delivery": "", "evidence": []} for m in outline["movement"]]}
    review = {"schema_version": "1.0", "project_id": project.id, "draft_sha256": draft,
              "outline_sha256": bible["outline"]["sha256"], "evidence_sha256": bible["director_evidence"]["sha256"],
              "decision": "pending", "reviewer": "", "note": "", "core_roles": ["narrator"],
              "body": body, "resolutions": {}, "performance_guidance": []}
    review["scene_notes"] = notes
    if "event_chain" in outline:
        from director_events import proposed_context
        review["event_notes"] = proposed_context(checked(project, outline["event_chain"]))
    catalog = thread_catalog(project.id, chapters)
    if catalog:
        review["thread_merges"] = thread_merges or {}
        result["artifacts"]["thread_catalog"] = store(project, "director-thread-catalog", catalog)["path"]
    result["metrics"]["scene_cues"] = sum(map(len, review["scene_notes"].values()))
    path = directory(project) / f"outline-review-{draft[:16]}.json"
    if not path.exists():
        write_json(path, review)
    if notes or private_revisits or any("portrait" in c for doc in chapters.values() for c in doc["characters"]):
        booklet = path.with_suffix(".md")
        atomic_write(booklet, scene_book(chapters, notes, private_revisits).encode())
        result["artifacts"]["scene_book"] = relative(project, booklet)
    result["artifacts"].update(outline_review_template=relative(project, path),
                               director_evidence=bible["director_evidence"]["path"])


def director_brief(project, bible, review, citations, result):
    """Render only the approved reading and the evidence it actually cites."""
    body = review["body"]
    lines = [f"# {bible['title']} · 总导演审定稿", "", f"总纲 SHA-256 `{bible['outline']['sha256']}`",
             "", f"审核人 {review['reviewer']}", "", review["note"], ""]
    outline = checked(project, bible["outline"])
    if "event_chain" in outline:
        chain = outline["event_overview"]
        lines.extend(["## 全书事件链（原文证据绑定）", "",
                      f"共 {chain['count']} 个事件；精华展示 {len(chain['events'])} 个，"
                      f"另 {chain['omitted']} 个详见完整事件档案。", "",
                      f"完整事件档案：`{outline['event_chain']['path']}`", ""])
        for event in chain["events"]:
            start, end = event["start"], event["end"]
            lines.extend([f"### {event['title']}", "",
                          f"{start[0]} L{start[1]} → {end[0]} L{end[2]} · `{event['id']}`", ""])
            fields = (("人物", "participants"), ("起因", "cause"), ("行动", "actions"),
                      ("发现", "discoveries"), ("结果与影响", "outcome"), ("后续因果", "next_link"))
            lines.extend(f"- {label}：{event[key]}" for label, key in fields if event[key])
            lines.append("")
    else:
        lines.extend(["## 结构说明", "", "旧版表演阶段，不是经过独立事件划分的事件链。", ""])
    lines.extend(["## 全书主题", "", body["theme"], "", "## 旁白与核心角色", "",
                  body["narration"], "", "、".join(review["core_roles"]), "", "## 揭示与表演（表演阶段并非事件边界）", ""])
    axes = {"event": "事件", "reader": "读者认知", "character": "人物认知", "performance": "表演"}
    kinds = {"fact": "事实", "inference": "推断", "uncertain": "待核"}
    used = {}

    def references(row):
        used.update(dict.fromkeys(row["evidence"]))
        return " ".join(f"`{key}`" for key in row["evidence"])

    for row in body["findings"]:
        lines.extend([f"**{axes[row['axis']]} · {kinds[row['kind']]}** {row['text']} {references(row)}", ""])
    for stage in body["movements"]:
        lines.extend([f"## {stage['from']} → {stage['through']}", "", stage["subtext"], "",
                      stage["delivery"], "", references(stage), ""])
    if review.get("performance_guidance"):
        lines.extend(["## 编剧局部表演提示", ""])
        for row in review["performance_guidance"]:
            anchor = references({"evidence": [row["evidence"]]})
            lines.extend([f"{row['chapter_id']} L{row['start_line']}–{row['end_line']} · "
                          f"{APPROVED_CUES[row['cue']]} {anchor}", ""])
    if review.get("thread_merges"):
        lines.extend(["## 导演确认的线索合并", ""])
        for source, target in review["thread_merges"].items():
            lines.extend([f"- `{source}` → `{target}`", ""])
    if review["resolutions"]:
        lines.extend(["## 争议处置", ""])
        for question, decision in review["resolutions"].items():
            lines.extend([question, "", decision, ""])
    for chapter, notes in review.get("scene_notes", {}).items():
        lines.extend([f"## {chapter} · 分场说戏", ""])
        for cue in notes:
            lines.extend([cue_text(cue), ""])
            if "revisit" in cue:
                item = cue["revisit"]
                lines.extend([f"回看依据 {item['reason']} {references(item)}", ""])
    lines.extend(["## 原文回查", ""])
    for key in used:
        item = citations[key]
        lines.extend([f"### {key}", "", f"`{item['analysis']['path']}` · {item['field']}[{item['index']}]", ""])
        for ref in item["sources"]:
            lines.extend([f"{ref['chapter_id']} L{ref['start_line']}–{ref['end_line']}", "",
                          "> " + ref["quote"].replace("\n", "\n> "), ""])
    path = local_path(project.root, bible["outline"]["path"]).with_suffix(".md")
    atomic_write(path, "\n".join(lines).encode())
    result["artifacts"]["director_brief"] = relative(project, path)


def validate_approval(project, bible, outline):
    if outline["schema_version"] != "3.0":
        raise ValueError("run build-bible and outline-review before production approval")
    doc = checked(project, outline["interpretation"])
    review = doc["review"]
    validate_schema(review, "outline-review")
    validate_voice_groups(review.get("casting_voice_groups", []), bible["characters"])
    candidate = checked(project, doc["candidate"])
    if (review["decision"] != "approved" or review["project_id"] != project.id
            or review["core_roles"] != outline["core_roles"] or review["body"] != doc["body"]
            or review["body"]["theme"] != outline["theme"] or review["body"]["findings"] != outline["findings"]
            or review["body"]["narration"] != outline["narration"]["direction"]
            or any(candidate[k] != outline[k] for k in ("inputs_sha256", "profiles", "movement"))
            or candidate.get("event_chain") != outline.get("event_chain")
            or doc.get("event_chain") != outline.get("event_chain")
            or review["evidence_sha256"] != bible["director_evidence"]["sha256"]
            or review["outline_sha256"] != doc["candidate"]["sha256"]):
        raise ValueError("director approval differs from the current book")
    if file_sha256(local_path(project.root, bible["director_evidence"]["path"])) != review["evidence_sha256"]:
        raise ValueError("director evidence changed")


def validate_voice_groups(rows, roles, citations=None):
    """Casting permission only: never an alias or source-time identity merge."""
    seen = set()
    for row in rows:
        members = set(row["roles"])
        if "narrator" in members or members - set(roles) or members & seen:
            raise ValueError("casting voice groups require disjoint known character roles, not aliases or narrator")
        if citations is not None and set(row["evidence"]) - citations.keys():
            raise ValueError("casting voice group requires verified director evidence")
        if 'presentation_pairs' in row:
            pairs=set();covered=set()
            for pair in row['presentation_pairs']:
                targets=[]
                for target in pair:
                    name,key=target['role'],target['presentation']
                    if name not in members or not isinstance(roles,dict) or key not in {r['key'] for r in roles[name].get('voice_presentations',[])}:
                        raise ValueError('scoped voice group requires known reviewed presentation keys')
                    targets.append((name,key));covered.add(name)
                edge=tuple(sorted(targets))
                if targets[0][0]==targets[1][0] or edge in pairs:
                    raise ValueError('scoped voice groups require unique cross-role presentation pairs')
                pairs.add(edge)
            if covered!=members:
                raise ValueError('scoped voice group role coverage differs from its exact pairs')
        seen.update(members)


def approved_voice_groups(project, outline):
    if outline.get("schema_version") == "macro/1":
        # Validate the active Bible and its exact reviewed macro input, not a
        # caller-supplied permission detached from the current production graph.
        bible = read_json(bible_path(project))
        current = validate_bible(project, bible)
        if bible.get("basis") != "macro" or current != outline:
            raise ValueError("macro casting groups differ from the current reviewed Bible input")
        return current.get("casting_voice_groups", [])
    if outline.get("schema_version") != "3.0":
        return []
    return checked(project, outline["interpretation"])["review"].get("casting_voice_groups", [])


def validate_guidance(rows, citations):
    for row in rows:
        evidence = citations.get(row["evidence"])
        sources = evidence["sources"] if evidence else []
        if (not sources or any(ref["chapter_id"] != row["chapter_id"] for ref in sources)
                or row["start_line"] != min(ref["start_line"] for ref in sources)
                or row["end_line"] != max(ref["end_line"] for ref in sources)):
            raise ValueError("performance guidance must match the exact span of known single-chapter evidence")


def review_outline(project, args, result):
    from preproduction import publish_draft
    path = bible_path(project)
    bible = read_json(path)
    validate_bible(project, bible)
    if bible["status"] != "draft" or "director_evidence" not in bible:
        raise ValueError("outline-review requires a new build-bible draft")
    review = read_json(local_path(project.root, args.input))
    validate_schema(review, "outline-review")
    if (review["project_id"] != project.id or review["draft_sha256"] != file_sha256(path)
            or review["outline_sha256"] != bible["outline"]["sha256"]
            or review["evidence_sha256"] != bible["director_evidence"]["sha256"]):
        raise ValueError("outline review is not for this draft, outline and evidence")
    outline = checked(project, bible["outline"])
    if outline["schema_version"] != "2.0":
        raise ValueError("rebuild the draft before revising director approval")
    record = {"review": review, "candidate": bible["outline"], "project_id": project.id,
              "inputs_sha256": outline["inputs_sha256"], "reviewed_at": datetime.now(timezone.utc).isoformat()}
    if review["decision"] == "needs_changes":
        result["artifacts"]["outline_review"] = store(project, "director-reviews", record)["path"]
        result["metrics"]["decision"] = "needs_changes"
        return
    if set(review["core_roles"]) - {"narrator", *bible["characters"]}:
        raise ValueError("unknown core role in director review")
    evidence = checked(project, bible["director_evidence"])
    chapters, volumes, inputs = all_inputs(project)
    groups, citations = materials(project, chapters, volumes, inputs)
    validate_voice_groups(review.get("casting_voice_groups", []), bible["characters"], citations)
    validate_merges(review.get("thread_merges", {}), thread_catalog(project.id, chapters))
    notes = review.get("scene_notes", {})
    note_sources = {key: project.source(project.chapter(key))[1].splitlines()
                    for key in notes if key in chapters}
    validate_notes(notes, chapters, citations, source_lines=note_sources)
    result["metrics"]["scene_cues"] = sum(map(len, notes.values()))
    if evidence != {"project_id": project.id, "inputs_sha256": outline["inputs_sha256"],
                    "chapters": list(bible["chapters"]), "groups": groups, "citations": citations}:
        raise ValueError("director evidence does not match verified analyses")
    body = review["body"]
    if "event_chain" in outline:
        from director_events import validate_chain
        chain = validate_chain(project, outline, groups=groups)
        record["event_chain"] = outline["event_chain"]
    else:
        chain = None
    from director_events import validate_context
    validate_context(review.get("event_notes", {}), chain, citations)
    validate_book(body, outline, evidence["citations"], list(bible["chapters"]))
    validate_guidance(review.get("performance_guidance", []), citations)
    unresolved = set(body["uncertainties"])
    unresolved.update(item["text"] for item in body["findings"] if item["kind"] == "uncertain")
    if "interpretation" in outline:
        proposal = checked(project, outline["interpretation"])
        unresolved.update(proposal["body"]["uncertainties"])
        unresolved.update(item["text"] for item in proposal["body"]["findings"] if item["kind"] == "uncertain")
        for node in proposal["nodes"]:
            checked(project, node)
    if unresolved - review["resolutions"].keys():
        raise ValueError("director uncertainties need explicit resolutions")
    validate_profiles(project, outline["profiles"], bible["inputs"], full=True)
    ref = store(project, "director-reviews", {**record, "body": body})
    outline.update(schema_version="3.0", interpretation=ref, theme=body["theme"],
                   findings=body["findings"], core_roles=review["core_roles"])
    outline["narration"]["direction"] = body["narration"]
    # Trim only duplicated summaries. The complete timelines remain in profiles.
    while len(compact(outline)) > LIMIT:
        key = max(("characters", "threads"), key=lambda k: len(compact(outline[k])))
        if not outline[key]:
            if outline.get("event_overview", {}).get("events"):
                events = outline["event_overview"]["events"]
                events.pop(len(events) // 2)
                outline["event_overview"]["omitted"] += 1
                continue
            raise ValueError("director synthesis exceeds 10000 characters; shorten the interpretation")
        outline[key].pop()
        outline["omitted"][key] += 1
    bible["outline"] = publish_outline(project, outline)
    validate_approval(project, bible, outline)
    director_brief(project, bible, review, citations, result)
    publish_draft(project, bible, result, force=True)
    result["artifacts"]["outline_review"] = ref["path"]
    result["metrics"]["decision"] = "approved"
