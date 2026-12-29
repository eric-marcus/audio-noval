"""Synthetic macro-backed production. Provider and audio work stays simulated."""
import copy
import unittest
from unittest.mock import patch
import test_artistic_brief as artistic_tests
import test_preproduction as preproduction_tests
from pipeline_contract import Project, read_json, write_json, sha256
from preproduction import file_ref, sources
from execution_control import digest


class MacroBibleTests(unittest.TestCase):
    setUp = artistic_tests.ArtisticTests.setUp
    manual_project = artistic_tests.ArtisticTests.manual_project
    fixture = artistic_tests.ArtisticTests.fixture
    install = artistic_tests.ArtisticTests.install
    cli = preproduction_tests.PreproductionTests.cli

    def macro(self):
        self.fixture()
        p=Project(self.config)
        write_json(self.root/'note.json',dict(sources=[dict(chapter_id=c['id'],source_sha256=sha256(p.source(c)[0])) for c in p.data['chapters']],summary='The complete synthetic book follows arrival and loss.',uncertainties=[]))
        self.body['inputs']=[file_ref(p,self.root/'note.json')]
        self.install()
        data=read_json(self.config)
        data['preproduction']={'required':True,'basis':'macro'}
        write_json(self.config,data)
        p=Project(self.config)
        quote=p.source(p.chapter('arrival'))[1].splitlines()[0]
        evidence=dict(chapter_id='arrival',start_line=1,end_line=1,quote=quote)
        doc=dict(schema_version='macro/1',project_id=p.id,author='synthetic-director',
                 sources=sources(p,p.data['chapters']),artistic_brief=p.data['artistic_brief'],
                 narration=dict(direction='Clear restrained narration'),
                 roles={name:dict(profiles=['Clear voice'],evidence=[evidence]) for name in ('narrator','keeper','traveler')},
                 core_roles=['narrator','keeper','traveler'],questions=[])
        doc['review']=dict(target_sha256=digest(doc),reviewer='synthetic-independent-reader',decision='approved',
                           comprehension='Checked literary understanding, plot and principal arcs',
                           coverage='All catalogued source covered',identity='Audition identities checked against source',
                           casting='Profiles and excerpts suitable for actual auditions',uncertainty='No blocking uncertainty',resolutions={})
        write_json(self.root/'macro.json',doc)
        return p,doc

    def test_macro_draft_before_any_native_chapter_analysis(self):
        p,doc=self.macro()
        with patch('model_client.call_with_retries',side_effect=AssertionError('provider prohibited')):
            preview=self.cli('build-bible','--macro-input','macro.json','--dry-run')
            self.assertEqual(preview['status'],'dry_run')
            self.assertFalse((p.output/'preproduction/final_bible.json').exists())
            result=self.cli('build-bible','--macro-input','macro.json')
        bible=read_json(self.root/result['artifacts']['bible'])
        self.assertEqual(bible['basis'],'macro')
        self.assertEqual(bible['chapters'],{})
        self.assertFalse((p.output/'preproduction/chapters').exists())
        self.cli('context','--chapter','arrival','--start-line','1','--end-line','1',status=1)
        approval=read_json(self.root/result['artifacts']['casting'])
        approval['reviewer']='synthetic'; approval['voices']={n:dict(id='fixture-'+n,title=n,description=n) for n in doc['roles']}
        write_json(self.root/'approve.json',approval)
        r=self.cli('approve-bible','--input','approve.json',status=1)
        self.assertIn('audio-reviewed',str(r['errors']))

    def audition(self, reuse_supporting=False):
        import test_autonomous_casting as auto
        import gemini_audio, fish_audiobook
        from pipeline_contract import file_sha256
        self.voice_ids=['fish-narration','fish-alpha','fish-bravo','fish-charlie']
        self.catalog=self.root/'catalog.json'; self.evidence=self.root/'provider.json'
        write_json(self.evidence,{'items':[dict(_id=v,state='trained',title=v,description='Clear voice') for v in self.voice_ids]})
        write_json(self.catalog,dict(schema_version='1.0',method='api-recommended',note='synthetic provider evidence',
            voices=[dict(id=v,title=v,description='Clear voice',evidence=file_ref(Project(self.config),self.evidence)) for v in self.voice_ids]))
        auto.AutonomousCastingTests.restrict(self)
        if reuse_supporting:
            catalog=read_json(self.catalog)
            for name in ('keeper','traveler'):
                catalog['roles'][name]=dict(tier='supporting',candidates=['fish-bravo'])
            write_json(self.catalog,catalog)
        args=auto.AutonomousCastingTests.run_args(self)
        preview=self.cli('casting-auto',*args)
        audition_plan=read_json(self.root/preview['artifacts']['casting_plan'])
        self.assertTrue(audition_plan['macro_casting'])
        self.assertEqual(len(audition_plan['co_scene_pairs']),0 if reuse_supporting else 3)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'), patch.object(fish_audiobook,'synthesize',side_effect=lambda *a,**kw:auto.AutonomousCastingTests.synth_fixture(self,*a,**kw)), patch.object(gemini_audio,'evaluate_casting',side_effect=lambda *a,**kw:auto.AutonomousCastingTests.reviewer_fixture(self,*a,**kw)):
            result=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'],status=3 if reuse_supporting else 0)
        return result if reuse_supporting else result['artifacts']['casting_approval']

    def test_native_audition_approval_then_just_in_time_local_writer(self):
        p,doc=self.macro()
        self.cli('build-bible','--macro-input','macro.json')
        approval=self.audition()
        # Approval must replay the audio evidence locally without any provider call.
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('network prohibited')),patch('gemini_audio.evaluate_casting',side_effect=AssertionError('network prohibited')):
            self.cli('approve-bible','--input',approval)
        result=self.cli('context','--chapter','arrival','--start-line','1','--end-line','1',status=1)
        self.assertIn('chapters/arrival.json',str(result['errors']))
        import test_reconcile
        ordered=test_reconcile.Ordered();ordered.book=self.book
        original_body=self.book.body
        def local_body(chapter='arrival'):
            body=original_body(chapter)
            body['beats'][0]['scene']=dict(pov='external',distance='distant',roles=[dict(
                line=1,speaker='narrator',want='Describe the harbor',obstacle='none',surface='Quiet',
                subtext='PRIVATE_LOCAL_MOTIVE',knows='The harbor is quiet',play='Keep the opening spacious',avoid='Rushing',mode='narration',listener_status='none')])
            return body
        self.book.body=local_body
        order=ordered.run_step('order','arrival',ordered.draft('arrival'))
        packet=ordered.run_step('review','arrival',dict(order=order,author='local-writer',action='unchanged'))
        ordered.run_step('accept','arrival',dict(packet=packet,review=ordered.approval(packet)))
        self.assertFalse((p.output/'preproduction/chapters/loss.json').exists())
        context=self.cli('context','--chapter','arrival','--start-line','1','--end-line','1')
        self.assertTrue(context['artifacts'])
        p=Project(self.config)
        from context_builder import ContextBuilder
        prompt,ctx=ContextBuilder(p).prepare(p.chapter('arrival'),1,1)
        self.assertIn('local_analysis',ctx)
        self.assertNotIn('GLOBAL_MACRO_ONLY',prompt)
        self.assertIn('Keep the opening spacious',prompt)
        self.assertNotIn('PRIVATE_LOCAL_MOTIVE',prompt)
        # Full native generate dry-run prepares all actual source windows.
        self.cli('generate','--chapter','arrival','--dry-run')
        from macro_bible import local_ref
        ref=local_ref(p,p.chapter('arrival'))
        proposal=read_json(self.root/'input-plan.json')
        proposal['scenes'][0]['segments'][1]['speaker']='keeper'
        write_json(self.root/'proposal.json',proposal)
        imported=self.cli('import-plan','--chapter','arrival','--input','proposal.json')
        plan=read_json(self.root/imported['artifacts']['plan'])
        self.cli('validate','--chapter','arrival')
        from director_fixture import approve_script
        approve_script(p,p.chapter('arrival'))
        # Read-only native request preview reaches the existing script approval gate.
        self.cli('render','--chapter','arrival','--dry-run')
        with patch('preproduction.ask',return_value=proposal):
            generated=self.cli('generate','--chapter','arrival','--force')
        generated_plan=read_json(self.root/generated['artifacts']['plan'])
        self.assertEqual(generated_plan['local_analysis'],plan['local_analysis'])
        # Unapproved voices retain native plan checks.
        unknown=copy.deepcopy(proposal)
        unknown['scenes'][0]['segments'][1]['speaker']='unapproved-character'
        write_json(self.root/'unknown.json',unknown)
        self.cli('import-plan','--chapter','arrival','--input','unknown.json','--force',status=1)
        self.assertEqual(plan['local_analysis'],ref)
        self.cli('context','--chapter','loss','--start-line','1','--end-line','1',status=1)
        # Current local analysis is not a Bible prerequisite but is a plan dependency.
        changed=copy.deepcopy(plan);changed['local_analysis']['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'local analysis'):
            p.validate_plan(changed,p.chapter('arrival'))
        from macro_bible import verify_contexts
        altered=copy.deepcopy(ctx);altered['local_analysis']['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'changed during generation'):
            verify_contexts(p,p.chapter('arrival'),[(prompt,altered)])
        # Whitespace changes still change exact local provenance, without changing Bible inputs.
        local_path=self.root/ref['path'];local_raw=local_path.read_bytes()
        local_path.write_bytes(local_raw+b' ')
        from preproduction import approved_bible
        approved_bible(Project(self.config))
        self.cli('validate','--chapter','arrival',status=1)
        local_path.write_bytes(local_raw)
        def change_during_generation(*args,**kwargs):
            local_path.write_bytes(local_raw+b' ')
            return proposal
        with patch('preproduction.ask',side_effect=change_during_generation):
            held=self.cli('generate','--chapter','arrival','--force',status=1)
        self.assertIn('changed during generation',str(held['errors']))
        local_path.write_bytes(local_raw)
        # A later source change still invalidates the whole-book Bible.
        path=self.root/p.chapter('loss')['source'];path.write_text(path.read_text()+'Changed.\n')
        self.cli('validate','--chapter','arrival',status=1)

    def test_macro_input_negative_cases(self):
        p,doc=self.macro()
        for mutate in (
            lambda d:d['sources'].reverse(),
            lambda d:d['roles']['keeper']['evidence'][0].update(quote='invented quote'),
            lambda d:d['review'].update(reviewer=d['author']),
            lambda d:d['review'].update(decision='rejected'),
            lambda d:d['review'].update(target_sha256='0'*64),
            lambda d:d.update(core_roles=['missing']),
            lambda d:d.update(core_roles=[{}]),
            lambda d:d['review'].update(reviewer=' SYNTHETIC-DIRECTOR '),
        ):
            bad=copy.deepcopy(doc);mutate(bad);write_json(self.root/'macro.json',bad)
            self.cli('build-bible','--macro-input','macro.json',status=1)
        write_json(self.root/'macro.json',doc)
        self.cli('build-bible','--macro-input','macro.json','--director-model',status=1)
        self.cli('build-bible',status=1)

    def test_missing_coverage_and_postbuild_tampering_hold(self):
        p,doc=self.macro()
        self.cli('build-bible','--macro-input','macro.json')
        raw=(self.root/'macro.json').read_bytes()
        (self.root/'macro.json').write_bytes(raw+b' ')
        self.cli('casting-auto','--input','absent.json','--model','fixture',status=1)
        (self.root/'macro.json').write_bytes(raw)
        # Even a genuinely re-reviewed brief with partial coverage cannot compile.
        note=read_json(self.root/'note.json');note['sources']=note['sources'][:1]
        write_json(self.root/'note.json',note)
        self.body['inputs']=[file_ref(p,self.root/'note.json')];self.install()
        doc['artistic_brief']=read_json(self.config)['artistic_brief']
        doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
        write_json(self.root/'macro.json',doc)
        result=self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        self.assertIn('every catalogued chapter',str(result['errors']))

    def test_macro_cannot_disable_bible_or_use_test_workflow(self):
        p,doc=self.macro()
        data=read_json(self.config);data['preproduction']['required']=False;write_json(self.config,data)
        result=self.cli('generate','--chapter','arrival','--dry-run',status=1)
        self.assertIn('required=true',str(result['errors']))

    def test_large_catalog_macro_build_without_chapter_files(self):
        p,doc=self.macro()
        data=read_json(self.config)
        data['chapters'] += [dict(id='synthetic-'+str(i),title='Synthetic',source='sources/loss.txt') for i in range(1098)]
        write_json(self.config,data);p=Project(self.config)
        refs=[]
        bindings=[dict(chapter_id=c['id'],source_sha256=sha256(p.source(c)[0])) for c in data['chapters']]
        for i in range(0,len(bindings),256):
            path=self.root/('coverage-'+str(i)+'.json')
            write_json(path,dict(sources=bindings[i:i+256],summary='Synthetic complete reading shard',uncertainties=[]))
            refs.append(file_ref(p,path))
        self.body['inputs']=refs;self.install();p=Project(self.config)
        doc['sources']=sources(p,data['chapters']);doc['artistic_brief']=p.data['artistic_brief']
        doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
        write_json(self.root/'macro.json',doc)
        result=self.cli('build-bible','--macro-input','macro.json')
        self.assertEqual(result['metrics']['covered_chapters'],1100)
        self.assertFalse((p.output/'preproduction/chapters').exists())

    def test_sparse_excerpts_cannot_authorize_actor_reuse(self):
        p,doc=self.macro()
        doc['core_roles']=['narrator']
        for role,key,line in (('keeper','arrival',2),('traveler','loss',1)):
            quote=p.source(p.chapter(key))[1].splitlines()[line-1]
            doc['roles'][role]['evidence']=[dict(chapter_id=key,start_line=line,end_line=line,quote=quote)]
        doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
        write_json(self.root/'macro.json',doc)
        self.cli('build-bible','--macro-input','macro.json')
        result=self.audition(reuse_supporting=True)
        self.assertNotIn('casting_approval',result['artifacts'])
        self.assertTrue(result['metrics']['unresolved'])
