"""Offline scoped casting with real workflow artifacts and simulated synthesis."""
import io
import json
import shutil
import sys
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import astra_audio
import audiobook
from casting import distinct_matching
import fish_audiobook
from pipeline_contract import Project, file_sha256, read_json, validate_schema, write_json
from preproduction import analysis_path, wrap


class CastingTests(unittest.TestCase):
    def setUp(self):
        from test_pipeline import offline_routes
        offline_routes(self)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "book"
        shutil.copytree(ROOT / "examples/minimal", self.root, ignore=shutil.ignore_patterns("artifacts"))
        self.config = self.root / "project.json"
        project = Project(self.config)
        chapter = project.chapter("arrival")
        line = project.source(chapter)[1].splitlines()[0]
        evidence = {"chapter_id": "arrival", "start_line": 1, "end_line": 1, "quote": line}
        profiles = {"keeper": "Low register, deliberate pace", "traveler": "Clear alto, quick pace"}
        characters = [{"name": role, "aliases": ["gatekeeper"] if role == "keeper" else [],
                       "traits": [], "state_before": "waiting", "state_after": "alarmed", "relationships": [],
                       "knowledge": [], "voice_profile": profile, "evidence": [evidence]}
                      for role, profile in profiles.items()]
        body = {"summary": "An arrival at the harbor", "beats": [{"id": "b1", "event": "They meet at the harbor",
                    "emotion": "calm", "tension": 2, "evidence": [evidence]}], "characters": characters,
                "threads": [], "pronunciations": [], "uncertainties": []}
        write_json(analysis_path(project, "chapter", "arrival"), wrap(project, "chapter", "arrival", [chapter], body))
        self.voice_ids = ["fish-narration", "fish-alpha", "fish-bravo", "fish-charlie"]
        self.evidence = self.root / "fish-response.json"
        write_json(self.evidence, {"items": [{"_id": identity, "state": "trained"} for identity in self.voice_ids]})
        self.catalog = self.root / "shortlist.json"
        write_json(self.catalog, {"schema_version": "1.0", "method": "api-recommended", "note": "Offline Fish fixture",
                   "voices": [{"id": identity, "title": identity, "description": f"Profile {identity}",
                               "evidence": {"path": self.evidence.name, "sha256": file_sha256(self.evidence)}}
                              for identity in self.voice_ids], "roles": {"narrator": {"candidates": [self.voice_ids[0]]},
                               "keeper": {"candidates": self.voice_ids[1:3]},
                               "traveler": {"candidates": [self.voice_ids[1], self.voice_ids[3]]}}})

    def cli(self, command, *options, status=0):
        output = io.StringIO()
        with redirect_stdout(output):
            code = audiobook.main([command, "--project", str(self.config), *options])
        result = json.loads(output.getvalue())
        self.assertEqual(code, status, result)
        validate_schema(result, "result")
        return result

    def plan(self):
        return self.cli("casting-plan", "--input", self.catalog.name, "--from-chapter", "arrival", "--to-chapter", "arrival")["artifacts"]["casting_plan"]

    def wav(self, text, ids, language, model, request, *, max_attempts):
        self.assertEqual((model, request["format"], max_attempts), ("s3-pro-free", "wav", 1))
        self.assertIn("[firm warning]", text)
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wave_file:
            wave_file.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            amplitude = 500 + 200 * self.voice_ids.index(ids[0])
            wave_file.writeframes((amplitude.to_bytes(2, "little", signed=True) + (-amplitude).to_bytes(2, "little", signed=True)) * 22050)
        return audio.getvalue(), [1]

    def auditions(self, plan):
        with patch.object(fish_audiobook, "api_key", return_value="offline"), patch.object(fish_audiobook, "synthesize", side_effect=self.wav):
            return self.cli("casting-audition", "--plan", plan, "--execute")["artifacts"]["auditions"]

    def score_sheet(self, audition_ref, plan_ref):
        packet = self.cli("casting-score", "--auditions", audition_ref)
        self.assertFalse(packet["metrics"]["scored"])
        blind = read_json(self.root / packet["artifacts"]["blind_guide"])
        self.assertTrue(all(identity not in json.dumps(blind) for identity in self.voice_ids))
        template = read_json(self.root / packet["artifacts"]["score_template"])
        template["reviewer"] = "Offline evaluator"
        entries = {entry["slot"]: entry for entry in read_json(self.root / plan_ref)["entries"]}
        for candidate in template["candidates"]:
            identity = entries[candidate["slot"]]["voice"]["id"]
            candidate.update(fit=5 if identity == "fish-alpha" else 4, range=4, clarity=4, consistency=4)
            for trial, (start, end) in zip(candidate["trials"], ((0, .4), (.5, .9))):
                trial.update(start=start, end=end, note="Clearly differentiated pace")
        for row in template["comparisons"]:
            pair = {entries[slot]["voice"]["id"] for slot in row["slots"]}
            row.update(distinctness=1 if pair == {"fish-alpha", "fish-charlie"} else 4, note="Register and pace")
        return template

    def test_imported_scores_select_joint_ensemble_and_import_to_test_workflow(self):
        plan = self.plan()
        original = self.config.read_bytes()
        with patch.object(fish_audiobook, "synthesize") as synth:
            preview = self.cli("casting-audition", "--plan", plan)
        synth.assert_not_called()
        self.assertEqual(preview["status"], "dry_run")
        self.assertEqual((preview["metrics"]["slots"], preview["metrics"]["pending"]), (5, 4))
        auditions = self.auditions(plan)
        scores = self.score_sheet(auditions, plan)
        write_json(self.root / "scores.json", scores)
        imported = self.cli("casting-score", "--auditions", auditions, "--input", "scores.json")
        result = self.cli("casting-select", "--auditions", auditions, "--scores", imported["artifacts"]["scores"])
        recommendation = read_json(self.root / result["artifacts"]["recommendation"])
        self.assertFalse(recommendation["production_approval"])
        self.assertEqual(recommendation["assignments"]["keeper"]["candidate"]["id"], "fish-bravo")
        self.assertEqual(recommendation["assignments"]["traveler"]["candidate"]["id"], "fish-alpha")
        self.assertEqual(self.config.read_bytes(), original)
        self.cli("set-workflow", "--mode", "test", "--from-chapter", "arrival", "--to-chapter", "arrival",
                 "--input", result["artifacts"]["test_casting"])
        self.assertEqual(Project(self.config).aliases["gatekeeper"], "keeper")

    def test_quota_checkpoints_and_resume_only_spends_pending_requests(self):
        plan = self.plan()
        with patch.object(fish_audiobook, "api_key", return_value="offline"), patch.object(fish_audiobook, "synthesize") as synth:
            synth.side_effect = [self.wav("[firm warning]", ["fish-alpha"], "en", "s3-pro-free", {"format": "wav"}, max_attempts=1),
                                 fish_audiobook.SceneError("HTTP 429: quota")]
            partial = self.cli("casting-audition", "--plan", plan, "--execute", status=3)
            self.assertEqual(synth.call_count, 2)
        self.assertEqual(partial["metrics"]["blocked"], "quota_or_rate_limit")
        self.assertEqual(partial["metrics"]["pending"], 3)
        self.cli("casting-score", "--auditions", partial["artifacts"]["auditions"], status=1)
        with patch.object(fish_audiobook, "api_key", return_value="offline"), patch.object(fish_audiobook, "synthesize", side_effect=self.wav) as synth:
            limited = self.cli("casting-audition", "--plan", plan, "--execute", "--max-requests", "1", status=3)
            self.assertEqual(limited["metrics"]["blocked"], "request_budget")
            self.assertEqual(synth.call_count, 1)
        auditions = self.auditions(plan)
        with patch.object(fish_audiobook, "synthesize") as synth:
            cached = self.cli("casting-audition", "--plan", plan, "--execute", "--max-requests", "0")
        synth.assert_not_called()
        self.assertEqual(cached["artifacts"]["auditions"], auditions)
        self.assertEqual(cached["metrics"]["cache_hits"], 4)

    def test_invalid_provider_evidence_and_modified_audio_are_rejected(self):
        plan = self.plan()
        auditions = self.auditions(plan)
        scores = self.score_sheet(auditions, plan)
        scores["candidates"][0]["trials"][0]["end"] = 100
        write_json(self.root / "bad-scores.json", scores)
        error = self.cli("casting-score", "--auditions", auditions, "--input", "bad-scores.json", status=1)
        self.assertIn("outside the clip", error["errors"][0])
        audio = self.root / read_json(self.root / auditions)["clips"][0]["audio"]["path"]
        audio.write_bytes(b"replaced")
        error = self.cli("casting-score", "--auditions", auditions, status=1)
        self.assertIn("audio SHA changed", error["errors"][0])
        write_json(self.evidence, {"items": []})
        error = self.cli("casting-audition", "--plan", plan, status=1)
        self.assertIn("voice ID evidence SHA changed", error["errors"][0])
        catalog = read_json(self.catalog)
        for voice in catalog["voices"]:
            voice["evidence"]["sha256"] = file_sha256(self.evidence)
        write_json(self.catalog, catalog)
        error = self.cli("casting-plan", "--input", self.catalog.name, "--from-chapter", "arrival", "--to-chapter", "arrival", status=1)
        self.assertIn("absent from trained provider evidence", error["errors"][0])

    def test_audition_crop_preserves_original_and_binds_excerpt(self):
        from casting import bounded_clip
        from preproduction import file_ref
        project = Project(self.config)
        original = self.root / "long.wav"
        with wave.open(str(original), "wb") as audio:
            audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            audio.writeframes(b"\x00\x02\x00\xfe" * (22050 * 18))
        clip = {"duration": 18, "audio": file_ref(project, original)}
        cropped = bounded_clip(project, clip)
        self.assertEqual(cropped["duration"], 15)
        self.assertEqual(cropped, bounded_clip(project, clip))
        self.assertNotEqual(cropped["audio"]["sha256"], clip["audio"]["sha256"])
        self.assertEqual(file_sha256(original), clip["audio"]["sha256"])

    def test_astra_is_blind_budgeted_and_cached(self):
        plan = self.plan()
        auditions = self.auditions(plan)
        template = self.score_sheet(auditions, plan)

        def evaluate(prompt, paths, **kwargs):
            self.assertFalse(any(identity in prompt for identity in self.voice_ids))
            self.assertEqual(len(paths), 5)
            self.assertTrue(all(path.read_bytes().startswith(b"RIFF") for path in paths))
            if kwargs.get("before_send"):
                kwargs["before_send"]()
            return {key: template[key] for key in ("candidates", "comparisons")}

        with patch.object(astra_audio, "evaluate", side_effect=evaluate) as astra:
            low = self.cli("casting-score", "--auditions", auditions, "--astra", "--max-audio-seconds", "1", status=1)
            self.assertIn("exceeds", low["errors"][0])
            astra.assert_not_called()
            paid = self.cli("casting-score", "--auditions", auditions, "--astra", "--max-audio-seconds", "5")
            self.assertEqual(paid["metrics"]["astra_requests"], 1)
            cached = self.cli("casting-score", "--auditions", auditions, "--astra", "--max-audio-seconds", "1")
            self.assertTrue(cached["metrics"]["astra_cache_hit"])
            self.assertEqual(paid["artifacts"]["scores"], cached["artifacts"]["scores"])
            astra.assert_called_once()

    def test_automatic_shortlists_reserve_distinct_provider_ids(self):
        catalog = read_json(self.catalog)
        catalog.pop("roles")
        write_json(self.catalog, catalog)
        result = self.cli("casting-plan", "--input", self.catalog.name, "--from-chapter", "arrival", "--to-chapter", "arrival",
                          "--max-candidates", "1")
        rows = read_json(self.root / result["artifacts"]["casting_plan"])["entries"]
        self.assertEqual(len({entry["voice"]["id"] for entry in rows}), 3)
        self.assertEqual(distinct_matching({"a": ["1", "2"], "b": ["2", "3"], "c": ["1", "2"]}),
                         {"a": "1", "b": "3", "c": "2"})
        catalog["roles"] = {role: {"candidates": ["fish-alpha"]} for role in ("narrator", "keeper", "traveler")}
        write_json(self.catalog, catalog)
        error = self.cli("casting-plan", "--input", self.catalog.name, "--from-chapter", "arrival", "--to-chapter", "arrival", status=1)
        self.assertIn("cannot assign a distinct voice ID", error["errors"][0])

    def test_production_range_publishes_advisory_ensemble_for_three_chapters(self):
        project = Project(self.config)
        original = project.chapter("arrival")
        raw, _ = project.source(original)
        for name in ("departure", "return"):
            source = self.root / "sources" / f"{name}.txt"
            source.write_bytes(raw)
            project.data["chapters"].append({"id": name, "title": name, "source": source.relative_to(self.root).as_posix()})
        write_json(self.config, project.data)
        project = Project(self.config)
        for chapter in project.data["chapters"][1:]:
            name = chapter["id"]
            analysis = read_json(analysis_path(project, "chapter", "arrival"))
            for item in (*analysis["characters"], *analysis["beats"]):
                for ref in item["evidence"]:
                    ref["chapter_id"] = name
            write_json(analysis_path(project, "chapter", name), wrap(project, "chapter", name, [chapter], analysis))
        plan = self.cli("casting-plan", "--input", self.catalog.name, "--from-chapter", "arrival", "--to-chapter", "return")["artifacts"]["casting_plan"]
        auditions = self.auditions(plan)
        write_json(self.root / "scores.json", self.score_sheet(auditions, plan))
        result = self.cli("casting-select", "--auditions", auditions, "--scores", "scores.json")
        self.assertEqual(result["metrics"]["chapter_ids"], ["arrival", "departure", "return"])
        self.assertFalse(result["metrics"]["production_approval"])
        self.assertIn("recommendation", result["artifacts"])
        self.assertNotIn("test_casting", result["artifacts"])


if __name__ == "__main__":
    unittest.main()
