"""Offline acceptance/version checks; fixtures make no claims of listening quality."""
import copy
import unittest
import wave

import test_pipeline as fixture
from pipeline_contract import file_sha256, read_json, write_json


class ProductionQualityTests(unittest.TestCase):
    cli = fixture.PipelineTests.cli
    import_plan = fixture.PipelineTests.import_plan

    def setUp(self):
        fixture.PipelineTests.setUp(self)
        from director_fixture import prepare_book, approve_script
        from pipeline_contract import Project
        prepare_book(self)
        project = Project(self.config)
        imported = self.import_plan()
        self.plan = read_json(self.root / imported["artifacts"]["plan"])
        self.directory = self.root / "artifacts/arrival/renders/take-1"
        self.directory.mkdir(parents=True)
        self.run_dir = self.directory.relative_to(self.root).as_posix()
        audio = self.directory / "final.wav"
        with wave.open(str(audio), "wb") as stream:
            stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            stream.writeframes(b"\0\0" * 24000)
        rows = [{"id": f"sc01#{i}", "speaker": segment["speaker"], "status": "ok", "segments": [i],
                 "take": 1, "start": i - 1, "duration": 1, "output": f"clip-{i}.wav"}
                for i, segment in enumerate(self.plan["scenes"][0]["segments"], 1)]
        self.run = {"schema_version": "1.0", "project_id": "harbor-demo", "chapter_id": "arrival",
                    "plan_sha256": imported["metrics"]["plan_sha256"], "source_sha256": self.plan["source"]["sha256"],
                    "status": "ok", "provider": "fish", "model": "s3-pro-free", "config": {},
                    "audio": audio.relative_to(self.root).as_posix(), "duration": 3, "lufs": None, "runs": rows}
        self.run["director_approval"] = approve_script(project, project.chapter("arrival"))
        write_json(self.directory / "run.json", self.run)

    def quality_cli(self, command, *options, status=0):
        return self.cli(command, "--run-dir", self.run_dir, *options, status=status)

    def review(self):
        template = self.quality_cli("quality-template")
        review = read_json(self.root / template["artifacts"]["review"])
        review.update(reviewer="human fixture", decision="approved", listened_ranges=[{"start": 0, "end": 3}])
        for check in review["checks"].values():
            check.update(status="pass", note="Offline fixture; no actual listening claim.", evidence=[{"start": 0, "end": 3}])
        write_json(self.root / "listen.json", review)
        return review

    def test_audio_template_has_no_prefilled_approval_and_delivery_requires_listening(self):
        result = self.quality_cli("quality-template")
        path = result["artifacts"]["review"]
        template = read_json(self.root / path)
        self.assertFalse(result["metrics"]["ready"])
        self.assertEqual(template["listened_ranges"], [])
        self.assertTrue(all(c["status"] == "pending" for c in template["checks"].values()))
        self.quality_cli("deliver", "--input", path, status=1)

    def test_full_human_review_delivers_exact_audio_and_provenance(self):
        review = self.review()
        saved = self.quality_cli("listen-review", "--input", "listen.json")
        self.assertTrue(self.quality_cli("quality", "--input", saved["artifacts"]["review"])["metrics"]["ready"])
        delivery = self.quality_cli("deliver", "--input", saved["artifacts"]["review"])
        self.assertEqual(delivery["metrics"]["artistic_status"], "artistic_accepted")
        from execution_control import Ledger
        from pipeline_contract import Project
        summary = Ledger(Project(self.config)).report()
        self.assertEqual(summary["output_hours"], {"artistic_accepted": 3 / 3600})
        self.assertEqual(summary["human_listening"]["unknown_reviews"], 1)
        self.assertEqual(file_sha256(self.root / delivery["artifacts"]["audio"]), review["audio"]["sha256"])
        manifest = read_json(self.root / delivery["artifacts"]["delivery"])
        self.assertEqual(manifest["run_sha256"], review["run_sha256"])
        bundle = (self.root / delivery["artifacts"]["delivery"]).parent
        for filename, key in (("plan.json", "plan_sha256"), ("run.json", "run_sha256"),
                              ("listening-review.json", "review_sha256")):
            self.assertEqual(file_sha256(bundle / filename), manifest[key])

    def test_delivery_preserves_exact_noncanonical_input_bytes(self):
        import json
        # Whitespace is part of SHA bindings even when JSON content is equal.
        run_path = self.directory / "run.json"
        run_path.write_text(json.dumps(self.run))
        self.review()
        path = self.root / "listen.json"
        path.write_text(json.dumps(read_json(path)))
        result = self.quality_cli("deliver", "--input", "listen.json")
        manifest = read_json(self.root / result["artifacts"]["delivery"])
        folder = (self.root / result["artifacts"]["delivery"]).parent
        self.assertEqual((folder / "listening-review.json").read_bytes(), path.read_bytes())
        self.assertEqual(file_sha256(folder / "run.json"), manifest["run_sha256"])

    def test_rerecording_or_changing_selected_take_invalidates_review(self):
        self.review()
        audio = self.root / self.run["audio"]
        original = audio.read_bytes()
        audio.write_bytes(original + b"changed")
        result = self.quality_cli("quality", "--input", "listen.json", status=1)
        self.assertIn("audio changed", result["errors"][0])
        audio.write_bytes(original)
        self.run["runs"][0]["take"] = 2
        write_json(self.directory / "run.json", self.run)
        self.assertIn("run_sha256 changed", self.quality_cli("deliver", "--input", "listen.json", status=1)["errors"][0])

    def test_approval_rejects_gaps_missing_dimensions_pending_checks_and_open_issues(self):
        original = self.review()
        for mutate in (
            lambda r: r.update(listened_ranges=[{"start": 0, "end": 1}, {"start": 2, "end": 3}]),
            lambda r: r["checks"].pop("acting"),
            lambda r: r["checks"]["acting"].update(status="pending"),
            lambda r: r["checks"]["mix"].update(evidence=[]),
            lambda r: r["checks"]["pacing"].update(note=" "),
            lambda r: r.update(issues=[{"run_id": "sc01#2", "category": "acting", "start": 1,
                                       "end": 2, "status": "open", "note": "Needs another take"}]),
        ):
            review = copy.deepcopy(original)
            mutate(review)
            write_json(self.root / "listen.json", review)
            self.quality_cli("listen-review", "--input", "listen.json", status=1)

    def test_timed_issue_maps_back_to_run_and_accepts_needs_changes(self):
        review = self.review()
        review.update(decision="needs_changes", issues=[{"run_id": "sc01#2", "category": "acting", "start": 1,
                                                        "end": 2, "status": "open", "note": "More warmth"}])
        review["checks"]["acting"]["status"] = "fail"
        write_json(self.root / "listen.json", review)
        result = self.quality_cli("listen-review", "--input", "listen.json")
        self.assertFalse(result["metrics"]["ready"])
        self.assertIn("acting", result["metrics"]["blockers"])
        review["issues"][0]["run_id"] = "sc01#999"
        write_json(self.root / "listen.json", review)
        self.quality_cli("listen-review", "--input", "listen.json", status=1)

    def test_partial_or_incomplete_or_reordered_render_cannot_be_approved(self):
        for mutate in (
            lambda r: r.update(status="partial"),
            lambda r: r["runs"].pop(),
            lambda r: r["runs"].reverse(),
            lambda r: r["runs"][0].update(status="failed"),
        ):
            run = copy.deepcopy(self.run)
            mutate(run)
            write_json(self.directory / "run.json", run)
            self.quality_cli("quality-template", status=1)

    def test_review_cannot_reuse_script_only_approval_or_other_chapter_audio(self):
        self.review()
        review = read_json(self.root / "listen.json")
        review.pop("audio")
        write_json(self.root / "listen.json", review)
        self.quality_cli("listen-review", "--input", "listen.json", status=1)
        self.run["chapter_id"] = "another"
        write_json(self.directory / "run.json", self.run)
        self.quality_cli("quality-template", status=1)

    def test_changed_plan_and_out_of_bounds_or_unheard_evidence_are_rejected(self):
        original = self.review()
        for mutate in (
            lambda r: r["checks"]["acting"].update(evidence=[{"start": 2, "end": 4}]),
            lambda r: r["checks"]["acting"].update(evidence=[{"start": 1, "end": 1}]),
            lambda r: r.update(listened_ranges=[{"start": 0, "end": 1}]),
        ):
            review = copy.deepcopy(original)
            mutate(review)
            write_json(self.root / "listen.json", review)
            self.quality_cli("listen-review", "--input", "listen.json", status=1)
        self.plan["summary"] = "A revised plan"
        write_json(self.root / "artifacts/arrival/plan.json", self.plan)
        result = self.quality_cli("quality-template", status=1)
        self.assertIn("plan_sha256", result["errors"][0])
