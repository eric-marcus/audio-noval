"""Offline machine QC evidence from generated WAV fixtures and mocked Gemini."""

import array
import base64
import io
import json
import math
import os
import shutil
import subprocess
import sys
import unittest
import urllib.error
import wave
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import test_pipeline as fixture
import gemini_audio
import local_asr
import machine_quality
from fish_audiobook import plan_runs
from pipeline_contract import Project, file_sha256, read_json, write_json
from scene_direction import focus_runs


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class MachineQualityTests(unittest.TestCase):
    cli = fixture.PipelineTests.cli
    import_plan = fixture.PipelineTests.import_plan

    def setUp(self):
        fixture.PipelineTests.setUp(self)
        self.import_plan()
        self.project = Project(self.config)
        self.chapter = self.project.chapter("arrival")
        self.plan_path = self.project.plan_path(self.chapter)
        self.plan = read_json(self.plan_path)
        self.plan["scenes"][0]["performance"] = {
            "beat": "turn", "opening_emotion": "curious", "closing_emotion": "resolute",
            "tension_start": 2, "tension_end": 4, "pivot_segment": 2,
            "roles": [{"speaker": "keeper", "subtext": "Wants the visitor to stay."}]}
        write_json(self.plan_path, self.plan)
        self.directory = self.plan_path.parent / "renders" / "fixture"
        self.directory.mkdir(parents=True)
        self.audio = self.directory / "final.wav"
        self.rows = [{**{key: row[key] for key in ("id", "speaker", "segments")},
                      "start": i, "duration": 1, "status": "ok", "take": 1, "output": f"clip-{i}.wav"}
                     for i, row in enumerate(plan_runs(self.plan, True))]
        self.clean = self._wav()
        self.publish(self.clean)
        self.script = self.root / "asr_fixture.py"
        self.script.write_text('''import array, json, sys, wave
mode, clips, path = sys.argv[1:]
if mode == "secret":
    import os
    assert not os.environ.get("OPENAI_API_KEY")
with wave.open(path, "rb") as audio:
    assert audio.getframerate() == 16000 and audio.getnchannels() == 1
    assert audio.getnframes() == 16000
    pcm = array.array("h", audio.readframes(audio.getnframes()))
hz = sum(a <= 0 < b for a, b in zip(pcm, pcm[1:]))
index = min(range(3), key=lambda i: abs(hz - 110 * (i + 1)))
answers = json.loads(clips)
if mode == "omit" and index == 1:
    answers[index] = ""
if mode == "invalid":
    print("{ invalid JSON")
else:
    print(json.dumps({"text": answers[index], "confidence": 0.99}))
''', encoding="utf-8")

    def _wav(self, change=None, length=3):
        rate = 8000
        samples = array.array("h")
        for frame in range(length * rate):
            index = frame // rate
            value = int(13000 * math.sin(2 * math.pi * (index + 1) * 110 * frame / rate))
            samples.append(change(frame / rate, value) if change else value)
        data = io.BytesIO()
        with wave.open(data, "wb") as stream:
            stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            stream.writeframes(samples.tobytes())
        return data.getvalue()

    def publish(self, audio):
        self.audio.write_bytes(audio)
        shutil.copyfile(self.plan_path, self.directory / "plan.json")
        self.manifest = {"manifest_version": 3, "rework_status": "complete",
                         "plan_sha256": file_sha256(self.plan_path), "model": "s3-pro-free",
                         "audio_file": self.audio.name, "audio_sha256": file_sha256(self.audio),
                         "config": {}, "final_duration": 3, "scenes": self.rows}
        write_json(self.directory / "manifest.json", self.manifest)
        self.run_record = {"schema_version": "1.0", "project_id": self.project.id, "chapter_id": self.chapter["id"],
                           "plan_sha256": self.manifest["plan_sha256"], "source_sha256": self.plan["source"]["sha256"],
                           "status": "ok", "provider": "fish", "model": "s3-pro-free", "config": {},
                           "audio": self.audio.relative_to(self.root).as_posix(), "duration": 3, "lufs": None,
                           "render_manifest_sha256": file_sha256(self.directory / "manifest.json"), "runs": self.rows}
        write_json(self.directory / "run.json", self.run_record)

    def command(self, mode="good"):
        clips = [row["text"] for row in plan_runs(self.plan, True)]
        return [sys.executable, str(self.script), mode, json.dumps(clips), "{audio}"]

    def assess(self, **options):
        options.setdefault("focus", [])
        return machine_quality.assess(self.project, self.chapter, self.directory, **options)

    def select(self, *indexes):
        return [{"run_id": self.rows[i]["id"], "reason": "Check the emotional turning point."} for i in indexes]

    def declare_span(self):
        span = {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3}
        self.plan["scenes"][0]["performance"].update(
            review_span=span, delivery_exception="Use the existing unhurried delivery for the greeting.")
        write_json(self.plan_path, self.plan)
        self.publish(self.clean)
        return span

    def test_objective_checks_decode_full_audio_and_report_sample_metrics(self):
        report = self.assess()
        self.assertEqual(report["status"], "review")
        self.assertEqual([i["code"] for i in report["issues"]], ["asr_not_configured"])
        objective = report["tiers"]["objective"]
        self.assertEqual(objective["status"], "pass")
        self.assertEqual(objective["covered_runs"], 3)
        self.assertAlmostEqual(objective["duration_seconds"], 3)
        self.assertEqual(objective["silence_ranges"], [])
        self.assertEqual(objective["clipped_samples"], 0)
        self.assertLess(objective["integrated_lufs"], 0)
        self.assertLess(objective["true_peak_dbtp"], 0)
        self.assertEqual(report["audio"]["sha256"], file_sha256(self.audio))
        self.assertEqual(report["tiers"]["gemini"]["status"], "not_needed")

    def test_seam_jump_and_missing_asr_block_art_without_autorepair(self):
        self.publish(self._wav(lambda t, v: -29000 if t == 7999 / 8000 else 29000 if t == 1 else v))
        report = self.assess(focus=self.select(1), gemini_seconds=3)
        self.assertIn("seam_jump", [issue["code"] for issue in report["issues"]])
        self.assertEqual(report["tiers"]["gemini"]["status"], "blocked")

    def test_objective_localizes_silent_and_clipped_runs(self):
        self.publish(self._wav(lambda time, value: 0 if 1 <= time < 2 else (
            32767 if 2.5 <= time < 2.6 else value)))
        report = self.assess()
        self.assertEqual(report["status"], "fail")
        issue = {item["code"]: item for item in report["issues"]}
        self.assertEqual(issue["mostly_silent_run"]["run_id"], self.rows[1]["id"])
        self.assertTrue(issue["mostly_silent_run"]["retryable"])
        self.assertEqual(issue["clipping"]["run_id"], self.rows[2]["id"])
        self.assertLessEqual(issue["clipping"]["start"], 2.5)
        self.assertGreaterEqual(issue["clipping"]["end"], 2.59)
        self.assertGreater(report["tiers"]["objective"]["clipped_samples"], 0)

    def test_invalid_audio_and_short_render_fail_without_paid_call(self):
        for audio, code in ((b"not audio", "unreadable_audio"), (self._wav(length=2), "duration_mismatch")):
            with self.subTest(code=code):
                self.publish(audio)
                with patch("gemini_audio.evaluate") as evaluate:
                    report = self.assess(asr_command=self.command(), gemini_seconds=20, focus=self.select(0))
                    evaluate.assert_not_called()
                self.assertEqual(report["status"], "fail")
                self.assertIn(code, [item["code"] for item in report["issues"]])
                self.assertEqual(report["tiers"]["asr"]["status"], "blocked")

    def test_asr_matches_actual_run_audio_and_detects_a_confident_omission(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "never-pass-to-asr"}):
            report = self.assess(asr_command=self.command("secret"))
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["tiers"]["asr"]["covered_runs"], 3)
        self.assertEqual(report["technical_status"], "technical_candidate")
        self.assertEqual(report["artistic_status"], "pending")
        report = self.assess(asr_command=self.command("omit"))
        self.assertEqual(report["technical_status"], "needs_review")
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["issues"][0]["run_id"], self.rows[1]["id"])
        self.assertEqual(report["issues"][0]["code"], "asr_fidelity")
        self.assertTrue(report["issues"][0]["retryable"])
        self.assertEqual(report["tiers"]["asr"]["coverage"][1]["changes"][0]["kind"], "omission")

    def test_unavailable_asr_is_review_and_keeps_objective_evidence(self):
        for command in (["/missing/asr"], self.command("invalid")):
            report = self.assess(asr_command=command)
            self.assertEqual(report["status"], "review")
            self.assertEqual(report["tiers"]["objective"]["covered_runs"], 3)
            self.assertEqual(report["tiers"]["asr"]["covered_runs"], 0)
            self.assertEqual(report["issues"][0]["code"], "asr_unavailable")

    def test_whisper_adapter_cache_reuses_only_identical_audio_and_model(self):
        binary, model, log = self.root / "whisper-cli", self.root / "model.bin", self.root / "asr-calls.log"
        model.write_bytes(b"local model fixture")
        script = f"#!{sys.executable}\n" + '''import array, json, sys, wave
from pathlib import Path
args = sys.argv[1:]
clip = args[args.index("-f") + 1]
with wave.open(clip, "rb") as stream:
    pcm = array.array("h", stream.readframes(stream.getnframes()))
hz = sum(a <= 0 < b for a, b in zip(pcm, pcm[1:]))
index = min(range(3), key=lambda i: abs(hz - 110 * (i + 1)))
output = Path(args[args.index("-of") + 1] + ".json")
'''
        answers = [row["text"] for row in plan_runs(self.plan, True)]
        script += (f"with Path({str(log)!r}).open('a') as stream: stream.write('call\\n')\n"
                   f"output.write_text(json.dumps({{'transcription': [{{'text': {answers!r}[index]}}]}}))\n")
        binary.write_text(script, encoding="utf-8")
        binary.chmod(0o755)
        command = [sys.executable, str(Path(local_asr.__file__)), "--model", str(model),
                   "--binary", str(binary), "{audio}"]
        for appends, cache in ((3, [False, False, False]), (3, [True, True, True])):
            report = self.assess(asr_command=command)
            self.assertEqual(report["status"], "pass")
            self.assertEqual(len(log.read_text().splitlines()), appends)
            self.assertEqual([row["cached"] for row in report["tiers"]["asr"]["coverage"]], cache)
        self.publish(self._wav(lambda time, value: value // 2 if 0.3 < time < 0.6 else value))
        report = self.assess(asr_command=command)
        self.assertEqual([row["cached"] for row in report["tiers"]["asr"]["coverage"]], [False, True, True])
        self.assertEqual(len(log.read_text().splitlines()), 4)
        model.write_bytes(b"a different local model")
        report = self.assess(asr_command=command)
        self.assertEqual([row["cached"] for row in report["tiers"]["asr"]["coverage"]], [False, False, False])
        self.assertEqual(len(log.read_text().splitlines()), 7)

    def test_render_and_audio_hashes_reject_stale_inputs(self):
        self.audio.write_bytes(self.clean + b"changed")
        with self.assertRaisesRegex(ValueError, "published hash"):
            self.assess()
        self.audio.write_bytes(self.clean)
        self.run_record["runs"][0]["duration"] = 0.5
        write_json(self.directory / "run.json", self.run_record)
        with self.assertRaisesRegex(ValueError, "published manifest"):
            self.assess()
        self.publish(self.clean)
        changed = read_json(self.plan_path)
        changed["title"] += " changed"
        write_json(self.plan_path, changed)
        with self.assertRaisesRegex(ValueError, "current plan"):
            self.assess()

    @staticmethod
    def api_response(judgment):
        judgment.setdefault("dimensions", dict.fromkeys(gemini_audio.DIMENSIONS, "evidence"))
        return io.BytesIO(json.dumps({"modelVersion": gemini_audio.MODEL, "usageMetadata": {"totalTokenCount": 50},
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(judgment)}]}}]}).encode())

    def test_cli_and_local_gates_prevent_premature_art_review(self):
        with patch("gemini_audio.evaluate") as evaluate:
            result = self.cli("machine-qc", "--run-dir", str(self.directory.relative_to(self.root)),
                              "--gemini-seconds", "20", status=3)
            evidence = read_json(self.root / result["artifacts"]["machine_review"])
            self.assertEqual(evidence["tiers"]["gemini"]["status"], "blocked")
            self.assertAlmostEqual(evidence["tiers"]["objective"]["coverage"][1]["f0_median_hz"], 220, delta=3)
            mismatch = self.assess(asr_command=self.command("omit"), focus=self.select(0), gemini_seconds=20)
            self.assertEqual(mismatch["tiers"]["gemini"]["status"], "blocked")
            evaluate.assert_not_called()

    def test_full_review_requires_exact_audio_and_enough_seconds(self):
        self.declare_span()
        sha = file_sha256(self.audio)
        with self.assertRaisesRegex(ValueError, "exact final audio"):
            self.assess(full_sha="wrong", gemini_seconds=3)
        with self.assertRaisesRegex(ValueError, "explicit budget"):
            self.assess(full_sha=sha, gemini_seconds=2)

        def review(prompt, paths, before_send):
            before_send()
            self.assertNotIn("pronunciations", prompt)
            self.assertIn("progression", prompt)
            return {"model_version": gemini_audio.MODEL, "verdict": "pass", "findings": [], "dimensions": dict.fromkeys(gemini_audio.DIMENSIONS, "ok")}

        with patch("gemini_audio.evaluate", side_effect=review) as evaluate:
            report = self.assess(asr_command=self.command(), full_sha=sha, focus=None, gemini_seconds=3)
            self.assertEqual(evaluate.call_count, 3)
            self.assertEqual(report["tiers"]["gemini"]["charged_seconds"], 3)
            self.assertNotIn("review_windows", report["tiers"]["gemini"])
            self.assertEqual(report["status"], "pass")

    def test_scene_window_uses_full_wav_and_times_findings_on_the_affected_run(self):
        span = self.declare_span()
        ids = [row["id"] for row in self.rows]
        reserved = []

        def review(prompt, path, before_send):
            before_send()
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getnframes(), 48000)
            context = json.loads(prompt.rsplit("\n", 1)[-1])
            self.assertEqual(context["review_span"], span)
            self.assertEqual(context["target_runs"], ids)
            self.assertEqual(context["anchor_runs"], dict(zip(span, ids)))
            self.assertEqual([row["start"] for row in context["runs"]], [0, 1, 2])
            self.assertEqual([row["segments"] for row in context["runs"]], [[1], [2], [3]])
            return {"model_version": gemini_audio.MODEL, "verdict": "review",
                    "dimensions": dict.fromkeys(gemini_audio.DIMENSIONS, "ok"),
                    "findings": [{"category": "emotion", "reason": "Check the response.", "start": 2, "end": 2.8}]}

        with patch.dict(machine_quality.POLICY, {"chapter_fraction": 1}), \
                patch("gemini_audio.evaluate", side_effect=review) as evaluate:
            report = self.assess(asr_command=self.command(), focus=None, gemini_seconds=3, reserve_seconds=reserved.append)
            evaluate.assert_called_once()
            self.assertEqual(reserved, [3])
            tier = report["tiers"]["gemini"]
            self.assertEqual(tier["coverage"][0]["run_ids"], ids)
            self.assertEqual(tier["review_windows"][0]["status"], "covered")
            self.assertEqual(tier["covered_runs"], 3)
            self.assertEqual(report["issues"][0]["run_id"], ids[-1])
            report = self.assess(asr_command=self.command(), focus=None, gemini_seconds=3)
            self.assertTrue(report["tiers"]["gemini"]["coverage"][0]["cached"])
            evaluate.assert_called_once()
        with patch.dict(machine_quality.POLICY, {"chapter_fraction": 1}), \
                patch("machine_quality._cached_judgment") as cache:
            report = self.assess(asr_command=self.command(), focus=None, gemini_seconds=2)
            cache.assert_not_called()
            self.assertEqual(report["issues"][0]["evidence_code"], "request_budget")
            self.assertEqual(report["tiers"]["gemini"]["coverage"], [])

    def test_scene_window_above_spot_limit_uses_no_cache_or_request(self):
        self.declare_span()
        with patch("machine_quality._cached_judgment") as cache:
            report = self.assess(asr_command=self.command(), focus=None, gemini_seconds=30)
            cache.assert_not_called()
        tier = report["tiers"]["gemini"]
        self.assertEqual(tier["status"], "review")
        self.assertEqual(tier["charged_seconds"], 0)
        self.assertEqual(tier["coverage"], [])
        self.assertEqual(tier["review_windows"][0]["status"], "insufficient_evidence")
        self.assertEqual(report["issues"][0]["code"], "gemini_insufficient_evidence")
        self.assertEqual(report["issues"][0]["evidence_code"], "spot_limit")

    def test_explicit_scene_focus_requires_run_ids(self):
        self.declare_span()
        selection = focus_runs(self.plan, self.run_record)
        selection[0].pop("run_ids")
        with self.assertRaisesRegex(ValueError, "must list its render run IDs"):
            self.assess(focus=selection)

    def test_quota_pause_keeps_evidence_and_does_not_debit_batch(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture", "AUDIOBOOK_REQUIRE_QUOTA_METER": "1",
                                      "PATH": os.environ["PATH"]}, clear=True), \
                patch("gemini_audio.urllib.request.build_opener") as factory:
            reserved = []
            report = self.assess(asr_command=self.command(), focus=self.select(1),
                                 gemini_seconds=20, reserve_seconds=reserved.append)
            factory.assert_not_called()
            self.assertEqual(reserved, [])
            self.assertIn("quota_unknown", report["tiers"]["gemini"]["paused"])
            self.assertEqual(report["tiers"]["asr"]["covered_runs"], 3)

    def test_gemini_priority_budget_live_wire_and_cache_reuse(self):
        selected, reserved = self.select(1, 0), []
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-api-key", "PATH": os.environ["PATH"],
                                      "AUDIOBOOK_QUOTA_FILE": os.environ["AUDIOBOOK_QUOTA_FILE"],
                                      "AUDIOBOOK_PROVIDER_FILE": os.environ["AUDIOBOOK_PROVIDER_FILE"]}, clear=True), \
                patch("gemini_audio.urllib.request.build_opener") as factory:
            opener = factory.return_value
            opener.open.return_value = self.api_response({"verdict": "pass", "findings": []})
            report = self.assess(asr_command=self.command(), focus=selected, gemini_seconds=3,
                                 reserve_seconds=reserved.append)
            opener.open.assert_called_once()
            request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, gemini_audio.URL)
        self.assertEqual(request.get_header("X-goog-api-key"), "fixture-api-key")
        body = json.loads(request.data)
        self.assertEqual(body["generationConfig"]["thinkingConfig"]["thinkingLevel"], "MINIMAL")
        self.assertEqual(report["tiers"]["gemini"]["new_request_usage"], [{"totalTokenCount": 50}])
        self.assertEqual(report["tiers"]["gemini"]["coverage"][0]["model_version"], gemini_audio.MODEL)
        self.assertEqual(set(report["tiers"]["gemini"]["coverage"][0]["dimensions"]), set(gemini_audio.DIMENSIONS))
        self.assertEqual(report["codex_review"]["mode"], "text_only")
        content = body["contents"][0]["parts"]
        self.assertIn("Wants the visitor to stay.", content[0]["text"])
        self.assertIn('"tension_start": 2', content[0]["text"])
        self.assertIn("resolute", content[0]["text"])
        self.assertEqual(content[1]["inlineData"]["mimeType"], "audio/wav")
        data = content[1]["inlineData"]["data"]
        with wave.open(io.BytesIO(base64.b64decode(data)), "rb") as clip:
            self.assertEqual(clip.getnframes(), 6000)
            self.assertTrue(any(clip.readframes(clip.getnframes())))
        self.assertEqual(reserved, [0.375])
        self.assertEqual(report["tiers"]["gemini"]["charged_seconds"], 0.375)
        self.assertEqual(report["tiers"]["gemini"]["coverage"][0]["run_id"], self.rows[1]["id"])
        self.assertEqual(report["issues"][0]["code"], "gemini_budget_exhausted")
        self.assertEqual(report["issues"][0]["run_id"], self.rows[0]["id"])
        self.assertNotIn("fixture-api-key", json.dumps(report))
        with patch.dict(os.environ, {"PATH": os.environ["PATH"]}, clear=True), patch("gemini_audio.urllib.request.build_opener") as factory:
            report = self.assess(asr_command=self.command(), focus=selected, gemini_seconds=0,
                                 reserve_seconds=reserved.append)
            factory.assert_not_called()
        self.assertEqual(report["tiers"]["gemini"]["charged_seconds"], 0)
        self.assertEqual(report["tiers"]["gemini"]["new_request_usage"], [])
        self.assertTrue(report["tiers"]["gemini"]["coverage"][0]["cached"])
        self.assertEqual(report["issues"][0]["code"], "gemini_budget_exhausted")
        self.assertEqual(reserved, [0.375])

    def test_gemini_localized_fail_and_bad_response_require_review(self):
        findings = [{"category": "emotion", "reason": "The hesitation lands after the turn.", "start": 0.1, "end": 0.3}]
        for verdict, expected in (({"verdict": "fail", "findings": findings}, "gemini_finding"),
                                  ({"verdict": "pass", "findings": findings}, "gemini_invalid_response")):
            with self.subTest(expected=expected):
                focus = self.select(1)
                if expected == "gemini_invalid_response":
                    self.publish(self._wav(lambda t, v: int(v * .8)))
                with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-api-key", "PATH": os.environ["PATH"],
                                      "AUDIOBOOK_QUOTA_FILE": os.environ["AUDIOBOOK_QUOTA_FILE"],
                                      "AUDIOBOOK_PROVIDER_FILE": os.environ["AUDIOBOOK_PROVIDER_FILE"]}, clear=True), \
                        patch("gemini_audio.urllib.request.build_opener") as factory:
                    factory.return_value.open.return_value = self.api_response(verdict)
                    report = self.assess(asr_command=self.command(), gemini_seconds=10, focus=focus)
                self.assertEqual(report["issues"][0]["code"], expected)
                self.assertFalse(report["issues"][0]["retryable"])

    def test_quota_pauses_uncached_gemini_calls_and_redacts_provider_body(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-api-key", "PATH": os.environ["PATH"],
                                      "AUDIOBOOK_QUOTA_FILE": os.environ["AUDIOBOOK_QUOTA_FILE"],
                                      "AUDIOBOOK_PROVIDER_FILE": os.environ["AUDIOBOOK_PROVIDER_FILE"]}, clear=True), \
                patch("gemini_audio.urllib.request.build_opener") as factory:
            opener = factory.return_value
            opener.open.side_effect = urllib.error.HTTPError(gemini_audio.URL, 429, "quota",
                {}, io.BytesIO(b'{"code":"insufficient_quota", "echo":"fixture-api-key"}'))
            reserved = []
            report = self.assess(asr_command=self.command(), focus=self.select(0, 1), gemini_seconds=20,
                                 reserve_seconds=reserved.append)
            opener.open.assert_called_once()
        self.assertEqual(report["status"], "review")
        self.assertEqual(reserved, [0.375])
        self.assertEqual([item["code"] for item in report["issues"]], ["gemini_quota", "gemini_quota"])
        self.assertNotIn("fixture-api-key", json.dumps(report))

    def test_ledger_rejection_prevents_upload(self):
        def reject(_seconds):
            raise ValueError("batch limit")

        with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-api-key", "PATH": os.environ["PATH"],
                                      "AUDIOBOOK_QUOTA_FILE": os.environ["AUDIOBOOK_QUOTA_FILE"],
                                      "AUDIOBOOK_PROVIDER_FILE": os.environ["AUDIOBOOK_PROVIDER_FILE"]}, clear=True), \
                patch("gemini_audio.urllib.request.build_opener") as factory:
            with self.assertRaisesRegex(ValueError, "batch limit"):
                self.assess(asr_command=self.command(), focus=self.select(0), gemini_seconds=10, reserve_seconds=reject)
            factory.assert_not_called()

    def test_custom_gemini_endpoints_do_not_receive_a_generic_api_key(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fixture-api-key", "GEMINI_BASE_URL": "https://custom.test/v1"},
                        clear=True), patch("gemini_audio.urllib.request.build_opener") as factory:
            with self.assertRaises(gemini_audio.GeminiError) as error:
                gemini_audio.evaluate("Review the audio", self.audio, before_send=lambda: None)
            self.assertEqual(error.exception.kind, "auth")
            factory.assert_not_called()


class ReviewWindowTests(unittest.TestCase):
    def test_spans_include_run_boundaries_intervening_runs_and_mix_silences(self):
        span = {"setup_segment": 2, "pivot_segment": 4, "response_segment": 6}
        plan = {"scenes": [{"id": "turn", "segments": [{} for _ in range(7)],
                            "performance": {"beat": "turn", "review_span": span}}]}
        rows = [{"id": f"turn#{idx}", "segments": segments, "start": float(idx), "duration": .5}
                for idx, segments in enumerate([[1, 2], [3], [4], [5], [6, 7]])]
        ids = [row["id"] for row in rows]
        selection, = focus_runs(plan, {"scenes": rows})
        self.assertEqual(selection, {"scene_id": "turn", "reason": "turn", "review_span": span, "run_ids": ids})
        window = machine_quality.review_window(rows, selection, 40, 5)
        self.assertEqual(window["status"], "ready")
        self.assertEqual((window["start"], window["end"]), (0, 4.5))
        self.assertEqual(window["anchor_runs"], dict(zip(span, ids[::2])))

        bad_take = deepcopy(rows)
        bad_take[1]["rework_status"] = "failed"
        bad_timing = deepcopy(rows)
        bad_timing[1]["start"] = rows[0]["start"]
        for broken, code in [(rows[:1] + rows[2:], "missing_coverage"), (bad_take, "missing_coverage"),
                             (bad_timing, "broken_timeline")]:
            with self.subTest(code=code):
                target, = focus_runs(plan, {"runs": broken})
                window = machine_quality.review_window(broken, target, 40, 5)
                self.assertEqual((window["status"], window["code"]), ("insufficient_evidence", code))


class LocalASRTests(unittest.TestCase):
    def test_chinese_variants_homophones_tones_dictionary_and_interjections(self):
        self.assertEqual(local_asr.align("圖書館", "图书馆")["changes"], [])
        for source, transcript, reason in [("他", "她", "homophone"), ("妈", "马", "tone_only"),
                                           ("啊", "", "interjection")]:
            self.assertEqual(local_asr.align(source, transcript)["changes"][0]["uncertain"], reason)
        item = local_asr.align("重阳", "崇阳", {"重阳": ["chong2", "yang2"]})["changes"][0]
        self.assertEqual(item["expected_pinyin"], ["chong2"])
        self.assertEqual(item["uncertain"], "dictionary_term")

    def test_only_artistic_categories_can_become_findings(self):
        with self.assertRaises(gemini_audio.GeminiError):
            machine_quality._validate_judgment({"model_version": gemini_audio.MODEL, "dimensions": dict.fromkeys(gemini_audio.DIMENSIONS, "ok"), "verdict": "fail", "findings": [
                {"category": "pronunciation", "reason": "test", "start": 0, "end": 1}]}, 1, 0, 1)

    def test_alignment_normalizes_and_separates_omission_addition_and_repetition(self):
        self.assertEqual(local_asr.align("ＡＢＣ，你好！", "abc 你好")["changes"], [])
        self.assertEqual(local_asr.align("Hello, world", "hello hello world")["changes"][0]["kind"], "repetition")
        self.assertEqual(local_asr.align("The lantern glowed", "The lantern brightly glowed")["changes"][0]["kind"], "addition")
        self.assertEqual(local_asr.align("长夜见海", "长夜海")["changes"][0]["kind"], "omission")

    def test_whisper_cpp_adapter_uses_local_files_and_normalizes_output(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary, model, clip = root / "whisper-cli", root / "model.bin", root / "clip.wav"
            model.touch()
            clip.touch()
            binary.write_text(f"#!{sys.executable}\n" + '''import json, sys
from pathlib import Path
args = sys.argv[1:]
assert Path(args[args.index("-m") + 1]).is_file()
assert Path(args[args.index("-f") + 1]).is_file()
assert "-ng" in args and args[args.index("-l") + 1] == "zh"
Path(args[args.index("-of") + 1] + ".json").write_text(json.dumps({
    "transcription": [{"text": " Hello"}, {"text": " world"}]}))
''', encoding="utf-8")
            binary.chmod(0o755)
            result = subprocess.run([sys.executable, str(Path(local_asr.__file__)), "--binary", str(binary),
                "--model", str(model), "--language", "zh", str(clip)], check=True, capture_output=True)
            self.assertEqual(json.loads(result.stdout), {"text": "Hello world"})
