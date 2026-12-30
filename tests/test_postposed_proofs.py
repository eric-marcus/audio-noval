"""Explicit adjacent attribution hypotheses, synthetic source and mock reviews only."""
import copy
import unittest
import test_postposed_speaker as fixture
import preproduction as prep
from director_synthesis import checked
from pipeline_contract import sha256


class PostposedProofTests(unittest.TestCase):
    setUp=fixture.PostposedSpeakerTests.setUp
    run_step=fixture.PostposedSpeakerTests.run_step
    body=fixture.PostposedSpeakerTests.body
    draft=fixture.PostposedSpeakerTests.draft
    approval=fixture.PostposedSpeakerTests.approval

    def fixture(self,kind):
        quote=['“先等等。”']
        tag='林舟低声说道，随后把灯放下。'
        speaker='林舟'
        if kind=='witnessed_speech':
            quote=['“先等等。”','“风太大。”','“明早再走。”']
            tag='陈云听着林舟说完这些话，点了点头。'
        if kind=='observed_caller':
            quote=['“站住！”'];speaker='戴帽旅人'
            tag='循声望去，只见戴帽旅人正张口喊话。'
        lines=[*quote,'',tag]
        body=self.body(lines)
        for row in [*body['beats'][0]['spans'],*body['beats'][0]['scene']['roles']]:row['speaker']=speaker
        char=body['characters'][0]
        char.update(name=speaker,evidence=[dict(chapter_id='arrival',start_line=len(lines),end_line=len(lines),quote=tag)])
        if kind=='observed_caller':char.update(identity_status='unknown',aliases=[],voice_profile='身份未知，不分配声音')
        raw=self.project.source(self.project.chapter('arrival'))[0]
        proof=dict(project_id=self.project.id,chapter_id='arrival',source_sha256=sha256(raw),speaker=speaker,
            identity_scope='source_local' if kind=='observed_caller' else 'known',kind=kind,attribution_line=len(lines),
            utterances=[dict(line=i,start=0,end=len(text),quote=text) for i,text in enumerate(quote,1)],
            evidence=[dict(chapter_id='arrival',start_line=i,end_line=i,quote=text) for i,text in enumerate(lines,1) if text])
        body['speaker_attributions']=[proof]
        return body,lines

    def review(self,ref):
        result=self.approval(ref)
        for key,target in checked(self.project,ref).get('attribution_targets',{}).items():
            for row in result['checks'][key]:
                row.update(actual_speaker=target['speaker'],speech_scope='actual',same_utterances=True,
                    utterances=target['utterances'],identity_advanced=False,competing_speakers=[],
                    identity_scope=target['identity_scope'],canonical_speaker=None if target['identity_scope']=='source_local' else target['speaker'],
                    rationale={k:'Synthetic independent reader checks the exact source relation and rejects unsupported interpretations'
                        for k in ('attribution','temporal','identity','uncertainty','alternatives','scope')})
        return result

    def accept_case(self,kind,tag_override=None):
        body,lines=self.fixture(kind)
        if tag_override:
            self.retag(body,lines,tag_override)
        source=self.draft(body)
        order=self.run_step('order','arrival',dict(draft=source,source_review=self.review(source)))
        packet=self.run_step('review','arrival',dict(order=order,author='editor',action='unchanged'))
        self.run_step('accept','arrival',dict(packet=packet,review=self.review(packet)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('arrival'))
        self.assertEqual(doc['beats'],body['beats'])
        self.assertEqual(self.project.source(self.project.chapter('arrival'))[1].splitlines(),lines)
        self.assertEqual(doc['speaker_attributions'],body['speaker_attributions'])
        from precast import chapter_skeleton
        if kind=='observed_caller':
            self.assertEqual(doc['characters'][0]['identity_status'],'unknown')
            with self.assertRaisesRegex(ValueError,'unknown speaker or mode'):chapter_skeleton(self.project,self.project.chapter('arrival'),None)
        else:chapter_skeleton(self.project,self.project.chapter('arrival'),None)

    def retag(self,body,lines,text):
        lines[-1]=text
        (self.book.root/'sources/arrival.txt').write_text('\n'.join(lines)+'\n')
        proof=body['speaker_attributions'][0]
        proof['source_sha256']=sha256(self.project.source(self.project.chapter('arrival'))[0])
        for ref in [*body['beats'][0]['evidence'],*body['characters'][0]['evidence'],*proof['evidence']]:
            if ref['start_line']==len(lines):ref['quote']=text

    def test_witness_can_name_owned_speech_without_a_said_verb(self):
        self.accept_case('witnessed_speech','陈云听完林舟的话，点了点头。')

    def test_caller_visual_observation_does_not_require_repeated_shout_word(self):
        self.accept_case('observed_caller','循声望去，只见戴帽旅人站在门旁。')

    def test_descriptive_subject_and_delivery_adverb(self):
        self.accept_case('named_tag','坐在车上的林舟费力地说道，随后放下手。')

    def test_reported_subject_prefix_is_not_a_simple_named_tag(self):
        body,lines=self.fixture('named_tag')
        self.retag(body,lines,'转述别人的林舟费力地说道，随后放下手。')
        key=self.run_step('source','arrival')['source_key']
        self.assertTrue(self.run_step('source','arrival',dict(source_key=key,author='writer',body=body),1))

    def test_named_tag_with_additional_clause(self):self.accept_case('named_tag')
    def test_witnessed_continuous_speech(self):self.accept_case('witnessed_speech')
    def test_observed_caller_keeps_unknown_identity_and_voice_hold(self):self.accept_case('observed_caller')

    def test_both_stages_need_exact_independent_semantic_adjudication(self):
        body,_=self.fixture('witnessed_speech');source=self.draft(body)
        for fault in ('missing','rejected','competing','reported','different','advanced','cut_span','cropped','canonical','rationale','same_author'):
            review=self.review(source);key=next(iter(checked(self.project,source)['attribution_targets']));row=review['checks'][key][0]
            if fault=='missing':review['checks'][key].pop()
            if fault=='rejected':row['decision']='reject'
            if fault=='competing':row['competing_speakers']=['陈云']
            if fault=='reported':row['speech_scope']='reported'
            if fault=='different':row['same_utterances']=False
            if fault=='advanced':row['identity_advanced']=True
            if fault=='cut_span':row['utterances']=[]
            if fault=='cropped':row['quote']='先等等'
            if fault=='canonical':row['canonical_speaker']='周云'
            if fault=='rationale':row['rationale'].pop('temporal')
            if fault=='same_author':review['reviewer']='writer'
            with self.subTest(fault=fault):self.assertTrue(self.run_step('order','arrival',dict(draft=source,source_review=review),1))
        order=self.run_step('order','arrival',dict(draft=source,source_review=self.review(source)))
        final=self.run_step('review','arrival',dict(order=order,author='editor',action='unchanged'))
        review=self.review(final);del review['checks'][next(iter(checked(self.project,final)['attribution_targets']))]
        self.assertTrue(self.run_step('accept','arrival',dict(packet=final,review=review),1))

    def test_legacy_free_text_is_not_attribution_evidence(self):
        from director_semantic_review import check_review
        key='postposed_proof[0]@1,3'
        with self.assertRaisesRegex(ValueError,'independent review'):
            check_review(dict(target='target',reviewer='other',decision='approved',checks={key:'approved'}),
                         'target','writer',[key],lines=['“等等。”','','林舟低声说道。'],legacy=True)

    def test_unproved_stale_delayed_competing_and_wrong_scope_stay_held(self):
        for fault in ('absent','stale','delayed','real_delay','competing','span','quote','scope','alias','pov','duplicate','unrelated'):
            body,lines=self.fixture('named_tag' if fault!='scope' else 'observed_caller')
            proof=body['speaker_attributions'][0]
            if fault=='absent':del body['speaker_attributions']
            if fault=='stale':proof['source_sha256']='f'*64
            if fault=='delayed':proof['kind']='witnessed_speech'  # The narrative is not a hearing attribution.
            if fault=='real_delay':
                proof['kind']='witnessed_speech';self.retag(body,lines,'多年后陈云才知道，自己当时听见林舟说了这些话。')
            if fault=='unrelated':self.retag(body,lines,'林舟把灯放下，陈云看着窗外。')
            if fault=='duplicate':body['speaker_attributions'].append(copy.deepcopy(proof))
            if fault=='competing':body['beats'][0]['spans'][0]['speaker']='unknown'
            if fault=='span':proof['utterances'][0]['end']-=1
            if fault=='quote':proof['evidence'][-1]['quote']='林舟'
            if fault=='scope':proof['identity_scope']='known'
            if fault=='alias':body['characters'][0]['name']='周云';body['characters'][0]['aliases']=['林舟']
            if fault=='pov':body['beats'][0]['scene']['pov']='林舟'
            with self.subTest(fault=fault):
                key=self.run_step('source','arrival')['source_key']
                self.assertTrue(self.run_step('source','arrival',dict(source_key=key,author='writer',body=body),1))
        body,_=self.fixture('observed_caller')
        doc=prep.wrap(self.project,'chapter','arrival',[self.project.chapter('arrival')],body)
        with self.assertRaisesRegex(ValueError,'staged independent review'):
            prep.validate_analysis(self.project,doc,'chapter','arrival',[self.project.chapter('arrival')],[],screen=False)
