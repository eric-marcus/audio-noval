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

    def contextual(self, reply=False):
        body = self.configure()
        self.lines[1] = '“林青，你要走吗？”'
        self.lines[2] = '“是的。”' if reply else '“你难道还要等下去吗？”'
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        self.project = Project(self.book.config)
        roles = body["beats"][0]["scene"]["roles"]
        anchor = dict(roles[0], line=2, recipient_evidence=[self.ref(2)])
        roles.insert(0, anchor)
        current = roles[1]
        if reply:
            current.update(speaker="林青", to="周宁")
        current["recipient_evidence"] = [self.ref(3)]
        body["beats"][0]["evidence"] = [self.ref(n) for n in range(1,5)]
        proof = self.proof("referent")
        proof.pop("referent")
        proof.update(kind="dialogue_context", anchor_line=2, speaker=current["speaker"], to=current["to"])
        return body, proof

    def test_reply_and_rhetorical_continuation_need_independent_adjudication(self):
        for reply in (False, True):
            with self.subTest(reply=reply):
                body, proof = self.contextual(reply)
                source = self.source(body, [proof])
                self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=self.approval(source)), 1))
                order = self.run_step("order", "arrival", dict(draft=source, source_review=self.adjudication(source)))
                candidate = self.run_step("review", "arrival", dict(order=order, author="director", action="unchanged"))
                bad = self.adjudication(candidate)
                key = next(iter(checked(self.project, candidate)["listener_targets"]))
                bad["checks"][key][0]["decision"] = "reject"
                self.assertTrue(self.run_step("accept", "arrival", dict(packet=candidate, review=bad), 1))
                from pipeline_contract import write_json
                write_json(self.book.root / "accept.json", dict(packet=candidate, review=self.adjudication(candidate)))
                self.book.cli("analyze", "--chapter", "arrival", "--stage", "accept", "--input", "accept.json", "--force")
                prep.load_chapter(self.project, self.project.chapter("arrival"))

    def test_context_anchor_cannot_skip_competing_speech_or_invent_identity(self):
        for bad in ("missing", "future", "outside", "competing", "not_question", "unknown"):
            body, proof = self.contextual(reply=True)
            if bad == "missing": del proof["anchor_line"]
            elif bad == "future": proof["anchor_line"] = 4
            elif bad == "outside": proof["anchor_line"] = 1
            elif bad == "unknown": body["characters"][0]["identity_status"] = "unknown"
            elif bad == "competing": body["beats"][0]["scene"]["roles"][0]["speaker"] = "陈云"
            else:
                self.lines[1] = '“林青，天气不错。”'
                (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
                proof["source_sha256"] = sha256(self.project.source(self.project.chapter("arrival"))[0])
                proof["evidence"][0] = self.ref(2)
            with self.subTest(bad=bad): self.assertTrue(self.source(body, [proof], status=1))

    def test_unannotated_intervening_quote_and_later_snapshot_do_not_establish_context(self):
        from listener_proofs import attach, validate
        body, proof = self.contextual(reply=True)
        # Even a profile citing an earlier name cannot export its later snapshot
        # into an earlier cue; use an honestly contemporaneous snapshot instead.
        body["characters"][0]["as_of_line"] = 4
        self.assertTrue(self.source(body, [proof], status=1))
        body["characters"][0]["as_of_line"] = 1
        self.source(body, [proof])
        # The undeclared quote at L3 cannot disappear from the source window.
        body["beats"][0]["scene"]["roles"] = [body["beats"][0]["scene"]["roles"][0],
            dict(body["beats"][0]["scene"]["roles"][1], line=4, recipient_evidence=[self.ref(4)])]
        proof.update(line=4, evidence=[self.ref(n) for n in (2,3,4)])
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        with self.assertRaisesRegex(ValueError, "quoted source speech"):
            validate(self.project, self.project.chapter("arrival"), attach(doc, [proof]))
        body["beats"][0]["scene"]["roles"].append(dict(body["beats"][0]["scene"]["roles"][0], line=3))
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        with self.assertRaisesRegex(ValueError, "intervening dialogue"):
            validate(self.project, self.project.chapter("arrival"), attach(doc, [proof]))

    def test_sixteen_distinct_hypotheses_fit_bounded_chapter_contract(self):
        from listener_proofs import attach, validate
        body = self.configure()
        self.lines = [self.lines[0], self.lines[1]] + ['“蓝衣少年，你要走吗？”']*16
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        self.project = Project(self.book.config)
        base = body["beats"][0]["scene"]["roles"][0]
        template = copy.deepcopy(body["beats"][0])
        body["beats"] = []
        for i in range(4):
            beat = copy.deepcopy(template)
            beat["id"] = f"beat-{i}"
            numbers = range(3+i*4, 7+i*4)
            beat["evidence"] = [self.ref(n) for n in numbers]
            beat["scene"]["roles"] = [dict(base, line=n, recipient_evidence=[self.ref(n)]) for n in numbers]
            beat["spans"] = [dict(line=n, start=0, end=len(self.lines[n-1]), speaker="周宁", mode="dialogue") for n in numbers]
            body["beats"].append(beat)
        proofs = []
        for n in range(3,19):
            proof = self.proof("referent")
            proof.update(line=n, evidence=[self.ref(n-1), self.ref(n)])
            proofs.append(proof)
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        roles, warnings, targets = validate(self.project, self.project.chapter("arrival"), attach(doc, proofs))
        self.assertEqual((len(roles), len(targets)), (16,32))
        source = self.source(body, proofs)
        self.assertEqual(len(checked(self.project, source)["listener_targets"]), 32)
        self.run_step("order", "arrival", dict(draft=source, source_review=self.adjudication(source)))
        with self.assertRaises(ValueError): attach({}, proofs*9)
        with self.assertRaises(ValueError): validate(self.project, self.project.chapter("arrival"), attach(doc, proofs+[proofs[0]]))
