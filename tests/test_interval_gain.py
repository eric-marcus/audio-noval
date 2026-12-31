"""Synthetic PCM only; markers represent reviewer decisions, not breath detection."""
import io
import contextlib
import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from pipeline_contract import sha256
import interval_gain as gain


class IntervalGain(unittest.TestCase):
    def fixture(self):
        pcm=struct.pack('<'+'h'*44100,*([12000,-12000,2200,-2200]*11025))
        stream=io.BytesIO()
        with wave.open(stream,'wb') as w:
            w.setparams((1,2,44100,0,'NONE','not compressed'));w.writeframes(pcm)
        return stream.getvalue()

    def recipe(self,raw):
        return dict(schema_version='interval-gain/1',input_sha256=sha256(raw),reviewer='synthetic-reviewer',
            reason='Synthetic localized distraction, not a detection verdict',
            intervals=[dict(start_frame=4000,end_frame=12000,gain_db=-8,ramp_frames=1544,reason='Synthetic marked interval')],
            protected_ranges=[dict(start_frame=0,end_frame=4000,reason='Adjacent voiced consonant surrogate'),
                              dict(start_frame=12000,end_frame=44100,reason='Intentional breath / speech surrogate')])

    def test_attenuation_preserves_outside_pcm_and_ramp_edges(self):
        raw=self.fixture();recipe=self.recipe(raw)
        out,record=gain.transform(raw,recipe)
        self.assertEqual(raw[:44+4000*2],out[:44+4000*2])
        self.assertEqual(raw[44+12000*2:],out[44+12000*2:])
        self.assertEqual(len(raw),len(out))
        for frame in (4000,11999):self.assertEqual(raw[44+frame*2:46+frame*2],out[44+frame*2:46+frame*2])
        before=struct.unpack_from('<h',raw,44+7000*2)[0]
        after=struct.unpack_from('<h',out,44+7000*2)[0]
        self.assertAlmostEqual(abs(after/before),10**(-8/20),places=3)
        self.assertEqual(record['frames'],44100)
        self.assertFalse(record['production_approved'])
        self.assertEqual(record['phonetic_integrity'],'not_assessed')

    def test_empty_and_zero_gain_are_byte_identical(self):
        raw=self.fixture();r=self.recipe(raw);r['intervals']=[]
        self.assertEqual(gain.transform(raw,r)[0],raw)
        r=self.recipe(raw);r['intervals'][0]['gain_db']=0
        self.assertEqual(gain.transform(raw,r)[0],raw)

    def test_protected_consonant_or_intentional_breath_overlap_holds(self):
        raw=self.fixture();r=self.recipe(raw)
        for start,end in ((3999,12000),(4000,12001)):
            with self.subTest(start=start,end=end):
                r['intervals'][0].update(start_frame=start,end_frame=end)
                with self.assertRaisesRegex(ValueError,'protected'):gain.transform(raw,r)

    def test_invalid_stale_overlapping_or_unramped_edits_hold(self):
        raw=self.fixture()
        mutations=[lambda r:r.update(input_sha256='0'*64),lambda r:r.update(reviewer=''),
                   lambda r:r['intervals'][0].update(gain_db=1),lambda r:r['intervals'][0].update(gain_db=-13),
                   lambda r:r['intervals'][0].update(gain_db=float('nan')),
                   lambda r:r['intervals'][0].update(ramp_frames=0),
                   lambda r:r['intervals'][0].update(ramp_frames=8000),
                   lambda r:r['intervals'][0].update(start_frame=4000.5),
                   lambda r:r['intervals'].append(dict(r['intervals'][0])),lambda r:r.update(auto_detect=True)]
        for mutate in mutations:
            r=self.recipe(raw);mutate(r)
            with self.subTest(mutate=mutate),self.assertRaises(ValueError):gain.transform(raw,r)

    def test_incomplete_or_streaming_container_is_not_implicitly_repaired(self):
        raw=self.fixture()
        for bad in (raw[:-2],raw+b'junk',raw[:4]+struct.pack('<I',0xffffff8a)+raw[8:]):
            with self.assertRaises(ValueError):gain.transform(bad,self.recipe(bad))

    def test_cli_explicit_opt_in_exclusive_outputs_and_provenance(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);raw=self.fixture();source=root/'original.wav';source.write_bytes(raw)
            recipe=root/'recipe.json';recipe.write_text(json.dumps(self.recipe(raw)))
            args=['--input',str(source),'--recipe',str(recipe),'--output-dir',str(root/'derived')]
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):gain.main(args)
            self.assertFalse((root/'derived').exists())
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(gain.main(['--experimental',*args]),0)
            record=json.loads((root/'derived/provenance.json').read_text())
            self.assertEqual(record['recipe_sha256'],sha256(recipe.read_bytes()))
            self.assertEqual(record['input_sha256'],sha256(source.read_bytes()))
            self.assertEqual(record['output_sha256'],sha256((root/'derived/derived.wav').read_bytes()))
            self.assertEqual((root/'derived/recipe.json').read_bytes(),recipe.read_bytes())
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(gain.main(['--experimental',*args]),1)
            self.assertEqual(source.read_bytes(),raw)

    def test_ancillary_bytes_multiple_edits_and_deterministic_replay(self):
        raw=self.fixture()
        extra=b'JUNK'+struct.pack('<I',4)+b'test'
        raw=raw[:4]+struct.pack('<I',len(raw)-8+len(extra))+raw[8:36]+extra+raw[36:]
        r=self.recipe(raw);r['protected_ranges']=[]
        r['intervals'].append(dict(start_frame=20000,end_frame=25000,gain_db=-7,ramp_frames=1544,reason='Second synthetic mark'))
        out,record=gain.transform(raw,r)
        self.assertEqual(out[:56],raw[:56]);self.assertEqual(record['data_offset'],56)
        self.assertEqual(out[56+12000*2:56+20000*2],raw[56+12000*2:56+20000*2])
        self.assertEqual((out,record),gain.transform(raw,r))
        original=struct.unpack('<'+'h'*44100,raw[56:]);derived=struct.unpack('<'+'h'*44100,out[56:])
        self.assertTrue(all(abs(b)<=abs(a) for a,b in zip(original,derived)))

    def test_format_unsupported_and_long_inputs_hold(self):
        raw=self.fixture()
        stereo=bytearray(raw);struct.pack_into('<H',stereo,22,2)
        for bad in (bytes(stereo),raw[:12]+b'bad',b'not WAV'):
            with self.assertRaises(ValueError):gain.transform(bad,self.recipe(bad))
        long=raw[:4]+struct.pack('<I',36+44100*2*121)+raw[8:40]+struct.pack('<I',44100*2*121)+b'\0'*(44100*2*121)
        with self.assertRaisesRegex(ValueError,'120 seconds'):gain.transform(long,self.recipe(long))
