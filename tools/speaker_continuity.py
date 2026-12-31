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


def leading_format(row, text):
    return ((row.get('speaker'), row.get('mode')) == ('narrator', 'narration')
            and 0 <= row['start'] < row['end'] <= len(text)
            and text[:row['end']].isspace())


def event_partition(rows, text, speaker):
    """Exact raw coverage: only leading formatting may precede local dialogue."""
    cursor, spoken = 0, False
    for row in sorted(rows, key=lambda r: r['start']):
        if row['start'] != cursor or not cursor < row['end'] <= len(text):
            return False
        if (row.get('speaker'),row.get('mode')) == (speaker,'dialogue'):
            spoken = spoken or bool(text[row['start']:row['end']].strip())
        elif not leading_format(row,text):
            return False
        cursor = row['end']
    return spoken and cursor == len(text)


def validate(project, chapter, proof, document, *, descriptor_terms=None):
    from director_reading import prior_chapters
    from director_semantic_review import verify_receipt
    from preproduction import analysis_path, file_ref, sources
    from source_ingest import narration_start

    local = isinstance(proof, dict) and proof.get("identity_scope") == "source_local"
    if not isinstance(proof, dict) or set(proof) - ({"identity_scope"} if local else set()) != {
            "speaker", "analysis", "source", "prior_evidence", "current_evidence"}:
        raise ValueError("expected exact speaker continuity proof fields")
    members = list(prior_chapters(project, chapter))
    if not members:
        raise ValueError("speaker continuity requires an accepted preceding chapter")
    previous = members[-1]
    if local:
        ids = [c['id'] for c in project.data['chapters']]
        if ids.index(chapter['id']) != ids.index(previous['id'])+1:
            raise ValueError('event speaker continuity requires adjacent chapters')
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
    if len(set(numbers)) != len(numbers) or (not local and min(numbers) < max(1, len(old_lines)-11)):
        raise ValueError("speaker continuity requires distinct closing evidence")
    speaker = proof["speaker"]
    if local:
        for body in (prior, document):
            profiles = [c for c in body['characters'] if c['name'] == speaker]
            if (not profiles or any(c.get('identity_status') != 'unknown' or c.get('aliases') for c in profiles)
                    or any(c['name'] != speaker and speaker in c.get('aliases',[]) for c in body['characters'])
                    or speaker.casefold() in {'unknown','narrator','he','she','they','it','you','i','他','她','你','我'}):
                raise ValueError('event continuity needs observed unknown profiles without canonical aliases')
        cited_lines = set(numbers)
        if any(r['chapter_id'] != previous['id'] or not set(range(r['start_line'],r['end_line']+1)) <= cited_lines
               for c in prior['characters'] if c['name']==speaker for r in c['evidence']):
            raise ValueError('event continuity needs cited prior observation evidence')
    else:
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
    if local:
        from precast import editorial
        remaining = [n for n in range(quoted_line+1,len(old_lines)+1)
                     if old_lines[n-1].strip() and not editorial(old_lines[n-1])]
        if remaining:
            raise ValueError('event continuity must repeat the closing utterance without intervening text')
    if local:
        prior_rows = [r for b in prior['beats'] for r in [*b.get('spans',[]),*b.get('scene',{}).get('roles',[])] if r['line']==quoted_line]
        # A generic narration cue is not another speaking actor when exact
        # accepted spans already assign every nonspace source character to speech.
        quote_line = old_lines[quoted_line-1]
        accepted_spans = [r for b in prior['beats'] for r in b.get('spans',[]) if r['line']==quoted_line]
        full_speech = event_partition(accepted_spans,quote_line,speaker)
        if accepted_spans and not full_speech:
            raise ValueError('event continuity has incomplete or competing span coverage')
        def generic_narration(row):
            return (full_speech and (row.get('speaker'),row.get('mode'))==('narrator','narration')
                    and ('start' not in row or leading_format(row,quote_line)))
        if (any((r.get('speaker'),r.get('mode')) != (speaker,'dialogue')
                and not generic_narration(r) for r in prior_rows)
                or any(c['as_of_line']>quoted_line for c in prior['characters'] if c['name']==speaker)):
            raise ValueError('event continuity has competing attribution or later observation')
        observation_lines = {n for c in prior['characters'] if c['name']==speaker
                             for r in c['evidence'] for n in range(r['start_line'],r['end_line']+1)}
        if not set(numbers) <= observation_lines | {quoted_line} or any(n>quoted_line for n in observation_lines):
            raise ValueError('event continuity cites unrelated or future observation evidence')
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
    if local and descriptor_terms is not None:
        # Match native legacy semantics: omitted identity_status is known, while
        # explicit unknown and unnamed/focal labels never establish a person.
        from director_semantic_review import identity_windows
        prior_names, _, _ = identity_windows(prior, old_lines)
        for name in {c['name'] for c in prior['characters'] if c['name'] != speaker and c['name'] in speaker}:
            if name not in prior_names or prior_names[name] > quoted_line:
                continue
            observations=[c for c in prior['characters'] if c['name']==name
                          and c.get('identity_status')!='unknown'
                          and (c.get('as_of_line') or max(r['end_line'] for r in c['evidence']))<=quoted_line]
            # Compose two already accepted facts, not an inferred new relation:
            # the name was established in its own profile; the unchanged unknown
            # actor label's cited observation separately mentions that name.
            # Identity history is hash-bound by the accepted prior receipt and
            # is not copied into the event's bounded current review window.
            established = any(name in old_lines[n-1]
                              for c in observations for r in c['evidence']
                              if r['chapter_id']==previous['id']
                              for n in range(r['start_line'],min(r['end_line'],quoted_line)+1))
            related = any(name in ref['quote'] and ref['start_line'] in observation_lines
                          for ref in evidence)
            supported = established and related
            if supported and not any(c['name']!=name and name in c.get('aliases',[]) for c in prior['characters']):
                descriptor_terms.add(name)
    return {f"{'prior_event_speaker' if local else 'prior_speaker'}[{previous['id']}]@" + ",".join(map(str, sorted(numbers))): old_lines}


def current_check(proof):
    prefix = 'event_speaker_continuity' if proof.get('identity_scope') == 'source_local' else 'speaker_continuity'
    return f"{prefix}@{proof['current_evidence']['start_line']}"
