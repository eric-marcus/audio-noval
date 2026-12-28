import unittest
from unittest.mock import patch

import test_auto_produce as auto
from context_builder import compact
from direction_trial import compare, reduced
from pipeline_contract import file_sha256, write_json


class Trial(unittest.TestCase):
    def test_remove_only_optional_performance(self):
        for factor, kind, field in (("E","event_context","goals"), ("C","scene_direction","play"),
                                    ("R","performance_memory","carry")):
            row = dict(kind=kind, chapter_id="past", speaker="actor", avoid="keep", **{field:"optional"})
            prompt = "SUPPORT\n" + compact([row]) + "\nSOURCE"
            result = reduced(prompt, [row], factor, "current")
            self.assertNotIn("optional", result)
            self.assertIn("keep", result)
            self.assertIn("actor", result)
            with self.assertRaises(ValueError):
                reduced(prompt, [row], "R" if factor != "R" else "E", "current")

    def test_approved_identical_runs_stop_before_spending(self):
        case = auto.AutoProductionTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        spec = dict(factor="C", chapter="arrival", max_redos=1)
        for label in ("full", "reduced"):
            row = dict(kind="scene_direction", speaker="keeper", line=2)
            if label == "full":
                row.update(play="gently")
            path = case.root / (label + ".txt")
            path.write_text("SUPPORT\n" + compact([row]) + "\nSOURCE")
            write_json(path.with_suffix(".context.json"),
                       dict(support=[row], project_id=case.project.id, chapter_id="arrival",
                            prompt_sha256=file_sha256(path), source=case.base["source"]))
            spec[label] = dict(project="project.json", prompt=path.name)
        with patch("audiobook.child") as send:
            report = compare(spec, case.root)
            self.assertEqual(report["next"], "stop_at_script")
            self.assertEqual(report["max_new_runs"], 0)
            self.assertIsNone(report["estimated_ceiling_microusd"])
            self.assertNotIn("gently", str(report))
            send.assert_not_called()

    def test_isolation_budget_and_timing(self):
        support = [{"kind":"event_context","goals":["go"],"so_far":"known"}]
        prompt = "SUPPORT\n" + compact(support) + "\nSOURCE"
        a = dict(support=support, prompt=prompt, script="a", approval="a", controls="c", requests=["1"],
                 assembly=[1], missing=1, characters=10)
        b = dict(a, script="b", prompt=reduced(prompt, support, "E", "c"))
        spec = dict(chapter="c", factor="E", max_redos=1, max_microusd_per_run=15, quote_reference="test")
        for update, decision, cost in (({}, "stop_at_compiler", 0), (dict(assembly=[2]), "local_remix_only", 0),
                                       (dict(requests=["2"]), "review_budget", 60)):
            with patch("direction_trial.side", side_effect=[a, b | update]):
                result = compare(spec, None)
                self.assertEqual(result["next"], decision)
                self.assertEqual(result["estimated_ceiling_microusd"], cost)
        for change in (dict(controls="other"), dict(prompt="other")):
            with patch("direction_trial.side", side_effect=[a, b | change]), self.assertRaises(ValueError):
                compare(spec, None)
