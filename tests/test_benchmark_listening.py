"""Offline playback copies, complete translations and safe blind review data."""
import io
import json
import re
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from benchmark_listening import TARGETS, write_page
from pipeline_contract import sha256
from s3_free import ACTIONS
from s3_free_benchmark import CONTROLS


class ListeningPageTests(unittest.TestCase):
    def test_all_targets_have_listening_questions(self):
        self.assertEqual(set(TARGETS), {ACTIONS.get(name, name) for name in CONTROLS})

    def test_streaming_wav_fixed_on_copy_without_rewriting_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = SimpleNamespace(root=root)
            buf = io.BytesIO()
            pcm = b"\xff\x00" * 100
            with wave.open(buf, "wb") as stream:
                stream.setparams((1, 2, 44100, 0, "NONE", ""))
                stream.writeframes(pcm)
            wav = bytearray(buf.getvalue())
            wav[4:8] = wav[40:44] = b"\xff" * 4
            path = root / "cache.wav"
            path.write_bytes(wav)
            ref = {"path": path.name, "sha256": sha256(wav)}
            row = {"pair": "c" * 64, "A": ref, "B": ref, "line": "</script><img src=x>",
                   "target": "whisper", "preferred": "", "natural_and_verbatim": None, "note": ""}
            sheet = {"protocol_sha256": "a" * 64, "reviewer": "", "pairs": [row]}
            page = write_page(project, root / "listen", sheet).read_text()
            self.assertNotIn("<img", page)
            payload = json.loads(re.search(r'application/json">(.*?)</script>', page).group(1))
            self.assertEqual(payload["sheet"], sheet)
            self.assertEqual(path.read_bytes(), wav)
            with wave.open(str(root / "listen" / payload["files"][ref["sha256"]]), "rb") as audio:
                self.assertEqual(audio.getnframes(), 100)
                self.assertEqual(audio.readframes(100), pcm)
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "audio changed"):
                write_page(project, root / "listen", sheet)


if __name__ == "__main__":
    unittest.main()
