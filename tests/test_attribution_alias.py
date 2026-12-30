"""Prior accepted alias evidence, current raw short name, canonical roles unchanged."""
import copy
import unittest
import test_reconcile as staged
import preproduction as prep
from director_synthesis import checked
from pipeline_contract import Project, read_json, write_json, sha256


class AttributionAliasTests(unittest.TestCase):
    setUp=staged.Ordered.setUp
    run_step=staged.Ordered.run_step

    def ref(self,chapter,n):
        lines=self.project.source(self.project.chapter(chapter))[1].splitlines()
        return dict(chapter_id=chapter,start_line=n,end_line=n,quote=lines[n-1])

    def review(self,ref):
        packet=checked(self.project,ref)
        chapter=packet['source']['chapter'] if packet['stage']=='source' else packet['document']['scope_id']
        checks={}
        for key in packet['checks']:
            target=packet.get('attribution_targets',{}).get(key)
            src=target['identity_binding']['source']['chapter_id'] if key.startswith('prior_alias[') else chapter
            numbers=[int(v) for v in key.partition('@')[2].split(',')] if '@' in key else [1]
            rows=[dict(line=n,quote=self.ref(src,n)['quote'],decision='accept') for n in numbers]
            for row in rows:
                if target:
                    row.update(actual_speaker=target['speaker'],speech_scope='actual',same_utterances=True,
                        utterances=target['utterances'],identity_advanced=False,competing_speakers=[],
                        identity_scope='known',canonical_speaker=target['speaker'],source_name=target['source_name'],
                        identity_binding=target['identity_binding'],
                        rationale={k:'Synthetic independent evidence comparison; the accepted alias is not a new identity'
                            for k in ('attribution','temporal','identity','uncertainty','alternatives','scope','alias')})
                listener=packet.get('listener_targets',{}).get(key)
                if listener:
                    row.update(resolved_to=listener['to'],identity_cutoff=listener['line'],competing_targets=[],
                        rationale={k:'Synthetic actual dialogue and known receiver remain grounded at the cue'
                            for k in ('identity','referent','dialogue','epistemic')})
            checks[key]=rows
        return dict(target=packet['target'],reviewer='independent-reader',decision='approved',checks=checks)

    def accept(self,chapter,body,listeners=()):
        key=self.run_step('source',chapter)['source_key']
        source=self.run_step('source',chapter,dict(source_key=key,author='writer',body=body,listener_proofs=list(listeners)))
        order=self.run_step('order',chapter,dict(draft=source,source_review=self.review(source)))
        final=self.run_step('review',chapter,dict(order=order,author='editor',action='unchanged'))
        self.run_step('accept',chapter,dict(packet=final,review=self.review(final)))
        return final

    def fixture(self,competing=False):
        prior='林舟又被称为小林。' if not competing else '林舟与周云都被叫作小林。'
        (self.book.root/'sources/arrival.txt').write_text(prior+'\n')
        self.project=Project(self.book.config)
        body=self.book.body()
        base=body['characters'][0]
        body['characters']=[dict(base,name=n,aliases=['小林'],evidence=[self.ref('arrival',1)])
            for n in (['林舟','周云'] if competing else ['林舟'])]
        body['beats'][0]['evidence']=[self.ref('arrival',1)];body['threads']=[]
        self.accept('arrival',body)
        lines=['“先等等。”','“风太大。”','“明早走。”','','陈云听着小林讲的事情，心里盘算着。','林舟看向陈云，说道：“你先坐。”']
        (self.book.root/'sources/loss.txt').write_text('\n'.join(lines)+'\n')
        body=self.book.body('loss');body['threads']=[]
        body['characters']=[dict(base,name=n,aliases=['小林'] if n=='林舟' else [],as_of_line=5,evidence=[self.ref('loss',5)]) for n in ('林舟','陈云')]
        roles=[];spans=[]
        for n in (1,2,3,6):
            roles.append(dict(line=n,speaker='林舟',mode='dialogue',listener_status='unknown',want='交谈',obstacle='未明',surface='交谈',subtext='待审',knows='当前所见',play='自然',avoid='不添后文'))
            if n==6:
                roles[-1].update(to='陈云',listener_status='confirmed',recipient_evidence=[self.ref('loss',6)])
                cut=lines[n-1].index('“');spans.append(dict(line=n,start=0,end=cut,speaker='narrator',mode='narration'))
            else:cut=0
            spans.append(dict(line=n,start=cut,end=len(lines[n-1]),speaker='林舟',mode='dialogue'))
        body['beats'][0].update(evidence=[self.ref('loss',n) for n in (1,2,3,5,6)],scene=dict(pov='narrator',distance='近',roles=roles),spans=spans)
        priorpath=prep.analysis_path(self.project,'chapter','arrival')
        binding=dict(analysis=prep.file_ref(self.project,priorpath),source=prep.sources(self.project,[self.project.chapter('arrival')])[0],evidence=[self.ref('arrival',1)])
        proof=dict(project_id=self.project.id,chapter_id='loss',source_sha256=sha256(self.project.source(self.project.chapter('loss'))[0]),
            speaker='林舟',source_name='小林',identity_scope='known',kind='witnessed_speech',attribution_line=5,
            identity_binding=binding,utterances=[dict(line=n,start=0,end=len(lines[n-1]),quote=lines[n-1]) for n in (1,2,3)],
            evidence=[self.ref('loss',n) for n in (1,2,3,5)])
        body['speaker_attributions']=[proof]
        listener=dict(project_id=self.project.id,chapter_id='loss',source_sha256=proof['source_sha256'],line=6,speaker='林舟',to='陈云',kind='referent',referent='陈云',
            identity_evidence=[self.ref('loss',5)],evidence=[self.ref('loss',5),self.ref('loss',6)])
        return body,listener

    def test_prior_alias_preserves_canonical_roles_and_later_receiver(self):
        body,listener=self.fixture()
        self.accept('loss',body,[listener])
        doc,_=prep.load_chapter(self.project,self.project.chapter('loss'))
        self.assertEqual(doc['beats'],body['beats'])
        self.assertEqual(doc['listener_proofs'],[listener])
        self.assertEqual(doc['characters'],body['characters'])
        self.assertNotIn('小林',self.project.aliases)
        self.assertTrue(all(r['speaker']=='林舟' for r in doc['beats'][0]['scene']['roles']))
        from precast import chapter_skeleton
        skeleton,_=chapter_skeleton(self.project,self.project.chapter('loss'),None)
        self.assertNotIn('小林',{r['speaker'] for r in skeleton['source_segments']})
        # Source changes and accepted-body changes each invalidate the consumer.
        source_path=self.book.root/'sources/arrival.txt';original=source_path.read_bytes()
        source_path.write_bytes(original+'又一天。\n'.encode())
        with self.assertRaises(ValueError):prep.load_chapter(self.project,self.project.chapter('loss'))
        source_path.write_bytes(original)

        path=prep.analysis_path(self.project,'chapter','arrival');old=read_json(path);old['summary']='changed';write_json(path,old)
        with self.assertRaises(ValueError):prep.load_chapter(self.project,self.project.chapter('loss'))

    def test_missing_future_stale_or_competing_alias_binding_is_not_inferred(self):
        body,listener=self.fixture()
        for fault in ('missing','future','stale','wrong_alias','generic','wrong_identity','cropped'):
            bad=copy.deepcopy(body);proof=bad['speaker_attributions'][0]
            if fault=='missing':proof.pop('identity_binding')
            if fault=='future':proof['identity_binding']['source']['chapter_id']='loss'
            if fault=='stale':proof['identity_binding']['analysis']['sha256']='f'*64
            if fault=='wrong_alias':proof['source_name']='小周'
            if fault=='generic':proof['source_name']='他'
            if fault=='wrong_identity':proof['speaker']='陈云'
            if fault=='cropped':proof['identity_binding']['evidence'][0]['quote']='小林'
            key=self.run_step('source','loss')['source_key']
            with self.subTest(fault=fault):self.assertTrue(self.run_step('source','loss',dict(source_key=key,author='writer',body=bad,listener_proofs=[listener]),1))

    def test_source_and_final_reviews_must_adjudicate_the_exact_prior_alias(self):
        body,listener=self.fixture()
        key=self.run_step('source','loss')['source_key']
        source=self.run_step('source','loss',dict(source_key=key,author='writer',body=body,listener_proofs=[listener]))
        for fault in ('missing','cropped','wrong_alias','wrong_binding','competing','reason','same_author'):
            review=self.review(source)
            prior=next(k for k in review['checks'] if k.startswith('prior_alias['))
            current=next(k for k in review['checks'] if k.startswith('postposed_proof['))
            if fault=='missing':del review['checks'][prior]
            if fault=='cropped':review['checks'][prior][0]['quote']='小林'
            if fault=='wrong_alias':review['checks'][current][0]['source_name']='小周'
            if fault=='wrong_binding':review['checks'][prior][0]['identity_binding']={}
            if fault=='competing':review['checks'][prior][0]['competing_speakers']=['周云']
            if fault=='reason':del review['checks'][prior][0]['rationale']['alias']
            if fault=='same_author':review['reviewer']='writer'
            with self.subTest(fault=fault):self.assertTrue(self.run_step('order','loss',dict(draft=source,source_review=review),1))
        order=self.run_step('order','loss',dict(draft=source,source_review=self.review(source)))
        final=self.run_step('review','loss',dict(order=order,author='editor',action='unchanged'))
        review=self.review(final);del review['checks'][next(k for k in review['checks'] if k.startswith('prior_alias['))]
        self.assertTrue(self.run_step('accept','loss',dict(packet=final,review=review),1))

    def test_two_accepted_people_with_same_alias_remain_ambiguous(self):
        body,listener=self.fixture(competing=True)
        key=self.run_step('source','loss')['source_key']
        self.assertTrue(self.run_step('source','loss',dict(source_key=key,author='writer',body=body,listener_proofs=[listener]),1))
