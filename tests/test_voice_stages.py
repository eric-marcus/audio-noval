"""Synthetic source-position voice selection; no provider or private material."""
import copy
import unittest
from unittest.mock import patch

import test_macro_bible as fixtures
from pipeline_contract import Project, read_json, write_json
from execution_control import digest
import test_autonomous_casting as auto
import test_casting_voice_groups as shared
import fish_audiobook
import gemini_audio
from preproduction import file_ref


class VoiceStages(unittest.TestCase):
    setUp = fixtures.MacroBibleTests.setUp
    manual_project = fixtures.MacroBibleTests.manual_project
    fixture = fixtures.MacroBibleTests.fixture
    install = fixtures.MacroBibleTests.install
    macro = fixtures.MacroBibleTests.macro
    cli = fixtures.MacroBibleTests.cli

    def staged(self):
        p, doc = self.macro()
        chapters = p.data['chapters']
        rows = []
        # A return uses the early presentation again, not a new character name.
        for i, (chapter, line, last) in enumerate(((chapters[0], 1, 1), (chapters[0], 2, 2), (chapters[1], 1, len(p.source(chapters[1])[1].splitlines())))):
            quote = p.source(chapter)[1].splitlines()[line-1]
            rows.append(dict(key='stage'+str(i), start=dict(chapter_id=chapter['id'], line=line),
                             end=dict(chapter_id=chapter['id'], line=last), profiles=['Clear voice '+str(i)],
                             evidence=[dict(chapter_id=chapter['id'], start_line=line, end_line=line, quote=quote)]))
        # Fixture arrival has two lines; all source positions are explicitly covered.
        self.assertEqual(len(p.source(chapters[0])[1].splitlines()), 2)
        doc['roles']['keeper']['voice_stages'] = rows
        self.save(doc)
        return p, doc

    def save(self, doc):
        doc['review']['target_sha256'] = digest({k:v for k,v in doc.items() if k!='review'})
        write_json(self.root/'macro.json',doc)

    def test_reviewed_stage_draft_and_distinct_casting_slots(self):
        p, doc = self.staged()
        self.cli('build-bible','--macro-input','macro.json')
        from voice_stages import expand_cast
        from macro_bible import chapter_cast
        roles, _, _, scenes, _ = chapter_cast(Project(self.config))
        expanded, core, settings, groups, scenes = expand_cast(roles, set(doc['core_roles']), {}, [], scenes)
        slots = [r for r in expanded.values() if r.get('canonical_role')=='keeper']
        self.assertEqual(len(slots), 3)
        self.assertEqual([r['profiles'] for r in slots], [r['profiles'] for r in doc['roles']['keeper']['voice_stages']])
        self.assertNotIn('keeper', expanded)
        self.assertEqual(len(core), 5)

    def test_gaps_overlaps_missing_stale_or_unreviewed_stages_hold(self):
        p, good = self.staged()
        mutations = [lambda d:d['roles']['keeper']['voice_stages'][1]['start'].update(line=1),
                     lambda d:d['roles']['keeper']['voice_stages'][0]['end'].update(line=2),
                     lambda d:d['roles']['keeper']['voice_stages'].pop(),
                     lambda d:d['roles']['keeper']['voice_stages'][1]['evidence'][0].update(start_line=1,end_line=1),
                     lambda d:d['roles']['keeper']['voice_stages'][1].update(profiles=['Changed without review'])]
        for i, mutate in enumerate(mutations):
            d=copy.deepcopy(good); mutate(d)
            if i<4:self.save(d)
            else:write_json(self.root/'macro.json',d)
            self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        d=copy.deepcopy(good);d['review']['reviewer']=d['author'];write_json(self.root/'macro.json',d)
        self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)

    run_args=auto.AutonomousCastingTests.run_args
    restrict=auto.AutonomousCastingTests.restrict
    reviewer_fixture=auto.AutonomousCastingTests.reviewer_fixture
    synth=shared.VoiceGroups.synth
    fixed_synth=auto.AutonomousCastingTests.synth_fixture

    def cast(self, reject=False):
        p,doc=self.staged()
        self.cli('build-bible','--macro-input','macro.json')
        self.voice_ids=['fish-narration','fish-alpha','fish-bravo','fish-charlie']
        self.catalog=self.root/'catalog.json';self.evidence=self.root/'provider.json'
        write_json(self.evidence,{'items':[dict(_id=v,state='trained',title=v,description='Clear voice') for v in self.voice_ids]})
        write_json(self.catalog,dict(schema_version='1.0',method='api-recommended',note='Synthetic provider evidence',
            voices=[dict(id=v,title=v,description='Clear voice',evidence=file_ref(p,self.evidence)) for v in self.voice_ids]))
        self.restrict()
        cat=read_json(self.catalog)
        cat['roles']['keeper']['stage_candidates']={'stage0':['fish-bravo'],'stage1':['fish-alpha'],'stage2':['fish-bravo']}
        write_json(self.catalog,cat)
        preview=self.cli('casting-auto',*self.run_args())
        self.plan=read_json(self.root/preview['artifacts']['casting_plan'])
        def hear(prompt,paths,**kw):
            if reject and 'Clear voice 1' in prompt:
                return self.reviewer_fixture(prompt,paths,reject=True,**kw)
            return self.reviewer_fixture(prompt,paths,**kw)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=self.synth),patch.object(gemini_audio,'evaluate_casting',side_effect=hear):
            result=self.cli('casting-auto',*self.run_args(),'--approved-sha256',preview['metrics']['plan_sha256'],status=3 if reject else 0)
        return result,doc

    def test_native_hearing_bible_and_early_late_return_selection(self):
        result,doc=self.cast()
        approval=result['artifacts']['casting_approval']
        locked=read_json(self.root/approval)
        self.assertEqual(set(locked['voices']),{'narrator','keeper','traveler'})
        self.assertEqual([r['voice']['id'] for r in locked['voices']['keeper']['stages']],['fish-bravo','fish-alpha','fish-bravo'])
        self.assertEqual(locked['aliases'],{})
        with patch.object(fish_audiobook,'synthesize',side_effect=AssertionError('no provider')),patch.object(gemini_audio,'evaluate_casting',side_effect=AssertionError('no provider')):
            tampered=copy.deepcopy(locked)
            tampered['voices']['keeper']['stages'][1]['voice']['id']='fish-bravo'
            write_json(self.root/'tampered.json',tampered)
            self.cli('approve-bible','--input','tampered.json',status=1)
            wrong_method=copy.deepcopy(locked);wrong_method['method']='manual';wrong_method.pop('casting_decision')
            write_json(self.root/'manual-stages.json',wrong_method)
            self.cli('approve-bible','--input','manual-stages.json',status=1)
            from casting import checked
            decision=read_json(checked(Project(self.config),locked['casting_decision'],'decision'))
            selected=next(c for n,c in decision['selected'].items() if self.plan['roles'][n].get('voice_stage',{}).get('key')=='stage1')
            take_path=self.root/selected['take']['path'];old=take_path.read_bytes()
            take_path.write_bytes(old+b' ')
            self.cli('approve-bible','--input',approval,status=1)
            take_path.write_bytes(old)
            self.cli('approve-bible','--input',approval)
        p=Project(self.config)
        from voice_stages import at,bind
        lock=p.voices['keeper']
        projected=p.voices['keeper'];projected['stages'][1]['voice']['id']='unapproved'
        self.assertEqual(p.voices['keeper']['stages'][1]['voice']['id'],'fish-alpha')
        self.assertEqual(at(p,lock,'arrival',1)['id'],'fish-bravo')
        self.assertEqual(at(p,lock,'arrival',2)['id'],'fish-alpha')
        self.assertEqual(at(p,lock,'loss',1)['id'],'fish-bravo')
        with self.assertRaisesRegex(ValueError,'position outside source'):at(p,lock,'arrival',999)
        # Full-source mechanical serialization never changes the canonical speaker.
        from audiobook import normalize_body
        source=p.source(p.chapter('arrival'))[1].splitlines()
        body=dict(title='Synthetic',scenes=[dict(id='sc01',segments=[dict(speaker='keeper',text=t) for t in source])])
        normalized=normalize_body(p,body,p.chapter('arrival'))
        self.assertEqual([s['voice_id'] for s in normalized['scenes'][0]['segments']],['fish-bravo','fish-alpha'])
        self.assertEqual(set(normalized['voices']),{'keeper'})
        for options in (False,dict(profile='s3-pro-free',speaker_tag=False,max_bytes=1200)):
            runs=fish_audiobook.plan_runs(dict(normalized,language='en'),options)
            self.assertEqual([r['speaker'] for r in runs],['keeper','keeper'])
            self.assertEqual([r['voice_id'] for r in runs],['fish-bravo','fish-alpha'])
            self.assertEqual([r['segments'] for r in runs],[[1],[2]])
        # Source/final independent acceptance is still required in the native CLI.
        self.cli('context','--chapter','arrival','--start-line','1','--end-line','1',status=1)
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
        ordered_doc=ordered.run_step('order','arrival',ordered.draft('arrival'))
        packet=ordered.run_step('review','arrival',dict(order=ordered_doc,author='local-writer',action='unchanged'))
        ordered.run_step('accept','arrival',dict(packet=packet,review=ordered.approval(packet)))
        from context_builder import ContextBuilder
        prompt,ctx=ContextBuilder(p).prepare(p.chapter('arrival'),1,1)
        self.assertNotIn('__voice_stage_',prompt)
        self.assertNotIn('stage1',prompt)
        self.assertNotIn('Clear voice 1',prompt)
        self.cli('generate','--chapter','arrival','--dry-run')
        proposal=read_json(self.root/'input-plan.json');proposal['scenes'][0]['segments'][1]['speaker']='keeper'
        write_json(self.root/'proposal.json',proposal)
        imported=self.cli('import-plan','--chapter','arrival','--input','proposal.json')
        native_plan=read_json(self.root/imported['artifacts']['plan'])
        self.assertEqual(native_plan['scenes'][0]['segments'][1]['voice_id'],'fish-alpha')
        self.cli('validate','--chapter','arrival')
        preview=self.cli('render','--chapter','arrival','--dry-run')
        self.assertIn('director approval required',preview['metrics']['director_blocker'])
        requests=read_json(self.root/preview['artifacts']['requests'])
        self.assertEqual(requests['runs'][1]['payload']['reference_id'],['fish-alpha'])
        from director_fixture import approve_script
        approve_script(p,p.chapter('arrival'))
        self.cli('render','--chapter','arrival','--dry-run')
        changed=copy.deepcopy(normalized);changed['scenes'][0]['segments'][0]['voice_id']='fish-alpha'
        with self.assertRaisesRegex(ValueError,'source-time stage'):bind(p,p.chapter('arrival'),changed,validate=True)
        missing=copy.deepcopy(normalized);del missing['scenes'][0]['segments'][0]['voice_id']
        with self.assertRaisesRegex(ValueError,'source-time stage'):bind(p,p.chapter('arrival'),missing,validate=True)
        joined=copy.deepcopy(body);joined['scenes'][0]['segments']=[dict(speaker='keeper',text=''.join(source))]
        with self.assertRaisesRegex(ValueError,'split segment'):normalize_body(p,joined,p.chapter('arrival'))
        from s3_free_benchmark import verified,check_generated
        self.assertEqual(verified(p,'keeper'),[])
        write_json(self.root/'stage-s3.json',dict(compile=dict(profile='s3-pro-free')))
        with patch.dict(p.data['render'],{'config':'stage-s3.json'}):
            with self.assertRaisesRegex(ValueError,'unverified generated S3 delivery'):
                check_generated(p,[dict(speaker='keeper',voice_id='fish-alpha',text='Welcome home.',delivery=dict(action='comfort'))])
        # Corrupt source invalidates even a previously read role-local lock.
        (self.root/'sources/loss.txt').write_text('Changed source.\n')
        with self.assertRaisesRegex(ValueError,'source/order/hash'):p.voices['keeper']

    def test_rejected_stage_hearing_cannot_make_bible_approval(self):
        result,_=self.cast(reject=True)
        self.assertNotIn('casting_approval',result['artifacts'])
        self.assertEqual(result['status'],'partial')

    def test_stage_normalization_requires_source_and_rejects_missing_source(self):
        from voice_stages import bind
        p,doc=self.staged()
        from preproduction import sources
        rows=[{k:copy.deepcopy(r[k]) for k in ('key','start','end')} for r in doc['roles']['keeper']['voice_stages']]
        for i,row in enumerate(rows):row['voice']=dict(id='early' if i!=1 else 'later',title='Fixture',description='Fixture voice')
        p.voices={'keeper':dict(rows[0]['voice'],stages=rows,stage_sources=sources(p,p.data['chapters']))}
        source=p.source(p.chapter('arrival'))[1].splitlines()
        body=dict(title='Fixture',voices={'keeper':dict(id='early')},scenes=[dict(id='sc01',segments=[dict(speaker='keeper',text=source[1])])])
        bind(p,p.chapter('arrival'),body,window=(2,2))
        self.assertEqual(body['scenes'][0]['segments'][0]['voice_id'],'later')
        with self.assertRaisesRegex(ValueError,'ordered source'):bind(p,p.chapter('arrival'),body)
        body['scenes'][0]['segments'][0]['text']='!!!'
        with self.assertRaisesRegex(ValueError,'source-bearing'):bind(p,p.chapter('arrival'),body,window=(2,2))
        from audiobook import normalize_body
        with self.assertRaisesRegex(ValueError,'source chapter'):normalize_body(p,body)

    def test_unstaged_voice_override_is_not_a_new_identity_or_voice_route(self):
        p,_=self.macro()
        from audiobook import normalize_body
        body=dict(title='Fixture',scenes=[dict(id='sc01',segments=[dict(speaker='narrator',text='The harbor was quiet.',voice_id='future')])])
        with self.assertRaisesRegex(ValueError,'approved source-time voice stage'):normalize_body(p,body,p.chapter('arrival'))

