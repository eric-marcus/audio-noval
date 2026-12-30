"""Offline provider isolation and evidence recovery; no provider adapters."""
import json
import sys
import time
import unittest
from unittest.mock import patch
import test_task_harness as fixtures
import task_harness as harness


class ProviderHarnessTests(unittest.TestCase):
    setUp=fixtures.HarnessTests.setUp
    ref=fixtures.HarnessTests.ref
    receipt=fixtures.HarnessTests.receipt

    def manifest(self):
        rows=[dict(id=f't{i}',input=self.ref(f'input-{i}.json',dict(index=i)),depends_on=[],
                   provider=('economy' if i<2 else 'flash')) for i in range(3)]
        self.h.add(rows);return rows

    def answer(self,req,**updates):
        return self.receipt(req,provider=req['provider'],**updates)

    def test_provider_cooldown_survives_restart_without_blocking_other_queue(self):
        rows=self.manifest()
        report=self.h.run(lambda r:self.answer(r,http_status=429,retry_after_seconds=60)
                          if r['provider']=='economy' else self.answer(r),'fixture',slots=1)
        self.assertEqual([r['state'] for r in report['tasks']],['rate_limited','queued','candidate'])
        other=harness.Harness(self.project);self.addCleanup(other.close)
        other.retry('t0',self.evidence)
        other.run(lambda r:self.fail('provider cooldown must survive restart'),'fixture')
        with self.assertRaises(ValueError):other.add([dict(rows[0],provider='flash')])
        with self.assertRaises(ValueError):other.add([dict(rows[0],id='bypass',provider='flash')])

    def test_one_inflight_per_provider_and_unrelated_provider_refills(self):
        self.manifest()
        report=self.h.run(lambda r:(time.sleep(.05),self.answer(r))[1],'fixture',slots=3)
        attempts={r['task']:r for r in report['attempts']}
        self.assertGreaterEqual(attempts['t1']['started'],attempts['t0']['finished'])
        self.assertLess(attempts['t2']['started'],attempts['t0']['finished'])

    def test_quota_reset_and_missing_reset_hold_provider_not_other_tasks(self):
        self.manifest();now=time.time()
        self.h.run(lambda r:self.answer(r,http_status=429,error_code='insufficient_quota',quota_reset_at=now+3600)
                   if r['provider']=='economy' else self.answer(r),'fixture',slots=1)
        self.assertEqual(self.h.report()['tasks'][0]['state'],'quota_limited')
        self.h.retry('t0',self.evidence)
        self.h.run(lambda r:self.fail('quota reset is in future'),'fixture')
        self.h.quota_reset('economy',self.ref('reset.json',dict(provider='economy',available_at=now-1)))
        report=self.h.run(self.answer,'fixture',slots=1)
        self.assertEqual(report['counts']['states'],{'candidate':3})

    def test_known_policy_denial_and_terminal_malformed_are_not_unknown(self):
        rows=self.manifest()
        raw=harness.capture_response(self.project,b'{"partial":')
        def worker(req):
            if req['task_id']=='t0':return self.answer(req,http_status=403,error_code='aliyun_audit_blocked',response_evidence=raw)
            return self.answer(req,state='invalid_output',result=None,response_evidence=raw,
                usage=dict(input_tokens=10,cache_read_tokens=None,cache_miss_tokens=None,output_tokens=2600,reasoning_tokens=2593))
        report=self.h.run(worker,'fixture',slots=1)
        self.assertEqual([r['state'] for r in report['tasks']],['denied','invalid_output','invalid_output'])
        with self.assertRaises(ValueError):self.h.retry('t0',self.evidence)
        with self.assertRaises(ValueError):self.h.add([dict(rows[0],id='reroute',provider='flash')])
        self.h.quota_reset('economy',self.ref('reset.json',dict(provider='economy',available_at=time.time())))
        self.h.run(lambda r:self.fail('policy rejection cannot be retried'),'fixture')
        self.assertNotIn(raw['path'],json.dumps(report))

    def test_provider_receipt_mismatch_is_unknown_and_output_is_private(self):
        self.manifest()
        report=self.h.run(lambda r:self.receipt(r,provider='wrong-provider'),'fixture',slots=1)
        self.assertEqual(report['counts']['states'],{'unknown':3})

    def test_malformed_worker_stdout_saved_before_parse_without_shared_text(self):
        fixtures.HarnessTests.add(self)
        worker=harness.command_worker([sys.executable,'-c','print("PRIVATE_MALFORMED_BODY")'],2,
                                      project=self.project)
        report=self.h.run(worker,'fixture')
        self.assertEqual(report['tasks'][0]['state'],'unknown')
        self.assertNotIn('PRIVATE_MALFORMED',json.dumps(report))
        metrics=json.loads(self.h.db.execute('SELECT metrics FROM attempts').fetchone()[0])
        self.assertIn(b'PRIVATE_MALFORMED_BODY',harness.read_ref(self.project,metrics['worker_output']))

    def test_configured_provider_parallelism_and_pacing_persist(self):
        self.manifest()
        report=self.h.run(lambda r:(time.sleep(.1),self.answer(r))[1],'fixture',slots=3,
                          provider_limits={'economy':{'slots':2,'interval':.02}})
        attempts={r['task']:r for r in report['attempts']}
        self.assertLess(attempts['t1']['started'],attempts['t0']['finished'])
        self.assertGreaterEqual(attempts['t1']['started']-attempts['t0']['started'],.018)
        other=harness.Harness(self.project);self.addCleanup(other.close)
        control=other.db.execute("SELECT * FROM providers WHERE id='economy'").fetchone()
        self.assertEqual(control['slots'],2)
        self.assertEqual(control['interval'],.02)

    def test_no_reset_stays_held_and_quota_reset_does_not_erase_rate_limit(self):
        self.manifest()
        self.h.run(lambda r:self.answer(r,http_status=429,error_code='insufficient_quota')
                   if r['provider']=='economy' else self.answer(r),'fixture',slots=1)
        self.h.retry('t0',self.evidence)
        self.h.run(lambda r:self.fail('unknown quota reset must hold'),'fixture')
        with self.h.db:self.h.db.execute("UPDATE providers SET not_before=? WHERE id='economy'",(time.time()+60,))
        self.h.quota_reset('economy',self.ref('reset.json',dict(provider='economy',available_at=time.time())))
        self.h.run(lambda r:self.fail('quota observation cannot erase rate cooldown'),'fixture')

    def test_exact_target_contract_rejects_empty_clipped_duplicate_missing_or_extra(self):
        contract=dict(collection='items',id_field='id',target_ids=['a','b'],required_fields=['text','emotion'])
        row=dict(id='target',input=self.ref('targets.json',dict(targets=['a','b'])),depends_on=[],provider='economy',result_contract=contract)
        self.h.add([row]);saved=self.h.db.execute('SELECT * FROM tasks').fetchone()
        request=dict(task_id='target',task_key=saved['key'])
        valid=dict(items=[dict(id=i,text='synthetic',emotion='quiet') for i in ['a','b']])
        for value in [b'',b'{"items":[',json.dumps(dict(items=valid['items'][:1])).encode(),
                      json.dumps(dict(items=[valid['items'][0]]*2)).encode(),
                      json.dumps(dict(items=[dict(id='a',text='x'),valid['items'][1]])).encode(),
                      json.dumps(dict(items=valid['items']+[dict(id='c',text='x',emotion='quiet')])).encode()]:
            raw=harness.capture_response(self.project,value)
            state,metrics=self.h.normalize(saved,self.receipt(request,provider='economy',result=raw))
            self.assertEqual(state,'invalid_output')
            self.assertEqual(metrics['usage']['reasoning_tokens'],3)
        state,_=self.h.normalize(saved,self.receipt(request,provider='economy',result=self.ref('complete.json',valid)))
        self.assertEqual(state,'candidate')
        state,_=self.h.normalize(saved,self.receipt(request,provider='economy',result=None))
        self.assertEqual(state,'invalid_output')
        with self.assertRaises(ValueError):self.h.add([dict(row,result_contract=dict(contract,target_ids=['a']))])

    def test_native_span_ids_and_required_empty_risk_are_complete_not_optional(self):
        contract=dict(collection='items',id_field='id',target_ids=['L1:0-2','L3:4-9'],
                      required_fields=['text','risk'],empty_string_fields=['risk'])
        harness.result_contract({k:v for k,v in contract.items() if k!='empty_string_fields'})
        task=dict(id='native-targets',input=self.ref('native-targets.json',{}),depends_on=[],
                  provider='economy',result_contract=contract)
        self.h.add([task]);saved=self.h.db.execute('SELECT * FROM tasks').fetchone()
        request=dict(task_id=task['id'],task_key=saved['key'])
        valid=dict(items=[dict(id='L1:0-2',text='等等',risk=''),dict(id='L3:4-9',text='明天再走吧',risk='需要复核')])
        state,_=self.h.normalize(saved,self.receipt(request,provider='economy',result=self.ref('native-valid.json',valid)))
        self.assertEqual(state,'candidate')
        for value in (None,42,False,[],{},'   '):
            invalid=dict(items=[dict(valid['items'][0],risk=value),valid['items'][1]])
            with self.subTest(value=value):
                state,_=self.h.normalize(saved,self.receipt(request,provider='economy',result=self.ref('native-invalid.json',invalid)))
                self.assertEqual(state,'invalid_output')
        missing=dict(valid['items'][0]);missing.pop('risk')
        for rows in ([missing,valid['items'][1]], [valid['items'][0]]*2,
                     [valid['items'][0]], [dict(valid['items'][0],id='L1:0-3'),valid['items'][1]],
                     [dict(valid['items'][0],text=''),valid['items'][1]]):
            self.assertFalse(harness.complete_result(json.dumps(dict(items=rows)),contract))
        self.assertFalse(harness.complete_result('{"items":[{"id":"L1:0-2","text":"x","risk":"","risk":""}]}',dict(contract,target_ids=['L1:0-2'])))
        # Immutable existing contracts cannot silently acquire different semantics.
        with self.assertRaisesRegex(ValueError,'immutable manifest'):
            self.h.add([dict(task,result_contract={k:v for k,v in contract.items() if k!='empty_string_fields'})])

    def test_contract_empty_string_option_is_explicit_bounded_and_required(self):
        old=dict(collection='items',id_field='id',target_ids=['a'],required_fields=['risk'])
        value=json.dumps(dict(items=[dict(id='a',risk='')]))
        self.assertFalse(harness.complete_result(value,old))
        harness.result_contract(old)
        self.assertTrue(harness.complete_result(value,dict(old,empty_string_fields=['risk'])))
        for option in (['missing'],['risk','risk'],'risk',[1],None):
            with self.subTest(option=option),self.assertRaises(ValueError):
                harness.result_contract(dict(old,empty_string_fields=option))
        for key,values in (('target_ids',['L1:0-2','L1:0-2']),('target_ids',['L1:0-2\n']),
                           ('target_ids',['../L1:0-2']),('target_ids',['x'*81]),
                           ('required_fields',['risk:scope'])):
            with self.subTest(key=key,values=values),self.assertRaises(ValueError):
                harness.result_contract(dict(old,**{key:values}))

    def test_provider_bound_timeout_stays_unknown_and_cannot_switch(self):
        rows=self.manifest()
        self.h.run(lambda r:self.answer(r,http_status=524),'fixture',slots=1)
        with self.assertRaises(ValueError):self.h.retry('t0',self.evidence)
        with self.assertRaises(ValueError):self.h.add([dict(rows[0],id='copy',provider='flash')])
        # Changing dependencies is not a way to reroute the held request.
        with self.assertRaises(ValueError):self.h.add([rows[2],dict(rows[0],id='copy',provider='flash',depends_on=['t2'])])

    def test_actual_cli_provider_config_contract_and_private_stdout_evidence(self):
        from contextlib import redirect_stdout
        import io
        contract=dict(collection='items',id_field='id',target_ids=['L1:0-2'],required_fields=['text','risk'],empty_string_fields=['risk'])
        manifest=[dict(id='cli',input=self.ref('cli-input.json',{}),depends_on=[],provider='economy',result_contract=contract)]
        self.h.add(manifest)
        template=self.receipt(dict(task_id='cli',task_key='dynamic'),provider='economy',result=self.ref('cli-complete.json',dict(items=[dict(id='L1:0-2',text='等等',risk='')])) )
        script=self.root/'offline-provider.py'
        script.write_text('import sys,json\nr=json.load(sys.stdin)\nassert r["provider"]=="economy"\nassert r["result_contract"]["target_ids"]==["L1:0-2"]\nassert r["result_contract"]["empty_string_fields"]==["risk"]\nout='+repr(template)+'\nout["task_key"]=r["task_key"]\nprint(json.dumps(out))\n')
        self.ref('cli-worker.json',dict(argv=[sys.executable,str(script)],files=[dict(path=script.name,sha256=harness.sha256(script.read_bytes()))],
                                      providers={'economy':dict(slots=2,interval=0)}))
        output=io.StringIO()
        with patch('sys.argv',['task_harness.py','run','--project',str(self.case.config),'--worker-argv','cli-worker.json']),redirect_stdout(output):harness.main()
        report=json.loads(output.getvalue())
        self.assertEqual(report['counts']['states'],{'candidate':1})
        metrics=json.loads(self.h.db.execute('SELECT metrics FROM attempts').fetchone()[0])
        self.assertEqual(json.loads(harness.read_ref(self.project,metrics['worker_output']))['provider'],'economy')
        self.assertNotIn(metrics['worker_output']['path'],output.getvalue())
        (self.root/metrics['worker_output']['path']).write_bytes(b'changed')
        with self.assertRaises(ValueError):self.h.review('cli','independent-fixture','accepted',self.evidence)

    def test_worker_timeout_retains_partial_stdout_and_cannot_retry(self):
        fixtures.HarnessTests.add(self)
        worker=harness.command_worker([sys.executable,'-c','import time;print("OFFLINE_PREFIX",flush=True);time.sleep(2)'],.2,project=self.project)
        report=self.h.run(worker,'fixture')
        self.assertEqual(report['tasks'][0]['state'],'unknown')
        metrics=json.loads(self.h.db.execute('SELECT metrics FROM attempts').fetchone()[0])
        self.assertEqual(metrics['error_class'],'worker_timeout')
        self.assertIn(b'OFFLINE_PREFIX',harness.read_ref(self.project,metrics['worker_output']))
        self.assertFalse(metrics['worker_output_truncated'])
        with self.assertRaises(ValueError):self.h.retry('t0',self.evidence)

    def test_v1_migration_preserves_historical_attempt_and_legacy_binding(self):
        import sqlite3
        from types import SimpleNamespace
        output=self.root/'legacy';output.mkdir()
        project=SimpleNamespace(output=output,root=self.root,id=self.project.id)
        db=sqlite3.connect(output/'.task-harness.sqlite3')
        db.executescript('''
        CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE tasks(id TEXT PRIMARY KEY,key TEXT UNIQUE,input TEXT,deps TEXT,state TEXT,not_before REAL DEFAULT 0);
        CREATE TABLE attempts(id INTEGER PRIMARY KEY,task TEXT,started REAL,finished REAL,queue_ms REAL,worker_key TEXT,state TEXT,metrics TEXT,wave INTEGER);
        PRAGMA user_version=1;
        ''')
        ref=self.ref('legacy-input.json',dict(legacy=True))
        key=harness.digest([project.id,ref['sha256'],[]])
        db.execute('INSERT INTO metadata VALUES(?,?)',('project_id',project.id))
        db.execute('INSERT INTO tasks(id,key,input,deps,state) VALUES(?,?,?,?,?)',('legacy',key,json.dumps(ref),'[]','unknown'))
        db.execute("INSERT INTO attempts(task,state,metrics) VALUES('legacy','unknown',?)",(json.dumps(dict(usage={k:None for k in harness.USAGE},error_class='worker_timeout')),))
        db.commit();db.close()
        h=harness.Harness(project);self.addCleanup(h.close)
        report=h.report();self.assertEqual(report['counts']['attempts'],1)
        self.assertEqual(report['tasks'][0]['key'],key)
        self.assertEqual(report['tasks'][0]['state'],'unknown')
        self.assertIsNone(report['tasks'][0]['provider'])
        self.assertEqual(h.db.execute('PRAGMA user_version').fetchone()[0],2)
        h.run(lambda r:self.fail('migration must not repeat unknown work'),'fixture')
