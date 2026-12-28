import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from continuity_eval import evaluate, ratio
from director_threads import assign_thread_ids


def target(i, **values):
    return dict(id=str(i), book="b", split="regression", sample="challenge", at=[i, 1, 0], **values)


def risk(i, **values):
    row = target(i, audience="reader", channel="negative", reveal=[2, 1, 3], terms=["某甲"])
    row.update(values)
    return row


def link(i, key, **values):
    return dict(id=str(i), thread_id=key, **values)


class ContinuityEval(unittest.TestCase):
    def test_same_line_boundary_and_later_character_knowledge(self):
        gold = [risk(1, at=[2,1,2]), risk(2, at=[2,1,3]),
                risk(3, audience="role1", reveal=[5,1,0])]
        rows = [dict(id=str(i), disclosed=True, text="不要演出某甲的语气") for i in range(1,4)]
        report = evaluate(gold, rows)
        self.assertEqual([r["baseline"]["outcome"] for r in report["cases"]],
                         ["leak","correct","leak"])
        self.assertEqual(report["groups"][0]["baseline"]["leak"], ratio(1,1))
        self.assertNotIn("某甲", json.dumps(report, ensure_ascii=False))

    def test_paraphrase_and_false_positive(self):
        rows = [dict(id="1",text="身份已经昭然若揭",disclosed=True),
                dict(id="2",text="某甲",disclosed=False),dict(id="3",text="某甲")]
        result = evaluate([risk(i,reveal=None) for i in range(1,5)], rows)
        score = result["groups"][0]["baseline"]
        self.assertEqual(score["literal_hints"],2)
        self.assertEqual(score["leak"],ratio(1,4))
        self.assertEqual(score["judged_leak"],ratio(1,2))
        self.assertEqual(score["forbidden_coverage"],ratio(2,4))
        self.assertEqual(score["counts"]["unjudged"],1)

    def test_optional_after_reveal_and_required(self):
        gold = [risk(3),risk(4,required=True)]
        rows = [dict(id=str(i),disclosed=False) for i in (3,4)]
        score = evaluate(gold,rows)["groups"][0]["baseline"]
        self.assertEqual(score["omission"],ratio(1,1))
        self.assertIsNone(score["leak"]["rate"])

    def test_uncertain_replay_with_production_ids(self):
        old = dict(name="旧印",status="developing",triggers=["印泥"],thread_id="old")
        row = dict(name="旧印",status="uncertain",evidence=[dict(quote="印泥",start_line=8)])
        new = assign_thread_ids("b","60",[row],unresolved={"old":(0,None,old,None)})[0]
        report = evaluate([target(60,chain="a"),target(58,chain="a")],
                          [link(58,"x"),link(60,"y")],
                          [link(58,"old"),link(60,new["thread_id"])])
        group = report["groups"][0]
        self.assertEqual(group["baseline"]["duplicate"],ratio(1,1))
        self.assertEqual(group["candidate"]["recall"],ratio(1,1))
        self.assertEqual(group["paired"]["fixed"],1)
        self.assertFalse(report["chains"][0]["baseline"]["continuous"])
        self.assertTrue(report["chains"][0]["candidate"]["continuous"])
        self.assertIsNone(group["candidate"]["recall_at_k"]["rate"])

    def test_wrong_link_merge_duplicate_and_rank(self):
        gold = [target(i,chain=c) for i,c in enumerate("abacba",1)]
        rows = [link(1,"x"),link(2,"y"),link(3,"y",ranking=["y","x"]),
                link(4,"y"),link(5,"z",ranking=[]),link(6,"x")]
        score = evaluate(gold,rows,k=2)["groups"][0]["baseline"]
        self.assertEqual(score["precision"],ratio(1,3))
        self.assertEqual(score["recall"],ratio(1,3))
        self.assertEqual(score["merge"],ratio(1,3))
        self.assertEqual(score["duplicate"],ratio(1,3))
        self.assertEqual(score["recall_at_k"],ratio(1,2))
        self.assertEqual(score["ranking_coverage"],ratio(2,3))
        self.assertEqual(evaluate(gold,rows,k=1)["groups"][0]["baseline"]["recall_at_k"],ratio(0,2))

    def test_missing_anchor_not_reconstructed(self):
        gold = [target(i,chain="a") for i in (1,30,50)]
        report = evaluate(gold,[link(30,"x"),link(50,"x")],[])
        self.assertEqual(report["groups"][0]["baseline"]["counts"],{"missing":1,"no_anchor":2})
        self.assertEqual(report["groups"][0]["paired"],{"unpaired":3})
        self.assertFalse(report["chains"][0]["baseline"]["complete"])

    def test_same_id_distinct_books(self):
        second = target(2,chain="a")
        second["book"]="another"
        report = evaluate([target(1,chain="a"),second],[link(1,"x"),link(2,"x")])
        self.assertIsNone(report["chains"][0]["baseline"]["continuous"])
        self.assertTrue(all(r["baseline"]["merge"]==ratio(0,1) for r in report["groups"]))

    def test_reject_ambiguous_or_invalid(self):
        for gold,run in [([risk(1,required=True)],[]),([risk(1)],[dict(id="1",disclosed=1)]),
                         ([risk(1),risk(2,split="holdout")],[]),
                         ([target(1,chain="a")],[link(1,"a",ranking=["x","x"])]),
                         ([target(1,chain="a"),dict(target(2,chain="b"),at=[1,1,0])],[])]:
            with self.assertRaises(ValueError):
                evaluate(gold,run)
