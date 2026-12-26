"""Director input fixtures for temporary offline books only."""
from pipeline_contract import read_json, write_json


def reviewed(case, draft):
    path = case.root / draft["artifacts"]["outline_review_template"]
    review = read_json(path)
    review.update(decision="approved", reviewer="offline fixture", note="Synthetic continuity test")
    body = review["body"]
    if not body["findings"]:
        citations = read_json(case.root / draft["artifacts"]["director_evidence"])["citations"]
        body.update(theme="Fixture theme", narration="Measured pace")
        for stage in body["movements"]:
            key = next(k for k, row in citations.items() if row["sources"][0]["chapter_id"] == stage["from"])
            stage.update(subtext="Uncertainty", delivery="Give the reply space", evidence=[key])
        body["findings"] = [{"axis": axis, "kind": "inference", "text": "Opening " + axis,
                             "evidence": [next(iter(citations))]}
                            for axis in ("event", "reader", "character", "performance")]
    write_json(case.root / "fixture-review.json", review)
    return case.cli("outline-review", "--input", "fixture-review.json")


def prepare_book(case):
    import test_preproduction
    config = read_json(case.config)
    config["preproduction"] = {"required": True, "bible": "artifacts/preproduction/final_bible.json"}
    write_json(case.config, config)
    book = test_preproduction.PreproductionTests()
    book.root, book.config = case.root, case.config
    draft = reviewed(book, book.draft())
    casting_path = case.root / draft["artifacts"]["casting"]
    casting = read_json(casting_path)
    casting["reviewer"] = "offline fixture"
    write_json(casting_path, casting)
    book.cli("approve-bible", "--input", draft["artifacts"]["casting"])


def approve_script(project, chapter, decision="approved"):
    from director_gate import approval, record
    from pipeline_contract import file_sha256
    import uuid
    path = project.plan_path(chapter)
    key, plan = file_sha256(path), read_json(path)
    review = path.parent / "reviews" / (uuid.uuid4().hex + ".json")
    write_json(review, {"schema_version": "1.0", "project_id": project.id, "chapter_id": chapter["id"],
                        "plan_sha256": key, "reviewer": "fixture", "decision": decision, "issues": []})
    record(project, chapter, plan, key, review, "offline fixture")
    if decision == "approved":
        return approval(project, chapter, plan, key)
