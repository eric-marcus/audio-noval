"""Offline synthesis and script approval regressions."""
import copy
import json
import unittest
from unittest.mock import patch

import test_preproduction
from director_fixture import reviewed
from pipeline_contract import Project, read_json, write_json, file_sha256


class DirectorTests(unittest.TestCase):
    def setUp(self):
        self.book = test_preproduction.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.cli = self.book.root, self.book.cli

    def test_only_confirmed_evidence_bound_outline_can_unlock_casting(self):
        draft = self.book.draft()
        self.cli("approve-bible", "--input", draft["artifacts"]["casting"], status=1)
        review = read_json(self.root / draft["artifacts"]["outline_review_template"])
        self.assertEqual(review["decision"], "pending")
        review.update(decision="needs_changes", reviewer="fixture", note="Check the reveal")
        write_json(self.root / "changes.json", review)
        rejected = self.cli("outline-review", "--input", "changes.json")
        self.assertEqual(rejected["metrics"]["decision"], "needs_changes")
        self.assertEqual(file_sha256(self.root / draft["artifacts"]["bible"]), review["draft_sha256"])
        with patch.object(self.book, "cli"):
            reviewed(self.book, draft)
        original = read_json(self.root / "fixture-review.json")
        for change in (
            lambda r: r.update(draft_sha256="0" * 64),
            lambda r: r.update(evidence_sha256="0" * 64),
            lambda r: r["core_roles"].append("unsourced"),
            lambda r: r["body"]["findings"].pop(),
            lambda r: r["body"]["findings"][0].update(evidence=["0" * 20]),
            lambda r: r["body"]["movements"][0].update(evidence=r["body"]["movements"][-1]["evidence"]),
            lambda r: r["body"].update(uncertainties=["When does the reader learn?"]),
        ):
            value = copy.deepcopy(original)
            change(value)
            write_json(self.root / "invalid.json", value)
            self.cli("outline-review", "--input", "invalid.json", status=1)
        original["core_roles"].append("keeper")
        original["body"]["findings"][0]["kind"] = "uncertain"
        original["resolutions"] = {original["body"]["findings"][0]["text"]: "Keep ambiguous"}
        write_json(self.root / "final.json", original)
        approved = self.cli("outline-review", "--input", "final.json")
        outline = self.root / approved["artifacts"]["outline"]
        self.assertLessEqual(len(outline.read_text()), 10000)
        brief = (self.root / approved["artifacts"]["director_brief"]).read_text()
        self.assertIn("The keeper grieved.", brief)
        self.assertIn("Keep ambiguous", brief)
        self.assertEqual(read_json(outline)["core_roles"], ["narrator", "keeper"])
        self.assertNotEqual(approved["artifacts"]["casting"], draft["artifacts"]["casting"])
        self.cli("outline-review", "--input", "final.json", status=1)
        (self.root / draft["artifacts"]["director_evidence"]).write_text("{}")
        error = self.cli("approve-bible", "--input", approved["artifacts"]["casting"], status=1)
        self.assertIn("evidence changed", error["errors"][0])

    def test_long_volume_reduced_with_citations_and_cached_child_dependencies(self):
        import preproduction as prep
        self.book.analyze_all()
        project = Project(self.book.config)
        path = prep.analysis_path(project, "chapter", "arrival")
        chapter = read_json(path)
        chapter["characters"] *= 60
        write_json(path, chapter)
        self.book.volumes()
        volume = prep.analysis_path(project, "volume", "v1")
        doc = read_json(volume)
        doc["summary"] = "ONLY_IN_VOLUME"
        write_json(volume, doc)

        def answer(project, args, text, tag):
            self.assertLessEqual(len(text), 12000)
            data = json.loads(text.splitlines()[-1])
            rows = data["material"]
            if data["movement"] is None:
                key = rows[0]["id"] if "id" in rows[0] else rows[0]["evidence"][0]
                return {"findings": [{"axis": "reader", "kind": "inference", "evidence": [key],
                                      "text": "ONLY_IN_VOLUME" if "ONLY_IN_VOLUME" in text else "waiting"}]}
            self.assertIn("ONLY_IN_VOLUME", text)
            self.assertEqual(len(rows), 2)
            return {"theme": "Return", "narration": "Quiet", "uncertainties": [],
                    "findings": [dict(rows[0], axis=a) for a in ("event", "reader", "character", "performance")],
                    "movements": [dict(subtext="Trust", delivery="Wait", evidence=[m["id"]],
                                       **{"from": m["from"], "through": m["through"]}) for m in data["movement"]]}

        with patch("director_synthesis.ask", side_effect=answer) as model:
            first = self.cli("build-bible", "--director-model")
            self.assertGreater(first["metrics"]["director_leaf_count"], 2)
            self.assertGreater(first["metrics"]["director_nodes"], first["metrics"]["director_leaf_count"] + 1)
            initial_calls = model.call_count
            doc["summary"] += " revised"
            write_json(volume, doc)
            second = self.cli("build-bible", "--director-model", "--force")
            self.assertGreater(second["metrics"]["director_cache_hits"], 0)
            self.assertGreaterEqual(model.call_count - initial_calls, 3)
            self.assertNotEqual(first["artifacts"]["interpretation"], second["artifacts"]["interpretation"])
            reviewed(self.book, second)

    def test_explicit_volume_reuse_preserves_chapter_dossier_and_respects_ceiling(self):
        self.book.analyze_all()
        self.book.volumes()
        args = ["build-bible", "--director-model", "--reuse-volume-analyses"]
        dry = self.cli(*args, "--dry-run")
        self.assertEqual(set(dry["metrics"]["director_reused_volumes"]), {"v1", "v2"})
        data = json.loads((self.root / dry["artifacts"]["prompts"] / "part-001.txt").read_text().splitlines()[-1])
        self.assertTrue(all(item["scope"] == ["volume", "v1"] for item in data["material"]))
        dossier = read_json(self.root / dry["artifacts"]["director_evidence"])
        self.assertEqual(dossier["chapters"], ["arrival", "loss"])
        with patch("director_synthesis.call_ceiling", return_value=2), patch("director_synthesis.ask") as model:
            self.cli(*args, status=3)
            model.assert_not_called()
        chapter = self.root / "artifacts/preproduction/chapters/arrival.json"
        chapter.write_text(chapter.read_text() + " ")
        self.cli(*args, "--dry-run", status=1)

    def test_missing_withdrawn_and_edited_script_cannot_reserve(self):
        self.book.approve()
        imported = self.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
        sha = imported["metrics"]["plan_sha256"]
        path = self.root / imported["artifacts"]["plan"]
        review = {"schema_version": "1.0", "project_id": "harbor-demo", "chapter_id": "arrival",
                  "plan_sha256": sha, "reviewer": "fixture", "decision": "approved", "issues": []}
        write_json(self.root / "script.json", review)
        args = ["review", "--chapter", "arrival", "--input", "script.json"]
        self.cli(*args)
        args += ["--director", "--note", "offline script check"]

        def denied():
            with patch("audiobook.child") as child, patch("execution_control.Ledger.reserve") as reserve:
                self.cli("render", "--chapter", "arrival", "--approved-sha256", file_sha256(path), status=1)
                self.cli("auto-produce", "--chapter", "arrival", status=1)
                child.assert_not_called()
                reserve.assert_not_called()

        denied()
        self.cli(*args)
        self.cli("auto-produce", "--chapter", "arrival")
        review["decision"] = "needs_changes"
        write_json(self.root / "script.json", review)
        self.cli(*args)
        denied()
        review["decision"] = "approved"
        write_json(self.root / "script.json", review)
        self.cli(*args)
        plan = read_json(path)
        plan["summary"] += " edited"
        write_json(path, plan)
        denied()
