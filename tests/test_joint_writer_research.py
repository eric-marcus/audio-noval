"""Six source-free scenarios. Synthetic QA oracle, not real literary validation."""
import copy
import contextlib
import io
import json
import unittest
from unittest.mock import patch
import test_preproduction as base
from pipeline_contract import Project,write_json,sha256
from execution_control import digest
import joint_writer_research as joint

class JointResearch(unittest.TestCase):
    setUp=base.PreproductionTests.setUp
    def ref(self,name,value):
        path=self.root/name;write_json(path,value);return dict(path=name,sha256=sha256(path.read_bytes()))
    def fixture(self,kind='ordinary',key='arrival'):
        lines=['The hallway is occupied.','A bell rings.']
        mode='dialogue';speaker='keeper'
        if kind=='dialogue':lines=['keeper stands by the door.','“Wait here.”']
        if kind=='unknown':lines=['An unidentified box voice rattles.','“Wait here.”'];speaker='box voice'
        if kind=='reveal':lines=['An unidentified box voice rattles.','“Wait here.”','keeper returns.'];speaker='box voice'
        if kind=='inner':lines=['keeper waits.','“Wait here.”'];mode='inner'
        if kind=='editorial':lines=['The hallway is occupied.','作者公告：今晚的更新推迟，感谢支持。','A bell rings.']
        self.source=self.root/('sources/'+key+'.txt');self.source.write_bytes(('\r\n'.join(lines)+'\r\n').encode())
        self.project=Project(self.config)
        def ref(n):return dict(chapter_id=key,start_line=n,end_line=n,quote=lines[n-1])
        body=base.PreproductionTests.body(self,key)
        body.update(summary='A source scene.',threads=[],uncertainties=[],characters=[])
        beat=body['beats'][0];beat.update(event='A moment passes.',emotion='neutral',evidence=[ref(n) for n in range(1,len(lines)+1)])
        screenplay=[]
        if kind in ('dialogue','unknown','reveal','inner'):
            char=dict(name=speaker,identity_status='unknown' if speaker=='box voice' else 'confirmed',aliases=[],as_of_line=1,
                traits=[],state_before='present',state_after='present',relationships=[],knowledge=[],voice_profile='unknown',evidence=[ref(1)])
            body['characters']=[char]
            if kind=='reveal':body['characters'].append(dict(char,name='keeper',identity_status='confirmed',as_of_line=3,evidence=[ref(3)]))
            beat['scene']=dict(pov='narrator',distance='neutral',roles=[dict(line=2,speaker=speaker,mode=mode,listener_status='self' if mode=='inner' else 'unknown',want='wait',obstacle='unclear',surface='quiet',subtext='uncertain',knows='current words',play='plain',avoid='no invented motives')])
            beat['spans']=[dict(line=2,start=0,end=len(lines[1]),speaker=speaker,mode=mode)]
        for n,text in enumerate(lines,1):
            if kind=='editorial' and n==2:continue
            who,how=(speaker,mode) if kind in ('dialogue','unknown','reveal','inner') and n==2 else ('narrator','narration')
            screenplay.append(dict(line=n,start=0,end=len(text),speaker=who,mode=how,performance_intent='Clear restrained delivery.'))
        beat['spans']=[{k:row[k] for k in ('line','start','end','speaker','mode')} for row in screenplay]
        response=dict(authors=dict(analysis='synthetic-writer',screenplay='synthetic-writer'),analysis=body,screenplay=screenplay)
        return self.ref(key+'-response.json',response)
    def review(self,candidate):
        decisions={};lines=candidate['packet']['source_text'].splitlines()
        for key in candidate['targets']:
            n=1
            if key.startswith('script.L'):n=int(key.split(':')[0].partition('script.L')[2])
            if key.startswith('coverage.notice.L'):n=int(key.partition('coverage.notice.L')[2])
            decisions[key]=dict(decision='accept',severity='none',reason='Synthetic fixture oracle checked source and chronology.',
                evidence=[dict(chapter_id=candidate['packet']['chapter_id'],line=n,quote=lines[n-1])])
        return dict(target=digest(candidate),reviewer='synthetic-independent-oracle',axes=sorted(joint.AXES),decisions=decisions)
    def test_six_matched_fixtures_full_review_then_frozen_shadow(self):
        # Recreate isolated books per scenario, rather than rewriting accepted history.
        self.offline_reports=[]
        for kind in ('ordinary','dialogue','unknown','reveal','inner','editorial'):
            with self.subTest(kind=kind):
                response=self.fixture(kind);packet=joint.prepare(self.project,'arrival',experimental=True)
                a=joint.candidate(self.project,packet,response,arm='current',experimental=True)
                b=joint.candidate(self.project,packet,response,arm='joint',experimental=True)
                qa=joint.full_review(self.project,a,self.review(a),experimental=True)
                qb=joint.full_review(self.project,b,self.review(b),experimental=True)
                result=joint.compare(self.project,qa,qb,experimental=True)
                self.offline_reports.append(dict(scenario=kind,**result))
                self.assertTrue(result['same_outputs']);self.assertTrue(result['current'] and result['joint'])
                av=joint.review_input(a);bv=joint.review_input(b);av.pop('target');bv.pop('target')
                self.assertEqual(av,bv)
                self.assertEqual(a['rubric'],b['rubric']);self.assertFalse(qb['production_enabled'])
                self.assertEqual(a['card_metrics']['configured_generation_cards'],2)
                self.assertEqual(b['card_metrics']['configured_generation_cards'],1)
                self.assertEqual(b['card_metrics']['repeated_source_bytes'],0)
                self.assertIn('missing_current_approved_bible',b['production_holds'])
                for row in b['segments']:
                    raw=self.source.read_bytes();self.assertEqual(raw[row['byte_start']:row['byte_end']].decode(),row['text'])
                if kind=='editorial':self.assertEqual(len(b['nonspoken_source']),1)
    def test_shadow_misses_are_counted_but_never_authorize_selective_acceptance(self):
        response=self.fixture()
        flawed=joint.read(self.project,response);flawed['analysis']['summary']='The hallway is empty.'
        response=self.ref('seeded-semantic-error.json',flawed)
        packet=joint.prepare(self.project,'arrival',experimental=True)
        c=joint.candidate(self.project,packet,response,sample_period=32,experimental=True)
        unsampled=[k for k,v in c['targets'].items() if not v and k not in c['frozen_shadow_selection']]
        self.assertIn('analysis.summary',unsampled)
        review=self.review(c);review['decisions']['analysis.summary'].update(decision='reject',severity='critical',reason='Seeded semantic error in ordinary bucket.')
        result=joint.full_review(self.project,c,review,experimental=True)
        self.assertEqual(result['shadow']['critical_errors_missed_in_ordinary'],1)
        self.assertFalse(result['all_accepted']);self.assertFalse(result['selective_acceptance_enabled'])
    def test_default_off_cli_and_no_native_publication(self):
        self.fixture();out=io.StringIO()
        with contextlib.redirect_stdout(out):code=joint.main(['prepare','--project',str(self.config),'--chapter','arrival'])
        self.assertEqual(code,1)
        with contextlib.redirect_stdout(io.StringIO()):code=joint.main(['prepare','--experimental','--project',str(self.config),'--chapter','arrival'])
        self.assertEqual(code,0)
        self.assertFalse(self.project.plan_path(self.project.chapter('arrival')).exists())
    def test_stale_source_incomplete_script_tamper_and_fake_review_reject(self):
        response=self.fixture('dialogue');packet=joint.prepare(self.project,'arrival',experimental=True)
        c=joint.candidate(self.project,packet,response,experimental=True)
        for kind in ('missing','same_author','sampling_only','frozen_risk'):
            review=self.review(c);candidate=copy.deepcopy(c)
            if kind=='missing':review['decisions'].pop(next(iter(review['decisions'])))
            elif kind=='same_author':review['reviewer']='synthetic-writer'
            elif kind=='sampling_only':review['decisions']={k:v for k,v in review['decisions'].items() if k in c['frozen_shadow_selection']}
            else:candidate['frozen_shadow_selection']=[]
            with self.subTest(kind=kind),self.assertRaises(ValueError):joint.full_review(self.project,candidate,review,experimental=True)
        value=joint.read(self.project,response);value['screenplay'].pop()
        bad=self.ref('incomplete.json',value)
        with self.assertRaises(ValueError):joint.candidate(self.project,packet,bad,experimental=True)
        self.source.write_text('Changed source.')
        with self.assertRaises(ValueError):joint.full_review(self.project,c,self.review(c),experimental=True)
    def ordered_pair(self,kind):
        response=self.fixture();packet=joint.prepare(self.project,'arrival',experimental=True)
        c=joint.candidate(self.project,packet,response,experimental=True)
        qa=joint.full_review(self.project,c,self.review(c),experimental=True)
        previous=self.ref('previous.json',qa)
        response2=self.fixture(kind,key='loss')
        with self.assertRaises(ValueError):joint.prepare(self.project,'loss',experimental=True)
        packet2=joint.prepare(self.project,'loss',previous=previous,experimental=True)
        c2=joint.candidate(self.project,packet2,response2,experimental=True)
        self.assertEqual(c2['packet']['continuity']['kind'],'research_full_review')
        (self.root/'sources/arrival.txt').write_text('Stale predecessor.')
        with self.assertRaises(ValueError):joint.candidate(self.project,packet2,response2,experimental=True)
    def test_blind_input_shadow_false_holds_escalations_and_no_approval(self):
        response=self.fixture();packet=joint.prepare(self.project,'arrival',experimental=True)
        candidate=joint.candidate(self.project,packet,response,sample_period=32,experimental=True)
        view=joint.review_input(candidate)
        self.assertNotIn('arm',view);self.assertNotIn('frozen_shadow_selection',view);self.assertNotIn('task_cards',view)
        gold=joint.full_review(self.project,candidate,self.review(candidate),experimental=True)
        shadow=self.review(candidate);shadow['decisions']={k:v for k,v in shadow['decisions'].items() if k in candidate['frozen_shadow_selection']}
        first=next(iter(shadow['decisions']));shadow['decisions'][first].update(decision='hold',severity='ordinary',reason='Seeded false alarm relative to full-QA oracle.')
        result=joint.shadow_review(self.project,gold,shadow,experimental=True)
        self.assertEqual(result['unnecessary_holds_vs_full_QA'],1);self.assertEqual(result['unnecessary_escalations_vs_full_QA'],1)
        self.assertTrue(result['escalation_triggered']);self.assertFalse(result['selective_acceptance_enabled'])
    def test_trace_metrics_preserve_failed_unknown_attempts_and_unknown_tokens(self):
        response=self.fixture();packet=joint.prepare(self.project,'arrival',experimental=True)
        arms=[]
        for arm in ('current','joint'):
            c=joint.candidate(self.project,packet,response,arm=arm,experimental=True)
            arms.append(joint.full_review(self.project,c,self.review(c),experimental=True))
        receipt=self.ref('synthetic-receipt.json',dict(origin='synthetic offline trace'))
        attempt=dict(stage='joint',state='unknown',dispatched=True,elapsed_ms=10,input_bytes=25,repair=False,
            usage=dict(input_tokens=None,output_tokens=None,reasoning_tokens=None),receipt=receipt)
        trace=self.ref('traces.json',dict(packet_sha256=digest(packet),**{arm:dict(candidate=digest(value['candidate']),outcome='reviewed',attempts=[attempt]) for arm,value in zip(('current','joint'),arms)}))
        result=joint.measurements(self.project,trace,*arms)
        self.assertEqual(result['arms']['joint']['attempts'],1)
        self.assertEqual(result['arms']['joint']['usage']['input_tokens']['unknown_attempts'],1)
    def test_config_drift_spoofed_voice_and_native_import_are_held(self):
        response=self.fixture('dialogue');packet=joint.prepare(self.project,'arrival',experimental=True)
        c=joint.candidate(self.project,packet,response,experimental=True)
        self.assertTrue(all(s['approved_voice_id'] is None for s in c['segments']))
        from pipeline_contract import validate_schema,read_json
        with self.assertRaises(ValueError):validate_schema(c,'plan')
        value=joint.read(self.project,response);value['screenplay'][0]['voice_id']='invented'
        with self.assertRaises(ValueError):joint.candidate(self.project,packet,self.ref('spoof.json',value),experimental=True)
        data=read_json(self.config);data['title']='changed';write_json(self.config,data)
        with self.assertRaises(ValueError):joint.full_review(self.project,c,self.review(c),experimental=True)

    def test_ordered_unknown_pair_requires_full_predecessor_and_freshness(self):
        self.ordered_pair('unknown')
    def test_ordered_reveal_pair_requires_full_predecessor_and_freshness(self):
        self.ordered_pair('reveal')
    def test_joint_writer_input_does_not_require_previous_local_analysis(self):
        self.fixture();packet=joint.prepare(self.project,'arrival',experimental=True)
        card=joint.authoring_input(self.project,packet,experimental=True)
        self.assertNotIn('analysis',card)
        self.assertEqual(card['source_sha256'],packet['source_sha256'])
        self.assertEqual(card['task'],'joint_local_analysis_and_screenplay')
        self.assertIn('guidance',card)
    def test_reviewed_macro_guidance_reaches_writer_before_local_analysis(self):
        self.fixture();p=self.project
        note=self.ref('macro-note.json',dict(chapter_id='arrival',source_sha256=sha256(p.source(p.chapter('arrival'))[0]),summary='A bounded fictional scene.',uncertainties=[]))
        brief=dict(version='artistic-brief/1',project_id=p.id,revision=1,author='synthetic-macro-director',inputs=[note],
            macro=dict(artistic_thesis='UNSHARED_MACRO_THESIS',narrative_arc='A broad movement.',principal_arcs=[],uncertainties=[]),
            writer_baseline=[dict(id='base',text='Maintain restrained literary clarity.')],guidance=[])
        brief['review']=dict(target_sha256=digest(brief),reviewer='synthetic-macro-QA',decision='approved',scope='Synthetic scope checked.',source_time='No reveal facts.',uncertainty='Unknowns remain unknown.')
        config=Project(self.config).data;config['artistic_brief']=self.ref('macro-brief.json',brief);write_json(self.config,config)
        p=Project(self.config);packet=joint.prepare(p,'arrival',experimental=True)
        card=joint.authoring_input(p,packet,experimental=True)
        self.assertEqual(card['guidance'][0]['text'],'Maintain restrained literary clarity.')
        self.assertNotIn('UNSHARED_MACRO_THESIS',json.dumps(card))
        self.assertNotIn('analysis',card)
    def test_cli_candidate_full_review_and_blind_handoff(self):
        response=self.fixture();packet=joint.prepare(self.project,'arrival',experimental=True)
        self.ref('packet.json',packet);self.ref('response-ref.json',response)
        def cli(operation,*args):
            out=io.StringIO()
            with contextlib.redirect_stdout(out):code=joint.main([operation,'--experimental','--project',str(self.config),*args])
            result=json.loads(out.getvalue());self.assertEqual(code,0,result);return result['result']
        card=cli('writer-input','--packet','packet.json');self.assertNotIn('analysis',card)
        candidate=cli('candidate','--packet','packet.json','--response','response-ref.json')
        self.ref('candidate.json',candidate);self.ref('verdict.json',self.review(candidate))
        blind=cli('review-input','--candidate','candidate.json');self.assertNotIn('arm',blind)
        reviewed=cli('review','--candidate','candidate.json','--review','verdict.json')
        self.assertTrue(reviewed['all_accepted']);self.assertFalse(reviewed['production_enabled'])
    def test_voice_binding_is_exact_source_time_and_not_a_global_cast_dump(self):
        response=self.fixture('dialogue');p=self.project;original=p.voices
        class LocalOnly:
            def get(self,name):
                if name not in {'narrator','keeper'}:raise AssertionError('future/global cast lookup')
                return original.get(name)
            def items(self):raise AssertionError('must not enumerate cast')
        p.voices=LocalOnly()
        # Branch test only: synthetic native approval stub, never an actual receipt.
        with patch('preproduction.approved_bible',return_value=({},'a'*64)):
            packet=joint.prepare(p,'arrival',experimental=True)
            self.assertEqual(set(packet['approved_voices']),{'narrator'})
            c=joint.candidate(p,packet,response,experimental=True)
            self.assertEqual(c['segments'][1]['approved_voice_id'],original['keeper']['id'])
            self.assertIn('research_protocol_not_approved_for_production',c['production_holds'])

    def test_python_does_not_guess_unassigned_ordinary_narration(self):
        response=self.fixture();value=joint.read(self.project,response)
        value['analysis']['beats'][0]['spans'].pop(0)
        response=self.ref('missing-narrative-decision.json',value)
        packet=joint.prepare(self.project,'arrival',experimental=True)
        with self.assertRaisesRegex(ValueError,'explicitly supply mode'):
            joint.candidate(self.project,packet,response,experimental=True)

    def test_failed_or_unknown_arm_stays_in_measurement_denominator_without_candidate(self):
        self.fixture();packet=joint.prepare(self.project,'arrival',experimental=True)
        attempt=dict(stage='joint',state='unknown',dispatched=None,elapsed_ms=10,input_bytes=25,repair=False,
            usage=dict(input_tokens=None,output_tokens=None,reasoning_tokens=None),receipt=None)
        trace=self.ref('unknown-traces.json',dict(packet_sha256=digest(packet),current=dict(candidate=None,outcome='structural_hold',attempts=[attempt]),joint=dict(candidate=None,outcome='unknown',attempts=[attempt])))
        report=joint.measurements(self.project,trace,packet=packet)
        self.assertEqual(report['arms']['current']['attempts'],1)
        self.assertEqual(report['arms']['joint']['unknown_dispatch_attempts'],1)
        self.assertFalse(report['arms']['joint']['candidate_verified'])

    def test_writer_cards_include_executable_json_contract_and_no_invented_thread_ids(self):
        from jsonschema import Draft202012Validator
        response=self.fixture('dialogue');packet=joint.prepare(self.project,'arrival',experimental=True)
        card=joint.authoring_input(self.project,packet,experimental=True)
        payload=joint.read(self.project,response)
        Draft202012Validator(card['output_schema']).validate({k:payload[k] for k in ('analysis','screenplay')})
        self.assertEqual(card['chapter_id'],'arrival')
        self.assertEqual(card['source_line_lengths'][1],len('“Wait here.”'))
        self.assertIn('JSON only',card['instructions'])

    def test_independent_verdict_requires_exact_source_evidence_not_bare_approval(self):
        response=self.fixture('dialogue');packet=joint.prepare(self.project,'arrival',experimental=True)
        c=joint.candidate(self.project,packet,response,experimental=True)
        for kind in ('missing','wrong_quote','other_line'):
            review=self.review(c);key='script.'+c['segments'][1]['id'];row=review['decisions'][key]
            if kind=='missing':row.pop('evidence')
            elif kind=='wrong_quote':row['evidence'][0]['quote']='fabricated'
            else:row['evidence']=[dict(chapter_id='arrival',line=1,quote=packet['source_text'].splitlines()[0])]
            with self.subTest(kind=kind),self.assertRaises(ValueError):joint.full_review(self.project,c,review,experimental=True)
    def test_honest_unknown_mode_stays_critical_and_nonproduction(self):
        response=self.fixture('unknown');value=joint.read(self.project,response)
        value['analysis']['beats'][0]['scene']['roles'][0]['mode']='unknown'
        value['analysis']['beats'][0]['spans'][1]['mode']='unknown'
        value['screenplay'][1]['mode']='unknown'
        response=self.ref('unknown-mode.json',value)
        packet=joint.prepare(self.project,'arrival',experimental=True)
        c=joint.candidate(self.project,packet,response,experimental=True)
        self.assertIn('unresolved_vocalization:'+c['segments'][1]['id'],c['production_holds'])
        self.assertTrue(c['targets']['script.'+c['segments'][1]['id']])
        reviewed=joint.full_review(self.project,c,self.review(c),experimental=True)
        self.assertFalse(reviewed['production_enabled']);self.assertFalse(reviewed['selective_acceptance_enabled'])
