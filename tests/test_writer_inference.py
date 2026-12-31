"""Offline scoped policy and actual request bindings, no provider access."""
import copy
import json
import unittest
import test_task_harness as fixture
from execution_control import digest
from writer_inference import request

class WriterInference(unittest.TestCase):
    setUp=fixture.HarnessTests.setUp
    ref=fixture.HarnessTests.ref
    receipt=fixture.HarnessTests.receipt
    def spec(self):
        return dict(provider='adaption',body=dict(model='configured-deepseek',messages=[dict(role='user',content='Synthetic exact source pack')],max_tokens=1024,temperature=.7,stream=False,response_format={'type':'json_object'}),task_class='bounded_writer',target_ids=['L1:0-2'],risk_flags=[],policy=None)
    def policy(self,spec):
        scope=dict(provider='adaption',model=spec['body']['model'],task_class=spec['task_class'],target_ids=spec['target_ids'],effort='none')
        evaluation=self.ref('evaluation.json',dict(scope_sha256=digest(scope),quality_pass=True,serious_errors=0,reviewer="independent",decision="approved"))
        return self.ref('policy.json',dict(version='writer-inference/1',**scope,author='writer',reviewer='independent',decision='approved',evaluation=evaluation))
    def test_default_qc_gated_none_and_risk_default(self):
        spec=self.spec();body,_=request(self.project,spec)
        self.assertNotIn('reasoning_effort',body)
        spec['policy']=self.policy(spec);body,_=request(self.project,spec)
        self.assertEqual(body.pop('reasoning_effort'),'none');self.assertEqual(body,spec['body'])
        spec['risk_flags']=['ambiguous_receiver'];body,_=request(self.project,spec)
        self.assertNotIn('reasoning_effort',body)
        for change in ('tools','tool_choice'):
            bad=copy.deepcopy(spec);bad['body'][change]=[]
            with self.assertRaises(ValueError):request(self.project,bad)
    def test_actual_harness_request_and_metrics(self):
        spec=self.spec();spec['policy']=self.policy(spec)
        self.h.add([dict(id='writer',input=self.ref('pack.json',dict(writer_inference=spec)),depends_on=[],provider='adaption')])
        body,_=request(self.project,spec);wire=self.ref('wire.json',body)
        def worker(req):
            self.assertEqual(req['inference_request'],body)
            return self.receipt(req,provider='adaption',model=body['model'],request_sha256=wire['sha256'],request_evidence=wire)
        report=self.h.run(worker,'offline-config')
        self.assertEqual(report['tasks'][0]['state'],'candidate')
        self.assertEqual(report['attempts'][0]['metrics']['inference']['effort'],'none')
        self.assertNotIn('request_evidence',report['attempts'][0]['metrics'])
        self.assertEqual(report['accepted_units'],0)
        self.assertEqual(report['inference_cohorts'][0]['attempts'],1)
        self.assertEqual(report['inference_cohorts'][0]['accepted_tasks'],0)
        self.h.run(lambda req:self.fail('must not duplicate candidate dispatch'),'offline-config')
    def test_scope_and_quality_holds_before_worker(self):
        for kind in ('no_qa','wrong_scope','same_reviewer','rejected','serious'):
            spec=self.spec();spec['policy']=self.policy(spec)
            from pipeline_contract import read_json
            policy=read_json(self.root/'policy.json')
            if kind=='no_qa':policy['evaluation']['sha256']='a'*64
            elif kind=='same_reviewer':policy['reviewer']=policy['author']
            elif kind=='rejected':policy['decision']='rejected'
            elif kind=='wrong_scope':spec['target_ids']=['L99:0-2']
            else:
                evaluation=read_json(self.root/'evaluation.json');evaluation['serious_errors']=1
                policy['evaluation']=self.ref('evaluation.json',evaluation)
            spec['policy']=self.ref('policy.json',policy)
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                self.h.add([dict(id=kind,input=self.ref(kind+'.json',dict(writer_inference=spec)),depends_on=[],provider='adaption')])
    def test_wire_mismatch_is_unknown_and_not_replayed(self):
        spec=self.spec();spec['policy']=self.policy(spec)
        self.h.add([dict(id='writer',input=self.ref('pack.json',dict(writer_inference=spec)),depends_on=[],provider='adaption')])
        body,_=request(self.project,spec);body.pop('reasoning_effort')
        wire=self.ref('wire.json',body)
        self.h.run(lambda req:self.receipt(req,provider='adaption',model=body['model'],request_sha256=wire['sha256'],request_evidence=wire),'offline-config')
        self.assertEqual(self.h.report()['tasks'][0]['state'],'unknown')
        self.h.run(lambda req:self.fail('must not replay unknown'),'offline-config')

    def test_policy_refs_revalidated_before_dispatch_and_candidate_acceptance(self):
        spec=self.spec();spec['policy']=self.policy(spec)
        self.h.add([dict(id='writer',input=self.ref('pack.json',dict(writer_inference=spec)),depends_on=[],provider='adaption')])
        body,_=request(self.project,spec);wire=self.ref('wire.json',body)
        self.h.run(lambda req:self.receipt(req,provider='adaption',model=body['model'],request_sha256=wire['sha256'],request_evidence=wire),'offline')
        (self.root/'evaluation.json').write_text('{}')
        with self.assertRaises(ValueError):self.h.review('writer','independent','accepted',self.evidence)

    def test_duplicate_wire_keys_are_not_equivalent_requests(self):
        from writer_inference import wire_matches
        with self.assertRaises(ValueError):wire_matches(b'{"model":"wrong","model":"right"}',{'model':'right'})
