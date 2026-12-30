"""Nominate tightly cited postposed speech tags; never supply a semantic verdict."""
import re

_QUOTE = re.compile(r'(?:“[^“”「」『』"\n]+”|「[^“”「」『』"\n]+」|『[^“”「」『』"\n]+』|"[^“”「」『』"\n]+")')


def candidate(doc, lines, row):
    from speaker_attribution_proofs import candidate as explicit_candidate
    explicit = explicit_candidate(doc, lines, row)
    if explicit:
        return explicit
    speaker, line = row.get('speaker'), row.get('line')
    if (speaker in (None, 'unknown', 'narrator') or row.get('mode', 'dialogue') != 'dialogue'
            or type(line) is not int or not 1 <= line <= len(lines)
            or not _QUOTE.fullmatch(lines[line-1].strip())):
        return None
    # Whitespace is normalized only for syntax. All evidence stays verbatim.
    start = line
    for n in range(line-1, 0, -1):
        if not lines[n-1].strip():
            continue
        if not _QUOTE.fullmatch(lines[n-1].strip()):
            break
        start = n
    quotes, tag = [], None
    for n in range(start, len(lines)+1):
        text = lines[n-1].strip()
        if not text:
            continue
        if _QUOTE.fullmatch(text):
            quotes.append(n)
        else:
            tag = n
            break
    if not tag or not re.fullmatch(
            re.escape(speaker) + r'(?:低声|轻声|大声|缓缓|轻轻)?(?:说道|说|道|问道|答道|喊道)[。！.!]?',
            lines[tag-1].strip()):
        return None
    def full_ref(ref, n):
        return (ref.get('chapter_id') == doc.get('scope_id')
                and ref.get('start_line') == ref.get('end_line') == n
                and ref.get('quote') == lines[n-1])
    # A later alias, unknown profile or cropped mention cannot ground this name.
    if not any(c['name'] == speaker and c.get('identity_status') != 'unknown'
               and any(full_ref(r, tag) for r in c['evidence']) for c in doc['characters']):
        return None
    beats = doc['beats']
    refs = [r for b in beats for r in b['evidence']]
    rows = [r for b in beats for r in [*b.get('spans', []), *b.get('scene', {}).get('roles', [])]]
    for n in quotes:
        assigned = []
        for r in rows:
            if r['line'] != n:
                continue
            if 'start' in r:
                raw = lines[n-1]
                if not 0 <= r['start'] < r['end'] <= len(raw):
                    return None
                fragment = raw[r['start']:r['end']]
                if r['speaker'] == 'narrator' and r.get('mode') == 'narration' and fragment.isspace():
                    continue  # Formatting cannot establish a second speaker.
                if fragment.strip() != raw.strip():
                    return None  # No distinct utterance may borrow another utterance's tag.
            assigned.append(r)
        if (not assigned or not any(full_ref(r, n) for r in refs)
                or any(r['speaker'] != speaker or r.get('mode', 'dialogue') != 'dialogue'
                       for r in assigned)):
            return None
    numbers = [*quotes, tag]
    return dict(path='speaker', line=line, term=speaker, later=tag, reason='postposed_speaker',
                evidence_lines=numbers,
                check=f"postposed_speaker[{speaker}]@" + ','.join(map(str, numbers)),
                verify='Independently adjudicate every full raw quotation and the immediate named tag as one speaker. '
                       'Reject competing turns, reported/imitated speech, ambiguity or a genuine identity reveal. '
                       'This nominates speaker attribution only, not prior identity/POV/voice/knowledge.')


def required_checks(doc, lines):
    checks = set()
    # Import lazily so the common identity boundary has one definition.
    from director_semantic_review import identity_windows
    names, _, _ = identity_windows(doc, lines)
    for beat in doc['beats']:
        for row in [*beat.get('spans', []), *beat.get('scene', {}).get('roles', [])]:
            if row['line'] < names.get(row['speaker'], 0):
                proof = candidate(doc, lines, row)
                if proof and proof['later'] == names[row['speaker']]:
                    checks.add(proof['check'])
    return checks
