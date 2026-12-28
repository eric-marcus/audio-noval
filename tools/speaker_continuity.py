"""Explicit, reviewed opening-quote continuity; never extend snapshot scope."""
import re

from pipeline_contract import read_json


def quote_text(text, *, closed=False):
    text = text.strip()
    if not text or text[0] not in '“「『"':
        raise ValueError("speaker continuity requires a standalone quoted utterance")
    end = {'“': '”', '「': '」', '『': '』', '"': '"'}[text[0]]
    text = text[1:]
    if text.endswith(end):
        text = text[:-1]
    elif closed:
        raise ValueError("speaker continuity opening must be a complete quoted utterance")
    text = text.strip()
    if not 4 <= sum(c.isalnum() for c in text) <= 300 or any(c in text for c in '“”「」『』"\n'):
        raise ValueError("speaker continuity quote is unbounded or ambiguous")
    return text


def validate(project, chapter, proof, document):
    from director_reading import prior_chapters
    from director_semantic_review import verify_receipt
    from preproduction import analysis_path, file_ref, sources
    from source_ingest import narration_start

    if not isinstance(proof, dict) or set(proof) != {
            "speaker", "analysis", "source", "prior_evidence", "current_evidence"}:
        raise ValueError("expected exact speaker continuity proof fields")
    members = list(prior_chapters(project, chapter))
    if not members:
        raise ValueError("speaker continuity requires an accepted preceding chapter")
    previous = members[-1]
    path = analysis_path(project, "chapter", previous["id"])
    if not path.is_file() or proof["analysis"] != file_ref(project, path):
        raise ValueError("speaker continuity prior accepted analysis changed or is missing")
    prior = read_json(path)
    old_lines = project.source(previous)[1].splitlines()
    if (prior["scope_id"] != previous["id"] or prior["sources"] != sources(project, [previous])
            or proof["source"] != prior["sources"][0] or "semantic_review" not in prior):
        raise ValueError("speaker continuity requires current source and accepted staged analysis")
    verify_receipt(project, prior, old_lines)
    lines = project.source(chapter)[1].splitlines()

    def cited(ref, key, source):
        if not isinstance(ref, dict) or set(ref) != {"chapter_id", "start_line", "end_line", "quote"}:
            raise ValueError("speaker continuity requires full single-line citations")
        n = ref["start_line"]
        if (type(n) is not int or n != ref["end_line"] or ref["chapter_id"] != key
                or not 1 <= n <= len(source) or ref["quote"] != source[n-1]):
            raise ValueError("speaker continuity source quote or line changed")
        return n

    current = proof["current_evidence"]
    line = cited(current, chapter["id"], lines)
    start = narration_start(lines, chapter.get("source_title_line"))
    opening = next((n for n in range(start, len(lines)+1) if lines[n-1].strip()), None)
    if line != opening:
        raise ValueError("speaker continuity is limited to the opening utterance")
    text = quote_text(current["quote"], closed=True)
    evidence = proof["prior_evidence"]
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 6:
        raise ValueError("speaker continuity requires bounded prior evidence")
    numbers = [cited(ref, previous["id"], old_lines) for ref in evidence]
    if len(set(numbers)) != len(numbers) or min(numbers) < max(1, len(old_lines)-11):
        raise ValueError("speaker continuity requires distinct closing evidence")
    speaker = proof["speaker"]
    profiles = [c for c in prior["characters"] if c["name"] == speaker
                and c.get("identity_status") != "unknown"]
    if (speaker.casefold() in {"unknown", "narrator", "he", "she", "they", "it", "you", "i", "他", "她", "你", "我"}
            or not profiles or not any(
                re.search(r"(?<!\w)" + re.escape(speaker) + r"(?!\w)", r["quote"])
                if speaker.isascii() else speaker in r["quote"] for r in evidence)):
        raise ValueError("speaker continuity needs explicit named prior evidence, not pronouns")
    if any(c["name"] != speaker and speaker in c.get("aliases", []) for c in prior["characters"]):
        raise ValueError("speaker continuity identity is ambiguous in prior profiles")
    if not any(c["name"] == speaker and c.get("identity_status") != "unknown" for c in document["characters"]):
        raise ValueError("speaker continuity requires an explicit current identity proposal")
    matches = []
    for n in numbers:
        if old_lines[n-1].strip().startswith(('“', '「', '『', '"')):
            if quote_text(old_lines[n-1]) == text:
                matches.append(n)
    if len(matches) != 1:
        raise ValueError("speaker continuity requires one exact repeated prior utterance")
    quoted_line = matches[0]
    # Accepted body attribution is necessary as well as literal source overlap.
    attributed = {r["speaker"] for b in prior["beats"]
                  for r in [*b.get("spans", []), *b.get("scene", {}).get("roles", [])]
                  if r["line"] == quoted_line and r.get("mode") == "dialogue"}
    if attributed != {speaker}:
        raise ValueError("speaker continuity prior quote has no unique accepted speaker")
    roles = [r for b in document["beats"] for r in b.get("scene", {}).get("roles", []) if r["line"] == line]
    spans = [r for b in document["beats"] for r in b.get("spans", []) if r["line"] == line]
    if (not roles or any(r["speaker"] != speaker or r.get("mode") != "dialogue"
                         or r.get("listener_status") != "unknown" or "to" in r for r in roles)
            or any(r["speaker"] != speaker or r.get("mode") != "dialogue" for r in spans)):
        raise ValueError("speaker continuity must preserve dialogue and an unknown listener")
    return {f"prior_speaker[{previous['id']}]@" + ",".join(map(str, sorted(numbers))): old_lines}
