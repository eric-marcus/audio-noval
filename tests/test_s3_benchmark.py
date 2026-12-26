"""Offline trials and simulated review. No provider calls or real listening claims."""
import io
import unittest
import wave
from unittest.mock import patch

import test_preproduction
from execution_control import Ledger
from pipeline_contract import Project, read_json, write_json
from s3_free_benchmark import verified, writer_prompt


def wav(n):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setparams((1, 2, 44100, 0, "NONE", ""))
        audio.writeframes((500 + n).to_bytes(2, "little") * 20000)
    return stream.getvalue(), [1]


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.book = test_preproduction.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.project = Project(self.book.config)
        self.folder = self.book.root
        self.options = ("--controls", "slow", "--max-requests", "8")
        self.preview = self.cli()
        self.batch = self.preview["metrics"]["approval_sha256"]

    def cli(self, *args, status=0):
        return self.book.cli("tts-benchmark", *self.options, *args, status=status)

    def render(self, identical=False):
        with patch("fish_audiobook.api_key", return_value="fixture"), patch(
                "fish_audiobook.synthesize", side_effect=[wav(0 if identical else i) for i in range(8)]) as synth:
            output = self.cli("--approved-sha256", self.batch)
            self.assertEqual(synth.call_count, 8)
            self.assertEqual({c.args[3] for c in synth.call_args_list}, {"s3-pro-free"})
        self.assertEqual(verified(self.project, "narrator"), [])
        sheet = read_json(self.folder / output["artifacts"]["blind"])
        protocol = read_json(self.folder / output["artifacts"]["protocol"])
        targets = {row["key"] for row in protocol["rows"] if row["control"] == "slow"}
        self.assertEqual(len(targets), 4)
        sheet["reviewer"] = "offline fixture"
        for pair in sheet["pairs"]:
            selected = "A" if any(key in pair["A"]["path"] for key in targets) else "B"
            pair.update(preferred=selected, natural_and_verbatim=True, note="simulation")
        write_json(self.folder / "fixture.json", sheet)
        return sheet

    def test_budget_and_checkpoint_guard(self):
        self.assertEqual(self.preview["status"], "dry_run")
        with patch("fish_audiobook.synthesize") as synth:
            self.cli("--approved-sha256", "wrong", status=1)
            self.cli("--max-requests", "7", "--approved-sha256", self.batch, status=1)
            synth.assert_not_called()
        from fish_audiobook import SceneError
        with patch("fish_audiobook.api_key", return_value="fixture"), patch(
                "fish_audiobook.synthesize", side_effect=[wav(0), SceneError("HTTP 429")]) as synth:
            self.cli("--approved-sha256", self.batch, status=3)
            self.cli("--approved-sha256", self.batch, status=3)
            self.assertEqual(synth.call_count, 2)
            self.assertEqual(Ledger(self.project).usage(self.batch)["syntheses"], 2)

    def test_review_is_per_voice_and_provenance_checked(self):
        sheet = self.render()
        cached = self.cli("--approved-sha256", self.batch)
        self.assertEqual(cached["metrics"]["cache_hits"], 8)
        self.assertEqual(cached["metrics"]["requests"], 0)
        self.assertEqual(Ledger(self.project).usage(self.batch)["syntheses"], 8)
        output = self.cli("--review", "fixture.json")
        self.assertEqual(output["metrics"]["effective"], ["slow"])
        self.assertIn('"slow"', writer_prompt(self.project, ["narrator"]))
        self.assertNotIn('"slow"', writer_prompt(self.project, ["keeper"]))
        sheet["pairs"][0]["preferred"] = "tie"
        write_json(self.folder / "fixture.json", sheet)
        self.cli("--review", "fixture.json")
        self.assertEqual(verified(self.project, "narrator"), [])
        sheet["pairs"][0]["A"]["sha256"] = "0" * 64
        write_json(self.folder / "fixture.json", sheet)
        self.cli("--review", "fixture.json", status=1)
        (self.folder / sheet["pairs"][0]["A"]["path"]).write_bytes(b"changed")
        self.cli(status=1)

    def test_identical_repetitions_cannot_verify_effect(self):
        self.render(identical=True)
        self.assertEqual(self.cli("--review", "fixture.json")["metrics"]["effective"], [])

    def test_withhold_preserves_votes_and_survives_reimport(self):
        sheet = self.render()
        output = self.cli("--review", "fixture.json", "--withhold", "slow")
        self.assertEqual(output["metrics"]["votes"], {"preferred": 4, "plain": 0, "tie": 0, "uncertain": 0})
        self.assertEqual(output["metrics"]["writer_controls"], [])
        self.assertEqual(self.cli("--review", "fixture.json")["metrics"]["withheld"], ["slow"])
        self.cli("--review", "fixture.json", "--withhold", "unknown", status=1)
        sheet["pairs"].reverse()
        write_json(self.folder / "fixture.json", sheet)
        self.cli("--review", "fixture.json", status=1)
        self.assertEqual(verified(self.project, "narrator"), [])

    def test_dialogue_comparison_reuses_plain_and_cannot_publish_cues(self):
        self.options = ("--dialogue-particles", "--max-requests", "8")
        self.cli(status=1)  # English fixture
        config = read_json(self.book.config)
        config["language"] = "zh"
        write_json(self.book.config, config)
        self.project = Project(self.book.config)
        self.cli("--controls", "slow", status=1)
        self.options = ("--controls", "slow", "--max-requests", "8")
        self.batch = self.cli()["metrics"]["approval_sha256"]
        self.render()
        self.cli("--review", "fixture.json")
        self.options = ("--dialogue-particles", "--max-requests", "8")
        preview = self.cli()["metrics"]
        self.assertEqual((preview["missing"], preview["cache_hits"]), (8, 4))
        with patch("fish_audiobook.api_key", return_value="fixture"), patch(
                "fish_audiobook.synthesize", side_effect=[wav(i+10) for i in range(8)]) as synth:
            output = self.cli("--approved-sha256", preview["approval_sha256"])
        self.assertEqual(synth.call_count, 8)
        self.assertTrue(all("[" not in c.args[0] and "<" not in c.args[0] for c in synth.call_args_list))
        sheet = read_json(self.folder / output["artifacts"]["blind"])
        self.assertEqual(len(sheet["pairs"]), 8)
        sheet["reviewer"] = "fixture"
        for row in sheet["pairs"]:
            self.assertNotEqual(row["line"], row["alternative"])
            row.update(preferred="tie", natural_and_verbatim=True, note="simulation")
        write_json(self.folder / "variants.json", sheet)
        result = self.cli("--review", "variants.json")
        self.assertNotIn("capabilities", result["artifacts"])
        self.assertEqual(result["metrics"]["votes"]["tie"], 8)
        self.assertEqual(len(result["metrics"]["dialogue_scores"]["ending"]["by_text"]), 2)
        self.assertEqual(verified(self.project, "narrator"), ["slow"])
        sheet["pairs"][0]["alternative"] += "呀"
        write_json(self.folder / "variants.json", sheet)
        self.cli("--review", "variants.json", status=1)
