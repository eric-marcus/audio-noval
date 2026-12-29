import copy,unittest
from unittest.mock import patch
import test_context
from context_builder import ContextBuilder
from pipeline_contract import Project,read_json,write_json,sha256,validate_schema
from execution_control import digest
import artistic_brief as art
class ArtisticTests(unittest.TestCase):
    setUp=test_context.ContextTests.setUp
    manual_project=test_context.ContextTests.manual_project
    def fixture(self):
        project=self.manual_project();chapter=project.chapter('arrival')
        raw,text=project.source(chapter);self.n=len(text.splitlines())
        note=dict(chapter_id='arrival',source_sha256=sha256(raw),summary='The scene introduces a guarded exchange.',uncertainties=['Do not decide unstated motives.'])
        write_json(self.root/'note.json',note);refs=[dict(path='note.json',sha256=sha256((self.root/'note.json').read_bytes()))]
        self.body=dict(version='artistic-brief/1',project_id=project.id,revision=1,author='global-director',inputs=refs,
            macro=dict(artistic_thesis='GLOBAL_MACRO_ONLY',narrative_arc='Keep the broad movement coherent.',principal_arcs=['Allow trust to develop without inventing motives.'],uncertainties=['Unclear motives remain unclear.']),
            guidance=[dict(id='g1',chapter_id='arrival',source_sha256=sha256(raw),start_line=1,end_line=self.n,available_from=1,text='Use restrained contrast; only if justified by this source, let tension ease.')])
        self.project=project
        return art.prepare(project,refs)
    def install(self):
        brief=copy.deepcopy(self.body);brief['review']=dict(target_sha256=digest(self.body),reviewer='independent-QA',decision='approved',scope='Conditional artistic scope, no local facts',source_time='No later knowledge supplied',uncertainty='Preserve source uncertainty')
        write_json(self.root/'brief.json',brief);data=read_json(self.config);data['artistic_brief']=dict(path='brief.json',sha256=sha256((self.root/'brief.json').read_bytes()));write_json(self.config,data)
        self.project=Project(self.config);return brief
    def test_macro_before_native_finalization_and_scoped_writer_binding(self):
        packet=self.fixture();self.assertEqual(packet['status'],'provisional_not_native_readiness')
        self.install();p=self.project;c=p.chapter('arrival')
        prompt,context=ContextBuilder(p,load_bible=False).prepare(c,1,self.n)
        self.assertIn('source-facing writer',prompt);self.assertIn('restrained contrast',prompt)
        self.assertNotIn('GLOBAL_MACRO_ONLY',prompt);self.assertEqual(context['artistic_brief'],p.data['artistic_brief'])
        validate_schema(context,'context')
        plan=p.envelope(dict(title='test',summary='',language=p.data['language'],scenes=[]),c)
        self.assertEqual(plan['artistic_brief'],p.data['artistic_brief'])
        from director_reconcile import source_packet
        self.assertIn('SOURCE-FACING WRITER',source_packet(p,c)['prompt'])
    def test_source_review_bounds_and_config_staleness(self):
        self.fixture();valid=self.install()
        for field,value in [('reviewer','global-director'),('target_sha256','f'*64),('decision','reject')]:
            bad=copy.deepcopy(valid);bad['review'][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):art.validate(self.project,bad)
        (self.root/'note.json').write_text('{}')
        with self.assertRaises(ValueError):art.current(self.project)
    def test_reveal_window_and_future_identity_hold(self):
        self.fixture();self.body['guidance'][0]['available_from']=2;self.body['guidance'][0]['start_line']=2;self.install()
        with self.assertRaisesRegex(ValueError,'later-available'):ContextBuilder(self.project,load_bible=False).prepare(self.project.chapter('arrival'),1,self.n)
        self.fixture();self.body['guidance'][0]['text']='Do not reveal 林舟 yet.';self.install()
        doc=dict(characters=[dict(name='林舟',aliases=[],as_of_line=2,evidence=[dict(start_line=2,end_line=2)])])
        with self.assertRaisesRegex(ValueError,'future identity'):art.project_guidance(self.project,self.project.chapter('arrival'),1,1,doc)
    def test_missing_or_wrong_plan_brief_rejected_and_optout_unchanged(self):
        self.fixture();self.install();p=self.project;c=p.chapter('arrival')
        # The new provenance check runs before downstream plan/Bible readiness.
        base=p.envelope(dict(title='test',summary='',language=p.data['language'],scenes=[]),c)
        base.pop('artistic_brief')
        with self.assertRaises(ValueError):p.validate_plan(base,c)
        data=read_json(self.config);data.pop('artistic_brief');write_json(self.config,data)
        with self.assertRaisesRegex(ValueError,'configuration changed'):art.current(p)
        old=Project(self.config);self.assertIsNone(art.current(old))

    def test_input_and_scope_caps_no_hidden_macro_context(self):
        self.fixture();old_project=self.project;self.install()
        with self.assertRaisesRegex(ValueError,'configuration changed'):art.current(old_project)
        bad=copy.deepcopy(self.body);bad['guidance'][0]['end_line']=self.n+1
        bad['review']=dict(target_sha256=digest(bad),reviewer='qa',decision='approved',scope='check',source_time='check',uncertainty='check')
        with self.assertRaises(ValueError):art.validate(self.project,bad)
        note=read_json(self.root/'note.json');note['summary']='x'*1201;write_json(self.root/'note.json',note)
        refs=[dict(path='note.json',sha256=sha256((self.root/'note.json').read_bytes()))]
        with self.assertRaisesRegex(ValueError,'bounded macro'):art.prepare(self.project,refs)

    def test_hierarchical_provisional_note_covers_multiple_sources(self):
        self.fixture();note=read_json(self.root/'note.json')
        bindings=[]
        for chapter in self.project.data['chapters']:
            bindings.append(dict(chapter_id=chapter['id'],source_sha256=sha256(self.project.source(chapter)[0])))
        note=dict(sources=bindings,summary=note['summary'],uncertainties=note['uncertainties'])
        write_json(self.root/'range-note.json',note)
        result=art.prepare(self.project,[dict(path='range-note.json',sha256=sha256((self.root/'range-note.json').read_bytes()))])
        self.assertEqual(result['notes'][0]['coverage']['count'],len(bindings))
        self.assertNotIn('source_sha256',str(result['notes']))

    def test_book_baseline_reaches_ordinary_chapters_and_scoped_override(self):
        self.fixture()
        self.body['writer_baseline']=[dict(id='style',text='Keep the narrative voice lucid; preserve unstated motives.')]
        self.body['guidance'][0]['replaces']=['style']
        self.install()
        p=self.project
        # Synthetic book-sized catalog: no chapter-specific artistic items added.
        template=copy.deepcopy(p.chapter('arrival'))
        for i in range(1039):
            c=dict(template,id=f'ordinary-{i}')
            p.data['chapters'].append(c)
        for chapter_id in ('ordinary-0','ordinary-519','ordinary-1038'):
            ref,rows=art.project_guidance(p,p.chapter(chapter_id),1,1)
            self.assertEqual(ref,p.data['artistic_brief'])
            self.assertEqual([r['id'] for r in rows],['style'])
            self.assertEqual(rows[0]['scope'],'book')
        prompt,packet=ContextBuilder(p,load_bible=False).prepare(p.chapter('ordinary-519'),1,1)
        self.assertIn('narrative voice lucid',prompt)
        self.assertNotIn('restrained contrast',prompt)
        self.assertNotIn('GLOBAL_MACRO_ONLY',prompt)
        self.assertEqual(packet['artistic_brief'],p.data['artistic_brief'])
        _,rows=art.project_guidance(p,p.chapter('arrival'),1,self.n)
        self.assertEqual([r['id'] for r in rows],['g1'])
        self.assertEqual(rows[0]['replaces'],['style'])
        self.body['guidance'][0].pop('replaces');self.install()
        _,rows=art.project_guidance(self.project,self.project.chapter('arrival'),1,self.n)
        self.assertEqual([r['id'] for r in rows],['style','g1'])

    def test_baseline_review_future_identity_and_override_boundaries(self):
        self.fixture();self.body['writer_baseline']=[dict(id='style',text='Do not reveal 林舟 yet.')];self.install()
        doc=dict(characters=[dict(name='林舟',aliases=[],as_of_line=2,evidence=[dict(start_line=2,end_line=2)])])
        with self.assertRaisesRegex(ValueError,'future identity'):
            art.project_guidance(self.project,self.project.chapter('arrival'),1,1,doc)
        self.body['writer_baseline'][0]['text']='Maintain clear narration.'
        self.body['guidance'][0].update(start_line=2,available_from=2,replaces=['style']);self.install()
        with self.assertRaisesRegex(ValueError,'later-available'):
            art.project_guidance(self.project,self.project.chapter('arrival'),1,self.n)
        self.body['guidance'][0]['available_from']=1;self.install()
        with self.assertRaisesRegex(ValueError,'replacement boundary'):
            art.project_guidance(self.project,self.project.chapter('arrival'),1,self.n)
        _,rows=art.project_guidance(self.project,self.project.chapter('arrival'),1,1)
        self.assertEqual([r['id'] for r in rows],['style'])
        valid=self.install();valid['writer_baseline'][0]['text']='Changed without a fresh review'
        with self.assertRaisesRegex(ValueError,'stale'):art.validate(self.project,valid)

    def test_baseline_invalid_shapes_conflicts_and_stale_source_hold(self):
        self.fixture();self.body['writer_baseline']=[dict(id='style',text='Maintain clear narration.')]
        for value in ([dict(id='style',text='x',speaker='invented')], [dict(id='style',text='x'*301)], [dict(id='style',text='x')]*2):
            self.body['writer_baseline']=value;self.install()
            with self.assertRaises(ValueError):art.current(self.project)
        self.body['writer_baseline']=[dict(id='style',text='Maintain clear narration.')]
        self.body['guidance'][0]['replaces']=['missing'];self.install()
        with self.assertRaisesRegex(ValueError,'replacement'):art.current(self.project)
        self.body['guidance'][0]['replaces']=['style']
        second=copy.deepcopy(self.body['guidance'][0]);second['id']='g2';self.body['guidance'].append(second);self.install()
        with self.assertRaisesRegex(ValueError,'competing'):
            art.project_guidance(self.project,self.project.chapter('arrival'),1,self.n)
        self.body['guidance'].pop();self.install()
        source=self.root/self.project.chapter('arrival')['source'];source.write_bytes(source.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'source changed'):art.current(self.project)

    def test_combined_guidance_budget_and_required_prompt_budget_hold(self):
        self.fixture();self.body['writer_baseline']=[dict(id=f'b{i}',text='a'*300) for i in range(4)]
        self.body['guidance'][0]['text']='b'*600
        second=copy.deepcopy(self.body['guidance'][0]);second['id']='g2';self.body['guidance'].append(second);self.install()
        with self.assertRaisesRegex(ValueError,'2400'):
            art.project_guidance(self.project,self.project.chapter('arrival'),1,self.n)
        self.body['guidance']=[];self.body['writer_baseline']=[dict(id='style',text='Keep narrative intent clear.')];self.install()
        data=read_json(self.config);data['context_budget']={'max_prompt_chars':1024,'max_support_chars':0};write_json(self.config,data)
        with self.assertRaisesRegex(ValueError,'nothing was silently removed'):
            ContextBuilder(Project(self.config),load_bible=False).prepare(self.project.chapter('arrival'),1,self.n)
