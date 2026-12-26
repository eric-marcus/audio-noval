"""Check local direction on the ordinary approved-Bible prompt path."""
import shutil
import unittest
from unittest.mock import patch

import test_preproduction as fixture
from context_builder import ContextBuilder, compact
from local_direction import pacing
from pipeline_contract import Project, read_json, validate_schema, write_json
from director_fixture import reviewed


class LocalDirectionTests(unittest.TestCase):
    def setUp(self):
        self.book = fixture.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root = self.book.root

    def test_direction_obeys_evidence_window_and_both_budgets(self):
        self.book.analyze_all()
        path = self.root / "artifacts/preproduction/chapters/arrival.json"
        doc = read_json(path)
        late = {"chapter_id": "arrival", "start_line": 2, "end_line": 2, "quote": "Welcome home"}
        doc["beats"].insert(0, dict(doc["beats"][0], id="pivot", evidence=[late],
                                    emotion="FUTURE_EMOTION", tension=5))
        doc["characters"][0].update(as_of_line=1, state_after="waiting")
        doc["characters"].append(dict(doc["characters"][0], evidence=[late],
                                      as_of_line=2, state_after="FUTURE_STATE"))
        write_json(path, doc)
        self.book.volumes()
        draft = reviewed(self.book, self.book.cli("build-bible"))
        casting_path = self.root / draft["artifacts"]["casting"]
        casting = read_json(casting_path)
        casting["reviewer"] = "offline fixture"
        write_json(casting_path, casting)
        self.book.cli("approve-bible", "--input", draft["artifacts"]["casting"])
        project = Project(self.book.config)
        chapter = project.chapter("arrival")
        builder = ContextBuilder(project)
        early, packet = builder.prepare(chapter, 1, 1)
        validate_schema(packet, "context")
        advice = next(row for row in packet["support"] if row["kind"] == "local_direction")
        self.assertNotIn("continuity", advice)
        self.assertEqual(advice["pacing"]["start_line"], 1)
        self.assertNotIn("FUTURE", early)
        self.assertNotIn("director_only", early)
        self.assertNotIn("grieving", early)
        late_prompt, packet = builder.prepare(chapter, 2, 2)
        self.assertIn("waiting", late_prompt)
        self.assertIn("FUTURE_EMOTION", late_prompt)
        self.assertNotIn("FUTURE_STATE", late_prompt)
        self.assertIn("continuity", next(row for row in packet["support"] if row["kind"] == "local_direction"))
        _, whole = builder.prepare(chapter, 1, 2)
        advice = next(row for row in whole["support"] if row["kind"] == "local_direction")
        self.assertEqual(advice["pacing"]["start_line"], 2)
        self.assertNotIn("dialogue", advice)
        self.assertNotIn("delivery", advice)
        builder.budget["max_support_chars"] = 0
        bare, packet = builder.prepare(chapter, 1, 2)
        self.assertEqual(packet["omitted"]["local_direction"], 1)
        self.assertEqual(packet["support"], [])
        builder.budget.update(max_support_chars=3000, max_prompt_chars=len(bare))
        self.assertEqual(builder.prepare(chapter, 1, 2)[0], bare)

    def test_dialogue_guidance_uses_existing_verified_speaker_permissions(self):
        data = read_json(self.book.config)
        data.update(language="zh", dialogue_particles=True)
        shutil.copyfile(fixture.ROOT / "config/s3_free.json", self.root / "s3.json")
        data["render"]["config"] = "s3.json"
        write_json(self.book.config, data)
        self.book.approve()
        project = Project(self.book.config)
        builder = ContextBuilder(project)
        with patch("s3_free_benchmark.verified", side_effect=lambda _, name: ["soft"] if name == "keeper" else []) as verified:
            prompt, packet = builder.prepare(project.chapter("arrival"), 1, 2)
        self.assertEqual(verified.call_count, len(packet["speakers"]))
        self.assertIn('"keeper": {"action": [], "effect": ["soft"]}', prompt)
        advice = next(row for row in packet["support"] if row["kind"] == "local_direction")
        self.assertIn("dialogue", advice)
        self.assertIn("delivery", advice)
        self.assertEqual(packet["metrics"]["support_chars"], len(compact(packet["support"])))

    def test_overlapping_beats_do_not_imply_a_change_inside_the_same_line(self):
        advice = pacing([{"start_line": 3, "end_line": 4, "tension": 2},
                         {"start_line": 2, "end_line": 2, "tension": 5},
                         {"start_line": 1, "end_line": 2, "tension": 1}])
        self.assertEqual((advice["start_line"], advice["end_line"], advice["release_at"]), (1, 2, 3))
