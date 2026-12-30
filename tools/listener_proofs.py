"""Source-bound contextual hypotheses, adjudicated only by staged review."""
from pipeline_contract import sha256, validate_schema


def attach(document, proofs):
    if not isinstance(proofs, list) or len(proofs) > 128:
        raise ValueError("listener_proofs must be a bounded list")
    if proofs:
        document["listener_proofs"] = proofs
    return document


def validate(project, chapter, document, continuity_identity=None):
    from director_semantic_review import identity_windows
    proofs = document.get("listener_proofs", [])
    if not proofs:
        return set(), [], {}
    validate_schema(document, "analysis")
    raw, text = project.source(chapter)
    lines = text.splitlines()
    boundaries = identity_windows(document, lines)[0]
    roles, warnings, targets = set(), [], {}

    def cited(ref):
        n = ref["start_line"]
        if (ref["chapter_id"] != chapter["id"] or n != ref["end_line"] or not 1 <= n <= len(lines)
                or ref["quote"] != lines[n-1] or not ref["quote"].strip()):
            raise ValueError("contextual listener requires exact full raw source lines")
        return n

    for i, proof in enumerate(proofs):
        line, speaker, target = proof["line"], proof["speaker"], proof["to"]
        key = line, speaker, target
        observed = proof["kind"] == "observed_listener"
        observed_speaker = proof["kind"] == "observed_speaker"
        unresolved = proof["kind"] == "unresolved_speaker" or (observed and speaker == "unknown")
        pronouns = {"unknown", "narrator", "he", "she", "they", "it", "you", "i", "他", "她", "你", "我", "他们", "她们"}
        if (proof["project_id"] != project.id or proof["chapter_id"] != chapter["id"]
                or proof["source_sha256"] != sha256(raw) or key in roles or not 1 <= line <= len(lines)
                or speaker == target or (speaker.casefold() in pronouns and not (unresolved and speaker == "unknown"))
                or (unresolved and speaker != "unknown") or target.casefold() in pronouns):
            raise ValueError("stale, duplicate or mismatched contextual listener proof")
        observation = proof.get("observation")
        if observation is not None and not observed:
            raise ValueError("event observation belongs only to observed_listener")
        identity = [cited(r) for r in proof["identity_evidence"]]
        context = [cited(r) for r in proof["evidence"]]
        preceding = next((n for n in range(line-1, 0, -1) if lines[n-1].strip()), line)
        if (len(identity) != len(set(identity)) or any(n > line for n in identity)
                or len(context) != len(set(context)) or not min(context) <= line <= max(context)
                or min(context) > preceding
                or max(context)-min(context) >= 16 or max(context) > line+8
                or sorted(context) != [n for n in range(min(context), max(context)+1) if lines[n-1].strip()]):
            raise ValueError("context must be a complete bounded window; identity evidence cannot be future")
        if observation is not None and (cited(observation) > line or cited(observation) not in identity
                or cited(observation) not in context):
            raise ValueError("observation must be complete cited nonfuture source evidence")
        for name in ((target,) if unresolved else (speaker, target)):
            if (observed and name == target) or (observed_speaker and name == speaker):
                local = [c for c in document["characters"] if c["name"] == name]
                times = [c.get("as_of_line", max(r["end_line"] for r in c["evidence"])) for c in local]
                eligible = [c for c, at in zip(local, times) if at <= line]
                chosen = max(eligible, key=lambda c: c.get("as_of_line", max(r["end_line"] for r in c["evidence"]))) if eligible else None
                if (not chosen or len(times) != len(set(times))
                        or any(c.get("identity_status") != "unknown" or c["aliases"] for c in local)
                        or project.aliases.get(name, name) != name
                        or any(r["end_line"] > line for r in chosen["evidence"])
                        or not any((name in lines[n-1] if observation is None else n == observation["start_line"]) and any(r["start_line"] <= n <= r["end_line"]
                                   for r in chosen["evidence"]) for n in identity)):
                    raise ValueError(f"observed {'listener' if observed else 'speaker'} needs unambiguous source-time unknown snapshots, no aliases or future binding")
                continue
            known = [c for c in document["characters"] if c["name"] == name and c.get("identity_status") != "unknown"
                     and c.get("as_of_line", min(r["end_line"] for r in c["evidence"])) <= line
                     and any(r["end_line"] <= line and any(r["start_line"] <= n <= r["end_line"] for n in identity)
                             for r in c["evidence"])]
            if not known or (boundaries.get(name, line+1) > line
                             and not (name == speaker and continuity_identity == (name, line))):
                raise ValueError("contextual listener needs stable known identities before the cue")
        matched = [r for b in document["beats"] for r in b.get("scene", {}).get("roles", [])
                   if (r["line"], r["speaker"], r.get("to")) == key
                   and r.get("mode", "dialogue") == "dialogue" and r.get("listener_status") == "confirmed"]
        if len(matched) != 1:
            raise ValueError("contextual proof must identify one exact dialogue listener hypothesis")
        span = proof.get("speech_span")
        if span is not None:
            lo, hi = span["start"], span["end"]
            exact = [r for b in document["beats"] for r in b.get("spans", []) if r["line"] == line
                     and r["start"] == lo and r["end"] == hi and r["speaker"] == speaker and r.get("mode") == "dialogue"]
            if (not 0 <= lo < hi <= len(lines[line-1]) or span["quote"] != lines[line-1][lo:hi] or len(exact) != 1):
                raise ValueError("speech_span must bind one exact raw native dialogue span and speaker")
        if (unresolved or observed_speaker) and span is None and any(r["speaker"] != speaker or r.get("mode", "dialogue") != "dialogue"
                for b in document["beats"] for r in [*b.get("spans", []), *b.get("scene", {}).get("roles", [])]
                if r["line"] == line and r.get("mode", "dialogue") != "narration"):
            raise ValueError("observed speaker proof cannot conceal a conflicting speech attribution" if observed_speaker else
                             "unresolved speaker proof cannot conceal a named or conflicting speech attribution")
        if proof["kind"] not in ("dialogue_context", "interaction") and "anchor_line" in proof:
            raise ValueError("anchor_line belongs only to dialogue_context or interaction")
        if proof["kind"] != "interaction" and "relation" in proof:
            raise ValueError("relation belongs only to interaction")
        if proof["kind"] in ("referent", "unresolved_speaker", "observed_listener", "observed_speaker"):
            if (not proof.get("referent") or ((unresolved or observed or observed_speaker) and proof["referent"].casefold() in pronouns)
                    or (observed_speaker and proof["referent"] != speaker)
                    or not any(proof["referent"] in lines[n-1] for n in context if n <= line)):
                raise ValueError("referent must occur in the source context available by the cue")
        elif proof["kind"] == "question_response":
            if "referent" in proof or not any(c in lines[line-1] for c in "?？"):
                raise ValueError("question_response requires an actual question, not a referent alias")
            responses = [(r["line"], r["speaker"]) for b in document["beats"]
                         for r in [*b.get("spans", []), *b.get("scene", {}).get("roles", [])]
                         if line < r["line"] <= max(context) and r.get("mode", "dialogue") == "dialogue"]
            if not responses or {name for n, name in responses if n == min(n for n, _ in responses)} != {target}:
                raise ValueError("missing or competing first response; independent context cannot establish a unique hypothesis")
        elif proof["kind"] == "dialogue_context":
            anchor = proof.get("anchor_line")
            if "referent" in proof or anchor not in context or not anchor < line:
                raise ValueError("dialogue_context requires a preceding cited anchor, not an alias")
            # The anchor is the immediately preceding declared dialogue turn. A
            # span and role on that line must agree; neither may hide a third voice.
            prior = [r for b in document["beats"] for r in [*b.get("spans", []), *b.get("scene", {}).get("roles", [])]
                     if anchor <= r["line"] < line and r.get("mode", "dialogue") == "dialogue"]
            if not prior or max(r["line"] for r in prior) != anchor:
                raise ValueError("dialogue_context cannot skip an intervening dialogue turn")
            if any(any(mark in lines[n-1] for mark in '\"“”「」『』') for n in range(anchor+1, line)):
                raise ValueError("dialogue_context cannot skip quoted source speech even without an annotation")
            voices = {r["speaker"] for r in prior}
            continuation = voices == {speaker} and any(
                r.get("to") == target and r.get("listener_status") == "confirmed" for r in prior) and all(
                r.get("listener_status") != "confirmed" or r.get("to") == target for r in prior)
            answer = voices == {target} and any(c in lines[anchor-1] for c in "?？") and all(
                r.get("listener_status") != "confirmed" or r.get("to") == speaker for r in prior)
            if not (continuation or answer):
                raise ValueError("dialogue_context needs a same-listener continuation or reverse question/answer hypothesis")
        else:
            anchor = proof.get("anchor_line")
            if "referent" in proof or "relation" not in proof or anchor not in context or not anchor < line:
                raise ValueError("interaction requires a relation and an exact preceding source anchor")
            if proof["relation"] == "response":
                prior = [r for b in document["beats"] for r in [*b.get("spans", []), *b.get("scene", {}).get("roles", [])]
                         if anchor <= r["line"] < line and r.get("mode", "dialogue") == "dialogue"]
                at_anchor = [r for r in prior if r["line"] == anchor]
                if (not at_anchor or {r["speaker"] for r in at_anchor} != {target}
                        or any(r.get("listener_status") == "confirmed" and r.get("to") != speaker for r in at_anchor)
                        or any(r["speaker"] not in (speaker, target) for r in prior)
                        or any(any(mark in lines[n-1] for mark in '\"“”「」『』')
                               and not any(r["line"] == n for r in prior) for n in range(anchor+1, line))):
                    raise ValueError("response interaction needs a grounded interlocutor anchor without hidden or competing speech")
            # Audience direction is a semantic claim, not a name/gesture regex.
            # Exact source evidence nominates it; both reviews must explicitly
            # distinguish the real audience from any quoted/imitated audience.
        roles.add(key)
        for label, numbers in (("listener_identity", identity), ("listener_context", context)):
            check = f"{label}[{i}]@" + ",".join(map(str, sorted(numbers)))
            targets[check] = dict(to=target, line=line)
            if observation is not None:
                targets[check]["observation"] = observation
            if span is not None:
                targets[check]["speech_span"] = span
            if proof["kind"] == "interaction":
                targets[check].update(speaker=speaker, relation=proof["relation"])
            if unresolved:
                targets[check].update(speaker="unknown", relation="unresolved_speaker")
            if observed:
                targets[check].update(speaker=speaker, relation="observed_listener")
            if observed_speaker:
                targets[check].update(speaker=speaker, relation="observed_speaker")
            warnings.append(dict(reason=label, check=check, line=line, evidence_lines=sorted(numbers), proof=proof,
                known_persons=sorted({c["name"] for c in document["characters"] if c.get("identity_status") != "unknown"
                    and c.get("as_of_line", min(r["end_line"] for r in c["evidence"])) <= line
                    and (boundaries.get(c["name"], line+1) <= line or continuity_identity == (c["name"], line))}),
                verify="Hypothesis only: adjudicate stable prior identity, descriptive referent, every competing person and actual dialogue; later evidence is review context only" + (
                    "; separately establish actual_speaker and actual audience, explain response/direction and distinguish quoted, imitated or hypothetical speech; reject ungrounded or ambiguous direction"
                    if proof["kind"] == "interaction" else
                    "; adjudicate a uniquely observed source-local audience only: true identity stays unknown; reject canonical/alias/voice binding and unresolved competing participants"
                    if observed else
                    "; adjudicate the actual observed source-local speaker and known receiver separately; canonical speaker identity/voice stay unknown, reject aliases, later names, unobserved actors and competing attribution"
                    if observed_speaker else
                    "; speaker remains unresolved: adjudicate the known listener only, preserve unknown attribution and reject any identity/voice inference"
                    if unresolved else "")))
    return roles, warnings, targets
