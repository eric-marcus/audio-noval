"""Production intent checks and binding to real scene windows. Offline fixtures only."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import test_listening_handoff as fixture
import performance_design as design
from listening_baseline import report
from scene_direction import validate_scene, focus_runs
from context_builder import ContextBuilder
from pipeline_contract import write_json
from s3_free_benchmark import protocol, writer_prompt
from fish_audiobook import plan_runs


class PerformanceTests(fixture.ListeningFixture):
    def setUp(self):
        super().setUp()
        self.project_obj = self.project()
        self.arc = dict(beat="turn", opening_emotion="平静", closing_emotion="不安",
                        tension_start=1, tension_end=3, delivery_exception="让停顿带出发现",
                        intent=dict(task="reveal", goal="确认变化", audible="句尾收紧", avoid="夸张喊叫"),
                        boundaries=[dict(before_segment=2, kind="turn", gap_ms=240)],
                        review_span=dict(setup_segment=1, pivot_segment=2, response_segment=3))
        self.scene = dict(id="sc01", segments=[dict(speaker="narrator", text=t)
                                                for t in ("风止了。", "门开了。", "他没动。")],
                          performance=self.arc)
        self.plan = dict(language="zh", scenes=[self.scene], voices=self.project_obj.voices)
        self.run = dict(duration=3, model="s3-pro-free",
                        runs=[dict(id="sc01#1", segments=[1], start=0, duration=.76),
                              dict(id="sc01#2-3", segments=[2,3], start=1, duration=2)])

    def test_live_prompt_and_compiled_payload(self):
        p = self.project_obj
        text, _ = ContextBuilder(p).prepare(p.chapter("arrival"), 1, 1)
        self.assertIn("performance.intent", text)
        self.assertIn("gap_ms", text)
        validate_scene(self.scene)
        design.check_generated_design(p, self.plan)
        runs = plan_runs(self.plan, dict(profile="s3-pro-free", max_bytes=1400, speaker_tag=True))
        self.assertEqual(len(runs), 2)
        self.assertNotIn("收紧", str(runs))
        self.assertEqual(focus_runs(self.plan, {"runs": runs})[0]["run_ids"], ["sc01#1", "sc01#2-3"])
        del self.arc["intent"]
        with self.assertRaisesRegex(ValueError, "three anchors"):
            design.check_generated_design(p, self.plan)
        design.check_review(self.plan, {})  # historical plans

    def test_both_director_and_listening_require_scene_specific_evidence(self):
        checks = dict(scene="sc01", story="信息变化", audibility="尾音", execution="有间隙")
        for rows in ([], [checks]*2, [dict(checks, execution=" ")]):
            with self.assertRaises(ValueError):
                design.check_review(self.plan, dict(performance_checks=rows))
        design.check_review(self.plan, dict(performance_checks=[checks]))
        review = dict(decision="approved", listened_ranges=[{"start":0, "end":3}])
        with self.assertRaisesRegex(ValueError, "outcomes"):
            design.validate_outcomes(self.plan, review, self.run)
        review["scene_outcomes"] = [dict(scene="sc01", fit="pass", evidence="heard the turn")]
        design.validate_outcomes(self.plan, review, self.run)
        review["listened_ranges"][0]["start"] = .3
        with self.assertRaisesRegex(ValueError, "coverage"):
            design.validate_outcomes(self.plan, review, self.run)

    def test_invalid_boundaries_and_intent(self):
        validate_scene(self.scene)
        self.arc["boundaries"] *= 2
        with self.assertRaises(ValueError):
            validate_scene(self.scene)
        del self.arc["boundaries"]
        self.arc["intent"]["avoid"] = "句尾收紧"
        with self.assertRaises(ValueError):
            validate_scene(self.scene)

    def test_direct_edges_never_grant_a_control(self):
        archive = report()["rounds"][2]
        cards = design.scene_cards([], archive)
        self.assertTrue(all(not row["eligible_control"] for row in cards.values()))
        self.assertCountEqual(cards["warmth"]["direct_edges"], ["AC→C","BD→D"])
        self.assertEqual(cards["bad_news"]["status"], "inconclusive")
        self.assertEqual(cards["action"]["status"], "untested")
        self.assertEqual(design.scene_cards(["warn"], archive)["danger"]["eligible_control"], "warn")

    def test_local_negative_evidence_is_deduplicated_and_never_injects_notes(self):
        p = self.project_obj
        review = dict(decision="needs_changes", listened_ranges=[dict(start=0,end=3)],
                      audio={"sha256":"a"*64}, scene_outcomes=[dict(scene="sc01", fit="fail", evidence="PRIVATE")])
        profile = protocol(p, "narrator")
        self.run["config"] = {"compile":{"profile":profile["model"]},"request":profile["request"]}
        for name in ("a", "b"):
            path = p.root / (name+".json")
            write_json(path, review)
            design.record_outcomes(p, self.plan, self.run, review, path)
        self.assertEqual(design.history(p,profile)["reveal"]["plain"]["fail"], 1)
        self.assertFalse(design.history(p,dict(profile,voice="another")))
        with patch("s3_free_benchmark.verified", return_value=[]):
            text = writer_prompt(p, ["narrator"])
        self.assertIn("reveal", text)
        self.assertNotIn("PRIVATE", text)
        review["scene_outcomes"][0]["fit"] = "pass"
        review["audio"]["sha256"] = "b"*64
        positive = p.root / "pass.json"
        write_json(positive, review)
        design.record_outcomes(p, self.plan, self.run, review, positive)
        self.assertEqual(design.history(p,profile)["reveal"]["plain"]["pass"], 1)
        self.assertNotIn("Local examples only", writer_prompt(p, ["narrator"]))
        write_json(path, {})
        with self.assertRaisesRegex(ValueError, "changed"):
            design.history(p,profile)

    def test_intent_plan_binds_director_and_final_human_review_via_cli(self):
        from test_production_quality import ProductionQualityTests
        from pipeline_contract import read_json
        case = ProductionQualityTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        body = read_json(case.root / "input-plan.json")
        self.arc.pop("boundaries")
        body["scenes"][0]["performance"] = self.arc
        write_json(case.root / "input-plan.json", body)
        imported = case.cli("import-plan", "--input", "input-plan.json", "--force")
        digest = imported["metrics"]["plan_sha256"]
        review = dict(schema_version="1.0", reviewer="test", plan_sha256=digest, project_id="harbor-demo",
                      chapter_id="arrival", decision="approved", issues=[])
        command = ("review","--director","--note","fixture","--input","script-review.json")
        write_json(case.root / "script-review.json", review)
        self.assertIn("performance_checks", str(case.cli(*command, status=1)["errors"]))
        review["performance_checks"] = [dict(scene="sc01",story="fixture",audibility="close",execution="pause")]
        write_json(case.root / "script-review.json", review)
        case.cli(*command)
        preview = case.cli("render","--dry-run")
        self.assertEqual(preview["metrics"]["performance_checklist"][0]["plain_reason"], self.arc["delivery_exception"])
        case.run.update(plan_sha256=digest,director_approval=preview["metrics"]["director_approval"])
        write_json(case.directory/"run.json",case.run)
        human = case.review()
        self.assertEqual(human["scene_outcomes"][0]["fit"],"pending")
        result = case.quality_cli("listen-review","--input","listen.json",status=1)
        self.assertIn("scene outcomes",str(result["errors"]))
        human["scene_outcomes"][0].update(fit="pass",evidence="fixture evidence")
        write_json(case.root / "listen.json",human)
        self.assertTrue(case.quality_cli("listen-review","--input","listen.json")["metrics"]["ready"])
