import copy,json,unittest
from test_precast import PrecastTests
from execution_control import digest
from pipeline_contract import sha256
import precast,writer_handoff as writer
class WriterTests(unittest.TestCase):
    setUp=PrecastTests.setUp
    run_step=PrecastTests.run_step
    approval=PrecastTests.approval
    fixture=PrecastTests.fixture
    def setup_packet(self):
        self.project=self.fixture();self.baseline=precast.prepare(self.project,['arrival'])
        segments=self.baseline['chapters'][0]['source_segments']
        self.ids=['arrival/'+segments[i]['id'] for i in (0,2)]
        self.packet=writer.prepare(self.project,self.baseline,self.ids)
        raw=b'synthetic provider receipt, not real usage';(self.book.root/'receipt.json').write_bytes(raw)
        self.receipt=dict(path='receipt.json',sha256=sha256(raw))
    def attempt(self,req,outcome='success'):
        result=dict(author='writer',model='synthetic',dispatch_id='fake-'+digest(req),outcome=outcome,elapsed_seconds=1.2,
            usage=dict(input_tokens=None,output_tokens=None,reasoning_tokens=None),receipt=self.receipt if outcome=='success' else None,
            proposals={k:dict(text=v['text'],particle=None,performance_intent='自然发问，勿猜后文') for k,v in req['targets'].items()} if outcome=='success' else {})
        result['raw_response']=None
        if outcome=='success':
            raw=json.dumps(dict(proposals=result['proposals']),ensure_ascii=False).encode(); (self.book.root/('raw-'+sha256(raw)+'.json')).write_bytes(raw)
            result['raw_response']=dict(path='raw-'+sha256(raw)+'.json',sha256=sha256(raw))
        return result
    def record(self,req,attempt,previous=None):return writer.record(self.project,self.baseline,self.packet,req,attempt,previous)
    def verdict(self,candidate,decisions):
        return dict(target=digest(candidate),reviewer='independent',targets={k:dict(decision=v,reason='synthetic semantic fixture') for k,v in decisions.items()})
    def test_feedback_revises_only_rejected_target(self):
        self.setup_packet();req=writer.request(self.packet);candidate=self.record(req,self.attempt(req))
        reviewed=writer.review(candidate,self.verdict(candidate,dict(zip(self.ids,['accept','reject']))))
        feedback=writer.request(self.packet,reviewed)
        self.assertEqual(list(feedback['targets']),[self.ids[1]])
        revised=self.record(feedback,self.attempt(feedback),reviewed)
        self.assertEqual(revised['proposals'][self.ids[0]],reviewed['proposals'][self.ids[0]])
        done=writer.review(revised,self.verdict(revised,{self.ids[1]:'accept'}))
        self.assertTrue(all(v['decision']=='accept' for v in done['decisions'].values()))
        with self.assertRaises(ValueError):writer.request(self.packet,done)
        self.assertEqual(candidate['attempt']['usage']['input_tokens'],None)
    def test_unknown_dispatch_and_changed_scope_hold(self):
        self.setup_packet();req=writer.request(self.packet)
        unknown=self.record(req,self.attempt(req,'unknown'))
        with self.assertRaises(ValueError):writer.request(self.packet,unknown)
        with self.assertRaises(ValueError):writer.review(unknown,self.verdict(unknown,{self.ids[0]:'accept'}))
        attempt=self.attempt(req);attempt['proposals'][self.ids[0]]['text']='编造新台词'
        with self.assertRaises(ValueError):self.record(req,attempt)
        attempt=self.attempt(req);attempt['proposals'][self.ids[0]]['speaker']='other'
        with self.assertRaises(ValueError):self.record(req,attempt)
        attempt=self.attempt(req);attempt['usage']['input_tokens']=-1
        with self.assertRaises(ValueError):self.record(req,attempt)
        changed=copy.deepcopy(req);changed['targets'].pop(self.ids[0])
        with self.assertRaises(ValueError):self.record(changed,self.attempt(changed))
        candidate=self.record(req,self.attempt(req));tampered=copy.deepcopy(candidate);tampered['proposals'][self.ids[0]]['text']='changed'
        with self.assertRaises(ValueError):writer.review(tampered,self.verdict(tampered,{k:'accept' for k in self.ids}))
        bad=self.verdict(candidate,{k:'accept' for k in self.ids});bad['reviewer']='writer'
        with self.assertRaises(ValueError):writer.review(candidate,bad)
        altered=copy.deepcopy(self.packet);altered['targets'][self.ids[0]]['text']='changed'
        with self.assertRaises(ValueError):writer.validate(self.project,self.baseline,altered)
