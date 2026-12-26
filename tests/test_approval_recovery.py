"""Approved script recovery using temporary books and a local worker fixture."""
import unittest
from unittest.mock import patch

import test_batch_production
import test_preproduction
from director_gate import verify_run
from pipeline_contract import Project, file_sha256, read_json, write_json


class ApprovalRecoveryTests(unittest.TestCase):
    def fixture(self, case):
        case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def run_evidence(self, case):
        dry = case.cli("render", "--chapter", "arrival", "--dry-run")
        return {"director_approval": dry["metrics"]["director_approval"]}

    def verify(self, case, run):
        project = Project(case.config)
        chapter = project.chapter("arrival")
        path = project.plan_path(chapter)
        verify_run(project, chapter, read_json(path), file_sha256(path), run)

    def test_reapproving_identical_standalone_plan_preserves_evidence_and_audit(self):
        book = self.fixture(test_preproduction.PreproductionTests())
        book.approve()
        imported = book.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
        review = {"schema_version": "1.0", "project_id": "harbor-demo", "chapter_id": "arrival",
                  "plan_sha256": imported["metrics"]["plan_sha256"], "reviewer": "First reviewer",
                  "decision": "approved", "issues": []}

        def submit(note):
            write_json(book.root / "script-review.json", review)
            result = book.cli("review", "--chapter", "arrival", "--input", "script-review.json",
                              "--director", "--note", note)
            return result["artifacts"]

        first = submit("First decision")
        old_run = self.run_evidence(book)
        old_contract = book.cli("auto-produce", "--chapter", "arrival")["metrics"]["batch_sha256"]
        review["reviewer"] = "Second reviewer"
        second = submit("Additional continuity review")
        self.assertNotEqual(first["director_review"], second["director_review"])
        self.assertEqual(read_json(book.root / first["review"])["reviewer"], "First reviewer")
        self.assertEqual(read_json(book.root / second["review"])["reviewer"], "Second reviewer")
        self.assertEqual(read_json(book.root / second["director_review"])["note"], "Additional continuity review")
        self.assertEqual(self.run_evidence(book), old_run)
        self.assertEqual(book.cli("auto-produce", "--chapter", "arrival")["metrics"]["batch_sha256"], old_contract)
        self.verify(book, old_run)

        review["decision"] = "needs_changes"
        submit("Check character knowledge again")
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.verify(book, old_run)
        review["decision"] = "approved"
        submit("Knowledge confirmed")
        with self.assertRaisesRegex(ValueError, "matching director approval"):
            self.verify(book, old_run)
        self.verify(book, self.run_evidence(book))

    def test_batch_withdrawal_blocks_execution_until_reapproved_and_rework_changes_sha(self):
        batch = self.fixture(test_batch_production.BatchProductionTests())
        batch.prepare()
        batch.audition()
        batch.batch("--parallel", "1")
        batch_args = ["--batch", batch.batch_path]
        with batch.model():
            batch.cli("batch-run", *batch_args)
        job = "worker-001"
        first = batch.director_review(job)
        old_run = self.run_evidence(batch)
        old_sha = old_run["director_approval"]["plan_sha256"]
        duplicate = batch.director_review(job)
        self.assertNotEqual(first["artifacts"]["director_review"], duplicate["artifacts"]["director_review"])
        self.assertEqual(self.run_evidence(batch), old_run)

        withdrawal = batch.director_review(job, "withdrawn")
        with patch("audiobook.child") as child, patch("execution_control.Ledger.reserve") as reserve:
            batch.cli("render", "--chapter", "arrival", "--approved-sha256", old_sha, status=1)
            batch.cli("auto-produce", "--chapter", "arrival", status=1)
            blocked = batch.cli("batch-run", *batch_args, "--dry-run", status=1)
            self.assertIn("approval withdrawn", blocked["errors"][0])
            child.assert_not_called()
            reserve.assert_not_called()
        with self.assertRaisesRegex(ValueError, "requires director review"):
            self.verify(batch, old_run)

        batch.director_review(job)
        restored_run = self.run_evidence(batch)
        self.assertEqual(restored_run["director_approval"]["plan_sha256"], old_sha)
        self.verify(batch, restored_run)
        with self.assertRaisesRegex(ValueError, "matching director approval"):
            self.verify(batch, old_run)
        changes = [{"chapter_id": "arrival", "start_line": 1, "end_line": 1,
                    "at": "sc01#1", "text": "Keep the opening restrained"}]
        batch.director_review(job, "needs_changes", changes)
        with batch.model():
            batch.cli("batch-run", *batch_args, "--retry")
        stale = read_json(batch.root / first["artifacts"]["director_review"])
        write_json(batch.root / "stale-review.json", stale)
        batch.cli("batch-review", *batch_args, "--input", "stale-review.json", status=1)
        batch.director_review(job)
        current_run = self.run_evidence(batch)
        self.assertNotEqual(current_run["director_approval"]["plan_sha256"], old_sha)
        self.verify(batch, current_run)
        with self.assertRaisesRegex(ValueError, "matching director approval"):
            self.verify(batch, restored_run)
        self.assertEqual(read_json(batch.root / withdrawal["artifacts"]["director_review"])["decision"], "withdrawn")
