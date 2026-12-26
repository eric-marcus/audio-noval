"""Production approval, limits, interruption and take comparisons on real mixes."""
import io
import json
import shutil
import copy
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import test_pipeline
import test_render_revision
import audiobook
import auto_produce
from pipeline_contract import file_sha256, read_json, validate_schema, write_json
from preproduction import file_ref


class ResumeAndCatalogTests(unittest.TestCase):
    cli = test_pipeline.PipelineTests.cli
    setUp = test_pipeline.PipelineTests.setUp

    def test_interrupt_after_first_chunk_resumes_without_duplicate_call(self):
        body = read_json(self.root / "input-plan.json")
        chunks = []
        for group in ([0], [1, 2]):
            chunk = copy.deepcopy(body)
            chunk["scenes"][0]["segments"] = [body["scenes"][0]["segments"][i] for i in group]
            chunks.append(chunk)
        args = ("generate", "--resume-chunks", "--chunk-chars", "35")
        with patch("preproduction.ask", side_effect=[chunks[0], ValueError("interrupted"), chunks[1]]) as ask:
            first = self.cli(*args, status=1)
            self.assertIn("interrupted", first["errors"][0])
            resumed = self.cli(*args)
            self.assertEqual(ask.call_count, 3)
            self.assertEqual(resumed["metrics"]["reused_chunks"], 1)
            plan = read_json(self.root / resumed["artifacts"]["plan"])
            self.assertEqual([scene["id"] for scene in plan["scenes"]], ["sc01", "sc02"])

    def test_public_catalog_filters_language_and_visibility(self):
        voice = {"_id": "a", "title": "Narrator", "state": "trained", "visibility": "public",
                 "languages": ["en"], "tags": ["calm"]}
        rows = [voice, dict(voice, _id="b", languages=["fr"]), dict(voice, _id="c", visibility="private")]
        stream = io.StringIO()
        with patch("fish_audiobook.http_json", return_value={"items": rows}), redirect_stdout(stream):
            code = audiobook.main(["casting-catalog", "--project", str(self.config)])
        self.assertEqual(code, 0, stream.getvalue())
        receipt = json.loads(stream.getvalue())
        validate_schema(receipt, "result")
        catalog = read_json(self.root / receipt["artifacts"]["catalog"])
        self.assertEqual([v["id"] for v in catalog["voices"]], ["a"])
        self.assertEqual(catalog["voices"][0]["evidence"]["sha256"],
                         file_sha256(self.root / receipt["artifacts"]["evidence"]))


class AutoProductionTests(unittest.TestCase):
    cli = test_pipeline.PipelineTests.cli
    import_plan = test_pipeline.PipelineTests.import_plan

    def setUp(self):
        test_render_revision.RenderRevisionTests.setUp(self)
        from director_fixture import approve_script
        approve_script(self.project, self.chapter)

    def batch(self, *options, **kwargs):
        return self.cli("auto-produce", "--max-syntheses", "4", *options, **kwargs)

    def test_preview_shows_priority_and_changed_input_cannot_spend(self):
        scene = self.base["scenes"][0]
        scene["performance"] = {"beat": "turn", "opening_emotion": "calm", "closing_emotion": "shock",
                                "tension_start": 1, "tension_end": 4, "pivot_segment": 2}
        write_json(self.path, self.base)
        from director_fixture import approve_script
        approve_script(self.project, self.chapter)
        with patch("audiobook.child") as child:
            dry = self.batch()
            self.assertEqual(dry["status"], "dry_run")
            self.assertEqual(dry["metrics"]["preview"][0]["focus"], [{"run_id": "sc01#2", "reason": "turn"}])
            key = dry["metrics"]["batch_sha256"]
            self.batch("--gemini-seconds", "1", "--approved-batch-sha256", key, status=1)
            scene["performance"]["pivot_segment"] = 1
            write_json(self.path, self.base)
            self.batch("--approved-batch-sha256", key, status=1)
            self.batch("--chapter", "arrival", status=1)
            self.batch("--asr-command", '"echo bad"', status=1)
            child.assert_not_called()

    def test_atomic_batch_shared_across_workers_and_restart(self):
        from execution_control import Ledger, Paused, limits
        from pipeline_contract import Project
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        import os
        import time
        project = Project(self.config)
        ledger = Ledger(project)
        contract = {"policy": "fixture"}
        caps = limits(syntheses=1, seconds=5, calls=1, fee=7)
        ledger.approve("test", caps, contract)
        meter = self.root / "supplier.json"
        write_json(meter, {"observed_at":time.time(), "providers":{"gemini":{
                   "authorized":True,"remaining_microusd":100,"max_request_microusd":7}}})
        def attempt(i):
            try:
                return Ledger(project).reserve("art", str(i), str(i), batch="test", amount=5, duration=60)
            except Paused:
                return None
        with patch.dict(os.environ, {"AUDIOBOOK_PROVIDER_FILE":str(meter)}), ThreadPoolExecutor(2) as pool:
            winners = list(filter(None, pool.map(attempt, range(2))))
            self.assertEqual(len(winners), 1)
            ledger.finish(winners[0], status="unknown")
            ledger.reserve("render", "x", "t", batch="test")
            with self.assertRaises(Paused):
                ledger.reserve("render", "y", "t", batch="test")
            Ledger(project).approve("test", caps, contract)
            self.assertEqual(Ledger(project).usage("test"), caps)
            ledger.reconcile(winners[0], "receipt", status="ok", microusd=4)
            self.assertEqual(ledger.usage("test")["microusd"], 4)

    def test_preflight_blocks_unfunded_synthesis(self):
        key = self.cli("auto-produce")["metrics"]["batch_sha256"]
        with patch("audiobook.child") as child:
            result = self.cli("auto-produce", "--approved-batch-sha256", key, status=1)
            self.assertIn("budget", result["errors"][0])
            child.assert_not_called()

    @staticmethod
    def renderer(command, env):
        stream = io.StringIO()
        with patch.object(sys, "argv", command[1:]), redirect_stdout(stream):
            code = test_render_revision.fish.main()
        return subprocess.CompletedProcess(command, code, stream.getvalue(), "")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_repair_selects_only_better_take_and_survives_interruption(self):
        def assess(project, chapter, directory, asr, seconds, reserve):
            if len(seen) == 0:
                seen.append(directory)
                from execution_control import Ledger
                ledger = Ledger(project)
                event = ledger.reserve("art", "arrival", "fixture-clip", amount=2, duration=30)
                ledger.finish(event)
                raise ValueError("interrupted evaluation")
            self.assertEqual(seconds, 3)
            if len(seen) == 1:
                self.assertEqual(directory, seen[0])
                report = {"status": "fail", "issues": [
                    {"run_id": "sc01#2", "code": "silence", "severity": "fail", "retryable": True}]}
            else:
                report = {"status": "pass", "issues": []}
            seen.append(directory)
            out = directory / "evidence.json"
            write_json(out, report)
            return report, file_ref(project, out)

        seen = []
        options = ["--gemini-seconds", "5"]
        key = self.batch(*options)["metrics"]["batch_sha256"]
        options += ["--approved-batch-sha256", key]
        with patch("audiobook.child", side_effect=self.renderer), patch("auto_produce.evaluate", side_effect=assess), \
                patch("fish_audiobook.synthesize", side_effect=[
                    (test_render_revision.tone(n), [1]) for n in (220, 300, 400, 520)]) as synth:
            error = self.batch(*options, status=1)
            self.assertIn("interrupted", error["errors"][0])
            result = self.batch(*options)
            self.assertEqual(synth.call_count, 4)
            self.assertEqual(result["metrics"]["syntheses_reserved"], 4)
            self.assertEqual(result["metrics"]["gemini_seconds_reserved"], 2)
            best = self.root / result["metrics"]["chapters"]["arrival"]["candidate"]
            self.assertEqual(best, seen[-1])
            self.assertEqual([r["take"] for r in read_json(best / "run.json")["runs"]], [1, 2, 1])
            replay = self.batch(*options)
            self.assertEqual(replay["metrics"]["chapters"], result["metrics"]["chapters"])
            self.assertEqual(synth.call_count, 4)
            self.assertEqual(len(seen), 3)
            self.assertFalse((self.path.parent / "versions/current.json").exists())
            (best / "evidence.json").write_text("{}")
            self.batch(*options, status=1)

    def test_machine_decisions_never_repair_locked_or_unassessed_runs(self):
        issues = [{"run_id": "a", "severity": "fail", "retryable": True},
                  {"run_id": "b", "severity": "review", "code": "gemini_budget_exhausted"}]
        self.assertIsNone(auto_produce.repair_target({"issues": issues}, {"a"}, []))

    def test_all_chapters_validated_before_first_call(self):
        with patch("audiobook.child") as child:
            self.batch("--chapter", "missing", "--approved-batch-sha256", "x", status=1)
            child.assert_not_called()
