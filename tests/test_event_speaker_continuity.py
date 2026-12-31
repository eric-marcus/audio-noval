"""Synthetic event-local continuity, never canonical identity or voice approval."""
import copy
import unittest
import test_speaker_continuity as known
from pipeline_contract import Project
from director_synthesis import checked
import preproduction as prep

class EventContinuity(unittest.TestCase):
    setUp=known.SpeakerContinuityTests.setUp
    run_step=known.SpeakerContinuityTests.run_step
    def approval(self,ref):
        review=known.staged.Ordered.approval(self,ref)
        packet=checked(Project(self.book.config),ref)
        key=packet['source']['chapter'] if 'source' in packet else packet['document']['scope_id']
        project=Project(self.book.config)
        lines=project.source(project.chapter(key))[1].splitlines()
        for check in review['checks']:
            if '@' in check and not check.startswith(('prior_speaker[','prior_event_speaker[')):
                review['checks'][check]=[dict(line=int(n),quote=lines[int(n)-1],decision='accept') for n in check.partition('@')[2].split(',')]
        return review
    ref=known.SpeakerContinuityTests.ref
    draft_body=known.SpeakerContinuityTests.draft_body
    def body(self,key):
        body=known.SpeakerContinuityTests.body(self,key)
        char=body['characters'][0]
        char.update(name='box voice',identity_status='unknown',aliases=[],voice_profile='unknown')
        for beat in body['beats']:
            for row in [*beat.get('spans',[]),*beat.get('scene',{}).get('roles',[])]:
                row['speaker']='box voice'
        return body
    def proposal(self, observed=False):
        (self.book.root/'sources/arrival.txt').write_text('An unidentified box voice speaks.\n“Wait here.\n')
        (self.book.root/'sources/loss.txt').write_text('“Wait here.”\nThe strange box continues sounding.\n')
        if observed:
            (self.book.root/'sources/arrival.txt').write_text('A rasp issues from an old metal box.\n'+'A listener waits.\n'*13+('    ' if observed=='indent' else '')+'“Wait here.\n')
        self.project=Project(self.book.config)
        prior_body=self.body('arrival')
        if observed:
            prior_body['characters'][0]['voice_profile']='A rasp through a borrowed metal opening; identity remains unknown.'
            beat=prior_body['beats'][0]
            beat['evidence']=[self.ref('arrival',n) for n in (1,15)]
            beat['scene']['roles'][0]['line']=15
            beat['scene']['roles'].append(dict(beat['scene']['roles'][0],speaker='narrator',mode='narration'))
            beat['spans'][0].update(line=15,end=len(self.ref('arrival',15)['quote']))
            if observed=='indent':
                beat['spans'][0]['start']=4
                beat['spans'].insert(0,dict(line=15,start=0,end=4,speaker='narrator',mode='narration'))
            if observed=='competing':beat['scene']['roles'][-1]['mode']='dialogue'
        order=self.draft_body('arrival',prior_body)
        packet=self.run_step('review','arrival',dict(order=order,action='unchanged',author='director'))
        self.run_step('accept','arrival',dict(packet=packet,review=self.approval(packet)))
        # Current source-only acceptance stays local; continuity is proposed at order/review.
        order=self.draft_body('loss',self.body('loss'))
        proof=known.SpeakerContinuityTests.proof(self)
        if observed:proof['prior_evidence']=[self.ref('arrival',n) for n in (1,15)]
        proof.update(speaker='box voice',identity_scope='source_local')
        return dict(order=order,action='replace',author='director',changes=self.body('loss'),speaker_continuity=proof)
    def test_candidate_requires_unknown_event_scope(self):
        proposal=self.proposal()
        packet=self.run_step('review','loss',proposal)
        self.assertEqual(checked(self.project,packet)['document']['characters'][0]['identity_status'],'unknown')
    def verdict(self,packet):
        review=self.approval(packet)
        for key in review['checks']:
            if key.startswith('prior_event_speaker['):
                review['checks'][key]=[dict(line=n,quote=self.ref('arrival',n)['quote'],decision='accept') for n in map(int,key.partition('@')[2].split(','))]
            if key.startswith(('prior_event_speaker[','event_speaker_continuity@')):
                for row in review['checks'][key]:
                    row.update(same_event_speaker=True,canonical_speaker=None,voice_assigned=False,competing_speakers=[],
                        rationale={k:'Synthetic independent adjudication of exact cited source, no canonical identity inference.' for k in ('event','continuity','identity','alternatives','scope')})
        return review
    def test_accept_reload_and_review_fail_closed(self):
        proposal=self.proposal();packet=self.run_step('review','loss',proposal)
        self.assertIn('prior_event_speaker[arrival]@1,2',checked(self.project,packet)['checks'])
        for kind in ('unstructured','competing','identity','voice','missing','same_author','reject'):
            review=self.verdict(packet)
            row=review['checks']['event_speaker_continuity@1'][0]
            if kind=='unstructured':row.pop('rationale')
            elif kind=='competing':row['competing_speakers']=['another voice']
            elif kind=='identity':row['canonical_speaker']='keeper'
            elif kind=='voice':row['voice_assigned']=True
            elif kind=='missing':del review['checks']['prior_event_speaker[arrival]@1,2']
            elif kind=='same_author':review['reviewer']='director'
            else:row['decision']='reject'
            with self.subTest(kind=kind):
                self.run_step('accept','loss',dict(packet=packet,review=review),1)
        self.run_step('accept','loss',dict(packet=packet,review=self.verdict(packet)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('loss'))
        self.assertEqual(doc['characters'][0]['identity_status'],'unknown')
        self.assertEqual(doc['characters'][0]['voice_profile'],'unknown')
        from precast import prepare
        with self.assertRaisesRegex(ValueError,'unknown speaker or mode'):
            prepare(self.project,['loss'],selection=[])
        old=self.book.root/'sources/arrival.txt';old.write_text(old.read_text()+'Changed.\n')
        with self.assertRaises(ValueError):prep.load_chapter(self.project,self.project.chapter('loss'))
    def test_scope_stale_future_and_ambiguity_holds(self):
        proposal=self.proposal()
        for kind in ('known','voice','alias','generic','source','analysis','citation','later','different_speaker'):
            candidate=copy.deepcopy(proposal);proof=candidate['speaker_continuity'];char=candidate['changes']['characters'][0]
            if kind=='known':char['identity_status']='known'
            elif kind=='voice':char['voice_id']='keeper'
            elif kind=='alias':char['aliases']=['keeper']
            elif kind=='generic':proof['speaker']='unknown'
            elif kind in ('source','analysis'):proof[kind]['sha256']='a'*64
            elif kind=='citation':proof['prior_evidence']=proof['prior_evidence'][1:]
            elif kind=='later':proof['current_evidence']=self.ref('loss',2)
            else:candidate['changes']['beats'][0]['scene']['roles'][0]['speaker']='narrator'
            with self.subTest(kind=kind):self.run_step('review','loss',candidate,1)
        # Even an accepted prefix is insufficient if it is no longer adjacent.
        from unittest.mock import patch
        from speaker_continuity import validate
        data=copy.deepcopy(self.project.data)
        data['chapters'].insert(1,dict(data['chapters'][0],id='intervening'))
        with patch.object(self.project,'data',data):
            with self.assertRaises(ValueError):validate(self.project,self.project.chapter('loss'),proposal['speaker_continuity'],prep.wrap(self.project,'chapter','loss',[self.project.chapter('loss')],proposal['changes']))

    def test_observed_profile_is_not_playback_voice_and_narration_is_not_competing_speech(self):
        proposal=self.proposal(observed=True)
        packet=self.run_step('review','loss',proposal)
        self.run_step('accept','loss',dict(packet=packet,review=self.verdict(packet)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('loss'))
        self.assertEqual(doc['characters'][0]['identity_status'],'unknown')
        from precast import prepare
        with self.assertRaisesRegex(ValueError,'unknown speaker or mode'):prepare(self.project,['loss'],selection=[])

    def test_missing_or_unrelated_prior_observation_is_not_a_bridge(self):
        proposal=self.proposal(observed=True)
        for refs in ([self.ref('arrival',15)], [self.ref('arrival',1),self.ref('arrival',2),self.ref('arrival',15)]):
            candidate=copy.deepcopy(proposal)
            candidate['speaker_continuity']['prior_evidence']=refs
            self.run_step('review','loss',candidate,1)
    def test_competing_prior_speech_is_not_generic_narration(self):
        proposal=self.proposal(observed='competing')
        self.run_step('review','loss',proposal,1)

    def test_whitespace_prefix_is_exact_coverage_not_a_competing_voice(self):
        proposal=self.proposal(observed='indent')
        prior=prep.analysis_path(self.project,'chapter','arrival')
        original=prior.read_bytes()
        packet=self.run_step('review','loss',proposal)
        self.run_step('accept','loss',dict(packet=packet,review=self.verdict(packet)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('loss'))
        self.assertEqual(prior.read_bytes(),original)
        self.assertEqual(doc['characters'][0]['identity_status'],'unknown')

    def test_partition_rejects_nonspace_gaps_overlaps_and_competing_speech(self):
        from speaker_continuity import event_partition
        text='    “Wait here.”'
        rows=[dict(start=0,end=4,speaker='narrator',mode='narration'),dict(start=4,end=len(text),speaker='box voice',mode='dialogue')]
        self.assertTrue(event_partition(rows,text,'box voice'))
        for kind in ('nonspace','gap','overlap','competing','mode','tail'):
            bad=copy.deepcopy(rows);source=text
            if kind=='nonspace':source=' X  '+text[4:]
            elif kind=='gap':bad[0]['end']=3
            elif kind=='overlap':bad[1]['start']=3
            elif kind=='competing':bad[1]['speaker']='another voice'
            elif kind=='mode':bad[1]['mode']='inner'
            else:bad[1]['end']-=1
            with self.subTest(kind=kind):self.assertFalse(event_partition(bad,source,'box voice'))
    def descriptor_proposal(self, prior_donor_status="confirmed", legacy_many=False):
        descriptor="voice from Marden's box"
        (self.book.root/'sources/arrival.txt').write_text('Marden sets down a box. A strange voice comes from it.\n“Wait here.\n')
        (self.book.root/'sources/loss.txt').write_text('“Wait here.”\nThe box hums.\nMarden returns.\n')
        if legacy_many:
            (self.book.root/'sources/arrival.txt').write_text('Marden sets down a box. A strange voice comes from it.\n'+''.join(f'Marden waits at marker {i}.\n' for i in range(2,9))+'The box hums.\n“Wait here.\n')
        if str(legacy_many).startswith('disjoint'):
            prior=self.book.root/'sources/arrival.txt'
            prior.write_text(prior.read_text().replace('The box hums.','The voice comes from the box.' if legacy_many=='disjoint_no_relation' else 'The voice comes from the box Marden left.'))
            if legacy_many=='disjoint_no_identity':
                prior.write_text(prior.read_text().replace('Marden waits at marker 8.','The room goes still.'))
        self.project=Project(self.book.config)
        def body(key,label):
            doc=self.body(key)
            doc['characters'][0]['name']=label
            donor=copy.deepcopy(doc['characters'][0]);n=1 if key=='arrival' else 3
            donor.update(name='Marden',identity_status=prior_donor_status if key=='arrival' else 'confirmed',as_of_line=n,evidence=[self.ref(key,n)])
            doc['characters'].append(donor)
            if legacy_many and key=='arrival':
                for n in range(2,9):doc['characters'].append(dict(donor,as_of_line=n,evidence=[self.ref(key,n)]))
                if legacy_many=='disjoint_no_identity':
                    for c in doc['characters'][1:]:c['evidence']=[self.ref(key,8)]
                if legacy_many!='confirmed_many':
                    for c in doc['characters'][1:]:
                        c.pop('identity_status');c.pop('as_of_line')
                if str(legacy_many).startswith('disjoint'):
                    doc['characters'][0].update(as_of_line=9,evidence=[self.ref(key,9)])
                doc['beats'][0]['evidence']=[self.ref(key,n) for n in (1,10)]
                doc['beats'][0]['scene']['roles'][0]['line']=10
                doc['beats'][0]['spans'][0].update(line=10,end=len(self.ref(key,10)['quote']))
            for beat in doc['beats']:
                for row in [*beat.get('spans',[]),*beat.get('scene',{}).get('roles',[])]:row['speaker']=label
            return doc
        order=self.draft_body('arrival',body('arrival',descriptor))
        packet=self.run_step('review','arrival',dict(order=order,action='unchanged',author='director'))
        self.run_step('accept','arrival',dict(packet=packet,review=self.approval(packet)))
        order=self.draft_body('loss',body('loss','box voice'))
        proof=known.SpeakerContinuityTests.proof(self);proof.update(speaker=descriptor,identity_scope='source_local')
        if legacy_many:proof['prior_evidence']=[self.ref('arrival',n) for n in ((9,10) if str(legacy_many).startswith('disjoint') else (1,10))]
        return dict(order=order,action='replace',author='director',changes=body('loss',descriptor),speaker_continuity=proof)
    def test_descriptor_can_retain_prior_known_donor_without_advancing_donor(self):
        proposal=self.descriptor_proposal()
        packet=self.run_step('review','loss',proposal)
        self.run_step('accept','loss',dict(packet=packet,review=self.verdict(packet)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('loss'))
        self.assertEqual(doc['characters'][0]['identity_status'],'unknown')
        self.assertEqual(doc['characters'][1]['as_of_line'],3)

    def test_descriptor_exception_does_not_advance_other_paths_or_people(self):
        proposal=self.descriptor_proposal()
        for kind in ('voice','knowledge','pov','later_speaker','canonical_speaker','no_proof'):
            candidate=copy.deepcopy(proposal);body=candidate['changes']
            descriptor=candidate['speaker_continuity']['speaker']
            if kind=='no_proof':del candidate['speaker_continuity']
            elif kind=='voice':body['characters'][0]['voice_profile']=descriptor
            elif kind=='knowledge':body['characters'][0]['knowledge']=[descriptor]
            elif kind=='pov':body['beats'][0]['scene']['pov']=descriptor
            elif kind=='later_speaker':
                row=copy.deepcopy(body['beats'][0]['scene']['roles'][0]);row['line']=2
                body['beats'][0]['scene']['roles'].append(row)
            else:body['beats'][0]['scene']['roles'][0]['speaker']='Marden'
            with self.subTest(kind=kind):self.run_step('review','loss',candidate,1)
    def test_embedded_name_requires_prior_confirmed_identity_not_just_a_label(self):
        proposal=self.descriptor_proposal(prior_donor_status='unknown')
        self.run_step('review','loss',proposal,1)

    def test_legacy_named_snapshots_use_relevant_citations_not_history_union(self):
        proposal=self.descriptor_proposal(legacy_many=True)
        previous=prep.analysis_path(self.project,'chapter','arrival');original=previous.read_bytes()
        packet=self.run_step('review','loss',proposal)
        self.run_step('accept','loss',dict(packet=packet,review=self.verdict(packet)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('loss'))
        self.assertEqual(previous.read_bytes(),original)
        self.assertEqual(doc['characters'][0]['identity_status'],'unknown')
        self.assertEqual(doc['characters'][1]['as_of_line'],3)

    def test_explicit_known_history_also_selects_relevant_evidence_without_raising_cap(self):
        proposal=self.descriptor_proposal(legacy_many='confirmed_many')
        packet=self.run_step('review','loss',proposal)
        self.run_step('accept','loss',dict(packet=packet,review=self.verdict(packet)))
        prep.load_chapter(self.project,self.project.chapter('loss'))
    def test_legacy_history_does_not_permit_extra_uncited_or_overbound_context(self):
        proposal=self.descriptor_proposal(legacy_many=True)
        for numbers in ((1,2,10),(1,2,3,4,5,6,10)):
            candidate=copy.deepcopy(proposal)
            candidate['speaker_continuity']['prior_evidence']=[self.ref('arrival',n) for n in numbers]
            self.run_step('review','loss',candidate,1)

    def test_disjoint_accepted_identity_and_event_relation_compose_without_citation_growth(self):
        proposal=self.descriptor_proposal(legacy_many='disjoint')
        previous=prep.analysis_path(self.project,'chapter','arrival');original=previous.read_bytes()
        packet=self.run_step('review','loss',proposal)
        self.run_step('accept','loss',dict(packet=packet,review=self.verdict(packet)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('loss'))
        self.assertEqual(previous.read_bytes(),original)
        self.assertEqual(doc['characters'][0]['identity_status'],'unknown')
        self.assertEqual(doc['characters'][1]['as_of_line'],3)
        self.assertEqual(len(doc['speaker_continuity']['prior_evidence']),2)
        source=self.book.root/'sources/arrival.txt'
        source.write_text(source.read_text().replace('Marden sets down','Newman sets down'))
        with self.assertRaises(ValueError):prep.load_chapter(self.project,self.project.chapter('loss'))

    def test_disjoint_identity_does_not_invent_uncited_actor_relation(self):
        proposal=self.descriptor_proposal(legacy_many='disjoint_no_relation')
        self.run_step('review','loss',proposal,1)
    def test_disjoint_relation_does_not_invent_unsupported_named_profile(self):
        proposal=self.descriptor_proposal(legacy_many='disjoint_no_identity')
        self.run_step('review','loss',proposal,1)
