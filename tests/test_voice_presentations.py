"""Approved presentation reuse is local interpretation, not a new audition."""
import copy
import re
import unittest
from unittest.mock import patch

from pipeline_contract import Project,read_json,write_json
from execution_control import digest
import test_external_casting as external
import test_reconcile


class Presentations(unittest.TestCase):
    setUp=external.ExternalCasting.setUp
    manual_project=external.ExternalCasting.manual_project
    fixture=external.ExternalCasting.fixture
    install=external.ExternalCasting.install
    macro=external.ExternalCasting.macro
    cli=external.ExternalCasting.cli
    prepare=external.ExternalCasting.prepare
    target=external.ExternalCasting.target
    review=external.ExternalCasting.review
    save=external.ExternalCasting.save
    args=external.ExternalCasting.args
    admit=external.ExternalCasting.admit

    def approved(self):
        p=self.prepare(presentations=True)
        result=self.admit()
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        return Project(self.config)

    def accept(self,chapter,key='s0',reject_final=False):
        ordered=test_reconcile.Ordered();ordered.book=self.book
        generic_approval=ordered.approval
        original=self.book.body
        lines=Project(self.config).source(Project(self.config).chapter(chapter))[1].splitlines()
        def approval(ref):
            result=generic_approval(ref)
            for check in result['checks']:
                if '@' in check:
                    result['checks'][check]=[dict(line=n,quote=lines[n-1],decision='accept') for n in map(int,check.partition('@')[2].split(','))]
            return result
        ordered.approval=approval
        def body(chapter_id='arrival'):
            doc=original(chapter_id);spans=[];which=0
            for n,line in enumerate(lines,1):
                cursor=0
                for match in re.finditer(r'"[^\"]*"',line):
                    if match.start()>cursor:spans.append(dict(line=n,start=cursor,end=match.start(),mode='narration',speaker='narrator'))
                    choice=key[which] if isinstance(key,list) else key
                    presentation,mode=choice if isinstance(choice,tuple) else (choice,'dialogue')
                    span=dict(line=n,start=match.start(),end=match.end(),mode=mode,speaker='keeper')
                    if presentation is not None:span['voice_presentation']=presentation
                    spans.append(span)
                    which+=1
                    cursor=match.end()
                if cursor<len(line):spans.append(dict(line=n,start=cursor,end=len(line),mode='narration',speaker='narrator'))
            doc['beats'][0]['spans']=spans
            doc['beats'][0]['evidence']=[dict(chapter_id=chapter_id,start_line=n,end_line=n,quote=line) for n,line in enumerate(lines,1)]
            return doc
        self.book.body=body
        try:
            request=ordered.run_step('order',chapter,ordered.draft(chapter))
            packet=ordered.run_step('review',chapter,dict(order=request,author='fixture-local-writer',action='unchanged'))
            if key is not None:self.assertTrue(any(c.startswith('voice_presentation[') and c.endswith('@2') for c in read_json(self.root/packet['path'])['checks']))
            review=ordered.approval(packet)
            if reject_final:
                review['checks'].pop(next(k for k in review['checks'] if k.startswith('voice_presentation[')))
                self.assertIn('independent',ordered.run_step('accept',chapter,dict(packet=packet,review=review),status=1))
            else:ordered.run_step('accept',chapter,dict(packet=packet,review=review))
        finally:self.book.body=original

    def test_single_quote_return_reuses_approved_voice_without_new_window_or_hearing(self):
        p=self.approved()
        self.assertEqual(p.voices['keeper']['selection'],'source_spans')
        self.assertTrue(all(set(r)=={'key','voice'} for r in p.voices['keeper']['stages']))
        # Source chronology progresses, but the same presentation can return.
        self.accept('arrival','s0');self.accept('loss','s0')
        from context_builder import ContextBuilder
        prompt,_=ContextBuilder(p).prepare(p.chapter('arrival'),1,2)
        self.assertNotIn('fixture-second-presentation',prompt)
        self.assertNotIn('fixture voice 1',prompt)
        self.assertIn('Keep each attributed voice_presentation source span separate',prompt)
        from audiobook import normalize_body
        proposal=read_json(self.root/'input-plan.json');proposal['scenes'][0]['segments'][1]['speaker']='keeper'
        normalized=normalize_body(p,proposal,p.chapter('arrival'))
        expected=next(r['voice']['id'] for r in p.voices['keeper']['stages'] if r['key']=='s0')
        self.assertEqual(normalized['scenes'][0]['segments'][1]['voice_id'],expected)
        # Exactly one attributable quote in the return; no new audition metadata.
        source=p.source(p.chapter('loss'))[1].splitlines()
        returning=dict(title='Fixture',scenes=[dict(id='sc01',segments=[
            dict(speaker='narrator',text=source[0]),dict(speaker='keeper',text='I remember,'),dict(speaker='narrator',text='the keeper said.')])])
        selected=normalize_body(p,returning,p.chapter('loss'))
        self.assertEqual(selected['scenes'][0]['segments'][1]['voice_id'],expected)
        self.assertEqual(Project(self.config).data['voice_catalog'],p.data['voice_catalog'])
        write_json(self.root/'return.json',returning)
        self.cli('import-plan','--chapter','loss','--input','return.json')
        self.cli('validate','--chapter','loss')

    def test_missing_unknown_or_stale_local_choice_never_defaults(self):
        p=self.approved()
        proposal=read_json(self.root/'input-plan.json');proposal['scenes'][0]['segments'][1]['speaker']='keeper'
        from audiobook import normalize_body
        with self.assertRaises((ValueError,FileNotFoundError)):normalize_body(p,proposal,p.chapter('arrival'))
        self.accept('arrival','unapproved_key')
        with self.assertRaisesRegex(ValueError,'unapproved source-span'):normalize_body(p,proposal,p.chapter('arrival'))

    def test_local_choice_alone_cannot_create_a_new_voice_or_resolve_unknown_speaker(self):
        from director_semantic_review import validate
        from voice_stages import presented_voice
        p=self.approved();lock=p.voices['keeper']
        rows=[dict(line=2,start=0,end=5,mode='dialogue',speaker='keeper',voice_presentation='s0')]
        self.assertEqual(presented_voice(p,lock,'keeper',2,1,rows)['id'],next(r['voice']['id'] for r in lock['stages'] if r['key']=='s0'))
        with self.assertRaisesRegex(ValueError,'ambiguous'):presented_voice(p,lock,'keeper',2,1,rows+rows)
        rows[0]['speaker']='unknown'
        with self.assertRaisesRegex(ValueError,'missing'):presented_voice(p,lock,'keeper',2,1,rows)
        doc=self.book.body('arrival');line=p.source(p.chapter('arrival'))[1].splitlines()[0]
        doc['beats'][0]['spans']=[dict(line=1,start=0,end=len(line),speaker='unknown',mode='unknown',voice_presentation='s0')]
        with self.assertRaisesRegex(ValueError,'presentation choice cannot resolve'):validate(doc,p.source(p.chapter('arrival'))[1].splitlines(),warnings=[])

    def test_recorded_past_and_present_same_line_select_separate_approved_voices(self):
        (self.root/'sources/arrival.txt').write_text('The harbor was quiet.\nThe keeper replayed his younger self saying, "Stay." His present self answered, "Go."\n')
        p=self.approved()
        self.accept('arrival',[('s0','reported'),('s1','dialogue')])
        from preproduction import load_chapter
        from audiobook import normalize_body
        doc=load_chapter(p,p.chapter('arrival'))[0];lines=p.source(p.chapter('arrival'))[1].splitlines()
        segments=[]
        for span in doc['beats'][0]['spans']:
            text=lines[span['line']-1][span['start']:span['end']]
            segments.append(dict(speaker=span['speaker'],text=text.strip('"') if span['speaker']=='keeper' else text))
        body=normalize_body(p,dict(title='Fixture',scenes=[dict(id='sc01',segments=segments)]),p.chapter('arrival'))
        ids=[s['voice_id'] for s in body['scenes'][0]['segments'] if s['speaker']=='keeper']
        self.assertEqual(len(ids),2);self.assertNotEqual(*ids)
        write_json(self.root/'two-presentations.json',dict(title='Fixture',scenes=[dict(id='sc01',segments=segments)]))
        self.cli('import-plan','--chapter','arrival','--input','two-presentations.json')
        self.cli('validate','--chapter','arrival')
        # Changing an approved choice without its real review invalidates it.
        from preproduction import analysis_path
        path=analysis_path(p,'chapter','arrival');changed=read_json(path)
        next(s for s in changed['beats'][0]['spans'] if 'voice_presentation' in s)['voice_presentation']='s1'
        write_json(path,changed)
        self.cli('validate','--chapter','arrival',status=1)

    def test_missing_final_presentation_verdict_cannot_reuse_source_only_review(self):
        p=self.approved();self.accept('arrival','s0',reject_final=True)
        from audiobook import normalize_body
        proposal=read_json(self.root/'input-plan.json');proposal['scenes'][0]['segments'][1]['speaker']='keeper'
        with self.assertRaises((ValueError,FileNotFoundError)):normalize_body(p,proposal,p.chapter('arrival'))

    def test_valid_source_without_a_presentation_still_holds_voice_selection(self):
        p=self.approved();self.accept('arrival',None)
        from audiobook import normalize_body
        proposal=read_json(self.root/'input-plan.json');proposal['scenes'][0]['segments'][1]['speaker']='keeper'
        with self.assertRaisesRegex(ValueError,'missing or unapproved'):normalize_body(p,proposal,p.chapter('arrival'))

    def test_pool_needs_genuine_paired_performance_evidence_before_bible(self):
        self.prepare(presentations=True)
        self.assertTrue(self.plan['co_scene_pairs'])
        self.packet['reviews']=[r for r in self.packet['reviews'] if r['kind']!='pair'];self.save()
        result=self.admit(status=3)
        self.assertNotIn('casting_approval',result['artifacts'])
        self.assertTrue(any('ensemble' in reason for reason in result['metrics']['unresolved'].values()))

