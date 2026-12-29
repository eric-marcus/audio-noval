"""Synthetic field decomposition; all native source/review checks remain in force."""
import copy
import json
import unittest
import io
from contextlib import redirect_stdout
from unittest.mock import patch
import test_precast as fixture
from pipeline_contract import read_json, write_json, sha256
from preproduction import BODY_KEYS, analysis_path
from execution_control import digest
import source_tasks as tasks


class SourceTaskTests(unittest.TestCase):
    setUp = fixture.PrecastTests.setUp
    run_step = fixture.PrecastTests.run_step
    approval = fixture.PrecastTests.approval
    fixture = fixture.PrecastTests.fixture

    def setup_parts(self):
        self.project = self.fixture(bom=True, indentation=True)
        self.chapter = self.project.chapter('arrival')
        doc = read_json(analysis_path(self.project, 'chapter', 'arrival'))
        self.body = {k: doc[k] for k in (*BODY_KEYS, 'closing_state') if k in doc}
        self.pack = tasks.prepare(self.project, self.chapter)
        self.refs = []
        for task in self.pack['tasks']:
            path = self.book.root / (task['group'] + '.json')
            write_json(path, dict(task_key=task['task_key'], author='one-source-author',
                                 result={k: self.body[k] for k in task['fields'] if k in self.body}))
            self.refs.append(dict(path=path.name, sha256=sha256(path.read_bytes())))

    def edit(self, index, change):
        ref = self.refs[index]; path = self.book.root / ref['path']; obj = read_json(path)
        change(obj); write_json(path, obj); ref['sha256'] = sha256(path.read_bytes())

    def test_exact_native_assembly_and_originals_unchanged(self):
        self.setup_parts(); before = self.project.source(self.chapter)[0]
        request, evidence = tasks.assemble(self.project, self.chapter, list(reversed(self.refs)))
        self.assertEqual(request['body'], self.body)
        self.assertEqual(evidence['request_sha256'], digest(request))
        self.assertFalse(evidence['native_ready'])
        self.assertEqual(before, self.project.source(self.chapter)[0])
        ref = self.run_step('source', 'arrival', request)
        source = read_json(self.book.root / ref['path'])
        self.assertIn('target', source); self.assertNotIn('semantic_review', source)
        with self.assertRaises(ValueError):
            tasks.assemble(self.project, self.chapter, self.refs[:2])

    def test_field_schema_and_prompt_are_bounded_and_disjoint(self):
        self.setup_parts()
        seen = set()
        for task in self.pack['tasks']:
            self.assertFalse(seen.intersection(task['fields'])); seen.update(task['fields'])
            self.assertLessEqual(len(task['prompt']), 24000)
            self.assertEqual(task['prompt_sha256'], sha256(task['prompt'].encode()))
            self.assertIn('L4: ', task['prompt'])
            self.assertNotIn('global artistic thesis', task['prompt'])
        self.assertEqual(seen, set(BODY_KEYS) | {'closing_state'})
        people = next(t for t in self.pack['tasks'] if t['group'] == 'people')
        self.assertNotIn('scene', people['schema']['$defs'])
        self.assertNotIn('beats', people['schema']['properties'])

    def test_duplicate_stale_hash_wrong_group_and_multi_author_rejected(self):
        self.setup_parts()
        with self.assertRaises(ValueError): tasks.assemble(self.project, self.chapter, [self.refs[0]]*3)
        bad = copy.deepcopy(self.refs); bad[0]['sha256'] = 'f'*64
        with self.assertRaises(ValueError): tasks.assemble(self.project, self.chapter, bad)
        self.edit(0, lambda r:r.update(author='other-source-author'))
        with self.assertRaisesRegex(ValueError, 'one actual author'): tasks.assemble(self.project, self.chapter, self.refs)
        self.edit(0, lambda r:r.update(author='one-source-author', task_key='a'*64))
        with self.assertRaisesRegex(ValueError, 'stale'): tasks.assemble(self.project, self.chapter, self.refs)

    def test_exact_quotes_history_and_output_schema_not_repaired_silently(self):
        self.setup_parts()
        self.edit(0, lambda r:r['result']['characters'][0]['evidence'][0].update(quote='not the source'))
        with self.assertRaisesRegex(ValueError, 'quote not found'): tasks.assemble(self.project, self.chapter, self.refs)
        self.setup_parts()
        ref = self.body['beats'][0]['evidence'][0]
        self.edit(2, lambda r:r['result'].update(threads=[dict(name='thread', status='planted', note='note', evidence=[ref],thread_id='t-'+'1'*20)]))
        with self.assertRaisesRegex(ValueError, 'thread_id'): tasks.assemble(self.project, self.chapter, self.refs)
        self.edit(2, lambda r:r['result'].update(speaker='invented'))
        with self.assertRaisesRegex(ValueError, 'field schema'): tasks.assemble(self.project, self.chapter, self.refs)

    def test_changed_source_and_overlarge_source_cannot_reuse_parts(self):
        self.setup_parts(); path = self.book.root / self.chapter['source']
        path.write_bytes(path.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError, 'stale'): tasks.assemble(self.project, self.chapter, self.refs)
        path.write_text('x'*12001)
        with self.assertRaisesRegex(ValueError, '12000'): tasks.prepare(self.project, self.chapter)

    def test_cli_exports_individual_exact_tasks_and_rolling_harness_can_assemble(self):
        self.setup_parts()
        argv=['source_tasks.py','prepare','--project',str(self.book.config),'--chapter','arrival','--output','export-pack.json']
        with patch('sys.argv',argv),redirect_stdout(io.StringIO()):tasks.main()
        from task_harness import Harness,USAGE
        h=Harness(self.project);self.addCleanup(h.close)
        manifest=read_json(self.book.root/'export-pack.manifest.json');h.add(manifest)
        refs=[]
        def worker(request):
            task=request['payload'];path=self.book.root/(task['group']+'-delegated.json')
            write_json(path,dict(task_key=task['task_key'],author='synthetic-writer',result={k:self.body[k] for k in task['fields'] if k in self.body}))
            ref=dict(path=path.name,sha256=sha256(path.read_bytes()));refs.append(ref)
            return dict(task_key=request['task_key'],state='candidate',author='synthetic-writer',provider='offline',model='fixture',
                provider_receipt='fixture',finish_reason='stop',http_status=200,usage={k:None for k in USAGE},result=ref,
                retry_after_seconds=None,model_input_bytes=None,request_sha256=None)
        report=h.run(worker,'offline-integration',slots=3)
        self.assertEqual(len(report['attempts']),3);self.assertEqual(report['accepted_units'],0)
        request,provenance=tasks.assemble(self.project,self.chapter,refs)
        self.assertEqual(request['body'],self.body);self.assertFalse(provenance['native_ready'])
        self.run_step('source','arrival',request)
        with patch('sys.argv',argv),self.assertRaisesRegex(ValueError,'already exists'):tasks.main()
