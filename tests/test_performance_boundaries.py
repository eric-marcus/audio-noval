"""Offline coverage for explicit production joins and cached mix revisions."""
import io
import math
import shutil
import struct
import sys
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import test_render_revision as fixture
import fish_audiobook as fish
from pipeline_contract import read_json, write_json
from render_revision import gap_before


class BoundaryCompilerTests(unittest.TestCase):
    def test_explicit_same_speaker_cut_preserves_mapping_and_only_changes_its_run(self):
        options = {"profile": "s3-pro-free", "max_bytes": 1800, "speaker_tag": True}
        scene = {"id": "sc01", "segments": [
            {"speaker": "narrator", "text": "One."},
            {"speaker": "narrator", "text": "Two."},
            {"speaker": "keeper", "text": "Three."},
        ]}
        plan = {"scenes": [scene], "language": "en"}
        baseline = fish.plan_runs(plan, options)
        boundary = {"before_segment": 2, "kind": "reaction", "gap_ms": 420}
        scene["performance"] = {"boundaries": [boundary]}
        runs = fish.plan_runs(plan, options)
        self.assertEqual([row["id"] for row in runs], ["sc01#1", "sc01#2", "sc01#3"])
        self.assertEqual([row["speaker"] for row in runs], ["narrator", "narrator", "keeper"])
        self.assertEqual(runs[1]["boundary_before"], boundary)
        point, = runs[1]["mapping"]
        self.assertEqual(point["segment"], 2)
        self.assertEqual(runs[1]["compiled"][point["start"]:point["end"]], "Two.")
        self.assertEqual(runs[2], baseline[1])

    def test_partial_render_does_not_relocate_a_boundary_after_a_missing_run(self):
        previous = {"scene": "sc01", "segments": [1], "speaker": "narrator"}
        boundary = {"before_segment": 3, "kind": "turn", "gap_ms": 560}
        current = {"scene": "sc01", "segments": [3], "speaker": "narrator", "boundary_before": boundary}
        defaults = {"same_speaker_type": 250, "narration_dialogue": 350, "scene": 1200}
        self.assertEqual(gap_before(previous, current, defaults), (250, None))
        self.assertEqual(gap_before(dict(previous, scene="sc00"), current, defaults), (1200, None))
        self.assertEqual(gap_before(dict(previous, segments=[2]), current, defaults), (560, boundary))


def s3_tone():
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        audio.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * 220 * i / 44100)))
                                   for i in range(44100)))
    return stream.getvalue()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class BoundaryRenderTests(unittest.TestCase):
    setUp = fixture.RenderRevisionTests.setUp
    cli = fixture.RenderRevisionTests.cli
    import_plan = fixture.RenderRevisionTests.import_plan
    render = fixture.RenderRevisionTests.render
    promote = fixture.RenderRevisionTests.promote

    def test_boundary_length_revision_reuses_takes_and_inserts_exact_silence(self):
        write_json(self.root / "render-config.json", {"compile": {"profile": "s3-pro-free"},
                                                      "assembly": {"per_speaker_gain": False}})
        tone = s3_tone()
        first, calls = self.render(audio=tone)
        self.assertEqual(calls, 3)
        self.promote(first)

        body = read_json(self.path)
        boundary = {"before_segment": 2, "kind": "turn", "gap_ms": 560}
        body["scenes"][0]["performance"] = {
            "beat": "turn", "opening_emotion": "calm", "closing_emotion": "curious",
            "tension_start": 1, "tension_end": 2, "boundaries": [boundary],
        }
        write_json(self.path, body)
        self.assertIn("outside explicit --scope", self.cli("render", "--dry-run", status=1)["errors"][0])
        preview = self.cli("render", "--dry-run", "--scope", "sc01#2")
        impact = preview["metrics"]["impact"]
        self.assertEqual(impact["changed_runs"], ["sc01#2"])
        self.assertEqual(impact["postprocess_runs"], [])
        self.assertEqual(impact["synthesize_runs"], [])
        self.assertEqual(impact["review_runs"], ["sc01#1", "sc01#2", "sc01#3"])
        timing, = impact["timing_changes"]
        self.assertEqual(timing["before"]["gap_ms"], 350)
        self.assertEqual(timing["after"]["gap_ms"], 560)
        requests = read_json(self.root / preview["artifacts"]["requests"])["runs"]
        self.assertEqual(requests[1]["boundary_before"], boundary)
        self.assertNotIn("boundary_before", requests[1]["payload"])

        candidate, calls = self.render("--scope", "sc01#2", audio=tone)
        self.assertEqual(calls, 0)
        old = read_json(self.root / first["artifacts"]["manifest"])
        path = self.root / candidate["artifacts"]["manifest"]
        new = read_json(path)
        previous, current, following = new["scenes"]
        self.assertEqual(current["applied_boundary_before"], boundary)
        self.assertAlmostEqual(current["start"] - previous["end"], 0.56)
        self.assertAlmostEqual(following["start"] - current["end"], 0.35)
        self.assertEqual([row["output_sha256"] for row in old["scenes"]],
                         [row["output_sha256"] for row in new["scenes"]])
        with wave.open(str(path.parent / previous["output"]), "rb") as clip:
            previous_frames = clip.getnframes()
        with wave.open(str(path.parent / "master.wav"), "rb") as master:
            master.setpos(previous_frames)
            gap_frames = round(0.56 * master.getframerate())
            self.assertEqual(master.readframes(gap_frames), b"\0" * gap_frames * master.getsampwidth())
        self.promote(candidate)
