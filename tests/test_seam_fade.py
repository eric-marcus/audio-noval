"""Offline discontinuity and native render controls, no provider."""
import io
import math
import struct
import unittest
import tempfile
from pathlib import Path
import audio_measurements
from render_revision import smooth_joins, seam_duration
import wave

import test_render_revision as fixture
from pipeline_contract import read_json, write_json, file_sha256


def wav(samples, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", ""))
        audio.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


def pcm(path):
    with wave.open(str(path), "rb") as src:
        size = src.getsampwidth()
        data = src.readframes(src.getnframes())
        return [int.from_bytes(data[i:i+size], "little", signed=True) for i in range(0,len(data),size)]


class RenderSeams(unittest.TestCase):
    base = fixture.RenderRevisionTests
    setUp, render, promote = base.setUp, base.render, base.promote
    cli, import_plan = base.cli, base.import_plan

    def mix(self, enabled):
        assembly = dict(per_speaker_gain=False, trim_silence_db=None, gap_ms=dict(narration_dialogue=125))
        if not enabled:
            assembly["seam_fade_ms"] = 0
        write_json(self.root/"render-config.json", dict(request=dict(sample_rate=16000),assembly=assembly))
        signal = [round(6000 * math.cos(math.tau * 220.5 * n / 16000)) for n in range(16000)]
        result, count = self.render(audio=wav(signal))
        directory = self.root/result["artifacts"]["run_dir"]
        return result, count, read_json(directory/"manifest.json"), pcm(directory/"master.wav")

    def test_render(self):
        old, first_calls, original, before = self.mix(False)
        result, calls, current, after = self.mix(True)
        self.assertEqual((first_calls,calls),(3,0))
        for field in ("raw_sha256","output_sha256","start","duration"):
            self.assertEqual([r[field] for r in original["scenes"]],[r[field] for r in current["scenes"]])
        self.assertEqual(len(after),len(before))
        self.assertEqual(len(after),52000)
        edges = (16000,18000,34000,36000)
        def jumps(x):
            return [abs(x[i]-x[i-1])/2**23 for i in edges]
        print("master",jumps(before),jumps(after),"LUFS/true peak",
              [(r["final_lufs"],r["final_true_peak_dbtp"]) for r in (original,current)])
        def decoded(render):
            audio = self.root / render["artifacts"]["audio"]
            return list(audio_measurements.measure(audio, [i/16000 for i in edges])["seam_jumps"].values())
        raw, faded = decoded(old), decoded(result)
        print("decoded", raw, faded)
        self.assertEqual(len(faded),4)
        self.assertLess(max(faded),min(raw)/5)
        self.assertGreater(min(jumps(before)),.1)
        self.assertLess(max(jumps(after)),.0001)
        for i in (16000,34000):
            self.assertFalse(any(after[i:i+2000]))
        self.assertEqual(current["loudness_feedback"]["after"]["clipped_samples"],0)
        self.assertLessEqual(current["final_true_peak_dbtp"],-.9)
        self.assertLess(abs(current["final_lufs"]-original["final_lufs"]),.2)
        self.assertEqual([edit["frames"] for edit in current["seam_fade"]["edits"]],[32]*4)
        again, calls, manifest, repeated = self.mix(True)
        self.assertEqual(calls,0)
        self.assertEqual(after,repeated)
        self.assertEqual(current["master_sha256"],manifest["master_sha256"])
        self.promote(result)
        redo, count = self.render("--redo","sc01#2","--scope","sc01#2",
                                  audio=wav([round(5000*math.cos(math.tau*330.5*i/16000)) for i in range(16000)]))
        self.assertEqual(count,1)
        updated = pcm(self.root/redo["artifacts"]["run_dir"]/"master.wav")
        self.assertEqual(after[:18000],updated[:18000])
        self.assertEqual(after[34000:],updated[34000:])
        self.assertLess(max(jumps(updated)),.0001)


class Edges(unittest.TestCase):
    def join(self, left, right):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            parts = [(root/"a.wav",False),(root/"b.wav",False)]
            for (path,_), samples in zip(parts,(left,right)):
                path.write_bytes(wav(samples))
            hashes = [file_sha256(p) for p,_ in parts]
            joined = root/"mix.wav"
            joined.write_bytes(wav(left + right))
            report = smooth_joins(joined,parts,16000,2)
            self.assertEqual(hashes,[file_sha256(p) for p,_ in parts])
            return pcm(joined), report["edits"]

    def test_direct_cut_only_tapers_inside_edges(self):
        original = [9000]*101 + [-8000]*107
        result, edits = self.join(original[:101],original[101:])
        self.assertEqual(len(edits),2)
        self.assertEqual(result[:69],original[:69])
        self.assertEqual(result[133:],original[133:])
        self.assertEqual(result[100:102],[0,0])
        self.assertLess(max(abs(a-b) for a,b in zip(result,result[1:])),500)
        self.assertTrue(all(abs(a)<=abs(b) for a,b in zip(result,original)))

    def test_continuous_slope_and_quiet_join_untouched(self):
        for samples in ([i*100 for i in range(200)], [1000]*99+[3,-7]+[-1000]*99):
            self.assertEqual(self.join(samples[:100],samples[100:]),(samples,[]))

    def test_frozen_legacy_and_disabled(self):
        self.assertEqual(seam_duration({},{}),0)
        self.assertEqual(seam_duration({"seam_fade_ms":0}),0)
        self.assertEqual(seam_duration({},{"seam_fade":{"milliseconds":1.5}}),1.5)
        for invalid in (True,-1,6,float("nan")):
            with self.assertRaises(ValueError):
                seam_duration({"seam_fade_ms":invalid})
