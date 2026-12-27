"""Offline dialogue review with 48 distinct, synthetic PCM clips."""
import copy
import io
import json
import re
import sys
import tempfile
import unittest
import wave
from collections import Counter
from itertools import product
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

from benchmark_factorial_review import DIMENSIONS, SIDES, evaluate
from pipeline_contract import read_json, sha256, validate_schema
from preproduction import file_ref


class FactorialReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = SimpleNamespace(root=self.root)
        self.batch = 'a' * 64
        self.folder = self.root / 'artifacts' / 'benchmark' / self.batch
        self.trials, self.keys = [], {}
        for n, (line, take, arm) in enumerate(product(range(6), (1, 2), 'ABCD')):
            buf = io.BytesIO()
            with wave.open(buf, 'wb') as out:
                out.setparams((1, 2, 44100, 0, 'NONE', ''))
                out.writeframes((500 + n).to_bytes(2, 'little') * 15000)
            data = bytearray(buf.getvalue())
            data[4:8] = data[40:44] = b'\xff' * 4
            path = self.root / f'cue_secret-{line}-{take}-{arm}.wav'
            path.write_bytes(data)
            ref = file_ref(self.project, path)
            self.keys[ref['sha256']] = line, take, arm
            self.trials.append(dict(line=line, take=take, arm=arm, scene=f'场景{line}</script><img>',
                                    text='原句' if arm in 'AB' else '改词',
                                    control='cue_secret' if arm in 'BD' else None, audio=ref))

    def evaluate(self, review=None):
        result = dict(schema_version='1.0', operation='tts-benchmark', status='ok', project_id='fixture',
                      chapter_id=None, errors=[], artifacts={}, metrics={'requests': 0})
        evaluate(self.project, self.folder, self.batch, self.trials, review, result)
        validate_schema(result, 'result')
        return result

    def ballot(self, extra=False):
        self.evaluate()
        doc = read_json(self.folder / 'blind.json')
        doc.update(reviewer='评审员', extra=extra)
        doc['pairs'] = [p for p in doc['pairs'] if extra or p['session'] <= 2]
        for p in doc['pairs']:
            p['preferred'] = max(SIDES, key=lambda s: self.keys[p[s]][2])
            p['ratings'] = {s: dict(dict.fromkeys(DIMENSIONS, 'yes'), note='清楚 | <可用>', flag=False) for s in SIDES}
        return doc

    def test_sessions_are_complementary_blind_and_reproducible(self):
        result = self.evaluate()
        self.assertEqual(result['metrics']['review_pairs'], 48)
        page = self.folder / 'listen.html'
        source = page.read_text()
        self.assertNotIn('<img>', source)
        self.assertNotIn('cue_secret', source)
        payload = json.loads(re.search('application/json">(.*?)</script>', source)[1])
        self.assertEqual(payload['sheet'], read_json(self.folder / 'blind.json'))
        self.assertEqual(set(payload['clips']), set(self.keys))
        for clip in payload['clips'].values():
            self.assertEqual(set(clip), {'scene', 'text'})
        pairs = payload['sheet']['pairs']
        self.assertEqual(len({p['pair'] for p in pairs}), 60)
        for session in (1, 2, 3):
            used = Counter()
            for p in pairs:
                self.assertEqual(set(p), {'pair', 'session', 'take', 'left', 'right'})
                if p['session'] != session:
                    continue
                used.update([p['left'], p['right']])
                line, take, a = self.keys[p['left']]
                other, turn, b = self.keys[p['right']]
                self.assertEqual((line, take), (other, turn))
                self.assertEqual(turn, p['take'])
                expected = ('AD',) if session == 3 else (('AC', 'BD'), ('AB', 'CD'))[(line + take + session) % 2]
                self.assertIn(''.join(sorted((a, b))), expected)
            self.assertEqual(used, Counter(k for k, t in self.keys.items() if session < 3 or t[2] in 'AD'))
        self.assertEqual(len(list((self.folder / 'audio').glob('*.wav'))), 48)
        for name in self.keys:
            with wave.open(str(self.folder / 'audio' / (name + '.wav'))) as wav:
                self.assertEqual(wav.getnframes(), 15000)
        self.evaluate()
        self.assertEqual(page.read_text(), source)

    def test_direct_votes_only_and_unmodified_archive(self):
        for extra in (False, True):
            ballot = self.ballot(extra)
            ballot['pairs'].reverse()
            result = self.evaluate(ballot)
            scores = result['metrics']['factorial_scores']
            self.assertEqual(set(scores), {'AC', 'BD', 'AB', 'CD'} | ({'AD'} if extra else set()))
            for edge, count in scores.items():
                self.assertEqual(count['votes'][edge[1]], 12)
                self.assertEqual(count['consistent'], 6)
                self.assertEqual(count['candidates'], dict.fromkeys('012345', edge[1]))
            artifacts = result['artifacts']
            self.assertEqual(read_json(self.root / artifacts['review']), ballot)
            doc = read_json(self.root / artifacts['factorial_review'])
            self.assertEqual(doc['scores'], scores)
            self.assertEqual(doc['review'], file_ref(self.project, self.root / artifacts['review']))
            self.assertIn('清楚 &#124; &lt;可用&gt;', (self.root / artifacts['review_summary']).read_text())
            self.assertNotIn('capabilities', artifacts)
            self.assertFalse(list(self.folder.parent.glob('*.json')))

    def test_quality_disagreement_conflicts_ties_and_uncertainty(self):
        ballot = self.ballot()
        for p in ballot['pairs']:
            line, take, arm = self.keys[p[p['preferred']]]
            if arm == 'C' and line == 0:
                p['preferred'] = 'tie' if take == 1 else 'uncertain'
            elif arm == 'C' and line == 1:
                p['ratings'][p['preferred']]['flag'] = True
            elif arm == 'C' and line == 2:
                p['ratings'][p['preferred']]['fit'] = 'uncertain'
            elif arm == 'C' and line == 3 and take == 1:
                p['preferred'] = 'left' if p['preferred'] == 'right' else 'right'
            elif line == 4:
                for side in SIDES:
                    if self.keys[p[side]][2] == 'C':
                        p['ratings'][side]['accurate'] = 'no'
        result = self.evaluate(ballot)
        scores = result['metrics']['factorial_scores']['AC']
        self.assertEqual(scores['votes'], {'A': 1, 'C': 9, 'tie': 1, 'uncertain': 1})
        self.assertEqual(scores['consistent'], 4)
        self.assertEqual(scores['issues']['C']['accurate']['no'], 2)
        self.assertEqual(scores['issues']['C']['fit']['uncertain'], 2)
        self.assertEqual(scores['candidates'], {'5': 'C'})
        self.assertGreater(result['metrics']['director_review'], 0)

    def test_rejects_invalid_review_before_archive(self):
        ballot = self.ballot()
        for mutate in (lambda d,p: d.update(protocol_sha256='b'*64), lambda d,p: d.update(reviewer=' '),
                       lambda d,p: d.update(extra=True), lambda d,p: d['pairs'].pop(),
                       lambda d,p: d['pairs'].__setitem__(1, p), lambda d,p: p.update(take=3-p['take']),
                       lambda d,p: p.update(session=True), lambda d,p: p.update(pair='forged'),
                       lambda d,p: p.update(left=p['right']), lambda d,p: p.update(preferred='A'),
                       lambda d,p: p['ratings']['left'].update(note='  '),
                       lambda d,p: p['ratings']['right'].update(natural=True),
                       lambda d,p: p['ratings']['right'].pop('meaning')):
            data = copy.deepcopy(ballot)
            mutate(data, data['pairs'][0])
            with self.assertRaises(ValueError):
                self.evaluate(data)
        self.assertFalse(list(self.folder.glob('review-*')))

    def test_incomplete_matrix_changed_file_and_duplicate_pcm(self):
        self.trials[0]['take'] = True
        with self.assertRaisesRegex(ValueError, 'take'):
            self.evaluate()
        self.trials[0]['take'] = 1
        path = self.root / self.trials[1]['audio']['path']
        first = self.root / self.trials[0]['audio']['path']
        altered = bytearray(first.read_bytes())
        altered[4:8] = (len(altered) - 8).to_bytes(4, 'little')
        path.write_bytes(altered)
        with self.assertRaisesRegex(ValueError, 'SHA'):
            self.evaluate()
        self.trials[1]['audio']['sha256'] = sha256(altered)
        with self.assertRaisesRegex(ValueError, 'duplicate factorial PCM'):
            self.evaluate()
        self.trials.pop()
        with self.assertRaisesRegex(ValueError, '48'):
            self.evaluate()
        self.assertFalse(self.folder.exists())


    def test_positive_boxes_and_negative_note_retain_original_observations(self):
        ballot = self.ballot()
        vote = ballot['pairs'][0]
        vote['ratings']['left']['note'] = '这里不太自然'
        result = self.evaluate(ballot)
        conflict = read_json(self.root / result['artifacts']['conflicts'])['pending'][0]
        self.assertEqual(conflict['audio_sha256'], vote['left'])
        self.assertIn('check_note', conflict['reasons'])
        self.assertEqual(len(conflict['observations']), 2)
        self.assertEqual(conflict['observations'][0]['pair'], vote['pair'])
        self.assertEqual(read_json(self.root / result['artifacts']['review']), ballot)


if __name__ == '__main__':
    unittest.main()
