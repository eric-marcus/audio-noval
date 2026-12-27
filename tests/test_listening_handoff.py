"""Offline integration checks for the human listening baseline across production prompts."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from context_builder import ContextBuilder
from director_synthesis import prompt as synthesis_prompt
from pipeline_contract import Project, read_json, sha256, write_json
from preproduction import instruction


class ListeningFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "book"
        shutil.copytree(ROOT / "examples/minimal", self.root, ignore=shutil.ignore_patterns("artifacts"))
        self.config = self.root / "project.json"
        self.source = self.root / "sources/arrival.txt"
        self.source.write_text('keeper 说：“要迟到了。”\n尚未揭示的事。\n', encoding="utf-8")
        shutil.copy(ROOT / "config/s3_free.json", self.root / "s3.json")
    def project(self, *, language="zh-CN", strict=True, particles=False):
        data = read_json(self.config)
        data["language"] = language
        data["context_budget"] = {"max_support_chars": 0}
        if particles:
            data["dialogue_particles"] = True
        else:
            data.pop("dialogue_particles", None)
        if strict:
            data["render"]["config"] = "s3.json"
        else:
            data["render"].pop("config", None)
        write_json(self.config, data)
        return Project(self.config)

    @staticmethod
    def verified(project, speaker):
        return ["urgent", "fast"] if speaker == "keeper" else []


class ListeningHandoffTests(ListeningFixture):
    def setUp(self):
        super().setUp()
        self.baseline = ModuleType("listening_baseline")
        self.baseline.writer_guidance = Mock(return_value="Human listening guidance: restraint by default.")
        self.baseline.director_guidance = Mock(return_value="Human director guidance: describe audible intentions.")
        module_patch = patch.dict(sys.modules, {"listening_baseline": self.baseline})
        module_patch.start()
        self.addCleanup(module_patch.stop)

    def test_writer_and_targeted_patch_use_the_same_single_advisory(self):
        project = self.project()
        chapter = project.chapter("arrival")
        with patch("s3_free_benchmark.verified", side_effect=self.verified):
            for mode in ("plan", "patch"):
                text, packet = ContextBuilder(project).prepare(chapter, 1, 1, output_mode=mode)
                self.assertEqual(text.count(self.baseline.writer_guidance.return_value), 1)
                self.baseline.writer_guidance.assert_called_with(
                    {"keeper": {"action": ["urgent"], "effect": ["fast"]}}, particles=False)
                self.assertNotIn("尚未揭示的事", text)
                self.assertTrue(text.endswith('keeper 说：“要迟到了。”\n'))
                self.assertIn("Omit delivery unless verified for this speaker", text)
                self.assertEqual(packet["prompt_sha256"], sha256(text.encode()))
                if mode == "patch":
                    self.assertIn("preserve all other segments", text)
        self.assertEqual(self.baseline.writer_guidance.call_count, 2)

    def test_no_voice_permissions_or_particle_authority_added(self):
        project = self.project(particles=True)
        config_before = self.config.read_bytes()
        with patch("s3_free_benchmark.verified", return_value=[]):
            text, _ = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 1)
        self.baseline.writer_guidance.assert_called_once_with({}, particles=True)
        self.assertIn("Allowed delivery by speaker: {}", text)
        self.assertIn("particle", text)
        self.assertEqual(self.config.read_bytes(), config_before)
        self.assertTrue(project.data["dialogue_particles"])

    def test_budget_counts_new_guidance_as_required_not_silently_removed(self):
        project = self.project()
        chapter = project.chapter("arrival")
        with patch("s3_free_benchmark.verified", return_value=[]):
            text, packet = ContextBuilder(project).prepare(chapter, 1, 1)
            self.assertIn(self.baseline.writer_guidance.return_value, text)
            self.assertEqual(packet["metrics"]["prompt_chars"], len(text))
            project.data["context_budget"]["max_prompt_chars"] = len(text) - 1
            with self.assertRaisesRegex(ValueError, "max_prompt_chars"):
                ContextBuilder(project).prepare(chapter, 1, 1)

    def test_director_chapter_and_final_synthesis_only(self):
        project = self.project()
        self.assertIn(self.baseline.director_guidance.return_value, instruction(project, chapter=True))
        self.assertNotIn(self.baseline.director_guidance.return_value, instruction(project, chapter=False))
        final = synthesis_prompt(project, [], [], events={"count": 1, "events": []})
        self.assertIn(self.baseline.director_guidance.return_value, final)
        self.assertIn("event_chain overview is the PRIMARY narrative structure", final)
        self.assertNotIn(self.baseline.director_guidance.return_value, synthesis_prompt(project, []))

    def test_legacy_and_non_chinese_paths_unchanged(self):
        for project in (self.project(strict=False), self.project(language="en")):
            with patch("s3_free_benchmark.verified", return_value=[]):
                text, _ = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 1)
            self.assertNotIn(self.baseline.writer_guidance.return_value, text)
            self.assertNotIn(self.baseline.director_guidance.return_value, instruction(project, chapter=True))
            self.assertNotIn(self.baseline.director_guidance.return_value, synthesis_prompt(project, [], []))
        self.baseline.writer_guidance.assert_not_called()
        self.baseline.director_guidance.assert_not_called()

    def test_analysis_does_not_require_a_usable_render_config(self):
        project = self.project()
        (self.root / "s3.json").unlink()
        self.assertNotIn(self.baseline.director_guidance.return_value, instruction(project, chapter=True))
        self.assertNotIn(self.baseline.director_guidance.return_value, synthesis_prompt(project, [], []))
        self.baseline.director_guidance.assert_not_called()


class ActualListeningHandoffTests(ListeningFixture):
    def test_actual_baseline_reaches_production_without_leaking_trial_dialogue(self):
        from listening_baseline import director_guidance, writer_guidance
        from s3_free_benchmark import SCRIPTS
        project = self.project()
        chapter = project.chapter("arrival")
        allowed = {"keeper": {"action": ["urgent"], "effect": ["fast"]}}
        guidance = writer_guidance(allowed, particles=False)
        with patch("s3_free_benchmark.verified", side_effect=self.verified):
            for mode in ("plan", "patch"):
                text, packet = ContextBuilder(project).prepare(chapter, 1, 1, output_mode=mode)
                self.assertEqual(text.count(guidance), 1)
                self.assertEqual(text.count("Human listening baseline"), 1)
                self.assertIn("Allowed delivery by speaker: " + '{"keeper": {"action": ["urgent"], "effect": ["fast"]}}', text)
                self.assertIn("urgent", guidance)
                self.assertIn("fast", guidance)
                for original, _focus in SCRIPTS["zh"]:
                    self.assertNotIn(original, text)
                self.assertNotIn("尚未揭示的事", text)
                self.assertLessEqual(packet["metrics"]["prompt_chars"], 12000)
        chapter_prompt = instruction(project, chapter=True)
        self.assertIn(director_guidance(), chapter_prompt)
        self.assertIn(director_guidance(), synthesis_prompt(project, [], []))
        self.assertNotIn("Human listening baseline", synthesis_prompt(project, []))


if __name__ == "__main__":
    unittest.main()
