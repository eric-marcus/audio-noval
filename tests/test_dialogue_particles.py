"""Optional spoken dialogue edits, with no provider or model access."""
import json
import unittest
from unittest.mock import patch

import test_pipeline
import local_asr
from context_builder import ContextBuilder
from fish_audiobook import load_config, plan_runs, repeated_beyond_source
from pipeline_contract import Project, read_json, write_json
from preproduction import signature

FIRST = "先别开门，外面还有人在等。"
SECOND = "你再听一遍，这次千万别弄错了。"


def spoken(text, original=FIRST, line=2):
    return {"speaker": "keeper", "text": text, "particle": {
        "line": line, "original": original, "reason": "熟人间轻松提醒"}}


class DialogueParticlesTests(unittest.TestCase):
    def setUp(self):
        book = test_pipeline.PipelineTests()
        book.setUp()
        self.addCleanup(book.doCleanups)
        self.root, self.config, self.cli = book.root, book.config, book.cli
        self.data = read_json(self.config)
        self.data.update(language="zh-CN", dialogue_particles=True, rules=[])
        self.data["render"]["config"] = "s3.json"
        write_json(self.root / "s3.json", {"compile": {"profile": "s3-pro-free"}})
        write_json(self.config, self.data)
        self.source = self.root / "sources/arrival.txt"
        self.source.write_text(f"门响了。\n“{FIRST}”\n“{SECOND}”")
        self.first = spoken("先别开门，呃，外面还有人在等。")
        self.second = spoken("你再听一遍，这次千万别弄错啦。", SECOND, 3)

    def body(self, *segments):
        return {"title": "门", "scenes": [{"id": "sc01", "segments": list(segments)}]}

    def publish(self, *segments, status=0):
        write_json(self.root / "input-plan.json", self.body(*segments))
        return self.cli("import-plan", "--input", "input-plan.json", status=status)

    def test_default_off_chinese_only_and_signature(self):
        enabled = signature(Project(self.config))
        del self.data["dialogue_particles"]
        write_json(self.config, self.data)
        self.assertNotEqual(enabled, signature(Project(self.config)))
        self.publish(self.first, status=1)
        self.data.update(language="en", dialogue_particles=True)
        write_json(self.config, self.data)
        self.cli("inspect", status=1)

    def test_generate_render_review_and_asr_share_the_spoken_text(self):
        body = self.body({"speaker": "narrator", "text": "门响了。"}, self.first, self.second)
        with patch("model_client.call_with_retries", return_value=json.dumps(body)) as model:
            result = self.cli("generate")
        prompt = model.call_args.args[0]
        self.assertIn("speaker,text,particle?,delivery?", prompt)
        self.assertNotIn("Do not add spoken words", prompt)
        review = (self.root / result["artifacts"]["review"]).read_text()
        for value in ("sc01#2", "L2", FIRST, self.first["text"], "熟人间轻松提醒"):
            self.assertIn(value, review)
        plan = read_json(self.root / result["artifacts"]["plan"])
        rows = plan_runs(plan, load_config(self.root / "s3.json")[0]["compile"])
        self.assertEqual(rows[1]["compiled"], self.first["text"] + "\n" + self.second["text"])
        self.assertTrue(local_asr.align(self.first["text"], FIRST)["changes"])
        self.assertFalse(local_asr.align(self.first["text"], self.first["text"])["changes"])
        self.cli("render", "--dry-run")

    def test_evidence_required_and_must_match_the_exact_window(self):
        for invalid in [
            {"speaker": "keeper", "text": self.first["text"]},
            {**self.first, "speaker": "narrator"},
            {**self.first, "particle": {**self.first["particle"], "reason": " "}},
            spoken(self.first["text"], FIRST, 1),
            spoken(self.first["text"], SECOND, 3),
        ]:
            with self.subTest(invalid=invalid):
                self.publish(invalid, status=1)
        body = self.body(self.first)
        body["scenes"][0]["source_range"] = {"start_line": 3, "end_line": 3}
        write_json(self.root / "input-plan.json", body)
        self.cli("import-plan", "--input", "input-plan.json", status=1)

    def test_no_midword_or_multiple_edits_even_across_segment_splits(self):
        for invalid in [
            spoken("先别开啊门，外面还有人在等。"),
            spoken("嗯，先别开门，外面还有人在等呢。"),
            spoken("先别开门，因为外面还有人在等。"),
            spoken("先别开门，外面还有人在等。哦"),
            spoken("你再听一遍，嗯，这次千万别弄错啦。", SECOND, 3),
            spoken("啊，门", "门"),
            spoken("开呀", "开"),
        ]:
            with self.subTest(invalid=invalid):
                self.publish(invalid, status=1)

    def test_allowed_edits_consume_each_occurrence_once(self):
        other = spoken("先别开门，外面还有人在等呢。")
        self.assertTrue(repeated_beyond_source(self.body(self.first, other), self.source.read_text()))
        self.publish(self.first, other, status=1)
        self.publish({"speaker": "keeper", "text": FIRST}, self.first, status=1)
        self.source.write_text(f"门响了。\n“{FIRST}”“{FIRST}”\n“{SECOND}”")
        self.publish(self.first, other, spoken("你再听一遍，嗯，这次千万别弄错了。", SECOND, 3))

    def test_narration_cannot_be_rewritten_or_disguised_as_character_dialogue(self):
        self.publish({"speaker": "narrator", "text": "门响了！"}, self.first, status=1)
        self.publish(spoken("门响啦。", "门响了。", 1), status=1)
        self.source.write_text(f"“谁？”门响了。“{FIRST}”")
        self.publish(spoken("门响啦。", "门响了。", 1), status=1)
        self.publish(spoken("嗯，先别开门，外面还有人在等。", FIRST, 1))

    def test_patches_keep_original_and_require_fresh_sha(self):
        output = self.publish(self.first)
        old = output["metrics"]["plan_sha256"]
        op = {"at": "sc01#1", "anchor": self.first["text"], "changes": {"particle": None, "text": SECOND}}
        patch_doc = {"base_plan_sha256": old, "allowed": ["sc01#1"], "edits": [op]}
        write_json(self.root / "patch.json", patch_doc)
        self.cli("patch-plan", "--input", "patch.json", status=1)
        op["changes"]["text"] = FIRST
        write_json(self.root / "patch.json", patch_doc)
        updated = self.cli("patch-plan", "--input", "patch.json", "--apply")
        self.assertNotEqual(updated["metrics"]["plan_sha256"], old)
        self.cli("patch-plan", "--input", "patch.json", status=1)
        self.cli("render", "--approved-sha256", old, status=1)

    def test_particle_instruction_counts_towards_prompt_budget(self):
        project = Project(self.config)
        project.data["context_budget"] = {"max_support_chars": 0}
        chapter = project.chapter("arrival")
        prompt, packet = ContextBuilder(project).prepare(chapter, 2, 3)
        self.assertEqual(packet["metrics"]["prompt_chars"], len(prompt))
        project.data["context_budget"]["max_prompt_chars"] = len(prompt) - 1
        with self.assertRaisesRegex(ValueError, "max_prompt_chars"):
            ContextBuilder(project).prepare(chapter, 2, 3)
