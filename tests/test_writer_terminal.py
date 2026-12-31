"""Synthetic HTTP200 writer terminal receipts; no providers or native approvals."""
import copy
import json
import unittest
import test_task_harness as fixtures
import task_harness as harness


class WriterTerminal(unittest.TestCase):
    setUp=fixtures.HarnessTests.setUp
    ref=fixtures.HarnessTests.ref
    receipt=fixtures.HarnessTests.receipt

    def contract(self,strict=True):
        value=dict(collection='items',id_field='id',target_ids=['L1:0-2','L2:0-2'],
                   required_fields=['text','intent','risk'],empty_string_fields=['risk'])
        if strict:value['output_schema']='writer-items/1'
        return value

    def valid(self):
        return dict(items=[dict(id=k,text='synthetic words',intent='restrained narration',risk='') for k in self.contract()['target_ids']])

    def install(self,strict=True):
        self.h.add([dict(id='writer',input=self.ref('input.json',dict(scenes=[],targets=self.contract()['target_ids'])),
                         depends_on=[],result_contract=self.contract(strict))])
        return self.h.db.execute('SELECT * FROM tasks').fetchone()

    def test_existing_bound_echo_and_length_are_terminal_not_assets(self):
        row=self.install(strict=False);request=dict(task_id='writer',task_key=row['key'])
        raw=harness.capture_response(self.project,b'{"scenes":[],"targets":[]}')
        state,m=self.h.normalize(row,self.receipt(request,result=raw))
        self.assertEqual(state,'invalid_output')
        state,m=self.h.normalize(row,self.receipt(request,finish_reason='length',result=raw))
        self.assertEqual((state,m['error_class']),('truncated','output_length'))

    def test_strict_schema_rejects_echo_reordering_types_extras_and_incomplete(self):
        row=self.install();request=dict(task_id='writer',task_key=row['key']);valid=self.valid()
        values=[(dict(scenes=[],targets=[]),'missing_collection'),
                (dict(items=valid['items'][::-1]),'target_order'),
                (dict(items=[dict(valid['items'][0],intent={}),valid['items'][1]]),'field_type'),
                (dict(items=[dict(valid['items'][0],text=3),valid['items'][1]]),'field_type'),
                (dict(items=valid['items'],targets=[]),'unexpected_fields'),
                (dict(items=[dict(valid['items'][0],speaker='invented'),valid['items'][1]]),'unexpected_fields'),
                (dict(items=valid['items'][:1]),'target_count'),
                (dict(items=[valid['items'][0]]*2),'target_ids')]
        for i,(value,reason) in enumerate(values):
            with self.subTest(reason=reason):
                state,m=self.h.normalize(row,self.receipt(request,result=self.ref(str(i)+'.json',value)))
                self.assertEqual(state,'invalid_output');self.assertEqual(m['output_validation_reason'],reason)
        state,_=self.h.normalize(row,self.receipt(request,result=self.ref('valid.json',valid)))
        self.assertEqual(state,'candidate')

    def test_length_malformed_and_echo_keep_distinct_reasons_raw_and_usage(self):
        row=self.install();raw=harness.capture_response(self.project,b'{"items":[')
        self.h.run(lambda req:self.receipt(req,finish_reason='length',result=raw,response_evidence=raw), 'fixture')
        report=self.h.report();self.assertEqual(report['tasks'][0]['state'],'truncated')
        metrics=json.loads(self.h.db.execute('SELECT metrics FROM attempts').fetchone()[0])
        self.assertEqual(metrics['output_validation_reason'],'malformed_json')
        self.assertEqual(metrics['error_class'],'output_length')
        self.assertEqual(metrics['finish_reason'],'length')
        self.assertEqual(metrics['usage']['reasoning_tokens'],3)
        self.assertEqual(harness.read_ref(self.project,metrics['response_evidence']),b'{"items":[')
        self.assertEqual(metrics['result_bytes'],10)
        self.assertEqual(report['accepted_units'],0)
        self.h.run(lambda r:self.fail('terminal hold cannot automatically replay'),'fixture')
        self.h.retry('writer',self.evidence)
        self.h.run(lambda req:self.receipt(req,result=self.ref('valid.json',self.valid())),'fixture')
        self.assertEqual(self.h.report()['tasks'][0]['state'],'candidate')
        self.assertEqual(len(self.h.report()['attempts']),2)
        self.assertEqual(self.h.report()['accepted_units'],0)

    def test_stop_malformed_missing_result_and_unknown_remain_distinct(self):
        row=self.install();req=dict(task_id='writer',task_key=row['key'])
        raw=harness.capture_response(self.project,b'{"items":[')
        for result,reason in ((raw,'malformed_json'),(None,'missing_result')):
            state,m=self.h.normalize(row,self.receipt(req,result=result))
            self.assertEqual(state,'invalid_output');self.assertEqual(m['output_validation_reason'],reason)
        self.h.run(lambda req:self.receipt(req,http_status=524,result=raw,response_evidence=raw),'fixture')
        self.assertEqual(self.h.report()['tasks'][0]['state'],'unknown')
        with self.assertRaises(ValueError):self.h.retry('writer',self.evidence)
        self.h.run(lambda r:self.fail('unknown cannot automatically replay'),'fixture')

    def test_schema_is_opt_in_and_immutable(self):
        legacy=self.contract(strict=False);value=self.valid();value['items'].reverse()
        value['items'][0]['intent']={};value['extra']='legacy'
        self.assertTrue(harness.complete_result(json.dumps(value),legacy))
        strict=self.contract();harness.result_contract(strict)
        for mutate in (lambda c:c.update(output_schema='invented'),lambda c:c.update(collection='scenes'),
                       lambda c:c.update(required_fields=['text'])):
            bad=copy.deepcopy(strict);mutate(bad)
            with self.assertRaises(ValueError):harness.result_contract(bad)
        self.install()
        with self.assertRaises(ValueError):self.h.add([dict(id='writer',input=self.ref('input.json',dict(scenes=[],targets=strict['target_ids'])),depends_on=[],result_contract=legacy)])

    def test_valid_control_and_policy_denial_cannot_be_promoted(self):
        self.install();self.h.run(lambda req:self.receipt(req,result=self.ref('good.json',self.valid())),'fixture')
        self.assertEqual(self.h.report()['tasks'][0]['state'],'candidate')
        self.assertEqual(self.h.report()['accepted_units'],0)
        self.h.run(lambda r:self.fail('candidate dispatch must not duplicate'),'fixture')
        row=self.h.db.execute('SELECT * FROM tasks').fetchone()
        state,_=self.h.normalize(row,self.receipt(dict(task_id='writer',task_key=row['key']),http_status=403,
            result=self.ref('denied-valid.json',self.valid())))
        self.assertEqual(state,'denied')

    def test_duplicate_fields_and_empty_or_nonstring_risk_stay_invalid(self):
        row=self.install();req=dict(task_id='writer',task_key=row['key'])
        duplicate=b'{"items":[],"items":[]}'
        state,m=self.h.normalize(row,self.receipt(req,result=harness.capture_response(self.project,duplicate)))
        self.assertEqual((state,m['output_validation_reason']),('invalid_output','malformed_json'))
        for value in (None,[],False,'   '):
            bad=self.valid();bad['items'][0]['risk']=value
            state,_=self.h.normalize(row,self.receipt(req,result=self.ref('bad-risk.json',bad)))
            self.assertEqual(state,'invalid_output')
