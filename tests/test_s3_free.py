"""S3 Pro Free prompt compiler and offline request safety tests."""
import copy
import io
import http.client
import sys
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import fish_audiobook as fish
import s3_free


class S3FreeTests(unittest.TestCase):
    def setUp(self):
        self.options = s3_free.settings({
            "compile": {"profile": "s3-pro-free", "speaker_tag": False,
                        "pronunciations": {"银行": ["yin2", "hang2"]}},
            "request": {"format": "wav", "sample_rate": 44100,
                        "normalize": True, "latency": "balanced"}
        })[1]

    def test_delivery_action_and_scoped_focus(self):
        self.assertEqual(s3_free.segment({
            "text": "灯先别关", "delivery": {"action": "remind", "focus": "别", "effect": "emphasis"}
        }, {}), "[quiet, restrained reminder] 灯先<emphasis>别</emphasis>关")

    def test_longest_pronunciation_and_occurrence(self):
        result = s3_free.segment({"text": "去银行，再回银行"}, {"银行": ["yin2", "hang2"]})
        self.assertEqual(result.count("<|phoneme_start|>hang2<|phoneme_end|>"), 2)
        self.assertEqual(result.count("<|phoneme_start|>yin2<|phoneme_end|>"), 2)

    def test_invalid_directives_are_rejected(self):
        samples = [
            {"text": "你好", "delivery": {"action": "invented"}},
            {"text": "别走别走", "delivery": {"focus": "别", "effect": "emphasis"}},
            {"text": "别走", "delivery": {"intensity": "strong"}},
            {"text": "[whisper]你好"},
        ]
        for sample in samples:
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                s3_free.segment(sample, {})

    def test_run_boundary_budget_and_mapping(self):
        plan = {"language": "zh", "scenes": [{"id": "sc01", "segments": [
            {"speaker": "narrator", "text": "甲。"},
            {"speaker": "narrator", "text": "乙。"},
            {"speaker": "friend", "text": "丙。"},
        ]}]}
        opts = dict(self.options, max_bytes=64)
        opts["speaker_tag"] = True
        runs = s3_free.runs(plan, opts)
        self.assertEqual([run["segments"] for run in runs], [[1, 2], [3]])
        self.assertEqual(runs[0]["compiled"][runs[0]["mapping"][1]["start"]:
                                                runs[0]["mapping"][1]["end"]], "乙。")

    def test_oversize_individual_segment_and_non_speech_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "exceeds S3 max_bytes"):
            s3_free.runs({"language":"zh","scenes":[{"id":"sc01","segments":[
                {"speaker":"narrator","text":"甲"*100}]}]}, dict(self.options, speaker_tag=True, max_bytes=64))
        with self.assertRaisesRegex(ValueError, "empty S3 text"):
            s3_free.segment({"text":"   "}, {})

    def test_profile_changes_cache_identity_legacy_does_not(self):
        request = {"format":"wav"}
        legacy = fish.run_key("s3-pro-free", "text", "voice", request)
        self.assertEqual(legacy, fish.run_key("s3-pro-free", "text", "voice", request,
                                               compile_profile="legacy"))
        self.assertNotEqual(legacy, fish.run_key("s3-pro-free", "text", "voice", request,
                                                  compile_profile="s3-pro-free"))

    def test_only_free_model_can_synthesize(self):
        with self.assertRaises(fish.Fatal):
            fish.synthesize("text", "voice", "zh", "s3-pro", {}, max_attempts=1)

    def test_unknown_transport_is_never_retried_and_reason_is_redacted(self):
        for failure in [urllib.error.URLError(TimeoutError("response lost")), TimeoutError("response lost"),
                        ConnectionResetError("connection reset"), http.client.IncompleteRead(b"partial", 99),
                        PermissionError('Network access to "https://fixture.invalid:443" was blocked by policy.')]:
            with self.subTest(failure=type(failure).__name__), patch.object(fish, "api_key", return_value="fixture-secret"), \
                    patch.object(fish.urllib.request, "urlopen", side_effect=failure) as calls, \
                    patch.object(fish.time, "sleep") as sleep:
                with self.assertRaises(fish.UnknownOutcome):
                    fish.synthesize("synthetic text", "voice", "zh", fish.DEFAULT_MODEL, {})
                calls.assert_called_once()
                sleep.assert_not_called()
        reason = fish.transport_reason(TimeoutError("lost\nBearer fixture-secret https://fixture.invalid/?key=private"),
                                       "fixture-secret")
        self.assertIn("lost", reason)
        for secret in ["fixture-secret", "private", "\n"]:
            self.assertNotIn(secret, reason)

    def test_classified_503_retains_bounded_retry(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"synthetic audio"
        with patch.object(fish, "api_key", return_value="fixture-secret"), patch.object(fish.time, "sleep") as sleep, \
                patch.object(fish.urllib.request, "urlopen", side_effect=[
                    urllib.error.HTTPError("http://fixture", 503, "busy", {}, io.BytesIO(b"busy")), response]) as calls:
            audio, attempts = fish.synthesize("synthetic text", "voice", "zh", fish.DEFAULT_MODEL, {}, max_attempts=2)
        self.assertEqual(audio, b"synthetic audio")
        self.assertEqual(attempts, [1, 2])
        self.assertEqual(calls.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_silence_is_rejected(self):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(44100)
            wav.writeframes(b"\0\0" * 44100)
        with self.assertRaisesRegex(ValueError, "silent"):
            s3_free.check_audio(buf.getvalue())


if __name__ == "__main__":
    unittest.main()
