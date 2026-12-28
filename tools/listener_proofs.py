"""Source-bound contextual hypotheses, adjudicated only by staged review."""
from pipeline_contract import sha256, validate_schema


def attach(document, proofs):
    if not isinstance(proofs, list) or len(proofs) > 8:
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
        pronouns = {"unknown", "narrator", "he", "she", "they", "it", "you", "i", "他", "她", "你", "我", "他们", "她们"}
        if (proof["project_id"] != project.id or proof["chapter_id"] != chapter["id"]
                or proof["source_sha256"] != sha256(raw) or key in roles or not 1 <= line <= len(lines)
                or speaker == target or speaker.casefold() in pronouns or target.casefold() in pronouns):
            raise ValueError("stale, duplicate or mismatched contextual listener proof")
        identity = [cited(r) for r in proof["identity_evidence"]]
        context = [cited(r) for r in proof["evidence"]]
        preceding = next((n for n in range(line-1, 0, -1) if lines[n-1].strip()), line)
        if (len(identity) != len(set(identity)) or any(n > line for n in identity)
                or len(context) != len(set(context)) or not min(context) <= line <= max(context)
                or min(context) > preceding
                or max(context)-min(context) >= 16 or max(context) > line+8
                or sorted(context) != [n for n in range(min(context), max(context)+1) if lines[n-1].strip()]):
            raise ValueError("context must be a complete bounded window; identity evidence cannot be future")
        for name in (speaker, target):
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
        if proof["kind"] == "referent":
            if not proof.get("referent") or not any(proof["referent"] in lines[n-1] for n in context if n <= line):
                raise ValueError("referent must occur in the source context available by the cue")
        else:
            if "referent" in proof or not any(c in lines[line-1] for c in "?？"):
                raise ValueError("question_response requires an actual question, not a referent alias")
            responses = [(r["line"], r["speaker"]) for b in document["beats"]
                         for r in [*b.get("spans", []), *b.get("scene", {}).get("roles", [])]
                         if line < r["line"] <= max(context) and r.get("mode", "dialogue") == "dialogue"]
            if not responses or {name for n, name in responses if n == min(n for n, _ in responses)} != {target}:
                raise ValueError("missing or competing first response; independent context cannot establish a unique hypothesis")
        roles.add(key)
        for label, numbers in (("listener_identity", identity), ("listener_context", context)):
            check = f"{label}[{i}]@" + ",".join(map(str, sorted(numbers)))
            targets[check] = dict(to=target, line=line)
            warnings.append(dict(reason=label, check=check, line=line, evidence_lines=sorted(numbers), proof=proof,
                known_persons=sorted({c["name"] for c in document["characters"] if c.get("identity_status") != "unknown"
                    and c.get("as_of_line", min(r["end_line"] for r in c["evidence"])) <= line
                    and (boundaries.get(c["name"], line+1) <= line or continuity_identity == (c["name"], line))}),
                verify="Hypothesis only: adjudicate stable prior identity, descriptive referent, every competing person and actual dialogue; later evidence is review context only"))
    return roles, warnings, targets
