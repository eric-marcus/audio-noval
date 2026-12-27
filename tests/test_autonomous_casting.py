"""Offline fixtures: autonomous casting must listen, reject, and bind its choice."""
import io
import unittest
import json
import wave
from unittest.mock import patch

import test_casting
from pipeline_contract import Project, file_sha256, read_json, write_json
from director_fixture import reviewed
from preproduction import analysis_path, wrap
import fish_audiobook


class AutonomousCastingTests(unittest.TestCase):
    # Reuse temporary project/CLI helpers without importing inherited tests.
    setUp = test_casting.CastingTests.setUp
    cli = test_casting.CastingTests.cli
    def prepare(self,young=False,event_chain=False):
        data = read_json(self.config)
        data['preproduction'] = {'required': True}
        write_json(self.config, data)
        project = Project(self.config)
        chapter = project.chapter('arrival')
        trait='teenage' if young else 'adult woman'
        self.root.joinpath('sources/arrival.txt').write_text(
            f'The harbor was quiet.\nThe {trait} keeper said, "Welcome home."\n'
            f'The {trait} keeper said, "Do not leave!"\nThe traveler said, "Thank you."\n')
        doc = read_json(analysis_path(project, 'chapter', 'arrival'))
        lines = project.source(chapter)[1].splitlines()
        evidence = [{'chapter_id': 'arrival', 'start_line': i, 'end_line': i, 'quote': q}
                    for i,q in enumerate(lines,1)]
        doc['characters'][0].update(voice_profile='Teenager, childlike, clear voice' if young else 'Adult woman, calm and deliberate', evidence=evidence[1:3])
        doc['characters'][1].update(voice_profile='Clear, young sounding', evidence=evidence[3:])
        doc['beats'][0].update(evidence=evidence)
        write_json(analysis_path(project,'chapter','arrival'),wrap(project,'chapter','arrival',[chapter],doc))
        if event_chain:
            def event_model(project, args, prompt, tag):
                payload=json.loads(prompt.splitlines()[-1])
                if payload.get('task')=='event_chain':
                    return {'events':[{'beat_ids':[row['id'] for row in payload['beats']],
                        'continues_previous':False,'title':'Harbor arrival','importance':3,
                        'cause':'The traveler arrives','participants':['keeper','traveler'],
                        'actions':['They meet'],'discoveries':[],'outcome':'They speak','next_link':''}]}
                rows=payload['material']
                if payload['movement'] is None:
                    return {'findings':[{'axis':'event','kind':'fact','evidence':[rows[0].get('id') or rows[0]['evidence'][0]],'text':'Arrival'}]}
                self.assertIn('event_chain',payload)
                return {'theme':'Arrival','narration':'Quiet','uncertainties':[],
                    'findings':[dict(rows[0],axis=a) for a in ('event','reader','character','performance')],
                    'movements':[dict(subtext='Trust',delivery='Wait',evidence=[m['id']],**{'from':m['from'],'through':m['through']}) for m in payload['movement']]}
            with patch('director_synthesis.ask',side_effect=event_model):
                reviewed(self,self.cli('build-bible','--director-model','--event-chain'))
        else:
            reviewed(self,self.cli('build-bible'))
        catalog=read_json(self.catalog)
        catalog.pop('roles')
        catalog['voices'][0]['description']='Adult man narrator, quiet'
        catalog['voices'][1]['description']='Unknown age, clear' if young else 'Adult man, calm and deliberate'
        catalog['voices'][2]['description']='Unknown age, clean' if young else 'Adult woman, calm'
        catalog['voices'][3]['description']='Unknown age and clear'
        write_json(self.evidence,{'items':[{'_id':v['id'],'state':'trained','title':v['title'],'description':v['description']} for v in catalog['voices']]})
        for v in catalog['voices']:
            v['evidence']['sha256']=file_sha256(self.evidence)
        write_json(self.catalog,catalog)

    def test_role_queue_skips_overload_and_unknown_then_resumes_only_503(self):
        import gemini_audio
        from execution_control import Ledger
        self.prepare()
        self.restrict()
        args = self.run_args()
        sha = self.cli('casting-auto', *args)['metrics']['plan_sha256']
        calls = []
        def listen(prompt, paths, **kw):
            calls.append(prompt)
            if len(calls) in (1, 2):
                kw['before_send']()
                raise gemini_audio.GeminiError('fixture', 'overload' if len(calls)==1 else 'unavailable')
            return self.reviewer_fixture(prompt, paths, **kw)
        def run():
            return self.cli('casting-auto', *args, '--approved-sha256', sha, status=3)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'), \
             patch.object(fish_audiobook,'synthesize',side_effect=self.synth_fixture) as synth, \
             patch.object(gemini_audio,'evaluate_casting',side_effect=listen):
            result = run()
            self.assertEqual(result['status'], 'partial')
            self.assertNotIn('casting_approval', result['artifacts'])
            queue = result['metrics']['review_queue']
            self.assertEqual({r['state'] for r in queue.values()}, {'backoff','reconcile'})
            self.assertEqual(result['metrics']['selected'], 1)
            count = len(calls)
            self.assertEqual(run()['metrics']['review_queue'], queue)
            self.assertEqual(count, len(calls))
            with Ledger(Project(self.config)).db() as db:
                db.execute('UPDATE casting_overloads SET received=received-31')
            resumed = run()
            self.assertEqual([r['state'] for r in resumed['metrics']['review_queue'].values()], ['reconcile'])
            self.assertEqual(calls.count(calls[0]), 2)
            self.assertEqual(calls.count(calls[1]), 1)
            self.assertEqual(synth.call_count, 3)
            self.assertEqual(resumed['metrics']['usage']['calls'], len(calls))

    def test_overload_exhaustion_is_persistent(self):
        from execution_control import Ledger, CastingPending, Paused, limits
        ledger = Ledger(Project(self.config))
        def reserve():
            return ledger.reserve('auto-blind', 'casting:test', 'mock-task', batch='q', model='gemini/fixture')
        ledger.approve('q', limits(0, 30, 10, 100), {})
        for attempt in range(3):
            event = reserve()
            ledger.sending(event)
            ledger.casting_overload(event)
            with self.assertRaises(CastingPending) as error:
                reserve()
            info = error.exception.info
            self.assertEqual(info['attempts'], attempt+1)
            with ledger.db() as db:
                stamp = db.execute('SELECT received FROM casting_overloads WHERE event=?',(event,)).fetchone()[0]
                if attempt < 2:
                    self.assertEqual(info['retry_at']-stamp, 30 * 2**attempt)
                db.execute('UPDATE casting_overloads SET received=received-120')
            if attempt == 0:
                with patch('execution_control.provider_quote', return_value=(1,100,0)):
                    with self.assertRaisesRegex(Paused, 'zero-cost'):
                        reserve()
        self.assertEqual(info['state'], 'exhausted')
        with self.assertRaises(CastingPending):
            reserve()
        self.assertEqual(ledger.usage('q')['calls'], 3)

    def test_chinese_trial_oralization_is_anchored_and_scene_specific(self):
        from autonomous_casting import oralize_trial
        source={'quote':'小孩犹豫着说：“我不知道。”','start_line':2,'end_line':2,'chapter_id':'one'}
        trial={'kind':'dialogue','source_text':'我不知道。','text':'我不知道。','source':source,'scene_emotion':'犹豫'}
        spoken=oralize_trial(trial)
        self.assertEqual(spoken['text'],'嗯，我不知道。')
        self.assertEqual(spoken['source_text'],'我不知道。')
        self.assertEqual(spoken['oralization']['line'],2)
        self.assertEqual(oralize_trial(dict(trial,kind='narration'))['text'],'我不知道。')
        self.assertEqual(oralize_trial(dict(trial,scene_emotion='冷静'))['text'],'我不知道。')
        self.assertEqual(oralize_trial(dict(trial,source=dict(source,quote='孩子说了其他话。')))['text'],'我不知道。')

    def test_explicit_sex_and_age_conflict_cannot_rank_first(self):
        from autonomous_casting import sound_profile, eligible_ids
        role={'profiles':['Adult woman, calm and deliberate'],
              'evidence':[{'quote':'An adult woman spoke calmly.'}]}
        profile=sound_profile('keeper',role)
        voices={'wrong':{'title':'man','description':'Adult man, calm and deliberate'},
                'compatible':{'title':'voice','description':'Adult woman, calm'},
                'unknown':{'title':'voice','description':'Soft, low register'}}
        self.assertEqual(profile['hard']['sex'],'female')
        self.assertEqual(set(eligible_ids(profile,voices)),{'compatible','unknown'})

    def test_reject_every_vocal_identity_mismatch(self):
        from autonomous_casting import candidate_quality
        row={'identity':'conflict','hard':{},'fit':5,'range':5,'clarity':5,'naturalness':5,'consistency':5}
        self.assertIsNone(candidate_quality(row))
        row.update(identity='pass',fit=2)
        self.assertIsNone(candidate_quality(row))
        row.update(fit=4)
        self.assertIsNotNone(candidate_quality(row))

    def test_cli_preview_and_rejected_candidates_do_not_approve(self):
        self.prepare()
        with patch.object(fish_audiobook,'synthesize') as synth:
            result=self.cli('casting-auto','--input',self.catalog.name,'--model','fixture-audio',
                            '--max-requests','20','--max-audio-seconds','100','--max-model-calls','20')
        synth.assert_not_called()
        self.assertEqual(result['status'],'dry_run')
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        self.assertNotIn('fish-alpha',plan['roles']['keeper']['candidates'])
        self.assertGreaterEqual(len(plan['roles']['keeper']['trials']),2)
        self.assertNotIn('casting_approval',result['artifacts'])

    def run_args(self):
        return ('--input',self.catalog.name,'--model','fixture-audio','--max-requests','20',
                '--max-audio-seconds','200','--max-model-calls','20')

    def synth_fixture(self,text,ids,language,model,request,*,max_attempts):
        self.assertEqual(model,'s3-pro-free')
        self.assertEqual(max_attempts,1)
        self.assertGreater(len(text.strip()),0)
        amplitude=500+200*self.voice_ids.index(ids[0])
        data=io.BytesIO()
        with wave.open(data,'wb') as w:
            w.setparams((1,2,44100,0,'NONE','not compressed'))
            w.writeframes((amplitude.to_bytes(2,'little',signed=True)+(-amplitude).to_bytes(2,'little',signed=True))*44100)
        return data.getvalue(),[1]

    def reviewer_fixture(self,prompt,paths,*,model,before_send,reject=False):
        self.assertEqual(model,'fixture-audio')
        self.assertTrue(all(path.read_bytes().startswith(b'RIFF') for path in paths))
        self.assertFalse(any(voice in prompt for voice in self.voice_ids))
        before_send()
        if 'co-scene' in prompt or 'shared scene' in prompt:
            answer={'distinctness':4,'reason':'Fixture voices distinct',
                    'observations':[{'slot':slot,'start':0,'end':.5,'note':'Fixture audible'} for slot in ('left','right')]}
        else:
            payload=json.loads(prompt.split('\n',1)[1])
            rows=[]
            for clip in payload['clips_in_order']:
                n=len(payload['trials']); d=clip['duration']/n
                rows.append(dict(slot=clip['slot'],identity='conflict' if reject else 'pass',
                                 hard={key:{'verdict':'pass','note':'Verified fixture trait','trial':1} for key in payload['profile']['hard']},
                                 fit=4,range=4,clarity=4,naturalness=4,consistency=4,reason='Fixture review',
                                 trials=[{'trial':i,'start':d*(i-1),'end':d*i-.001,'note':'Fixture observation'} for i in range(1,n+1)]))
            answer={'candidates':rows}
        return {'answer':answer,'model_version':'fixture-audio','usage':{}}

    def restrict(self):
        catalog=read_json(self.catalog)
        catalog['roles']={'narrator':{'candidates':['fish-narration']},'keeper':{'candidates':['fish-bravo']},
                          'traveler':{'candidates':['fish-charlie']}}
        write_json(self.catalog,catalog)

    def test_cli_actual_audio_review_receipts_bind_approval_and_replay(self):
        import gemini_audio
        self.prepare(); self.restrict()
        args=self.run_args()
        preview=self.cli('casting-auto',*args)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=self.synth_fixture) as synth,patch.object(gemini_audio,'evaluate_casting',side_effect=self.reviewer_fixture) as judge:
            result=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'])
            self.assertEqual(synth.call_count,3)
            self.assertGreaterEqual(judge.call_count,3)
        approval=result['artifacts']['casting_approval']
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        self.assertTrue(decision['complete'])
        plan=read_json(self.root/decision['plan']['path'])
        self.assertEqual(plan['roles']['traveler']['tier'],'supporting')
        self.assertIn('traveler',decision['selected'])
        bad=read_json(self.root/approval);bad['voices']['keeper']['id']='fish-alpha'
        write_json(self.root/'bad-approval.json',bad)
        self.cli('approve-bible','--input','bad-approval.json',status=1)
        with patch.object(fish_audiobook,'synthesize') as synth,patch.object(gemini_audio,'evaluate_casting') as judge:
            repeat=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'])
            self.assertEqual(repeat['artifacts']['casting_approval'],approval)
            self.cli('approve-bible','--input',approval)
            synth.assert_not_called();judge.assert_not_called()
        bible=read_json(self.root/'artifacts/preproduction/final_bible.json')
        self.assertEqual(bible['status'],'approved')
        self.assertIn('casting_decision',bible)
        self.assertEqual(Project(self.config).voices['keeper']['id'],'fish-bravo')
        self.assertEqual(Project(self.config).voices['traveler']['id'],'fish-charlie')

    def test_event_first_outline_and_autonomous_casting_share_final_gate(self):
        import gemini_audio
        self.prepare(event_chain=True);self.restrict()
        args=self.run_args();preview=self.cli('casting-auto',*args)
        plan=read_json(self.root/preview['artifacts']['casting_plan'])
        outline=read_json(self.root/plan['outline']['path'])
        self.assertEqual(outline['event_overview']['count'],1)
        chain=self.root/outline['event_chain']['path']
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=self.synth_fixture),patch.object(gemini_audio,'evaluate_casting',side_effect=self.reviewer_fixture):
            result=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'])
        approval=result['artifacts']['casting_approval'];original=chain.read_bytes()
        chain.write_text('{}')
        self.cli('approve-bible','--input',approval,status=1)
        chain.write_bytes(original)
        with patch.object(fish_audiobook,'synthesize') as synth, patch.object(gemini_audio,'evaluate_casting') as judge:
            self.cli('approve-bible','--input',approval)
            synth.assert_not_called();judge.assert_not_called()
        bible=read_json(self.root/'artifacts/preproduction/final_bible.json')
        self.assertEqual(bible['status'],'approved')
        self.assertIn('casting_decision',bible)
        self.assertIn('event_chain',read_json(self.root/bible['outline']['path']))

    def test_cli_all_rejected_produces_no_voice_approval(self):
        import gemini_audio
        self.prepare(); self.restrict()
        args=self.run_args(); preview=self.cli('casting-auto',*args)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=self.synth_fixture),patch.object(gemini_audio,'evaluate_casting',side_effect=lambda *a,**k:self.reviewer_fixture(*a,**k,reject=True)):
            result=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'],status=3)
        self.assertNotIn('casting_approval',result['artifacts'])
        self.assertEqual(result['metrics']['selected'],0)
        self.assertEqual(set(result['metrics']['unresolved']),{'narrator','keeper','traveler'})

    def test_first_round_rejected_expands_with_same_material(self):
        import gemini_audio
        self.prepare()
        args=self.run_args();preview=self.cli('casting-auto',*args)
        compiled=[]
        def synth(text,*a,**kw):
            compiled.append(text)
            return self.synth_fixture(text,*a,**kw)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=synth),patch.object(gemini_audio,'evaluate_casting',side_effect=lambda *a,**kw:self.reviewer_fixture(*a,**kw,reject=True)):
            result=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'],status=3)
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        self.assertEqual(len(decision['decisions']['narrator']['rounds']),2)
        self.assertEqual(len(set(compiled[:4])),1)
        self.assertEqual(result['metrics']['selected'],0)

    def test_budget_blocks_real_synthesis_before_call(self):
        self.prepare();self.restrict()
        args=('--input',self.catalog.name,'--model','fixture-audio','--max-requests','0','--max-audio-seconds','100','--max-model-calls','20')
        preview=self.cli('casting-auto',*args)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize') as synth:
            result=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'],status=3)
        synth.assert_not_called()
        self.assertIn('narrator',result['metrics']['unresolved'])
        self.assertNotIn('casting_approval',result['artifacts'])

    def test_tampering_audio_after_listen_blocks_bible_approval(self):
        import gemini_audio
        self.prepare();self.restrict();args=self.run_args();preview=self.cli('casting-auto',*args)
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=self.synth_fixture),patch.object(gemini_audio,'evaluate_casting',side_effect=self.reviewer_fixture):
            result=self.cli('casting-auto',*args,'--approved-sha256',preview['metrics']['plan_sha256'])
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        take=read_json(self.root/decision['selected']['narrator']['take']['path'])
        (self.root/take['audio']['path']).write_bytes(b'replaced')
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'],status=1)

    def test_role_vocal_traits_are_hard_audible_checks(self):
        from autonomous_casting import sound_profile, candidate_quality
        young=sound_profile('child',{'profiles':['未成年少年，童真，清澈干净'], 'evidence':[{'quote':'少年开口。'}]})
        aged=sound_profile('elder',{'profiles':['老年，苍老、中气有力、洪亮'], 'evidence':[{'quote':'老人开口。'}]})
        self.assertIn('voice_childlike',young['hard']);self.assertIn('voice_clarity',young['hard'])
        self.assertEqual(young['hard']['age'],'teen')
        self.assertIn('voice_aged',aged['hard']);self.assertIn('voice_resonant',aged['hard'])
        rating={'identity':'pass','hard':{k:{'verdict':'pass'} for k in young['hard']},'fit':5,'range':5,'clarity':5,'naturalness':5,'consistency':5}
        rating['hard']['voice_childlike']['verdict']='conflict'
        self.assertIsNone(candidate_quality(rating))

    def test_gemini_native_adapter_uses_configured_model_and_actual_audio(self):
        import base64, os, gemini_audio
        pcm=self.root/'native-audition.wav'
        with wave.open(str(pcm),'wb') as wav:
            wav.setparams((1,2,16000,0,'NONE','not compressed'))
            wav.writeframes(b'\\x01\\x03'*16000)
        seen=[]
        class Reply:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,_):return json.dumps({'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"candidates": []}'}]}}],
                                                'modelVersion':'resolved-fixture','usageMetadata':{'promptTokenCount':12}}).encode()
        class Opener:
            def open(self,request,timeout):
                self_assert=self_case
                self_assert.assertIn('/models/custom-audio:generateContent',request.full_url)
                self_assert.assertEqual(seen,['reserved'])
                payload=json.loads(request.data)
                parts=payload['contents'][0]['parts']
                self_assert.assertEqual(len(parts),3)
                self_assert.assertEqual(base64.b64decode(parts[1]['inlineData']['data']),pcm.read_bytes())
                return Reply()
        self_case=self
        with patch.dict(os.environ,{'GEMINI_API_KEY':'fixture-secret'}), patch.object(gemini_audio.urllib.request,'build_opener',return_value=Opener()):
            result=gemini_audio.evaluate_casting('Listen to both clips',[pcm,pcm],model='custom-audio',before_send=lambda:seen.append('reserved'))
        self.assertEqual(result['model_version'],'resolved-fixture')
        self.assertEqual(result['usage']['promptTokenCount'],12)
        from urllib.error import HTTPError
        for error, kind in [(HTTPError('mock',503,'overloaded',{},None),'overload'),
                            (TimeoutError(), 'unavailable')]:
            with patch.dict(os.environ,{'GEMINI_API_KEY':'fixture-secret'}), \
                 patch.object(gemini_audio.urllib.request,'build_opener') as opener:
                opener.return_value.open.side_effect = error
                with self.assertRaises(gemini_audio.GeminiError) as raised:
                    gemini_audio.evaluate_casting('test',[pcm],model='custom-audio',before_send=lambda:None)
                self.assertEqual(raised.exception.kind,kind)
                self.assertEqual(opener.return_value.open.call_count,1)

    def test_teen_role_rejects_adult_sounding_high_scoring_candidate(self):
        import gemini_audio
        from execution_control import digest
        self.prepare(young=True)
        catalog=read_json(self.catalog)
        catalog['roles']={'narrator':{'candidates':['fish-narration']},'keeper':{'candidates':['fish-alpha','fish-bravo']},'traveler':{'candidates':['fish-charlie']}}
        write_json(self.catalog,catalog)
        args=self.run_args();preview=self.cli('casting-auto',*args)
        plan_sha=preview['metrics']['plan_sha256']
        plan=read_json(self.root/preview['artifacts']['casting_plan'])
        self.assertEqual(plan['roles']['keeper']['profile']['hard']['age'],'teen')
        self.assertIn('voice_childlike',plan['roles']['keeper']['profile']['hard'])
        order=sorted(['fish-alpha','fish-bravo'],key=lambda voice:digest([plan_sha,'keeper',voice]))
        def review(prompt,paths,**kwargs):
            result=self.reviewer_fixture(prompt,paths,**kwargs)
            if '"role": "keeper"' in prompt:
                adult=result['answer']['candidates'][0]
                adult.update(identity='conflict',fit=5,range=5,clarity=5,naturalness=5,consistency=5)
                adult['hard']['age'].update(verdict='conflict',note='Adult sounding voice despite high generic ratings')
            return result
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=self.synth_fixture),patch.object(gemini_audio,'evaluate_casting',side_effect=review):
            result=self.cli('casting-auto',*args,'--approved-sha256',plan_sha)
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        self.assertEqual(decision['selected']['keeper']['voice'],order[1])
        self.assertIn(order[0],{r['voice'] for r in decision['decisions']['keeper']['rejected']})
