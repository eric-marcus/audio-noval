"""Generated PCM controls only; no novel, voices, network or listening approval."""
import array
import contextlib
import io
import json
import math
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from pipeline_contract import file_sha256
import audition_prescreen as screen

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
class Prescreen(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def wav(self,name,mode='normal'):
        path=self.root/name
        values=[]
        for n in range(16000*4):
            value=int(6000*math.sin(2*math.pi*220*n/16000))
            if mode=='silent' or mode=='pause' and 4000<n<60000:value=0
            if mode=='clip':value=32767 if n%2 else -32768
            if mode=='quiet':value=int(value/100)
            values.append(value)
        with wave.open(str(path),'wb') as out:
            out.setparams((1,2,16000,0,'NONE','not compressed'));out.writeframes(array.array('h',values).tobytes())
        return dict(path=name,sha256=file_sha256(path))
    def run_manifest(self,raw,derived=None):
        manifest=self.root/'manifest.json'
        manifest.write_text(json.dumps(dict(version=screen.VERSION,assets=[dict(id='stock-control',raw=raw,review_audio=derived or raw)])))
        output=io.StringIO()
        with contextlib.redirect_stdout(output):code=screen.main(['--manifest',str(manifest)])
        return code,json.loads(output.getvalue())
    def test_cli_technical_controls_and_immutable_assets(self):
        for mode,held in [('normal',False),('silent',True),('clip',True),('quiet',False),('pause',False)]:
            ref=self.wav(mode+'.wav',mode)
            code,report=self.run_manifest(ref)
            self.assertEqual(code,0,report)
            row=report['assets'][0]
            self.assertEqual(row['status']=='technical_hold',held,report)
            self.assertEqual(row['artistic_status'],'not_assessed')
            self.assertEqual(file_sha256(self.root/ref['path']),ref['sha256'])
            if mode in ('quiet','pause'):self.assertTrue(row['context_flags'])
    def test_raw_decode_hold_survives_valid_separate_derivative(self):
        raw=self.root/'raw.wav';raw.write_bytes(b'not an audio container')
        ref=dict(path='raw.wav',sha256=file_sha256(raw));derived=self.wav('derived.wav')
        code,report=self.run_manifest(ref,derived)
        self.assertEqual(code,0);row=report['assets'][0]
        self.assertEqual(row['status'],'technical_hold')
        self.assertEqual(row['measurements']['review_audio']['status'],'measured')
        self.assertIn('not proof of audible corruption',row['measurements']['raw']['meaning'])
        self.assertEqual(raw.read_bytes(),b'not an audio container')
    def test_stale_reference_rejected(self):
        ref=self.wav('raw.wav');ref['sha256']='a'*64
        code,report=self.run_manifest(ref)
        self.assertEqual(code,1);self.assertIn('altered',report['error'])
    def test_context_not_artistic_or_single_peak_rejection(self):
        metrics=dict(duration=10,sample_rate=16000,channels=1,silence=[(0,6)],clipping=[(1,1.0001,1)],integrated_lufs=-40,true_peak_dbtp=1,sample_peak=1)
        holds,flags=screen.classify(metrics)
        self.assertEqual(holds,[])
        self.assertIn('isolated_full_scale_samples',flags)
        self.assertIn('long_pause_context',flags)
    def test_bounds_and_duplicate_assets(self):
        ref=self.wav('raw.wav');manifest=self.root/'manifest.json'
        asset=dict(id='same',raw=ref,review_audio=ref)
        for assets in ([],[asset]*2,[asset]*17):
            manifest.write_text(json.dumps(dict(version=screen.VERSION,assets=assets)))
            with self.assertRaises(ValueError):screen.screen(manifest)
