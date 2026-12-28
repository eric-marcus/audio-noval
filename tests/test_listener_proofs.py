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

    def interaction(self, case):
        body, proof = self.contextual(reply=True)
        self.lines = [self.lines[0], '“林青，请把门关上。”', '“好的。”', '“我这就去。”']
        roles = body["beats"][0]["scene"]["roles"]
        roles[2].update(speaker="林青")
        cue = 3
        if case == "startled":
            self.lines[2] = '“啊！”'
            cue = 4
            roles[1].pop("to")
            roles[1].pop("recipient_evidence")
            roles[1]["listener_status"] = "unknown"
            roles[2].update(to="周宁", listener_status="confirmed", recipient_evidence=[self.ref(4)])
        elif case == "introduction":
            self.lines[1] = '“林青，我叫周宁。”'
            self.lines[2] = '“我记住你的名字了。”'
        elif case == "audience":
            self.lines[1] = '周宁指着林青。'
            self.lines[2] = '“你可以学着说：‘老师，我不去。’”'
            self.lines[3] = '林青愣住了。'
            roles[:] = [dict(roles[0], line=3, speaker="周宁", to="林青", recipient_evidence=[self.ref(3)])]
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        self.project = Project(self.book.config)
        beat = body["beats"][0]
        beat["event"] = "交谈"
        beat["evidence"] = [self.ref(n) for n in range(1,5)]
        beat["spans"] = [dict(line=n, start=0, end=len(self.lines[n-1]), speaker=(
            "narrator" if case == "audience" and n != 3 else "周宁" if n == 2 or case == "audience" else "林青"),
            mode="narration" if case == "audience" and n != 3 else "dialogue") for n in range(2,5)]
        # Update exact raw recipient refs after editing source lines.
        for role in roles:
            if role.get("listener_status") == "confirmed": role["recipient_evidence"] = [self.ref(role["line"])]
        current = next(r for r in roles if r["line"] == cue)
        proof.update(kind="interaction", relation="audience" if case == "audience" else "response", anchor_line=2,
            line=cue, speaker=current["speaker"], to=current["to"],
            source_sha256=sha256(self.project.source(self.project.chapter("arrival"))[0]),
            evidence=[self.ref(n) for n in range(2,5)])
        return body, proof

    def interaction_review(self, ref):
        review = self.adjudication(ref)
        for key, target in checked(self.project, ref)["listener_targets"].items():
            for row in review["checks"][key]:
                row.update(actual_speaker=target["speaker"], speech_scope="actual")
                row["rationale"].update(audience="The actual directed interaction identifies the present listener",
                    embedded_speech="Any imitated address belongs to the demonstration, not a new actual speaker or audience")
        return review

    def test_nonquestion_responses_and_imitated_speech_need_actual_direction_review(self):
        for case in ("request", "startled", "introduction", "audience"):
            with self.subTest(case=case):
                body, proof = self.interaction(case)
                source = self.source(body, [proof])
                self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=self.adjudication(source)), 1))
                order = self.run_step("order", "arrival", dict(draft=source, source_review=self.interaction_review(source)))
                candidate = self.run_step("review", "arrival", dict(order=order, author="director", action="unchanged"))
                for bad in ("missing", "embedded", "speaker", "ambiguous", "rejected", "same_author", "competing"):
                    review = self.interaction_review(candidate)
                    key = next(iter(checked(self.project, candidate)["listener_targets"]))
                    row = review["checks"][key][0]
                    if bad == "missing": del row["rationale"]["embedded_speech"]
                    elif bad == "embedded": row["speech_scope"] = "imitated"
                    elif bad == "speaker": row["actual_speaker"] = "老师"
                    elif bad == "ambiguous": row["decision"] = "ambiguous"
                    elif bad == "rejected": row["decision"] = "reject"
                    elif bad == "same_author": review["reviewer"] = "director"
                    else: row["competing_targets"] = ["老师"]
                    self.assertTrue(self.run_step("accept", "arrival", dict(packet=candidate, review=review), 1))
                from pipeline_contract import write_json
                write_json(self.book.root / "accept.json", dict(packet=candidate, review=self.interaction_review(candidate)))
                self.book.cli("analyze", "--chapter", "arrival", "--stage", "accept", "--input", "accept.json", "--force")
                doc, _ = prep.load_chapter(self.project, self.project.chapter("arrival"))
                self.assertEqual(doc["listener_proofs"], [proof])
                self.assertEqual(doc["beats"], body["beats"])

    def test_interaction_evidence_and_identity_are_not_replaced_by_direction_verdict(self):
        for bad in ("stale", "future_identity", "unknown", "pronoun", "missing_relation", "future_anchor", "cropped",
                    "future_recipient", "missing_proof", "invented_speaker"):
            body, proof = self.interaction("audience")
            if bad == "stale": proof["source_sha256"] = "a"*64
            elif bad == "future_identity": body["characters"][1]["as_of_line"] = 4
            elif bad == "unknown": body["characters"][1]["identity_status"] = "unknown"
            elif bad == "pronoun": proof["to"] = "她"
            elif bad == "missing_relation": del proof["relation"]
            elif bad == "future_anchor": proof["anchor_line"] = 4
            elif bad == "cropped": proof["evidence"][0]["quote"] = "指着林青"
            elif bad == "future_recipient": body["beats"][0]["scene"]["roles"][0]["recipient_evidence"] = [self.ref(4)]
            elif bad == "invented_speaker": proof["speaker"] = "老师"
            with self.subTest(bad=bad): self.assertTrue(self.source(body, [] if bad == "missing_proof" else [proof], status=1))
        body, proof = self.interaction("audience")
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        doc["listener_proofs"] = [proof]
        with self.assertRaises(ValueError):
            prep.validate_analysis(self.project, doc, "chapter", "arrival", [self.project.chapter("arrival")], [], screen=False)
        source = self.source(body, [proof])
        review = self.interaction_review(source)
        key = next(iter(checked(self.project, source)["listener_targets"]))
        review["checks"][key][0]["competing_targets"] = ["老师"]
        self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=review), 1))

    def test_response_interaction_cannot_hide_third_voice_or_unannotated_speech(self):
        from listener_proofs import attach, validate
        for bad in ("third_voice", "hidden_quote", "wrong_anchor_recipient", "missing_anchor_voice"):
            body, proof = self.interaction("startled")
            roles = body["beats"][0]["scene"]["roles"]
            if bad == "third_voice": roles[1]["speaker"] = "陈云"
            elif bad == "wrong_anchor_recipient": roles[0]["to"] = "陈云"
            elif bad == "missing_anchor_voice":
                roles[0]["mode"] = "reported"
                body["beats"][0]["spans"][0]["mode"] = "reported"
            else:
                roles.pop(1)
                body["beats"][0]["spans"].pop(1)
            doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "grounded interlocutor"):
                validate(self.project, self.project.chapter("arrival"), attach(doc, [proof]))

    def unresolved(self):
        body = self.configure()
        self.lines[1] = '林青站在门旁。'
        self.lines[2] = '“蓝衣师兄，请留步。”'
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        self.project = Project(self.book.config)
        body["beats"][0]["event"] = "交谈，发话人未明"
        body["beats"][0]["evidence"] = [self.ref(n) for n in range(1,5)]
        body["beats"][0]["scene"]["roles"][0].update(speaker="unknown", recipient_evidence=[self.ref(3)])
        proof = self.proof("referent")
        proof.update(kind="unresolved_speaker", speaker="unknown", referent="蓝衣师兄")
        return body, proof

    def unresolved_review(self, ref):
        review = self.interaction_review(ref)
        for rows in review["checks"].values():
            for row in rows:
                if "actual_speaker" in row:
                    row["speaker_status"] = "unresolved"
                    row["rationale"]["uncertainty"] = "The source does not identify this speaker; the intended listener alone is established"
        return review

    def test_unresolved_speaker_known_listener_can_be_reviewed_without_voice_assignment(self):
        body, proof = self.unresolved()
        source = self.source(body, [proof])
        self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=self.adjudication(source)), 1))
        order = self.run_step("order", "arrival", dict(draft=source, source_review=self.unresolved_review(source)))
        candidate = self.run_step("review", "arrival", dict(order=order, author="director", action="unchanged"))
        for bad in ("speaker", "status", "missing", "rejected", "ambiguous", "competing", "same_author"):
            review = self.unresolved_review(candidate)
            key = next(iter(checked(self.project, candidate)["listener_targets"]))
            row = review["checks"][key][0]
            if bad == "speaker": row["actual_speaker"] = "周宁"
            elif bad == "status": row["speaker_status"] = "confirmed"
            elif bad == "missing": del row["rationale"]["uncertainty"]
            elif bad == "rejected": row["decision"] = "reject"
            elif bad == "ambiguous": row["decision"] = "ambiguous"
            elif bad == "competing": row["competing_targets"] = ["陈云"]
            else: review["reviewer"] = "director"
            self.assertTrue(self.run_step("accept", "arrival", dict(packet=candidate, review=review), 1))
        self.run_step("accept", "arrival", dict(packet=candidate, review=self.unresolved_review(candidate)))
        doc, _ = prep.load_chapter(self.project, self.project.chapter("arrival"))
        self.assertEqual(doc["beats"], body["beats"])
        self.assertEqual(doc["characters"], body["characters"])
        self.assertEqual(doc["beats"][0]["scene"]["roles"][0]["speaker"], "unknown")
        from director_semantic_review import attribution, validate_voices
        from precast import chapter_skeleton
        with self.assertRaisesRegex(ValueError, "unresolved"):
            attribution(doc)
        with self.assertRaisesRegex(ValueError, "unresolved"):
            validate_voices(doc, "\n".join(self.lines), {"scenes": []}, {})
        with self.assertRaisesRegex(ValueError, "unknown speaker"):
            chapter_skeleton(self.project, self.project.chapter("arrival"), {})

    def test_unresolved_speaker_directed_and_descriptive_listener_candidates(self):
        for description in (False, True):
            body, proof = self.unresolved()
            self.lines[1] = '门外有人朝蓝衣少年喊道。' if description else '门外有人对林青说道。'
            self.lines[2] = '“请留步。”'
            (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
            proof.update(referent="蓝衣少年" if description else "林青",
                source_sha256=sha256(self.project.source(self.project.chapter("arrival"))[0]),
                evidence=[self.ref(2), self.ref(3)])
            body["beats"][0]["evidence"] = [self.ref(n) for n in range(1,5)]
            body["beats"][0]["scene"]["roles"][0]["recipient_evidence"] = [self.ref(2), self.ref(3)]
            source = self.source(body, [proof])
            review = self.unresolved_review(source)
            key = next(iter(checked(self.project, source)["listener_targets"]))
            rejected = copy.deepcopy(review)
            rejected["checks"][key][0]["decision"] = "reject"
            self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=rejected), 1))
            self.run_step("order", "arrival", dict(draft=source, source_review=review))

    def test_existing_unique_surname_title_still_supports_unknown_speaker(self):
        body, _ = self.unresolved()
        self.lines[2] = '“林师兄，请留步。”'
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        body["beats"][0]["evidence"] = [self.ref(n) for n in range(1,5)]
        body["beats"][0]["scene"]["roles"][0]["recipient_evidence"] = [self.ref(3)]
        source = self.source(body, [])
        self.assertNotIn("listener_targets", checked(self.project, source))

    def test_unknown_speaker_proof_does_not_admit_unsupported_target_or_misleading_attribution(self):
        for bad in ("unknown_target", "future_target", "pronoun_target", "missing_referent", "generic_referent", "stale",
                    "invented_speaker", "named_span", "unknown_mode", "future_evidence", "no_proof", "old_kind"):
            body, proof = self.unresolved()
            if bad == "unknown_target": body["characters"][1]["identity_status"] = "unknown"
            elif bad == "future_target": body["characters"][1]["as_of_line"] = 4
            elif bad == "pronoun_target": proof["to"] = "他"
            elif bad == "missing_referent": proof["referent"] = "无此称呼"
            elif bad == "generic_referent": proof["referent"] = "你"
            elif bad == "stale": proof["source_sha256"] = "f"*64
            elif bad == "invented_speaker": proof["speaker"] = "蒙面人"
            elif bad == "named_span": body["beats"][0]["spans"].append(dict(line=3, start=0, end=len(self.lines[2]), speaker="周宁", mode="dialogue"))
            elif bad == "unknown_mode": body["beats"][0]["scene"]["roles"][0]["mode"] = "unknown"
            elif bad == "future_evidence": proof["identity_evidence"] = [self.ref(4)]
            elif bad == "old_kind": proof["kind"] = "referent"
            with self.subTest(bad=bad):
                error = self.source(body, [] if bad == "no_proof" else [proof], status=1)
                self.assertTrue(error)
                if bad == "no_proof": self.assertIn("recipient lacks direct address evidence", error)
        body, proof = self.unresolved()
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        doc["listener_proofs"] = [proof]
        with self.assertRaises(ValueError):
            prep.validate_analysis(self.project, doc, "chapter", "arrival", [self.project.chapter("arrival")], [], screen=False)

    def observed(self, *, unknown_speaker=False):
        body = self.configure()
        self.lines = ['周宁走入庭院。', '青衣少女站在门旁练剑。', '“姑娘，请留步。”', '她这才自称林青。']
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        self.project = Project(self.book.config)
        base = body["characters"][0]
        body["characters"] = [dict(base, name="周宁", as_of_line=1, evidence=[self.ref(1)]),
            dict(base, name="青衣少女", identity_status="unknown", as_of_line=2, aliases=[], traits=[],
                 knowledge=[], state_before="在门旁", state_after="在门旁", relationships=[],
                 voice_profile="身份未明，不作声音归属", evidence=[self.ref(2)]),
            dict(base, name="林青", identity_status="confirmed", as_of_line=4, evidence=[self.ref(4)])]
        role = body["beats"][0]["scene"]["roles"][0]
        role.update(speaker="unknown" if unknown_speaker else "周宁", to="青衣少女", recipient_evidence=[self.ref(3)])
        body["beats"][0].update(event="门旁交谈", evidence=[self.ref(n) for n in range(1,5)],
            scene=dict(pov="narrator", distance="近", roles=[role]),
            spans=[dict(line=3, start=0, end=len(self.lines[2]), speaker=role["speaker"], mode="dialogue")])
        proof = self.proof("referent")
        proof.update(kind="observed_listener", speaker=role["speaker"], to="青衣少女", referent="姑娘",
                     identity_evidence=[self.ref(1), self.ref(2)])
        return body, proof

    def observed_review(self, ref):
        review = self.interaction_review(ref)
        for key, target in checked(self.project, ref)["listener_targets"].items():
            for row in review["checks"][key]:
                row.update(listener_scope="source_local", canonical_listener=None)
                row["rationale"]["uncertainty"] = "The visible local person is distinct; no later name or global identity is established by this direction"
                if target["speaker"] == "unknown": row["speaker_status"] = "unresolved"
        return review

    def test_observed_listener_keeps_identity_unknown_despite_later_name(self):
        for unknown_speaker in (False, True):
            body, proof = self.observed(unknown_speaker=unknown_speaker)
            source = self.source(body, [proof])
            self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=self.adjudication(source)), 1))
            order = self.run_step("order", "arrival", dict(draft=source, source_review=self.observed_review(source)))
            candidate = self.run_step("review", "arrival", dict(order=order, author="director", action="unchanged"))
            for bad in ("canonical", "missing_canonical", "scope", "uncertainty", "competing", "rejected", "ambiguous"):
                review = self.observed_review(candidate)
                key = next(iter(checked(self.project, candidate)["listener_targets"]))
                row = review["checks"][key][0]
                if bad == "canonical": row["canonical_listener"] = "林青"
                elif bad == "missing_canonical": del row["canonical_listener"]
                elif bad == "scope": row["listener_scope"] = "global"
                elif bad == "uncertainty": del row["rationale"]["uncertainty"]
                elif bad == "competing": row["competing_targets"] = ["另一位少女"]
                elif bad == "rejected": row["decision"] = "reject"
                else: row["decision"] = "ambiguous"
                self.assertTrue(self.run_step("accept", "arrival", dict(packet=candidate, review=review), 1))
            from pipeline_contract import write_json
            write_json(self.book.root / "accept.json", dict(packet=candidate, review=self.observed_review(candidate)))
            self.book.cli("analyze", "--chapter", "arrival", "--stage", "accept", "--input", "accept.json", "--force")
            doc, _ = prep.load_chapter(self.project, self.project.chapter("arrival"))
            self.assertEqual(doc["beats"], body["beats"])
            self.assertEqual(doc["characters"], body["characters"])
            self.assertEqual(doc["characters"][1]["identity_status"], "unknown")
            self.assertEqual(doc["characters"][1]["aliases"], [])
            # A listener observation cannot authorize speaking as that person.
            from director_semantic_review import validate_voices
            plan = {"scenes": [{"segments": [{"speaker":"青衣少女", "text":"姑娘，请留步。"}]}]}
            with self.assertRaises(ValueError): validate_voices(doc, "\n".join(self.lines), plan, {})
            if not unknown_speaker:
                from precast import chapter_skeleton
                skeleton, _ = chapter_skeleton(self.project, self.project.chapter("arrival"), None)
                self.assertNotIn("青衣少女", {s["speaker"] for s in skeleton["source_segments"]})

    def test_observed_listener_cannot_bind_names_aliases_future_or_uncited_people(self):
        for bad in ("future_name", "alias", "late_snapshot", "uncited_description", "duplicate", "generic", "future_evidence",
                    "stale", "missing_referent", "future_speaker", "no_proof", "old_kind"):
            body, proof = self.observed()
            if bad == "future_name":
                proof["to"] = "林青"
                body["beats"][0]["scene"]["roles"][0]["to"] = "林青"
            elif bad == "alias": body["characters"][1]["aliases"] = ["林青"]
            elif bad == "late_snapshot": body["characters"][1]["as_of_line"] = 4
            elif bad == "uncited_description":
                body["characters"][1]["name"] = proof["to"] = "门边女孩"
                body["beats"][0]["scene"]["roles"][0]["to"] = "门边女孩"
            elif bad == "duplicate": body["characters"].append(copy.deepcopy(body["characters"][1]))
            elif bad == "generic": proof["to"] = "她"
            elif bad == "future_evidence": proof["identity_evidence"] = [self.ref(4)]
            elif bad == "stale": proof["source_sha256"] = "f"*64
            elif bad == "missing_referent": proof["referent"] = "不存在的称谓"
            elif bad == "future_speaker": proof["speaker"] = "林青"
            elif bad == "old_kind": proof["kind"] = "referent"
            with self.subTest(bad=bad): self.assertTrue(self.source(body, [] if bad == "no_proof" else [proof], status=1))
        body, proof = self.observed()
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        doc["listener_proofs"] = [proof]
        with self.assertRaises(ValueError):
            prep.validate_analysis(self.project, doc, "chapter", "arrival", [self.project.chapter("arrival")], [], screen=False)

    def test_competing_observed_people_must_not_receive_independent_approval(self):
        body, proof = self.observed()
        self.lines[1] = '两名青衣少女站在门旁练剑。'
        (self.book.root / "sources/arrival.txt").write_text("\n".join(self.lines)+"\n")
        proof.update(source_sha256=sha256(self.project.source(self.project.chapter("arrival"))[0]),
                     evidence=[self.ref(2), self.ref(3)], identity_evidence=[self.ref(1),self.ref(2)])
        body["characters"][1]["evidence"] = [self.ref(2)]
        body["beats"][0]["evidence"] = [self.ref(n) for n in range(1,5)]
        source = self.source(body, [proof])
        review = self.observed_review(source)
        key = next(iter(checked(self.project, source)["listener_targets"]))
        review["checks"][key][0].update(decision="ambiguous", competing_targets=["另一名青衣少女"])
        self.assertTrue(self.run_step("order", "arrival", dict(draft=source, source_review=review), 1))

    def test_observed_descriptor_cannot_be_a_global_canonical_alias(self):
        from listener_proofs import attach, validate
        body, proof = self.observed()
        self.project.aliases["青衣少女"] = "林青"
        doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], body)
        with self.assertRaisesRegex(ValueError, "no aliases or future binding"):
            validate(self.project, self.project.chapter("arrival"), attach(doc, [proof]))

    def test_observed_time_versions_preserve_later_evidence(self):
        body, proof = self.observed()
        later = copy.deepcopy(body['characters'][1])
        later.update(as_of_line=4, evidence=[self.ref(4)], state_after='仍未确认身份')
        body['characters'].append(later)
        source = self.source(body, [proof])
        order = self.run_step('order', 'arrival', dict(draft=source, source_review=self.observed_review(source)))
        candidate = self.run_step('review', 'arrival', dict(order=order, author='director', action='unchanged'))
        self.run_step('accept', 'arrival', dict(packet=candidate, review=self.observed_review(candidate)))
        doc, _ = prep.load_chapter(self.project, self.project.chapter('arrival'))
        self.assertEqual(doc['characters'], body['characters'])

    def test_separate_unknown_and_known_utterances_bind_exact_spans(self):
        body, first = self.unresolved()
        self.lines[2] = '“蓝衣师兄，请留步。”“来客，请等一下。”'
        self.lines[3] = '门旁来客停步。'
        (self.book.root/'sources/arrival.txt').write_text('\n'.join(self.lines)+'\n')
        cut = self.lines[2].index('”“')+1
        base = body['characters'][0]
        body['characters'].append(dict(base, name='来客', identity_status='unknown', aliases=[], as_of_line=2,
            evidence=[self.ref(2)]))
        self.lines[1] = '林青与来客站在门旁。'
        (self.book.root/'sources/arrival.txt').write_text('\n'.join(self.lines)+'\n')
        body['characters'][-1]['evidence'] = [self.ref(2)]
        role = body['beats'][0]['scene']['roles'][0]
        second = dict(role, speaker='林青', to='来客')
        body['beats'][0].update(evidence=[self.ref(n) for n in range(1,5)], scene=dict(pov='narrator',distance='近',roles=[role,second]),
            spans=[dict(line=3,start=0,end=cut,speaker='unknown',mode='dialogue'),
                   dict(line=3,start=cut,end=len(self.lines[2]),speaker='林青',mode='dialogue')])
        for r in (role,second): r['recipient_evidence']=[self.ref(3)]
        first.update(source_sha256=sha256(self.project.source(self.project.chapter('arrival'))[0]), evidence=[self.ref(2),self.ref(3)],
            speech_span=dict(start=0,end=cut,quote=self.lines[2][:cut]))
        other = dict(first, kind='observed_listener', speaker='林青', to='来客', referent='来客',
            identity_evidence=[self.ref(1),self.ref(2)], speech_span=dict(start=cut,end=len(self.lines[2]),quote=self.lines[2][cut:]))
        source = self.source(body,[first,other])
        review = self.observed_review(source)
        packet = checked(self.project,source)
        for key,target in packet['listener_targets'].items():
            for row in review['checks'][key]:
                row['speech_span']=target['speech_span']
                if target['relation']=='unresolved_speaker':
                    row.pop('listener_scope',None);row.pop('canonical_listener',None)
        order = self.run_step('order','arrival',dict(draft=source,source_review=review))
        candidate = self.run_step('review','arrival',dict(order=order,author='director',action='unchanged'))
        final = self.observed_review(candidate)
        for key,target in checked(self.project,candidate)['listener_targets'].items():
            for row in final['checks'][key]: row['speech_span']=target['speech_span']
        rejected=copy.deepcopy(final)
        key=next(iter(checked(self.project,candidate)['listener_targets']))
        rejected['checks'][key][0].pop('speech_span')
        self.assertTrue(self.run_step('accept','arrival',dict(packet=candidate,review=rejected),1))
        self.run_step('accept','arrival',dict(packet=candidate,review=final))
        doc,_=prep.load_chapter(self.project,self.project.chapter('arrival'))
        self.assertEqual(doc['beats'],body['beats'])
        from director_semantic_review import attribution
        with self.assertRaisesRegex(ValueError,'unresolved'): attribution(doc)
        bad=copy.deepcopy(first);bad['speech_span']=other['speech_span']
        self.assertTrue(self.source(body,[bad,other],status=1))

    def test_event_grounded_listener_without_literal_label(self):
        body,proof=self.observed()
        self.lines[1]='门外响起敲门声。'
        self.lines[2]='“请进。”'
        (self.book.root/'sources/arrival.txt').write_text('\n'.join(self.lines)+'\n')
        body['characters'][1].update(name='敲门者',evidence=[self.ref(2)])
        body['beats'][0]['scene']['roles'][0].update(to='敲门者',recipient_evidence=[self.ref(2),self.ref(3)])
        body['beats'][0]['spans'][0]['end']=len(self.lines[2])
        body['beats'][0]['evidence']=[self.ref(n) for n in range(1,5)]
        proof.update(to='敲门者',referent='敲门声',observation=self.ref(2),identity_evidence=[self.ref(1),self.ref(2)],
            evidence=[self.ref(2),self.ref(3)],source_sha256=sha256(self.project.source(self.project.chapter('arrival'))[0]))
        source=self.source(body,[proof])
        def review(ref):
            result=self.observed_review(ref)
            for key,target in checked(self.project,ref)['listener_targets'].items():
                for row in result['checks'][key]:
                    row['observation']=target['observation']
                    row['rationale']['observation']='The knock establishes a local causal participant only; no later answer supplies identity'
            return result
        self.assertTrue(self.run_step('order','arrival',dict(draft=source,source_review=self.observed_review(source)),1))
        refused=review(source)
        key=next(iter(checked(self.project,source)['listener_targets']))
        refused['checks'][key][0].update(decision='ambiguous',competing_targets=['另一位来客'])
        self.assertTrue(self.run_step('order','arrival',dict(draft=source,source_review=refused),1))
        order=self.run_step('order','arrival',dict(draft=source,source_review=review(source)))
        candidate=self.run_step('review','arrival',dict(order=order,author='director',action='unchanged'))
        self.run_step('accept','arrival',dict(packet=candidate,review=review(candidate)))
        doc,_=prep.load_chapter(self.project,self.project.chapter('arrival'))
        self.assertEqual(doc['characters'],body['characters'])
        bad=copy.deepcopy(proof);bad['observation']=self.ref(4)
        self.assertTrue(self.source(body,[bad],status=1))

    def test_reported_historical_address_is_content_not_current_listener(self):
        body=self.configure()
        self.lines[2]='周宁想起林青曾说：“回去吧。”'
        (self.book.root/'sources/arrival.txt').write_text('\n'.join(self.lines)+'\n')
        role=body['beats'][0]['scene']['roles'][0]
        role.update(mode='reported',listener_status='none',surface='回忆林青早前对周宁的劝告')
        role.pop('to');role.pop('recipient_evidence')
        cut=self.lines[2].index('“')
        body['beats'][0]['spans'][:0]=[dict(line=3,start=0,end=cut,speaker='narrator',mode='narration'),
            dict(line=3,start=cut,end=len(self.lines[2]),speaker='周宁',mode='reported')]
        body['beats'][0]['evidence']=[self.ref(n) for n in range(1,5)]
        self.source(body,[])
