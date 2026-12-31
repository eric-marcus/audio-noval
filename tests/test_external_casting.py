"""Source-free external evidence fixtures; no synthesis, hearing or network."""
import copy
import io
import wave
import unittest
from unittest.mock import patch

import test_macro_bible as fixtures
from execution_control import Ledger,digest,Paused
from pipeline_contract import Project,read_json,write_json
from preproduction import file_ref
import casting


class ExternalCasting(unittest.TestCase):
    setUp=fixtures.MacroBibleTests.setUp
    manual_project=fixtures.MacroBibleTests.manual_project
    fixture=fixtures.MacroBibleTests.fixture
    install=fixtures.MacroBibleTests.install
    macro=fixtures.MacroBibleTests.macro
    cli=fixtures.MacroBibleTests.cli

    def prepare(self,pairs=False,stages=False,presentations=False):
        p,doc=self.macro()
        if not pairs:
            doc['core_roles']=['narrator']
        if stages or presentations:
            doc['roles']['keeper']['voice_stages']=[]
            for i,c in enumerate(p.data['chapters']):
                lines=p.source(c)[1].splitlines()
                doc['roles']['keeper']['voice_stages'].append(dict(key='s'+str(i),
                    start=dict(chapter_id=c['id'],line=1),end=dict(chapter_id=c['id'],line=len(lines)),
                    profiles=['Clear source-grounded fixture voice '+str(i)],
                    evidence=[dict(chapter_id=c['id'],start_line=1,end_line=1,quote=lines[0])]))
            if presentations:
                doc['roles']['keeper']['voice_presentations']=doc['roles']['keeper'].pop('voice_stages')
                for row in doc['roles']['keeper']['voice_presentations']:
                    row.pop('start');row.pop('end')
        if not pairs or stages or presentations:
            doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
            write_json(self.root/'macro.json',doc)
        built=self.cli('build-bible','--macro-input','macro.json')
        self.casting_template=built['artifacts']['casting']
        p=Project(self.config)
        self.voice_ids=['fixture-narrator','fixture-keeper','fixture-traveler']
        if presentations:self.voice_ids.append('fixture-second-presentation')
        write_json(self.root/'provider.json',dict(items=[dict(_id=v,state='trained',title=v,description='Clear voice') for v in self.voice_ids]))
        write_json(self.root/'catalog.json',dict(schema_version='1.0',method='api-recommended',note='Synthetic metadata',
            voices=[dict(id=v,title=v,description='Clear voice',evidence=file_ref(p,self.root/'provider.json')) for v in self.voice_ids],
            roles={n:dict(candidates=[v],tier='core' if pairs or n=='narrator' else 'supporting') for n,v in zip(('narrator','keeper','traveler'),self.voice_ids)}))
        if presentations:
            catalog=read_json(self.root/'catalog.json');catalog['roles']['keeper']['stage_candidates']={'s0':['fixture-keeper'],'s1':['fixture-second-presentation']}
            write_json(self.root/'catalog.json',catalog)
        preview=self.cli('casting-auto','--input','catalog.json','--model','fixture-audio',
                         '--max-requests','0','--max-audio-seconds','0','--max-model-calls','0')
        self.plan_path=preview['artifacts']['casting_plan'];self.plan=read_json(self.root/self.plan_path)
        self.plan_ref=file_ref(p,self.root/self.plan_path)
        packet=dict(schema_version='external-casting/1',project_id=p.id,plan=self.plan_ref,producer='fixture-original-producer',takes=[],reviews=[])
        self.audio={}
        from external_casting import binding
        for i,name in enumerate(self.plan['role_order'],1):
            voice=self.plan['roles'][name]['candidates'][0]
            # Handcrafted WAV fixture, not generated/provider audio or a hearing.
            stream=io.BytesIO()
            with wave.open(stream,'wb') as w:
                w.setparams((1,2,44100,0,'NONE','not compressed'))
                amp=500+i*100
                w.writeframes((amp.to_bytes(2,'little',signed=True)+(-amp).to_bytes(2,'little',signed=True))*44100)
            path=self.root/(name+'.wav');path.write_bytes(stream.getvalue())
            receipt=self.root/(name+'-request.json');write_json(receipt,dict(synthetic=True,binding=binding(self.plan,name,voice)))
            audio=file_ref(p,path);self.audio[name]=audio
            packet['takes'].append(dict(role=name,voice=voice,binding=binding(self.plan,name,voice),audio=audio,
                                        request_receipt=file_ref(p,receipt),usage=None))
            trials=self.plan['roles'][name]['trials'];length=2/len(trials)
            row=dict(slot='candidate-01',identity='pass',hard={key:dict(verdict='pass',note='Synthetic trait fixture',trial=1) for key in self.plan['roles'][name]['profile']['hard']},
                     fit=4,range=4,clarity=4,naturalness=4,consistency=4,reason='Synthetic structural fixture',
                     trials=[dict(trial=j,start=(j-1)*length,end=j*length-.001,note='Synthetic timed fixture') for j in range(1,len(trials)+1)])
            self.review(packet,'role',[self.target(name,'candidate-01')],dict(candidates=[row]),name)
        if presentations:
            names=self.plan['role_order']
            for i,name in enumerate(names):
                for other in names[:i]:
                    if self.plan['roles'][name].get('presentation_pool') and self.plan['roles'][other].get('presentation_pool'):
                        self.review(packet,'pair',[self.target(name,'left'),self.target(other,'right')],dict(distinctness=4,reason='Synthetic presentation contrast',
                            observations=[dict(slot=s,start=0,end=.5,note='Synthetic timed fixture') for s in ('left','right')]),name+'-'+other)
                        packet['reviews'][-1]['criterion']='shared-actor-performance'
        self.packet=packet;self.save()
        self.addCleanup(patch.stopall)
        for target in ('fish_audiobook.synthesize','gemini_audio.evaluate_casting'):
            patch(target,side_effect=AssertionError('provider calls forbidden')).start()
        return p

    def target(self,name,slot):
        return dict(slot=slot,role=name,voice=self.plan['roles'][name]['candidates'][0],audio_sha256=self.audio[name]['sha256'],role_sha256=digest(self.plan['roles'][name]))

    def review(self,packet,kind,targets,value,key):
        p=Project(self.config)
        path=self.root/(key+'-answer.json');write_json(path,value)
        receipt=self.root/(key+'-hearing.json');write_json(receipt,dict(synthetic=True,session='fixture-session',heard=[t['audio_sha256'] for t in targets]))
        packet['reviews'].append(dict(kind=kind,criterion='role-fit' if kind=='role' else 'voice-distinction',reviewer='fixture-independent-hearer',session='fixture-thread/turn-'+key,
                                     receipt=file_ref(p,receipt),answer=file_ref(p,path),targets=targets,usage=None))

    def save(self):
        write_json(self.root/'external.json',self.packet)

    def args(self):
        return ('--plan',self.plan_path,'--input','external.json','--verifier','fixture-authorized-operator',
                '--authorized-reviewer','fixture-independent-hearer')

    def admit(self,status=0):
        preview=self.cli('casting-reuse',*self.args())
        return self.cli('casting-reuse',*self.args(),'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified',status=status)

    def test_native_bible_lock_with_zero_dispatches_and_preserved_unknown_usage(self):
        p=self.prepare()
        result=self.admit()
        self.assertTrue(result['metrics']['complete'])
        self.assertEqual(result['metrics']['new_dispatches'],0)
        self.assertTrue(all(r['usage'] is None for r in result['metrics']['external_usage']))
        document=read_json(self.root/result['artifacts']['casting_approval'])
        self.assertEqual(document['method'],'verified-external')
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        self.assertEqual(Project(self.config).voices['keeper']['id'],'fixture-keeper')
        with Ledger(p).db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM external_casting_authorizations').fetchone()[0],1)
        # Approval does not make the original receipts mutable afterward.
        (self.root/'keeper-hearing.json').write_text('{}')
        from preproduction import approved_bible
        with self.assertRaisesRegex(ValueError,'SHA changed'):approved_bible(Project(self.config))

    def test_partial_originals_or_missing_review_never_auto_dispatch_or_approve(self):
        self.prepare()
        self.packet['reviews']=self.packet['reviews'][:1];self.save()
        result=self.admit(status=3)
        self.assertFalse(result['metrics']['complete'])
        self.assertNotIn('casting_approval',result['artifacts'])
        self.assertTrue(any('missing admitted' in v for v in result['metrics']['unresolved'].values()))
        decision=read_json(self.root/result['artifacts']['casting_decision']);decision['complete']=True
        p=Project(self.config);ref=casting.publish(p,'external-decisions',decision)
        forged=read_json(self.root/self.casting_template)
        forged.update(method='verified-external',reviewer='Forged',casting_decision=ref,
                      voices={n:dict(id=self.plan['roles'][n]['candidates'][0],title=n,description=n) for n in self.plan['roles']})
        write_json(self.root/'forged.json',forged)
        self.cli('approve-bible','--input','forged.json',status=1)

    def test_exact_attestation_required_and_preview_has_no_authorization(self):
        p=self.prepare()
        preview=self.cli('casting-reuse',*self.args())
        self.cli('casting-reuse',*self.args(),'--approved-sha256',preview['metrics']['admission_sha256'],status=1)
        self.cli('casting-reuse',*self.args(),'--approved-sha256','0'*64,'--attest-verified',status=1)
        from external_casting import Evidence
        # A hand-written authorization file is not the local operator's grant.
        from external_casting import inspect
        _,_,audit=inspect(p,self.plan_ref,file_ref(p,self.root/'external.json'),'fixture-authorized-operator',['fixture-independent-hearer'])
        ref=casting.publish(p,'external-authorizations',dict(audit=audit,attestation='verified originals, authorized independent hearing and accurate request/profile/usage provenance'))
        with self.assertRaisesRegex(ValueError,'operator authorization'):Evidence(p,ref)

    def test_wrong_request_profile_audio_or_reviewer_hold(self):
        self.prepare();good=copy.deepcopy(self.packet)
        changes=[lambda d:d['takes'][0]['binding'].update(voice='other'),
                 lambda d:d['reviews'][0]['targets'][0].update(role_sha256='0'*64),
                 lambda d:d['reviews'][0]['targets'][0].update(audio_sha256='0'*64),
                 lambda d:d['reviews'][0].update(reviewer='unauthorized'),
                 lambda d:d.update(producer='fixture-independent-hearer')]
        for change in changes:
            self.packet=copy.deepcopy(good);change(self.packet);self.save()
            self.cli('casting-reuse',*self.args(),status=1)

    def test_incomplete_decimal_or_rejected_ratings_are_not_promoted(self):
        self.prepare()
        row=self.packet['reviews'][0];path=self.root/row['answer']['path'];good=read_json(path)
        for mutate in (lambda r:r.update(fit=3.9),lambda r:r.pop('identity'),lambda r:r['trials'].pop()):
            bad=copy.deepcopy(good);mutate(bad['candidates'][0]);write_json(path,bad)
            row['answer']=file_ref(Project(self.config),path);self.save()
            self.cli('casting-reuse',*self.args(),status=1)
        good['candidates'][0]['identity']='uncertain';write_json(path,good);row['answer']=file_ref(Project(self.config),path);self.save()
        result=self.admit(status=3)
        self.assertNotIn('casting_approval',result['artifacts'])

    def test_missing_ensemble_pair_is_a_real_hold(self):
        self.prepare(pairs=True)
        result=self.admit(status=3)
        self.assertNotIn('casting_approval',result['artifacts'])
        self.assertTrue(any('ensemble' in reason for reason in result['metrics']['unresolved'].values()))

    def test_all_required_actual_pair_records_complete_selection(self):
        self.prepare(pairs=True)
        names=self.plan['role_order']
        for i,name in enumerate(names):
            for other in names[:i]:
                if sorted((name,other)) not in self.plan['co_scene_pairs']:continue
                targets=[self.target(name,'left'),self.target(other,'right')]
                self.review(self.packet,'pair',targets,dict(distinctness=4,reason='Synthetic comparison fixture',
                    observations=[dict(slot=s,start=0,end=.5,note='Synthetic timed fixture') for s in ('left','right')]),name+'-'+other)
        self.save()
        self.assertTrue(self.admit()['metrics']['complete'])
        self.packet['reviews'][-1]['criterion']='shared-actor-performance';self.save()
        self.cli('casting-reuse',*self.args(),status=1)

    def test_stage_profiles_and_origins_survive_native_bible_lock(self):
        self.prepare(stages=True)
        result=self.admit()
        document=read_json(self.root/result['artifacts']['casting_approval'])
        self.assertEqual(len(document['voices']['keeper']['stages']),2)
        self.assertNotIn('event',read_json(self.root/read_json(self.root/result['artifacts']['casting_decision'])['selected'][self.plan['role_order'][0]]['take']['path']))
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        self.assertEqual(len(Project(self.config).voices['keeper']['stages']),2)

    def test_changed_source_and_receipt_are_not_rebound_to_old_authorization(self):
        self.prepare()
        preview=self.cli('casting-reuse',*self.args())
        (self.root/'keeper-request.json').write_text('{"changed":true}')
        self.cli('casting-reuse',*self.args(),'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified',status=1)
        self.packet['takes'][1]['request_receipt']=file_ref(Project(self.config),self.root/'keeper-request.json');self.save()
        self.cli('casting-reuse',*self.args(),'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified',status=1)
        (self.root/'sources/arrival.txt').write_text('Changed synthetic source.\n')
        self.cli('casting-reuse',*self.args(),status=1)

    def test_existing_cancelled_native_scope_is_not_revived(self):
        p=self.prepare()
        ledger=Ledger(p);ledger.approve(self.plan_ref['sha256'],self.plan['budget'],self.plan)
        with patch.object(Ledger,'active',side_effect=Paused('inactive batch: cancelled')):
            error=self.cli('casting-reuse',*self.args(),status=3)
        self.assertNotIn('casting_approval',error['artifacts'])

    def test_original_answer_pointer_preserves_scores_without_invention(self):
        self.prepare()
        row=self.packet['reviews'][0];path=self.root/row['answer']['path']
        original=read_json(path);write_json(path,dict(actual_response=original))
        row['answer']=file_ref(Project(self.config),path);row['answer_pointer']='/actual_response';self.save()
        self.assertTrue(self.admit()['metrics']['complete'])
        row['answer_pointer']='/nonexistent';self.save()
        self.cli('casting-reuse',*self.args(),status=1)


    def human_packet(self, revised=False, pairs=False, existing=False):
        from external_casting import binding
        import s3_free
        p=Project(self.config) if existing else self.prepare(pairs=pairs)
        self.packet['schema_version']='external-casting/2'
        self.packet['human_decisions']=[]
        name='narrator';take=next(r for r in self.packet['takes'] if r['role']==name)
        if revised:
            deliveries=[{} for _ in self.plan['roles'][name]['trials']]
            take['delivery_revision']=deliveries
            take['binding']['compiled']='\n'.join(s3_free.segment(dict(text=t['text'],delivery=d),{})
                for t,d in zip(self.plan['roles'][name]['trials'],deliveries))
            path=self.root/take['request_receipt']['path']
            write_json(path,dict(synthetic=True,binding=take['binding']))
            take['request_receipt']=file_ref(p,path)
        target=self.target(name,'selected')
        target['binding_sha256']=digest(take['binding'])
        answer=dict(decision='select',heard_complete=True,identity='pass',role_fit='pass',pronunciation='pass',
            hard=read_json(self.root/self.packet['reviews'][0]['answer']['path'])['candidates'][0]['hard'],reason='Synthetic owner choice, not autonomous scores',findings='Synthetic complete hearing',
            trials=read_json(self.root/self.packet['reviews'][0]['answer']['path'])['candidates'][0]['trials'],
            residual_defects=['Synthetic known breath defect retained'],quality_approval=False)
        write_json(self.root/'owner-answer.json',answer)
        write_json(self.root/'owner-receipt.json',dict(synthetic=True,owner='fixture-owner',heard=take['audio']))
        self.packet['human_decisions'].append(dict(owner='fixture-owner',session='fixture-owner-thread/turn',
            receipt=file_ref(p,self.root/'owner-receipt.json'),answer=file_ref(p,self.root/'owner-answer.json'),targets=[target]))
        self.packet['reviews']=[r for r in self.packet['reviews'] if r['targets'][0]['role']!=name]
        self.save()
        return p

    def human_args(self):
        return (*self.args(),'--authorized-owner','fixture-owner')

    def admit_human(self,status=0):
        preview=self.cli('casting-reuse',*self.human_args())
        return self.cli('casting-reuse',*self.human_args(),'--approved-sha256',preview['metrics']['admission_sha256'],
                        '--attest-verified',status=status)

    def test_genuine_owner_choice_revised_delivery_no_scores_and_native_bible_gate(self):
        p=self.human_packet(revised=True)
        result=self.admit_human()
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        selected=decision['selected']['narrator']
        self.assertNotIn('quality',selected);self.assertNotIn('score',selected)
        self.assertEqual(selected['authority'],'verified-human-owner')
        self.assertEqual(selected['slot'],'selected')
        self.assertFalse(selected['quality_approval'])
        self.assertIn('Synthetic known breath defect retained',selected['risk'])
        actual=read_json(self.root/selected['take']['path'])
        self.assertEqual(actual['binding'],self.packet['takes'][0]['binding'])
        self.assertNotEqual(actual['binding']['compiled'],self.plan['roles']['narrator']['compiled'])
        self.assertEqual(result['metrics']['new_dispatches'],0)
        self.assertNotEqual(read_json(__import__('preproduction').bible_path(p))['status'],'approved')
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        with Ledger(p).db() as db:self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
        (self.root/'owner-receipt.json').write_text('{}')
        from preproduction import approved_bible
        with self.assertRaisesRegex(ValueError,'SHA changed'):approved_bible(Project(self.config))

    def test_owner_scope_missing_forged_stale_and_request_mismatch_hold(self):
        self.human_packet(revised=True);good=copy.deepcopy(self.packet)
        self.cli('casting-reuse',*self.args(),status=1)
        for mutate in (lambda d:d['human_decisions'][0].update(owner='impostor'),
                       lambda d:d['human_decisions'][0]['targets'][0].update(binding_sha256='0'*64),
                       lambda d:d['human_decisions'][0]['targets'][0].update(role_sha256='0'*64),
                       lambda d:d['takes'][0]['binding'].update(compiled='Different source words'),
                       lambda d:d['takes'][0].update(delivery_revision=[])):
            self.packet=copy.deepcopy(good);mutate(self.packet);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)
        self.packet=good;self.save()
        preview=self.cli('casting-reuse',*self.human_args())
        from external_casting import inspect,Evidence
        p=Project(self.config)
        _,_,audit=inspect(p,self.plan_ref,file_ref(p,self.root/'external.json'),'fixture-authorized-operator',
                          ['fixture-independent-hearer'],['fixture-owner'])
        forged=casting.publish(p,'external-authorizations',dict(audit=audit,attestation=__import__('external_casting').attestation(audit['schema_version'])))
        with self.assertRaisesRegex(ValueError,'operator authorization'):Evidence(p,forged)
        (self.root/'owner-answer.json').write_text('{}')
        self.cli('casting-reuse',*self.human_args(),'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified',status=1)

    def test_owner_selection_cannot_override_identity_pronunciation_or_required_hearing(self):
        self.human_packet();row=self.packet['human_decisions'][0];path=self.root/row['answer']['path'];good=read_json(path)
        for change in (lambda d:d.update(identity='uncertain'),lambda d:d.update(pronunciation='conflict'),
                       lambda d:d.update(role_fit='uncertain'),lambda d:d.update(heard_complete=False),
                       lambda d:d.update(quality_approval=True),lambda d:d['trials'].pop(),
                       lambda d:d.update(fit=5)):
            bad=copy.deepcopy(good);change(bad);write_json(path,bad)
            row['answer']=file_ref(Project(self.config),path);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)

    def test_owner_choice_preserves_other_rated_roles_and_missing_pair_hold(self):
        self.human_packet();result=self.admit_human()
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        self.assertIn('score',decision['selected']['keeper'])
        self.assertNotIn('authority',decision['selected']['keeper'])
        self.packet['reviews']=[];self.save()
        held=self.admit_human(status=3)
        self.assertNotIn('casting_approval',held['artifacts'])

    def test_human_revised_take_needs_current_actual_ensemble_evidence(self):
        p=self.human_packet(revised=True,pairs=True)
        held=self.admit_human(status=3)
        self.assertNotIn('casting_approval',held['artifacts'])
        self.assertTrue(any('ensemble' in v for v in held['metrics']['unresolved'].values()))
        names=self.plan['role_order']
        for i,name in enumerate(names):
            for other in names[:i]:
                if sorted((name,other)) not in self.plan['co_scene_pairs']:continue
                targets=[self.target(name,'left'),self.target(other,'right')]
                for t in targets:
                    take=next(r for r in self.packet['takes'] if r['role']==t['role'])
                    if 'delivery_revision' in take:t['binding_sha256']=digest(take['binding'])
                self.review(self.packet,'pair',targets,dict(distinctness=4,reason='Synthetic actual-clip ensemble evidence',
                    observations=[dict(slot=s,start=0,end=.5,note='Synthetic observed pair') for s in ('left','right')]),name+'-'+other)
        self.save();self.assertTrue(self.admit_human()['metrics']['complete'])
        for r in self.packet['reviews']:
            for t in r['targets']:
                if 'binding_sha256' in t:
                    t.pop('binding_sha256');self.save()
                    self.cli('casting-reuse',*self.human_args(),status=1)
                    return
        self.fail('fixture did not include actual revised pair binding')

    def test_unchanged_previous_admission_survives_separate_human_packet(self):
        p=self.prepare()
        write_json(self.root/'prior-external.json',self.packet)
        prior=list(self.args());prior[3]='prior-external.json'
        preview=self.cli('casting-reuse',*prior)
        old=self.cli('casting-reuse',*prior,'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified')
        self.human_packet(existing=True)
        self.assertTrue(self.admit_human()['metrics']['complete'])
        from external_casting import validate_approval
        document=read_json(self.root/old['artifacts']['casting_approval'])
        self.assertEqual(validate_approval(p,document),document['casting_decision'])

    def test_human_owner_cannot_self_attest_or_rebind_actual_clip(self):
        self.human_packet();good=copy.deepcopy(self.packet)
        args=list(self.human_args());args[5]='fixture-owner'
        self.cli('casting-reuse',*args,status=1)
        for change in (lambda d:d['human_decisions'][0]['targets'][0].update(audio_sha256='0'*64),
                       lambda d:d['human_decisions'][0]['targets'][0].update(voice='not-a-candidate'),
                       lambda d:d['takes'][0]['binding'].update(language='other'),
                       lambda d:d['takes'][0]['binding'].update(tts_model='paid-model'),
                       lambda d:d['takes'][0]['binding']['request'].update(normalize=False)):
            self.packet=copy.deepcopy(good);change(self.packet);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)

    def test_human_only_partial_packet_does_not_need_invented_independent_reviewer(self):
        self.human_packet();self.packet['reviews']=[];self.save()
        args=(*self.args()[:-2],'--authorized-owner','fixture-owner')
        preview=self.cli('casting-reuse',*args)
        result=self.cli('casting-reuse',*args,'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified',status=3)
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        self.assertEqual(set(decision['selected']),{'narrator'})
        self.assertNotIn('casting_approval',result['artifacts'])

    def test_owner_decision_is_not_an_invented_replacement_numeric_score(self):
        self.prepare()
        row=self.packet['reviews'][0];path=self.root/row['answer']['path'];low=read_json(path)
        low['candidates'][0]['naturalness']=1
        write_json(path,low);row['answer']=file_ref(Project(self.config),path);self.save()
        legacy=self.admit(status=3)
        self.assertNotIn('casting_approval',legacy['artifacts'])
        self.human_packet(existing=True)
        result=self.admit_human()
        choice=read_json(self.root/result['artifacts']['casting_decision'])['selected']['narrator']
        self.assertNotIn('quality',choice)
        self.assertFalse(choice['quality_approval'])
        self.assertTrue(choice['residual_defects'])
        # A hard requirement, unlike an overridden numerical ranking, stays held.
        row=self.packet['human_decisions'][0];path=self.root/row['answer']['path'];value=read_json(path)
        self.assertTrue(value['hard'])
        next(iter(value['hard'].values()))['verdict']='conflict'
        write_json(path,value);row['answer']=file_ref(Project(self.config),path);self.save()
        self.cli('casting-reuse',*self.human_args(),status=1)

    def test_source_change_invalidates_human_admission_preview(self):
        self.human_packet(revised=True)
        preview=self.cli('casting-reuse',*self.human_args())
        (self.root/'sources/arrival.txt').write_text('Changed synthetic source.\n')
        result=self.cli('casting-reuse',*self.human_args(),'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified',status=1)
        self.assertNotIn('casting_approval',result['artifacts'])

    def separate_qualification(self,revised=True,existing=False):
        if existing:
            p=Project(self.config);take=self.packet['takes'][0]
            path=self.root/'revised-request.json'
            path.write_bytes((self.root/take['request_receipt']['path']).read_bytes())
            take['request_receipt']=file_ref(p,path)
        p=self.human_packet(revised=revised,existing=existing)
        row=self.packet['human_decisions'][0]
        value=read_json(self.root/row['answer']['path'])
        qualification={k:v for k,v in value.items() if k not in ('decision','quality_approval')}
        write_json(self.root/'qualification.json',qualification)
        write_json(self.root/'qualification-receipt.json',dict(synthetic=True,heard=row['targets']))
        row['qualification']=dict(reviewer='fixture-independent-hearer',session='fixture-independent/qualification',
            receipt=file_ref(p,self.root/'qualification-receipt.json'),answer=file_ref(p,self.root/'qualification.json'),
            targets=copy.deepcopy(row['targets']))
        write_json(self.root/'owner-answer.json',dict(decision='select',reason='Synthetic brief owner preference',quality_approval=False))
        row['answer']=file_ref(p,self.root/'owner-answer.json');self.save()
        return p

    def test_brief_selection_and_independent_qualification_have_distinct_provenance(self):
        p=self.separate_qualification()
        result=self.admit_human()
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        choice=decision['selected']['narrator']
        record=read_json(self.root/choice['human_decision']['path'])
        self.assertEqual(record['decision']['owner'],'fixture-owner')
        self.assertEqual(record['qualification']['reviewer'],'fixture-independent-hearer')
        self.assertNotIn('identity',read_json(self.root/'owner-answer.json'))
        self.assertNotIn('score',choice);self.assertNotIn('quality',choice)
        self.assertIn('Synthetic known breath defect retained',choice['risk'])
        self.assertNotEqual(read_json(__import__('preproduction').bible_path(p))['status'],'approved')
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        with Ledger(p).db() as db:self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)

    def test_separate_qualification_cannot_be_missing_forged_stale_or_conflicted(self):
        p=self.separate_qualification();good=copy.deepcopy(self.packet)
        for mutate in (lambda d:d['human_decisions'][0].pop('qualification'),
                       lambda d:d['human_decisions'][0]['qualification'].update(reviewer='impostor'),
                       lambda d:d['human_decisions'][0]['qualification'].update(reviewer='fixture-owner'),
                       lambda d:d['human_decisions'][0]['qualification'].update(reviewer='fixture-original-producer'),
                       lambda d:d['human_decisions'][0]['qualification'].update(reviewer='fixture-authorized-operator'),
                       lambda d:d['human_decisions'][0]['qualification']['targets'][0].update(audio_sha256='0'*64),
                       lambda d:d['human_decisions'][0]['qualification']['targets'][0].update(role_sha256='0'*64),
                       lambda d:d['human_decisions'][0]['qualification']['targets'][0].update(binding_sha256='0'*64)):
            self.packet=copy.deepcopy(good);mutate(self.packet);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)
        self.packet=good;row=self.packet['human_decisions'][0]['qualification']
        path=self.root/row['answer']['path'];value=read_json(path)
        for mutate in (lambda d:d.update(identity='uncertain'),lambda d:d.update(pronunciation='conflict'),
                       lambda d:d.update(heard_complete=False),lambda d:d['trials'].pop(),
                       lambda d:d.update(hard={}),lambda d:d.update(fit=5)):
            bad=copy.deepcopy(value);mutate(bad);write_json(path,bad)
            row['answer']=file_ref(p,path);self.save();self.cli('casting-reuse',*self.human_args(),status=1)
        write_json(path,value);row['answer']=file_ref(p,path);self.save()
        preview=self.cli('casting-reuse',*self.human_args())
        (self.root/'qualification-receipt.json').write_text('{}')
        self.cli('casting-reuse',*self.human_args(),'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified',status=1)

    def test_new_catalog_candidates_reuse_unchanged_evidence_without_macro_rewrite(self):
        p=self.prepare()
        # Keep the original packet/catalog/provider bytes and admission intact.
        write_json(self.root/'old-packet.json',self.packet)
        old_args=list(self.args());old_args[3]='old-packet.json'
        preview=self.cli('casting-reuse',*old_args)
        old=self.cli('casting-reuse',*old_args,'--approved-sha256',preview['metrics']['admission_sha256'],'--attest-verified')
        old_document=read_json(self.root/old['artifacts']['casting_approval'])
        old_roles=copy.deepcopy(self.plan['roles']);old_outline=self.plan['outline']
        old_reviews=copy.deepcopy(self.packet['reviews'][1:])
        self.separate_qualification(existing=True)
        catalog=read_json(self.root/'catalog.json')
        write_json(self.root/'new-stock.json',dict(items=[dict(_id='new-stock',state='trained',title='New stock',description='Clear voice')]))
        catalog['voices'].append(dict(id='new-stock',title='New stock',description='Clear voice',evidence=file_ref(p,self.root/'new-stock.json')))
        catalog['roles']['narrator']['candidates']=['new-stock']
        write_json(self.root/'catalog-revision.json',catalog)
        built=self.cli('casting-auto','--input','catalog-revision.json','--model','fixture-audio',
                       '--max-requests','0','--max-audio-seconds','0','--max-model-calls','0')
        self.plan_path=built['artifacts']['casting_plan'];self.plan=read_json(self.root/self.plan_path)
        self.plan_ref=file_ref(p,self.root/self.plan_path);self.packet['plan']=self.plan_ref
        self.assertEqual(old_outline,self.plan['outline'])
        for name in ('keeper','traveler'):self.assertEqual(old_roles[name],self.plan['roles'][name])
        self.assertEqual(old_reviews,self.packet['reviews'])
        take=self.packet['takes'][0];take['voice']='new-stock';take['binding']['voice']='new-stock'
        write_json(self.root/'new-request.json',dict(synthetic=True,binding=take['binding']))
        take['request_receipt']=file_ref(p,self.root/'new-request.json')
        target=self.packet['human_decisions'][0]['targets'][0]
        target.update(voice='new-stock',role_sha256=digest(self.plan['roles']['narrator']),binding_sha256=digest(take['binding']))
        self.packet['human_decisions'][0]['qualification']['targets']=[copy.deepcopy(target)]
        self.save();result=self.admit_human()
        selected=read_json(self.root/result['artifacts']['casting_decision'])['selected']
        self.assertEqual(selected['narrator']['voice'],'new-stock')
        self.assertEqual(selected['keeper']['voice'],'fixture-keeper')
        from external_casting import validate_approval
        self.assertEqual(validate_approval(p,old_document),old_document['casting_decision'])
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        self.assertEqual(Project(self.config).voices['narrator']['id'],'new-stock')

    def test_separate_qualification_does_not_waive_pairs_or_reviewer_authority(self):
        self.prepare(pairs=True);self.separate_qualification(existing=True)
        result=self.admit_human(status=3)
        self.assertNotIn('casting_approval',result['artifacts'])
        self.assertTrue(any('ensemble' in v for v in result['metrics']['unresolved'].values()))
        # Even a partial human-only packet needs its independent qualifier authorized.
        self.packet['reviews']=[];self.save()
        self.cli('casting-reuse',*self.args()[:-2],'--authorized-owner','fixture-owner',status=1)
