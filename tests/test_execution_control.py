import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import test_pipeline
import background
import model_client
from execution_control import Ledger, POLICY, Paused, chapter_limit, quota
from pipeline_contract import Project, read_json, validate_schema


class ExecutionControlTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_pipeline.PipelineTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.project = Project(self.fixture.config)
        self.ledger = Ledger(self.project)

    def test_chapter_budget_is_fractional_and_capped_across_requests(self):
        self.assertEqual(chapter_limit(600), 75)
        self.assertEqual(chapter_limit(3000), 120)
        event = self.ledger.reserve("art", "arrival", "review-a", target="run-a", amount=75, budget=75, duration=600)
        self.ledger.finish(event)
        with self.assertRaisesRegex(Paused, "chapter audio"):
            self.ledger.reserve("art", "arrival", "review-b", target="run-b", amount=1, budget=75, duration=600)

    def test_local_relisten_is_limited_per_spot_and_per_chapter(self):
        for n in range(4):
            event = self.ledger.reserve("relisten", "arrival", str(n), target=str(n), amount=15, budget=60)
            self.ledger.finish(event)
        with self.assertRaisesRegex(Paused, "chapter audio"):
            self.ledger.reserve("relisten", "arrival", "fifth", target="x", amount=1, budget=60)

    def test_candidate_and_issue_repair_limits_survive_new_batch_keys(self):
        for n in range(POLICY["candidates"]):
            event = self.ledger.reserve("audition", "arrival", f"task-{n}", target=f"voice-{n}", budget=20)
            self.ledger.finish(event)
        with self.assertRaisesRegex(Paused, "candidate budget"):
            self.ledger.reserve("audition", "arrival", "new", target="voice-x", budget=20)
        for n in range(POLICY["repairs_per_issue"]):
            event = self.ledger.reserve("repair", "arrival", "new-contract", target="sc01#2")
            self.ledger.finish(event)
        with self.assertRaisesRegex(Paused, "repair budget"):
            self.ledger.reserve("repair", "arrival", "different-contract", target="sc01#2")

    def test_quota_unknown_and_verified_low_states_and_unknown_cost(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(quota()["state"], "unknown")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "quota.json"
            path.write_text(json.dumps({"remaining_percent": 10, "observed_at": time.time(), "included_only": True}))
            with patch.dict(os.environ, {"AUDIOBOOK_QUOTA_FILE": str(path),
                                         "AUDIOBOOK_REQUIRE_QUOTA_METER": "1"}, clear=True):
                with self.assertRaisesRegex(Paused, "quota_low"):
                    self.ledger.reserve("analysis", "arrival", "blocked", model="sol/offline-sol")
        event = self.ledger.reserve("analysis", "arrival", "analysis", model="sol/offline-sol")
        self.ledger.finish(event)
        row = self.ledger.report()["stages"][0]
        self.assertIsNone(row["known_credits"])
        self.assertEqual(row["unknown_costs"], 1)

    @patch.dict(os.environ, {"AUDIOBOOK_MAX_MODEL_CALLS": "2"})
    def test_model_calls_stop_at_scope_cap(self):
        for n in range(2):
            event = self.ledger.reserve("analysis", "same-chapter", f"task-{n}", model="sol/offline-sol")
            self.ledger.finish(event)
        with self.assertRaisesRegex(Paused, "scope model call budget"):
            self.ledger.reserve("script", "same-chapter", "new task", model="sol/offline-sol")

    def test_unchanged_clip_cannot_be_billed_as_relisten(self):
        self.ledger.finish(self.ledger.reserve("art", "a", "same", duration=100, amount=5, target="x"))
        with self.assertRaisesRegex(Paused, "already reviewed"):
            self.ledger.reserve("relisten", "a", "same", amount=5, target="x")
        self.ledger.reserve("relisten", "a", "same", amount=5, target="x", cached=True)

    def test_model_substitution_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "execution tier"):
            self.ledger.reserve("art", "arrival", "wrong", amount=1, model="other")

    def test_only_one_concurrent_request_fits_and_relisten_has_separate_pool(self):
        def admit(index):
            try:
                event = Ledger(self.project).reserve("art", "long", str(index), target=str(index),
                                                     amount=100, duration=800)
                self.ledger.finish(event)
                return True
            except Paused:
                return False

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(admit, range(4))), 1)
        event = self.ledger.reserve("relisten", "long", "new audio", target="spot", amount=15)
        self.ledger.finish(event)
        with self.assertRaisesRegex(Paused, "local relisten"):
            self.ledger.reserve("relisten", "long", "redo", target="spot", amount=1)

    def test_strict_meter_missing_stale_or_low_stops_model_but_allows_cache(self):
        meter = self.fixture.root / "quota.json"
        with patch.dict(os.environ, {"AUDIOBOOK_REQUIRE_QUOTA_METER": "1"}, clear=True):
            for age, remaining in [(None, 90), (301, 90), (0, 20)]:
                if age is not None:
                    os.environ["AUDIOBOOK_QUOTA_FILE"] = str(meter)
                    meter.write_text(json.dumps({"remaining_percent": remaining, "included_only": True,
                                                 "observed_at": time.time() - age}))
                with self.assertRaisesRegex(Paused, "quota_"):
                    self.ledger.reserve("analysis", "chapter", "test", model="luna/offline-luna")
                self.ledger.reserve("analysis", "chapter", "test", model="luna/offline-luna", cached=True)
                self.assertEqual(self.ledger.report()["stages"][0]["reserved"], 0)

    def test_no_automatic_model_selection_or_provider_fallback(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(Paused):
                model_client.text_route("auto", None)
            with self.assertRaises(ValueError):
                model_client.text_route("claude", None)
            os.environ["AUDIOBOOK_CCODE_MODEL"] = "astra"
            with self.assertRaises(ValueError):
                model_client.text_route("ccode", None)

    def test_report_cli_keeps_unknown_separate_from_reported_usage(self):
        event = self.ledger.reserve("analysis", "a", "first", model="local/sol")
        self.ledger.finish(event)
        self.ledger.reserve("analysis", "a", "first", model="local/sol", cached=True)
        (self.project.output / "usage.jsonl").write_text('{"input_tokens":115}')
        proc = subprocess.run([sys.executable, str(background.CLI), "cost-report", "--project",
                               str(self.fixture.config)], capture_output=True, check=True)
        result = json.loads(proc.stdout)
        validate_schema(result, "result")
        row = result["metrics"]["stages"][0]
        self.assertIsNone(row["known_credits"])
        self.assertEqual(row["cache_hit_rate"], 0.5)
        self.assertEqual(result["metrics"]["reported_model_usage"]["input_tokens"], 115)
        self.assertIn("未知", (self.fixture.root / result["artifacts"]["cost_report"]).read_text())

    def test_scheduler_resumes_only_with_fresh_reading(self):
        folder = self.fixture.root / "job"
        folder.mkdir()
        meter = self.fixture.root / "meter"
        script = folder / "stub.py"
        script.write_text("""import json, pathlib, sys
flag = pathlib.Path(__file__).with_suffix('.flag')
if not flag.exists():
    flag.touch()
    print(json.dumps({'metrics':{'quota_pause':True},'status':'partial'}))
    sys.exit(3)
print(json.dumps({'metrics':{},'status':'ok'}))
""")
        def refresh(_):
            meter.write_text(json.dumps({"remaining_percent": 80, "observed_at": time.time(), "included_only": True}))

        with patch.dict(os.environ, {"AUDIOBOOK_QUOTA_FILE": str(meter)}), patch.object(background, "CLI", script), \
                patch.object(background, "time", wraps=time) as scheduler_time:
            scheduler_time.sleep.side_effect = refresh
            self.assertEqual(background.supervise(self.project, folder, ["machine-qc"]), 0)
            scheduler_time.sleep.assert_called_once()
        self.assertEqual(read_json(folder / "status.json")["attempt"], 2)
        self.assertEqual(read_json(folder / "result.json")["status"], "ok")

    def test_independent_meter_and_provider_block_before_network(self):
        from types import SimpleNamespace
        from preproduction import ask
        args = SimpleNamespace(command="analyze", engine="auto", model=None, timeout=1)
        meter = self.fixture.root / "new.json"
        with patch.dict(os.environ, {"AUDIOBOOK_QUOTA_FILE": str(meter)}), \
                patch("model_client.urllib.request.build_opener") as network:
            for age, percent in [(None, 100), (301, 100), (0, 20)]:
                if age is not None:
                    meter.write_text(json.dumps(dict(observed_at=time.time()-age, remaining_percent=percent,
                                                     included_only=True)))
                with self.assertRaises(Paused):
                    ask(self.project, args, "test", "arrival analysis 1")
            meter.write_text(json.dumps(dict(observed_at=time.time(), remaining_percent=80, included_only=True)))
            with patch.dict(os.environ, {"AUDIOBOOK_PROVIDER_FILE": str(meter)}):
                with self.assertRaisesRegex(Paused, "provider_luna"):
                    ask(self.project, args, "test", "arrival analysis 1")
            network.assert_not_called()
            event = self.ledger.reserve("analysis", "a", "ready", model="luna/offline-luna")
            self.ledger.finish(event)

    def test_crash_boundaries_do_not_reissue_or_reset(self):
        from execution_control import limits
        self.ledger.approve("approved", limits(calls=3), {"route":"sol"})
        for n, point in enumerate(("before_send", "after_send", "before_receipt")):
            def issue():
                return Ledger(self.project).reserve("script", "a", point, model="sol/offline-sol", batch="approved")
            event = issue()
            if n:
                self.ledger.sending(event)
            if n == 2:
                self.ledger.finish(event, status="unknown")
            with self.assertRaises(Paused):
                issue()
            self.assertEqual(self.ledger.usage("approved")["calls"], n+1)
            self.ledger.reconcile(event, point, status="ok")
            self.ledger.reconcile(event, point, status="ok")
            with self.assertRaises(Paused):
                issue()
        with self.assertRaises(Paused):
            self.ledger.approve("approved", limits(calls=4), {"route":"sol"})

    def test_retry_preserves_previous_holds(self):
        for number in range(3):
            event = self.ledger.reserve("analysis", "a", "same", model="luna/offline-luna")
            self.ledger.sending(event)
            self.ledger.finish(event, status="unknown")
            self.ledger.reconcile(event, str(number), status="retry")
        with self.assertRaises(Paused):
            self.ledger.reserve("analysis", "a", "same", model="luna/offline-luna")

    def test_job_restart_keeps_attempt_and_unknown_state(self):
        folder = self.fixture.root / "job"
        folder.mkdir()
        argv = ["machine-qc"]
        from execution_control import digest
        from pipeline_contract import file_sha256, write_json
        write_json(folder / "status.json", dict(project=file_sha256(self.project.path), task=digest(argv),
                   state="running", attempt=2))
        with patch("background.subprocess.Popen") as spawn:
            for _ in range(2):
                self.assertEqual(background.supervise(self.project, folder, argv), 3)
            spawn.assert_not_called()
        self.assertEqual(read_json(folder / "status.json")["attempt"], 2)

    def test_quota_and_price_rechecked_immediately_before_send(self):
        meter = self.fixture.root / "supplier-update.json"
        for key in ("AUDIOBOOK_QUOTA_FILE", "AUDIOBOOK_PROVIDER_FILE"):
            event = self.ledger.reserve("script", "arrival", key, model="sol/offline-sol")
            meter.write_text("{}")
            with patch.dict(os.environ, {key: str(meter)}):
                with self.assertRaises(Paused):
                    self.ledger.sending(event)
            with self.ledger.db() as db:
                self.assertEqual(db.execute("SELECT status FROM events WHERE id=?", (event,)).fetchone()[0],
                                 "unsent")
            with self.assertRaises(Paused):
                self.ledger.sending(event)
        self.assertEqual(self.ledger.report()["stages"][0]["reserved"], 0)

    def test_job_rejects_endpoint_drift_without_dispatch(self):
        from execution_control import digest
        from pipeline_contract import file_sha256, write_json
        folder = self.fixture.root / "job"
        folder.mkdir()
        argv = ["analyze"]
        write_json(folder / "status.json", dict(project=file_sha256(self.project.path), task=digest(argv),
                   state="waiting_for_quota", route=background.route_fingerprint(argv[0]), attempt=1))
        with patch.dict(os.environ, {"LUNA_BASE_URL": "https://changed.invalid/v1"}), \
                patch("background.subprocess.Popen") as spawn:
            self.assertEqual(background.supervise(self.project, folder, argv), 3)
            spawn.assert_not_called()
        self.assertEqual(read_json(folder / "status.json")["resume_when"], "restore_approved_route")

    def test_duties_are_exclusive_and_cannot_escalate(self):
        self.assertEqual(model_client.route_binding("auto", None, "luna")[:2], ["luna", "offline-luna"])
        self.assertEqual(model_client.route_binding("auto", None, "sol")[:2], ["sol", "offline-sol"])
        for route, duty in [("sol", "luna"), ("luna", "sol"), ("astra", "sol")]:
            with self.assertRaises(Paused):
                model_client.route_binding(route, None, duty)
        with patch.dict(os.environ, {"LUNA_MODEL": "astra"}):
            with self.assertRaisesRegex(Paused, "astra text models"):
                model_client.route_binding("auto", None, "analysis")

    def test_explicit_model_selects_analysis_tier_without_fixed_default(self):
        with patch.dict(os.environ, {}, clear=True):
            os.environ["LUNA_BASE_URL"] = "https://example.invalid/v1"
            binding = model_client.route_binding("auto", "gpt-6-luna", "analysis")
            self.assertEqual(binding[:2], ["luna", "gpt-6-luna"])
            with self.assertRaises(Paused):
                model_client.route_binding("auto", None, "analysis")
            os.environ["LUNA_MODEL"] = "old-default"
            self.assertEqual(model_client.route_binding("auto", "gpt-6-luna", "analysis"), binding)
            self.assertNotEqual(model_client.route_binding("auto", None, "analysis"), binding)
            with self.assertRaisesRegex(Paused, "astra text models"):
                model_client.route_binding("auto", "gpt-6.3-astra", "analysis")

    def test_custom_task_requirements_and_endpoint_binding(self):
        config = {"tasks": {"script": {"provider": "local", "requires": ["json"]}},
                  "providers": {"local": {"capabilities": ["json"]}}}
        with patch.dict(os.environ, {"AUDIOBOOK_TEXT_ROUTES": json.dumps(config), "LOCAL_MODEL": "local-text",
                                     "LOCAL_BASE_URL": "https://example.invalid/v1"}):
            route = model_client.route_binding("auto", None)
            self.assertEqual(route[:2], ["local", "local-text"])
            os.environ["LOCAL_BASE_URL"] += "/other"
            self.assertNotEqual(route, model_client.route_binding("auto", None))
            with self.assertRaises(Paused):
                model_client.route_binding("sol", None)
            self.assertEqual(model_client.route_binding("auto", "other-text")[:2], ["local", "other-text"])
            config["tasks"]["script"]["requires"].append("unsupported")
            os.environ["AUDIOBOOK_TEXT_ROUTES"] = json.dumps(config)
            with self.assertRaises(Paused):
                model_client.route_binding("auto", None)

    def test_unit_cost_requires_receipt_and_deduplicates_accepted_hours(self):
        from execution_control import limits
        self.ledger.approve("one", limits(calls=2, fee=100), {}, scopes=["script/book/a"])
        with self.assertRaises(Paused):
            self.ledger.approve("two", limits(calls=2, fee=100), {}, scopes=["script/book/a"])
        with patch("execution_control.provider_quote", return_value=(50, 200, time.time())):
            event = self.ledger.reserve("script", "a", "p", model="local/test", batch="one")
            self.ledger.sending(event)
            self.ledger.finish(event)
        for kind in ("technical_candidate", "artistic_accepted"):
            self.ledger.outcome(kind, "a", "old", 3600, "evidence")
            self.ledger.outcome(kind, "a", "new", 1800, "evidence")
        row = self.ledger.report()["stages"][0]
        self.assertIsNone(row["actual_microusd"])
        self.assertIsNone(row["actual_microusd_per_hour"]["technical_candidate"])
        self.ledger.reconcile(event, "fixture", status="ok", microusd=13)
        for _ in range(2):
            self.ledger.effort("review", 125)
            self.ledger.improvement("one", "a", 1, True)
        summary = self.ledger.report()
        self.assertEqual(summary["stages"][0]["actual_microusd_per_hour"]["artistic_accepted"], 26)
        self.assertEqual(summary["human_listening"]["reported_seconds"], 125)
        self.assertEqual(summary["rework"], {"assessed": 1, "improved": 1})
