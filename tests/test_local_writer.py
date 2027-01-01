"""Synthetic imperfect-model native joint/2 replay; never providers/real hearing."""
import copy
import json
import unittest
from unittest.mock import patch

import test_external_casting as fixture
from pipeline_contract import Project,read_json,write_json,sha256
from execution_control import digest
import local_writer as joint


class LocalWriterTests(unittest.TestCase):
    for method in ('setUp','manual_project','install','cli','prepare','target','review','save','args','admit'):
        locals()[method]=getattr(fixture.ExternalCasting,method)

    def fixture(self):
        result=fixture.ExternalCasting.fixture(self)
        self.story=getattr(self,'story','A visitor arrived.\nThe visitor said, "Stay."\nThe traveler said, "Go."\nA sign says keeper.')
        path=self.root/'sources/arrival.txt';path.write_text(self.story+'\n')
        self.body['guidance'][0].update(source_sha256=sha256(path.read_bytes()),end_line=len(self.story.splitlines()))
        return result

    def macro(self):
        p,doc=fixture.ExternalCasting.macro(self)
        # A quotation-first fixture needs explicit, honestly labelled rehearsal material,
        # not a guessed early speaker. This qualifies synthetic voices without changing source.
        lines=p.source(p.chapter('arrival'))[1].splitlines()
        if lines[0].startswith(('“','\"')):
            ref=dict(chapter_id='arrival',start_line=2,end_line=2,quote=lines[1])
            for name,role in doc['roles'].items():
                role['evidence']=[ref]
                role['audition_trials']=[dict(emotion=e,text=lines[1],source=ref,kind='narration' if name=='narrator' else 'role_rehearsal',attribution=dict(speaker='narrator',status='confirmed',reason='Synthetic independently reviewed narration rehearsal, no character attribution',evidence=[ref])) for e in ('neutral','urgent')]
            doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
            write_json(self.root/'macro.json',doc)
        return p,doc

    def project(self,story=None,**options):
        if story:self.story=story
        self.prepare(**options);r=self.admit();self.cli('approve-bible','--input',r['artifacts']['casting_approval'])
        data=read_json(self.config);data['joint_writer']={'version':joint.VERSION,'reviewers':['small-model/independent-qa']};write_json(self.config,data)
        return Project(self.config)

    def save_input(self,name,value):
        write_json(self.root/name,value);return name

    def begin(self,p):
        return joint.store(p,'packet',joint.prepare(p,p.chapter('arrival')))

    def writer_response(self,p,task_ref,*,editorial=False,mode='dialogue',same_actor=False):
        t=joint.load(p,task_ref,'task');packet=joint.load(p,t['packet'],'packet')
        slots={r['role']:k for k,r in packet['slots'].items()};items=[];actors=[]
        prior_actors=t['actors'];which=0
        for key,u in t['source'].items():
            text=u['text'];quoted=text.startswith(('“','「','『','"'))
            if quoted:
                which+=1;actor='A1' if same_actor or which==1 else 'A2';role='keeper' if actor=='A1' else 'traveler'
                if actor not in prior_actors and not any(a['id']==actor for a in actors):actors.append(dict(id=actor,label='visible local actor '+actor,identity='unknown',evidence=[key]))
                row=dict(id=key,actor=actor,mode=mode,performer=slots[role],intent='Plain source-faithful delivery',scene='S1',depends_on=[],claims=[])
            else:
                row=dict(id=key,actor='narrator',mode='narration',performer=slots['narrator'],intent='',scene='S1',depends_on=[],claims=[])
                if editorial and ('NOTICE' in text or text.strip() in {'——','(本章完)'}):row.update(mode='layout' if text.strip()=='——' else 'editorial',performer=None)
            items.append(row)
        return dict(task=task_ref['sha256'],author='small-model/writer',actors=actors,items=items)

    def submit_response(self,p,task_ref,response):
        return joint.submit(p,task_ref,self.save_input('writer-response.json',response),'small-model/writer',manual=True)

    def qa(self,p,candidate_ref,packet_ref,*,inherit=(),targets=None,script=True,reject=None):
        c=joint.load(p,candidate_ref,'candidate');ids=targets or list(c['items'])
        require_chunks=[]
        for start in range(0,len(ids),8):
            task_ref=joint.task(p,packet_ref,candidate_ref,ids[start:start+8],'review',inherit)
            t=joint.load(p,task_ref,'task')
            ds=[dict(id=k,target_sha256=joint.target(c,k),decision='reject' if k==reject else 'accept',severity='critical' if k==reject else 'none',axes={a:'reject' if k==reject and a=='reveal' else 'accept' for a in joint.AXES},reason='Synthetic independent contextual verdict, no real production approval',evidence=[k]) for k in t['targets']]
            response=dict(task=task_ref['sha256'],reviewer='small-model/independent-qa',decisions=ds,cross_field=dict(target=digest(c),decision='reject' if reject else 'accept',reason='Synthetic cross-field assessment'),script_review=None)
            if script and t['plan_preview'] is not None:
                plan=t['plan_preview'];plan_sha=sha256((json.dumps(plan,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
                response['script_review']=dict(schema_version='1.0',project_id=p.id,chapter_id='arrival',plan_sha256=plan_sha,reviewer=response['reviewer'],decision='approved',issues=[])
            ref=joint.review(p,task_ref,self.save_input('review-response.json',response),response['reviewer'],manual=True)['review'];inherit=[ref];require_chunks.append(ref)
        return require_chunks[-1]

    def test_default_off_and_native_materialization_and_dispatch_eligibility(self):
        p=self.project();packet=self.begin(p);task=joint.task(p,packet);out=self.submit_response(p,task,self.writer_response(p,task))
        self.assertFalse(out['errors']);candidate=out['candidate']
        with self.assertRaisesRegex(ValueError,'independent acceptance'):joint.materialize(p,candidate)
        self.qa(p,candidate,packet)
        ref=joint.materialize(p,candidate);plan=read_json(self.root/ref['path'])
        self.assertEqual(plan['joint_writer'],candidate);self.assertNotIn('local_analysis',plan)
        self.cli('validate','--chapter','arrival')
        preview=self.cli('render','--chapter','arrival','--dry-run')
        self.assertNotIn('director_blocker',preview['metrics'])
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('provider forbidden')):
            self.cli('render','--chapter','arrival',status=1)
        changed=copy.deepcopy(plan);changed['scenes'][0]['segments'][0]['text']='invented text'
        with self.assertRaisesRegex(ValueError,'reviewed materialization'):p.validate_plan(changed,p.chapter('arrival'))
        config=read_json(self.config);config.pop('joint_writer');write_json(self.config,config)
        with self.assertRaisesRegex(ValueError,'default-off'):joint.prepare(Project(self.config),p.chapter('arrival'))

    def test_imperfect_output_preserves_useful_targets_and_repairs_only_requested(self):
        p=self.project();packet=self.begin(p);task=joint.task(p,packet);response=self.writer_response(p,task)
        original=copy.deepcopy(response);bad=response['items'][-1]['id'];response['items'][-1]['mode']=['wrong type']
        response['items'].append(copy.deepcopy(response['items'][0]))
        out=self.submit_response(p,task,response);self.assertIn('duplicate',out['errors'][response['items'][0]['id']]);self.assertIn(bad,out['repair_targets'])
        c=joint.load(p,out['candidate'],'candidate');kept=copy.deepcopy(c['items'])
        repair=joint.task(p,packet,out['candidate'],out['repair_targets'])
        fix={'task':repair['sha256'],'author':original['author'],'actors':[],'items':[r for r in original['items'] if r['id'] in out['repair_targets']]}
        final=self.submit_response(p,repair,fix);self.assertFalse(final['errors'])
        complete=joint.load(p,final['candidate'],'candidate')
        self.assertTrue(all(complete['items'][k]==v for k,v in kept.items()))
        for echo in ({'source':'valid JSON input echo'}, {'task':task['sha256'],'author':original['author'],'actors':[],'items':[]}):
            result=self.submit_response(p,task,echo);self.assertTrue(result['errors'])
        with self.assertRaises(ValueError):joint.materialize(p,out['candidate'])

    def test_review_inheritance_invalidation_ambiguity_and_no_false_approval(self):
        p=self.project();packet=self.begin(p);task=joint.task(p,packet);r=self.writer_response(p,task);first=self.submit_response(p,task,r)['candidate']
        qa=self.qa(p,first,packet,script=False);joint.materialize(p,first)
        result=self.cli('render','--chapter','arrival','--dry-run');self.assertIn('director_blocker',result['metrics'])
        k=r['items'][0]['id'];task2=joint.task(p,packet,first,[k]);row=copy.deepcopy(r['items'][0]);row['intent']='A different but source-faithful intent'
        second=self.submit_response(p,task2,dict(task=task2['sha256'],author=r['author'],actors=[],items=[row]))
        self.assertEqual(second['invalidated'],[k])
        self.qa(p,second['candidate'],packet,inherit=[qa],targets=[k],script=False)
        joint.materialize(p,second['candidate'],True)
        self.qa(p,second['candidate'],packet,targets=[k],script=False,reject=k)
        with self.assertRaises(ValueError):joint.materialize(p,second['candidate'],True)
        unknown=copy.deepcopy(row);unknown.update(mode='unknown',performer=None)
        t=joint.task(p,packet,first,[k]);held=self.submit_response(p,t,dict(task=t['sha256'],author=r['author'],actors=[],items=[unknown]))
        self.qa(p,held['candidate'],packet,script=False)
        with self.assertRaisesRegex(ValueError,'unresolved'):joint.materialize(p,held['candidate'],True)

    def test_authenticity_stale_tamper_unauthorized_voice_and_future_claim(self):
        p=self.project();packet=self.begin(p);t=joint.task(p,packet);r=self.writer_response(p,t)
        with self.assertRaisesRegex(ValueError,'attestation'):joint.submit(p,t,self.save_input('r.json',r),r['author'])
        for field,value in [('performer','P9999'),('id','wrong-id'),('actor','invented-id')]:
            bad=copy.deepcopy(r);bad['items'][0][field]=value
            self.assertTrue(self.submit_response(p,t,bad)['errors'])
        candidate=self.submit_response(p,t,r)['candidate']
        with self.assertRaises(ValueError):joint.review(p,t,self.save_input('r.json',r),'small-model/writer',manual=True)
        self.qa(p,candidate,packet,script=False)
        raw=self.root/joint.load(p,candidate,'candidate')['packet']['source']['path']
        before=raw.read_bytes();raw.write_bytes(before+b'changed')
        with self.assertRaisesRegex(ValueError,'source|catalog|SHA|stale'):joint.materialize(Project(self.config),candidate)
        raw.write_bytes(before)
        c=joint.load(p,candidate,'candidate');unit=r['items'][0]['id'];last=list(c['items'])[-1]
        row=copy.deepcopy(c['items'][unit]);row['claims']=[dict(kind='knowledge',value='later disclosed fact',evidence=[last],available_from=last,status='proposed')]
        task2=joint.task(p,packet,candidate,[unit]);bad=self.submit_response(p,task2,dict(task=task2['sha256'],author=r['author'],actors=[],items=[row]))['candidate']
        self.qa(p,bad,packet,script=False)
        with self.assertRaisesRegex(ValueError,'future'):joint.materialize(p,bad,True)

    def test_native_cli_is_structured_and_does_not_change_legacy_source(self):
        p=self.project();before=p.source(p.chapter('arrival'))[0]
        result=self.cli('writer','--chapter','arrival','--action','prepare')
        task=self.cli('writer','--chapter','arrival','--action','task','--packet',result['artifacts']['packet'])
        self.assertIn('task',task['artifacts']);self.assertEqual(p.source(p.chapter('arrival'))[0],before)

    def test_approved_presentation_pool_uses_exact_native_voice_ids(self):
        p=self.project(presentations=True);packet=self.begin(p);task=joint.task(p,packet);response=self.writer_response(p,task,same_actor=True)
        slots=joint.load(p,packet,'packet')['slots'];pool=[k for k,v in slots.items() if v['role']=='keeper']
        dialogue=[r for r in response['items'] if r['mode']=='dialogue']
        self.assertEqual(len(pool),2)
        for row,slot in zip(dialogue,pool):row['performer']=slot
        candidate=self.submit_response(p,task,response)['candidate'];self.qa(p,candidate,packet)
        result=joint.materialize(p,candidate);plan=read_json(self.root/result['path'])
        ids=[s['voice_id'] for sc in plan['scenes'] for s in sc['segments'] if s['speaker']=='keeper']
        self.assertEqual(len(set(ids)),2);self.cli('validate','--chapter','arrival')
        self.cli('render','--chapter','arrival','--dry-run')

    def test_existing_harness_confirms_model_roles_and_quarantines_unknown(self):
        from task_harness import Harness
        from preproduction import file_ref
        p=self.project();packet=self.begin(p);task=joint.task(p,packet);response=self.writer_response(p,task)
        raw=self.save_input('model-result.json',response)
        request=self.save_input('model-request.json',{'joint_task':task})
        h=Harness(p)
        try:
            h.add([dict(id='model-writer',input=file_ref(p,self.root/request),depends_on=[])])
            def worker(req):
                return dict(task_key=req['task_key'],state='candidate',author='small-model/writer',provider='offline',model='weak-fixture',provider_receipt='synthetic-terminal',finish_reason='stop',http_status=200,
                    usage=dict(input_tokens=10,cache_read_tokens=0,cache_miss_tokens=10,output_tokens=8,reasoning_tokens=0),result=file_ref(p,self.root/raw),retry_after_seconds=None,model_input_bytes=30,request_sha256='a'*64)
            h.run(worker,'offline-model-worker')
            out=joint.submit(p,task,raw,'small-model/writer',ledger_task='model-writer');self.assertFalse(out['errors'])
            with self.assertRaisesRegex(ValueError,'duplicate exact work'):
                h.add([dict(id='duplicate-model',input=file_ref(p,self.root/request),depends_on=[])])
            candidate=out['candidate'];keys=list(joint.load(p,candidate,'candidate')['items'])
            unknown_task=joint.task(p,packet,candidate,[keys[0]],'review')
            req2=self.save_input('unknown-review-request.json',{'joint_task':unknown_task})
            h.add([dict(id='unknown-model',input=file_ref(p,self.root/req2),depends_on=[])])
            def lost(req):raise TimeoutError('synthetic upstream outcome unknown')
            h.run(lost,'offline-lost-worker')
            with self.assertRaisesRegex(ValueError,'unknown/denied'):joint.submit(p,unknown_task,raw,'small-model/writer',ledger_task='unknown-model')
            denied_task=joint.task(p,packet,candidate,[keys[1]],'review')
            req3=self.save_input('denied-review-request.json',{'joint_task':denied_task})
            h.add([dict(id='denied-model',input=file_ref(p,self.root/req3),depends_on=[])])
            def denied(req):return {**worker(req),'state':'denied','http_status':403,'finish_reason':None}
            h.run(denied,'offline-denied-worker')
            with self.assertRaisesRegex(ValueError,'unknown/denied'):joint.submit(p,denied_task,raw,'small-model/writer',ledger_task='denied-model')
        finally:h.close()

    def test_v2_ordered_history_changes_only_with_literary_facts(self):
        p=self.project();packet=self.begin(p);task=joint.task(p,packet);response=self.writer_response(p,task)
        c=self.submit_response(p,task,response)['candidate'];old_review=self.qa(p,c,packet,script=False);joint.materialize(p,c)
        previous_plan=p.plan_path(p.chapter('arrival')).read_bytes()
        next_packet=joint.prepare(p,p.chapter('loss'));self.assertTrue(next_packet['history'])
        unit=response['items'][0]['id'];t=joint.task(p,packet,c,[unit]);row=copy.deepcopy(response['items'][0]);row['intent']='Restrained delivery'
        newer=self.submit_response(p,t,dict(task=t['sha256'],author=response['author'],actors=[],items=[row]))['candidate']
        self.qa(p,newer,packet,inherit=[old_review],targets=[unit],script=False);joint.materialize(p,newer,True)
        self.assertEqual(joint.prepare(p,p.chapter('loss')),next_packet)
        self.assertTrue((p.plan_path(p.chapter('arrival')).parent/'history'/f'{sha256(previous_plan)}.json').exists())
        row['claims']=[dict(kind='knowledge',value='An established local fact',evidence=[unit],available_from=unit,status='proposed')]
        t2=joint.task(p,packet,newer,[unit]);changed=self.submit_response(p,t2,dict(task=t2['sha256'],author=response['author'],actors=[],items=[row]))['candidate']
        qa2=self.qa(p,changed,packet,inherit=[old_review],targets=[unit],script=False);joint.materialize(p,changed,True)
        with self.assertRaisesRegex(ValueError,'stale'):joint.packet_ok(p,next_packet)

    def test_review_scope_tamper_rejected_and_independent_of_model_family(self):
        p=self.project();packet=self.begin(p);t=joint.task(p,packet);c=self.submit_response(p,t,self.writer_response(p,t))['candidate']
        ref=self.qa(p,c,packet,script=False);receipt=joint.load(p,ref,'review');raw=self.root/receipt['provenance']['raw']['path'];before=raw.read_bytes()
        raw.write_bytes(before+b' ')
        with self.assertRaisesRegex(ValueError,'changed'):joint.materialize(p,c)
        raw.write_bytes(before)
        task_ref=joint.task(p,packet,c,list(joint.load(p,c,'candidate')['items']),'review')
        task=joint.load(p,task_ref,'task');r=copy.deepcopy(receipt['response']);r['task']=task_ref['sha256'];r['decisions'][0]['target_sha256']='0'*64
        outcome=joint.review(p,task_ref,self.save_input('stale-review.json',r),'small-model/independent-qa',manual=True)
        self.assertFalse(outcome['accepted']);self.assertIn(r['decisions'][0]['id'],outcome['errors'])

    def legacy_replay(self,p,packet,response):
        """Existing native source/order/QA/generate/import path on same frozen story."""
        import test_reconcile
        from preproduction import load_chapter,analysis_path
        from context_builder import ContextBuilder
        from audiobook import normalize_body,check
        helper=test_reconcile.Ordered();helper.book=self.book
        data=joint.load(p,packet,'packet');units={u['id']:u for u in data['units']};items={r['id']:r for r in response['items']}
        original=self.book.body
        rows=list(items.values());actors={a['id']:a for a in response['actors']}
        def body(chapter='arrival'):
            doc=original(chapter);lines=p.source(p.chapter(chapter))[1].splitlines()
            refs=[dict(chapter_id=chapter,start_line=n,end_line=n,quote=t) for n,t in enumerate(lines,1)]
            doc['threads']=[];base=doc['characters'][0]
            doc['characters']=[dict(base,name=a['label'],aliases=[],identity_status=a['identity'],as_of_line=units[a['evidence'][0]]['line'],evidence=[refs[units[a['evidence'][0]]['line']-1]],traits=[],knowledge=[],relationships=[],voice_profile='Source identity unknown; no allocated playback voice') for a in actors.values()]
            spans=[];roles=[];seen=set()
            for r in rows:
                u=units[r['id']];name='narrator' if r['actor']=='narrator' else actors[r['actor']]['label'];mode=r['mode'] if r['mode'] not in {'editorial','layout'} else 'narration'
                spans.append(dict(line=u['line'],start=u['start'],end=u['end'],speaker=name,mode=mode))
                if (u['line'],name) not in seen:
                    roles.append(dict(line=u['line'],speaker=name,mode=mode,listener_status='unknown',want='unknown',obstacle='unknown',surface='unknown',subtext='unknown',knows='unknown',play='plain',avoid='plain'));seen.add((u['line'],name))
            doc['beats'][0].update(event='Source exchange',emotion='neutral',tension=1,evidence=refs,spans=spans,scene=dict(pov='external',distance='neutral',roles=roles))
            return doc
        approval=helper.approval
        def qa(ref):
            out=approval(ref);lines=p.source(p.chapter('arrival'))[1].splitlines()
            for key in out['checks']:
                if '@' in key:out['checks'][key]=[dict(line=n,quote=lines[n-1],decision='accept') for n in map(int,key.partition('@')[2].split(','))]
            return out
        helper.approval=qa
        from contextlib import redirect_stdout
        import io
        # Keep explicit native failures as outcomes, not silently altered inputs.
        try:
            with patch.object(self.book,'body',side_effect=body):
                request=helper.draft('arrival');order=helper.run_step('order','arrival',request)
                candidate=helper.run_step('review','arrival',dict(order=order,author='legacy-writer',action='unchanged'))
                helper.run_step('accept','arrival',dict(packet=candidate,review=qa(candidate)))
            ContextBuilder(p).prepare(p.chapter('arrival'),1,len(self.story.splitlines()))
            segments=[]
            for r in rows:
                u=units[r['id']]
                if r['mode'] in {'editorial','layout'}:continue
                actor='narrator' if r['actor']=='narrator' else actors[r['actor']]['label'];segments.append(dict(speaker=actor,text=u['text']))
            plan=p.envelope(normalize_body(p,dict(title='Fixture',scenes=[dict(id='sc0001',segments=segments)]),p.chapter('arrival')),p.chapter('arrival'))
            check(p,p.chapter('arrival'),plan)
            self.legacy_plan=plan
            return dict(ready=True,stage='native_plan_validated',source_packet_bytes=len(json.dumps(request,ensure_ascii=False).encode()))
        except (AssertionError,ValueError) as exc:
            return dict(ready=False,stage='native_source_context_or_plan_hold',error_type=type(exc).__name__)

    def test_24_diverse_cases_native_legacy_vs_joint_and_metrics(self):
        from pathlib import Path
        import time
        cases=json.loads((Path(__file__).parent/'fixtures/joint_writer_24.json').read_text());metrics=[]
        for case in cases:
            sub=LocalWriterTests();sub.setUp()
            try:
                with self.subTest(case=case['id']):
                    p=sub.project(case['source']);packet=sub.begin(p);task=joint.task(p,packet)
                    response=sub.writer_response(p,task,editorial=case['editorial'],same_actor=case['same_actor'],mode=case['mode'])
                    if case['family'] in {'ordinary','editorial_layout','partial_repair'}:
                        for a in response['actors']:a.update(label='keeper' if a['id']=='A1' else 'traveler',identity='confirmed',evidence=[next(iter(joint.load(p,task,'task')['source']))])
                    if case['family']=='local_audience':
                        first=next(r for r in response['items'] if r['actor']=='A1');other='A2';
                        for a in response['actors']:
                            if a['id']=='A2':a.update(label='Listener',identity='confirmed',evidence=[response['items'][0]['id']])
                        first['claims']=[dict(kind='audience',value=other,evidence=[first['id']],available_from=first['id'],status='proposed')]
                    if case['family']=='transferable_title':
                        quoted=[r for r in response['items'] if r['actor']!='narrator']
                        for row in quoted:row['claims']=[dict(kind='designation',value='source-local title holder',evidence=[response['items'][0]['id']],available_from=row['id'],available_until=row['id'],status='proposed')]
                    legacy=sub.legacy_replay(p,packet,response)
                    started=time.perf_counter();imperfect=copy.deepcopy(response)
                    corruption=len(metrics)%3
                    if corruption==0:imperfect={'source':'valid JSON input echo, not requested output'}
                    elif corruption==1:
                        imperfect['items'].append(copy.deepcopy(imperfect['items'][0]));imperfect['items']=[r for r in imperfect['items'] if r['id']!=response['items'][-1]['id']]
                    else:
                        imperfect['items'][0].pop('intent');imperfect['items'][-1]['performer']='P-not-qualified'
                    first=sub.submit_response(p,task,imperfect);sub.assertTrue(first['errors'])
                    with sub.assertRaises(ValueError):joint.materialize(p,first['candidate'])
                    partial=joint.load(p,first['candidate'],'candidate');retained=copy.deepcopy(partial['items'])
                    repair_task=joint.task(p,packet,first['candidate'],first['repair_targets'])
                    repair=dict(task=repair_task['sha256'],author=response['author'],actors=[a for a in response['actors'] if a['id'] not in partial['actors']],items=[r for r in response['items'] if r['id'] in first['repair_targets']])
                    out=sub.submit_response(p,repair_task,repair);sub.assertFalse(out['errors'])
                    candidate=out['candidate'];complete=joint.load(p,candidate,'candidate');sub.assertTrue(all(complete['items'][k]==v for k,v in retained.items()))
                    q=sub.qa(p,candidate,packet);plan_ref=joint.materialize(p,candidate)
                    sub.cli('validate','--chapter','arrival');dry=sub.cli('render','--chapter','arrival','--dry-run');sub.assertNotIn('director_blocker',dry['metrics'])
                    plan=read_json(sub.root/plan_ref['path']);sub.assertEqual(p.source(p.chapter('arrival'))[1].rstrip('\n'),case['source'])
                    t=joint.load(p,task,'task');review_receipt=joint.load(p,q,'review');review_task=joint.load(p,review_receipt['task'],'task')
                    metrics.append(dict(case=case['id'],family=case['family'],style=case['style'],legacy=legacy,joint_native_ready=True,units=len(response['items']),writer_task_bytes=len(json.dumps(t,ensure_ascii=False).encode()),review_task_bytes=len(json.dumps(review_task,ensure_ascii=False).encode()),model_response_bytes=len(json.dumps(response,ensure_ascii=False).encode()),first_valid_units=len(retained),repair_targets=len(first['repair_targets']),repair_task_bytes=len(json.dumps(joint.load(p,repair_task,'task'),ensure_ascii=False).encode()),synthetic_writer_attempts=2,python_replay_seconds=round(time.perf_counter()-started,4),actual_model_calls=0,actual_tokens=None))
            finally:sub.doCleanups()
        self.assertEqual(len(metrics),24);self.assertTrue(all(m['joint_native_ready'] for m in metrics))
        Path('/tmp/joint-writer-24-metrics.json').write_text(json.dumps(dict(baseline='8b14d3d',cases=metrics,meaning='Synthetic frozen proposals and simulated genuine review fixtures; zero model calls. Native readiness/byte proxy, not literary quality, billing or live throughput.'),ensure_ascii=False,indent=2))

    def test_legacy_approved_plan_and_source_survive_opt_in_and_new_revision(self):
        from director_fixture import approve_script
        from director_gate import approval
        p=self.project('keeper and traveler stood by the gate.\n"Please wait."\n"All right."\n(本章完)')
        packet=self.begin(p);t=joint.task(p,packet);response=self.writer_response(p,t,editorial=True)
        for a in response['actors']:a.update(label='keeper' if a['id']=='A1' else 'traveler',identity='confirmed',evidence=[response['items'][0]['id']])
        self.assertTrue(self.legacy_replay(p,packet,response)['ready'])
        chapter=p.chapter('arrival');p.publish(self.legacy_plan,chapter);old=p.plan_path(chapter).read_bytes();source=p.source(chapter)[0]
        old_approval=approve_script(p,chapter);analysis=(p.output/'preproduction/chapters/arrival.json').read_bytes()
        candidate=self.submit_response(p,t,response)['candidate'];qa=self.qa(p,candidate,packet)
        self.assertEqual(p.plan_path(chapter).read_bytes(),old)
        joint.materialize(p,candidate,True)
        p.validate_plan(self.legacy_plan,chapter)
        self.assertEqual(approval(p,chapter,self.legacy_plan,sha256(old)),old_approval)
        self.assertEqual((p.output/'preproduction/chapters/arrival.json').read_bytes(),analysis)
        self.assertEqual(p.source(chapter)[0],source)
        self.assertEqual((p.plan_path(chapter).parent/'history'/f'{sha256(old)}.json').read_bytes(),old)

    def test_rebase_noop_and_qualified_cast_change_does_not_erase_literary_history(self):
        p=self.project();packet=self.begin(p);task=joint.task(p,packet);c=self.submit_response(p,task,self.writer_response(p,task))['candidate']
        self.qa(p,c,packet,script=False);joint.materialize(p,c)
        unchanged=joint.rebase(p,packet,c);self.assertEqual(unchanged['candidate'],c);self.assertEqual(unchanged['invalidated'],[])
        before=joint.history(p,p.chapter('loss'))
        bible=self.root/p.data['preproduction']['bible'];raw=bible.read_bytes();doc=read_json(bible);doc['status']='draft';write_json(bible,doc)
        self.assertEqual(joint.history(p,p.chapter('loss')),before)
        with self.assertRaises(ValueError):joint.materialize(p,c,True)
        bible.write_bytes(raw)

    def test_frozen_shadow_detects_ordinary_critical_miss_without_acceptance(self):
        p=self.project();packet=self.begin(p);t=joint.task(p,packet);c=self.submit_response(p,t,self.writer_response(p,t))['candidate'];value=joint.load(p,c,'candidate')
        diag=joint.diagnostics(value);ordinary=[k for k,flags in diag['risks'].items() if not flags and k not in diag['shadow_selected']]
        self.assertTrue(ordinary)
        review_ref=self.qa(p,c,packet,script=False,reject=ordinary[0])
        with self.assertRaises(ValueError):joint.materialize(p,c)
        self.assertEqual(joint.diagnostics(value),diag)
        self.assertFalse(diag['selective_acceptance_enabled'])

    def test_invalid_script_approval_cannot_publish_or_replace_existing_plan(self):
        p=self.project();packet=self.begin(p);t=joint.task(p,packet);c=self.submit_response(p,t,self.writer_response(p,t))['candidate']
        ref=self.qa(p,c,packet,script=False);joint.materialize(p,c);path=p.plan_path(p.chapter('arrival'));old=path.read_bytes()
        record=joint.load(p,ref,'review');response=copy.deepcopy(record['response']);response['script_review']=dict(schema_version='1.0',project_id=p.id,chapter_id='arrival',plan_sha256='0'*64,reviewer=response['reviewer'],decision='approved',issues=[])
        joint.review(p,record['task'],self.save_input('bad-script-review.json',response),response['reviewer'],manual=True)
        with self.assertRaisesRegex(ValueError,'script review'):joint.materialize(p,c,True)
        self.assertEqual(path.read_bytes(),old)

    def test_full_native_cli_and_explicit_capability_hold(self):
        from preproduction import file_ref
        p=self.project();r=self.cli('writer','--chapter','arrival','--action','prepare');packet=file_ref(p,self.root/r['artifacts']['packet'])
        task=self.cli('writer','--chapter','arrival','--action','task','--packet',packet['path']);task_ref=file_ref(p,self.root/task['artifacts']['task'])
        response=self.writer_response(p,task_ref);name=self.save_input('cli-writer.json',{k:v for k,v in response.items() if k not in {'task','author'}})
        out=self.cli('writer','--chapter','arrival','--action','submit','--task',task_ref['path'],'--input',name,'--author',response['author'],'--attest-manual')
        c=file_ref(p,self.root/out['artifacts']['candidate']);ref=self.qa(p,c,packet);receipt=joint.load(p,ref,'review')
        minimal=copy.deepcopy(receipt['response']);minimal.pop('task');minimal.pop('reviewer');minimal['cross_field'].pop('target')
        for d in minimal['decisions']:d.pop('target_sha256')
        if minimal['script_review'] is not None:minimal['script_review']={k:v for k,v in minimal['script_review'].items() if k in {'decision','issues','performance_checks'}}
        raw=self.save_input('minimal-qa.json',minimal)
        self.cli('writer','--chapter','arrival','--action','review','--task',receipt['task']['path'],'--input',raw,'--author',receipt['response']['reviewer'],'--attest-manual')
        self.cli('writer','--chapter','arrival','--action','materialize','--candidate',c['path'])
        self.cli('render','--chapter','arrival','--dry-run')
        key=next(r['id'] for r in response['items'] if r['actor']!='narrator');row=copy.deepcopy(next(r for r in response['items'] if r['id']==key))
        row['claims']=[dict(kind='capability',value='simultaneous_layers',evidence=[key],available_from=key,status='proposed')]
        t=joint.task(p,packet,c,[key]);held=self.submit_response(p,t,dict(task=t['sha256'],author=response['author'],actors=[],items=[row]))['candidate']
        self.qa(p,held,packet,script=False)
        with self.assertRaisesRegex(ValueError,'unsupported production capability'):joint.materialize(p,held,True)

    def test_allocation_withdrawal_does_not_erase_source_facts_or_reuse_stale_accept(self):
        p=self.project();packet=self.begin(p);task=joint.task(p,packet);c=self.submit_response(p,task,self.writer_response(p,task))['candidate']
        old=self.qa(p,c,packet,script=False);joint.materialize(p,c);before=joint.history(p,p.chapter('loss'))
        candidate=joint.load(p,c,'candidate');key=next(iter(candidate['items']));qt=joint.task(p,packet,c,[key],'review')
        response=dict(task=qt['sha256'],reviewer='small-model/independent-qa',decisions=[dict(id=key,target_sha256=joint.target(candidate,key),decision='reject',severity='critical',axes={a:'reject' if a=='allocation' else 'accept' for a in joint.AXES},reason='Source interpretation retained; performer assignment needs genuine further evidence',evidence=[key])],cross_field=dict(target=digest(candidate),decision='accept',reason='Literary source/identity/reveal consistency remains accepted'),script_review=None)
        joint.review(p,qt,self.save_input('allocation-hold.json',response),response['reviewer'],manual=True)
        with self.assertRaises(ValueError):joint.materialize(p,c,True)
        self.assertEqual(joint.history(p,p.chapter('loss')),before)
        self.assertNotIn(key,joint.collect(p,old,candidate))
        self.assertIn(key,joint.collect(p,old,candidate,historical=True))
        later=p.chapter('loss');self.assertIn('v2 literary prefix',str(self.cli('generate','--chapter','loss','--dry-run',status=1)['errors']))

    def test_partial_review_recovers_only_invalid_targets_without_forged_verdicts(self):
        p=self.project();packet=self.begin(p);t=joint.task(p,packet);c=self.submit_response(p,t,self.writer_response(p,t))['candidate']
        original=self.qa(p,c,packet,script=False);record=joint.load(p,original,'review')
        # Use a new candidate to avoid inheriting the already complete initial review.
        first=next(iter(joint.load(p,c,'candidate')['items']));wt=joint.task(p,packet,c,[first])
        row=copy.deepcopy(joint.load(p,c,'candidate')['items'][first]);row['intent']='A changed reviewed delivery'
        changed=self.submit_response(p,wt,dict(task=wt['sha256'],author='small-model/writer',actors=[],items=[row]))['candidate']
        qt=joint.task(p,packet,changed,[first],'review');candidate=joint.load(p,changed,'candidate')
        response=dict(task=qt['sha256'],reviewer=record['response']['reviewer'],decisions=[],cross_field=dict(target=digest(candidate),decision='accept',reason='Actual fixture cross-field verdict'),script_review=None)
        missing=joint.review(p,qt,self.save_input('missing-qa.json',response),response['reviewer'],manual=True)
        self.assertFalse(missing['accepted']);self.assertEqual(missing['repair_targets'],[first])
        self.assertEqual(joint.load(p,joint.task(p,packet,changed,kind='review'),'task')['targets'],[first])
        with self.assertRaises(ValueError):joint.materialize(p,changed,True)
        self.qa(p,changed,packet,targets=[first],script=False);joint.materialize(p,changed,True)
        # A malformed response is evidence of failure, never a new verdict/approval.
        echo=joint.review(p,qt,self.save_input('echo-qa.json',{'source':'input echo'}),response['reviewer'],manual=True)
        self.assertFalse(echo['accepted']);joint.materialize(p,changed,True)
        # Duplicate one row while preserving another genuinely valid verdict.
        allids=list(candidate['items']);two=joint.task(p,packet,changed,allids[:2],'review')
        ds=[dict(id=k,target_sha256=joint.target(candidate,k),decision='accept',severity='none',axes={a:'accept' for a in joint.AXES},reason='Synthetic actual independent evidence',evidence=[k]) for k in allids[:2]]
        response.update(task=two['sha256'],decisions=[ds[0],ds[0],ds[1]])
        partial=joint.review(p,two,self.save_input('duplicate-qa.json',response),response['reviewer'],manual=True)
        receipt=joint.load(p,partial['review'],'review')
        self.assertEqual([d['id'] for d in receipt['validated_decisions']],[allids[1]])
        self.assertIn(allids[0],partial['errors']);self.assertFalse(partial['accepted'])

    def test_prefix_verification_is_scoped_and_does_not_grow_exponentially(self):
        # Synthetic traversal mechanics only; no real semantic approval is simulated here.
        from types import SimpleNamespace
        chapters=[dict(id=str(i)) for i in range(10)];calls=[]
        fake=SimpleNamespace(root=self.root,id='prefix-control',data=dict(chapters=chapters),
            plan_path=lambda chapter:self.root/('plan-'+chapter['id']+'.json'),source=lambda chapter:(b'source','source'))
        for chapter in chapters:write_json(fake.plan_path(chapter),dict(joint_writer=chapter))
        @joint.verified_once
        def accepted_control(project,ref,historical=False):
            calls.append(ref['id']);joint.prefix(project,ref)
            return dict(packet=dict(chapter_id=ref['id'],source=dict(sha256=sha256(b'source'))),items={},actors={}),None,None
        with patch.object(joint,'accepted',accepted_control):
            joint.prefix(fake,dict(id='end'));self.assertEqual(len(calls),10)
            # A new operation revalidates; no persistent stale approval cache.
            joint.prefix(fake,dict(id='end'));self.assertEqual(len(calls),20)
