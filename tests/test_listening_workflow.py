"""Production entry-point regression tests; no synthesis or model calls."""
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from test_pipeline import ROOT
import audiobook
from pipeline_contract import Project, read_json, validate_schema, write_json
from fish_audiobook import load_config


class ListeningWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def cli(self, *args, status=0):
        out = io.StringIO()
        with redirect_stdout(out):
            code = audiobook.main(list(map(str, args)))
        self.assertEqual(code, status, out.getvalue())
        result = json.loads(out.getvalue())
        validate_schema(result, "result")
        return result

    def test_baseline_is_read_only_and_no_project_or_api_needed(self):
        with patch("fish_audiobook.synthesize") as synth:
            result = self.cli("listening-baseline")
        synth.assert_not_called()
        self.assertIsNone(result["project_id"])
        self.assertEqual(result["metrics"]["requests"], 0)
        self.assertTrue(result["metrics"]["baseline"])

    def test_new_chinese_book_uses_explicit_strict_profile_but_existing_book_unchanged(self):
        new = self.root / "new"
        self.cli("init", new, "--id", "test-book", "--title", "新书", "--language", "zh")
        project = Project(new / "project.json")
        config = new / project.data["render"]["config"]
        self.assertEqual(load_config(config)[0]["compile"]["profile"], "s3-pro-free")
        self.assertFalse(project.data.get("dialogue_particles", False))
        self.assertFalse(any("Use direction only" in line for line in project.data["rules"]))
        old = self.root / "old"
        shutil.copytree(ROOT / "examples/minimal", old, ignore=shutil.ignore_patterns("artifacts"))
        before = (old/"project.json").read_bytes()
        self.cli("inspect", "--project", old/"project.json")
        self.assertEqual((old/"project.json").read_bytes(), before)
        en = self.root / "en"
        self.cli("init", en, "--id", "en-book", "--title", "English", "--language", "en")
        self.assertNotIn("config", Project(en/"project.json").data["render"])

    def test_preflight_keeps_manual_override_visible_without_rewriting_request(self):
        book = self.root / "book"
        shutil.copytree(ROOT / "examples/minimal", book, ignore=shutil.ignore_patterns("artifacts"))
        config = book / "project.json"
        project = read_json(config)
        project["language"] = "zh"
        project["render"]["config"] = "s3.json"
        write_json(config, project)
        write_json(book/"s3.json", {"compile":{"profile":"s3-pro-free"}})
        (book/"sources/arrival.txt").write_text("天色昏暗。\n“快走！”\n夜风起。\n")
        body = read_json(book/"input-plan.json")
        body["language"] = "zh"
        segs = body["scenes"][0]["segments"]
        self.assertEqual(len(segs), 3)
        for seg, phrase in zip(segs, ["天色昏暗。", "快走！", "夜风起。"]):
            seg.pop("direction", None)
            seg["text"] = phrase
        segs[1]["delivery"] = {"action": "urgent"}
        write_json(book/"manual.json", body)
        self.cli("import-plan", "--project", config, "--chapter", "arrival", "--input", "manual.json")
        with patch("fish_audiobook.synthesize") as synth:
            result = self.cli("render", "--project", config, "--chapter", "arrival", "--dry-run")
        synth.assert_not_called()
        audit = result["metrics"]["listening_alignment"]
        self.assertEqual(audit["plain_segments"], 2)
        self.assertEqual(audit["controlled_segments"], 1)
        self.assertEqual(audit["unverified_manual_cues"][0]["at"], "sc01#2")
        self.assertEqual(audit["unverified_manual_cues"][0]["control"], "urgent")
        request = read_json(book/result["artifacts"]["requests"])
        self.assertTrue(any("[urgent]" in run["payload"]["text"] or "快走" in run["payload"]["text"] for run in request["runs"]))
        self.assertEqual(result["metrics"]["to_synthesize"], 3)
        import wave
        with patch("s3_free_benchmark.verified", side_effect=wave.Error("damaged local evidence")):
            preserved = self.cli("render", "--project", config, "--chapter", "arrival", "--dry-run")
        self.assertEqual(preserved["metrics"]["listening_alignment"]["evidence_unavailable_speakers"], ["keeper"])
        self.assertEqual(preserved["metrics"]["to_synthesize"], 3)
        generated = self.cli("generate", "--project", config, "--chapter", "arrival", "--dry-run", "--force")
        prompt = next((book/generated["artifacts"]["prompts"]).glob("*.txt")).read_text()
        self.assertNotIn("Use optional short delivery cues", prompt)
        self.assertIn("No direction, intensity", prompt)

    def test_generated_particle_does_not_stack_existing_hesitation(self):
        from test_dialogue_particles import DialogueParticlesTests, spoken
        fixture = DialogueParticlesTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        old = "我想，呃，还是明天再说吧。"
        edited = "我想，哦，呃，还是明天再说吧。"
        fixture.source.write_text(f"门响了。\n“{old}”")
        segment = spoken(edited, old)
        body = fixture.body({"speaker":"narrator","text":"门响了。"}, segment)
        with patch("model_client.call_with_retries", return_value=json.dumps(body)):
            result = fixture.cli("generate", status=1)
        self.assertIn("stacked hesitation", result["errors"][0])
        # Imported, explicitly editorial text remains possible and is surfaced
        # for listening review, rather than silently altering its source.
        fixture.publish({"speaker":"narrator","text":"门响了。"}, segment)
        result = fixture.cli("render", "--dry-run")
        self.assertEqual(result["metrics"]["listening_alignment"]["stacked_particle_review"], ["sc01#2"])

    def test_targeted_worker_rework_rejects_new_stacked_particle_but_manual_override_survives(self):
        from test_dialogue_particles import DialogueParticlesTests, spoken
        from plan_rework import apply
        fixture = DialogueParticlesTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        old = "我想，呃，还是明天再说吧。"
        edited = "我想，呃，嗯，还是明天再说吧。"
        fixture.source.write_text(f"门响了。\n“{old}”")
        imported = fixture.publish({"speaker":"narrator","text":"门响了。"}, {"speaker":"keeper","text":old})
        project = Project(fixture.config)
        chapter = project.chapter("arrival")
        plan = read_json(project.plan_path(chapter))
        base_sha = imported["metrics"]["plan_sha256"]
        payload = {"base_plan_sha256":base_sha, "allowed":["sc01#2"],
                   "edits":[{"at":"sc01#2", "anchor":old,
                             "changes":{"text":edited,"particle":spoken(edited,old)["particle"]}}]}
        with self.assertRaisesRegex(ValueError,"stacked hesitation"):
            apply(project,chapter,plan,base_sha,payload,allowed=["sc01#2"])
        updated, impact = apply(project,chapter,plan,base_sha,payload)
        self.assertEqual(updated["scenes"][0]["segments"][1]["text"],edited)
        self.assertEqual(impact["edited_segments"],["sc01#2"])
