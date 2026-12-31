"""One anonymous audible event, not a person identification. Offline fixtures."""
import copy
import unittest
import test_external_casting as fixtures
from pipeline_contract import Project,read_json,write_json
from execution_control import digest
from preproduction import analysis_path
import test_reconcile


class AnonymousVoice(unittest.TestCase):
    setUp=fixtures.ExternalCasting.setUp
    manual_project=fixtures.ExternalCasting.manual_project
    fixture=fixtures.ExternalCasting.fixture
    install=fixtures.ExternalCasting.install
    cli=fixtures.ExternalCasting.cli
    prepare=fixtures.ExternalCasting.prepare
    target=fixtures.ExternalCasting.target
    review=fixtures.ExternalCasting.review
    save=fixtures.ExternalCasting.save
    args=fixtures.ExternalCasting.args
    admit=fixtures.ExternalCasting.admit

    def macro(self):
        p,doc=fixtures.ExternalCasting.macro(self)
        line=p.source(p.chapter('arrival'))[1].splitlines()[1]
        lo=line.index('"');hi=line.rindex('"')+1
        ref=dict(chapter_id='arrival',start_line=2,end_line=2,quote=line)
        role=doc['roles']['keeper'];role['profiles']=['Female audible voice; age unknown, canonical identity unknown']
        role['evidence']=[ref]
        role['anonymous_event']=dict(source=ref,start=lo,end=hi,voices=1,canonical_identity=None)
        role['audition_trials']=[dict(emotion=e,text='Ah!',source=ref,kind='dialogue',attribution=dict(speaker='keeper',status='confirmed',reason='Confirmed production event assignment only, not a person identity',evidence=[ref])) for e in ('neutral','urgent')]
        doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'});write_json(self.root/'macro.json',doc)
        return p,doc

    def approved(self):
        (self.root/'sources/arrival.txt').write_text('The harbor was quiet.\nA woman cried, "Ah!"\n')
        p=self.prepare();result=self.admit();self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        return Project(self.config)

    def accept(self,*,reject_final=False,scene_roles=None):
        p=Project(self.config);lines=p.source(p.chapter('arrival'))[1].splitlines();line=lines[1];cut=line.index('"')
        ordered=test_reconcile.Ordered();ordered.book=self.book;original=self.book.body
        def body(chapter='arrival'):
            doc=original(chapter);doc['characters']=[]
            doc['beats'][0]['evidence']=[dict(chapter_id=chapter,start_line=n,end_line=n,quote=t) for n,t in enumerate(lines,1)]
            doc['beats'][0]['spans']=[dict(line=2,start=0,end=cut,speaker='narrator',mode='narration'),dict(line=2,start=cut,end=len(line),speaker='unknown',mode='dialogue',anonymous_voice_role='keeper')]
            if scene_roles is not None:doc['beats'][0]['scene']=dict(pov='external',distance='distant',roles=scene_roles)
            return doc
        base=ordered.approval
        def approval(ref):
            result=base(ref)
            for key in result['checks']:
                if '@' in key:result['checks'][key]=[dict(line=n,quote=lines[n-1],decision='accept') for n in map(int,key.partition('@')[2].split(','))]
            return result
        self.book.body=body;ordered.approval=approval
        try:
            request=ordered.run_step('order','arrival',ordered.draft('arrival'))
            packet=ordered.run_step('review','arrival',dict(order=request,author='local-writer',action='unchanged'))
            review=approval(packet)
            if reject_final:
                review['checks']={k:v for k,v in review['checks'].items() if not k.startswith('anonymous_voice[')}
                self.assertIn('independent',ordered.run_step('accept','arrival',dict(packet=packet,review=review),status=1))
            else:ordered.run_step('accept','arrival',dict(packet=packet,review=review))
        finally:self.book.body=original

    def test_exact_event_reaches_native_plan_without_identifying_source_person(self):
        p=self.approved();self.accept()
        source_path=analysis_path(p,'chapter','arrival');before=source_path.read_bytes()
        self.assertEqual(read_json(source_path)['beats'][0]['spans'][-1]['speaker'],'unknown')
        body=dict(title='Fixture',scenes=[dict(id='sc01',segments=[dict(speaker='narrator',text='The harbor was quiet.'),dict(speaker='narrator',text='A woman cried, '),dict(speaker='keeper',text='Ah!')])])
        write_json(self.root/'event-script.json',body)
        result=self.cli('import-plan','--chapter','arrival','--input','event-script.json')
        self.cli('validate','--chapter','arrival')
        self.cli('render','--chapter','arrival','--dry-run')
        self.assertEqual(source_path.read_bytes(),before)
        bad=copy.deepcopy(body);bad['scenes'][0]['segments'][0]['speaker']='keeper'
        write_json(self.root/'bad.json',bad)
        self.cli('import-plan','--chapter','arrival','--input','bad.json','--force',status=1)
        from precast import chapter_skeleton
        skeleton,_=chapter_skeleton(p,p.chapter('arrival'),None)
        self.assertEqual(skeleton['source_segments'][-1]['speaker'],'keeper')
        self.assertNotIn('keeper',read_json(self.root/p.data['preproduction']['bible'])['characters'])
        from context_builder import ContextBuilder
        prompt,_=ContextBuilder(p).prepare(p.chapter('arrival'),1,2)
        self.assertIn('keeper',prompt)
        from precast_preflight import main
        import io,json
        from contextlib import redirect_stdout
        output=io.StringIO()
        with redirect_stdout(output):self.assertEqual(main(['--project',str(self.config),'--chapters','arrival']),0)
        report=json.loads(output.getvalue())['chapters'][0]
        self.assertEqual(report['anonymous_performance_assignments'][0]['source_identity'],'unknown')
        self.assertNotIn('unresolved_vocalization',report['counts'])

    def test_macro_rejects_group_unknown_identity_and_outside_event_material(self):
        self.approved();doc=read_json(self.root/'macro.json')
        from anonymous_voice import validate_macro
        for field,value in [('voices',2),('canonical_identity','someone'),('start',-1)]:
            bad=copy.deepcopy(doc);bad['roles']['keeper']['anonymous_event'][field]=value
            with self.assertRaises(ValueError):validate_macro(Project(self.config),bad)
        bad=copy.deepcopy(doc);bad['roles']['keeper']['audition_trials'][0]['text']='Different words'
        with self.assertRaises(ValueError):validate_macro(Project(self.config),bad)

    def test_known_speaker_or_uncertain_mode_cannot_be_projected_as_event(self):
        p=self.approved();self.accept()
        from anonymous_voice import project_document
        doc=read_json(analysis_path(p,'chapter','arrival'))
        for field,value in [('speaker','traveler'),('mode','unknown'),('start',0)]:
            bad=copy.deepcopy(doc);bad['beats'][0]['spans'][-1][field]=value
            with self.assertRaises(ValueError):project_document(p,p.chapter('arrival'),bad)

    def test_missing_final_review_and_stale_cast_cannot_assign_event(self):
        p=self.approved();self.accept(reject_final=True)
        self.assertFalse(analysis_path(p,'chapter','arrival').exists())
        self.accept()
        doc=read_json(analysis_path(p,'chapter','arrival'))
        from anonymous_voice import project_document
        missing=copy.deepcopy(doc);missing.pop('semantic_review')
        with self.assertRaises(ValueError):project_document(p,p.chapter('arrival'),missing)
        bible=self.root/p.data['preproduction']['bible'];changed=read_json(bible);changed['status']='draft';write_json(bible,changed)
        with self.assertRaises(ValueError):project_document(p,p.chapter('arrival'),doc)
        self.assertIs(project_document(p,p.chapter('arrival'),doc,partial=True),doc)

    def test_macro_scene_notes_follow_verified_anonymous_projection(self):
        p=self.approved()
        self.accept(scene_roles=[dict(line=2,speaker='unknown',want='Cry out',obstacle='Alarm',surface='Audible cry',
            subtext='Unknown',knows='Unknown',play='Brief cry',avoid='Invented identity',mode='dialogue',listener_status='none')])
        from context_builder import ContextBuilder
        path=analysis_path(p,'chapter','arrival');before=path.read_bytes()
        builder=ContextBuilder(p);builder.prepare(p.chapter('arrival'),1,2)
        self.assertEqual(builder.scene_notes['arrival'],[])
        self.assertEqual(path.read_bytes(),before)
        self.cli('generate','--chapter','arrival','--dry-run')
