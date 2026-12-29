"""Synthetic Chinese source material and no-provider casting admission."""
import copy
import unittest
from unittest.mock import patch
import test_macro_voice_groups as fixtures
from pipeline_contract import Project,read_json,write_json,sha256
from preproduction import sources,file_ref
from execution_control import digest
import fish_audiobook,gemini_audio


class CastingMaterials(unittest.TestCase):
    setUp=fixtures.MacroVoiceGroups.setUp
    manual_project=fixtures.MacroVoiceGroups.manual_project
    fixture=fixtures.MacroVoiceGroups.fixture
    install=fixtures.MacroVoiceGroups.install
    macro=fixtures.MacroVoiceGroups.macro
    cli=fixtures.MacroVoiceGroups.cli
    setup_group=fixtures.MacroVoiceGroups.setup_group
    save=fixtures.MacroVoiceGroups.save
    run_args=fixtures.MacroVoiceGroups.run_args
    restrict=fixtures.MacroVoiceGroups.restrict

    def chinese(self,insufficient=False):
        doc=self.setup_group(grouped=False)
        data=read_json(self.config);data['language']='zh';write_json(self.config,data)
        p=Project(self.config)
        text='院子里静了下来。\n沈砚说：“先关上门。外面风大，我们稍等一会儿。”\n'
        if insufficient:text='院子里静了下来。\n沈砚看着顾宁。“先关上门。”\n'
        (self.root/'sources/arrival.txt').write_text(text)
        (self.root/'sources/loss.txt').write_text('灯光亮了。\n顾宁答道：“灯已经找到了。我们现在可以进屋。”\n')
        p=Project(self.config)
        write_json(self.root/'note.json',dict(sources=[dict(chapter_id=c['id'],source_sha256=sha256(p.source(c)[0])) for c in p.data['chapters']],summary='A synthetic exchange at a courtyard.',uncertainties=[]))
        self.body['inputs']=[file_ref(p,self.root/'note.json')];self.body['guidance']=[];self.install();p=Project(self.config)
        doc['sources']=sources(p,p.data['chapters']);doc['artistic_brief']=p.data['artistic_brief']
        # Canonical roles are actual source names, not proximity-based aliases.
        doc['roles']['沈砚']=doc['roles'].pop('keeper');doc['roles']['顾宁']=doc['roles'].pop('traveler')
        doc['core_roles']=['narrator','沈砚','顾宁']
        doc['roles']['narrator']['evidence']=[dict(chapter_id='arrival',start_line=1,end_line=1,quote='院子里静了下来。')]
        doc['roles']['沈砚']['evidence']=[dict(chapter_id='arrival',start_line=2,end_line=2,quote='沈砚看着顾宁。“先关上门。”' if insufficient else '沈砚说：“先关上门。')]
        doc['roles']['顾宁']['evidence']=[dict(chapter_id='loss',start_line=2,end_line=2,quote='顾宁答道：“灯已经找到了。')]
        self.save(doc);self.cli('build-bible','--macro-input','macro.json','--force')
        cat=read_json(self.catalog);cat['roles']['沈砚']=cat['roles'].pop('keeper');cat['roles']['顾宁']=cat['roles'].pop('traveler');write_json(self.catalog,cat)
        return doc

    def test_partial_exact_named_dialogue_produces_trials(self):
        self.chinese()
        with patch.object(fish_audiobook,'synthesize',side_effect=AssertionError('no provider')),patch.object(gemini_audio,'evaluate_casting',side_effect=AssertionError('no provider')):
            result=self.cli('casting-auto',*self.run_args())
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        for role,wanted in (('沈砚','先关上门。'),('顾宁','灯已经找到了。')):
            self.assertGreater(len(plan['roles'][role]['trials']),0)
            self.assertTrue(plan['roles'][role]['compiled'].strip())
            self.assertTrue(all(t['kind']=='dialogue' and t['source_text']==wanted for t in plan['roles'][role]['trials']))

    def test_insufficient_attribution_holds_preview_before_calls(self):
        self.chinese(insufficient=True)
        with patch.object(fish_audiobook,'synthesize',side_effect=AssertionError('no provider')),patch.object(gemini_audio,'evaluate_casting',side_effect=AssertionError('no provider')):
            result=self.cli('casting-auto',*self.run_args(),status=3)
        self.assertIn('沈砚',result['metrics']['unresolved'])
        self.assertNotIn('casting_approval',result['artifacts'])

    def trials(self,line,quote=None,name='沈砚',start=1,end=1,number_lines=None):
        from autonomous_casting import trial_set
        lines=number_lines or [line]
        role=dict(profiles=['Clear voice'],evidence=[dict(chapter_id='c',start_line=start,end_line=end,quote=line if quote is None else quote)])
        return trial_set(name,role,{}, {'c':[]},{'c':lines},dict(hard={},preferences=[]),True)

    def test_long_direct_dialogue_uses_only_complete_source_sentences(self):
        line='沈砚说：“'+''.join('第'+str(i)+'盏灯已经点亮，我们继续检查。' for i in range(15))+'”'
        trials=self.trials(line)
        self.assertTrue(trials)
        for t in trials:
            self.assertEqual(t['kind'],'dialogue')
            self.assertIn(t['source_text'],line)
            self.assertLessEqual(len(t['text']),140)
            self.assertEqual(t['text'],t['source_text'])

    def test_multiline_partial_excerpt_cannot_select_outside_evidence(self):
        lines=['沈砚说：“第一句话。第二句话。”','顾宁说：“不同角色的话。”']
        quote='沈砚说：“第一句话。'
        trials=self.trials('',quote=quote,start=1,end=2,number_lines=lines)
        self.assertTrue(trials)
        self.assertTrue(all(t['source_text']=='第一句话。' and t['source']['start_line']==1 for t in trials))

    def test_narrow_supported_speech_verbs_require_named_attribution(self):
        for verb in ('答道','低声道','輕聲說','沉声道','笑道'):
            with self.subTest(verb=verb):
                trials=self.trials('沈砚'+verb+'：“先把门关上。”')
                self.assertTrue(trials)
                self.assertTrue(all(t['kind']=='dialogue' for t in trials))
        for line in ('沈砚看着顾宁。“先关门。”','顾宁说：“沈砚，先关门。”','沈砚在场。他说：“先关门。”','他对沈砚道：“先关门。”','小沈砚说：“先关门。”'):
            self.assertEqual(self.trials(line),[])

    def test_partial_sentence_and_ambiguous_repeated_evidence_hold(self):
        self.assertEqual(self.trials('沈砚说：“先把门关上再点灯。”',quote='沈砚说：“先把门'),[])
        self.assertEqual(self.trials('沈砚说：“'+('一'*150)+'。”'),[])
        self.assertEqual(self.trials('沈砚说：“灯亮了。”\n沈砚说：“灯亮了。”',quote='灯亮了。',start=1,end=2,number_lines=['沈砚说：“灯亮了。”','沈砚说：“灯亮了。”']),[])

    def test_execution_admission_holds_entire_plan_before_ledger_or_provider(self):
        from autonomous_casting import execute_plan
        self.chinese(insufficient=True)
        preview=self.cli('casting-auto',*self.run_args(),status=3)
        plan=read_json(self.root/preview['artifacts']['casting_plan'])
        with patch('autonomous_casting.Ledger',side_effect=AssertionError('no ledger admission')),patch.object(fish_audiobook,'synthesize',side_effect=AssertionError('no provider')),patch.object(gemini_audio,'evaluate_casting',side_effect=AssertionError('no provider')):
            held=self.cli('casting-auto',*self.run_args(),'--approved-sha256',preview['metrics']['plan_sha256'],status=3)
            self.assertIn('沈砚',held['metrics']['unresolved'])
            with self.assertRaisesRegex(ValueError,'unresolved audition inputs'):
                execute_plan(Project(self.config),dict(path=preview['artifacts']['casting_plan'],sha256=preview['metrics']['plan_sha256']),plan)

    def test_valid_plan_reaches_mock_execution_with_nonempty_source_bound_material(self):
        self.chinese()
        preview=self.cli('casting-auto',*self.run_args())
        def admitted(project,ref,plan):
            self.assertTrue(all(r['trials'] and r['compiled'].strip() and all(t['text'].strip() for t in r['trials']) for r in plan['roles'].values()))
            return dict(complete=False,selected={},unresolved={'fixture':'stop before any audio work'},decisions={})
        with patch('autonomous_casting.execute_plan',side_effect=admitted) as execute,patch('autonomous_casting.Ledger') as ledger,patch.object(fish_audiobook,'synthesize',side_effect=AssertionError('no provider')),patch.object(gemini_audio,'evaluate_casting',side_effect=AssertionError('no provider')):
            ledger.return_value.usage.return_value={}
            self.cli('casting-auto',*self.run_args(),'--approved-sha256',preview['metrics']['plan_sha256'],status=3)
            execute.assert_called_once()

    def test_direct_admission_rejects_empty_compilation_and_candidates(self):
        from autonomous_casting import execute_plan
        valid=dict(trials=[dict(text='Actual source')],compiled='Actual source',candidates=['fixture'])
        for change in (dict(compiled=' '),dict(candidates=[]),dict(trials=[dict(text=' ')])):
            role=dict(valid,**change)
            with patch('autonomous_casting.Ledger',side_effect=AssertionError('no ledger admission')):
                with self.assertRaisesRegex(ValueError,'unresolved audition inputs'):
                    execute_plan(None,{},dict(roles={'synthetic-role':role}))
