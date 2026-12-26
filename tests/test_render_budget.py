"""Project Fish reservations with offline synthesis and no audio export."""

import io
import subprocess
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from unittest.mock import patch

import test_pipeline as fixture
import fish_audiobook as fish
from director_fixture import approve_script, prepare_book
from execution_control import Ledger, Paused, batch_scope, digest, limits
from pipeline_contract import Project, file_sha256, read_json, write_json
from render_budget import dispatch


class RenderBudgetTests(unittest.TestCase):
    cli = fixture.PipelineTests.cli
    import_plan = fixture.PipelineTests.import_plan

    def setUp(self):
        fixture.PipelineTests.setUp(self)

    def setup_project(self, *, production=False):
        if production:
            prepare_book(self)
        else:
            config = read_json(self.config)
            config["workflow"] = {"mode": "test", "chapter_ids": ["arrival"]}
            write_json(self.config, config)
        self.import_plan()
        self.project = Project(self.config)
        self.chapter = self.project.chapter("arrival")
        self.path = self.project.plan_path(self.chapter)
        self.sha = file_sha256(self.path)
        self.ledger = Ledger(self.project)
        if production:
            approve_script(self.project, self.chapter)

    @staticmethod
    def fish_child(command, _env=None):
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = fish.main(command[2:])
        return subprocess.CompletedProcess(command, code, stream.getvalue(), "")

    def reserve_batch(self):
        self.ledger.approve("assigned-batch", limits(syntheses=3), {"fixture": True},
                            scopes=[f"render/arrival/{self.sha}"])

    def render_rows(self):
        with self.ledger.db() as db:
            return [tuple(row) for row in db.execute("""SELECT status, syntheses FROM events
                JOIN reservations ON event=id WHERE stage='render' ORDER BY id""")]

    def cache_first_run(self, path):
        run = read_json(path)["runs"][0]
        cache_root = self.project.output / ".run-cache"
        fish.RunCache(cache_root, run["payload"]["format"]).add(run["key"], b"cache fixture", {})

    def test_direct_production_renderer_needs_cost_reservation_despite_director_approval(self):
        self.setup_project(production=True)
        preview = self.cli("render", "--dry-run")
        args = ["render", "--project", str(self.config), "--plan", str(self.path),
                "--strict-voices", "--expected-plan-sha256", self.sha,
                "--director-sha256", digest(preview["metrics"]["director_approval"]),
                "--expected-requests", str(self.root / preview["artifacts"]["requests"])]
        with patch.object(fish, "synthesize") as synth, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(fish.main(args), fish.RENDER_PAUSED)
        self.assertIn("requires a render cost reservation", output.getvalue())
        synth.assert_not_called()
        self.assertEqual(self.render_rows(), [])

    def test_adapter_reserves_once_and_replay_never_synthesizes(self):
        self.setup_project()
        self.reserve_batch()

        def synthesize(*args, **kwargs):
            self.assertEqual(self.render_rows(), [("sending", 3)])
            self.assertEqual(kwargs["max_attempts"], 1)
            raise fish.SceneError("offline failure after dispatch")

        def child(command, env):
            original = self.fish_child(command, env)
            replay = self.fish_child(command, env)
            self.assertEqual(replay.returncode, fish.RENDER_PAUSED)
            self.assertIn("already dispatched", replay.stdout)
            return original

        with batch_scope("assigned-batch"), patch("audiobook.child", side_effect=child), \
                patch("render_revision.shutil.which", return_value="offline"), \
                patch.object(fish, "synthesize", side_effect=synthesize) as synth:
            self.cli("render", "--approved-sha256", self.sha, status=1)
        self.assertEqual(synth.call_count, 3)
        self.assertEqual(self.render_rows(), [("unknown", 3)])
        self.assertEqual(self.ledger.usage("assigned-batch")["syntheses"], 3)
        preview = self.cli("render", "--dry-run")
        self.cache_first_run(self.root / preview["artifacts"]["requests"])
        with batch_scope("assigned-batch"), patch("audiobook.child") as child:
            blocked = self.cli("render", "--approved-sha256", self.sha, status=3)
        self.assertIn("request pending reconciliation: unknown", blocked["errors"][0])
        child.assert_not_called()

    def test_changed_flags_and_cache_are_rejected_before_dispatch(self):
        self.setup_project()

        def changed_flags(command, env):
            return self.fish_child([*command, "--scope", "sc01"], env)

        def changed_cache(command, env):
            self.cache_first_run(command[command.index("--expected-requests") + 1])
            proc = self.fish_child(command, env)
            self.assertIn("requests changed since preflight", proc.stdout)
            return proc

        with patch.object(fish, "synthesize") as synth, patch("render_revision.shutil.which", return_value="offline"):
            with patch("audiobook.child", side_effect=changed_flags):
                denied = self.cli("render", "--approved-sha256", self.sha, status=3)
            self.assertIn("does not match these requests", denied["errors"][0])
            with patch("audiobook.child", side_effect=changed_cache) as child:
                self.cli("render", "--approved-sha256", self.sha, status=1)
            child.assert_called_once()
        synth.assert_not_called()
        self.assertEqual(self.render_rows(), [("unsent", 0), ("unsent", 0)])

    def test_manual_render_cannot_spend_an_assigned_scope_even_if_assignment_arrives_late(self):
        self.setup_project()

        def child(command, env):
            self.reserve_batch()
            return self.fish_child(command, env)

        with patch("audiobook.child", side_effect=child) as child_call, patch.object(fish, "synthesize") as synth, \
                patch("render_revision.shutil.which", return_value="offline"):
            for _ in range(2):
                denied = self.cli("render", "--approved-sha256", self.sha, status=3)
                self.assertIn("resume batch assigned-batch", denied["errors"][0])
        child_call.assert_called_once()
        synth.assert_not_called()
        self.assertEqual(self.render_rows(), [("unsent", 0)])
        self.assertEqual(self.ledger.usage("assigned-batch")["syntheses"], 0)

    def test_reservation_requires_exact_count_and_concurrent_dispatch_has_one_winner(self):
        self.setup_project()
        event = self.ledger.reserve("render", "arrival", "request", amount=3, dispatch_binding="verified")
        with self.assertRaisesRegex(Paused, "does not match"):
            dispatch(self.ledger, event, "arrival", self.sha, fish.DEFAULT_MODEL, "verified", 2)
        self.assertEqual(self.render_rows(), [("reserved", 3)])

        def try_dispatch(_):
            try:
                dispatch(self.ledger, event, "arrival", self.sha, fish.DEFAULT_MODEL, "verified", 3)
            except Paused:
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(try_dispatch, range(2))), 1)
        self.assertEqual(self.render_rows(), [("sending", 3)])
