"""Collect a reproducible public Fish shortlist without sending manuscript data."""
from urllib.parse import urlencode

import fish_audiobook as fish
from casting import publish
from pipeline_contract import validate_schema


def collect(project, args, result):
    if not 1 <= args.limit <= 100:
        raise ValueError("--limit must be 1..100")
    language = fish.base_language(project.data["language"])
    query = {"language": language, "page_size": args.limit, "sort_by": "score"}
    if args.query:
        query["title"] = args.query
    response = fish.http_json(f"{fish.API_MODELS}?{urlencode(query)}")
    rows = {}
    for voice in response["items"]:
        if (voice.get("state") != "trained" or voice.get("visibility") != "public"
                or voice.get("type", "tts") != "tts" or not voice.get("_id")
                or language not in {fish.base_language(lang) for lang in voice.get("languages") or []}):
            continue
        rows[voice["_id"]] = {k: voice.get(k) for k in
            ("_id", "title", "description", "tags", "languages", "visibility", "state")}
    if not rows:
        raise ValueError(f"no trained public Fish voices returned for {language}")
    evidence = publish(project, "provider", {"query": query, "items": list(rows.values())})
    voices = []
    for identity, row in rows.items():
        title = (row["title"] or "").strip() or identity
        description = " ".join([row["description"] or "", *(row["tags"] or [])]).strip() or title
        voices.append({"id": identity, "title": title[:2000], "description": description[:2000],
                       "evidence": evidence})
    catalog = {"schema_version": "1.0", "method": "api-recommended",
               "note": f"Public Fish API candidates in {language}, pending auditions.", "voices": voices}
    validate_schema(catalog, "casting-catalog")
    result["artifacts"].update(catalog=publish(project, "catalogs", catalog)["path"], evidence=evidence["path"])
    result["metrics"].update(language=language, candidates=len(voices))
