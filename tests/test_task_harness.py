"""Controlled offline scheduler/receipt tests; never contacts any model/provider."""
import copy
import json
import sys
import time
import unittest
import io
from contextlib import redirect_stdout
from unittest.mock import patch
import test_context as fixture
from pipeline_contract import write_json, sha256
import task_harness as harness


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.ContextTests(); self.case.setUp(); self.addCleanup(self.case.doCleanups)
        self.project = self.case.manual_project(); self.root = self.project.root
        self.h = harness.Harness(self.project); self.addCleanup(self.h.close)
        self.evidence = self.ref('qa.json', dict(kind='synthetic-independent-evidence'))

    def ref(self, name, obj):
        path = self.root/name; write_json(path, obj)
        return dict(path=name, sha256=sha256(path.read_bytes()))

    def add(self, count=1, deps=None):
        manifest = [dict(id=f't{i}', input=self.ref(f'input-{i}.json', dict(index=i)),
                         depends_on=(deps or {}).get(i, [])) for i in range(count)]
        self.h.add(manifest); return manifest

    def receipt(self, request, **updates):
        result = self.ref(request['task_id']+'-result.json', dict(candidate=request['task_id']))
        receipt = dict(task_key=request['task_key'], state='candidate', author='synthetic-writer',
            provider='offline-fixture', model='synthetic', provider_receipt='fixture-receipt', finish_reason='stop',
            http_status=200, usage=dict(input_tokens=10,cache_read_tokens=2,cache_miss_tokens=8,output_tokens=5,reasoning_tokens=3),
            result=result, retry_after_seconds=None, model_input_bytes=50, request_sha256='a'*64)
        receipt.update(updates); return receipt

    def test_rolling_refills_before_unrelated_slow_task_finishes(self):
        self.add(4)
        def worker(request):
            time.sleep(.28 if request['task_id']=='t0' else .025)
            return self.receipt(request)
        report = self.h.run(worker, 'synthetic-worker', slots=3)
        attempts = {r['task']:r for r in report['attempts']}
        self.assertLess(attempts['t3']['started'], attempts['t0']['finished'])
        self.assertEqual(len(attempts), 4)
        self.assertEqual(report['accepted_units'], 0)
        self.assertIsNone(report['tokens_per_accepted_unit']['input_tokens'])
        self.h.review('t1','independent-fixture','accepted',self.evidence)
        report = self.h.report()
        self.assertEqual(report['tokens_per_accepted_unit']['input_tokens'], 40)
        self.assertGreater(report['waves'][0]['worker_slot_occupancy'], 0)
        self.assertNotIn('result', report['attempts'][0]['metrics'])

    def test_unknowns_denials_truncation_and_tool_calls_are_not_candidates(self):
        self.add(6)
        def worker(req):
            i = req['payload']['index']
            if i == 5: raise RuntimeError('PRIVATE_SECRET_SOURCE_MUST_NOT_BE_LOGGED')
            if i == 0: return self.receipt(req,http_status=524,usage={k:None for k in harness.USAGE})
            if i == 1: return self.receipt(req,http_status=403)
            if i == 2: return self.receipt(req,finish_reason='length')
            if i == 3: return self.receipt(req,finish_reason='tool_calls')
            time.sleep(.03)  # Let already unrelated tasks start before this response sets cooldown.
            return self.receipt(req,http_status=429,retry_after_seconds=30)
        report = self.h.run(worker,'synthetic-worker')
        self.assertEqual([r['state'] for r in report['tasks']],['unknown','denied','truncated','invalid_output','rate_limited','unknown'])
        self.assertEqual(report['usage']['input_tokens'],dict(known_subtotal=40,unknown_attempts=2))
        self.assertNotIn('PRIVATE_SECRET',json.dumps(report))
        with self.assertRaises(ValueError):self.h.retry('t0',self.evidence)
        with self.assertRaises(ValueError):self.h.retry('t1',self.evidence)
        self.h.retry('t4',self.evidence)
        report = self.h.run(lambda r:self.fail('Retry-After must hold'), 'synthetic-worker')
        self.assertEqual(len(report['attempts']),6)

    def test_partial_success_dependency_review_and_explicit_retry(self):
        self.add(3,{2:['t0']})
        def worker(req):return self.receipt(req,finish_reason='length' if req['task_id']=='t1' else 'stop')
        report = self.h.run(worker,'synthetic-worker')
        self.assertEqual(len(report['attempts']),2)
        with self.assertRaises(ValueError):self.h.review('t0','synthetic-writer','accepted',self.evidence)
        self.h.review('t0','independent-fixture','accepted',self.evidence)
        self.h.retry('t1',self.evidence)
        report = self.h.run(self.receipt,'synthetic-worker')
        self.assertEqual(len(report['attempts']),4)  # t0 preserved; only t1 retried plus newly released t2.
        self.assertEqual([r['task'] for r in report['attempts']].count('t0'),1)
        self.assertEqual(report['events'][-1]['kind'],'explicit_retry')
        self.h.review('t1','independent-fixture','rejected',self.evidence)
        self.assertEqual(next(r['state'] for r in self.h.report()['tasks'] if r['id']=='t1'),'rejected')

    def test_interrupted_attempt_held_until_external_terminal_receipt(self):
        self.add(); row = self.h.db.execute('SELECT * FROM tasks').fetchone()
        with self.h.db:
            self.h.db.execute("UPDATE tasks SET state='running'")
            self.h.db.execute("INSERT INTO attempts(task,started,state) VALUES('t0',?,'running')",(time.time(),))
        report=self.h.run(lambda r:self.fail('must not duplicate interrupted work'),'synthetic-worker')
        self.assertEqual(report['tasks'][0]['state'],'unknown')
        self.assertEqual(report['attempts'][0]['metrics']['error_class'],'coordinator_interrupted')
        req=dict(task_id='t0',task_key=row['key'],payload={})
        receipt=self.receipt(req)
        self.h.resolve('t0',self.ref('late-receipt.json',receipt))
        self.assertEqual(self.h.report()['tasks'][0]['state'],'candidate')
        self.assertTrue(self.h.report()['attempts'][0]['metrics']['resolved_after_unknown'])
        self.h.review('t0','independent-fixture','accepted',self.evidence)
        self.assertEqual(self.h.report()['accepted_units'],1)

    def test_hash_changes_manifest_duplicates_cycles_and_coordinator_lock(self):
        manifest=self.add(2,{1:['t0']})
        with self.assertRaises(ValueError):self.h.add([dict(manifest[0],id='new-id')])
        cyclic=copy.deepcopy(manifest);cyclic[0]['depends_on']=['t1']
        with self.assertRaises(ValueError):self.h.add(cyclic)
        with self.h.lock():
            with self.assertRaisesRegex(ValueError,'another coordinator'):
                with self.h.lock():pass
        self.h.run(self.receipt,'synthetic-worker')
        row=self.h.db.execute("SELECT metrics FROM attempts WHERE task='t0'").fetchone()
        path=json.loads(row['metrics'])['result']['path'];(self.root/path).write_text('changed')
        with self.assertRaisesRegex(ValueError,'changed'):self.h.review('t0','independent-fixture','accepted',self.evidence)
        (self.root/manifest[1]['input']['path']).write_text('changed')
        with self.assertRaisesRegex(ValueError,'changed'):self.h.add(manifest)

    def test_bounded_subprocess_worker_and_unknown_timeout_no_provider(self):
        self.add()
        # A local executable fixture only; no requests, credentials or provider libraries.
        script=self.root/'offline-worker.py'
        script.write_text('import sys,time\nrequest=sys.stdin.read()\ntime.sleep(.15)\nprint("{}")\n')
        worker=harness.command_worker([sys.executable,str(script)],.01)
        report=self.h.run(worker,'synthetic-timeout')
        self.assertEqual(report['tasks'][0]['state'],'unknown')
        self.assertEqual(report['attempts'][0]['metrics']['error_class'],'worker_timeout')
        self.assertIsNone(report['attempts'][0]['metrics']['usage']['input_tokens'])
        with self.assertRaises(ValueError):self.h.run(worker,'key',slots=4)

    def test_receipt_usage_subsets_and_candidate_binding(self):
        self.add();row=self.h.db.execute('SELECT * FROM tasks').fetchone()
        req=dict(task_id='t0',task_key=row['key'],payload={})
        receipt=self.receipt(req)
        self.assertEqual(self.h.normalize(row,dict(receipt,author='编剧甲'))[0],'candidate')
        for field,value in [('task_key','wrong'),('finish_reason','tool_calls'),('usage',dict(receipt['usage'],reasoning_tokens=6))]:
            bad=dict(receipt,**{field:value})
            if field=='finish_reason':self.assertEqual(self.h.normalize(row,bad)[0],'invalid_output')
            else:
                with self.assertRaises(ValueError):self.h.normalize(row,bad)
        self.h.run(self.receipt,'synthetic-worker')
        self.h.review('t0','independent-fixture','accepted',self.evidence)
        result=json.loads(self.h.db.execute('SELECT metrics FROM attempts').fetchone()['metrics'])['result']
        (self.root/result['path']).write_text('changed-after-review')
        with self.assertRaisesRegex(ValueError,'changed'):self.h.report()

    def test_rate_limit_pauses_new_admission_and_start_interval_is_respected(self):
        self.add(2)
        report=self.h.run(lambda r:self.receipt(r,http_status=429,retry_after_seconds=30),'synthetic-worker',slots=1)
        self.assertEqual(len(report['attempts']),1)
        self.assertEqual(report['tasks'][1]['state'],'queued')
        self.assertGreater(report['next_admission_at'],time.time())
        # Separate fresh fixture tests fixed minimum interval, not a bypass of the 429 checkpoint.
        other=self.root/'other-project.json'
        from pipeline_contract import read_json,Project
        data=read_json(self.case.config);data['output_dir']='other-artifacts';data['preproduction']['bible']='other-artifacts/preproduction/final_bible.json';write_json(other,data)
        h=harness.Harness(Project(other));self.addCleanup(h.close)
        manifest=[dict(id=f'i{i}',input=self.ref(f'interval-{i}.json',dict(index=i)),depends_on=[]) for i in range(2)]
        h.add(manifest);report=h.run(self.receipt,'synthetic-worker',slots=2,interval=.03)
        self.assertGreaterEqual(report['attempts'][1]['started']-report['attempts'][0]['started'],.025)

    def test_report_bounds_detail_but_aggregates_all_attempts(self):
        self.add(9);self.h.run(self.receipt,'synthetic-worker')
        report=self.h.report(2)
        self.assertEqual(report['counts']['attempts'],9)
        self.assertEqual(len(report['attempts']),2)
        self.assertEqual(report['omitted']['attempts'],7)
        self.assertEqual(report['usage']['input_tokens']['known_subtotal'],90)

    def test_cli_executes_exact_local_worker_config_without_provider(self):
        self.add()
        template=self.receipt(dict(task_id='t0',task_key='dynamic'))
        template['usage']={k:None for k in harness.USAGE}
        script=self.root/'offline-receipt-worker.py'
        script.write_text('import sys,json\nrequest=json.load(sys.stdin)\nr='+repr(template)+'\nr["task_key"]=request["task_key"]\nprint(json.dumps(r))\n')
        code_ref=dict(path=script.name,sha256=sha256(script.read_bytes()))
        write_json(self.root/'worker.json',dict(argv=[sys.executable,str(script)],files=[code_ref]))
        argv=['task_harness.py','run','--project',str(self.case.config),'--worker-argv','worker.json']
        output=io.StringIO()
        with patch('sys.argv',argv),redirect_stdout(output):harness.main()
        report=json.loads(output.getvalue())
        self.assertEqual(report['tasks'][0]['state'],'candidate')
        self.assertEqual(report['accepted_units'],0)
        self.assertEqual(report['usage']['input_tokens']['unknown_attempts'],1)
        script.write_text('changed')
        with patch('sys.argv',argv),self.assertRaisesRegex(ValueError,'changed'):harness.main()

    def test_existing_unrecognized_ledger_is_never_reinitialized(self):
        from types import SimpleNamespace
        import sqlite3
        output=self.root/'unrecognized';output.mkdir()
        path=output/'.task-harness.sqlite3'
        db=sqlite3.connect(path);db.execute('CREATE TABLE private_existing(value TEXT)');db.commit();db.close()
        before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'unrecognized'):
            harness.Harness(SimpleNamespace(output=output,id='other'))
        self.assertEqual(path.read_bytes(),before)
