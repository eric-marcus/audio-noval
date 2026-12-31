"""Budgets and temporal retrieval are verified without calling any models."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_preproduction as fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from context_builder import ContextBuilder, source_chunks
from pipeline_contract import Project, read_json, sha256, validate_schema, write_json
from director_fixture import reviewed


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.book = fixture.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.config = self.book.root, self.book.config

    def manual_project(self, update=None):
        data = read_json(self.config)
        data["preproduction"] = {"required": False}
        if update:
            update(data)
        write_json(self.config, data)
        return Project(self.config)

    def test_writer_lexical_hints_are_advisory_but_aliases_are_not(self):
        project = self.manual_project()
        chapter = project.chapter("arrival")
        (self.root / chapter["source"]).write_text("他在门口。\n林舟不知道该怎么办，周围的人很安静。那人叫小林。")
        builder = ContextBuilder(project, load_bible=False)
        doc = self.book.body()
        doc["characters"] = [dict(name="林舟", aliases=["小林"],
                                  evidence=[dict(chapter_id="arrival", start_line=2, end_line=2)])]
        cue = dict(speaker="narrator", line=1, play="周围的人很安静")
        builder.scene_notes = {"arrival": [cue]}
        with patch.object(builder, "analysis", return_value=doc):
            prompt, packet = builder.prepare(chapter, 1, 1)
            self.assertTrue(packet["metrics"]["lexical_hints"])
            self.assertNotIn("lexical_hint", prompt)
            validate_schema(packet, "context")
            for name in ("林舟", "小林"):
                cue["avoid"] = f"不要像{name}"
                with self.assertRaisesRegex(ValueError, "future identity"):
                    builder.prepare(chapter, 1, 1)

    def test_unused_cast_and_global_summary_do_not_inflate_prompt(self):
        def configure(data):
            data["context"] = "FUTURE_GLOBAL_PLOT " * 10000
            data["voices"].update({f"offstage-{i}": {"id": f"v{i}", "description": "IRRELEVANT " * 100}
                                   for i in range(200)})
        project = self.manual_project(configure)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 2)
        self.assertEqual(packet["speakers"], ["keeper", "narrator"])
        self.assertNotIn("offstage", prompt)
        self.assertNotIn("FUTURE_GLOBAL_PLOT", prompt)
        self.assertNotIn("demo-keeper-not-a-real-voice", prompt)
        self.assertLess(len(prompt), 3000)
        self.assertEqual(packet["omitted"]["unscoped_global_context"], 1)

    def test_support_is_bounded_by_actual_serialized_length(self):
        def configure(data):
            data["context_budget"] = {"max_prompt_chars": 1700, "max_support_chars": 180}
            data["voices"]["keeper"]["description"] = "LONG_VOICE_BRIEF " * 500
        project = self.manual_project(configure)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 2)
        validate_schema(packet, "context")
        self.assertLessEqual(len(prompt), 1700)
        self.assertLessEqual(packet["metrics"]["support_chars"], 180)
        self.assertEqual(packet["metrics"]["prompt_chars"], len(prompt))
        self.assertEqual(packet["prompt_sha256"], sha256(prompt.encode()))
        self.assertGreater(packet["omitted"]["voice_brief"], 0)
        self.assertNotIn("LONG_VOICE_BRIEF", prompt)
        self.assertTrue(prompt.endswith((self.root / "sources/arrival.txt").read_text()))

    def test_zero_support_budget_and_reference_cap(self):
        project = self.manual_project(lambda d: d.update(context_budget={"max_support_chars": 0, "max_references": 0}))
        prompt, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 2)
        self.assertEqual(packet["support"], [])
        self.assertEqual(packet["references"], [])
        self.assertEqual(packet["metrics"]["support_chars"], 0)
        self.assertIn("SPEAKERS", prompt)
        self.assertIn("SOURCE arrival:L1-2", prompt)

    def test_director_corrections_apply_only_to_their_source_window(self):
        project = self.manual_project()
        builder = ContextBuilder(project, window_directives=[
            {"chapter_id": "arrival", "start_line": 2, "end_line": 2, "text": "LATE_SCENE_ONLY"}])
        early, _packet = builder.prepare(project.chapter("arrival"), 1, 1)
        later, _packet = builder.prepare(project.chapter("arrival"), 2, 2)
        self.assertNotIn("LATE_SCENE_ONLY", early)
        self.assertIn("LATE_SCENE_ONLY", later)
        crossing = ContextBuilder(project, window_directives=[
            {"chapter_id": "arrival", "start_line": 1, "end_line": 2, "text": "CROSSES_CHUNKS"}])
        with self.assertRaisesRegex(ValueError, "fit within one source chunk"):
            crossing.prepare(project.chapter("arrival"), 1, 1)

    def test_scoped_rules_match_terms_speakers_or_chapter_and_remain_required(self):
        def configure(data):
            data["scoped_rules"] = [
                {"id": "harbor", "terms": ["harbor"], "text": "APPROVED_HARBOR_RULE"},
                {"id": "keeper", "speakers": ["keeper"], "text": "APPROVED_KEEPER_RULE"},
                {"id": "chapter", "chapter_ids": ["arrival"], "text": "APPROVED_CHAPTER_RULE"},
                {"id": "unrelated", "terms": ["dragon"], "text": "EXCLUDED_RULE"},
            ]
            data["context_budget"] = {"max_support_chars": 0}
        project = self.manual_project(configure)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 2)
        self.assertEqual(packet["scoped_rule_ids"], ["harbor", "keeper", "chapter"])
        for marker in ("APPROVED_HARBOR_RULE", "APPROVED_KEEPER_RULE", "APPROVED_CHAPTER_RULE"):
            self.assertIn(marker, prompt)
        self.assertNotIn("EXCLUDED_RULE", prompt)

    def test_required_rule_overflow_fails_before_model_without_silent_truncation(self):
        self.manual_project(lambda d: d.update(rules=["MANDATORY " * 1000], context_budget={"max_prompt_chars": 1800}))
        with patch("model_client.call_with_retries") as model:
            result = self.book.cli("generate", "--chapter", "arrival", status=1)
        model.assert_not_called()
        self.assertIn("nothing was silently removed", result["errors"][0])

    def test_source_chunking_preserves_repeated_text_and_exact_line_ranges(self):
        source = "同一句。\n同一句。\n最后一句。\n"
        chunks = source_chunks(source, 6)
        self.assertEqual("".join(c["text"] for c in chunks), source)
        self.assertEqual([(c["start_line"], c["end_line"]) for c in chunks], [(1, 1), (2, 2), (3, 3)])
        self.assertEqual(chunks[0]["text"], chunks[1]["text"])

    def test_oversize_source_line_fails_before_any_model_call(self):
        self.manual_project()
        source = "X" * 5000 + "\n"
        (self.root / "sources/arrival.txt").write_text(source)
        with patch("model_client.call_with_retries") as model:
            result = self.book.cli("generate", "--chapter", "arrival", "--chunk-chars", "4000", status=1)
        model.assert_not_called()
        self.assertIn("source line L1", result["errors"][0])
        self.assertEqual((self.root / "sources/arrival.txt").read_text(), source)

    def test_cli_context_and_lookup_are_bounded_and_do_not_require_models(self):
        self.manual_project()
        context = self.book.cli("context", "--chapter", "arrival", "--start-line", "1", "--end-line", "2")
        packet = read_json(self.root / context["artifacts"]["context"])
        prompt = (self.root / context["artifacts"]["prompt"]).read_text()
        self.assertEqual(packet["metrics"]["prompt_chars"], len(prompt))
        validate_schema(packet, "context")
        result = self.book.cli("lookup", "--chapter", "arrival", "--start-line", "2", "--end-line", "2")
        excerpt = read_json(self.root / result["artifacts"]["excerpt"])
        self.assertEqual(excerpt["text"], (self.root / "sources/arrival.txt").read_text().splitlines(keepends=True)[1])

    def test_lookup_can_read_original_before_bible_and_rejects_large_ranges(self):
        result = self.book.cli("lookup", "--chapter", "arrival", "--start-line", "1", "--end-line", "1")
        self.assertIn("excerpt", result["artifacts"])
        data = read_json(self.config)
        data["context_budget"] = {"max_lookup_chars": 5}
        write_json(self.config, data)
        result = self.book.cli("lookup", "--chapter", "arrival", "--start-line", "1", "--end-line", "1", status=1)
        self.assertIn("max_lookup_chars", result["errors"][0])
        self.book.cli("lookup", "--chapter", "arrival", "--start-line", "0", "--end-line", "1", status=1)

    def test_completed_previous_chapter_state_is_retrieved_without_its_summary(self):
        self.book.approve()
        project = Project(self.config)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("loss"), 1, 2)
        states = [item for item in packet["support"] if item["kind"] == "state"]
        self.assertEqual(states[0]["state"], "welcoming")
        self.assertEqual(states[0]["chapter_id"], "arrival")
        self.assertNotIn("Quiet arrival", prompt)
        self.assertNotIn("Later loss", prompt)
        self.assertNotIn('"state":"grieving"', prompt)

    def test_lookback_can_be_disabled_without_reapproving_bible(self):
        self.book.approve()
        data = read_json(self.config)
        data["context_budget"] = {"previous_chapters": 0}
        write_json(self.config, data)
        project = Project(self.config)
        _, packet = ContextBuilder(project).prepare(project.chapter("loss"), 1, 2)
        self.assertFalse(any(item["kind"] == "state" for item in packet["support"]))

    def test_long_knowledge_lists_do_not_displace_short_character_state(self):
        self.book.analyze_all()
        path = self.root / "artifacts/preproduction/chapters/arrival.json"
        document = read_json(path)
        document["characters"][0]["knowledge"] = ["VERY_LONG_KNOWLEDGE " * 500]
        write_json(path, document)
        self.book.volumes()
        result = reviewed(self.book, self.book.cli("build-bible"))
        path = self.root / result["artifacts"]["casting"]
        casting = read_json(path)
        casting["reviewer"] = "editor"
        write_json(path, casting)
        self.book.cli("approve-bible", "--input", path.relative_to(self.root).as_posix())
        data = read_json(self.config)
        data["context_budget"] = {"max_support_chars": 800}
        write_json(self.config, data)
        project = Project(self.config)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("loss"), 1, 2)
        self.assertTrue(any(s["kind"] == "state" and s["state"] == "welcoming" for s in packet["support"]))
        self.assertTrue(any(s["kind"] == "voice_brief" and s["speaker"] == "keeper" for s in packet["support"]))
        self.assertTrue(any(s["kind"] == "performance" and s["emotion"] == "grief" for s in packet["support"]))
        self.assertNotIn("VERY_LONG_KNOWLEDGE", prompt)
        self.assertEqual(packet["omitted"]["knowledge"], 1)
        self.assertIn("VERY_LONG_KNOWLEDGE", (self.root / "artifacts/preproduction/chapters/arrival.json").read_text())

    def test_line_scoped_snapshots_never_inject_end_of_chapter_knowledge(self):
        text = 'The harbor was quiet.\nThe keeper waited.\nA boat appeared.\nThe keeper discovered the secret.\n'
        (self.root / "sources/arrival.txt").write_text(text)
        self.book.analyze_all()
        project = Project(self.config)
        path = self.root / "artifacts/preproduction/chapters/arrival.json"
        document = read_json(path)
        document["summary"] = "FUTURE_SUMMARY_POISON"
        early = document["characters"][0]
        early.update(as_of_line=1, state_after="STILL_UNAWARE", knowledge=["EARLY_KNOWLEDGE_ONLY"])
        late = copy.deepcopy(early)
        late.update(as_of_line=4, state_after="SECRET_KNOWN_AT_END", knowledge=["FUTURE_SECRET_POISON"],
                    evidence=[{"chapter_id": "arrival", "start_line": 4, "end_line": 4,
                               "quote": "The keeper discovered the secret."}])
        document["characters"].append(late)
        document["beats"].append({"id": "late", "event": "FUTURE_PLOT_POISON", "emotion": "FUTURE_EMOTION_POISON", "tension": 5,
                                   "evidence": late["evidence"]})
        write_json(path, document)
        self.book.volumes()
        result = reviewed(self.book, self.book.cli("build-bible"))
        casting_path = self.root / result["artifacts"]["casting"]
        casting = read_json(casting_path)
        casting["reviewer"] = "editor"
        write_json(casting_path, casting)
        self.book.cli("approve-bible", "--input", casting_path.relative_to(self.root).as_posix())
        project = Project(self.config)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 2, 3)
        self.assertIn("EARLY_KNOWLEDGE_ONLY", prompt)
        self.assertIn("STILL_UNAWARE", prompt)
        for marker in ("FUTURE_SUMMARY_POISON", "FUTURE_SECRET_POISON", "FUTURE_PLOT_POISON", "FUTURE_EMOTION_POISON", "SECRET_KNOWN_AT_END"):
            self.assertNotIn(marker, prompt)
        self.assertEqual([s["as_of_line"] for s in packet["support"] if s["kind"] == "state"], [1])

    def test_analysis_snapshot_cannot_claim_a_time_before_its_evidence(self):
        self.book.analyze_all()
        path = self.root / "artifacts/preproduction/chapters/arrival.json"
        document = read_json(path)
        document["characters"][0].update(as_of_line=1, evidence=[{
            "chapter_id": "arrival", "start_line": 2, "end_line": 2, "quote": '"Welcome home," the keeper said.'}])
        write_json(path, document)
        result = self.book.cli("summarize-volume", "--volume", "v1", "--dry-run", status=1)
        self.assertIn("as_of_line", result["errors"][0])

    def test_legacy_embedded_bible_still_uses_bounded_external_materials(self):
        result = self.book.approve()
        path = self.root / result["artifacts"]["bible"]
        bible = read_json(path)
        for scope in ("chapters", "volumes"):
            bible[scope] = {key: read_json(self.root / ref["path"]) for key, ref in bible[scope].items()}
        bible["schema_version"] = "1.0"
        write_json(path, bible)
        data = read_json(self.config)
        data["preproduction"]["bible_sha256"] = sha256(path.read_bytes())
        write_json(self.config, data)
        project = Project(self.config)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 2)
        self.assertNotIn("Quiet arrival", prompt)
        self.assertLessEqual(len(prompt), packet["budgets"]["max_prompt_chars"])

    def test_generate_persists_exact_per_chunk_context_and_metrics(self):
        self.manual_project()
        result = self.book.cli("generate", "--chapter", "arrival", "--dry-run", "--chunk-chars", "35")
        directory = self.root / result["artifacts"]["prompts"]
        prompts = sorted(directory.glob("*.txt"))
        packets = sorted(directory.glob("*.context.json"))
        self.assertEqual(len(prompts), len(packets))
        self.assertGreater(len(prompts), 1)
        for prompt, packet_path in zip(prompts, packets):
            packet = read_json(packet_path)
            self.assertEqual(packet["prompt_sha256"], sha256(prompt.read_bytes()))
            self.assertLessEqual(packet["metrics"]["prompt_chars"], packet["budgets"]["max_prompt_chars"])


if __name__ == "__main__":
    unittest.main()


class SilentReceiverContextTests(unittest.TestCase):
    setUp=ContextTests.setUp
    manual_project=ContextTests.manual_project
    def test_source_receiver_is_not_added_to_speaking_voice_inventory(self):
        p=self.manual_project();builder=ContextBuilder(p)
        builder.scene_notes={'arrival':[dict(line=1,speaker='narrator',to='source-local observer',play='Quietly')]}
        prompt,packet=builder.prepare(p.chapter('arrival'),1,1)
        self.assertNotIn('source-local observer',packet['speakers'])
        self.assertIn('source-local observer',prompt)
        self.assertIn('not voice permission',prompt)
