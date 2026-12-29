"""Select original passages for human audition, never inventing dialogue."""
import re

from pipeline_contract import local_path, read_json
from preproduction import bible_path, validate_bible
from source_ingest import test_mode


def production_outline(project):
    if test_mode(project) or not project.data.get("preproduction", {}).get("required"):
        return None
    path = bible_path(project)
    if not path.is_file():
        raise ValueError("run build-bible before production casting to compile the director outline")
    bible = read_json(path)
    validate_bible(project, bible)
    if not bible.get("outline"):
        raise ValueError("rebuild the Bible with a director outline before production casting")
    if bible.get("basis") == "macro":
        return bible["outline"]
    if read_json(local_path(project.root, bible["outline"]["path"]))["schema_version"] != "3.0":
        raise ValueError("outline-review approval required before production casting")
    return bible["outline"]


def spread(rows, count):
    """Sample the entire arc, including its endpoints."""
    if len(rows) <= count:
        return rows
    return [rows[round(i * (len(rows) - 1) / (count - 1))] for i in range(count)]


def core_roles(roles, settings, chapter_count, full_book=True):
    if settings.get("narrator", {}).get("tier") == "supporting":
        raise ValueError("narrator always requires a core audition")
    selected = {"narrator"}
    ranked = []
    for name, role in roles.items():
        if name == "narrator":
            continue
        appearances = len({state["chapter_id"] for state in role["states"]})
        role["appearances"] = appearances
        tier = settings.get(name, {}).get("tier")
        if tier == "core" or (tier is None and not full_book):
            selected.add(name)
        elif tier is None:
            ranked.append((appearances, len(role["evidence"]), name))
    for i, (count, _, name) in enumerate(sorted(ranked, reverse=True)[:5]):
        if count >= max(2, chapter_count / 5) or (not i and len(selected) == 1):
            selected.add(name)
    return selected


QUOTED = re.compile(r'“([^“”\n]+)”|"([^"\n]+)"|「([^「」\n]+)」|『([^『』\n]+)』')
UNSAFE = re.compile(r'[<>\[\]“”"「」『』\n]')


def attributed_spans(quote, names):
    """Exact quoted spans with an adjacent explicit named speech attribution."""
    speaker = "(?:" + "|".join(re.escape(name) for name in names) + ")"
    words = r"(?:说|說|道|问|問|喊|答|叫|低声说|低聲說|说道|說道|回答|喊道|问道|問道|答道|低声道|低聲道|轻声说|輕聲說|轻声道|輕聲道|沉声道|沉聲道|笑道)"
    before = rf"(?:(?<!\w){speaker}\s*{words}|\b{speaker}\s+(?:said|asked|replied|shouted))\s*[:,：，]?\s*$"
    after = rf"^\s*(?:{speaker}\s*{words}|(?:the\s+)?{speaker}\s+(?:said|asked|replied|shouted)\b)(?=\s*(?:[，,。.!！?？]|$))"
    for match in QUOTED.finditer(quote):
        if (re.search(before, quote[:match.start()], re.I) or
                re.search(after, quote[match.end():], re.I)):
            group = next(i for i in range(1, 5) if match.group(i) is not None)
            raw = match.group(group)
            start = match.start(group) + len(raw) - len(raw.lstrip())
            end = match.end(group) - (len(raw) - len(raw.rstrip()))
            yield quote[start:end], start, end


def attributed(quote, names):
    """Avoid using a mere character mention as proof of the speaker."""
    for text, _, _ in attributed_spans(quote, names):
        yield text


def automatic_trials(name, role, aliases, beats, lines):
    names = [name, *(a for a, target in aliases.items() if target == name)]
    choices = []
    for ref in role["evidence"]:
        key = ref["chapter_id"]
        if key not in beats:
            continue
        # A short evidence quote may omit an attribution on the same line.
        # Keep its source window and require the spoken passage to intersect the quote.
        for number in range(ref["start_line"], ref["end_line"] + 1):
            line = lines[key][number - 1]
            if name == "narrator":
                if UNSAFE.search(line):
                    continue
                passages = re.split(r"(?<=[。！？.!?])\s*", line)
            else:
                passages = attributed(line, names)
            for text in passages:
                text = text.strip()
                if not 2 <= len(text) <= 80 or UNSAFE.search(text) or not any(c.isalnum() for c in text):
                    continue
                if text not in ref["quote"] and ref["quote"] not in text:
                    continue
                if len(re.findall(r"[一-鿿]", text)) > 26:
                    continue
                adjacent = [b for b in beats[key] if any(
                    e["start_line"] <= number <= e["end_line"] for e in b["evidence"])]
                beat = max(adjacent, key=lambda b: b["tension"], default={})
                source = dict(ref, start_line=number, end_line=number, quote=line)
                choices.append({"text": text, "source": source, "tension": beat.get("tension"),
                                "scene_emotion": beat.get("emotion")})
    if not choices:
        return []
    first = min(choices, key=lambda row: row["tension"] or 3)
    last = max(reversed(choices), key=lambda row: (row["tension"] or 3, row["text"] != first["text"]))
    # If only one passage has adequate evidence, compare two readings of that line.
    mood = (last["scene_emotion"] or "").lower()
    if re.search(r"急|urgency|urgent|panic", mood):
        expressive = "urgent"
    elif re.search(r"温柔|溫柔|安慰|tender|gentle|reassur", mood):
        expressive = "tender"
    else:
        expressive = "tense" if (last["tension"] or 3) >= 4 else "hesitant"
    return [dict(first, emotion="neutral"), dict(last, emotion=expressive)]


def human_cards(project, plan, ref):
    from director_profiles import sample_profiles
    outline = read_json(local_path(project.root, plan["outline"]["path"]))
    arcs = {}
    if "profiles" in outline:
        arcs = sample_profiles(project, outline["profiles"], plan["roles"])
    cards = []
    for name, role in plan["roles"].items():
        arc = arcs.get(name)
        stages = arc["stages"] if arc else spread(role["states"], 3)
        cards.append({"role": name, "tier": "core", "profiles": spread(role["profiles"], 4),
                      "state_arc": stages, "trials": role["trials"],
                      "slots": [e["slot"] for e in plan["entries"] if e["role"] == name]})
        if arc:
            cards[-1]["voice_baseline"] = arc["baseline"]
        if name == "narrator":
            cards[-1]["direction"] = outline["narration"]["direction"]
    return {"project_id": plan["project_id"], "plan_sha256": ref["sha256"],
            "outline_sha256": plan["outline"]["sha256"], "cards": cards,
            "instructions": "Confirm speaker attribution, wording and emotional contrast against the cited lines. "
                            "Correct ambiguous excerpts in catalog roles.trials before synthesis. "
                            "Compare blind slots for clarity, emotional range, identity and co-scene contrast."}
