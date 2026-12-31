"""Literal synthetic vectors; no private audio or perceptual equivalence claims."""
import io
import struct
import unittest
import wave
from pipeline_contract import sha256
import interval_gain as linear
import interval_gain_cosine as cosine
import test_interval_gain as fixtures

class CosineGain(unittest.TestCase):
    def wav(self,samples):
        stream=io.BytesIO()
        with wave.open(stream,'wb') as w:
            w.setparams((1,2,44100,0,'NONE','not compressed'))
            w.writeframes(struct.pack('<'+'h'*len(samples),*samples))
        return stream.getvalue()

    def recipe(self,raw,count,ramp=5):
        return dict(schema_version=cosine.VERSION,input_sha256=sha256(raw),reviewer='synthetic-marker',
            reason='Synthetic raised cosine',protected_ranges=[],intervals=[dict(start_frame=0,end_frame=count,
            gain_db=-8,ramp_frames=ramp,reason='Exact synthetic interval')])

    def test_literal_numpy_float64_reference_vector(self):
        # Independent NumPy 2.5.5 endpoint-inclusive vector, rounded nearest-even.
        samples=[32767,-32768,10000,-10000,12345,-23456,1,-1,24000,-24000,30000,-30000,15000,-15000]
        expected=[32767,-29880,6991,-4863,4915,-9338,0,0,9555,-9555,14588,-20972,13678,-15000]
        raw=self.wav(samples);recipe=self.recipe(raw,len(samples))
        derived,proof=cosine.transform(raw,recipe)
        self.assertEqual(list(struct.unpack('<14h',derived[44:])),expected)
        self.assertEqual(derived[:44],raw[:44]);self.assertEqual(len(raw),len(derived))
        self.assertFalse(proof['casting_approval']);self.assertEqual(proof['schema_version'],cosine.VERSION)
        with self.assertRaises(ValueError):linear.transform(raw,recipe)
        old=dict(recipe,schema_version=linear.VERSION)
        self.assertNotEqual(linear.transform(raw,old)[0],derived)
        with self.assertRaises(ValueError):cosine.transform(raw,old)

    def test_protected_ranges_noop_bounds_and_unsupported_shape(self):
        raw=fixtures.IntervalGain.fixture(self);recipe=fixtures.IntervalGain.recipe(self,raw)
        recipe['schema_version']=cosine.VERSION
        derived,_=cosine.transform(raw,recipe)
        self.assertEqual(derived[:44+4000*2],raw[:44+4000*2])
        self.assertEqual(derived[44+12000*2:],raw[44+12000*2:])
        recipe['intervals'][0]['gain_db']=0
        self.assertEqual(cosine.transform(raw,recipe)[0],raw)
        recipe['intervals'][0]['gain_db']=-8
        recipe['intervals'][0]['start_frame']=3999
        with self.assertRaisesRegex(ValueError,'protected'):cosine.transform(raw,recipe)
        recipe['intervals']=[]
        self.assertEqual(cosine.transform(raw,recipe)[0],raw)
        recipe['curve']='invented'
        with self.assertRaises(ValueError):cosine.transform(raw,recipe)

    def test_linear_bytes_and_golden_output_are_unchanged(self):
        raw=fixtures.IntervalGain.fixture(self);recipe=fixtures.IntervalGain.recipe(self,raw)
        self.assertEqual(sha256(linear.transform(raw,recipe)[0]),'ca5073fee7c94e1b865eba7d17aec0451e9e01151b55ca528513ddb2071a4d77')

    def test_1544_frame_endpoint_numpy_reference_digest(self):
        # Frozen independent NumPy 2.5.5 result; NumPy is NOT a runtime dependency.
        count=2*1544+100;samples=[((i*7919+12345)%65536)-32768 for i in range(count)]
        raw=self.wav(samples);derived,_=cosine.transform(raw,self.recipe(raw,count,1544))
        self.assertEqual(sha256(derived),'08743bc97c6713f74714fce1782efa3d0d6b94e3ff10e0a3a875a38dfa7caa60')

    def test_cosine_cli_exclusive_and_never_migrates_linear_recipe(self):
        import contextlib,json,tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);raw=fixtures.IntervalGain.fixture(self)
            (root/'input.wav').write_bytes(raw)
            recipe=fixtures.IntervalGain.recipe(self,raw)
            (root/'recipe.json').write_text(json.dumps(recipe))
            args=['--experimental','--input',str(root/'input.wav'),'--recipe',str(root/'recipe.json'),'--output-dir',str(root/'output')]
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(cosine.main(args),1)
            self.assertFalse((root/'output').exists())
            recipe['schema_version']=cosine.VERSION;(root/'recipe.json').write_text(json.dumps(recipe))
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(cosine.main(args),0)
            self.assertEqual((root/'output/derived.wav').read_bytes(),cosine.transform(raw,recipe)[0])
            proof=json.loads((root/'output/provenance.json').read_text())
            self.assertEqual(proof['recipe_sha256'],sha256((root/'recipe.json').read_bytes()))
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(cosine.main(args),1)
            self.assertEqual((root/'input.wav').read_bytes(),raw)
