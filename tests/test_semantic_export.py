import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from semantic_export import export
from semantic_eval import evaluate


class SnapshotExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        source = '甲说“走。”\n乙未回答。'
        (self.base/'source').write_text(source, encoding='utf8')
        self.sha = hashlib.sha256(source.encode()).hexdigest()
        self.source = dict(project='p', chapter='c', sources=[dict(chapter_id='c',sha256=self.sha)])
        self.role = dict(line=1, speaker='甲', mode='dialogue', listener_status='unknown')
        self.beat = dict(scene=dict(roles=[self.role]))
        self.first = dict(source_key='key',body=dict(beats=[self.beat]))
        self.target = dict(id='uid1',line=1,aliases={'甲':'r1','乙':'r2'})
        self.manifest = dict(project='p', chapter='c', source='source',source_sha256=self.sha,
                             targets=[self.target], stages={})

    def put(self, stage, doc):
        raw = json.dumps(doc).encode()
        (self.base/stage).write_bytes(raw)
        self.manifest['stages'][stage] = dict(path=stage, sha256=hashlib.sha256(raw).hexdigest(),
                                             source_key='key')

    def run_export(self):
        self.put('first', self.first)
        return export(self.manifest,self.base)

    def test_cli_first_and_final_to_scorer(self):
        self.put('first',self.first)
        final = dict(scope='chapter',scope_id='c',project_id='p', sources=self.source['sources'],
                     semantic_review={'path':'receipt','sha256':'a'*64},
                     beats=[dict(scene=dict(roles=[dict(self.role,listener_status='confirmed',to='乙')]))])
        self.put('final',final)
        path = self.base/'manifest.json'
        path.write_text(json.dumps(self.manifest))
        ret = subprocess.run([sys.executable, str(ROOT/'tools/semantic_export.py'),str(path)],
                             capture_output=True,check=True)
        rows = json.loads(ret.stdout)
        self.assertNotIn('甲',json.dumps(rows,ensure_ascii=False))
        self.assertEqual(json.loads(ret.stderr)['issues'],{'first':{},'final':{}})
        self.assertNotIn('review',rows[0])
        gold = [dict(id='uid1',book='b',genre='g',split='regression',sample='challenge',
                     gold=dict(listener=dict(state='known',sets=[['r2']])))]
        score = evaluate(gold, rows)['groups'][0]['baseline']
        self.assertEqual(score['revision']['fixed'],1)
        self.assertIsNone(score['detected']['rate'])

    def test_packet_binding(self):
        self.first.update(stage='source',source=self.source)
        self.assertEqual(self.run_export()[0][0]['first']['speaker']['ids'],['r1'])
        self.source['project']='other'
        with self.assertRaises(ValueError):
            self.run_export()

    def test_no_implicit_promotion(self):
        for doc in (self.first,dict(stage='review',document={}),dict(scope='chapter')):
            self.put('final',doc)
            with self.assertRaises(ValueError):
                self.run_export()

    def test_reject_changed_inputs(self):
        self.put('first',self.first)
        (self.base/'first').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'snapshot'):
            export(self.manifest,self.base)
        self.first['source_key']='other'
        with self.assertRaisesRegex(ValueError,'key'):
            self.run_export()
        (self.base/'source').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'source changed'):
            self.run_export()

    def test_ambiguous_or_absent_never_pick_first(self):
        self.beat['scene']['roles'].append(dict(self.role,speaker='乙'))
        self.manifest['targets'].append(dict(id='uid2',line=2))
        rows, issues = self.run_export()
        self.assertEqual(rows,[{'id':'uid1'},{'id':'uid2'}])
        self.assertEqual(issues['first'],{'ambiguous':1,'missing':1})

    def test_exact_span_does_not_inherit_listener(self):
        self.target.update(start=1,end=3)
        self.beat.update(spans=[dict(line=1,speaker='乙',mode='inner',start=1,end=3)])
        rows,_ = self.run_export()
        self.assertEqual(rows[0]['first'],dict(mode='inner',speaker=dict(state='known',ids=['r2'])))
        self.target['end']=4
        self.assertEqual(self.run_export()[1]['first']['missing'],1)

    def test_group_self_and_conflict(self):
        self.role['listener_status']='group'
        self.assertEqual(self.run_export()[1]['first']['group_unmapped'],1)
        self.target['groups']={'first':['r3','r2']}
        self.assertEqual(self.run_export()[0][0]['first']['listener']['ids'],['r2','r3'])
        for state in ('self','none'):
            self.role['listener_status']=state
            self.assertEqual(self.run_export()[0][0]['first']['listener']['state'],'not_applicable')
        self.role.update(listener_status='unknown',to='乙')
        self.assertEqual(self.run_export()[1]['first']['listener_conflict'],1)

    def test_explicit_unknown_distinct_from_unmapped(self):
        self.role.update(speaker='unknown')
        self.assertEqual(self.run_export()[0][0]['first']['speaker'],{'state':'unknown'})
        self.role.update(speaker='后文新名')
        self.assertNotIn('speaker',self.run_export()[0][0]['first'])
        del self.role['listener_status']
        self.assertNotIn('listener',self.run_export()[0][0]['first'])

    def test_bad_coordinates_and_duplicate_targets(self):
        for target in [dict(self.target,id='uid2'), dict(self.target,line=2),
                       dict(id='uid2',line=2,start=1,end=99)]:
            self.manifest['targets']=[self.target,target]
            with self.assertRaises(ValueError):
                self.run_export()
