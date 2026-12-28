import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'tests/fixtures/semantic'
sys.path.insert(0, str(ROOT / 'tools'))
import semantic_eval as ev


class DialogueScores(unittest.TestCase):
    def setUp(self):
        self.g, self.b, self.c = [ev.read(DATA / (name + '.json'))
                                 for name in ('gold', 'baseline', 'candidate')]

    def test_hand_calculation_and_all_unknown(self):
        report = ev.evaluate(self.g, self.b, self.c)
        group = report['groups'][0]
        first = group['baseline']['first']
        self.assertEqual([first[k]['rate'] for k in ('accuracy', 'abstained', 'unsupported', 'valid')],
                         [.6, 1/6, .25, .9])
        self.assertEqual(group['candidate']['first']['accuracy']['rate'], .4)
        self.assertEqual(group['candidate']['first']['abstained']['rate'], 1)
        self.assertEqual(group['paired']['first'], dict(fixed=1, regressed=4, unpaired=1,
                                                       net=ev.ratio(-3, 9)))
        self.assertEqual(group['paired']['final']['fixed'], 2)
        self.assertEqual(report['cases'][-1]['baseline_first'], 'missing')

    def test_review_is_not_revision(self):
        scores = ev.evaluate(self.g, self.b)['groups'][0]['baseline']
        self.assertEqual(scores['detected'], ev.ratio(1, 3))
        self.assertEqual(scores['false_block'], ev.ratio(1, 6))
        self.assertEqual(scores['revision']['fixed'], 1)
        self.assertNotIn('paired', ev.evaluate(self.g, self.b)['groups'][0])

    def test_disputed_absent_and_invalid(self):
        self.g[0]['gold']['listener'] = 'disputed'
        self.b[1]['first']['listener'] = {'state':'unknown', 'ids':['r1']}
        self.b[2].pop('final')
        report = ev.evaluate(self.g, self.b, [])
        group = report['groups'][0]
        self.assertEqual(group['disputed'], 1)
        self.assertEqual(group['baseline']['first']['accuracy'], ev.ratio(4, 9))
        self.assertEqual(group['baseline']['first']['counts']['invalid'], 1)
        self.assertEqual(group['baseline']['final']['counts']['missing'], 2)
        self.assertEqual(group['candidate']['first']['accuracy'], ev.ratio(0, 9))
        self.assertIsNone(group['candidate']['detected']['rate'])
        self.assertIsNone(group['paired']['first']['net']['rate'])

    def test_multi_party_and_alternatives(self):
        self.g[0]['gold']['listener']['sets'] = [['r3'], ['r1', 'r2']]
        for ids, expected in [(['r2','r1'], 'correct'), (['r1'], 'wrong_entity'),
                              (['r3'], 'correct'), (['r1','r1'], 'invalid'), ([], 'invalid')]:
            self.b[0]['first']['listener']['ids'] = ids
            case = ev.evaluate(self.g, self.b)['cases'][0]
            self.assertEqual(case['baseline_first'], expected)

    def test_inner_no_listener_not_unknown(self):
        labels = dict(listener={'state':'not_applicable'}, mode='inner', speaker={'state':'unknown'})
        self.g[0]['gold'] = labels
        self.b[0]['first'] = dict(listener={'state':'unknown'}, mode='inner')
        self.b[0]['final'] = labels
        report = ev.evaluate(self.g[:1], self.b[:1])
        self.assertEqual([r['baseline_first'] for r in report['cases']], ['wrong_state', 'correct', 'missing'])
        self.assertEqual([r['complete']['n'] for r in report['coverage']], [1,0])
        self.assertTrue(all(r['baseline_final']=='correct' for r in report['cases']))

    def test_no_holdout_leak_and_no_sampling_mix(self):
        self.g[0]['split'] = 'holdout'
        with self.assertRaisesRegex(ValueError, 'holdout'):
            ev.evaluate(self.g, self.b)
        self.g[0]['book'] = 'another'
        self.g[1]['sample'] = 'random'
        groups = ev.evaluate(self.g, self.b)['groups']
        self.assertEqual(sorted(g['targets'] for g in groups if g['dimension']=='all'), [1,1,8])

    def test_equal_book_weight(self):
        self.g[-1]['book'] = 'small'
        report = ev.evaluate(self.g, self.b)
        first = next(r for r in report['macro'] if r['stage'] == 'first')
        self.assertAlmostEqual(first['accuracy'], (6/9 + 0)/2)
        self.assertEqual(first['books'], 2)

    def test_bad_inputs_fail_loudly(self):
        for g, b in [([], []), (self.g*2,self.b), (self.g,self.b*2), (self.g[:1],self.b),
                     (self.g, [dict(id='t01', first={'typo': 'unknown'})]),
                     (self.g, [dict(id='t01', review={'mode':'unknown'})]),
                     ([dict(self.g[0], gold={'speaker': {'state':'known','sets':[]}})], [])]:
            with self.assertRaises(ValueError):
                ev.evaluate(g,b)
        with self.assertRaises(ValueError):
            json.loads('{"id": "a", "id": "b"}', object_pairs_hook=ev.unique_object)

    def test_cli_and_privacy(self):
        result = subprocess.run([sys.executable, str(ROOT/'tools/semantic_eval.py'),
                                 '--gold', str(DATA/'gold.json'), '--baseline', str(DATA/'baseline.json'),
                                 '--candidate', str(DATA/'candidate.json')], capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), ev.evaluate(self.g,self.b,self.c))
        self.assertNotIn(b'"r1"', result.stdout)
        self.assertFalse(result.stderr)
