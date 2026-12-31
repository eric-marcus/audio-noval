"""Synthetic PCM/container only. No speech, provider or hearing approval."""
import array
import contextlib
import io
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import stream_wav_recovery as recovery
from pipeline_contract import sha256

@unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg required')
class StreamRecovery(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
    def raw(self,size=12288):
        pcm=array.array('h',[int(6000*math.sin(i*.1)) for i in range(size//2)]).tobytes()
        fmt=struct.pack('<HHIIHH',1,1,44100,88200,2,16)
        return b'RIFF'+struct.pack('<I',0xffffff8a)+b'WAVEfmt '+struct.pack('<I',16)+fmt+b'fshw'+struct.pack('<I',94)+b'\x00'*94+b'data'+struct.pack('<I',0xffffff00)+pcm
    def test_synthetic_eof_control_and_exact_recovery_cli(self):
        for size in (12288,16384):
            raw=self.raw(size);path=self.root/f'raw-{size}.wav';path.write_bytes(raw)
            self.assertEqual(recovery.payload(raw)[1]['data_offset'],146)
            code,_=recovery.decoded(path,True)
            if size==12288:self.assertNotEqual(code,0)
            else:self.assertEqual(code,0)
            output=self.root/f'recovered-{size}';stdout=io.StringIO()
            with contextlib.redirect_stdout(stdout):status=recovery.main(['--raw',str(path),'--raw-sha256',sha256(raw),'--output-dir',str(output)])
            self.assertEqual(status,0,stdout.getvalue());record=json.loads(stdout.getvalue())
            self.assertEqual(record['pcm_sha256'],sha256(raw[146:]))
            self.assertEqual(record['frames'],size//2)
            self.assertEqual(record['provider_completeness'],'unknown')
            self.assertEqual(path.read_bytes(),raw)
            recovery.verify(path,output/'canonical.wav',record)
            with self.assertRaises(FileExistsError):recovery.recover(path,sha256(raw),output)
    def test_malformed_finite_truncated_or_unsupported_refused(self):
        raw=self.raw()
        cases=[raw[:-1],raw[:100],raw.replace(b'WAVE',b'RF64',1),raw[:4]+struct.pack('<I',len(raw)-8)+raw[8:],raw[:142]+struct.pack('<I',12290)+raw[146:]]
        bad=bytearray(raw);bad[20:22]=struct.pack('<H',3);cases.append(bytes(bad))
        for value in cases:
            with self.assertRaises(ValueError):recovery.payload(value)
    def test_tamper_or_changed_pcm_is_not_recovery(self):
        raw=self.raw();pcm,_=recovery.payload(raw)
        wrapped=recovery.canonical(pcm[:-2]+b'\x00\x00')
        with self.assertRaises(ValueError):recovery.proof(raw,wrapped)

    def test_prescreen_requires_verified_receipt_and_keeps_other_holds(self):
        import audition_prescreen
        raw=self.raw();path=self.root/'raw.wav';path.write_bytes(raw)
        output=self.root/'normalized';recovery.recover(path,sha256(raw),output)
        def ref(p):return dict(path=str(p.relative_to(self.root)),sha256=sha256(p.read_bytes()))
        asset=dict(id='synthetic',raw=ref(path),review_audio=ref(output/'canonical.wav'))
        manifest=self.root/'manifest.json'
        manifest.write_text(json.dumps(dict(version=audition_prescreen.VERSION,assets=[asset])))
        self.assertEqual(audition_prescreen.screen(manifest)['assets'][0]['status'],'technical_hold')
        asset['container_recovery']=ref(output/'recovery.json')
        manifest.write_text(json.dumps(dict(version=audition_prescreen.VERSION,assets=[asset])))
        report=audition_prescreen.screen(manifest)['assets'][0]
        self.assertEqual(report['status'],'technical_pass_requires_hearing')
        self.assertEqual(report['measurements']['raw']['status'],'integrity_hold')
        self.assertEqual(report['artistic_status'],'not_assessed')
        self.assertIn('lossless_container_rewrap_provider_completeness_unknown',report['context_flags'])
        (output/'canonical.wav').write_bytes((output/'canonical.wav').read_bytes()+b'xx')
        with self.assertRaises(ValueError):audition_prescreen.screen(manifest)

    def test_recovery_does_not_clear_clipping_or_claim_provider_completion(self):
        import audition_prescreen
        raw=self.raw(53248);raw=raw[:146]+b'\xff\x7f'*(53248//2)
        original=self.root/'clip.wav';original.write_bytes(raw)
        output=self.root/'clipped-rewrap';record=recovery.recover(original,sha256(raw),output)
        def ref(p):return dict(path=str(p.relative_to(self.root)),sha256=sha256(p.read_bytes()))
        manifest=self.root/'clip-manifest.json'
        manifest.write_text(json.dumps(dict(version=audition_prescreen.VERSION,assets=[dict(id='clipped',raw=ref(original),review_audio=ref(output/'canonical.wav'),container_recovery=ref(output/'recovery.json'))])))
        report=audition_prescreen.screen(manifest)['assets'][0]
        self.assertEqual(report['status'],'technical_hold')
        self.assertIn('review_audio:repeated_full_scale_samples',report['holds'])
        self.assertEqual(record['provider_completeness'],'unknown')
        pcm,_=recovery.payload(raw)
        # A frame-aligned upstream cut cannot be diagnosed from an open-ended header.
        cut=raw[:-2];cut_pcm,_=recovery.payload(cut)
        self.assertEqual(len(cut_pcm),len(pcm)-2)
        self.assertEqual(recovery.proof(cut,recovery.canonical(cut_pcm))['provider_completeness'],'unknown')
    def test_receipt_cannot_claim_provider_completeness(self):
        raw=self.raw();pcm,_=recovery.payload(raw);wrapped=recovery.canonical(pcm)
        original=self.root/'original.wav';original.write_bytes(raw)
        canonical=self.root/'canonical.wav';canonical.write_bytes(wrapped)
        record=recovery.proof(raw,wrapped);record['provider_completeness']='complete'
        with self.assertRaises(ValueError):recovery.verify(original,canonical,record)
