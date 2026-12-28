import fcntl
import os
import shutil
import unittest
from unittest.mock import patch

import test_auto_produce as auto
import test_preproduction
import test_reconcile
from director_fixture import approve_script
from execution_control import Ledger
from pipeline_contract import file_sha256, read_json, write_json
from preproduction import file_ref

ASR = ("--asr-command", '["offline-local-asr"]')


class Preparation(unittest.TestCase):
    def setUp(self):
        self.fixture = test_reconcile.Ordered()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.book = self.fixture.book

    def test_read_only_split_and_chunk_preview(self):
        path = self.book.root / "full.txt"
        path.write_text("第一章\n开场。\n第二章 作者感言\n感谢。\n第三章 尾声\n结束。")
        old = set(self.book.root.rglob("*"))
        m = self.book.cli("run-chapter", "--source", "full.txt")["metrics"]
        self.assertTrue(m["lossless"])
        self.assertEqual(m["source_counts"]["author_note"], 1)
        self.assertEqual(m["next"], "review_source")
        m = self.book.cli("run-chapter", "--chapter", "arrival", "--chunk-chars", "35")["metrics"]
        self.assertGreater(len(m["steps"]["arrival"]["windows"]), 1)
        self.assertEqual(old, set(self.book.root.rglob("*")))
        result = self.book.cli("run-chapter", "--chapter", "arrival", "--action", "prepare",
                               "--chunk-chars", "35", status=3)
        refs = result["metrics"]["steps"]["arrival"]["evidence"]["draft_windows"]
        self.assertEqual("".join(read_json(self.book.root / ref["path"])["window"]["text"] for ref in refs),
                         (self.book.root / "sources/arrival.txt").read_text())

    def test_prefix_blocks_order_but_preserves_source(self):
        f = self.fixture
        order = f.draft("loss")
        write_json(self.book.root / "order.json", order)
        write_json(self.book.root / "stages.json", {"loss": {"source": "request.json", "order": "order.json"}})
        result = self.book.cli("run-chapter", "--chapter", "loss", "--action", "prepare",
                               "--inputs", "stages.json", status=3)
        row = result["metrics"]["steps"]["loss"]
        self.assertEqual(row["next"], "order")
        self.assertEqual(row["evidence"]["source"], order["draft"]["path"])
        self.assertIn("arrival", row["reason"])

    def test_packets_reach_native_acceptance_then_stop_for_book(self):
        f = self.fixture
        order = f.draft("arrival")
        source = read_json(self.book.root / "request.json")
        review = dict(order=f.run_step("order", "arrival", order), author="director", action="unchanged")
        packet = f.run_step("review", "arrival", review)
        accept = dict(packet=packet, review=f.approval(packet))
        inputs = {}
        for key, value in dict(source=source, order=order, review=review, accept=accept).items():
            inputs[key] = key + ".json"
            write_json(self.book.root / inputs[key], value)
        write_json(self.book.root / "steps.json", {"arrival": inputs})
        result = self.book.cli("run-chapter", "--chapter", "arrival", "--action", "prepare",
                               "--inputs", "steps.json", status=3)
        self.assertEqual(result["metrics"]["next"], "book_direction_and_casting")
        self.assertIn("analysis", result["metrics"]["steps"]["arrival"]["evidence"])


class Flow(unittest.TestCase):
    setUp = auto.AutoProductionTests.setUp
    cli = auto.AutoProductionTests.cli
    import_plan = auto.AutoProductionTests.import_plan

    def flow(self, *opts, status=0):
        return test_preproduction.PreproductionTests.cli(self, "run-chapter", *opts, status=status)

    def prepare(self, *opts):
        return self.flow("--chapter", "arrival", "--action", "prepare", "--max-syntheses", "3",
                         *ASR, *opts)["metrics"]["task_id"]

    def resume(self, key, status=0):
        return self.flow("--task-id", key, "--action", "resume", "--approved-batch-sha256", key,
                         *ASR, status=status)

    def test_status_has_no_writes_and_matches_original_contract(self):
        def snapshot():
            return {p: (file_sha256(p), p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        m = self.flow("--chapter", "arrival", "--max-syntheses", "3", *ASR)["metrics"]
        self.assertEqual(before, snapshot())
        self.assertEqual(m["estimated_syntheses"], 3)
        key = self.prepare()
        self.assertEqual(key, m["task_id"])
        legacy = self.cli("auto-produce", "--max-syntheses", "3", "--max-model-calls", "0",
                          "--max-redos", "0", *ASR)
        self.assertEqual(key, legacy["metrics"]["batch_sha256"])

    def test_draft_windows_and_writer_prompts_are_reusable(self):
        self.path.unlink()
        args = ("--chapter", "arrival", "--action", "prepare")
        first = self.flow(*args, status=3)["metrics"]["steps"]["arrival"]
        self.assertEqual(first["next"], "writer")
        packet = self.root / first["evidence"]["prompts"] / "chunk-001.txt"
        old = packet.stat().st_mtime_ns
        self.flow(*args, status=3)
        self.assertEqual(old, packet.stat().st_mtime_ns)
        write_json(self.root / "inputs.json", {"arrival": {"plan": "input-plan.json"}})
        second = self.flow(*args, "--inputs", "inputs.json")["metrics"]
        self.assertEqual(second["next"], "configure_local_asr")
        self.assertEqual(second["ready"], ["arrival"])

    def test_changed_valid_direction_requires_new_director_review(self):
        self.path.unlink()
        body = read_json(self.root / "input-plan.json")
        body["scenes"][0]["segments"][1]["direction"] = "Quiet"
        write_json(self.root / "changed.json", body)
        write_json(self.root / "inputs.json", {"arrival": {"plan": "changed.json"}})
        result = self.flow("--chapter", "arrival", "--action", "prepare", "--inputs", "inputs.json", status=3)
        self.assertEqual(result["metrics"]["next"], "director_review")

    def test_fixed_scope_and_asr(self):
        key = self.prepare()
        with patch("audiobook.child") as send:
            self.flow("--task-id", key, "--max-syntheses", "100", status=1)
            self.flow("--task-id", key, "--action", "resume", status=1)
            result = self.flow("--task-id", key, "--action", "resume", "--approved-batch-sha256", key, status=3)
            self.assertEqual(result["metrics"]["next"], "supply_original_asr_command")
            send.assert_not_called()

    def test_revoked_review_and_changed_plan_stop(self):
        key = self.prepare()
        with patch("audiobook.child") as send:
            approve_script(self.project, self.chapter, "rejected")
            self.assertEqual(self.resume(key, 3)["metrics"]["next"], "director_review")
            self.base["scenes"][0]["segments"][0]["text"] = "Invented."
            write_json(self.path, self.base)
            self.assertEqual(self.resume(key, 3)["metrics"]["next"], "verify_plan_and_voices")
            send.assert_not_called()

    def test_quota_and_concurrent_lock(self):
        key = self.prepare("--gemini-seconds", "5", "--max-model-calls", "1")
        with patch("audiobook.child") as send, patch.dict(os.environ, AUDIOBOOK_QUOTA_FILE=""):
            self.assertTrue(self.resume(key, 3)["metrics"]["quota_pause"])
            with (self.project.output / ".locks/project.lock").open() as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertIn("processed", self.resume(key, 1)["errors"][0])
            send.assert_not_called()

    def test_pending_request_and_confirmed_cancellation(self):
        key = self.prepare()
        path = self.project.output / "auto-production" / key / "contract.json"
        contract = read_json(path)
        ledger = Ledger(self.project)
        ledger.approve(key, contract["ceilings"], contract,
                       scopes=["render/arrival/" + file_sha256(self.path)])
        event = ledger.reserve("render", "arrival", "test", batch=key)
        ledger.finish(event, status="unknown")
        with patch("audiobook.child") as send:
            self.assertEqual(self.resume(key, 3)["metrics"]["next"], "reconcile")
            cancel = ("--action", "cancel", "--task-id", key, "--approver", "offline",
                      "--operation-id", "stop", "--reason", "interrupted")
            sha = self.flow(*cancel)["metrics"]["change_sha256"]
            self.flow(*cancel, "--approved-change-sha256", sha)
            m = self.resume(key, 3)["metrics"]
            self.assertEqual(m["budget_state"], "cancelled")
            self.assertEqual(m["pending"], [dict(event=event, status="unknown")])
            send.assert_not_called()

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs local FFmpeg")
    def test_replay_no_new_synthesis_or_automatic_acceptance(self):
        def assess(project, chapter, directory, *args):
            report = dict(status="fail", technical_status="needs_review", issues=[
                dict(code="omission", run_id="sc01#2", severity="fail", retryable=True)])
            path = directory / "report.json"
            write_json(path, report)
            return report, file_ref(project, path)
        key = self.prepare()
        with patch("audiobook.child", side_effect=auto.AutoProductionTests.renderer), \
                patch("auto_produce.evaluate", side_effect=assess) as qc, \
                patch("fish_audiobook.synthesize", return_value=(auto.test_render_revision.tone(), [1])) as synth:
            for _ in range(2):
                m = self.resume(key, 3)["metrics"]
                self.assertEqual(m["next"], "technical_review")
                self.assertEqual(m["chapters"]["arrival"]["artistic_status"], "pending")
            self.cli("auto-produce", "--max-syntheses", "3", "--max-model-calls", "0", "--max-redos", "0",
                     *ASR, "--approved-batch-sha256", key, status=3)
            self.assertEqual(self.flow("--task-id", key)["metrics"]["next"], "technical_review")
            self.assertEqual(synth.call_count, 3)
            self.assertEqual(qc.call_count, 1)
