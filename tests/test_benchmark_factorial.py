"""Offline protocol and execution tests. The listening page has its own fixtures."""
import unittest
from contextlib import ExitStack
from itertools import product
from unittest.mock import patch

import test_preproduction
import benchmark_factorial as factorial
import fish_audiobook as fish
import s3_free
import s3_free_benchmark as benchmark
from execution_control import Ledger, digest
from pipeline_contract import Project, read_json, write_json
from preproduction import file_ref
from test_s3_benchmark import wav


class FactorialTests(unittest.TestCase):
    def setUp(self):
        self.book = test_preproduction.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        data = read_json(self.book.config)
        data["language"] = "zh"
        write_json(self.book.config, data)
        self.project = Project(self.book.config)
        stack = ExitStack()
        self.addCleanup(stack.close)
        controls = ["fast", "soft", "warn", "urgent"]
        self.allow = stack.enter_context(patch.object(benchmark, "verified", return_value=controls))
        self.review_patch = patch("benchmark_factorial_review.evaluate")
        self.evaluate = self.review_patch.start()
        self.addCleanup(self.review_patch.stop)
        stack.enter_context(patch.object(fish, "api_key", return_value="fixture"))
        self.synth = stack.enter_context(patch.object(fish, "synthesize", side_effect=(wav(i) for i in range(48))))
        self.preview = self.cli("--dry-run")
        self.batch = self.preview["metrics"]["approval_sha256"]
        self.path = self.book.root / self.preview["artifacts"]["protocol"]
        self.contract = read_json(self.path)

    def cli(self, *args, budget=48, status=0):
        return self.book.cli("tts-benchmark", "--dialogue-factorial", "--max-requests", str(budget), *args, status=status)

    def test_fixed_matrix_compilation_and_cache_identity(self):
        self.assertEqual(digest(self.contract), self.batch)
        self.assertEqual(self.preview["status"], "dry_run")
        self.assertEqual(self.preview["metrics"]["missing"], 48)
        self.assertEqual(self.contract["max_requests"], 48)
        profile, rows = self.contract["profile"], self.contract["rows"]
        self.assertEqual(profile["model"], "s3-pro-free")
        self.assertEqual(profile["repeats"], 2)
        self.assertEqual(len(set(r["key"] for r in rows)), 48)
        self.assertEqual([(r["line"], r["take"], r["arm"]) for r in rows], list(product(range(6), (1, 2), "ABCD")))
        for row in rows:
            scene, original, edited, cue, focus = factorial.SCENES[row["line"]]
            text = original if row["arm"] in "AB" else edited
            directed = row["arm"] in "BD"
            self.assertEqual(row["text"], text)
            self.assertEqual(row["control"], cue if directed else None)
            self.assertNotIn(scene, row["compiled"])
            self.assertEqual(row["compiled"], benchmark.compile_case(text, focus, cue) if directed else text)
            key = fish.run_key("s3-pro-free", row["compiled"], profile["voice"], profile["request"], "zh", "s3-pro-free")
            self.assertEqual(row["key"], digest([digest(fish.API_TTS), key, row["take"]]))
        self.assertEqual(rows[1]["compiled"], "快上车，<fast>马上就要开</fast>了。")
        self.assertEqual(rows[19]["compiled"], "[firm warning] 别碰，那里有电呢。")
        self.evaluate.assert_not_called()
        self.synth.assert_not_called()

    def test_guard_modes_and_capabilities(self):
        for flags in (("--controls", "fast"), ("--dialogue-particles",), ("--withhold", "soft"),
                      ("--repeats", "3"), ("--measure",), ("--listen-only",), ("--review", "missing.json")):
            with self.subTest(flags=flags):
                self.cli(*flags, status=1)
        self.cli("--approved-sha256", "wrong", status=1)
        self.cli("--approved-sha256", self.batch, budget=47, status=1)
        for budget in (0, 47):
            sha = self.cli(budget=budget)["metrics"]["approval_sha256"]
            self.assertNotEqual(self.batch, sha)
            self.cli("--approved-sha256", sha, budget=budget, status=1)
        self.cli(budget=49, status=1)
        self.allow.return_value = ["fast", "soft", "warn"]
        result = self.cli("--approved-sha256", self.batch, status=1)
        self.assertIn("urgent", result["errors"][0])
        self.synth.assert_not_called()
        self.evaluate.assert_not_called()
        self.assertFalse((self.project.output / ".execution/ledger.sqlite3").exists())

    def test_script_changes_revalidated_before_approval(self):
        scene, original, edited, cue, focus = factorial.SCENES[0]
        for variant, span in ((edited + "啊", focus), (original, focus), (edited, "了"), (edited, "啦")):
            first = (scene, original, variant, cue, span)
            with patch.object(factorial, "SCENES", (first, *factorial.SCENES[1:])):
                self.cli(status=1)
        with patch.object(factorial, "SCENES", ((scene + "！", original, edited, cue, focus), *factorial.SCENES[1:])):
            self.cli("--approved-sha256", self.batch, status=1)
        self.synth.assert_not_called()

    def test_complete_matrix_then_offline_review(self):
        output = self.cli("--approved-sha256", self.batch)
        self.assertEqual((output["metrics"]["requests"], output["metrics"]["missing"]), (48, 0))
        for call, row in zip(self.synth.call_args_list, self.contract["rows"]):
            self.assertEqual((call.args[0], call.args[3], call.kwargs),
                             (row["compiled"], "s3-pro-free", {"max_attempts": 1}))
        project, folder, batch, trials, review, result = self.evaluate.call_args.args
        self.assertEqual((project.id, folder, batch, review, result),
                         (self.project.id, self.path.parent, self.batch, None, output))
        self.assertEqual(len(trials), 48)
        for trial, row in zip(trials, self.contract["rows"]):
            path = self.project.output / "benchmark/cache" / (row["key"] + ".wav")
            expected = {k: v for k, v in row.items() if k not in ("key", "compiled")}
            self.assertEqual(trial, dict(expected, audio=file_ref(self.project, path)))
        self.synth.reset_mock()
        self.cli("--listen-only")
        self.assertIsNone(self.evaluate.call_args.args[4])
        ballot = {"protocol_sha256": batch, "reviewer": "fixture"}
        write_json(self.book.root / "input.json", ballot)
        replay = self.cli("--review", "input.json")["metrics"]
        self.assertEqual((replay["cache_hits"], replay["requests"]), (48, 0))
        self.assertEqual(self.evaluate.call_args.args[4], ballot)
        self.assertEqual(Ledger(project).usage(batch)["syntheses"], 48)
        (self.book.root / trials[0]["audio"]["path"]).write_bytes(b"changed")
        self.evaluate.reset_mock()
        self.cli("--review", "input.json", status=1)
        self.evaluate.assert_not_called()
        self.synth.assert_not_called()

    def test_cli_round_trip_with_real_offline_scorer(self):
        self.review_patch.stop()
        result = self.cli("--approved-sha256", self.batch)
        sheet = read_json(self.book.root / result["artifacts"]["blind"])
        self.assertEqual(sheet["protocol_sha256"], self.batch)
        self.assertTrue((self.book.root / result["artifacts"]["listening_page"]).is_file())
        sheet["reviewer"] = "offline fixture"
        sheet["pairs"] = [p for p in sheet["pairs"] if p["session"] <= 2]
        for pair in sheet["pairs"]:
            pair["preferred"] = "tie"
            pair["ratings"] = {side: dict(natural="yes", meaning="yes", accurate="yes", fit="yes",
                                          note="fixture", flag=False) for side in ("left", "right")}
        write_json(self.book.root / "ballot.json", sheet)
        scored = self.cli("--review", "ballot.json")
        self.assertEqual(read_json(self.book.root / scored["artifacts"]["review"]), sheet)
        metrics = scored["metrics"]
        self.assertEqual((metrics["review_pairs"], metrics["cache_hits"], metrics["requests"]), (48, 48, 0))
        self.assertEqual(set(metrics["factorial_scores"]), {"AC", "BD", "AB", "CD"})
        for edge in metrics["factorial_scores"].values():
            self.assertEqual(edge["votes"]["tie"], 12)
            self.assertFalse(edge["candidates"])
        self.assertEqual(self.synth.call_count, 48)
        self.assertFalse(list((self.project.output / "benchmark").glob("*.json")))

    def test_unknown_attempt_held_and_explicit_retry_with_partial_cache(self):
        # One cached take leaves room for one manually cleared retry.
        first = self.contract["rows"][0]
        path = self.project.output / "benchmark/cache" / (first["key"] + ".wav")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(wav(100)[0])
        write_json(path.with_suffix(".json"), dict(key=first["key"], audio=file_ref(self.project, path),
                                                  duration=s3_free.check_audio(path.read_bytes())))
        args = ("--approved-sha256", self.batch)
        self.synth.side_effect = [wav(0), fish.SceneError("HTTP 429"), *(wav(i) for i in range(1, 47))]
        initial = self.cli(*args, status=3)["metrics"]
        self.assertEqual((initial["cache_hits"], initial["requests"], initial["missing"]), (1, 2, 46))
        second = self.cli(*args, status=3)["metrics"]
        self.assertEqual((second["cache_hits"], second["requests"], second["missing"]), (2, 0, 46))
        self.evaluate.assert_not_called()
        ledger = Ledger(self.project)
        pending, = ledger.report()["pending_requests"]
        self.assertEqual(pending["status"], "unknown")
        ledger.reconcile(pending["event"], "fixture", status="retry")
        resumed = self.cli(*args)["metrics"]
        self.assertEqual((resumed["cache_hits"], resumed["requests"], resumed["missing"]), (2, 46, 0))
        self.assertEqual(ledger.usage(self.batch)["syntheses"], 48)
        self.assertEqual(self.synth.call_count, 48)
        self.assertEqual(self.synth.call_args_list[1], self.synth.call_args_list[2])
        self.evaluate.assert_called_once()

    def test_legacy_protocol_digests_remain_unchanged(self):
        for flags, controls in ((["--controls", "soft"], ["soft"]),
                                (["--dialogue-particles"], list(benchmark.PARTICLES))):
            profile = benchmark.protocol(self.project, "narrator")
            if "--dialogue-particles" in flags:
                profile.update(variants=benchmark.PARTICLES, controls=controls)
            rows = list(benchmark.matrix(profile, controls, 2))
            contract = dict(project=self.project.id, profile=profile, rows=rows, max_requests=0)
            result = self.book.cli("tts-benchmark", *flags, "--dry-run")
            self.assertEqual(result["metrics"]["approval_sha256"], digest(contract))
        self.synth.assert_not_called()
