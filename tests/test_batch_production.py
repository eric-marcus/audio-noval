"""Pilot acceptance and disposable workers; only a local fake model is used."""
import copy
import json
import os
import threading
import unittest
import wave
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import test_preproduction as fixture
from context_builder import compact
from fish_audiobook import load_config
from pipeline_contract import Project, read_json, write_json
from director_fixture import reviewed
from preproduction import file_ref
from production_batch import authorize, director_packet
from production_quality import CRITERIA


class BatchProductionTests(unittest.TestCase):
    def setUp(self):
        from test_pipeline import offline_routes
        offline_routes(self)
        self.book = fixture.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.config = self.book.root, self.book.config
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        route = patch.dict(os.environ, {"SOL_BASE_URL": f"http://127.0.0.1:{self.port}"})
        route.start()
        self.addCleanup(route.stop)
        self.cli = self.book.cli
        self.style = {"id": "restrained", "direction": "Restrained dramatic acting; leave room for quiet release."}
        write_json(self.root / "style.json", self.style)

    def prepare(self, more=0):
        if more:
            data = read_json(self.config)
            for index in range(more):
                chapter_id = f"extra-{index}"
                (self.root / f"sources/{chapter_id}.txt").write_text("The keeper grieved.\nA bell sounded.\n")
                data["chapters"].append({"id": chapter_id, "title": chapter_id, "volume_id": "v2",
                                          "source": f"sources/{chapter_id}.txt"})
            write_json(self.config, data)
        self.book.analyze_all()
        for path in (self.root / "artifacts/preproduction/chapters").glob("*.json"):
            doc = read_json(path)
            doc["summary"] += " DIRECTOR_ONLY_FUTURE_ARC"
            write_json(path, doc)
        self.book.volumes()
        draft = reviewed(self, self.cli("build-bible"))
        casting_path = self.root / draft["artifacts"]["casting"]
        casting = read_json(casting_path)
        casting["reviewer"] = "human fixture"
        write_json(casting_path, casting)
        self.cli("approve-bible", "--input", casting_path.relative_to(self.root).as_posix())
        data = read_json(self.config)
        self.last = data["chapters"][-1]["id"]
        self.selection_path = self.cli("pilot-select", "--from-chapter", "arrival", "--to-chapter", self.last,
                                       "--count", "2")["artifacts"]["selection"]
        self.selection = read_json(self.root / self.selection_path)

    def build_sample(self, sample, dry=False):
        project = Project(self.config)
        lines = project.source(project.chapter(sample["chapter_id"]))[1].splitlines(keepends=True)
        body = {"title": "Pilot", "language": "en", "scenes": [{"id": "sc01", "segments": [
            {"speaker": "narrator", "text": "".join(lines[sample["start_line"] - 1:sample["end_line"]])}]}]}
        incoming = self.root / f"pilot-{sample['id']}.json"
        write_json(incoming, body)
        return self.cli("pilot-build", "--selection", self.selection_path, "--sample", sample["id"],
                        "--style", "style.json", *( ["--dry-run"] if dry else ["--input", incoming.name]))

    def audition(self):
        entries = []
        project = Project(self.config)
        for sample in self.selection["samples"]:
            built = self.build_sample(sample)
            manifest_path = built["artifacts"]["sample"]
            manifest = read_json(self.root / manifest_path)
            mini = Project(self.root / manifest["project"]["path"])
            chapter = mini.chapter("sample")
            plan = read_json(mini.plan_path(chapter))
            folder = mini.plan_path(chapter).parent / "renders" / "test-take"
            folder.mkdir(parents=True)
            audio = folder / "audio.wav"
            with wave.open(str(audio), "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                stream.writeframes(b"\0\0" * 8000)
            run = {"schema_version": "1.0", "project_id": mini.id, "chapter_id": "sample",
                   "plan_sha256": manifest["plan"]["sha256"], "source_sha256": plan["source"]["sha256"],
                   "status": "ok", "provider": "fish", "model": "s3-pro-free", "config": copy.deepcopy(load_config(None)[0]),
                   "audio": audio.relative_to(mini.root).as_posix(), "duration": 1, "lufs": None,
                   "runs": [{"id": "sc01#1", "speaker": "narrator", "status": "ok", "segments": [1],
                             "take": 1, "start": 0, "duration": 1, "output": "clip.wav"}]}
            from director_fixture import approve_script
            run["director_approval"] = approve_script(mini, chapter)
            write_json(folder / "run.json", run)
            review = {"schema_version": "1.0", "project_id": mini.id, "chapter_id": "sample",
                      "plan_sha256": manifest["plan"]["sha256"], "run_sha256": file_ref(project, folder / "run.json")["sha256"],
                      "audio": {"path": run["audio"], "sha256": file_ref(project, audio)["sha256"]},
                      "reviewer": "human fixture", "decision": "approved", "listened_ranges": [{"start": 0, "end": 1}],
                      "checks": {key: {"status": "pass", "note": "Offline fixture, no listening claim.",
                                       "evidence": [{"start": 0, "end": 1}]} for key in CRITERIA}, "issues": []}
            review_path = folder / "review.json"
            write_json(review_path, review)
            entries.append({"sample": manifest_path, "review": review_path.relative_to(self.root).as_posix()})
        self.approval_input = {"reviewer": "human fixture", "style": self.style,
                               "note": "Offline contrast/peak comparison fixture, not real audio acceptance.", "samples": entries}
        write_json(self.root / "style-feedback.json", self.approval_input)
        self.approval_path = self.cli("pilot-approve", "--selection", self.selection_path,
                                     "--input", "style-feedback.json")["artifacts"]["style_approval"]

    def batch(self, *options):
        result = self.cli("batch-create", "--style-approval", self.approval_path,
                          "--from-chapter", "arrival", "--to-chapter", self.last, *options)
        self.batch_path = result["artifacts"]["batch"]
        self.batch_folder = (self.root / self.batch_path).parent
        return result

    @contextmanager
    def model(self, require_parallel=False, fail=False):
        prompts, active = [], threading.Event()
        guard = threading.Lock()
        in_flight = 0

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                nonlocal in_flight
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if len(request["messages"]) != 1:
                    raise AssertionError("worker model calls must not accumulate chat history")
                prompt = request["messages"][0]["content"]
                prompts.append(prompt)
                with guard:
                    in_flight += 1
                    if in_flight >= 2:
                        active.set()
                if require_parallel:
                    active.wait(5)
                text = prompt.rsplit("\nSOURCE ", 1)[1].split("\n", 1)[1]
                body = {"title": "Fixture", "language": "en", "scenes": [{"id": "sc01", "segments": [
                    {"speaker": "unknown" if fail else "narrator", "text": text}]}]}
                if "PATCH_OUTPUT:" in prompt:
                    rules = json.loads(prompt.split("RULES\n", 1)[1].split("\n", 1)[0])
                    editing = json.loads(rules["production_direction"][-1].split("\n", 1)[1])
                    body = {"base_plan_sha256": editing["base_plan_sha256"], "allowed": editing["allowed"], "edits": [
                        {"at": editing["editable"][0]["at"], "anchor": editing["editable"][0]["text"],
                         "changes": {"direction": "Restrained delivery"}}]}
                payload = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(body)}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                with guard:
                    in_flight -= 1

        server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {"SOL_API_KEY": "offline-fixture-only", "SOL_BASE_URL": f"http://127.0.0.1:{server.server_port}"}):
                yield prompts, active
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def director_review(self, job_id, decision="approved", corrections=None, status=0):
        state = read_json(self.batch_folder / "state.json")
        entry = state["jobs"][job_id]
        review = {"outline_sha256": read_json(self.batch_folder / "batch.json")["outline"]["sha256"],
                  "job_id": job_id, "reviewer": "main director fixture", "decision": decision,
                  "note": "Reviewed cross-chapter continuity and accepted style.",
                  "chapters": [{"chapter_id": item["chapter_id"], "plan_sha256": item["plan"]["sha256"],
                                "note": "Character state and dramatic pacing reviewed."} for item in entry["outputs"]]}
        if corrections is not None:
            review["corrections"] = corrections
        write_json(self.root / "director-review.json", review)
        return self.cli("batch-review", "--batch", self.batch_path, "--input", "director-review.json", status=status)

    def test_pilot_selects_peak_and_quiet_contrast_inside_range_without_paid_calls(self):
        with patch("model_client.call_with_retries") as model:
            self.prepare()
        model.assert_not_called()
        self.assertEqual([s["tension"] for s in self.selection["samples"]], [5, 1])
        self.assertEqual(self.selection["samples"][0]["reason"], "highest_tension")
        self.assertEqual(self.selection["samples"][1]["reason"], "quiet_contrast")
        self.assertEqual(self.selection["chapter_ids"], ["arrival", "loss"])

    def test_pilot_build_is_exact_excerpt_and_style_is_inside_prompt_budget(self):
        self.prepare()
        with patch("model_client.call_with_retries") as model:
            result = self.build_sample(self.selection["samples"][0], dry=True)
        model.assert_not_called()
        manifest = read_json(self.root / result["artifacts"]["sample"])
        mini = Project(self.root / manifest["project"]["path"])
        prompt = (self.root / result["artifacts"]["prompt"]).read_text()
        self.assertTrue(prompt.endswith(mini.source(mini.chapter("sample"))[1]))
        self.assertIn(self.style["direction"], prompt)
        self.assertNotIn("DIRECTOR_ONLY_FUTURE_ARC", prompt)
        self.assertLessEqual(len(prompt), 12000)
        self.assertFalse(mini.plan_path(mini.chapter("sample")).exists())

    def test_style_approval_requires_all_audio_samples_and_matching_chosen_style(self):
        self.prepare()
        self.audition()
        original = copy.deepcopy(self.approval_input)
        for mutate in (lambda d: d["samples"].pop(), lambda d: d["style"].update(id="different"),
                       lambda d: d.update(reviewer=" ")):
            incoming = copy.deepcopy(original)
            mutate(incoming)
            write_json(self.root / "style-feedback.json", incoming)
            self.cli("pilot-approve", "--selection", self.selection_path, "--input", "style-feedback.json", status=1)

    def test_audio_rerecording_invalidates_style_and_batch(self):
        self.prepare()
        self.audition()
        self.batch()
        review = read_json(self.root / self.approval_input["samples"][0]["review"])
        sample = read_json(self.root / self.approval_input["samples"][0]["sample"])
        mini = Project(self.root / sample["project"]["path"])
        audio = mini.root / review["audio"]["path"]
        audio.write_bytes(audio.read_bytes() + b"modified")
        self.cli("batch-run", "--batch", self.batch_path, "--dry-run", status=1)

    def test_batch_caps_chapters_inputs_and_separates_director_context(self):
        self.prepare(more=4)
        self.audition()
        result = self.batch()
        self.assertLessEqual(result["metrics"]["max_worker_chapters"], 2)
        self.assertLessEqual(result["metrics"]["max_worker_input_chars"], 24000)
        director = read_json(self.batch_folder / "director.json")
        self.assertIn("DIRECTOR_ONLY_FUTURE_ARC", compact(director))
        self.assertLessEqual(len(compact(director)), 8000)
        spec = read_json(self.root / self.batch_path)
        for job in spec["jobs"]:
            ticket = read_json(self.root / job["ticket"]["path"])
            self.assertNotIn("DIRECTOR_ONLY_FUTURE_ARC", compact(ticket))
            self.assertEqual(len({c["volume_id"] for c in ticket["chapters"]}), 1)
        with patch("production_batch.subprocess.Popen") as start:
            self.cli("batch-run", "--batch", self.batch_path, "--dry-run")
        start.assert_not_called()

    def test_outline_binds_the_review_and_overlapping_batches_keep_the_first_budget(self):
        self.prepare()
        self.audition()
        result = self.batch("--parallel", "1")
        spec = read_json(self.root / self.batch_path)
        outline = spec["outline"]
        self.assertEqual(outline["sha256"], result["metrics"]["outline_sha256"])
        self.assertEqual(read_json(self.batch_folder / "director.json")["outline"], outline)
        duplicate = self.cli("batch-create", "--style-approval", self.approval_path,
                             "--from-chapter", "arrival", "--to-chapter", "arrival", status=3)
        self.assertIn(spec["id"], duplicate["errors"][0])
        with self.model():
            self.cli("batch-run", "--batch", self.batch_path)
        state = read_json(self.batch_folder / "state.json")
        output = state["jobs"]["worker-001"]["outputs"][0]
        review = {"outline_sha256": "0" * 64, "job_id": "worker-001", "decision": "approved",
                  "reviewer": "fixture", "note": "fixture",
                  "chapters": [{"chapter_id": "arrival", "plan_sha256": output["plan"]["sha256"], "note": "fixture"}]}
        write_json(self.root / "wrong-outline.json", review)
        denied = self.cli("batch-review", "--batch", self.batch_path, "--input", "wrong-outline.json", status=1)
        self.assertIn("outline SHA", denied["errors"][0])
        with patch("audiobook.child") as child, patch("execution_control.Ledger.reserve") as reserve:
            self.cli("render", "--chapter", "arrival", "--approved-sha256", output["plan"]["sha256"], status=1)
            self.cli("auto-produce", "--chapter", "arrival", status=1)
            child.assert_not_called()
            reserve.assert_not_called()
        self.director_review("worker-001")
        dry = self.cli("render", "--chapter", "arrival", "--dry-run")
        self.assertEqual(dry["metrics"]["director_approval"]["outline"], outline)
        self.cli("auto-produce", "--chapter", "arrival")
        path = self.root / output["plan"]["path"]
        raw = path.read_bytes()
        plan = read_json(path)
        del plan["production"]
        write_json(path, plan)
        denied = self.cli("render", "--chapter", "arrival", "--dry-run")
        self.assertIn("batch assignment", denied["metrics"]["director_blocker"])
        path.write_bytes(raw)
        (self.root / outline["path"]).write_text("{}")
        self.cli("batch-run", "--batch", self.batch_path, "--dry-run", status=1)

    def test_real_disposable_processes_produce_parallel_drafts_then_require_director(self):
        self.prepare(more=2)
        self.audition()
        self.batch("--parallel", "2", "--chapters-per-worker", "1")
        with self.model(require_parallel=True) as (prompts, parallel):
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol", "--timeout", "20")
        self.assertTrue(parallel.is_set(), "requests should overlap across independent workers")
        self.assertEqual(len(prompts), 2)
        self.assertTrue(all(self.style["direction"] in p for p in prompts))
        self.assertTrue(all("DIRECTOR_ONLY_FUTURE_ARC" not in p for p in prompts))
        state = read_json(self.batch_folder / "state.json")
        completed = [k for k, v in state["jobs"].items() if v["status"] == "awaiting_supervisor"]
        self.assertEqual(len(completed), 2)
        self.cli("batch-run", "--batch", self.batch_path, "--dry-run", status=1)
        for job_id in completed:
            entry = state["jobs"][job_id]
            self.assertTrue(entry["attempts"][-1]["retired"])
            self.director_review(job_id)
        next_wave = self.cli("batch-run", "--batch", self.batch_path, "--dry-run")
        self.assertEqual(len(next_wave["metrics"]["next_jobs"]), 2)
        job = read_json(self.root / self.batch_path)["jobs"][0]
        ticket = read_json(self.root / job["ticket"]["path"])
        project = Project(self.config)
        with self.assertRaisesRegex(ValueError, "lifetime has ended"):
            authorize(project, SimpleNamespace(worker_ticket=job["ticket"]["path"],
                       worker_attempt=state["jobs"][job["id"]]["attempts"][-1]["id"], chunk_chars=4000),
                      project.chapter(ticket["chapters"][0]["chapter_id"]))

    def test_failed_worker_retries_in_fresh_process_with_new_attempt(self):
        self.prepare()
        self.audition()
        self.batch("--parallel", "1")
        with self.model(fail=True):
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol", status=3)
        before = read_json(self.batch_folder / "state.json")["jobs"]["worker-001"]
        with self.model():
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol", "--retry")
        after = read_json(self.batch_folder / "state.json")["jobs"]["worker-001"]
        self.assertEqual(after["status"], "awaiting_supervisor")
        self.assertNotEqual(before["attempts"][-1]["id"], after["attempts"][-1]["id"])
        self.assertTrue(all(a["retired"] for a in after["attempts"]))

    def test_one_worker_exits_after_two_chapters_and_cannot_take_the_next_job(self):
        self.prepare(more=3)
        self.audition()
        self.batch("--parallel", "1")
        with self.model() as (prompts, _event):
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol")
            self.director_review("worker-001")
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol")
        self.assertEqual(len(prompts), 3)
        state = read_json(self.batch_folder / "state.json")
        self.assertEqual(len(state["jobs"]["worker-002"]["outputs"]), 2)
        self.assertTrue(state["jobs"]["worker-002"]["attempts"][-1]["retired"])
        self.assertEqual(state["jobs"]["worker-003"]["status"], "pending")

    def test_rejected_job_reworks_only_through_a_fresh_worker_and_archives_plan(self):
        self.prepare()
        self.audition()
        self.batch("--parallel", "1")
        with self.model() as (prompts, _event):
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol")
            original = read_json(self.root / "artifacts/arrival/plan.json")
            self.director_review("worker-001", "needs_changes", [{"chapter_id": "arrival", "start_line": 1,
                                                                    "end_line": 1, "at": "sc01#1", "text": "MORE_RESTRAINED_OPENING"}])
            self.cli("batch-run", "--batch", self.batch_path, "--dry-run", "--retry")
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol", "--retry")
        self.assertNotIn("MORE_RESTRAINED_OPENING", prompts[0])
        self.assertIn("MORE_RESTRAINED_OPENING", prompts[1])
        revised = read_json(self.root / "artifacts/arrival/plan.json")
        self.assertEqual(original["scenes"][0]["segments"][0]["text"], revised["scenes"][0]["segments"][0]["text"])
        self.assertEqual(revised["scenes"][0]["segments"][0]["direction"], "Restrained delivery")
        self.assertNotIn("scenes:[", prompts[1])
        state = read_json(self.batch_folder / "state.json")["jobs"]["worker-001"]
        self.assertEqual(len(state["attempts"]), 2)
        self.assertNotEqual(state["attempts"][0]["id"], state["attempts"][1]["id"])
        self.assertTrue(list((self.root / "artifacts/arrival/history").glob("*.json")))

    def test_worker_cannot_run_unleased_or_accept_prompt_drift(self):
        self.prepare()
        self.audition()
        self.batch()
        spec = read_json(self.root / self.batch_path)
        ticket = spec["jobs"][0]["ticket"]["path"]
        with patch("model_client.call_with_retries") as model:
            self.cli("generate", "--chapter", "arrival", "--worker-ticket", ticket, "--worker-attempt", "old", status=1)
        model.assert_not_called()
        # Changing an input policy must fail before model calls, even though
        # policy changes do not require reapproval of the Bible itself.
        data = read_json(self.config)
        data["context_budget"] = {"max_support_chars": 0}
        write_json(self.config, data)
        with self.model() as (prompts, _event):
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol", status=1)
        self.assertEqual(prompts, [])

    def test_render_configuration_change_requires_new_audition(self):
        self.prepare()
        self.audition()
        project = read_json(self.config)
        project["render"]["model"] = "changed-model"
        write_json(self.config, project)
        self.cli("batch-create", "--style-approval", self.approval_path, "--from-chapter", "arrival", "--to-chapter", self.last, status=1)

    def test_rework_preserves_other_chapter_in_two_chapter_worker(self):
        self.prepare(more=3)
        self.audition()
        self.batch("--parallel", "1")
        with self.model() as (prompts, _event):
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol")
            self.director_review("worker-001")
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol")
            state = read_json(self.batch_folder / "state.json")["jobs"]["worker-002"]
            affected, untouched = state["outputs"]
            before = (self.root / untouched["plan"]["path"]).read_bytes()
            count = len(prompts)
            self.director_review("worker-002", "needs_changes", [{"chapter_id": affected["chapter_id"],
                "start_line": 1, "end_line": 1, "at": "sc01#1", "text": "Restrained rework only here"}])
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol", "--retry")
        self.assertEqual(len(prompts) - count, 1)
        self.assertEqual((self.root / untouched["plan"]["path"]).read_bytes(), before)
        self.assertNotIn("DIRECTOR_ONLY_FUTURE_ARC", prompts[-1])

    def test_render_configuration_change_blocks_an_existing_batch(self):
        self.prepare()
        self.audition()
        self.batch()
        data = read_json(self.config)
        data["render"]["model"] = "another-model"
        write_json(self.config, data)
        result = self.cli("batch-run", "--batch", self.batch_path, "--dry-run", status=1)
        self.assertIn("re-audition", result["errors"][0])

    def test_ambiguous_rework_feedback_can_be_corrected_without_sticking_the_job(self):
        self.prepare()
        self.audition()
        self.batch("--parallel", "1")
        with self.model():
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol")
        result = self.director_review("worker-001", "needs_changes", [{"chapter_id": "arrival", "start_line": 1,
                                                                      "end_line": 1, "text": "Ambiguous partial window"}], status=1)
        self.assertIn("explicit at target", result["errors"][0])
        entry = read_json(self.batch_folder / "state.json")["jobs"]["worker-001"]
        self.assertEqual(entry["status"], "awaiting_supervisor")
        self.director_review("worker-001", "needs_changes", [{"chapter_id": "arrival", "start_line": 1,
                                                                 "end_line": 1, "at": "sc01#1", "text": "Exact target"}])
        self.assertEqual(read_json(self.batch_folder / "state.json")["jobs"]["worker-001"]["status"], "needs_changes")

    def test_small_budget_and_invalid_range_fail_without_paid_calls(self):
        self.prepare()
        self.audition()
        with patch("model_client.call_with_retries") as model:
            self.cli("batch-create", "--style-approval", self.approval_path, "--from-chapter", "arrival", "--to-chapter", "loss",
                     "--worker-input-chars", "2000", "--chunk-chars", "25", status=1)
            self.cli("pilot-select", "--from-chapter", "loss", "--to-chapter", "arrival", status=1)
        model.assert_not_called()
        packet = director_packet(Project(self.config), Project(self.config).data["chapters"], 2000)
        self.assertLessEqual(len(compact(packet)), 2000)

    def test_scope_and_stale_director_review_do_not_allow_next_wave(self):
        self.prepare()
        self.audition()
        self.batch("--parallel", "1")
        with self.model():
            self.cli("batch-run", "--batch", self.batch_path, "--engine", "sol")
        self.director_review("worker-001")
        path = self.root / "artifacts/arrival/plan.json"
        plan = read_json(path)
        plan["summary"] = "An unreviewed edit"
        write_json(path, plan)
        self.cli("batch-run", "--batch", self.batch_path, "--dry-run", status=1)

    def test_style_profile_cannot_expand_unbounded_context(self):
        self.prepare()
        write_json(self.root / "style.json", {"id": "long", "direction": "X" * 801})
        self.cli("pilot-build", "--selection", self.selection_path, "--sample", self.selection["samples"][0]["id"],
                 "--style", "style.json", "--dry-run", status=1)

    def test_batch_cannot_expand_beyond_the_auditioned_range(self):
        self.prepare(more=2)
        self.selection_path = self.cli("pilot-select", "--from-chapter", "arrival", "--to-chapter", "loss",
                                       "--count", "2")["artifacts"]["selection"]
        self.selection = read_json(self.root / self.selection_path)
        self.audition()
        result = self.cli("batch-create", "--style-approval", self.approval_path, "--from-chapter", "arrival",
                          "--to-chapter", self.last, status=1)
        self.assertIn("outside the auditioned", result["errors"][0])
