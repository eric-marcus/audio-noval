import copy,json,unittest
from test_precast import PrecastTests
from pipeline_contract import read_json,write_json,sha256
from preproduction import analysis_path,BODY_KEYS
from execution_control import digest
from legacy_director_audit import audit
import precast
class LegacyAuditTests(unittest.TestCase):
    setUp=PrecastTests.setUp
    run_step=PrecastTests.run_step
    approval=PrecastTests.approval
    fixture=PrecastTests.fixture
    def legacy(self):
        self.project=self.fixture();self.path=analysis_path(self.project,'chapter','arrival')
        self.doc=read_json(self.path);self.doc.pop('semantic_review');write_json(self.path,self.doc)
        self.before=self.path.read_bytes()
    def evidence(self):
        body={k:self.doc[k] for k in (*BODY_KEYS,'closing_state') if k in self.doc}
        return dict(chapter_id='arrival',author='old writer',reviewer='independent',decision='approved',
            source_sha256=sha256(self.project.source(self.project.chapter('arrival'))[0]),body_sha256=digest(body))
    def ref(self,obj):
        write_json(self.book.root/'old-review.json',obj)
        return dict(chapter_id='arrival',path='old-review.json',sha256=sha256((self.book.root/'old-review.json').read_bytes()))
    def test_valid_old_provenance_does_not_create_native_approval(self):
        self.legacy();result=audit(self.project,['arrival'],[self.ref(self.evidence())]);row=result['chapters'][0]
        self.assertEqual(row['evidence'][0]['status'],'legacy_provenance_matched_NOT_native_approval')
        self.assertFalse(row['native_review_verified']);self.assertFalse(row['render_ready'])
        self.assertEqual(self.path.read_bytes(),self.before)
        with self.assertRaises(ValueError):precast.prepare(self.project,['arrival'])
        with self.assertRaises(ValueError):precast.prepare(self.project,['arrival'],allow_unresolved=True)
    def test_missing_ambiguous_rejected_stale_reviews_hold(self):
        self.legacy()
        self.assertFalse(audit(self.project,['arrival'])['chapters'][0]['native_review_verified'])
        for field,value in [('reviewer',None),('reviewer',['a','b']),('reviewer','old writer'),('source_sha256','f'*64),('body_sha256','f'*64),('decision','reject')]:
            old=self.evidence();old[field]=value
            with self.subTest(field=field):self.assertTrue(audit(self.project,['arrival'],[self.ref(old)])['chapters'][0]['evidence'][0]['gaps'])
        ref=self.ref(self.evidence());ref['sha256']='a'*64
        self.assertTrue(audit(self.project,['arrival'],[ref])['chapters'][0]['evidence'][0]['gaps'])
        self.assertEqual(self.path.read_bytes(),self.before)
    def test_current_receipt_and_unknown_readiness_remain_separate(self):
        project=self.fixture(unresolved=True);path=analysis_path(project,'chapter','arrival');before=path.read_bytes()
        row=audit(project,['arrival'])['chapters'][0]
        self.assertTrue(row['native_review_verified']);self.assertEqual(row['attribution_status'],'held');self.assertFalse(row['render_ready'])
        self.assertEqual(path.read_bytes(),before)
        doc=read_json(path);doc['semantic_review']['sha256']='f'*64;write_json(path,doc)
        self.assertFalse(audit(project,['arrival'])['chapters'][0]['native_review_verified'])

    def test_native_replay_in_versioned_output_preserves_original(self):
        from pipeline_contract import Project
        from preproduction import load_chapter
        self.legacy();original_config=self.book.config
        original_source=self.project.source(self.project.chapter('arrival'))[0]
        config=read_json(original_config);config['output_dir']='migration-v1-artifacts'
        config.setdefault('preproduction',{})['semantic_review_from']='arrival'
        config['preproduction']['bible']='migration-v1-artifacts/preproduction/final_bible.json'
        new_config=self.book.root/'project-migration-v1.json';write_json(new_config,config)
        body={k:self.doc[k] for k in (*BODY_KEYS,'closing_state') if k in self.doc}
        self.book.config=new_config
        try:
            key=self.run_step('source','arrival')['source_key']
            draft=self.run_step('source','arrival',dict(source_key=key,author='legacy-proposer',body=body))
            invalid=self.approval(draft);invalid['reviewer']='legacy-proposer'
            self.assertTrue(self.run_step('order','arrival',dict(draft=draft,source_review=invalid),1))
            order=self.run_step('order','arrival',dict(draft=draft,source_review=self.approval(draft)))
            packet=self.run_step('review','arrival',dict(order=order,author='migration-director',action='unchanged'))
            invalid=self.approval(packet);invalid['target']='f'*64
            self.assertTrue(self.run_step('accept','arrival',dict(packet=packet,review=invalid),1))
            self.run_step('accept','arrival',dict(packet=packet,review=self.approval(packet)))
            migrated=Project(new_config);doc,_=load_chapter(migrated,migrated.chapter('arrival'))
            self.assertIn('semantic_review',doc)
            self.assertTrue(audit(migrated,['arrival'])['chapters'][0]['native_review_verified'])
        finally:self.book.config=original_config
        self.assertEqual(self.path.read_bytes(),self.before)
        self.assertEqual(self.project.source(self.project.chapter('arrival'))[0],original_source)

    def test_missing_roles_future_source_and_invalid_json_stay_unready(self):
        self.legacy();doc=copy.deepcopy(self.doc);doc['beats'][0]['scene']['roles']=[];write_json(self.path,doc)
        row=audit(self.project,['arrival'])['chapters'][0]
        self.assertIn('validation_error',row);self.assertFalse(row['native_review_verified'])
        doc=copy.deepcopy(self.doc);doc['sources'][0]['sha256']='e'*64;write_json(self.path,doc)
        self.assertIn('validation_error',audit(self.project,['arrival'])['chapters'][0])
        doc=copy.deepcopy(self.doc);doc['characters'][0].update(as_of_line=5,evidence=[dict(chapter_id='arrival',start_line=5,end_line=5,quote=self.lines[4])]);write_json(self.path,doc)
        self.assertIn('validation_error',audit(self.project,['arrival'])['chapters'][0])
        self.path.write_text('{invalid')
        self.assertEqual(audit(self.project,['arrival'])['chapters'][0]['status'],'invalid_analysis')
