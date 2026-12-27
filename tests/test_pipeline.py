"""Offline contract/integration tests: no TTS credentials, network or models."""
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import audiobook
import fish_audiobook as fish
from pipeline_contract import Project, read_json, sha256, validate_schema, write_json


def offline_routes(case):
    """Synthetic approvals for mock transports only, never use project or account credentials."""
    import time
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    meter = Path(tmp.name) / "fixture.json"
    meter.write_text(json.dumps({"observed_at": time.time(), "remaining_percent": 85, "included_only": True,
        "providers": {name: {"authorized": True, "max_request_microusd": 0, "remaining_microusd": 0}
                      for name in ("sol", "luna", "gemini", "astra", "deepseek", "local")}}))
    env = {"AUDIOBOOK_QUOTA_FILE": str(meter), "AUDIOBOOK_PROVIDER_FILE": str(meter),
           "SOL_MODEL": "offline-sol", "LUNA_MODEL": "offline-luna",
           "SOL_API_KEY": "mock", "LUNA_API_KEY": "mock",
           "SOL_BASE_URL": "http://127.0.0.1:1", "LUNA_BASE_URL": "http://127.0.0.1:1"}
    scoped = patch.dict(os.environ, env)
    scoped.start()
    case.addCleanup(scoped.stop)
    return env


class PipelineTests(unittest.TestCase):
    def setUp(self):
        offline_routes(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "book"
        shutil.copytree(ROOT / "examples" / "minimal", self.root, ignore=shutil.ignore_patterns("artifacts"))
        self.config = self.root / "project.json"

    def cli(self, command, *args, status=0):
        command_args = [command, "--project", str(self.config)]
        if command != "inspect":
            command_args += ["--chapter", "arrival"]
        command_args += list(args)
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = audiobook.main(command_args)
        self.assertEqual(code, status, stream.getvalue())
        result = json.loads(stream.getvalue())
        validate_schema(result, "result")
        if "result" in result["artifacts"]:
            self.assertEqual(read_json(self.root / result["artifacts"]["result"]), result)
        return result

    def import_plan(self):
        return self.cli("import-plan", "--input", "input-plan.json")

    def test_import_validate_preview_and_archive(self):
        imported = self.import_plan()
        path = self.root / imported["artifacts"]["plan"]
        plan = read_json(path)
        validate_schema(plan, "plan")
        self.assertEqual(plan["scenes"][0]["segments"][1]["speaker"], "keeper")
        self.assertEqual(plan["source"]["sha256"], sha256((self.root / "sources/arrival.txt").read_bytes()))
        self.assertEqual(self.cli("validate")["metrics"]["segments"], 3)
        self.assertEqual(self.cli("render", "--dry-run")["metrics"]["to_synthesize"], 3)
        self.cli("render", status=1)  # review SHA required, no network
        self.cli("import-plan", "--input", "input-plan.json", status=1)
        self.cli("import-plan", "--input", "input-plan.json", "--force")
        self.assertTrue(list(path.parent.glob("history/*.json")))

    def test_source_and_voice_drift_block_validation(self):
        result = self.import_plan()
        path = self.root / result["artifacts"]["plan"]
        plan = read_json(path)
        plan["voices"]["keeper"]["id"] = "other"
        write_json(path, plan)
        self.assertIn("voice differs", self.cli("validate", status=1)["errors"][0])
        (self.root / "sources/arrival.txt").write_text("Changed source.")
        self.assertIn("source", self.cli("validate", status=1)["errors"][0])

    def test_invalid_schema_alias_path_and_scene_ids(self):
        original = read_json(self.config)
        for mutate in (
            lambda d: d.update(schema_version="2.0"),
            lambda d: d["chapters"].append(copy.deepcopy(d["chapters"][0])),
            lambda d: d["chapters"][0].update(source="../elsewhere.txt"),
            lambda d: d["aliases"].update(Unknown="missing"),
            lambda d: d.update(output_dir="sources"),
        ):
            data = copy.deepcopy(original)
            mutate(data)
            write_json(self.config, data)
            self.cli("inspect", status=1)
        write_json(self.config, original)
        body = read_json(self.root / "input-plan.json")
        body["scenes"].append(copy.deepcopy(body["scenes"][0]))
        write_json(self.root / "input-plan.json", body)
        self.assertIn("scene IDs", self.cli("import-plan", "--input", "input-plan.json", status=1)["errors"][0])

    def test_dry_generation_is_book_independent(self):
        result = self.cli("generate", "--dry-run")
        prompt = next((self.root / result["artifacts"]["prompts"]).glob("*.txt")).read_text()
        self.assertIn("keeper", prompt)
        self.assertNotIn("郭洵", prompt)
        self.assertNotIn("红药", prompt)
        self.assertFalse((self.root / "artifacts/arrival/plan.json").exists())

    def test_heading_policy_chunk_and_final_coverage(self):
        from chapter_comparison import coverage
        data = read_json(self.config)
        data["chapters"][0]["source_title_line"] = 1
        write_json(self.config, data)
        path = self.root / "sources/arrival.txt"
        raw = "第1章 抵达\r\n\r\n".encode("utf-8-sig") + path.read_bytes()
        path.write_bytes(raw)
        body = read_json(self.root / "input-plan.json")
        pieces = [copy.deepcopy(body) for _ in range(2)]
        pieces[0]["scenes"][0]["segments"] = body["scenes"][0]["segments"][:1]
        pieces[1]["scenes"][0]["segments"] = body["scenes"][0]["segments"][1:]
        with patch("preproduction.ask", side_effect=pieces) as ask:
            result = self.cli("generate", "--resume-chunks", "--chunk-chars", "35")
            self.assertIn("SOURCE arrival:L3-3", ask.call_args_list[0].args[2])
        plan = read_json(self.root / result["artifacts"]["plan"])
        self.assertEqual(plan["source"]["sha256"], sha256(raw))
        self.assertEqual(plan["source_title_line"], 1)
        coverage(raw.decode("utf-8-sig"), plan)
        project = Project(self.config)
        chapter = project.chapter("arrival")
        with self.assertRaisesRegex(ValueError, "heading policy"):
            project.validate_plan(plan, {k:v for k,v in chapter.items() if k != "source_title_line"})
        plan["scenes"].pop()
        plan["voices"].pop("keeper")
        with self.assertRaisesRegex(ValueError, "omits"):
            project.validate_plan(plan, chapter)

    def test_mocked_model_publishes_standard_plan(self):
        body = read_json(self.root / "input-plan.json")
        with patch("model_client.call_with_retries", return_value=json.dumps(body)):
            result = self.cli("generate")
        plan = read_json(self.root / result["artifacts"]["plan"])
        validate_schema(plan, "plan")
        self.assertEqual(plan["title"], "Arrival")

    def test_strict_casting_never_uses_voice_api_or_env_override(self):
        plan = {"voices": {"narrator": {"id": "locked"}},
                "scenes": [{"segments": [{"speaker": "narrator"}]}]}
        with patch.dict(os.environ, {"FISH_VOICE_OVERRIDES": "narrator=other"}), patch.object(fish, "fetch_voices") as api:
            self.assertEqual(fish.resolve_voices(plan, "en", [], strict=True)["narrator"]["id"], "locked")
            api.assert_not_called()
        request = {"format": "wav"}
        self.assertNotEqual(fish.run_key("m", "1", "v", request, "en"),
                            fish.run_key("m", "1", "v", request, "zh"))

    def test_render_adapter_normalizes_output(self):
        data = read_json(self.config)
        data["workflow"] = {"mode": "test", "chapter_ids": ["arrival"]}
        write_json(self.config, data)
        imported = self.import_plan()
        plan_sha = imported["metrics"]["plan_sha256"]
        for returncode in (0, 3):
            out = self.root / "artifacts/arrival/renders" / f"take-{returncode}"
            out.mkdir(parents=True)
            manifest = {"config": {}, "final_output": str(out / "audio.mp3"),
                        "final_duration": 2.0, "final_lufs": -16.0, "scenes": []}
            write_json(out / "manifest.json", manifest)
            proc = subprocess.CompletedProcess([], returncode, f"OUTPUT_DIR={out}\n", "")
            with patch.object(audiobook, "child", return_value=proc) as call:
                result = self.cli("render", "--approved-sha256", plan_sha, status=returncode)
            command = call.call_args.args[0]
            self.assertIn("--strict-voices", command)
            self.assertIn("--expected-plan-sha256", command)
            run = read_json(self.root / result["artifacts"]["run"])
            validate_schema(run, "run")
            self.assertEqual(run["status"], "partial" if returncode else "ok")

    def test_lock_blocks_competing_mutations(self):
        import fcntl
        lock_path = self.root / "artifacts/.locks/arrival.lock"
        lock_path.parent.mkdir(parents=True)
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.cli("import-plan", "--input", "input-plan.json", status=1)
        self.assertIn("already being processed", result["errors"][0])

    def test_reviews_are_bound_to_plan_and_cannot_approve_open_issues(self):
        imported = self.import_plan()
        review = {"schema_version": "1.0", "project_id": "harbor-demo", "chapter_id": "arrival",
                  "plan_sha256": imported["metrics"]["plan_sha256"], "reviewer": "editor",
                  "decision": "needs_changes", "issues": [{"at": "sc01#2", "category": "emotion",
                  "status": "open", "note": "More warmth"}]}
        path = self.root / "feedback.json"
        write_json(path, review)
        self.cli("review", "--input", "feedback.json")
        review["decision"] = "approved"
        write_json(path, review)
        self.cli("review", "--input", "feedback.json", status=1)
        review["issues"][0]["status"] = "accepted"
        write_json(path, review)
        self.cli("review", "--input", "feedback.json")
        review["issues"][0]["at"] = "sc01#999"
        write_json(path, review)
        self.cli("review", "--input", "feedback.json", status=1)

    def test_cli_stdout_contains_only_json(self):
        proc = subprocess.run([sys.executable, str(ROOT / "tools/audiobook.py"), "inspect",
                               "--project", str(self.config)], check=False, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        validate_schema(json.loads(proc.stdout), "result")

    def test_init_is_non_destructive_and_allows_uncast_project(self):
        target = self.root / "new-book"
        stream = io.StringIO()
        args = ["init", str(target), "--id", "new-book", "--title", "New book"]
        with redirect_stdout(stream):
            self.assertEqual(audiobook.main(args), 0)
        validate_schema(json.loads(stream.getvalue()), "result")
        self.assertIsNone(Project(target / "project.json").data["voices"]["narrator"]["id"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(audiobook.main(args), 1)


if __name__ == "__main__":
    unittest.main()
