"""Exercise approved stock acting cues through the offline writer context."""
import copy
import unittest
from unittest.mock import patch

import test_preproduction as fixture
from context_builder import ContextBuilder
from director_fixture import reviewed
from pipeline_contract import Project, read_json, write_json


class V3GuidanceTests(unittest.TestCase):
    def setUp(self):
        self.book = fixture.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.cli = self.book.root, self.book.cli
        self.book.analyze_all()
        analysis = self.root / "artifacts/preproduction/chapters/arrival.json"
        doc = read_json(analysis)
        late = dict(chapter_id="arrival", start_line=2, end_line=2, quote="Welcome home")
        doc["beats"].extend([dict(doc["beats"][0], id="late", evidence=[late]),
                             dict(doc["beats"][0], id="span", evidence=[*doc["beats"][0]["evidence"], late])])
        write_json(analysis, doc)
        self.book.volumes()
        self.draft = self.cli("build-bible")
        with patch.object(self.book, "cli"):
            reviewed(self.book, self.draft)
        self.review = read_json(self.root / "fixture-review.json")
        self.review["note"] = "PRIVATE_REVIEW_NOTE"
        self.review["body"].update(narration="PRIVATE_NARRATION", theme="PRIVATE_THEME")
        self.review["body"]["findings"][0]["text"] = "PRIVATE_FINDING"
        self.review["body"]["movements"][0]["delivery"] = "PRIVATE_DELIVERY"
        self.citations = read_json(self.root / self.draft["artifacts"]["director_evidence"])["citations"]

    def row(self, chapter, start, end, cue):
        key = next(key for key, item in self.citations.items()
                   if item["field"] == "beats" and all(ref["chapter_id"] == chapter for ref in item["sources"])
                   and min(ref["start_line"] for ref in item["sources"]) == start
                   and max(ref["end_line"] for ref in item["sources"]) == end)
        return {"chapter_id": chapter, "start_line": start, "end_line": end, "evidence": key, "cue": cue}

    def submit(self, review, status=0):
        write_json(self.root / "review.json", review)
        return self.cli("outline-review", "--input", "review.json", status=status)

    def approve(self):
        result = self.submit(self.review)
        path = self.root / result["artifacts"]["casting"]
        casting = read_json(path)
        casting["reviewer"] = "offline fixture"
        write_json(path, casting)
        self.cli("approve-bible", "--input", result["artifacts"]["casting"])
        return result

    def test_generation_includes_only_a_fully_visible_same_chapter_cue(self):
        self.review["performance_guidance"] = [self.row("arrival", 1, 1, "light_breath"),
                                               self.row("arrival", 2, 2, "brief_pause"),
                                               self.row("arrival", 1, 2, "gentle_emphasis"),
                                               self.row("loss", 1, 1, "quiet_response")]
        approved = self.approve()
        result = self.cli("generate", "--chapter", "arrival", "--chunk-chars", "38", "--dry-run")
        prompts = self.root / result["artifacts"]["prompts"]
        early = (prompts / "chunk-001.txt").read_text()
        late = (prompts / "chunk-002.txt").read_text()
        self.assertIn("Keep breaths light", early)
        self.assertNotIn("Keep breaths light", late)
        self.assertIn("Leave a brief pause", late)
        self.assertNotIn("Leave a brief pause", early)
        for marker in ("Give the stressed words", "Let the previous line land", "director_only", "PRIVATE_"):
            self.assertNotIn(marker, early + late)
        for row in self.review["performance_guidance"]:
            self.assertNotIn(row["evidence"], early + late)
        self.assertIn("The harbor was quiet.", late)  # Previous source is adjacent, its cue is not.
        project = Project(self.book.config)
        builder = ContextBuilder(project)
        whole, packet = builder.prepare(project.chapter("arrival"), 1, 2)
        self.assertIn("Give the stressed words", whole)
        self.assertEqual(sum(item["kind"] == "director_performance" for item in packet["support"]), 3)
        other, _ = builder.prepare(project.chapter("loss"), 1, 1)
        self.assertIn("Let the previous line land", other)
        (self.root / approved["artifacts"]["outline_review"]).write_text("{}")
        self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)

    def test_optional_cue_fits_only_if_both_budgets_allow(self):
        self.review["performance_guidance"] = [self.row("arrival", 1, 1, "light_breath")]
        self.approve()
        project = Project(self.book.config)
        builder = ContextBuilder(project)
        chapter = project.chapter("arrival")
        full, _ = builder.prepare(chapter, 1, 1)
        self.assertIn("director_performance", full)
        builder.budget["max_support_chars"] = 0
        baseline, packet = builder.prepare(chapter, 1, 1)
        self.assertEqual(packet["omitted"]["director_performance"], 1)
        self.assertEqual(packet["metrics"]["support_chars"], 0)
        builder.budget.update(max_support_chars=3000, max_prompt_chars=len(baseline))
        limited, packet = builder.prepare(chapter, 1, 1)
        self.assertEqual(limited, baseline)
        self.assertEqual(packet["omitted"]["director_performance"], 1)

    def test_review_rejects_free_text_unknown_evidence_and_mislabeled_spans(self):
        row = self.row("arrival", 1, 1, "measured_pace")
        for invalid in (dict(cue="FUTURE_REVEAL"), dict(text="FUTURE_REVEAL"), dict(evidence="0" * 20),
                        dict(chapter_id="loss"), dict(start_line=2), dict(end_line=2)):
            with self.subTest(invalid=invalid):
                review = copy.deepcopy(self.review)
                review["performance_guidance"] = [dict(row, **invalid)]
                self.submit(review, status=1)

    def test_reviews_can_omit_guidance(self):
        self.review.pop("performance_guidance")
        self.approve()
        project = Project(self.book.config)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 2)
        self.assertNotIn("director_performance", prompt)
        self.assertNotIn("director_performance", packet["omitted"])
