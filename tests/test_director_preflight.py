import copy,unittest
from director_preflight import scan,delta,focus
class PreflightTests(unittest.TestCase):
    def doc(self,mode='dialogue',event='交谈'):
        return dict(summary='交谈',characters=[],beats=[dict(event=event,evidence=[dict(start_line=1,end_line=2,quote='')],scene=dict(roles=[dict(line=2,speaker='甲',mode=mode,knows='眼前事实')]),spans=[dict(line=2,speaker='甲',mode=mode)])])
    def test_vocalization_controls_and_grouping(self):
        ambiguous=scan(self.doc(),['甲站在门旁。','“明天见。”'],'a')
        self.assertEqual(len(ambiguous['risks']),1)
        self.assertEqual(len(ambiguous['risks'][0]['claims']),2)
        for text,mode in [('甲说道：“明天见。”','dialogue'),('甲心想：“明天见。”','inner'),('甲想起往事：“明天见。”','reported'),('“明天见。”','unknown')]:
            with self.subTest(text=text):self.assertEqual(scan(self.doc(mode),['甲站在门旁。',text],'a')['risks'],[])
        self.assertTrue(scan(self.doc('inner'),['甲站在门旁。','甲说道：“明天见。”'],'a')['risks'])
    def test_intention_completion_and_knowledge(self):
        doc=self.doc(event='甲终于完成任务');doc['beats'][0]['scene']['roles'][0]['knows']='任务已经完成'
        result=scan(doc,['甲准备完成任务。','“好。”'],'a')
        self.assertTrue({'completion_or_intention','source_time_knowledge'}<={r['reason'] for r in result['risks']})
        self.assertFalse(any(r['reason']=='completion_or_intention' for r in scan(self.doc(event='甲打算尝试'),['甲准备尝试。','“好。”'],'a')['risks']))
    def test_delta_is_advisory_and_dependency_sensitive(self):
        doc=self.doc();lines=['甲站着。','“好。”'];before=scan(doc,lines,'a');same=scan(copy.deepcopy(doc),lines,'a')
        self.assertTrue(delta(same,before)['unchanged_local_evidence'])
        doc['characters']=[dict(name='later')];changed=scan(doc,lines,'a')
        self.assertFalse(delta(changed,before)['unchanged_local_evidence'])
        self.assertFalse(delta(scan(self.doc(),lines,'b'),before)['unchanged_local_evidence'])
        packet=focus(before,[before['risks'][0]['id']]);self.assertEqual(packet['status'],'advisory_prefilter_only')
        with self.assertRaises(ValueError):focus(before,['missing'])
        self.assertNotIn('reviewer',packet)

    def test_later_fact_is_a_hint_not_an_approval(self):
        doc=self.doc();doc['beats'][0]['scene']['roles'][0]['knows']='红灯熄灭'
        risks=scan(doc,['甲站着。','“好。”','红灯熄灭。'],'a')['risks']
        self.assertTrue(any(r['reason']=='source_time_knowledge' for r in risks))
        unchanged=copy.deepcopy(doc)
        scan(doc,['甲站着。','“好。”','红灯熄灭。'],'a')
        self.assertEqual(doc,unchanged)

    def test_advisory_is_not_native_review(self):
        from director_semantic_review import check_review
        report=scan(self.doc(),['甲站着。','“好。”'],'a')
        with self.assertRaises(ValueError):check_review(report,'native-target','author',lines=['甲站着。','“好。”'])

class PreflightCliTests(unittest.TestCase):
    def test_cli_works_before_native_recipient_validation(self):
        import sys
        from unittest.mock import patch
        from test_listener_proofs import ListenerProofTests
        from pipeline_contract import write_json,read_json
        import director_preflight
        fixture=ListenerProofTests();fixture.setUp()
        try:
            body=fixture.configure()
            write_json(fixture.book.root/'draft.json',dict(body=body))
            with patch.object(sys,'argv',['director_preflight','--project',str(fixture.book.config),'--chapter','arrival','--input','draft.json','--output','risks.json']):
                director_preflight.main()
            report=read_json(fixture.book.root/'risks.json')
            self.assertEqual(report['status'],'advisory_not_review')
            self.assertTrue(any(r['reason']=='vocalization_evidence' for r in report['risks']))
        finally:fixture.doCleanups()

class SpecificityTests(unittest.TestCase):
    doc=PreflightTests.doc
    def test_event_audibility_and_waking_need_own_mechanism(self):
        for claim,reason in [('甲开口询问','event_vocalization_support'),('甲醒来','event_state_support')]:
            risks=scan(self.doc(mode='unknown',event=claim),['甲躺在门旁。','“好。”'],'a')['risks']
            self.assertTrue(any(r['reason']==reason for r in risks))
        for claim,text in [('甲开口询问','甲说道：“好。”'),('甲醒来','甲醒了，说道：“好。”')]:
            risks=scan(self.doc(event=claim),['甲躺着。',text],'a')['risks']
            self.assertFalse(any(r['reason'] in ('event_vocalization_support','event_state_support') for r in risks))
    def test_marker_context_orders_without_deleting_or_refingerprinting(self):
        report=scan(self.doc('inner'),['甲坐着。','甲心道：“好。”'],'a')
        self.assertTrue(report['risks'])
        key=report['risks'][0]['id'];fingerprint=report['risks'][0]['fingerprint']
        self.assertEqual(report['triage']['by_id'][key]['category'],'context_marker_present')
        self.assertEqual(report['risks'][0]['fingerprint'],fingerprint)
        self.assertTrue(delta(report,copy.deepcopy(report))['unchanged_local_evidence'])
    def test_triage_retains_all_ids_and_native_approval_still_rejects(self):
        from director_semantic_review import check_review
        report=scan(self.doc('dialogue',event='甲醒来'),['甲闭着眼。','甲心道：“好。”'],'a')
        self.assertEqual(set(report['triage']['ordered_ids']),{r['id'] for r in report['risks']})
        self.assertEqual(report['triage']['suppressed'],[])
        first=report['triage']['ordered_ids'][0]
        self.assertEqual(report['triage']['by_id'][first]['category'],'mechanism_check')
        with self.assertRaises(ValueError):check_review(report,'target','author',lines=['甲闭着眼。','甲心道：“好。”'])
