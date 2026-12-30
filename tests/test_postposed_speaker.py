"""Synthetic source-time postposed attribution; no model or book material."""
import copy
import unittest

import test_reconcile as staged
import preproduction as prep
from director_synthesis import checked
from director_semantic_review import validate
from pipeline_contract import Project


class PostposedSpeakerTests(unittest.TestCase):
    setUp = staged.Ordered.setUp
    run_step = staged.Ordered.run_step

    def body(self, lines):
        (self.book.root / "sources/arrival.txt").write_text("\n".join(lines) + "\n")
        self.project = Project(self.book.config)
        refs = [dict(chapter_id="arrival", start_line=i, end_line=i, quote=text)
                for i, text in enumerate(lines, 1) if text.strip()]
        body = self.book.body()
        body["threads"] = []
        body["characters"][0].update(name="林舟", aliases=[], evidence=[refs[0], refs[-1]])
        roles, spans = [], []
        for ref in refs[:-1]:
            n, text = ref["start_line"], ref["quote"]
            roles.append(dict(line=n, speaker="林舟", mode="dialogue", listener_status="unknown",
                want="表达眼前意思", obstacle="情况未明", surface=text, subtext="意图待审",
                knows="眼前话语", play="自然", avoid="不添身份"))
            spans.append(dict(line=n, start=0, end=len(text), speaker="林舟", mode="dialogue"))
        body["beats"][0].update(evidence=refs, spans=spans, scene=dict(pov="narrator", distance="neutral", roles=roles))
        return body

    def approval(self, ref):
        packet = checked(self.project, ref)
        lines = self.project.source(self.project.chapter("arrival"))[1].splitlines()
        return dict(target=packet["target"], reviewer="independent-reader", decision="approved",
            checks={k: [dict(line=n, quote=lines[n-1], decision="accept") for n in
                ([int(v) for v in k.partition("@")[2].split(",")] if "@" in k else [1])]
                for k in packet["checks"]})

    def draft(self, body):
        key = self.run_step("source", "arrival")["source_key"]
        return self.run_step("source", "arrival", dict(source_key=key, author="writer", body=body))

    def test_native_single_accept_reload_and_source_hash(self):
        self.accept_lines(["“沿着小路走吧。”", "", "林舟低声说道。"])

    def test_native_continuous_run_with_indentation_and_blank(self):
        self.accept_lines(["  “先等等。”", "", " “风太大。”", "“明早再走。”", "  林舟低声说道。"])

    def test_tag_only_character_evidence_is_structurally_eligible(self):
        self.accept_lines(["“等等。”", "林舟说道。"], tag_only=True)

    def test_native_whole_line_roles_without_spans(self):
        self.accept_lines(["“等等。”", "", "林舟说道。"], roles_only=True)

    def test_leading_indentation_can_remain_a_narration_formatting_span(self):
        self.accept_lines(["   “等等。”", "", "  林舟说道。"], split_indent=True)

    def accept_lines(self, lines, tag_only=False, roles_only=False, split_indent=False):
        body = self.body(lines)
        if tag_only: body["characters"][0]["evidence"] = body["characters"][0]["evidence"][-1:]
        if roles_only: body["beats"][0].pop("spans")
        if split_indent:
            body["beats"][0]["spans"][0]["start"] = 3
            body["beats"][0]["spans"].insert(0, dict(line=1, start=0, end=3, speaker="narrator", mode="narration"))
        draft = self.draft(body)
        packet = checked(self.project, draft)
        self.assertTrue(any(k.startswith("postposed_speaker[") for k in packet["checks"]))
        order = self.run_step("order", "arrival", dict(draft=draft, source_review=self.approval(draft)))
        final = self.run_step("review", "arrival", dict(order=order, action="unchanged", author="editor"))
        self.run_step("accept", "arrival", dict(packet=final, review=self.approval(final)))
        doc, _ = prep.load_chapter(self.project, self.project.chapter("arrival"))
        self.assertEqual(doc["beats"][0]["scene"]["roles"][0]["speaker"], "林舟")
        from precast import chapter_skeleton
        skeleton, _ = chapter_skeleton(self.project, self.project.chapter("arrival"), None)
        self.assertEqual(skeleton["source_segments"][0]["speaker"], "林舟")
        # A changed exact source must invalidate the accepted result.
        path = self.book.root / "sources/arrival.txt"
        path.write_text(path.read_text() + "另一天。\n")
        with self.assertRaises(ValueError):
            prep.load_chapter(self.project, self.project.chapter("arrival"))

    def test_independent_verdict_all_lines_and_both_stages(self):
        body = self.body(["“等等。”", "“明早走。”", "", "林舟说道。"])
        draft = self.draft(body)
        for fault in ("missing", "rejected", "same_author", "cropped"):
            review = self.approval(draft)
            key = next(k for k in review["checks"] if k.startswith("postposed_speaker["))
            if fault == "missing": review["checks"][key].pop()
            if fault == "rejected": review["checks"][key][0]["decision"] = "reject"
            if fault == "same_author": review["reviewer"] = "writer"
            if fault == "cropped": review["checks"][key][-1]["quote"] = "林舟"
            self.assertIn("independent", self.run_step("order", "arrival", dict(draft=draft, source_review=review), 1))
        order = self.run_step("order", "arrival", dict(draft=draft, source_review=self.approval(draft)))
        final = self.run_step("review", "arrival", dict(order=order, action="unchanged", author="editor"))
        review = self.approval(final)
        key = next(k for k in review["checks"] if k.startswith("postposed_speaker["))
        del review["checks"][key]
        self.assertIn("independent", self.run_step("accept", "arrival", dict(packet=final, review=review), 1))

    def test_legacy_review_string_cannot_replace_exact_postposed_verdicts(self):
        from director_semantic_review import check_review
        review = dict(target="target", reviewer="other", decision="approved",
            checks={"postposed_speaker[林舟]@1,3": "approved earlier"})
        with self.assertRaisesRegex(ValueError, "independent review"):
            check_review(review, "target", "writer", list(review["checks"]),
                         lines=["“等等。”", "", "林舟说道。"], legacy=True)

    def test_unrelated_reveal_competition_modes_and_other_fields_still_hold(self):
        for lines in (["“等等。”", "过了三天。", "林舟说道。"],
                      ["“等等。”", "后来才知来人是林舟。"],
                      ["“等等。”", "林舟对另一个人说道。"],
                      ["“等等。”", "林舟或周云说道。"],
                      ["“等等。”", "林舟没有说道。"],
                      ["“等等。”", "林舟问道：“谁？”"]):
            body = self.body(lines)
            with self.subTest(lines=lines):
                self.assertIn("future identity", self.run_step("source", "arrival", dict(
                    source_key=self.run_step("source", "arrival")["source_key"], author="writer", body=body), 1))
        lines = ["“等等。”", "“明早走。”", "林舟说道。"]
        body = self.body(lines)
        for fault in ("unknown", "other", "inner", "pov", "trait", "direct", "stale", "partial_span", "alias"):
            doc = prep.wrap(self.project, "chapter", "arrival", [self.project.chapter("arrival")], copy.deepcopy(body))
            beat = doc["beats"][0]
            if fault in ("unknown", "other"): beat["spans"][1]["speaker"] = "unknown" if fault == "unknown" else "周云"
            if fault == "inner": beat["spans"][0]["mode"] = "inner"
            if fault == "pov": beat["scene"]["pov"] = "林舟"
            if fault == "trait": beat["scene"]["roles"][0]["play"] = "林舟的成熟声线"
            if fault == "partial_span": beat["spans"][0]["end"] -= 1
            if fault == "alias": doc["characters"][0].update(name="周云", aliases=["林舟"])
            if fault == "stale": doc["characters"][0]["evidence"][0]["quote"] = "旧证据"
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                validate(doc, lines, **({} if fault == "direct" else dict(warnings=[])))


if __name__ == "__main__":
    unittest.main()
