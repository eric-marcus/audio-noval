"""Observed local speaker is not a canonical identity or voice. Synthetic only."""
import unittest

import test_listener_proofs as fixtures
import preproduction as prep
from director_synthesis import checked
from pipeline_contract import Project, sha256


class ObservedSpeakerListenerTests(unittest.TestCase):
    setUp = fixtures.ListenerProofTests.setUp
    run_step = fixtures.ListenerProofTests.run_step
    ref = fixtures.ListenerProofTests.ref
    source = fixtures.ListenerProofTests.source
    approval = fixtures.ListenerProofTests.approval
    adjudication = fixtures.ListenerProofTests.adjudication
    interaction_review = fixtures.ListenerProofTests.interaction_review

    def fixture(self, kind='observed_speaker', *, contextual=False):
        self.lines = ['戴帽旅人与林青相对站着。', '戴帽旅人对林青说道：“林青，请过来。”', '后来旅人才自称周云。']
        if contextual: self.lines[1]='戴帽旅人看向林青，随即开口：“请过来。”'
        (self.book.root/'sources/arrival.txt').write_text('\n'.join(self.lines)+'\n')
        self.project = Project(self.book.config)
        body = self.book.body()
        base = body['characters'][0]
        body['characters'] = [dict(base,name='戴帽旅人',identity_status='unknown',aliases=[],as_of_line=1,
            evidence=[self.ref(1)],traits=[],knowledge=[],relationships=[],voice_profile='身份未明，不分配声音'),
            dict(base,name='林青',aliases=[],as_of_line=1,evidence=[self.ref(1)]),
            dict(base,name='周云',aliases=[],as_of_line=3,evidence=[self.ref(3)])]
        body['threads'] = []
        role = dict(line=2,speaker='戴帽旅人',to='林青',listener_status='confirmed',mode='dialogue',
            recipient_evidence=[self.ref(2)],want='请对方走近',obstacle='距离',surface='请过来',
            subtext='意图待审',knows='眼前所见',play='自然',avoid='不添后文')
        cut = self.lines[1].index('“')
        body['beats'][0].update(event='旅人招呼',evidence=[self.ref(n) for n in (1,2,3)],
            scene=dict(pov='narrator',distance='近',roles=[role]),spans=[
                dict(line=2,start=0,end=cut,speaker='narrator',mode='narration'),
                dict(line=2,start=cut,end=len(self.lines[1]),speaker='戴帽旅人',mode='dialogue')])
        proof = dict(project_id=self.project.id,chapter_id='arrival',source_sha256=sha256(self.project.source(self.project.chapter('arrival'))[0]),
            line=2,speaker='戴帽旅人',to='林青',kind=kind,referent='戴帽旅人',
            identity_evidence=[self.ref(1)],evidence=[self.ref(1),self.ref(2)])
        return body,proof

    def review(self,ref):
        review = self.interaction_review(ref)
        for key in checked(self.project,ref)['listener_targets']:
            for row in review['checks'][key]:
                row.update(speaker_scope='source_local',canonical_speaker=None,speaker_status='observed_identity_unknown',competing_speakers=[])
                row['rationale']['uncertainty']='Only the visible source-local traveler is attributed; canonical identity and voice remain unknown'
        return review

    def test_existing_kind_reproduces_stable_identity_hold(self):
        body,proof = self.fixture('referent')
        self.assertIn('stable known identities',self.source(body,[proof],status=1))
        # Literal direct address already works without an optional contextual proof.
        self.source(body,[])

    def test_native_two_stage_review_reload_and_voice_hold(self):
        body,proof = self.fixture()
        self.accept(body,proof)

    def test_contextual_direction_needs_proof_but_not_canonical_speaker(self):
        body,proof = self.fixture(contextual=True)
        self.assertIn('recipient lacks direct address',self.source(body,[],status=1))
        doc=prep.wrap(self.project,'chapter','arrival',[self.project.chapter('arrival')],body)
        doc['listener_proofs']=[proof]
        with self.assertRaisesRegex(ValueError,'accepted staged independent review'):
            prep.validate_analysis(self.project,doc,'chapter','arrival',[self.project.chapter('arrival')],[],screen=False)
        self.accept(body,proof)

    def accept(self,body,proof):
        source = self.source(body,[proof])
        order = self.run_step('order','arrival',dict(draft=source,source_review=self.review(source)))
        packet = self.run_step('review','arrival',dict(order=order,author='editor',action='unchanged'))
        self.run_step('accept','arrival',dict(packet=packet,review=self.review(packet)))
        doc,_ = prep.load_chapter(self.project,self.project.chapter('arrival'))
        self.assertEqual(doc['beats'],body['beats'])
        self.assertEqual(doc['characters'],body['characters'])
        self.assertEqual(doc['characters'][0]['identity_status'],'unknown')
        from precast import chapter_skeleton
        with self.assertRaisesRegex(ValueError,'unknown speaker or mode'):
            chapter_skeleton(self.project,self.project.chapter('arrival'),None)
        partial,_ = chapter_skeleton(self.project,self.project.chapter('arrival'),None,allow_unresolved=True)
        self.assertTrue(partial['unresolved'])
        doc['characters'][0]['aliases']=['周云']
        with self.assertRaises(ValueError):
            prep.validate_analysis(self.project,doc,'chapter','arrival',[self.project.chapter('arrival')],[],check_memory=False)
        path=self.book.root/'sources/arrival.txt'
        path.write_text(path.read_text()+'又过了一天。\n')
        with self.assertRaises(ValueError): prep.load_chapter(self.project,self.project.chapter('arrival'))

    def test_independent_unknown_identity_and_competing_receiver_guards(self):
        body,proof = self.fixture()
        source = self.source(body,[proof])
        for fault in ('missing','competing','competing_speakers','canonical','global','status','speaker','rejected','same_author','uncertainty','future'):
            review = self.review(source)
            key = next(iter(checked(self.project,source)['listener_targets']))
            row = review['checks'][key][0]
            if fault=='missing': del review['checks'][key]
            if fault=='competing': row['competing_targets']=['陈云']
            if fault=='competing_speakers': row['competing_speakers']=['另一个戴帽旅人']
            if fault=='canonical': row['canonical_speaker']='周云'
            if fault=='global': row['speaker_scope']='canonical'
            if fault=='status': row['speaker_status']='known'
            if fault=='speaker': row['actual_speaker']='周云'
            if fault=='rejected': row['decision']='reject'
            if fault=='same_author': review['reviewer']='writer'
            if fault=='uncertainty': del row['rationale']['uncertainty']
            if fault=='future': row['identity_cutoff']=3
            with self.subTest(fault=fault):
                self.assertTrue(self.run_step('order','arrival',dict(draft=source,source_review=review),1))
        order = self.run_step('order','arrival',dict(draft=source,source_review=self.review(source)))
        packet = self.run_step('review','arrival',dict(order=order,author='editor',action='unchanged'))
        review = self.review(packet)
        key=next(iter(checked(self.project,packet)['listener_targets']))
        del review['checks'][key][0]['canonical_speaker']
        self.assertTrue(self.run_step('accept','arrival',dict(packet=packet,review=review),1))

    def test_unobserved_future_aliased_stale_or_ambiguous_proposals_hold(self):
        for fault in ('absent','future','alias','known','global','receiver_unknown','stale','generic','mixed','future_evidence','duplicate_time'):
            body,proof = self.fixture()
            actor=body['characters'][0]
            if fault=='absent': actor['name']='无来源旅人';proof['speaker']='无来源旅人';body['beats'][0]['scene']['roles'][0]['speaker']='无来源旅人'
            if fault=='future': actor.update(as_of_line=3,evidence=[self.ref(3)])
            if fault=='alias': actor['aliases']=['周云']
            if fault=='known': actor['identity_status']='confirmed'
            if fault=='global':
                from pipeline_contract import read_json,write_json
                config=read_json(self.book.config);config.setdefault('aliases',{})['戴帽旅人']='keeper';write_json(self.book.config,config);self.project=Project(self.book.config)
            if fault=='receiver_unknown': body['characters'][1]['identity_status']='unknown'
            if fault=='stale': proof['source_sha256']='f'*64
            if fault=='generic': proof['referent']='他'
            if fault=='mixed': body['beats'][0]['spans'][-1]['speaker']='林青'
            if fault=='future_evidence': proof['identity_evidence']=[self.ref(3)]
            if fault=='duplicate_time': body['characters'].append(dict(actor))
            with self.subTest(fault=fault): self.assertTrue(self.source(body,[proof],status=1))
