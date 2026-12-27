"""Blind take pairing, deterministic sampling and evidence-limited routing."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from test_listening_handoff import ListeningFixture
from scene_direction import focus_runs
from intent_review import validate, record
from take_observation import observe_alternative
from pipeline_contract import read_json, write_json
from preproduction import file_ref
from types import SimpleNamespace


def observation(run, clip):
    row = dict(scene_id="sc01", evidence_status="observed", target={"goal": "hesitation"},
               observed=dict(summary="pause", limits="short", moment_times="clip_relative",
                             clip_sha256=clip, moments=[dict(start=.5,end=.8,sound="quiet")]))
    return dict(codex_review=dict(intent_reviews=[row]), issues=[], tiers={"gemini":{}},
                run_sha256=run, technical_status="technical_candidate")


class ObservationTests(ListeningFixture):
    def test_same_voice_acoustic_steps_are_advisory(self):
        from quality_routes import local_risks
        rows = [dict(id=str(i), speaker="narrator", start=2*i, duration=2) for i in range(2)]
        objective = {"coverage":[dict(run_id=str(i), active_frames=20, voiced_frames=18,
                                      active_rms_dbfs=-30+10*i, f0_median_hz=120+90*i)
                                  for i in range(2)]}
        risks = local_risks(rows, objective, {"coverage":[]}, [])
        self.assertEqual([r["code"] for r in risks], ["level_step", "pitch_step"])
        self.assertFalse(any(r["retryable"] for r in risks))
        rows[1]["speaker"] = "someone"
        self.assertFalse(local_risks(rows, objective, {"coverage":[]}, []))

    def test_ordinary_narration_fills_only_unused_slots(self):
        plan = dict(language="zh", scenes=[dict(id="sc01", segments=[{}]*3, performance={
            "beat":"turn", "intent":{"task":"reveal"},
            "review_span":{"setup_segment":1,"pivot_segment":2,"response_segment":3}})])
        rows = [dict(id="sc01#1-3", segments=[1,2,3])]
        for i in range(2, 6):
            plan["scenes"].append(dict(id=f"sc0{i}", segments=[dict(text="语"*i)]))
            rows.append(dict(id=f"sc0{i}#1", speaker="narrator", segments=[1]))
        selected = focus_runs(plan, {"runs":rows})
        self.assertEqual(selected, focus_runs(plan, {"runs":rows}))
        self.assertEqual([r["reason"] for r in selected], ["turn","narration_stamina","ordinary_sample"])
        self.assertEqual(selected[1]["run_id"], "sc05#1")
        self.assertNotEqual(selected[2]["run_id"], "sc05#1")

    def test_compare_only_observed_clips_under_remaining_budget(self):
        p = self.project()
        def saved(name, value):
            write_json(p.root/name, value)
            return file_ref(p,p.root/name)
        first = observation("r1","a")
        incumbent = dict(run={"sha256":"r1"}, report=saved("first.json",first))
        entry = dict(render={"run":{"sha256":"r2"}}, packet=saved("packet.json",dict(
            choices=["A","B","reject_both"],audio={"B":{"sha256":"a"},"A":{"sha256":"b"}})))
        args = (p,p.chapter("arrival"),dict(scene_id="sc01",review_span={},run_ids=["sc01#2"]),
                entry,incumbent,p.root,None)
        with patch("take_observation.assess",return_value=observation("r2","b")) as assess:
            self.assertEqual(observe_alternative(*args,0)["status"],"insufficient_evidence")
            assess.assert_not_called()
            result = observe_alternative(*args,5)
            self.assertEqual(assess.call_args.kwargs["gemini_seconds"],5)
            pair = read_json(p.root/result["handoff"]["path"])
            self.assertEqual(pair["observations"]["A"]["clip_sha256"],"b")
            self.assertNotIn("run_sha256",str(pair))
            assess.return_value = observation("r2","different")
            self.assertNotIn("handoff",observe_alternative(*args,5))
            assess.return_value["issues"] = [{"tier":"gemini","code":"gemini_quota"}]
            self.assertIn("stop",observe_alternative(*args,5))

    def test_dispositions_cite_observation_and_are_bound_to_report(self):
        p = self.project()
        report = observation("r1","a")
        row = dict(scene="sc01",route="retime",reason="abrupt",moment=1)
        validate(report,[row])
        for rows in ([], [row,row], [dict(row,moment=2)], [dict(row,route="approve")]):
            with self.assertRaises(ValueError):
                validate(report,rows)
        report["codex_review"]["intent_reviews"][0]["evidence_status"]="not_selected"
        with self.assertRaises(ValueError):
            validate(report,[row])
        rows = [dict(row,moment=None,route="defer")]
        path = p.root/"machine-reviews"/"r.json"
        write_json(path,report)
        write_json(p.root/"review.json",dict(report=file_ref(p,path),reviewer="Codex",scenes=rows))
        args = SimpleNamespace(asr_command=None,gemini_seconds=0,full_review_audio_sha256=None,
                               codex_review="review.json")
        result = dict(metrics={},artifacts={})
        with patch("machine_quality.current_binding",return_value={"run_sha256":"r1"}):
            record(p,p.chapter("arrival"),p.root,args,result)
            self.assertEqual(result["status"],"partial")
            self.assertEqual(result["metrics"]["requests"],0)
            write_json(path,{})
            with self.assertRaisesRegex(ValueError,"SHA"):
                record(p,p.chapter("arrival"),p.root,args,result)

    def test_observation_explicit_opt_in_and_receipt_reuse(self):
        from auto_produce import Production
        from execution_control import Paused
        from unittest.mock import Mock
        job = SimpleNamespace(policy={"gemini_seconds":30}, state={"gemini_seconds_reserved":18},
                              project=self.project(), save=Mock(), asr=None)
        entry = {"status":"awaiting_decision"}
        with patch("take_observation.observe_alternative", return_value={"stop":"gemini_quota"}) as observe:
            args = job, {}, {}, entry, {}, self.root
            Production.observe_packet(*args)
            observe.assert_not_called()
            job.policy["observe_extra_takes"] = True
            with self.assertRaises(Paused):
                Production.observe_packet(*args)
            self.assertEqual(observe.call_args.args[-1],12)
            job.save.assert_called_once()
            Production.observe_packet(*args)
            observe.assert_called_once()
