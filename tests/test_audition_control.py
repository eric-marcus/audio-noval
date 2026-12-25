import unittest

import test_pipeline as fixture
from pipeline_contract import Project, file_sha256, read_json, write_json
from audition_control import selected_takes


class AuditionControlTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.PipelineTests("test_cli_stdout_contains_only_json")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.root
        self.cli = self.fixture.cli
        imported = self.fixture.import_plan()
        self.plan = read_json(self.root / imported["artifacts"]["plan"])
        self.plan_sha = imported["metrics"]["plan_sha256"]
        self.run_dirs = []
        for index, payload in enumerate((b"candidate-one", b"candidate-two"), 1):
            directory = self.root / f"artifacts/arrival/renders/audition-{index}"
            directory.mkdir(parents=True)
            audio = directory / "final.wav"
            audio.write_bytes(payload)
            rows = []
            for number, segment in enumerate(self.plan["scenes"][0]["segments"], 1):
                clips = directory / "clips"
                clips.mkdir(exist_ok=True)
                output = clips / f"clip-{number}.wav"
                output.write_bytes(payload + bytes([number]))
                rows.append({"id": f"sc01#{number}", "speaker": segment["speaker"], "status": "ok",
                             "segments": [number], "take": index, "start": number - 1,
                             "duration": 1, "output": output.relative_to(directory).as_posix(),
                             "output_sha256": file_sha256(output)})
            run = {"schema_version": "1.0", "project_id": "harbor-demo", "chapter_id": "arrival",
                   "plan_sha256": self.plan_sha, "source_sha256": self.plan["source"]["sha256"],
                   "status": "ok", "provider": "fish", "model": "fixture", "config": {},
                   "audio": audio.relative_to(self.root).as_posix(), "duration": len(rows),
                   "lufs": None, "runs": rows}
            write_json(directory / "run.json", run)
            self.run_dirs.append(directory.relative_to(self.root).as_posix())

    def create_candidates(self):
        return self.cli("audition-candidates", "--target-run", "sc01#1",
                        "--candidate-run-dir", self.run_dirs[0], "--candidate-run-dir", self.run_dirs[1])

    def compare(self, candidate_set, chosen="candidate-2"):
        return self.cli("audition-compare", "--candidate-set", candidate_set,
                        "--target-run", "sc01#1", "--left", "candidate-1", "--right", "candidate-2",
                        "--left-start", "0", "--left-end", "0.5", "--right-start", "0", "--right-end", "0.5",
                        "--acting-goal", "quiet uncertainty", "--reviewer", "listener fixture", "--chosen", chosen)

    def promote(self, decision, target="sc01#1", status=0):
        return self.cli("audition-promote", "--decision", decision, "--target-run", target, status=status)

    def test_complete_cycle_promotes_only_named_run(self):
        pool = self.create_candidates()
        decision = self.compare(pool["artifacts"]["candidate_set"])
        before = [file_sha256(self.root / path / "run.json") for path in self.run_dirs]
        promoted = self.promote(decision["artifacts"]["decision"])
        receipt = read_json(self.root / promoted["artifacts"]["selection"])
        self.assertEqual(receipt["target_run"], "sc01#1")
        self.assertEqual(receipt["take"], 2)
        selections = selected_takes(Project(self.fixture.config), {"id": "arrival"}, self.plan_sha,
                                    ["sc01#1", "sc01#2"])
        self.assertEqual(selections, ["sc01#1=2"])
        self.assertEqual(before, [file_sha256(self.root / path / "run.json") for path in self.run_dirs])

    def test_rejects_mismatched_pair_target_and_stale_candidate_audio(self):
        pool = self.create_candidates()["artifacts"]["candidate_set"]
        self.cli("audition-compare", "--candidate-set", pool, "--target-run", "other",
                 "--left", "candidate-1", "--right", "candidate-2", "--left-start", "0", "--left-end", "0.5",
                 "--right-start", "0", "--right-end", "0.5", "--acting-goal", "goal", "--reviewer", "reviewer",
                 "--chosen", "candidate-1", status=1)
        changed = self.root / self.run_dirs[0] / "clips/clip-1.wav"
        original = changed.read_bytes()
        changed.write_bytes(original + b"mutated")
        self.cli("audition-compare", "--candidate-set", pool, "--target-run", "sc01#1",
                 "--left", "candidate-1", "--right", "candidate-2", "--left-start", "0", "--left-end", "0.5",
                 "--right-start", "0", "--right-end", "0.5", "--acting-goal", "goal", "--reviewer", "reviewer",
                 "--chosen", "candidate-1", status=1)

    def test_promotion_rejects_run_changed_after_comparison(self):
        pool_path = self.create_candidates()["artifacts"]["candidate_set"]
        decision = self.compare(pool_path)["artifacts"]["decision"]
        run_path = self.root / self.run_dirs[1] / "run.json"
        run = read_json(run_path)
        run["runs"][0]["take"] = 99
        write_json(run_path, run)
        self.promote(decision, status=1)

    def test_rejects_stale_candidate_set_decision_and_wrong_promotion_target(self):
        pool_path = self.create_candidates()["artifacts"]["candidate_set"]
        decision = self.compare(pool_path)["artifacts"]["decision"]
        self.promote(decision, target="sc01#2", status=1)
        data = read_json(self.root / pool_path)
        data["plan_sha256"] = "0" * 64
        write_json(self.root / pool_path, data)
        self.promote(decision, status=1)
