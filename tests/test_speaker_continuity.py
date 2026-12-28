"""Native staged continuity with synthetic sources; no model or network."""
import copy
import unittest

import test_reconcile as staged
from director_synthesis import checked
from pipeline_contract import Project, read_json, write_json
import preproduction as prep


class SpeakerContinuityTests(unittest.TestCase):
    setUp = staged.Ordered.setUp
    run_step = staged.Ordered.run_step

    def approval(self, ref):
        review = staged.Ordered.approval(self, ref)
        packet = checked(Project(self.book.config), ref)
        chapter = packet["source"]["chapter"] if "source" in packet else packet["document"]["scope_id"]
        lines = Project(self.book.config).source(Project(self.book.config).chapter(chapter))[1].splitlines()
        for key in review["checks"]:
            if "@" in key and not key.startswith("prior_speaker["):
                review["checks"][key] = [dict(line=int(n), quote=lines[int(n)-1], decision="accept")
                                           for n in key.partition("@")[2].split(",")]
        return review

    def configure(self):
        (self.book.root / "sources/arrival.txt").write_text('The keeper speaks.\n“Wait here.\n')
        (self.book.root / "sources/loss.txt").write_text('“Wait here.”\nThe keeper had said those words.\n')
        self.project = Project(self.book.config)

    def ref(self, chapter, line):
        lines = self.project.source(self.project.chapter(chapter))[1].splitlines()
        return dict(chapter_id=chapter, start_line=line, end_line=line, quote=lines[line-1])

    def body(self, chapter, *, keeper=True):
        body = self.book.body(chapter)
        line = 2 if chapter == "arrival" else 1
        evidence = [self.ref(chapter, 1)]
        if chapter == "arrival":
            evidence.append(self.ref(chapter, 2))
        for field in ("beats", "characters", "threads"):
            for row in body[field]:
                row["evidence"] = copy.deepcopy(evidence)
        body["threads"] = []
        body["characters"][0].update(as_of_line=1, evidence=[self.ref(chapter, 1)])
        if chapter == "loss" and not keeper:
            body["characters"][0].update(as_of_line=2, evidence=[self.ref(chapter, 2)])
        speaker = "keeper" if keeper else "narrator"
        role = dict(line=line, speaker=speaker, mode="dialogue", listener_status="unknown",
                    want="wait", obstacle="unclear", surface="quiet", subtext="uncertain",
                    knows="current words", play="plain", avoid="no invented motive")
        body["beats"][0].update(scene=dict(pov="narrator", distance="neutral", roles=[role]),
                                  spans=[dict(line=line, start=0, end=len(self.ref(chapter, line)["quote"]),
                                              speaker=speaker, mode="dialogue")])
        return body

    def draft_body(self, chapter, body):
        key = self.run_step("source", chapter)["source_key"]
        draft = self.run_step("source", chapter, dict(source_key=key, author="writer", body=body))
        return self.run_step("order", chapter, dict(draft=draft, source_review=self.approval(draft)))

    def accept_previous(self):
        order = self.draft_body("arrival", self.body("arrival"))
        packet = self.run_step("review", "arrival", dict(order=order, action="unchanged", author="director"))
        self.run_step("accept", "arrival", dict(packet=packet, review=self.approval(packet)))

    def proof(self):
        path = prep.analysis_path(self.project, "chapter", "arrival")
        return dict(speaker="keeper", analysis=prep.file_ref(self.project, path),
                    source=read_json(path)["sources"][0],
                    prior_evidence=[self.ref("arrival", 1), self.ref("arrival", 2)],
                    current_evidence=self.ref("loss", 1))

    def proposal(self):
        self.configure()
        self.accept_previous()
        order = self.draft_body("loss", self.body("loss", keeper=False))
        return dict(order=order, action="replace", author="director", changes=self.body("loss"),
                    speaker_continuity=self.proof())

    def verdict(self, packet):
        result = self.approval(packet)
        fields = checked(self.project, packet)
        for key in result["checks"]:
            if key.startswith("prior_speaker["):
                result["checks"][key] = [dict(line=n, quote=self.ref("arrival", n)["quote"], decision="accept")
                                           for n in (1, 2)]
        return result

    def test_native_accept_and_reload_requires_prior_and_current_independent_review(self):
        proposal = self.proposal()
        packet = self.run_step("review", "loss", proposal)
        data = checked(self.project, packet)
        self.assertIn("prior_speaker[arrival]@1,2", data["checks"])
        self.assertIn("speaker_continuity@1", data["checks"])
        with self.assertRaisesRegex(ValueError, "accepted ordered"):
            prep.validate_analysis(self.project, data["document"], "chapter", "loss", [self.project.chapter("loss")],
                                   [], check_memory=False, screen=False)
        for kind in ("missing", "wrong_source", "rejected", "same_author", "current_only"):
            review = self.verdict(packet)
            key = "prior_speaker[arrival]@1,2"
            if kind == "missing":
                review["checks"][key].pop()
            elif kind == "wrong_source":
                review["checks"][key][0]["quote"] = self.ref("loss", 1)["quote"]
            elif kind == "rejected":
                review["checks"][key][0]["decision"] = "reject"
            elif kind == "same_author":
                review["reviewer"] = "director"
            else:
                del review["checks"]["speaker_continuity@1"]
            with self.subTest(kind=kind):
                self.assertIn("independent", self.run_step("accept", "loss", dict(packet=packet, review=review), 1))
        self.run_step("accept", "loss", dict(packet=packet, review=self.verdict(packet)))
        doc, _ = prep.load_chapter(self.project, self.project.chapter("loss"))
        self.assertEqual(doc["speaker_continuity"], self.proof())
        self.assertEqual(doc["beats"][0]["spans"][0]["speaker"], "keeper")
        self.assertEqual({r["chapter_id"] for r in doc["characters"][0]["evidence"]}, {"loss"})
        prior = prep.analysis_path(self.project, "chapter", "arrival")
        old = read_json(prior)
        write_json(prior, dict(old, summary="altered accepted body"))
        with self.assertRaises(ValueError):
            prep.load_chapter(self.project, self.project.chapter("loss"))

    def test_proof_rejects_wrong_identity_quote_order_scope_and_ungrounded_claims(self):
        proposal = self.proposal()
        unproved = copy.deepcopy(proposal)
        del unproved["speaker_continuity"]
        self.assertIn("future identity", self.run_step("review", "loss", unproved, 1))
        for kind in ("identity", "analysis", "source", "future", "quote", "pronouns", "listener", "later", "future_voice"):
            candidate = copy.deepcopy(proposal)
            proof = candidate["speaker_continuity"]
            if kind == "identity":
                proof["speaker"] = "stranger"
            elif kind == "analysis":
                proof["analysis"]["sha256"] = "a"*64
            elif kind == "source":
                proof["source"]["sha256"] = "a"*64
            elif kind == "future":
                proof["analysis"] = dict(path="artifacts/preproduction/chapters/loss.json", sha256="a"*64)
            elif kind == "quote":
                proof["prior_evidence"][1]["quote"] = "“Something unrelated."
            elif kind == "pronouns":
                proof["prior_evidence"] = proof["prior_evidence"][1:]
            elif kind == "listener":
                candidate["changes"]["beats"][0]["scene"]["roles"][0].update(listener_status="self")
            elif kind == "future_voice":
                candidate["changes"]["characters"][0]["voice_profile"] = "keeper"
            else:
                proof["current_evidence"] = self.ref("loss", 2)
            with self.subTest(kind=kind):
                self.assertTrue(self.run_step("review", "loss", candidate, 1))
        (self.book.root / "sources/arrival.txt").write_text('Changed source.\n“Wait here.\n')
        self.assertTrue(self.run_step("review", "loss", proposal, 1))

    def test_no_prior_acceptance_or_source_only_scope_relaxation(self):
        self.configure()
        body = self.body("loss")
        doc = prep.wrap(self.project, "chapter", "loss", [self.project.chapter("loss")], body)
        prep.validate_analysis(self.project, doc, "chapter", "loss", [self.project.chapter("loss")], [], screen=False)
        doc["characters"][0]["evidence"].append(self.ref("arrival", 1))
        with self.assertRaisesRegex(ValueError, "snapshot"):
            prep.validate_analysis(self.project, doc, "chapter", "loss", [self.project.chapter("loss")], [], screen=False)
        key = self.run_step("source", "loss")["source_key"]
        body["speaker_continuity"] = {}
        self.assertIn("body only", self.run_step("source", "loss", dict(body=body, source_key=key, author="writer"), 1))
        draft = self.run_step("source", "loss", dict(body=self.body("loss", keeper=False), source_key=key, author="writer"))
        self.assertTrue(self.run_step("order", "loss", dict(draft=draft, source_review=self.approval(draft)), 1))

    def test_rejected_predecessor_and_different_repeated_words_are_not_continuity(self):
        self.configure()
        order = self.draft_body("arrival", self.body("arrival"))
        packet = self.run_step("review", "arrival", dict(order=order, action="unchanged", author="director"))
        review = self.approval(packet)
        review["decision"] = "rejected"
        self.assertIn("independent", self.run_step("accept", "arrival", dict(packet=packet, review=review), 1))
        self.assertFalse(prep.analysis_path(self.project, "chapter", "arrival").exists())
        self.run_step("accept", "arrival", dict(packet=packet, review=self.approval(packet)))
        (self.book.root / "sources/loss.txt").write_text('“Wait outside.”\nThe keeper had said those words.\n')
        order = self.draft_body("loss", self.body("loss", keeper=False))
        proposal = dict(order=order, action="replace", author="director", changes=self.body("loss"),
                        speaker_continuity=self.proof())
        self.assertIn("exact repeated", self.run_step("review", "loss", proposal, 1))

