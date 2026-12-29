"""Synthetic native macro casting groups retain separate roles and auditory gates."""
import copy
import unittest
from unittest.mock import patch
import test_macro_bible as macro_tests
import test_autonomous_casting as auto_tests
import test_casting_voice_groups as group_tests
from pipeline_contract import Project, read_json, write_json
from preproduction import file_ref, sources
from execution_control import digest
import fish_audiobook
import gemini_audio


class MacroVoiceGroups(unittest.TestCase):
    setUp=macro_tests.MacroBibleTests.setUp
    manual_project=macro_tests.MacroBibleTests.manual_project
    fixture=macro_tests.MacroBibleTests.fixture
    install=macro_tests.MacroBibleTests.install
    macro=macro_tests.MacroBibleTests.macro
    cli=macro_tests.MacroBibleTests.cli
    run_args=auto_tests.AutonomousCastingTests.run_args
    restrict=auto_tests.AutonomousCastingTests.restrict
    reviewer_fixture=auto_tests.AutonomousCastingTests.reviewer_fixture
    synth=group_tests.VoiceGroups.synth
    fixed_synth=auto_tests.AutonomousCastingTests.synth_fixture

    def setup_group(self,grouped=True,shared=True,core=True):
        (self.root/'sources/loss.txt').write_text('The traveler waited.\n"I remember," the traveler said.\n')
        p,doc=self.macro()
        for name,key in (('keeper','arrival'),('traveler','loss')):
            quote=p.source(p.chapter(key))[1].splitlines()[1]
            doc['roles'][name]['evidence']=[dict(chapter_id=key,start_line=2,end_line=2,quote=quote)]
        if not core:doc['core_roles']=['narrator']
        if grouped:
            # IDs bind the exact role and already source-validated casting excerpt.
            evidence=[digest(['macro-casting-evidence/1',name,ref])[:20]
                      for name in ('keeper','traveler') for ref in doc['roles'][name]['evidence']]
            doc['casting_voice_groups']=[dict(roles=['keeper','traveler'],reason='Separate source-time roles may share a base actor; distinct performance required',evidence=evidence)]
        self.save(doc)
        self.cli('build-bible','--macro-input','macro.json')
        self.voice_ids=['fish-narration','fish-alpha','fish-bravo','fish-charlie']
        self.catalog=self.root/'catalog.json';self.evidence=self.root/'provider.json'
        write_json(self.evidence,{'items':[dict(_id=v,state='trained',title=v,description='Clear voice') for v in self.voice_ids]})
        write_json(self.catalog,dict(schema_version='1.0',method='api-recommended',note='Synthetic provider metadata',
            voices=[dict(id=v,title=v,description='Clear voice',evidence=file_ref(p,self.evidence)) for v in self.voice_ids]))
        self.restrict()
        cat=read_json(self.catalog)
        if shared:cat['roles']['traveler']['candidates']=['fish-bravo']
        if not core:
            for name in ('keeper','traveler'):cat['roles'][name]['tier']='supporting'
        write_json(self.catalog,cat)
        return doc

    def save(self,doc):
        doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
        write_json(self.root/'macro.json',doc)

    def run_cast(self,status=0,reviewer=None,synth=None):
        preview=self.cli('casting-auto',*self.run_args())
        plan=read_json(self.root/preview['artifacts']['casting_plan'])
        with patch.object(fish_audiobook,'api_key',return_value='fixture'),patch.object(fish_audiobook,'synthesize',side_effect=synth or self.synth),patch.object(gemini_audio,'evaluate_casting',side_effect=reviewer or self.reviewer_fixture):
            result=self.cli('casting-auto',*self.run_args(),'--approved-sha256',preview['metrics']['plan_sha256'],status=status)
        return result,plan

    def test_native_macro_group_locks_one_actor_as_two_roles(self):
        doc=self.setup_group()
        result,plan=self.run_cast()
        self.assertEqual(plan['casting_voice_groups'],doc['casting_voice_groups'])
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        left,right=[decision['selected'][n] for n in ('keeper','traveler')]
        self.assertEqual(left['voice'],right['voice'])
        self.assertNotEqual(left['take'],right['take'])
        self.assertNotEqual(left['score'],right['score'])
        pair=[r for d in decision['decisions'].values() for r in d['pair_checks'] if r.get('criterion')=='approved shared-actor performance']
        self.assertEqual(len(pair),1)
        approval=result['artifacts']['casting_approval']
        self.assertEqual(read_json(self.root/approval)['aliases'],{})
        with patch.object(fish_audiobook,'synthesize',side_effect=AssertionError('no provider')),patch.object(gemini_audio,'evaluate_casting',side_effect=AssertionError('no provider')):
            tampered=read_json(self.root/approval)
            tampered['voices']['traveler']['id']='fish-alpha'
            write_json(self.root/'altered-approval.json',tampered)
            self.cli('approve-bible','--input','altered-approval.json',status=1)
            pair_path=self.root/pair[0]['score']['path'];pair_raw=pair_path.read_bytes()
            pair_path.write_bytes(pair_raw+b' ')
            self.cli('approve-bible','--input',approval,status=1)
            pair_path.write_bytes(pair_raw)
            self.cli('approve-bible','--input',approval)
        p=Project(self.config)
        self.assertEqual(p.voices['keeper']['id'],p.voices['traveler']['id'])
        self.assertEqual(p.aliases,{})
        self.cli('context','--chapter','arrival','--start-line','1','--end-line','1',status=1)
        # Casting permission does not expose the later role to an earlier writer.
        import test_reconcile
        original=self.book.body
        def body(chapter='arrival'):
            value=original(chapter)
            value['characters'][0]['evidence']=copy.deepcopy(doc['roles']['keeper']['evidence'])
            return value
        self.book.body=body
        ordered=test_reconcile.Ordered();ordered.book=self.book
        order=ordered.run_step('order','arrival',ordered.draft('arrival'))
        packet=ordered.run_step('review','arrival',dict(order=order,author='local-writer',action='unchanged'))
        ordered.run_step('accept','arrival',dict(packet=packet,review=ordered.approval(packet)))
        first=self.cli('context','--chapter','arrival','--start-line','1','--end-line','1')
        context=read_json(self.root/first['artifacts']['context'])
        self.assertEqual(context['speakers'],['narrator'])
        second=self.cli('context','--chapter','arrival','--start-line','2','--end-line','2')
        self.assertNotIn('traveler',read_json(self.root/second['artifacts']['context'])['speakers'])
        prompt=(self.root/second['artifacts']['prompt']).read_text()
        self.assertNotIn('casting_voice_groups',prompt)
        self.assertNotIn(doc['casting_voice_groups'][0]['reason'],prompt)

    def test_group_is_permission_not_requirement(self):
        self.setup_group(shared=False)
        result,plan=self.run_cast()
        decision=read_json(self.root/result['artifacts']['casting_decision'])
        self.assertNotEqual(decision['selected']['keeper']['voice'],decision['selected']['traveler']['voice'])

    def test_ungrouped_supporting_roles_still_cannot_reuse_actor(self):
        self.setup_group(grouped=False,core=False)
        result,plan=self.run_cast(status=3)
        self.assertNotIn('casting_voice_groups',plan)
        self.assertNotIn('casting_approval',result['artifacts'])

    def test_separate_scene_supporting_group_requires_audio_pair_pass(self):
        self.setup_group(core=False)
        def reject_pair(prompt,paths,**kwargs):
            answer=self.reviewer_fixture(prompt,paths,**kwargs)
            if 'Rate performance differentiation' in prompt:answer['answer']['distinctness']=1
            return answer
        result,plan=self.run_cast(status=3,reviewer=reject_pair)
        self.assertEqual(plan['co_scene_pairs'],[['keeper','traveler']])
        self.assertEqual(plan['all_co_scene_pairs'],[])
        self.assertNotIn('casting_approval',result['artifacts'])

    def test_individual_role_rejection_still_blocks_approval(self):
        self.setup_group()
        def reject_role(prompt,paths,**kwargs):
            return self.reviewer_fixture(prompt,paths,reject='"role": "traveler"' in prompt,**kwargs)
        result,_=self.run_cast(status=3,reviewer=reject_role)
        self.assertNotIn('casting_approval',result['artifacts'])

    def test_identical_audio_cannot_be_reused_as_two_role_auditions(self):
        self.setup_group()
        result,_=self.run_cast(status=3,synth=self.fixed_synth)
        self.assertNotIn('casting_approval',result['artifacts'])

    def test_group_input_requires_current_exact_disjoint_role_evidence(self):
        doc=self.setup_group()
        group=doc['casting_voice_groups'][0]
        mutations=[
            lambda d:d['casting_voice_groups'][0].update(roles=['keeper','absent']),
            lambda d:d['casting_voice_groups'][0].update(roles=['keeper','gatekeeper']),
            lambda d:d['casting_voice_groups'][0].update(roles=['keeper','narrator']),
            lambda d:d['casting_voice_groups'][0].update(roles=['keeper','keeper']),
            lambda d:d['casting_voice_groups'].append(copy.deepcopy(group)),
            lambda d:d['casting_voice_groups'][0].update(evidence=['0'*20]),
            lambda d:d['casting_voice_groups'][0].update(evidence=group['evidence'][:1]),
            lambda d:d['casting_voice_groups'][0].update(reason=''),
            lambda d:d['casting_voice_groups'][0].update(aliases={'traveler':'keeper'}),
            lambda d:d['casting_voice_groups'][0].update(same_person=True),
            lambda d:d['roles']['traveler']['evidence'][0].update(quote='unsupported source'),
        ]
        for mutate in mutations:
            bad=copy.deepcopy(doc);mutate(bad);self.save(bad)
            self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        bad=copy.deepcopy(doc);bad['casting_voice_groups'][0]['reason']='changed without independent re-review'
        write_json(self.root/'macro.json',bad)
        self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)

    def test_existing_plan_cannot_gain_permission_from_modified_macro_input(self):
        doc=self.setup_group(grouped=False)
        self.cli('casting-auto',*self.run_args())
        # Even changing only whitespace invalidates the active input reference.
        path=self.root/'macro.json';path.write_bytes(path.read_bytes()+b' ')
        with patch.object(fish_audiobook,'synthesize',side_effect=AssertionError('no provider')),patch.object(gemini_audio,'evaluate_casting',side_effect=AssertionError('no provider')):
            self.cli('casting-auto',*self.run_args(),status=1)
