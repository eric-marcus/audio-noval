"""Fictional role criteria: polarity is not an acoustic verdict."""
import unittest
from unittest.mock import patch
from autonomous_casting import sound_profile, candidate_quality
import test_casting_demographics as fixtures
from pipeline_contract import read_json


class TraitPolarityTests(unittest.TestCase):
    def profile(self,*texts):
        return sound_profile('narrator',dict(profiles=list(texts),evidence=[dict(quote='Synthetic source evidence')]))

    def test_negative_breathing_policy_is_not_required_airy_timbre(self):
        for text in ('不追求零呼吸或人工削弱所有气声','自然换气，不打断叙述。',
                     '不要求气声','不强求气声','不用气声','不应过分强调气声','不需要所有声音都带有气声','避免把声音处理成气声',
                     '并非要求气声','不排斥少量气声','不必人为消除所有气声','保留自然换气声，不打断叙述','允许自然呼气声','不要放大叹气声',
                     'Not seeking zero breath or artificially suppressing every airy voice',
                     'Do not require a breathy voice','No need to enforce an airy voice','not a breathy voice','without a breathy tone'):
            with self.subTest(text=text):
                p=self.profile(text)
                self.assertNotIn('voice_breathy',p['hard'])
                self.assertNotIn('voice_breathy',p['basis'])
                self.assertIn(text,p['preferences'])

    def test_affirmative_traits_and_their_actual_hearing_gate_remain(self):
        for text in ('嗓音具有气声，明确要求轻柔空气感。','必须使用气声嗓音','Required breathy voice','嗓音清澈，必须带有气声'):
            with self.subTest(text=text):self.assertIn('voice_breathy',self.profile(text)['hard'])
        for key,text in dict(clarity='清澈',childlike='童真',aged='苍老',resonant='浑厚',rough='沙哑',low='低音域',high='高音域',breathy='气声',frail='声音虚弱').items():
            with self.subTest(trait=key):self.assertIn('voice_'+key,self.profile(text)['hard'])
        p=self.profile('嗓音具有气声。')
        rating=dict(identity='pass',fit=5,range=5,clarity=5,naturalness=5,consistency=5,
                    hard={key:dict(verdict='conflict') for key in p['hard']})
        self.assertIsNone(candidate_quality(rating))

    def test_contrast_does_not_erase_separate_required_traits(self):
        for text in ('不是气声，而是浑厚','不要气声，但必须浑厚','浑厚而非气声',
                     'Not a breathy voice but a resonant voice','不夸张的浑厚嗓音','不沙哑的浑厚嗓音','必须浑厚并不要求气声'):
            with self.subTest(text=text):
                p=self.profile(text)
                self.assertIn('voice_resonant',p['hard'])
                self.assertNotIn('voice_breathy',p['hard'])
        p=self.profile('不追求零呼吸或人工削弱所有气声','必须气声嗓音')
        self.assertIn('voice_breathy',p['hard'])
        self.assertEqual(p['basis']['voice_breathy']['analysis_profiles'],['必须气声嗓音'])
        p=self.profile('必须气声，但不必沙哑')
        self.assertIn('voice_breathy',p['hard']);self.assertNotIn('voice_rough',p['hard'])

    def test_ambiguous_optional_or_unconfirmed_texture_is_not_hard(self):
        for text in ('气声是否需要尚待确认','气声不是声音的必需特质','可能需要气声','气声并非硬性要求',
                     '气声或浑厚均可','可以有少量气声','气声可有可无','并非不要气声',
                     'breathy voice is optional','may require an airy voice','prefer a breathy tone',
                     'breathy voice is not required'):
            with self.subTest(text=text):self.assertNotIn('voice_breathy',self.profile(text)['hard'])


class NativeTraitPolarityTests(unittest.TestCase):
    setUp=fixtures.NativeDemographics.setUp
    manual_project=fixtures.NativeDemographics.manual_project
    fixture=fixtures.NativeDemographics.fixture
    install=fixtures.NativeDemographics.install
    macro=fixtures.NativeDemographics.macro
    cli=fixtures.NativeDemographics.cli
    setup_group=fixtures.NativeDemographics.setup_group
    save=fixtures.NativeDemographics.save
    run_args=fixtures.NativeDemographics.run_args
    restrict=fixtures.NativeDemographics.restrict
    prepare=fixtures.NativeDemographics.prepare

    def test_native_preview_does_not_turn_negative_policy_into_hard_trait(self):
        self.prepare('成年男性，嗓音浑厚；不追求零呼吸或人工削弱所有气声')
        with patch('fish_audiobook.synthesize',side_effect=AssertionError('no provider')),patch('autonomous_casting.execute_plan',side_effect=AssertionError('no dispatch')):
            result=self.cli('casting-auto',*self.run_args())
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        profile=plan['roles']['keeper']['profile']
        self.assertNotIn('voice_breathy',profile['hard'])
        self.assertEqual(profile['hard']['sex'],'male')
        self.assertIn('voice_resonant',profile['hard'])
        self.assertIn('voice_resonant',profile['basis'])
        self.assertFalse(list((self.root/'artifacts').rglob('*.wav')))
