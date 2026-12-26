"""Budget changes use temporary projects, synthetic meters and offline transports."""
import json
import os
import unittest
from unittest.mock import patch

import test_preproduction
import test_batch_production
import test_auto_produce
from execution_control import Ledger, Paused, limits
from pipeline_contract import Project, read_json, write_json


def reply(text, *args, **kwargs):
    data = json.loads(text.splitlines()[-1])
    first = data["material"][0]
    key = first.get("id") or first["evidence"][0]
    finding = {"axis": "reader", "kind": "inference", "evidence": [key], "text": "waiting"}
    if data["movement"] is None:
        return json.dumps({"findings": [finding]})
    return json.dumps({"theme": "Return", "narration": "Quiet", "uncertainties": [],
                       "findings": [dict(finding, axis=a) for a in ("event", "reader", "character", "performance")],
                       "movements": [dict(subtext="Trust", delivery="Wait", evidence=[m["id"]],
                                          **{"from": m["from"], "through": m["through"]}) for m in data["movement"]]})


class BudgetTests(unittest.TestCase):
    def book(self, fixture=test_preproduction.PreproductionTests):
        case = fixture()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.cli = test_preproduction.PreproductionTests.cli.__get__(case)
        self.project = Project(case.config)
        self.ledger = Ledger(self.project)
        return case

    def command(self, batch, action, *extra, name=None):
        return [action, "--batch-id", batch, "--operation-id", name or action, "--approver", "operator",
                "--reason", "fixture", *extra]

    def apply(self, command):
        dry = self.cli(*command)
        self.assertEqual(dry["status"], "dry_run")
        confirm = [*command, "--approved-change-sha256", dry["metrics"]["change_sha256"]]
        decision = self.cli(*confirm)
        self.assertEqual(self.cli(*confirm)["metrics"], decision["metrics"])
        return decision["metrics"]["change"]

    def test_large_director_hierarchy_stops_at_grant_then_resumes_past_twenty(self):
        book = self.book()
        book.analyze_all()
        path = book.root / "artifacts/preproduction/chapters/arrival.json"
        doc = read_json(path)
        doc["characters"] *= 460
        write_json(path, doc)
        book.volumes()
        args = ["build-bible", "--director-model"]
        with patch("model_client.call_engine", side_effect=reply) as call:
            self.cli(*args, status=3)
            args += ["--director-calls", "5", "--approver", "editor"]
            dry = self.cli(*args, "--dry-run")["metrics"]
            self.assertGreater(dry["director_leaf_count"], 20)
            key = dry["director_batch_sha256"]
            self.cli(*args, "--approved-director-sha256", "wrong", status=1)
            call.assert_not_called()
            args += ["--approved-director-sha256", key]
            stopped = self.cli(*args, status=3)
            self.assertEqual(stopped["metrics"]["director_nodes"], 5)
            self.assertEqual(call.call_count, 5)
            self.cli(*args, status=3)
            self.assertEqual(call.call_count, 5)
            self.apply(self.command(key, "batch-amend", "--add-calls", "100"))
            with patch.dict(os.environ, {"AUDIOBOOK_MAX_MODEL_CALLS": "5"}):
                self.cli(*args, status=3)
                self.assertEqual(call.call_count, 5)
            done = self.cli(*args)["metrics"]
            self.assertEqual(done["director_cache_hits"], 5)
            self.assertGreater(call.call_count, 20)
            self.assertEqual(call.call_count, done["director_nodes"])
            again = self.cli(*args, "--force")["metrics"]
            self.assertTrue(again["director_cache_hit"])
            self.assertEqual(call.call_count, done["director_nodes"])
            self.assertEqual(self.ledger.usage(key)["calls"], call.call_count)
            self.assertFalse(self.ledger.report()["pending_requests"])

    def test_pending_amend_stale_preview_cancel_and_send_barrier(self):
        self.book()
        self.ledger.approve("sample", limits(), {})
        events = []
        for index in range(15):
            event = self.ledger.reserve("script", str(index), "test", model="sol/mock", batch="sample")
            events.append(event)
            if index < 12:
                self.ledger.finish(event)
        cmd = self.command("sample", "batch-amend", "--add-calls", "5")
        stale = self.cli(*cmd)["metrics"]["change_sha256"]
        change = self.apply(cmd)
        self.assertEqual([change[k]["calls"] for k in ("settled", "pending", "available")], [12, 3, 10])
        self.cli(*self.command("sample", "batch-amend", "--add-calls", "5", name="other"),
                 "--approved-change-sha256", stale, status=1)
        self.cli(*self.command("sample", "batch-migrate"), status=3)
        self.ledger.sending(events[-1])
        self.apply(self.command("sample", "batch-cancel"))
        with self.assertRaisesRegex(Paused, "inactive"):
            self.ledger.sending(events[-2])
        self.assertEqual(self.ledger.usage("sample")["calls"], 14)
        self.assertFalse(self.ledger.release_unsent(events[-1], "should not release"))
        with self.assertRaises(Paused):
            self.ledger.approve("sample", limits(), {})
        with self.assertRaises(Paused):
            self.ledger.reserve("script", "new", "test", model="sol/mock", batch="sample")

    def test_script_migration_leaves_reviewed_chapter_and_retires_old_worker(self):
        case = self.book(test_batch_production.BatchProductionTests)
        case.prepare()
        case.audition()
        case.batch("--parallel", "1")
        old = read_json(case.batch_folder / "batch.json")["id"]
        with case.model():
            self.cli("batch-run", "--batch", case.batch_path)
        cmd = self.command(old, "batch-migrate")
        self.cli(*cmd, status=3)
        case.director_review("worker-001")
        self.apply(self.command(old, "batch-cancel"))
        with patch.dict(os.environ, {"SOL_MODEL": "new-sol"}):
            move = self.apply(cmd)["migration"]
            self.assertEqual(len(move["scopes"]), 1)
            self.assertTrue(move["scopes"][0].endswith("/loss"))
            self.cli("batch-run", "--batch", case.batch_path, "--dry-run", status=3)
            self.cli("batch-run", "--batch", move["contract"], "--dry-run")
            with case.model():
                self.cli("batch-run", "--batch", move["contract"])
            self.assertEqual(self.ledger.usage(move["batch"])["calls"], 2)
            self.assertEqual(sum(u["calls"] for u in self.ledger.report()["batches"].values()), 2)
            self.assertIn("director_approval", self.cli("render", "--chapter", "arrival", "--dry-run")["metrics"])

    def test_two_chapter_failure_requires_review_then_moves_only_unfinished_suffix(self):
        case = self.book(test_batch_production.BatchProductionTests)
        case.prepare(more=1)
        case.audition()
        case.batch("--parallel", "1", "--max-model-calls", "2")
        old = read_json(case.batch_folder / "batch.json")["id"]
        cmd = self.command(old, "batch-migrate")
        with case.model() as (prompts, _):
            self.cli("batch-run", "--batch", case.batch_path)
            case.director_review("worker-001")
            self.cli("batch-run", "--batch", case.batch_path, status=3)
            self.cli(*cmd, status=3)
            case.director_review("worker-002")
            self.cli("batch-run", "--batch", case.batch_path, status=3)
            self.apply(self.command(old, "batch-amend", "--add-calls", "1"))
            move = self.apply(cmd)["migration"]
            self.assertEqual(len(move["scopes"]), 1)
            self.assertTrue(move["scopes"][0].endswith("/extra-0"))
            self.cli("batch-run", "--batch", move["contract"], "--retry")
            self.assertEqual(len(prompts), 3)
            self.assertEqual(self.ledger.usage(move["batch"])["calls"], 3)
            self.assertIn("director_approval", self.cli("render", "--chapter", "loss", "--dry-run")["metrics"])

    def test_director_retry_requires_explicit_invalid_node_and_counts_both_attempts(self):
        book = self.book()
        book.analyze_all()
        book.volumes()
        args = ["build-bible", "--director-model", "--director-calls", "10", "--approver", "editor"]
        key = self.cli(*args, "--dry-run")["metrics"]["director_batch_sha256"]
        args += ["--approved-director-sha256", key]
        with patch("model_client.call_engine", return_value="{}") as call:
            bad = self.cli(*args, status=1)
            task = bad["metrics"]["director_current_node"]
            self.assertEqual(bad["metrics"]["director_used"]["calls"], 1)
            self.cli(*args, status=3)
            self.cli(*args, "--retry-director-node", "wrong", status=3)
            self.assertEqual(call.call_count, 1)
        with patch("model_client.call_engine", side_effect=reply) as call:
            self.cli(*args, "--retry-director-node", task)
            self.assertEqual(self.ledger.usage(key)["calls"], 1 + call.call_count)

    def test_migrating_director_inherits_settled_holds_and_live_limits(self):
        book = self.book()
        book.analyze_all()
        book.volumes()
        args = ["build-bible", "--director-model", "--approver", "editor"]
        old = [*args, "--director-calls", "20"]
        key = self.cli(*old, "--dry-run")["metrics"]["director_batch_sha256"]
        contract = read_json(self.project.output / "preproduction" / "director-budgets" / (key + ".json"))
        self.ledger.approve(key, contract["ceilings"], contract, scopes=["director"])
        pending = []
        for index in range(15):
            event = self.ledger.reserve("analysis", "director", str(index), model="luna/offline-luna", batch=key)
            self.ledger.sending(event)
            if index < 12:
                self.ledger.finish(event)
            else:
                pending.append(event)
        self.apply(self.command(key, "batch-amend", "--add-calls", "5"))
        new = [*args, "--director-calls", "25", "--successor-of", key]
        successor = self.cli(*new, "--dry-run")["metrics"]["director_batch_sha256"]
        cmd = self.command(key, "batch-migrate", "--to", successor)
        self.cli(*cmd, status=3)
        for event in pending:
            self.ledger.reconcile(event, "verified-" + str(event), status="ok")
        self.assertEqual(self.apply(cmd)["available"]["calls"], 10)
        self.assertEqual(self.cli(*new, "--dry-run")["metrics"]["director_remaining_calls"], 10)
        with patch("model_client.call_engine", side_effect=reply) as call:
            self.cli(*old, "--approved-director-sha256", key, status=3)
            call.assert_not_called()
            self.cli(*new, "--approved-director-sha256", successor)
            self.assertEqual(self.ledger.usage(successor)["calls"], 15 + call.call_count)

    def test_concurrent_approvals_cannot_both_spend_same_preview(self):
        from concurrent.futures import ThreadPoolExecutor
        from types import SimpleNamespace
        from budget_control import operate
        self.book()
        self.ledger.approve("sample", limits(), {})
        def request(index):
            args = SimpleNamespace(command="batch-amend", operation_id=str(index), batch_id="sample",
                                   approver="editor", reason="fixture", add_calls=5, add_microusd=0,
                                   add_syntheses=0, add_gemini_seconds=0, approved_change_sha256=None)
            result = {"metrics": {}}
            operate(self.project, args, result)
            args.approved_change_sha256 = result["metrics"]["change_sha256"]
            return args
        def commit(args):
            try:
                operate(self.project, args, {"metrics": {}})
                return True
            except ValueError as exc:
                self.assertIn("preview changed", str(exc))
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(commit, [request(1), request(2)])), 1)
        self.assertEqual(self.ledger.active("sample")["caps"]["calls"], 25)
        self.assertEqual(len(self.ledger.report()["budget_changes"]), 1)

    def test_legacy_director_spend_survives_an_explicit_grant(self):
        book = self.book()
        book.analyze_all()
        book.volumes()
        self.ledger.finish(self.ledger.reserve("analysis", "director", "prior", model="luna/offline-luna"))
        args = ["build-bible", "--director-model", "--director-calls", "1", "--approver", "editor"]
        dry = self.cli(*args, "--dry-run")["metrics"]
        self.assertEqual(dry["director_remaining_calls"], 0)
        key = dry["director_batch_sha256"]
        with patch("model_client.call_engine") as call:
            self.cli(*args, "--approved-director-sha256", key, status=3)
            call.assert_not_called()
        self.assertEqual(self.ledger.usage(key)["calls"], 1)

    def test_auto_migration_reapproval_retains_cumulative_budget(self):
        case = self.book(test_auto_produce.AutoProductionTests)
        old = case.batch()["metrics"]["batch_sha256"]
        path = self.project.output / "auto-production" / old / "contract.json"
        contract = read_json(path)
        import auto_produce
        producer = auto_produce.Production(self.project, contract, old, path.parent, None)
        producer.save()
        event = self.ledger.reserve("render", "arrival", "sent", amount=2, batch=old)
        self.ledger.finish(event)
        self.apply(self.command(old, "batch-amend", "--add-syntheses", "1"))
        self.assertEqual(auto_produce.Production(self.project, contract, old, path.parent, None).policy["max_syntheses"], 5)
        review = {"schema_version": "1.0", "project_id": self.project.id, "chapter_id": "arrival",
                  "plan_sha256": contract["chapters"][0]["plan_sha256"], "reviewer": "reviewer", "issues": []}
        for decision in ("needs_changes", "approved"):
            write_json(case.root / "new.json", dict(review, decision=decision))
            self.cli("review", "--chapter", "arrival", "--director", "--note", "new evidence", "--input", "new.json")
        new = self.cli("auto-produce", "--chapter", "arrival", "--max-syntheses", "5")["metrics"]["batch_sha256"]
        self.apply(self.command(old, "batch-migrate", "--to", new))
        self.assertEqual(self.ledger.usage(new)["syntheses"], 2)
        with self.assertRaisesRegex(Paused, "budget"):
            self.ledger.reserve("render", "arrival", "next", amount=4, batch=new)
        with self.assertRaises(Paused):
            self.ledger.reserve("render", "arrival", "attempt", amount=1, batch=old)
