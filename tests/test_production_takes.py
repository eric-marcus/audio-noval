"""Offline production alternatives, using synthetic tones and local FFmpeg."""
import copy
import shutil
import unittest
import wave
from unittest.mock import patch

import test_auto_produce
import test_render_revision
import auto_produce
import production_takes
from director_fixture import approve_script
from pipeline_contract import read_json, write_json
from preproduction import file_ref


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ProductionTakesTests(unittest.TestCase):
    cli = test_auto_produce.AutoProductionTests.cli
    import_plan = test_auto_produce.AutoProductionTests.import_plan

    def setUp(self):
        fixture = test_render_revision.fixture.PipelineTests
        setup = fixture.setUp

        def repeated_source(case):
            setup(case)
            path = case.root / "sources/arrival.txt"
            path.write_text(path.read_text() * 3)

        with patch.object(fixture, "setUp", new=repeated_source):
            test_render_revision.RenderRevisionTests.setUp(self)
        first = self.base["scenes"][0]
        for position in (2, 3):
            scene = copy.deepcopy(first)
            scene["id"] = f"sc{position:02}"
            self.base["scenes"].append(scene)
        first["performance"] = {"beat": "turn", "opening_emotion": "calm", "closing_emotion": "shock",
                                "tension_start": 1, "tension_end": 4,
                                "review_span": {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3},
                                "delivery_exception": "Use an unmarked pivot for this fixture."}
        self.base["scenes"][1]["performance"] = copy.deepcopy(first["performance"])
        write_json(self.path, self.base)
        approve_script(self.project, self.chapter)

    @staticmethod
    def evaluate(project, chapter, directory, asr, seconds, reserve=None, **options):
        report = {"status": "pass", "technical_status": "technical_candidate", "issues": []}
        path = directory / "fixture-evidence.json"
        write_json(path, report)
        return report, file_ref(project, path)

    def test_blind_packet_and_explicit_selection_resume_without_new_synthesis(self):
        arguments = ("auto-produce", "--max-syntheses", "4", "--extra-take-percent", "15")
        dry = self.cli(*arguments)
        self.assertEqual(dry["metrics"]["max_extra_takes"], 1)
        self.assertEqual(dry["metrics"]["preview"][0]["extra_take_targets"][0]["run_id"], "sc01#2")
        arguments += ("--approved-batch-sha256", dry["metrics"]["batch_sha256"])
        render = auto_produce.render

        def interrupt_after_redo(*args, **kwargs):
            result = render(*args, **kwargs)
            if kwargs.get("redo"):
                raise ValueError("interrupted after alternate dispatch")
            return result

        with patch("audiobook.child", side_effect=test_auto_produce.AutoProductionTests.renderer), \
                patch("auto_produce.evaluate", side_effect=self.evaluate), \
                patch("fish_audiobook.synthesize", side_effect=[
                    (test_render_revision.tone(n), [1]) for n in (220, 300, 400, 520)]) as synth:
            with patch("auto_produce.render", side_effect=interrupt_after_redo):
                interrupted = self.cli(*arguments, status=1)
                self.assertIn("after alternate dispatch", interrupted["errors"][0])
            result = self.cli(*arguments, status=3)
            job = result["metrics"]["chapters"]["arrival"]
            self.assertEqual(set(job["extra_takes"]), {"sc01#2"})
            packet_ref = job["extra_takes"]["sc01#2"]["packet"]
            path = self.root / packet_ref["path"]
            packet = read_json(path)
            self.assertEqual(set(packet["audio"]), {"A", "B"})
            self.assertNotIn("take", packet["audio"]["A"])
            self.assertEqual(read_json(self.root / job["candidate"] / "run.json")["runs"][1]["take"], 1)
            for label in ("A", "B"):
                with wave.open(str(path.with_name(f"{label}.wav")), "rb") as clip:
                    self.assertGreater(clip.getnframes() / clip.getframerate(), 3)
            self.assertNotEqual(packet["audio"]["A"]["sha256"], packet["audio"]["B"]["sha256"])
            self.assertEqual(synth.call_count, 4)
            self.cli(*arguments, status=3)
            progress = read_json(self.root / result["artifacts"]["progress"])
            private = progress["chapters"]["arrival"]["extra_takes"]["sc01#2"]["reveal"]
            choice = next(label for label, row in private.items() if row["take"] == 2)
            decision = {"packet_sha256": packet_ref["sha256"], "choice": choice,
                        "reviewer": "offline listener", "note": "Fixture choice for the pivot."}
            write_json(self.root / "decisions.json", {"decisions": [decision]})
            selected = self.cli(*arguments, "--extra-take-decisions", "decisions.json")
            job = selected["metrics"]["chapters"]["arrival"]
            rows = read_json(self.root / job["candidate"] / "run.json")["runs"]
            self.assertEqual([row["take"] for row in rows], [1, 2, 1, 1, 1, 1, 1, 1, 1])
            self.assertEqual(synth.call_count, 4)
            self.assertFalse((self.path.parent / "versions/current.json").exists())
            self.assertEqual(self.cli(*arguments)["metrics"]["chapters"]["arrival"], job)

    def test_reject_both_remains_unresolved_on_resume(self):
        arguments = ("auto-produce", "--max-syntheses", "4", "--extra-take-percent", "15")
        key = self.cli(*arguments)["metrics"]["batch_sha256"]
        arguments += ("--approved-batch-sha256", key)
        with patch("audiobook.child", side_effect=test_auto_produce.AutoProductionTests.renderer), \
                patch("auto_produce.evaluate", side_effect=self.evaluate), \
                patch("fish_audiobook.synthesize", side_effect=[
                    (test_render_revision.tone(n), [1]) for n in (220, 300, 400, 520)]) as synth:
            initial = self.cli(*arguments, status=3)["metrics"]["chapters"]["arrival"]
            packet = initial["extra_takes"]["sc01#2"]["packet"]
            write_json(self.root / "decisions.json", {"decisions": [{"packet_sha256": packet["sha256"],
                "choice": "reject_both", "reviewer": "offline listener", "note": "Both fail the listening criterion."}]})
            result = self.cli(*arguments, "--extra-take-decisions", "decisions.json", status=3)
            job = result["metrics"]["chapters"]["arrival"]
            self.assertEqual(job["extra_takes"]["sc01#2"]["status"], "rejected_both")
            self.assertEqual(job["candidate"], initial["candidate"])
            self.assertEqual(self.cli(*arguments, status=3)["metrics"]["chapters"]["arrival"], job)
            self.assertEqual(synth.call_count, 4)

    def test_targets_exclude_locked_test_and_noncritical_spans(self):
        runs = [{"id": f"sc01#{i}", "segments": [i]} for i in range(1, 4)]
        self.assertEqual(production_takes.targets(self.base, runs, {"sc01#2"}), [])
        self.base["workflow"] = {"mode": "test"}
        self.assertEqual(production_takes.targets(self.base, runs, set()), [])
        self.base.pop("workflow")
        self.base["scenes"][0]["performance"]["beat"] = "calm"
        self.assertEqual(production_takes.targets(self.base, runs, set()), [])

    def test_budget_successor_cannot_enable_alternatives(self):
        from budget_migration import render

        old = self.cli("auto-produce")
        predecessor = read_json(self.root / old["artifacts"]["contract"])
        target = self.cli("auto-produce", "--extra-take-percent", "15")["metrics"]["batch_sha256"]
        with self.assertRaisesRegex(ValueError, "cannot change the extra take percentage"):
            render(self.project, {}, predecessor, target)
