"""Mechanical inventory is read-only and never a speech classifier."""
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from precast_preflight import scan,main
import test_precast as fixtures
from pipeline_contract import write_json


class ScanTests(unittest.TestCase):
    def doc(self):
        return dict(characters=[],beats=[dict(id='a',evidence=[dict(start_line=1,end_line=3)],
            scene=dict(roles=[dict(line=1,speaker='unknown',mode='unknown')])),
            dict(id='b',evidence=[dict(start_line=3,end_line=4)])])

    def test_collects_unknown_missing_quote_overlap_and_outside_in_one_pass(self):
        report=scan(self.doc(),'Uncertain.\n“a label”\nThree.\nFour.\nOutside.\n',{})
        for kind in ('unresolved_vocalization','missing_quote_line_assignment','scene_range_overlap','uncovered_narrative_line'):
            self.assertEqual(report['counts'][kind],1)
        self.assertFalse(report['renderable']);self.assertFalse(report['approval'])
        self.assertNotIn('a label',json.dumps(report))

    def test_explicit_narrative_quotes_are_not_reclassified_as_dialogue(self):
        doc=self.doc();doc['beats'][0]['spans']=[dict(line=2,start=0,end=9,speaker='narrator',mode='narration')]
        report=scan(doc,'Uncertain.\n“a label”\nThree.\nFour.\nOutside.\n',{})
        self.assertNotIn('missing_quote_line_assignment',report['counts'])
        self.assertIn('unresolved_vocalization',report['counts'])

    def test_grouping_and_exact_coverage_remove_only_their_own_holds(self):
        doc=self.doc();source='Uncertain.\n“a label”\nThree.\nFour.\nOutside.\n'
        report=scan(doc,source,{},grouping=[['a','b']],coverage=[dict(line=5,quote='Outside.')])
        self.assertNotIn('scene_range_overlap',report['counts']);self.assertNotIn('uncovered_narrative_line',report['counts'])
        self.assertIn('missing_quote_line_assignment',report['counts']);self.assertIn('unresolved_vocalization',report['counts'])
        self.assertFalse(report['approval'])

    def test_grouping_does_not_hide_semantic_gaps_and_output_is_bounded(self):
        doc=self.doc();doc['beats'][0]['evidence']=[dict(start_line=1,end_line=1)]
        report=scan(doc,'One.\nGap.\nThree.\nFour.\nOutside.\n',{},grouping=[['a','b']],limit=1)
        self.assertIn('grouping_semantic_gap',report['counts']);self.assertTrue(report['truncated']);self.assertEqual(len(report['findings']),1)

    def test_heading_whitespace_and_closure_follow_native_coverage_policy(self):
        doc=dict(characters=[],beats=[dict(id='a',evidence=[dict(start_line=3,end_line=3)])])
        result=scan(doc,'第十章　测试\r\n\r\nBody.\r\n（本章完）\r\n',dict(source_title_line=1))
        self.assertEqual(result['total_findings'],0);self.assertEqual(result['readiness'],'not_assessed')

    def test_bad_partitions_grouping_and_wrong_coverage_are_not_repaired(self):
        doc=self.doc();doc['beats'][0]['spans']=[dict(line=2,start=1,end=3,speaker='narrator',mode='narration')]
        result=scan(doc,'One.\n“a label”\nThree.\nFour.\nOutside.\n',{},coverage=[dict(line=5,quote='Wrong.')])
        for kind in ('span_partition','span_end_coverage','invalid_coverage_entry','uncovered_narrative_line'):self.assertIn(kind,result['counts'])
        bad=scan(doc,'One.\n“a label”\nThree.\nFour.\nOutside.\n',{},grouping=[['b','a']])
        self.assertIn('invalid_grouping',bad['counts']);self.assertIn('span_partition',bad['counts'])


class NativeTests(unittest.TestCase):
    setUp=fixtures.PrecastTests.setUp
    fixture=fixtures.PrecastTests.fixture
    run_step=fixtures.PrecastTests.run_step
    approval=fixtures.PrecastTests.approval

    def test_cli_is_byte_preserving_and_strict_native_hold_remains(self):
        p=self.fixture(unresolved=True)
        before={str(f):f.read_bytes() for f in self.book.root.rglob('*') if f.is_file()}
        output=io.StringIO()
        with patch('model_client.call_with_retries',side_effect=AssertionError('no provider')),redirect_stdout(output):
            self.assertEqual(main(['--project',str(self.book.config),'--chapters','arrival']),0)
        after={str(f):f.read_bytes() for f in self.book.root.rglob('*') if f.is_file()}
        self.assertEqual(before,after)
        report=json.loads(output.getvalue())['chapters'][0]
        self.assertIn('unresolved_vocalization',report['counts'])
        from preproduction import analysis_path
        candidate=analysis_path(p,'chapter','arrival').relative_to(self.book.root).as_posix()
        candidate_output=io.StringIO()
        with redirect_stdout(candidate_output):
            self.assertEqual(main(['--project',str(self.book.config),'--chapters','arrival','--input',candidate,'--limit','1']),0)
        self.assertEqual(json.loads(candidate_output.getvalue())['chapters'][0]['analysis_status'],'unverified_candidate')
        self.assertEqual(before,{str(f):f.read_bytes() for f in self.book.root.rglob('*') if f.is_file()})
        from precast import chapter_skeleton
        with self.assertRaisesRegex(ValueError,'unknown speaker or mode'):chapter_skeleton(p,p.chapter('arrival'),None)

    def test_stale_candidate_binding_is_not_scanned_as_current(self):
        p=self.fixture()
        from preproduction import analysis_path
        path=analysis_path(p,'chapter','arrival');doc=json.loads(path.read_text());doc['sources'][0]['sha256']='0'*64
        write_json(self.book.root/'stale.json',doc)
        output=io.StringIO()
        with redirect_stdout(output):self.assertEqual(main(['--project',str(self.book.config),'--chapters','arrival','--input','stale.json']),1)
        report=json.loads(output.getvalue());self.assertFalse(report['approval']);self.assertNotIn('chapters',report)


class CastInventoryTests(unittest.TestCase):
    def test_labels_not_people_or_voice_allocations(self):
        from precast_preflight import cast_inventory
        doc=dict(beats=[dict(spans=[],scene=dict(roles=[
            dict(line=1,speaker='short-name',mode='dialogue',to='silent observer'),
            dict(line=2,speaker='different actor',mode='dialogue'),
            dict(line=3,speaker='unknown',mode='dialogue'),dict(line=4,speaker='locked',mode='unknown')]))])
        result=cast_inventory(doc,{'locked'}, {'short-name':'locked'},32)
        self.assertEqual(result['counts'],dict(configured_speaker=1,source_addressee_only=1,unassigned_speaker=1,unresolved_mode_or_identity=2))
        self.assertFalse(result['approval'])
        self.assertTrue(next(r for r in result['labels'] if r['label']=='short-name')['declared_alias'])
        self.assertEqual(cast_inventory(doc,{'locked'},{},1)['omitted'],4)
