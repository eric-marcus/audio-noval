"""Offline regressions for the prior listening evidence in actual review paths."""
import json
import shutil
import unittest

import test_listening_evidence as comparison_fixture
import chapter_comparison
import machine_quality
from pipeline_contract import read_json, write_json
from scene_direction import MAX_FOCUS_RUNS, focus_runs


def render_info():
    return {"provider": "fish", "model": "s3-pro-free",
            "config": {"compile": {"profile": "s3-pro-free"}}}


def segments():
    return [{"speaker": "narrator", "text": "夜色沉了。"},
            {"speaker": "keeper", "text": "快走！", "delivery": {"action": "urgent"}},
            {"speaker": "keeper", "text": "再等等嘛。", "particle":
             {"line": 3, "original": "再等等。", "reason": "亲近"}}]


class ListeningFocusTests(unittest.TestCase):
    def test_strict_control_or_particle_selects_its_actual_run(self):
        for selected, edit in [(2, {"delivery": {"action": "urgent"}}),
                               (2, {"delivery": {"action": "warn"}}),
                               (2, {"delivery": {"focus": "快", "effect": "fast"}}),
                               (2, {"delivery": {"focus": "快", "effect": "soft"}}),
                               (3, {"particle": {"line": 3, "original": "再等等。", "reason": "亲近"}})]:
            with self.subTest(edit=edit):
                scene = {"id": "sc01", "segments": [
                    {k: v for k, v in s.items() if k not in ("delivery", "particle")}
                    for s in segments()]}
                scene["segments"][selected - 1].update(edit)
                # A calm scene's old pivot points to the narrator. An artistic
                # fallback should target the actual edited or controlled line.
                scene["performance"] = {"beat": "calm", "opening_emotion": "calm",
                                        "closing_emotion": "calm", "pivot_segment": 1}
                plan = {"language": "zh", "scenes": [scene]}
                runs = [{"id": f"sc01#{i}", "segments": [i]} for i in (1, 2, 3)]
                expected = [{"run_id": f"sc01#{selected}", "reason": "listening_sensitive"}]
                self.assertEqual(focus_runs(plan, {"runs": runs}), expected)  # preflight
                self.assertEqual(focus_runs(plan, {**render_info(), "runs": runs}), expected)

    def test_plain_other_language_and_failed_sensitive_take_not_selected(self):
        scene = {"id": "sc01", "segments": [
            {"speaker": "narrator", "text": "安静的旁白"},
            {"speaker": "keeper", "text": "没事"}]}
        runs = [{"id": f"sc01#{i}", "segments": [i]} for i in (1, 2)]
        plan = {"language": "zh", "scenes": [scene]}
        self.assertEqual(focus_runs(plan, {"runs": runs}), [])
        scene["segments"][1]["delivery"] = {"action": "unknown"}
        self.assertEqual(focus_runs(plan, {"runs": runs}), [])
        scene["segments"][1]["delivery"] = {"action": "warn"}
        self.assertEqual(focus_runs({**plan, "language": "en"}, {"runs": runs}), [])
        runs[1]["rework_status"] = "failed"
        self.assertEqual(focus_runs(plan, {"runs": runs}), [])

    def test_new_fallback_does_not_displace_existing_priority_or_exceed_cap(self):
        scenes = [{"id": f"sc{i:02}", "segments": [
            {"speaker": "keeper", "text": "快走！", "delivery": {"action": "urgent"}}]}
            for i in range(MAX_FOCUS_RUNS + 2)]
        runs = [{"id": scene["id"] + "#1", "segments": [1]} for scene in scenes]
        span = {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3}
        scenes[-1].update(segments=[{}, {}, {}],
                          performance={"opening_emotion": "relief", "closing_emotion": "relief",
                                       "review_span": span})
        runs[-1]["segments"] = [1, 2, 3]
        found = focus_runs({"language": "zh", "scenes": scenes}, {"runs": runs})
        self.assertEqual(len(found), MAX_FOCUS_RUNS)
        self.assertEqual(found[0], {"scene_id": scenes[-1]["id"], "review_span": span,
                                   "reason": "review_span", "run_ids": [runs[-1]["id"]]})
        self.assertEqual(found[1]["reason"], "listening_sensitive")


class ListeningPromptTests(unittest.TestCase):
    def test_blind_criteria_share_human_baseline_without_new_form_fields(self):
        from production_quality import CRITERIA
        plain = chapter_comparison.comparison_criteria({"language": "en"}, render_info())
        self.assertEqual(plain, CRITERIA)
        calibrated = chapter_comparison.comparison_criteria({"language": "zh"}, render_info())
        # Same criterion keys/form and neutral instructions for both versions.
        self.assertEqual(set(calibrated), set(CRITERIA))
        from listening_baseline import review_guidance
        self.assertIn(review_guidance(), calibrated["acting"])
        self.assertNotIn("candidate", calibrated["acting"])
        self.assertNotIn("baseline wins", calibrated["acting"])
        self.assertNotIn(review_guidance(), CRITERIA["acting"])

    def test_render_bound_rubric_in_target_and_span_prompts(self):
        plan = {"language": "zh-CN", "scenes": [{"id": "sc01", "segments": segments()}]}
        rows = [{"id": "sc01#1", "scene": "sc01", "start": 0, "duration": 1,
                 "speaker": "narrator", "script": segments()[:1], "segments": [1],
                 "source_range": {"start_line": 1, "end_line": 1}},
                {"id": "sc01#2-3", "scene": "sc01", "start": 1, "duration": 2,
                 "speaker": "keeper", "script": segments()[1:], "segments": [2, 3],
                 "source_range": {"start_line": 2, "end_line": 3}}]
        strict = render_info()
        prompt = machine_quality._gemini_prompt(plan, strict, rows, 1, "listening_sensitive", 0, 3)
        label = "Human listening baseline (guidance, not proof)"
        self.assertIn(label, prompt)
        from listening_baseline import review_guidance
        self.assertIn(review_guidance(comparison=False).strip(), prompt)
        self.assertNotIn("Human listening baseline", machine_quality._gemini_prompt(
            {**plan, "language": "en"}, strict, rows, 1, "listening_sensitive", 0, 3))
        for bad in ({**strict, "provider": "other"}, {**strict, "model": "s3"},
                    {**strict, "config": {"compile": {"profile": "legacy"}}}):
            self.assertNotIn(label, machine_quality._gemini_prompt(
                plan, bad, rows, 1, "listening_sensitive", 0, 3))
        payload = json.loads(prompt.rsplit("\n", 1)[-1])
        self.assertEqual(payload["target_run"], "sc01#2-3")
        self.assertTrue(payload["runs"][1]["script"][1]["script_particle_edit"])
        self.assertNotIn("original", payload["runs"][1]["script"][1])
        self.assertIn("no alternate recording", prompt)
        item = {"start": 0, "reason": "turn",
                "review_span": {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3},
                "anchor_runs": {"setup_segment": "sc01#1", "pivot_segment": "sc01#2-3",
                                "response_segment": "sc01#2-3"},
                "run_ids": ["sc01#1", "sc01#2-3"]}
        self.assertIn(label, machine_quality._window_prompt(plan, rows, item, 3, run=strict))
        self.assertNotIn(label, machine_quality._window_prompt(plan, rows, item, 3))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ListeningComparisonTests(unittest.TestCase):
    def test_new_or_persistent_naturalness_and_fatigue_defects_never_expand_pilot(self):
        fixture = comparison_fixture.ComparisonTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        result = fixture.compare("--asr-command", json.dumps(fixture.fixture.command()))
        mapping = read_json(fixture.root / result["artifacts"]["mapping"])["mapping"]
        form = read_json(fixture.root / result["artifacts"]["template"])
        baseline = next(k for k, v in mapping.items() if v == "baseline")
        candidate = next(k for k, v in mapping.items() if v == "candidate")
        form.update(reviewer="fixture", preference=candidate, reason="fixture")
        for version in form["versions"].values():
            version.update(decision="approved", effort_seconds=4, listened_ranges=[{"start": 0, "end": 3}])
            for check in version["checks"].values():
                check.update(status="pass", note="fixture", evidence=[{"start": 1, "end": 2}])
            for observation in version["observations"].values():
                observation.update(start=1, end=2, note="fixture", problem=False)

        def score():
            write_json(fixture.root / "ballot.json", form)
            return fixture.compare("--review", "ballot.json")["metrics"]["recommendation"]

        self.assertEqual(score(), "expand_pilot")
        for axis in ("naturalness", "fatigue"):
            with self.subTest(axis=axis):
                form["versions"][candidate]["observations"][axis]["problem"] = True
                self.assertEqual(score(), "rework")
                form["versions"][baseline]["observations"][axis]["problem"] = True
                self.assertEqual(score(), "insufficient_evidence")
                form["versions"][candidate]["observations"][axis]["problem"] = False
                self.assertEqual(score(), "expand_pilot")
                form["versions"][baseline]["observations"][axis]["problem"] = False


if __name__ == "__main__":
    unittest.main()
