"""Source-bound contextual listener hypotheses, never automatic aliases."""
import copy
import unittest

import test_speaker_continuity as staged
from director_synthesis import checked
from pipeline_contract import Project, sha256
import preproduction as prep


class ListenerProofTests(unittest.TestCase):
    setUp = staged.SpeakerContinuityTests.setUp
    run_step = staged.SpeakerContinuityTests.run_step
    approval = staged.SpeakerContinuityTests.approval

    def configure(self, *, competing=False, answer="林青", nickname=False):
        people = "周宁与林青坐在桌前，林青穿着蓝衣。"
        if competing:
            people = "周宁坐在桌前，林青与陈云都穿着蓝衣。"
        self.label = "小林" if nickname else "蓝衣少年"
        if nickname:
            people = "周宁与林青坐在桌前，林青被叫作小林。"
        self.lines = [people, f"周宁看向{self.label}。", "“你要走吗？”", f"{answer}答道：“是的。”"]
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        self.project = Project(self.book.config)
        body = self.book.body("arrival")
        base = body["characters"][0]
        names = ["周宁", "林青", *(["陈云"] if competing else [])]
        body["characters"] = [dict(base, name=n, as_of_line=1, evidence=[self.ref(1)]) for n in names]
        body["threads"] = []
        def role(line, speaker):
            return dict(line=line, speaker=speaker, mode="dialogue", listener_status="unknown", want="确认", obstacle="疑问",
                        surface="交谈", subtext="当前情境", knows="眼前事实", play="自然", avoid="不猜后文")
        first, reply = role(3, "周宁"), role(4, answer)
        first.update(to="林青", listener_status="confirmed", recipient_evidence=[self.ref(3)])
        cut = self.lines[3].index("“")
        body["beats"][0].update(evidence=[self.ref(n) for n in range(1,5)], event="问答", emotion="平静",
            scene=dict(pov="narrator", distance="近", roles=[first, reply]), spans=[
                dict(line=4, start=0, end=cut, speaker="narrator", mode="narration"),
                dict(line=4, start=cut, end=len(self.lines[3]), speaker=answer, mode="dialogue")])
        return body

    def ref(self, n):
        return dict(chapter_id="arrival", start_line=n, end_line=n, quote=self.lines[n-1])

    def proof(self, kind):
        result = dict(project_id=self.project.id, chapter_id="arrival", source_sha256=sha256(
            self.project.source(self.project.chapter("arrival"))[0]), line=3, speaker="周宁", to="林青", kind=kind,
            evidence=[self.ref(n) for n in ((2,3) if kind=="referent" else (2,3,4))], identity_evidence=[self.ref(1)])
        if kind == "referent": result["referent"] = self.label
        return result

    def source(self, body, proofs, *, status=0):
        key = self.run_step("source", "arrival")["source_key"]
        return self.run_step("source", "arrival", dict(source_key=key, author="writer", body=body,
                                                        listener_proofs=proofs), status)

    def adjudication(self, ref):
        review = self.approval(ref)
        packet = checked(self.project, ref)
        for key, target in packet.get("listener_targets", {}).items():
            for row in review["checks"][key]:
                row.update(resolved_to=target["to"], identity_cutoff=target["line"], competing_targets=[],
                           rationale=dict(identity="Known persons are established before the cue",
                                          referent="The full source distinguishes this referent",
                                          dialogue="The visible dialogue context supports this listener",
                                          epistemic="Later response is audit context only, not earlier character or reader knowledge"))
        return review

    def test_referent_and_question_response_require_fresh_distinct_review(self):
        for kind in ("referent", "question_response"):
            with self.subTest(kind=kind):
                body = self.configure()
                source = self.source(body, [self.proof(kind)])
                packet = checked(self.project, source)
                self.assertTrue(packet["listener_targets"])
                # Legacy approval without explicit contextual adjudication is insufficient.
                self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=self.approval(source)), 1))
                order = self.run_step("order", "arrival", dict(draft=source, source_review=self.adjudication(source)))
                candidate = self.run_step("review", "arrival", dict(order=order, author="director", action="unchanged"))
                for bad in ("same_author", "competing", "ambiguous", "future_cutoff", "missing", "missing_epistemic"):
                    review = self.adjudication(candidate)
                    key = next(iter(checked(self.project, candidate)["listener_targets"]))
                    if bad == "same_author": review["reviewer"] = "director"
                    elif bad == "competing": review["checks"][key][0]["competing_targets"] = ["陈云"]
                    elif bad == "ambiguous": review["checks"][key][0]["decision"] = "ambiguous"
                    elif bad == "future_cutoff": review["checks"][key][0]["identity_cutoff"] = 4
                    elif bad == "missing_epistemic": del review["checks"][key][0]["rationale"]["epistemic"]
                    else: del review["checks"][key]
                    self.assertTrue(self.run_step("accept", "arrival", dict(packet=candidate, review=review), 1))
                request = dict(packet=candidate, review=self.adjudication(candidate))
                # Force only replaces this temporary fixture's already accepted first subcase.
                from pipeline_contract import write_json
                write_json(self.book.root / "accept.json", request)
                self.book.cli("analyze", "--chapter", "arrival", "--stage", "accept", "--input", "accept.json", "--force")
                doc, _ = prep.load_chapter(self.project, self.project.chapter("arrival"))
                self.assertEqual(doc["beats"][0]["scene"]["roles"][0]["to"], "林青")
                self.assertTrue(doc["listener_proofs"])
                self.assertTrue(all(not c["aliases"] for c in doc["characters"]))
                original = self.project.source(self.project.chapter("arrival"))[0]
                (self.book.root / "sources/arrival.txt").write_bytes(original+b"\n")
                with self.assertRaises(ValueError):
                    prep.load_chapter(self.project, self.project.chapter("arrival"))
                (self.book.root / "sources/arrival.txt").write_bytes(original)

    def test_ambiguous_referent_cannot_be_published_as_unique(self):
        body = self.configure(competing=True)
        source = self.source(body, [self.proof("referent")])
        review = self.adjudication(source)
        key = next(iter(checked(self.project, source)["listener_targets"]))
        review["checks"][key][0]["competing_targets"] = ["陈云"]
        self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=review), 1))

    def test_stale_future_wrong_scope_and_direct_import_still_reject(self):
        body = self.configure()
        for field, value in (("source_sha256", "a"*64), ("project_id", "other"), ("line", 2), ("to", "陈云")):
            proof = self.proof("referent")
            proof[field] = value
            with self.subTest(field=field): self.assertTrue(self.source(body, [proof], status=1))
        proof = self.proof("referent")
        proof["identity_evidence"] = [self.ref(4)]
        self.assertTrue(self.source(body, [proof], status=1))
        ungrounded = copy.deepcopy(body)
        ungrounded["characters"][1].update(as_of_line=4, evidence=[self.ref(4)])
        self.assertTrue(self.source(ungrounded, [self.proof("referent")], status=1))
        self.assertTrue(self.source(body, [], status=1))
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        doc["listener_proofs"] = [self.proof("referent")]
        with self.assertRaises(ValueError):
            prep.validate_analysis(self.project, doc, "chapter", "arrival", [self.project.chapter("arrival")], [], screen=False)

    def test_cropped_context_and_competing_or_missing_response_reject(self):
        body = self.configure()
        for kind in ("crop", "wrong_quote", "missing_response"):
            proof = self.proof("question_response")
            changed = copy.deepcopy(body)
            if kind == "crop": proof["evidence"].pop(0)
            elif kind == "wrong_quote": proof["evidence"][-1]["quote"] = "是的。"
            else:
                changed["beats"][0]["scene"]["roles"][1]["mode"] = "reported"
                changed["beats"][0]["spans"][-1]["mode"] = "reported"
            with self.subTest(kind=kind):
                self.assertTrue(self.source(changed, [proof], status=1))
        body = self.configure(competing=True, answer="陈云")
        self.assertTrue(self.source(body, [self.proof("question_response")], status=1))

    def test_known_nickname_is_one_cue_hypothesis_not_a_global_alias(self):
        body = self.configure(nickname=True)
        source = self.source(body, [self.proof("referent")])
        self.run_step("order", "arrival", dict(draft=source, source_review=self.adjudication(source)))
        self.assertTrue(all(not c["aliases"] for c in checked(self.project, source)["body"]["characters"]))
        self.assertNotIn("小林", self.project.aliases)
