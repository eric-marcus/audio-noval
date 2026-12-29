"""Independently reviewed synthetic audition attribution outside the lexical selector."""
import copy
import unittest
from unittest.mock import patch
import test_casting_materials as fixtures
from pipeline_contract import Project,read_json,write_json,sha256
from preproduction import file_ref,sources
from execution_control import digest


class ReviewedCasting(unittest.TestCase):
    setUp=fixtures.CastingMaterials.setUp
    manual_project=fixtures.CastingMaterials.manual_project
    fixture=fixtures.CastingMaterials.fixture
    install=fixtures.CastingMaterials.install
    macro=fixtures.CastingMaterials.macro
    cli=fixtures.CastingMaterials.cli
    setup_group=fixtures.CastingMaterials.setup_group
    save=fixtures.CastingMaterials.save
    run_args=fixtures.CastingMaterials.run_args
    restrict=fixtures.CastingMaterials.restrict
    chinese=fixtures.CastingMaterials.chinese

    def reviewed(self):
        doc=self.chinese()
        line='沈砚接过灯，停了片刻才开口：“先关上门。”'
        (self.root/'sources/arrival.txt').write_text('院子里静了下来。\n'+line+'\n')
        p=Project(self.config)
        note=dict(sources=[dict(chapter_id=c['id'],source_sha256=sha256(p.source(c)[0])) for c in p.data['chapters']],summary='Synthetic source-grounded audition scene.',uncertainties=[])
        write_json(self.root/'note.json',note)
        self.body['inputs']=[file_ref(p,self.root/'note.json')];self.install();p=Project(self.config)
        doc['sources']=sources(p,p.data['chapters']);doc['artistic_brief']=p.data['artistic_brief']
        ref=dict(chapter_id='arrival',start_line=2,end_line=2,quote=line)
        doc['roles']['沈砚']['evidence']=[ref]
        doc['roles']['沈砚']['audition_trials']=[dict(emotion=e,text='先关上门。',source=ref,kind='dialogue',
            attribution=dict(speaker='沈砚',status='confirmed',reason='The named subject takes the lamp and explicitly begins speaking before this quote.',evidence=[ref])) for e in ('neutral','tense')]
        self.save(doc)
        return doc

    def test_reviewed_material_admitted_with_exact_provenance(self):
        doc=self.reviewed()
        self.cli('build-bible','--macro-input','macro.json','--force')
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('no provider')),patch('gemini_audio.evaluate_casting',side_effect=AssertionError('no provider')):
            result=self.cli('casting-auto',*self.run_args())
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        trials=plan['roles']['沈砚']['trials']
        self.assertEqual([t['text'] for t in trials],['先关上门。']*2)
        self.assertEqual(trials[0]['attribution'],doc['roles']['沈砚']['audition_trials'][0]['attribution'])
        self.assertTrue(plan['roles']['沈砚']['compiled'])
        self.assertEqual(trials[0]['source_span']['line'],2)
        source=Project(self.config).source(Project(self.config).chapter('arrival'))[1].splitlines()[1]
        span=trials[0]['source_span'];self.assertEqual(source[span['start']:span['end']],'先关上门。')
        from autonomous_casting import candidates_prompt
        self.assertIn('先关上门。',candidates_prompt(plan,'沈砚',[]))

    def test_unreviewed_ambiguous_catalog_override_holds(self):
        self.chinese(insufficient=True)
        catalog=read_json(self.catalog)
        ref=dict(chapter_id='arrival',start_line=2,end_line=2,quote='沈砚看着顾宁。“先关上门。”')
        catalog['roles']['沈砚']['trials']=[dict(emotion=e,text='先关上门。',source=ref) for e in ('neutral','tense')]
        write_json(self.catalog,catalog)
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('no provider')),patch('gemini_audio.evaluate_casting',side_effect=AssertionError('no provider')):
            held=self.cli('casting-auto',*self.run_args(),status=1)
        self.assertIn('independently reviewed audition_trials',str(held['errors']))

    def test_catalog_can_repeat_exact_reviewed_selection_but_cannot_change_it(self):
        doc=self.reviewed();self.cli('build-bible','--macro-input','macro.json','--force')
        from reviewed_casting import catalog_projection
        catalog=read_json(self.catalog);catalog['roles']['沈砚']['trials']=catalog_projection(doc['roles']['沈砚']['audition_trials'])
        write_json(self.catalog,catalog)
        preview=self.cli('casting-auto',*self.run_args())
        catalog['roles']['沈砚']['trials'][1]['emotion']='urgent';write_json(self.catalog,catalog)
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('no provider')):
            self.cli('casting-auto',*self.run_args(),'--approved-sha256',preview['metrics']['plan_sha256'],status=1)

    def test_materials_require_real_independent_current_review(self):
        doc=self.reviewed()
        for field,value in (('decision','rejected'),('reviewer',doc['author']),('target_sha256','0'*64)):
            bad=copy.deepcopy(doc);bad['review'][field]=value;write_json(self.root/'macro.json',bad)
            self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        bad=copy.deepcopy(doc);bad['roles']['沈砚']['audition_trials'][1]['emotion']='urgent'
        write_json(self.root/'macro.json',bad)
        self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)

    def test_invalid_attribution_bounds_modes_and_future_proof_hold(self):
        doc=self.reviewed()
        mutations=[
            lambda t:t['attribution'].update(status='uncertain'),
            lambda t:t['attribution'].update(speaker='顾宁'),
            lambda t:t['attribution'].update(evidence=[]),
            lambda t:t['attribution'].update(reason=' '),
            lambda t:t.update(kind='inner'),
            lambda t:t.update(text='不存在的台词'),
            lambda t:t['attribution'].update(evidence=[dict(chapter_id='loss',start_line=1,end_line=1,quote='灯光亮了。')]),
            lambda t:t['source'].update(quote='伪造证据'),
        ]
        for mutate in mutations:
            bad=copy.deepcopy(doc);mutate(bad['roles']['沈砚']['audition_trials'][0]);self.save(bad)
            self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        bad=copy.deepcopy(doc)
        bad['roles']['沈砚']['evidence'][0]['quote']='沈砚接过灯'
        self.save(bad);self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)

    def test_distinct_roles_cannot_claim_same_spoken_source_span(self):
        doc=self.reviewed()
        doc['roles']['顾宁']['evidence']=copy.deepcopy(doc['roles']['沈砚']['evidence'])
        doc['roles']['顾宁']['audition_trials']=copy.deepcopy(doc['roles']['沈砚']['audition_trials'])
        for trial in doc['roles']['顾宁']['audition_trials']:trial['attribution']['speaker']='顾宁'
        self.save(doc)
        held=self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        self.assertIn('conflicting role attribution',str(held['errors']))

    def test_source_rehearsal_is_explicitly_narration_and_never_quoted_dialogue(self):
        doc=self.reviewed();original=copy.deepcopy(doc)
        ref=dict(chapter_id='arrival',start_line=1,end_line=1,quote='院子里静了下来。')
        doc['roles']['沈砚']['evidence'].append(ref)
        for trial in doc['roles']['沈砚']['audition_trials']:
            trial.update(kind='role_rehearsal',text='院子里静了下来。',source=ref)
            trial['attribution'].update(speaker='narrator',evidence=[ref],reason='This is source narration used only as an explicitly labeled actor rehearsal.')
        self.save(doc);self.cli('build-bible','--macro-input','macro.json','--force')
        result=self.cli('casting-auto',*self.run_args())
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        self.assertEqual(plan['roles']['沈砚']['trials'][0]['kind'],'role_rehearsal')
        bad=original
        for trial in bad['roles']['沈砚']['audition_trials']:
            trial['kind']='role_rehearsal';trial['attribution']['speaker']='narrator'
        self.save(bad);self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)

    def test_execution_admission_binds_reviewed_material_and_later_edits_hold(self):
        doc=self.reviewed();self.cli('build-bible','--macro-input','macro.json','--force')
        result=self.cli('casting-auto',*self.run_args())
        def admitted(project,ref,plan):
            self.assertEqual(plan['roles']['沈砚']['trials'][0]['attribution']['speaker'],'沈砚')
            return dict(complete=False,selected={},unresolved={'fixture':'no provider permitted'},decisions={})
        with patch('autonomous_casting.execute_plan',side_effect=admitted) as execute,patch('autonomous_casting.Ledger') as ledger,patch('fish_audiobook.synthesize',side_effect=AssertionError('no provider')):
            ledger.return_value.usage.return_value={}
            self.cli('casting-auto',*self.run_args(),'--approved-sha256',result['metrics']['plan_sha256'],status=3)
            execute.assert_called_once()
        doc['roles']['沈砚']['audition_trials'][0]['attribution']['reason']='Changed after preview'
        self.save(doc)
        with patch('autonomous_casting.execute_plan',side_effect=AssertionError('no dispatch')):
            self.cli('casting-auto',*self.run_args(),'--approved-sha256',result['metrics']['plan_sha256'],status=1)

    def test_reviewed_override_cannot_contradict_another_explicit_source_speaker(self):
        doc=self.chinese()
        ref=copy.deepcopy(doc['roles']['沈砚']['evidence'][0])
        doc['roles']['顾宁']['evidence'].append(ref)
        doc['roles']['顾宁']['audition_trials']=[dict(emotion=e,text='先关上门。',source=ref,kind='dialogue',
            attribution=dict(speaker='顾宁',status='confirmed',reason='Synthetic deliberately conflicting nomination',evidence=[ref])) for e in ('neutral','tense')]
        self.save(doc)
        result=self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        self.assertIn('different explicit named source speaker',str(result['errors']))

    def test_repeated_text_requires_a_unique_exact_position(self):
        from reviewed_casting import location
        self.reviewed()
        path=self.root/'sources/repeated.txt';path.write_text('沈砚说：“好。好。”')
        data=read_json(self.config);data['chapters'].append(dict(id='repeated',title='Synthetic repeated words',source='sources/repeated.txt'));write_json(self.config,data)
        p=Project(self.config)
        ref=dict(chapter_id='repeated',start_line=1,end_line=1,quote='沈砚说：“好。好。”')
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            location(p,ref,'好。')
        ref['quote']='沈砚说：“好。'
        at=location(p,ref,'好。')
        self.assertEqual(at['column'],5)

    def test_reviewed_pronoun_attribution_uses_prior_source_without_name_on_trial_line(self):
        doc=self.reviewed()
        named=dict(chapter_id='arrival',start_line=2,end_line=2,quote='沈砚接过灯。')
        spoken=dict(chapter_id='arrival',start_line=3,end_line=3,quote='他停了片刻，才轻轻开口：“先关上门。”')
        (self.root/'sources/arrival.txt').write_text('院子里静了下来。\n'+named['quote']+'\n'+spoken['quote']+'\n')
        p=Project(self.config)
        write_json(self.root/'note.json',dict(sources=[dict(chapter_id=c['id'],source_sha256=sha256(p.source(c)[0])) for c in p.data['chapters']],summary='A synthetic explicitly established actor speaks on the next line.',uncertainties=[]))
        self.body['inputs']=[file_ref(p,self.root/'note.json')];self.install();p=Project(self.config)
        doc['sources']=sources(p,p.data['chapters']);doc['artistic_brief']=p.data['artistic_brief']
        doc['roles']['沈砚']['evidence']=[named,spoken]
        for trial in doc['roles']['沈砚']['audition_trials']:
            trial['source']=spoken
            trial['attribution'].update(evidence=[named,spoken],reason='The sole named subject takes the lamp on the preceding line and continues as he on this line; no intervening actor.')
        self.save(doc);self.cli('build-bible','--macro-input','macro.json','--force')
        result=self.cli('casting-auto',*self.run_args())
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        trial=plan['roles']['沈砚']['trials'][0]
        self.assertNotIn('沈砚',spoken['quote'])
        self.assertEqual(trial['source_span']['line'],3)
        self.assertEqual(trial['attribution']['speaker'],'沈砚')
