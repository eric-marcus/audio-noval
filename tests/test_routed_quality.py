import json
import os
import sys
import time
import unittest
from unittest.mock import patch

import test_machine_quality as fixtures
from pipeline_contract import read_json, file_sha256, write_json


def reply(model="dots3_note", **fields):
    data = dict(verdict="clear", delivery="Audible shift in pace and emphasis", anchor="harbor")
    data.update(fields)
    return 200, json.dumps(dict(model=model, choices=[dict(finish_reason="stop",
        message=dict(content=json.dumps(data)))])).encode()


class Routed(unittest.TestCase):
    for name in ("cli", "import_plan", "_wav", "publish", "command"):
        locals()[name] = getattr(fixtures.MachineQualityTests, name)

    def setUp(self):
        fixtures.MachineQualityTests.setUp(self)
        write_json(self.root/"providers.json", dict(observed_at=time.time(), providers={
            "dots":dict(authorized=True,max_request_microusd=0,remaining_microusd=0)}))
        write_json(self.root/"quota.json",dict(observed_at=time.time(), included_only=True,remaining_percent=90))
        env = patch.dict(os.environ, AUDIOBOOK_PROVIDER_FILE=str(self.root/"providers.json"),
                         AUDIOBOOK_QUOTA_FILE=str(self.root/"quota.json"), DOTS_API_KEY="fixture")
        env.start()
        self.addCleanup(env.stop)

    def policy(self):
        return dict(audio_sha256=file_sha256(self.audio), seconds=10, critical_scenes=[], material_runs=[])

    def assess(self, status=0, mode="good", **changes):
        result = self.cli("machine-qc", "--run-dir", str(self.directory.relative_to(self.root)),
                          "--asr-command", json.dumps(self.command(mode)),
                          "--dots-review", json.dumps({**self.policy(), **changes}), status=status)
        return read_json(self.root / result["artifacts"]["machine_review"])

    def test_routine(self):
        with patch("dots_audio.post", return_value=reply()) as post:
            report = self.assess()
            self.assertEqual(report["tiers"]["dots"]["coverage"][0]["route"], "routine")
            self.assertEqual(report["artistic_status"], "pending")
            self.assess()
            self.assertEqual(post.call_count, 1)

    def test_omission_and_critical(self):
        with patch("dots_audio.post", return_value=reply()) as post:
            report = self.assess(3, "omit")
            self.assertEqual(report["tiers"]["dots"]["coverage"][0]["route"], "verify_evidence")
            self.assertFalse(any(i["retryable"] for i in report["issues"]))
            for options in (dict(critical_scenes=["sc01"]), dict(material_runs=[self.rows[1]["id"]])):
                tier = self.assess(3, **options)["tiers"]["dots"]
                self.assertEqual(tier["astra_queue"][0]["run_ids"], [r["id"] for r in self.rows])
            self.assertEqual(post.call_count, 1)

    def test_major_and_tamper(self):
        with patch("dots_audio.post", return_value=reply(verdict="major")) as post:
            tier = self.assess(3)["tiers"]["dots"]
            self.assertEqual(tier["astra_queue"][0]["reasons"], ["major_defect"])
            path = next((self.project.output/".machine-quality"/"dots").glob("*.json"))
            write_json(path, {})
            self.assertEqual(self.assess(3)["tiers"]["dots"]["coverage"][0]["status"], "cache_hold")
            post.assert_called_once()

    def test_bad_observation(self):
        from dots_audio import observation
        for response in [reply(model="other"), reply(end=100), reply(anchor="unheard"), reply(delivery="")]:
            with self.assertRaises(ValueError):
                observation(response[1], ["harbor"])

    def test_transport(self):
        from dots_audio import listen
        from execution_control import Ledger
        for sid, response, expected in [("a", TimeoutError(), "unknown"), ("b",(403,b""),"auth"),
                                        ("c",(503,b""),"failed"), ("d",reply(end=99),"invalid_output")]:
            with patch("dots_audio.post", side_effect=[response, reply()]) as post:
                def check():
                    return listen(self.project,"arrival",dict(id=sid,lines=["harbor"]),self.audio,3,4)
                item = check()
                self.assertEqual(item["status"],expected)
                self.assertNotEqual(check()["status"],"observed")
                post.assert_called_once()
                if expected == "failed":
                    Ledger(self.project).reconcile(item["event"],"confirmed overload",status="retry")
                    self.assertEqual(check()["status"],"observed")

    def test_tiny_runner(self):
        import local_asr
        runner = self.root/"runner"
        runner.write_text("""#!/usr/bin/env python3
import sys,struct,json
data=sys.stdin.buffer.read()
assert len(data)==64000 and '--full-context' in sys.argv and sys.argv[sys.argv.index('--beam')+1]=='4'
assert max(struct.unpack('<16000f',data)) < 1
print(json.dumps(dict(text='harbor',confidence=1)))
""")
        runner.chmod(0o700)
        model, vad = self.root/"model", self.root/"vad"
        model.write_bytes(b"model")
        vad.write_bytes(b"vad")
        cmd = [sys.executable,local_asr.__file__,"--engine","tinyasr","--model",str(model),
               "--vad",str(vad),"--language","zh","--binary",str(runner),"{audio}"]
        with patch("dots_audio.post", return_value=reply()):
            def run():
                with patch.object(self,"command",return_value=cmd):
                    return self.assess(3)["tiers"]["asr"]["coverage"]
            rows = run()
            self.assertEqual(len(rows),3)
            self.assertTrue(all(r["confidence"] is None and not r["cached"] for r in rows))
            self.assertTrue(all(r["cached"] for r in run()))
            vad.write_bytes(b"changed")
            self.assertFalse(any(r["cached"] for r in run()))
        for text in ("他来到", "他来到这里这里", "他来道这里"):
            self.assertTrue(local_asr.align("他来到这里",text)["changes"])

    def test_wire_and_budget(self):
        with patch("dots_audio.http.client.HTTPSConnection") as https:
            tier = self.assess(3, seconds=0)["tiers"]["dots"]
            self.assertEqual(tier["paused"], "budget_hold")
            https.assert_not_called()
            response = https.return_value.getresponse.return_value
            response.status, response.read.return_value = reply(verdict="uncertain")
            report = self.assess(3)
            self.assertEqual(report["tiers"]["dots"]["coverage"][0]["route"], "verify_evidence")
            method, path, body, headers = https.return_value.request.call_args.args
            self.assertEqual((method,path,headers["api-key"]), ("POST","/v1/chat/completions","fixture"))
            request = json.loads(body)
            self.assertEqual(request["model"],"dots3-note-prev")
            url = request["messages"][0]["content"][1]["audio_url"]["url"]
            self.assertTrue(url.startswith("data:audio/wav;base64,"))
            self.assertNotIn(url,json.dumps(report))

    def test_stale_and_unauthorized(self):
        import machine_quality
        with patch("dots_audio.post") as post:
            for change in (dict(audio_sha256="bad"),dict(material_runs=["unknown"])):
                with self.assertRaises(ValueError):
                    machine_quality.assess(self.project,self.chapter,self.directory,
                                           dots={**self.policy(),**change})
            with patch("execution_control.provider_quote",return_value=(1,1,time.time())):
                self.assertEqual(self.assess(3)["tiers"]["dots"]["paused"],"paused")
            post.assert_not_called()
