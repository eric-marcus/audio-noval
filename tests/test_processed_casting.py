"""Source-free controlled casting, actual synthetic PCM; no provider/hearing calls."""
import copy
import unittest
from pathlib import Path
from unittest.mock import patch
import test_external_casting as fixtures
from pipeline_contract import Project,read_json,write_json,sha256
from preproduction import file_ref
from execution_control import digest,Ledger
import interval_gain
import processed_casting as proc

class ProcessedCasting(unittest.TestCase):
    setUp=fixtures.ExternalCasting.setUp
    manual_project=fixtures.ExternalCasting.manual_project
    fixture=fixtures.ExternalCasting.fixture
    install=fixtures.ExternalCasting.install
    macro=fixtures.ExternalCasting.macro
    cli=fixtures.ExternalCasting.cli
    prepare=fixtures.ExternalCasting.prepare
    review=fixtures.ExternalCasting.review
    target=fixtures.ExternalCasting.target
    save=fixtures.ExternalCasting.save
    args=fixtures.ExternalCasting.args
    human_packet=fixtures.ExternalCasting.human_packet
    separate_qualification=fixtures.ExternalCasting.separate_qualification
    human_args=fixtures.ExternalCasting.human_args
    admit_human=fixtures.ExternalCasting.admit_human

    def processed(self,pairs=False,existing=False):
        if pairs:self.prepare(pairs=True)
        p=self.separate_qualification(revised=False,existing=pairs or existing)
        self.packet['schema_version']=proc.VERSION
        take=self.packet['takes'][0];raw=(self.root/take['audio']['path']).read_bytes()
        recipe=dict(schema_version=interval_gain.VERSION,input_sha256=take['audio']['sha256'],reviewer='fixture-marker',
            reason='Synthetic manual mark',intervals=[dict(start_frame=4000,end_frame=12000,gain_db=-7,
            ramp_frames=1544,reason='Synthetic local interval')],protected_ranges=[])
        write_json(self.root/'gain-recipe.json',recipe)
        derived,_=interval_gain.transform(raw,recipe);(self.root/'derived.wav').write_bytes(derived)
        take['processing']=dict(version=proc.PROCESS,implementation_sha256=sha256(Path(interval_gain.__file__).read_bytes()),
            recipe=file_ref(p,self.root/'gain-recipe.json'),derived_audio=file_ref(p,self.root/'derived.wav'),
            scope=dict(plan_sha256=self.plan_ref['sha256'],role=take['role'],role_sha256=digest(self.plan['roles'][take['role']]),voice=take['voice']))
        self.refresh_approval()
        write_json(self.root/'processing-owner-receipt.json',dict(synthetic=True,authorization=take['processing']))
        take['processing']['approval']=dict(owner='fixture-owner',session='fixture-owner/processing',
            receipt=file_ref(p,self.root/'processing-owner-receipt.json'),answer=file_ref(p,self.root/'processing-approval.json'))
        self.refresh_targets();self.save();return p

    def refresh_approval(self):
        p=Project(self.config);take=self.packet['takes'][0]
        write_json(self.root/'processing-approval.json',dict(decision='approved',target_sha256=digest(proc.target(p,self.plan,self.plan_ref,take)),
            future_use=proc.FUTURE,reason='Synthetic exact processing class/scope approval'))
        if 'approval' in take['processing']:take['processing']['approval']['answer']=file_ref(p,self.root/'processing-approval.json')

    def refresh_targets(self):
        p=Project(self.config);take=self.packet['takes'][0];h=self.packet['human_decisions'][0]
        h['targets'][0].update(audio_sha256=take['processing']['derived_audio']['sha256'],processing_sha256=digest(take['processing']))
        h['qualification']['targets']=copy.deepcopy(h['targets'])
        for name,kind in [('owner-receipt.json','exact derived choice'),('qualification-receipt.json','complete independent processed hearing')]:
            write_json(self.root/name,dict(synthetic=True,kind=kind,heard=h['targets']))
        h['receipt']=file_ref(p,self.root/'owner-receipt.json')
        h['qualification']['receipt']=file_ref(p,self.root/'qualification-receipt.json')

    def test_exact_processed_candidate_separate_raw_qualification_and_bible_gate(self):
        p=self.processed();raw=self.packet['takes'][0]['audio']
        result=self.admit_human();decision=read_json(self.root/result['artifacts']['casting_decision'])
        choice=decision['selected']['narrator'];take=read_json(self.root/choice['take']['path'])
        self.assertEqual(result['metrics']['conditional_processing_roles'],['narrator'])
        self.assertFalse(result['metrics']['ordinary_render_supported'])
        self.assertEqual(take['raw_audio'],raw);self.assertNotEqual(take['audio']['sha256'],raw['sha256'])
        self.assertEqual(choice['processing_requirement']['processing_class'],proc.CLASS)
        self.assertEqual(choice['processing_requirement']['future_use'],proc.FUTURE)
        self.assertNotIn('score',choice);self.assertFalse(choice['quality_approval'])
        self.assertNotEqual(read_json(__import__('preproduction').bible_path(p))['status'],'approved')
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        self.assertEqual(Project(self.config).voices['narrator']['id'],self.packet['takes'][0]['voice'])
        with Ledger(p).db() as db:self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
        heard=read_json(self.root/choice['human_decision']['path'])
        self.assertIn('qualification',heard)

    def test_type_scope_and_stale_bindings_hold(self):
        self.processed();good=copy.deepcopy(self.packet)
        mutations=[lambda d:d.update(schema_version='external-casting/2'),lambda d:d['takes'][0].update(processing=None),
            lambda d:d['takes'][0]['processing'].update(version='invented'),
            lambda d:d['takes'][0]['processing'].update(implementation_sha256='0'*64),
            lambda d:d['takes'][0]['processing']['scope'].update(role='keeper'),
            lambda d:d['takes'][0]['processing']['scope'].update(plan_sha256='0'*64),
            lambda d:d['takes'][0]['processing']['scope'].update(voice='other'),
            lambda d:d['takes'][0]['processing']['recipe'].update(sha256='0'*64),
            lambda d:d['takes'][0]['processing']['derived_audio'].update(sha256='0'*64),
            lambda d:d['takes'][0]['audio'].update(sha256='0'*64)]
        for mutate in mutations:
            self.packet=copy.deepcopy(good);mutate(self.packet);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)

    def test_unintended_pcm_or_recipe_changes_cannot_be_relabelled(self):
        p=self.processed();take=self.packet['takes'][0]
        data=bytearray((self.root/'derived.wav').read_bytes());data[-2]^=1
        (self.root/'derived.wav').write_bytes(data)
        take['processing']['derived_audio']=file_ref(p,self.root/'derived.wav')
        self.refresh_approval();self.refresh_targets();self.save()
        result=self.cli('casting-reuse',*self.human_args(),status=1)
        self.assertIn('exact approved transformation',str(result['errors']))

    def test_missing_approval_or_future_condition_cannot_pass(self):
        p=self.processed();take=self.packet['takes'][0];good=copy.deepcopy(self.packet)
        for mutate in (lambda d:d['takes'][0]['processing'].pop('approval'),
                       lambda d:d['takes'][0]['processing']['approval'].update(owner='impostor'),
                       lambda d:d['takes'][0]['processing']['approval']['answer'].update(sha256='0'*64)):
            self.packet=copy.deepcopy(good);mutate(self.packet);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)
        self.packet=good;take=self.packet['takes'][0]
        value=read_json(self.root/'processing-approval.json');value['future_use']='automatic'
        write_json(self.root/'processing-approval.json',value)
        take['processing']['approval']['answer']=file_ref(p,self.root/'processing-approval.json')
        self.refresh_targets();self.save();self.cli('casting-reuse',*self.human_args(),status=1)

    def test_old_hearing_missing_qualification_and_wrong_processed_target_hold(self):
        self.processed();good=copy.deepcopy(self.packet)
        for mutate in (lambda d:d['human_decisions'][0].pop('qualification'),
                       lambda d:d['human_decisions'][0]['qualification']['targets'][0].update(audio_sha256=d['takes'][0]['audio']['sha256']),
                       lambda d:d['human_decisions'][0]['targets'][0].pop('processing_sha256')):
            self.packet=copy.deepcopy(good);mutate(self.packet);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)
        self.packet=good;h=self.packet['human_decisions'][0]
        path=self.root/h['qualification']['answer']['path'];answer=read_json(path);answer['identity']='uncertain'
        write_json(path,answer);h['qualification']['answer']=file_ref(Project(self.config),path)
        self.save();self.cli('casting-reuse',*self.human_args(),status=1)

    def test_after_approval_tamper_is_rechecked_and_future_render_is_held(self):
        p=self.processed();result=self.admit_human()
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        p=Project(self.config);plan=dict(scenes=[dict(segments=[dict(speaker='narrator')])])
        with self.assertRaisesRegex(ValueError,'controlled processing required'):proc.guard_future_use(p,plan)
        # Unaffected roles do not inherit the restriction just from sharing a project.
        proc.guard_future_use(p,dict(scenes=[dict(segments=[dict(speaker='keeper')])]))
        for filename in ('gain-recipe.json','derived.wav','processing-approval.json',self.packet['takes'][0]['audio']['path']):
            path=self.root/filename;old=path.read_bytes();path.write_bytes(old+b' ')
            with self.assertRaises(ValueError):__import__('preproduction').approved_bible(Project(self.config))
            path.write_bytes(old)
        self.assertTrue(__import__('preproduction').approved_bible(Project(self.config))[0])

    def test_missing_or_raw_ensemble_cannot_substitute_for_derived_pairs(self):
        p=self.processed(pairs=True)
        held=self.admit_human(status=3);self.assertNotIn('casting_approval',held['artifacts'])
        names=self.plan['role_order']
        for i,name in enumerate(names):
            for other in names[:i]:
                targets=[self.target(name,'left'),self.target(other,'right')]
                for t in targets:
                    take=next(r for r in self.packet['takes'] if r['role']==t['role'])
                    if 'processing' in take:
                        t.update(audio_sha256=take['processing']['derived_audio']['sha256'],
                                 binding_sha256=digest(take['binding']),processing_sha256=digest(take['processing']))
                self.review(self.packet,'pair',targets,dict(distinctness=4,reason='Synthetic actually heard derived ensemble',
                    observations=[dict(slot=s,start=0,end=.5,note='Synthetic actual pair observation') for s in ('left','right')]),name+'-'+other)
        self.save();self.assertTrue(self.admit_human()['metrics']['complete'])
        for row in self.packet['reviews']:
            for t in row['targets']:
                if 'processing_sha256' in t:
                    t['audio_sha256']=self.packet['takes'][0]['audio']['sha256'];self.save()
                    self.cli('casting-reuse',*self.human_args(),status=1);return
        self.fail('processed pair fixture absent')

    def test_existing_raw_admission_remains_verifiable(self):
        p=self.prepare();write_json(self.root/'raw-packet.json',self.packet)
        args=list(self.args());args[3]='raw-packet.json'
        preview=self.cli('casting-reuse',*args)
        raw=self.cli('casting-reuse',*args,'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified')
        document=read_json(self.root/raw['artifacts']['casting_approval'])
        self.processed(existing=True);self.assertTrue(self.admit_human()['metrics']['complete'])
        from external_casting import validate_approval
        self.assertEqual(validate_approval(p,document),document['casting_decision'])

    def test_recipe_or_implementation_replay_changes_hold_before_bible(self):
        p=self.processed();result=self.admit_human()
        with patch('interval_gain.transform',return_value=(b'not the actual derivative',{})):
            self.cli('approve-bible','--input',result['artifacts']['casting_approval'],status=1)
        path=self.root/'gain-recipe.json';recipe=read_json(path);recipe['intervals'][0]['gain_db']=-6
        write_json(path,recipe)
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'],status=1)

    def test_native_writing_allowed_but_render_and_quality_entry_points_hold(self):
        p=self.processed();result=self.admit_human()
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        import test_reconcile
        ordered=test_reconcile.Ordered();ordered.book=self.book;original=self.book.body
        def body(chapter='arrival'):
            value=original(chapter)
            value['beats'][0]['scene']=dict(pov='external',distance='distant',roles=[dict(line=1,speaker='narrator',
                want='Describe harbor',obstacle='none',surface='Quiet',subtext='Private',knows='Harbor quiet',
                play='Keep spacious',avoid='Rushing',mode='narration',listener_status='none')])
            return value
        self.book.body=body
        order=ordered.run_step('order','arrival',ordered.draft('arrival'))
        packet=ordered.run_step('review','arrival',dict(order=order,author='local-writer',action='unchanged'))
        ordered.run_step('accept','arrival',dict(packet=packet,review=ordered.approval(packet)))
        self.cli('context','--chapter','arrival','--start-line','1','--end-line','1')
        self.cli('generate','--chapter','arrival','--dry-run')
        proposal=read_json(self.root/'input-plan.json');proposal['scenes'][0]['segments'][1]['speaker']='keeper'
        write_json(self.root/'processed-plan.json',proposal)
        self.cli('import-plan','--chapter','arrival','--input','processed-plan.json')
        p=Project(self.config)
        from director_fixture import approve_script
        approve_script(p,p.chapter('arrival'))
        result=self.cli('render','--chapter','arrival','--dry-run',status=1)
        self.assertIn('controlled processing required',str(result['errors']))
        for command in ('quality-template','deliver'):
            result=self.cli(command,'--chapter','arrival','--run-dir','artifacts/arrival/renders/absent-run',status=1,
                            *(['--input','absent.json'] if command=='deliver' else []))
            self.assertIn('controlled processing required',str(result['errors']))

    def test_conflicting_old_raw_review_is_not_silently_reused(self):
        p=self.prepare();old=copy.deepcopy(self.packet['reviews'][0])
        self.processed(existing=True)
        self.packet['reviews'].append(old);self.save()
        self.cli('casting-reuse',*self.human_args(),status=1)
        self.packet['reviews'].pop();self.save()
        self.assertTrue(self.admit_human()['metrics']['complete'])

    def test_qualification_traits_pronunciation_role_and_full_hearing_remain_required(self):
        p=self.processed();h=self.packet['human_decisions'][0]
        path=self.root/h['qualification']['answer']['path'];good=read_json(path)
        for field,value in (('hard',{}),('pronunciation','uncertain'),('role_fit','conflict'),('heard_complete',False),('trials',[])):
            bad=copy.deepcopy(good);bad[field]=value;write_json(path,bad)
            h['qualification']['answer']=file_ref(p,path);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)

    def cosine_candidate(self):
        import interval_gain_cosine as cosine
        p=self.processed();take=self.packet['takes'][0];processing=take['processing']
        recipe=read_json(self.root/processing['recipe']['path']);recipe['schema_version']=cosine.VERSION
        recipe['intervals'][0]['gain_db']=-8
        write_json(self.root/'cosine-recipe.json',recipe)
        raw=(self.root/take['audio']['path']).read_bytes();derived,_=cosine.transform(raw,recipe)
        (self.root/'cosine-derived.wav').write_bytes(derived)
        processing.update(recipe=file_ref(p,self.root/'cosine-recipe.json'),derived_audio=file_ref(p,self.root/'cosine-derived.wav'))
        processing['implementation_sha256']=proc.processor(p,take)[1]
        self.refresh_approval()
        write_json(self.root/'cosine-authorization.json',dict(synthetic=True,exact_target=proc.target(p,self.plan,self.plan_ref,take)))
        processing['approval']['receipt']=file_ref(p,self.root/'cosine-authorization.json')
        self.refresh_targets();self.save();return p

    def test_explicit_cosine_candidate_admission_and_future_hold(self):
        p=self.cosine_candidate();take=self.packet['takes'][0]
        self.assertNotEqual(take['processing']['implementation_sha256'],sha256(Path(interval_gain.__file__).read_bytes()))
        result=self.admit_human();choice=read_json(self.root/result['artifacts']['casting_decision'])['selected']['narrator']
        self.assertEqual(choice['processing_requirement']['processing_class'],'manual-interval-gain-cosine/1')
        self.assertEqual(choice['processing_requirement']['proof']['schema_version'],'interval-gain-cosine/1')
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        with self.assertRaisesRegex(ValueError,'controlled processing required'):
            proc.guard_future_use(Project(self.config),dict(scenes=[dict(segments=[dict(speaker='narrator')])]))

    def test_cosine_wrong_fingerprint_version_and_protection_hold(self):
        p=self.cosine_candidate();good=copy.deepcopy(self.packet);take=self.packet['takes'][0]
        take['processing']['implementation_sha256']=sha256(Path(interval_gain.__file__).read_bytes());self.save()
        self.cli('casting-reuse',*self.human_args(),status=1)
        self.packet=good;take=self.packet['takes'][0];path=self.root/'cosine-recipe.json';original=read_json(path)
        for mutate in (lambda r:r.update(schema_version='unsupported-cosine/9'),
                       lambda r:r.update(protected_ranges=[dict(start_frame=4001,end_frame=4010,reason='Protected consonant')])):
            recipe=copy.deepcopy(original);mutate(recipe);write_json(path,recipe)
            take['processing']['recipe']=file_ref(p,path);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)

    def test_cosine_reapproved_metadata_cannot_hide_mismatching_waveform(self):
        p=self.cosine_candidate();take=self.packet['takes'][0];path=self.root/'cosine-derived.wav'
        raw=bytearray(path.read_bytes());raw[44+8000*2]^=1;path.write_bytes(raw)
        take['processing']['derived_audio']=file_ref(p,path)
        self.refresh_approval();self.refresh_targets();self.save()
        result=self.cli('casting-reuse',*self.human_args(),status=1)
        self.assertIn('exact approved transformation',str(result['errors']))
