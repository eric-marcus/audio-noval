"""Demographic assertions, stylistic preferences and unknown source data stay distinct."""
import unittest
from unittest.mock import patch
from autonomous_casting import sound_profile,eligible_ids
import test_macro_voice_groups as fixtures
from pipeline_contract import Project,read_json,write_json
from preproduction import file_ref


class Demographics(unittest.TestCase):
    def profile(self,text,name='role'):
        return sound_profile(name,dict(profiles=[text],evidence=[dict(quote='Synthetic source reference')]))

    def test_negated_and_stylistic_age_is_not_a_hard_demographic(self):
        cases=['年龄待证，不因昵称选童声；朴实、直率',
               '孩童口吻；生理年龄和声龄不明；不要演成婴儿声音',
               'Age unknown; do not choose a child voice because of the nickname',
               'Child-like delivery; biological age uncertain',
               '孩童般的语气','child voice style','not necessarily a child voice',
               '不应仅凭名字选择儿童声音','少女感，不代表年龄','A woman-like tone; age unknown','Age unclear; childlike delivery','may be an adult voice','uncertain adult voice','不确定是否成年声线']
        for text in cases:
            with self.subTest(text=text):
                profile=self.profile(text)
                self.assertNotIn('age',profile['hard'])
                self.assertIn('age',profile['unknown'])

    def test_explicit_requirements_still_reject_real_metadata_conflicts(self):
        for text in ('Adult woman, calm and deliberate','成年女性，平稳清晰'):
            profile=self.profile(text)
            self.assertEqual(profile['hard']['age'],'adult')
            self.assertEqual(profile['hard']['sex'],'female')
            voices={'male':dict(title='Adult man',description='Adult male voice'),
                    'female':dict(title='Adult woman',description='Adult female voice'),
                    'child':dict(title='Child girl',description='little girl'),
                    'unknown':dict(title='clear voice',description='Unknown age and gender')}
            self.assertEqual(set(eligible_ids(profile,voices)),{'female','unknown'})

    def test_missing_gender_is_data_gap_and_name_does_not_supply_it(self):
        voices={'male':dict(title='Male voice',description='Adult man'),
                'female':dict(title='Female voice',description='Adult woman')}
        for name in ('小妹妹','老先生','girl','boy'):
            profile=self.profile('Clear, direct phrasing; demographics unknown',name)
            self.assertNotIn('sex',profile['hard'])
            self.assertEqual(set(eligible_ids(profile,voices)),set(voices))

    def test_provider_style_does_not_fabricate_a_conflicting_age(self):
        profile=self.profile('Teenage female voice')
        voices={'style':dict(title='Female voice',description='Child voice style; actual age unknown'),
                'conflict':dict(title='Adult woman',description='Adult female voice')}
        self.assertEqual(set(eligible_ids(profile,voices)),{'style'})

    def test_negation_scope_preserves_other_positive_dimensions(self):
        for text in ('成年男声，不要选童声','不是儿童，而是成年男性','Adult male voice; do not select a child voice'):
            with self.subTest(text=text):
                p=self.profile(text)
                self.assertEqual(p['hard']['age'],'adult')
                self.assertEqual(p['hard']['sex'],'male')
                self.assertEqual(p['basis']['age']['value'],'adult')

    def test_negated_conditional_or_stylistic_gender_remains_unknown(self):
        for text in ('性别未知，不因称谓选男声','Do not choose a female voice based on the name',
                     'a female voice if possible','女声般的语气','声音像女性','女声不代表性别','not necessarily a male voice','不要成年男声','not female or male','not a boy or girl','不是男性或女性','昵称小女孩；年龄待证'):
            with self.subTest(text=text):
                p=self.profile(text)
                self.assertNotIn('sex',p['hard'])
                self.assertNotIn('sex',p['basis'])

    def test_negating_delivery_does_not_erase_explicit_demographics(self):
        for text in ('Not rushed adult female voice','不粗糙的成年女声','Not male but adult female voice','不是男声而是成年女声'):
            p=self.profile(text)
            self.assertEqual(p['hard'].get('age'),'adult',text)
            self.assertEqual(p['hard'].get('sex'),'female',text)

    def test_dimension_specific_uncertainty_does_not_erase_confirmed_gender(self):
        p=self.profile('年龄待证；明确男性声线')
        self.assertNotIn('age',p['hard'])
        self.assertEqual(p['hard']['sex'],'male')

    def test_conflicting_assertions_and_unsupported_demographics_stay_unknown(self):
        for text in ('adult and child','成年与少年音域均可','Male or female voice'):
            p=self.profile(text)
            dim='sex' if 'Male' in text else 'age'
            self.assertNotIn(dim,p['hard'])
        p=sound_profile('role',dict(profiles=['Adult woman'],evidence=[]))
        self.assertNotIn('age',p['hard']);self.assertNotIn('sex',p['hard'])


class NativeDemographics(unittest.TestCase):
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

    def prepare(self,profile):
        doc=self.setup_group(grouped=False)
        doc['roles']['keeper']['profiles']=[profile];self.save(doc)
        self.cli('build-bible','--macro-input','macro.json','--force')
        records=read_json(self.evidence)
        for row in records['items']:row['description']='Adult male voice'
        write_json(self.evidence,records)
        catalog=read_json(self.catalog)
        for voice in catalog['voices']:voice['evidence']=file_ref(Project(self.config),self.evidence)
        write_json(self.catalog,catalog)

    def test_native_preview_admits_candidate_when_age_is_explicitly_unknown(self):
        self.prepare('年龄待证，不因昵称选童声；朴实、直率')
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('no provider')):
            result=self.cli('casting-auto',*self.run_args())
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        self.assertNotIn('age',plan['roles']['keeper']['profile']['hard'])
        self.assertEqual(plan['roles']['keeper']['candidates'],['fish-bravo'])

    def test_native_explicit_contradiction_still_holds_before_any_call(self):
        self.prepare('成年女性；清晰')
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('no provider')),patch('autonomous_casting.execute_plan',side_effect=AssertionError('no dispatch')):
            result=self.cli('casting-auto',*self.run_args(),status=3)
        self.assertIn('keeper',result['metrics']['unresolved'])
