import copy
import unittest
import test_source_tasks as fixture
from execution_control import digest
from pipeline_contract import write_json,sha256
import source_units as units

class UnitTests(unittest.TestCase):
    def setUp(self):
        self.case=fixture.SourceTaskTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
        self.case.setup_parts();self.p=self.case.project;self.c=self.case.chapter
        self.n=len(self.p.source(self.c)[1].splitlines());self.windows=[[1,self.n]]
    def ref(self,name,obj):
        path=self.p.root/name;write_json(path,obj);return dict(path=name,sha256=sha256(path.read_bytes()))
    def responses(self,change=None):
        pack=units.prepare(self.p,self.c,self.windows);refs=[]
        for i,t in enumerate(pack['tasks']):
            keys=('characters','pronunciations') if t['group']=='people' else ('beats',)
            result={k:copy.deepcopy(self.case.body[k]) for k in keys}
            if change:change(t,result)
            r=dict(task_key=t['task_key'],author='one-source-author',result=result)
            r['review']=dict(target=digest(r),reviewer='independent-fixture',decision='approved',coverage='Synthetic complete owned lines',semantics='Synthetic referent and pending-action checks')
            refs.append(self.ref(f'unit-{i}.json',r))
        return refs
    def test_exact_assembly_still_requires_native_review(self):
        refs=self.responses();r,provenance=units.assemble(self.p,self.c,self.windows,refs,self.case.refs[2])
        self.assertEqual(r['body'],self.case.body);self.assertFalse(provenance['native_ready'])
        self.case.run_step('source','arrival',r)
        with self.assertRaises(ValueError):units.assemble(self.p,self.c,self.windows,refs[:1],self.case.refs[2])
    def test_coverage_stale_review_and_self_review_hold(self):
        for windows in ([[2,self.n]],[[1,self.n-1]],[[1,3],[3,self.n]]):
            with self.assertRaises(ValueError):units.prepare(self.p,self.c,windows)
        from pipeline_contract import read_json
        for change in ('stale','self','rejected'):
            refs=self.responses();r=read_json(self.p.root/refs[0]['path'])
            if change=='stale':r['result']['characters'][0]['traits']=['changed']
            elif change=='self':r['review']['reviewer']=r['author']
            else:r['review']['decision']='rejected'
            refs[0]=self.ref('changed.json',r)
            with self.assertRaises(ValueError):units.assemble(self.p,self.c,self.windows,refs,self.case.refs[2])
    def test_boundary_crossing_beat_is_not_spliced(self):
        self.windows=[[1,3],[4,self.n]]
        def partition(t,r):
            if t['group']=='people' and t['window'][0]>3:
                r['characters']=[]
            if t['group']=='scenes' and t['window'][0]==1:r['beats']=[]
        refs=self.responses(partition)
        with self.assertRaisesRegex(ValueError,'crosses ownership boundary'):
            units.assemble(self.p,self.c,self.windows,refs,self.case.refs[2])
    def test_future_evidence_and_oversized_lists_hold(self):
        def future(t,r):
            if t['group']=='people':r['characters'][0]['evidence'][0]['end_line']=self.n+1
        with self.assertRaisesRegex(ValueError,'prefix'):
            units.assemble(self.p,self.c,self.windows,self.responses(future),self.case.refs[2])
        def large(t,r):
            if t['group']=='people':r['characters']=r['characters']*3
        with self.assertRaisesRegex(ValueError,'schema'):
            units.assemble(self.p,self.c,self.windows,self.responses(large),self.case.refs[2])
