"""Offline evidence routing for production performance intent."""

import base64
import io
import json
import shutil
import unittest
import wave
from unittest.mock import patch

import test_machine_quality as fixture
import gemini_audio
import machine_quality
import quality_routes
from pipeline_contract import file_sha256, write_json


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class IntentQualityTests(unittest.TestCase):
    cli = fixture.MachineQualityTests.cli
    import_plan = fixture.MachineQualityTests.import_plan
    _wav = fixture.MachineQualityTests._wav
    publish = fixture.MachineQualityTests.publish
    assess = fixture.MachineQualityTests.assess
    command = fixture.MachineQualityTests.command
    select = fixture.MachineQualityTests.select

    def setUp(self):
        fixture.MachineQualityTests.setUp(self)
        self.intent = {"task": "Perform a private task", "goal": "Expose a private goal",
                       "audible": "Aim for a private cue", "avoid": "Avoid a private misreading"}
        self.span = {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3}
        self.plan["scenes"][0]["performance"].update(
            intent=self.intent, review_span=self.span, delivery_exception="Retain the private delivery cue.")
        write_json(self.plan_path, self.plan)
        self.publish(self.clean)

    def test_network_request_is_blind_and_handoff_reuses_audio_only_cache(self):
        observed = {"summary": "Audible intensity changes.", "limits": "Speaker identity is uncertain.",
                    "moments": [{"start": 1, "end": 1.4, "sound": "The pace increases."}]}
        response = {"modelVersion": gemini_audio.MODEL, "usageMetadata": {"totalTokenCount": 50},
                    "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(observed)}]}}]}
        with patch.dict(machine_quality.POLICY, {"chapter_fraction": 1}), \
                patch.dict("os.environ", {"GEMINI_API_KEY": "fixture-api-key"}), \
                patch("gemini_audio.urllib.request.build_opener") as factory:
            opener = factory.return_value
            opener.open.return_value = io.BytesIO(json.dumps(response).encode())
            report = self.assess(asr_command=self.command(), focus=self.select(0, 1), gemini_seconds=3)
            request = json.loads(opener.open.call_args.args[0].data)
            parts = request["contents"][0]["parts"]
            self.assertEqual(parts[0], {"text": gemini_audio.OBSERVATION_PROMPT})
            self.assertNotIn("verdict", request["generationConfig"]["responseSchema"]["properties"])
            with wave.open(io.BytesIO(base64.b64decode(parts[1]["inlineData"]["data"])), "rb") as clip:
                self.assertEqual(clip.getnframes(), 48000)
            result = report["codex_review"]["intent_reviews"][0]
            self.assertEqual(result["target"], self.intent)
            self.assertEqual(result["observed"]["moments"], observed["moments"])
            self.assertEqual(result["evidence_status"], "observed")
            self.assertEqual(report["artistic_status"], "pending")
            self.assertEqual(report["issues"], [])
            self.intent["goal"] = "A changed private goal"
            write_json(self.plan_path, self.plan)
            self.publish(self.clean)
            report = self.assess(asr_command=self.command(), focus=None, gemini_seconds=3)
            self.assertTrue(report["tiers"]["gemini"]["coverage"][0]["cached"])
            self.assertEqual(report["codex_review"]["intent_reviews"][0]["target"], self.intent)
            opener.open.assert_called_once()

    def test_intent_requires_complete_window_and_clean_local_qc(self):
        with patch("gemini_audio.observe") as observe:
            report = self.assess(asr_command=self.command(), focus=self.select(1), gemini_seconds=3)
            self.assertEqual(report["codex_review"]["intent_reviews"][0]["evidence_status"], "insufficient_evidence")
            report = self.assess(asr_command=self.command("omit"), focus=None, gemini_seconds=3)
            review = report["codex_review"]["intent_reviews"][0]
            self.assertEqual(review["evidence_status"], "blocked")
            self.assertEqual(review["local_risks"][0]["route"], "retry_run")
            observe.assert_not_called()

    def test_authorized_full_review_keeps_intent_arc_continuous(self):
        def observe(clip, *, before_send):
            before_send()
            with wave.open(str(clip), "rb") as wav:
                self.assertEqual(wav.getnframes(), 48000)
            return {"model_version": gemini_audio.MODEL, "usage": {}, "summary": "Three turns.",
                    "moments": [], "limits": "No individual moment is clear."}

        with patch("gemini_audio.observe", side_effect=observe) as blind, patch("gemini_audio.evaluate") as legacy:
            report = self.assess(asr_command=self.command(), full_sha=file_sha256(self.audio), gemini_seconds=3)
            blind.assert_called_once()
            legacy.assert_not_called()
        self.assertEqual(report["tiers"]["gemini"]["charged_seconds"], 3)
        self.assertEqual(report["tiers"]["gemini"]["covered_runs"], 3)
        self.assertEqual(report["codex_review"]["intent_reviews"][0]["evidence_status"], "insufficient_evidence")


class LocalRiskTests(unittest.TestCase):
    def test_declared_boundary_uses_published_gap_and_routes_assembly_review(self):
        previous = {"id": "one", "start": 0, "duration": 2}
        current = {"id": "two", "start": 2.1, "duration": 3, "expected_boundary": {"kind": "turn", "gap_ms": 100}}
        objective, issues = {}, []
        machine_quality._declared_timing([previous, current], objective, issues)
        self.assertEqual(objective["declared_boundaries"][0]["status"], "pass")
        current["start"] = 2.25
        machine_quality._declared_timing([previous, current], objective, issues)
        self.assertEqual(objective["declared_boundaries"][0]["timeline_gap_ms"], 250)
        self.assertEqual(issues[0]["code"], "declared_gap_mismatch")
        self.assertFalse(issues[0]["retryable"])

    def test_relative_pacing_needs_comparable_local_evidence_and_remains_review_only(self):
        rows = [{"id": str(i), "speaker": "same", "start": i * 3, "duration": 3} for i in range(3)]
        objective = {"coverage": [{"run_id": row["id"], "silence_seconds": 0} for row in rows]}
        asr = {"coverage": [{"run_id": row["id"], "observed_tokens": count, "changes": []}
                            for row, count in zip(rows, (12, 12, 22))]}
        issues = [{"run_id": "0", "tier": "objective", "code": "seam_jump", "severity": "review", "retryable": False},
                  {"run_id": "1", "tier": "asr", "code": "asr_mismatch", "severity": "review", "retryable": False}]
        timing, fidelity, pacing = quality_routes.local_risks(rows, objective, asr, issues)
        self.assertEqual((timing["area"], timing["route"]), ("timing", "inspect_timeline"))
        self.assertEqual((fidelity["area"], fidelity["route"]), ("asr", "verify_transcript"))
        self.assertEqual((pacing["run_id"], pacing["route"], pacing["retryable"]), ("2", "review_delivery", False))
        asr["coverage"][2]["changes"].append({"kind": "repetition"})
        self.assertEqual(len(quality_routes.local_risks(rows, objective, asr, issues)), 2)
