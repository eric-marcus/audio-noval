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

