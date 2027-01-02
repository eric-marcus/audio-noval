import json
import os
import unittest
from unittest.mock import patch

import test_chapter_flow as fixture
from pipeline_contract import read_json, write_json
from test_routed_quality import reply


class ChapterListening(unittest.TestCase):
    setUpBase = fixture.Flow.setUp
    cli, import_plan, flow = fixture.Flow.cli, fixture.Flow.import_plan, fixture.Flow.flow

    def setUp(self):
        self.setUpBase()
        write_json(self.root/"render-config.json",dict(request=dict(sample_rate=44100),assembly=dict(per_speaker_gain=False)))
        fixture.approve_script(self.project,self.chapter)
        self.cfg = self.root / "qc.json"
        self.policy = dict(version=1, tinyasr=dict(binary="/local/runner", model="/local/zh", vad="/local/vad"),
                           daily=dict(provider="local",model="daily-model",transport="worker",
                                      executable="/local/daily",audio_artistic=True),
                           expedited=dict(provider="astra",model="review-model",transport="worker",
                                          executable="/local/review",audio_artistic=True),
                           critical_speakers=[])
        for path in ("runner","zh","vad","daily","review"):
            asset = self.root / path
            asset.write_text("#!/bin/sh\nexit 1\n")
            asset.chmod(0o700)
        self.policy=json.loads(json.dumps(self.policy).replace("/local/",str(self.root)+"/"))
        write_json(self.cfg,self.policy)
        env = patch.dict(os.environ,AUDIOBOOK_QUALITY_FILE=str(self.cfg))
        env.start()
        self.addCleanup(env.stop)

    def prepare(self):
        return self.flow("--chapter","arrival","--action","prepare","--max-syntheses","3",
                         "--listening-seconds","30","--max-model-calls","4")["metrics"]["task_id"]

    def resume(self,key,status=0):
        return self.flow("--task-id",key,"--action","resume","--approved-batch-sha256",key,status=status)

    def test_default(self):
        key=self.prepare()
        contract=read_json(self.project.output/"auto-production"/key/"contract.json")
        self.assertEqual(contract["asr_adapter"]["engine"],"tinyasr")
        self.assertEqual(contract["listening"]["daily"]["model"],"daily-model")
        self.policy["expedited"]["model"]="changed"
        write_json(self.cfg,self.policy)
        with patch("audiobook.child") as send:
            self.resume(key,1)
            send.assert_not_called()

    def simulate(self, verdicts, status=0, critical=False):
        if critical:
            self.policy["critical_speakers"]=["narrator"]
        for role in ("daily","expedited"):
            worker=self.root/("daily" if role=="daily" else "review")
            worker.write_text("""#!/usr/bin/env python3
import json,sys
item=json.load(sys.stdin)
assert item['role']==%r
body=item['request']
assert body['messages'][0]['content'][1]['audio_url']['url'].startswith('data:audio/wav;base64,')
data=dict(verdict=%r,anchor='harbor',delivery='soft opening and lively response')
print(json.dumps(dict(status=200,response=dict(model=body['model'],choices=[
  dict(finish_reason='stop',message=dict(content=json.dumps(data)))]))))
""" % (role,verdicts.get(role,"unexpected")))
        write_json(self.cfg,self.policy)
        key=self.prepare()
        with patch("audiobook.child",side_effect=fixture.auto.AutoProductionTests.renderer), \
             patch("fish_audiobook.synthesize",side_effect=[(fixture.auto.test_render_revision.tone(n),[1]) for n in (220,300,400)]) as synth, \
             patch("local_asr.transcribe",side_effect=[dict(text=s["text"]) for s in self.base["scenes"][0]["segments"]]), \
             patch("gemini_audio.evaluate",side_effect=AssertionError("legacy route")):
            m=self.resume(key,status)["metrics"]
            self.assertEqual(synth.call_count,3)
            self.assertEqual(m["chapters"]["arrival"]["artistic_status"],"pending")
            self.resume(key,status)
            self.assertEqual(synth.call_count,3)
        folder=self.project.output/"auto-production"/key
        job=read_json(folder/"progress.json")["chapters"]["arrival"]
        report=read_json(self.root/job["evidence"]["path"])
        tier=report["tiers"]["listening"]
        self.assertEqual([r["role"] for r in tier["coverage"][0]["receipts"]],list(verdicts))
        from execution_control import Ledger
        usage=Ledger(self.project).usage(key)
        self.assertEqual(usage["calls"],len(verdicts))
        self.assertAlmostEqual(usage["gemini_seconds"],tier["charged_seconds"])
        return tier["coverage"][0]

    def test_daily_only(self):
        self.simulate(dict(daily="clear"))

    def test_uncertain(self):
        self.simulate(dict(daily="uncertain",expedited="clear"))

    def test_major_preserved(self):
        item=self.simulate(dict(daily="major",expedited="clear"),3)
        self.assertEqual(item["route"],"verify_evidence")

    def test_critical(self):
        self.simulate(dict(expedited="clear"),critical=True)

    def test_interrupted_escalation_resume(self):
        from execution_control import Ledger
        key=self.prepare()
        with patch("audiobook.child",side_effect=fixture.auto.AutoProductionTests.renderer), \
             patch("fish_audiobook.synthesize",side_effect=[(fixture.auto.test_render_revision.tone(n),[1]) for n in (220,300,400)]) as synth, \
             patch("local_asr.transcribe",side_effect=[dict(text=s["text"]) for s in self.base["scenes"][0]["segments"]]), \
             patch("dots_audio.worker_post",side_effect=[reply("daily-model",verdict="uncertain"),TimeoutError(),
                                                        reply("review-model")]) as worker:
            self.resume(key,3)
            m=self.resume(key,3)["metrics"]
            self.assertEqual(m["next"],"reconcile")
            self.assertEqual(worker.call_count,2)
            ledger=Ledger(self.project)
            ledger.reconcile(m["pending"][0]["event"],"fixture verified terminal failure",status="retry")
            self.resume(key)
            self.assertEqual([r.args[1] for r in worker.call_args_list],["daily","expedited","expedited"])
            self.assertEqual(synth.call_count,3)
            self.assertEqual(ledger.usage(key)["calls"],3)

    def test_direct_batch_and_provider_swap(self):
        self.policy["daily"]=dict(provider="dots",transport="dots",model="dots3-note-prev",audio_artistic=True)
        write_json(self.cfg,self.policy)
        key=self.prepare()
        options=["--max-syntheses","3","--max-redos","0","--max-model-calls","4","--listening-seconds","30"]
        self.assertEqual(self.cli("auto-produce",*options)["metrics"]["batch_sha256"],key)
        from pathlib import Path
        meter=Path(os.environ["AUDIOBOOK_PROVIDER_FILE"])
        data=read_json(meter)
        data["providers"]["dots"]=data["providers"]["local"]
        write_json(meter,data)
        with patch("audiobook.child",side_effect=fixture.auto.AutoProductionTests.renderer), \
             patch("fish_audiobook.synthesize",side_effect=[(fixture.auto.test_render_revision.tone(n),[1]) for n in (220,300,400)]), \
             patch("local_asr.transcribe",side_effect=[dict(text=s["text"]) for s in self.base["scenes"][0]["segments"]]), \
             patch.dict(os.environ,DOTS_API_KEY="fixture"),patch("dots_audio.post",return_value=reply()) as post:
            self.cli("auto-produce",*options,"--approved-batch-sha256",key)
            post.assert_called_once()

    def test_stage_and_combined_evidence(self):
        from quality_routes import scene_screen
        scene=dict(id="first",segments=[dict(speaker="lead",text="hello",voice_id="one")])
        plan=dict(scenes=[scene,dict(id="next",segments=[dict(speaker="lead",text="again",voice_id="two")])])
        rows=[dict(id=s["id"],scene=s["id"],start=i,duration=1) for i,s in enumerate(plan["scenes"])]
        local=[dict(run_id="first",code=code) for code in ("asr_mismatch","long_pause")]
        policy=dict(seconds=5,roles=dict(critical_speakers=[],daily={},expedited={},max_scene_seconds=60))
        with patch("audio_measurements.extract",return_value=1),patch("dots_audio.listen",return_value=dict(
                status="observed",charged_seconds=1,observation=dict(verdict="clear"))) as call:
            screen=scene_screen(None,"scope",policy,None,plan,rows,local,self.root,[],True)
            self.assertEqual([c.kwargs["role"] for c in call.call_args_list],["expedited","expedited"])
            self.assertEqual(screen["coverage"][0]["route"],"verify_evidence")
            self.assertIn("presentation_change",screen["coverage"][1]["reasons"])
