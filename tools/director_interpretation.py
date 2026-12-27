"""Validation for director readings, including previously published V2 documents."""
from pipeline_contract import local_path, read_json, validate_schema
from preproduction import file_ref


def validate_body(body, outline):
    validate_schema(body, "director-interpretation")
    expected = [(m["from"], m["through"]) for m in outline["movement"]]
    if [(m["from"], m["through"]) for m in body["movements"]] != expected:
        raise ValueError("director interpretation must cover the exact ordered movements")


def validate_interpretation(project, outline):
    ref = outline["interpretation"]
    path = local_path(project.root, ref["path"])
    if file_ref(project, path) != ref:
        raise ValueError("director interpretation changed")
    document = read_json(path)
    if document["project_id"] != project.id or document["inputs_sha256"] != outline["inputs_sha256"]:
        raise ValueError("stale director interpretation")
    if document.get("event_chain") != outline.get("event_chain"):
        raise ValueError("director interpretation event chain differs from outline")
    validate_body(document["body"], outline)
