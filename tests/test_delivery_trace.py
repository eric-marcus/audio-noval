"""Explicit scene delivery accountability through the offline renderer."""
import copy
import unittest
from unittest.mock import patch

import test_pipeline as fixture
from delivery_trace import build
from fish_audiobook import plan_runs
from pipeline_contract import read_json, write_json
from s3_free import MODEL, settings


def performance():
    return {"beat": "turn", "opening_emotion": "caution", "closing_emotion": "resolve",
            "tension_start": 1, "tension_end": 3,
            "review_span": {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3}}


class DeliveryTraceTests(unittest.TestCase):
    def setUp(self):
        self.book = fixture.PipelineTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.cli = self.book.cli
        self.root = self.book.root
        config = read_json(self.book.config)
        config["render"]["config"] = "free.json"
        write_json(self.book.config, config)
        write_json(self.root / "free.json", {"compile": {"profile": MODEL}})
        self.path = self.root / "input-plan.json"
        self.body = read_json(self.path)
        self.scene = self.body["scenes"][0]
        self.scene["performance"] = performance()
        self.pivot = self.scene["segments"][1]
        self.pivot.pop("direction")
        self.pivot["delivery"] = {"action": "resolve", "focus": "home", "effect": "soft"}

    def import_plan(self):
        write_json(self.path, self.body)
        return self.cli("import-plan", "--input", "input-plan.json")

    def test_dry_run_binds_anchor_slices_to_exact_request_and_declared_voice(self):
        imported = self.import_plan()
        self.assertIn("Setup 1 · Pivot 2 · Response 3", (self.root / imported["artifacts"]["review"]).read_text())
        with patch("fish_audiobook.synthesize") as synth:
            result = self.cli("render", "--dry-run")
        synth.assert_not_called()
        self.assertEqual(result["status"], "dry_run")
        requests = read_json(self.root / result["artifacts"]["requests"])
        self.assertEqual(requests["plan_sha256"], imported["metrics"]["plan_sha256"])
        trace, = requests["delivery_trace"]
        self.assertEqual(trace["status"], "compiled")
        runs = {run["id"]: run for run in requests["runs"]}
        for name, number in (("setup", 1), ("pivot", 2), ("response", 3)):
            anchor = trace["anchors"][name]
            start, end = anchor["compiled_range"]["start"], anchor["compiled_range"]["end"]
            payload = runs[anchor["run_id"]]["payload"]
            self.assertEqual(anchor["segment"], number)
            self.assertEqual(payload["text"][start:end], anchor["compiled_text"])
        pivot = trace["anchors"]["pivot"]
        self.assertEqual(pivot["run_id"], "sc01#2")
        self.assertEqual(pivot["compiled_cue"], {"action_prefix": "[steady, quiet resolve] ",
                                                "effect_span": "<soft>home</soft>"})
        locked = read_json(self.root / imported["artifacts"]["plan"])["voices"]["keeper"]["id"]
        self.assertEqual(runs[pivot["run_id"]]["payload"]["reference_id"], locked)
        review = (self.root / result["artifacts"]["delivery_trace_review"]).read_text()
        self.assertIn("Pivot · Segment 2 · Run `sc01#2`", review)
        self.assertIn("[steady, quiet resolve] Welcome <soft>home</soft>,", review)

    def test_missing_pivot_cue_fails_validate_dry_run_and_live_preflight(self):
        imported = self.import_plan()
        path = self.root / imported["artifacts"]["plan"]
        plan = read_json(path)
        segments = plan["scenes"][0]["segments"]
        segments[0]["delivery"] = segments[1].pop("delivery")
        segments[0]["delivery"].pop("focus")
        segments[0]["delivery"].pop("effect")
        segments[1]["direction"] = "With resolve"
        write_json(path, plan)
        with patch("audiobook.child") as child:
            for command, options in (("validate", []), ("render", ["--dry-run"]), ("render", [])):
                with self.subTest(command=command, options=options):
                    errors = self.cli(command, *options, status=1)["errors"]
                    self.assertIn("sc01#2: review_span pivot needs structured delivery", errors[0])
        child.assert_not_called()

    def test_explicit_legacy_exception_has_trace_while_legacy_unmarked_plan_works(self):
        config = read_json(self.book.config)
        config["render"].pop("config")
        write_json(self.book.config, config)
        self.pivot.pop("delivery")
        reason = "Keep the pivot uncued for the neutral calibration take."
        self.scene["performance"]["delivery_exception"] = reason
        self.import_plan()
        result = self.cli("render", "--dry-run")
        requests = read_json(self.root / result["artifacts"]["requests"])
        trace, = requests["delivery_trace"]
        self.assertEqual(trace["status"], "editorial_exception")
        self.assertEqual(trace["delivery_exception"], reason)
        self.assertNotIn("compiled_cue", trace["anchors"]["pivot"])
        self.scene["performance"].pop("review_span")
        self.scene["performance"].pop("delivery_exception")
        self.scene["performance"]["pivot_segment"] = 2
        self.pivot["direction"] = "Warm and unhurried"
        write_json(self.path, self.body)
        self.cli("import-plan", "--input", "input-plan.json", "--force")
        result = self.cli("render", "--dry-run")
        requests = read_json(self.root / result["artifacts"]["requests"])
        self.assertNotIn("delivery_trace", requests)
        self.assertEqual(requests["runs"][1]["payload"]["text"], "<|speaker:0|>[Warm and unhurried] Welcome home")

    def test_review_span_requires_three_distinct_ordered_anchors_and_plain_exception(self):
        for change, message in (
            ({"review_span": {"setup_segment": 1, "pivot_segment": 1, "response_segment": 3}}, "ordered"),
            ({"review_span": {"setup_segment": 1, "pivot_segment": 2, "response_segment": 4}}, "in bounds"),
            ({"pivot_segment": 1}, "disagrees"),
            ({"delivery_exception": "  "}, "plain text"),
        ):
            with self.subTest(change=change):
                self.scene["performance"] = {**performance(), **change}
                write_json(self.path, self.body)
                error = self.cli("import-plan", "--input", "input-plan.json", status=1)["errors"][0]
                self.assertIn(message, error)

    def test_same_speaker_anchor_uses_its_own_compiled_text_even_after_byte_split(self):
        plan = {"language": "en", "scenes": [{"id": "sc01", "performance": performance(), "segments": [
            {"speaker": "keeper", "text": "The harbor was quiet."},
            {"speaker": "keeper", "text": "Welcome home.", "delivery": {"focus": "home", "effect": "soft"}},
            {"speaker": "keeper", "text": "I nodded."},
        ]}]}
        opts = settings({"compile": {"profile": MODEL, "speaker_tag": True, "max_bytes": 64}})[1]
        runs = plan_runs(plan, opts)
        trace, = build(plan, runs, MODEL)
        self.assertEqual([trace["anchors"][anchor]["run_id"] for anchor in ("setup", "pivot", "response")],
                         ["sc01#1-2", "sc01#1-2", "sc01#3"])
        self.assertEqual(trace["anchors"]["pivot"]["compiled_text"], "Welcome <soft>home</soft>.")

        # A valid plan-level directive does not satisfy the contract if the actual
        # request loses its tags in a compiler or payload regression.
        broken = copy.deepcopy(runs)
        broken[0]["compiled"] = broken[0]["compiled"].replace("<soft>", " " * 6).replace("</soft>", " " * 7)
        with self.assertRaisesRegex(ValueError, r"sc01#2: structured delivery effect is missing"):
            build(plan, broken, MODEL)


if __name__ == "__main__":
    unittest.main()
