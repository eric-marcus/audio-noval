"""Synthetic one-event hearing contract; no real audio, synthesis or review."""
import copy
import unittest
import test_anonymous_voice as fixture
from execution_control import digest
from pipeline_contract import read_json,write_json
from preproduction import file_ref


class SingleEventAudition(fixture.AnonymousVoice):
    def setUp(self):
        super().setUp()
        (self.root/'sources/arrival.txt').write_text('The harbor was quiet.\nA woman cried, "Ah!"\n')

    def macro(self):
        p,doc=super().macro()
        role=doc['roles']['keeper'];role['anonymous_event']['audition_scope']='single_event'
        role['audition_trials']=role['audition_trials'][1:]
        doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
        write_json(self.root/'macro.json',doc);return p,doc

    def prepare(self,*args,**kwargs):
        p=super().prepare(*args,**kwargs)
        import wave
        path=self.root/self.audio['keeper']['path']
        with wave.open(str(path),'rb') as w:params=w.getparams();samples=w.readframes(int(.557*44100))
        with wave.open(str(path),'wb') as w:w.setparams(params);w.writeframes(samples)
        self.audio['keeper'].update(file_ref(p,path))
        for review in self.packet['reviews']:
            if review['kind']=='role' and review['targets'][0]['role']=='keeper':
                review['targets'][0]['audio_sha256']=self.audio['keeper']['sha256']
                receipt=self.root/review['receipt']['path'];record=read_json(receipt);record['heard']=[self.audio['keeper']['sha256']]
                write_json(receipt,record);review['receipt']=file_ref(p,receipt)
                path=self.root/review['answer']['path'];answer=read_json(path)
                for row in answer['candidates']:
                    row.update(range=None,consistency=None,event_count=1,event_match='pass')
                    row['trials']=[dict(trial=1,start=.01,end=.53,note='Synthetic one event fixture')]
                write_json(path,answer);review['answer']=file_ref(p,path)
        self.save();return p

    def test_one_short_heard_event_has_no_range_or_continuity_claim(self):
        self.approved()
        from autonomous_casting import validate_scores,candidate_quality,candidates_prompt
        role=self.plan['roles']['keeper'];self.assertEqual(len(role['trials']),1)
        self.assertEqual(role['audition_scope'],'single_event')
        review=next(r for r in self.packet['reviews'] if r['targets'][0]['role']=='keeper')
        answer=read_json(self.root/review['answer']['path']);answer['candidates'][0]['trials']=[dict(trial=1,start=.01,end=.53,note='Synthetic one event')]
        rows=[('candidate-01',dict(duration=.557))]
        rating=validate_scores(self.plan,'keeper',rows,answer)['candidate-01']
        self.assertIsNotNone(candidate_quality(rating,role))
        self.assertIn('single audible event',candidates_prompt(self.plan,'keeper',rows))
        bad=copy.deepcopy(answer);bad['candidates'][0]['range']=4
        with self.assertRaises(ValueError):validate_scores(self.plan,'keeper',rows,bad)
        for field in ('naturalness','fit','clarity'):
            bad=dict(rating,**{field:1});self.assertIsNone(candidate_quality(bad,role))
        for field,value in [('event_count',0),('event_count',2),('event_match','uncertain'),('event_match','conflict'),('identity','uncertain')]:
            self.assertIsNone(candidate_quality(dict(rating,**{field:value}),role))
        bad=copy.deepcopy(answer);bad['candidates'][0]['trials']=[]
        with self.assertRaises(ValueError):validate_scores(self.plan,'keeper',rows,bad)

    def test_old_two_trial_take_cannot_be_reclassified_or_missing_trial_invented(self):
        self.prepare()
        from autonomous_casting import validate_scores
        review=next(r for r in self.packet['reviews'] if r['targets'][0]['role']=='keeper')
        answer=read_json(self.root/review['answer']['path'])
        old=copy.deepcopy(self.plan);old['roles']['keeper'].pop('audition_scope')
        old['roles']['keeper']['trials']*=2
        answer['candidates'][0].update(range=1,consistency=1)
        with self.assertRaises(ValueError):validate_scores(old,'keeper',[('candidate-01',dict(duration=.557))],answer)

    def test_extra_event_or_missing_genuine_review_does_not_approve(self):
        p=self.prepare()
        review=next(r for r in self.packet['reviews'] if r['targets'][0]['role']=='keeper')
        path=self.root/review['answer']['path'];answer=read_json(path)
        answer['candidates'][0]['event_count']=2;write_json(path,answer);review['answer']=file_ref(p,path);self.save()
        result=self.admit(status=3);self.assertNotIn('casting_approval',result['artifacts'])
        self.packet['reviews'].remove(review);self.save()
        result=self.admit(status=3);self.assertNotIn('casting_approval',result['artifacts'])

    def test_event_opt_in_needs_exactly_one_trial_and_reviewed_event(self):
        p,doc=self.macro()
        from macro_bible import validate
        for edit in ('two','unscoped'):
            bad=copy.deepcopy(doc)
            if edit=='two':bad['roles']['keeper']['audition_trials']*=2
            else:bad['roles']['keeper'].pop('anonymous_event')
            bad['review']['target_sha256']=digest({k:v for k,v in bad.items() if k!='review'})
            with self.assertRaises(ValueError):validate(p,bad)
