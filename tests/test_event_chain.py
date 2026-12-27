"""Regression cases for semantic event grouping, through CLI with an offline model."""
import json
import unittest
from unittest.mock import patch

import test_preproduction
from pipeline_contract import Project, read_json, write_json, file_sha256
import preproduction as prep


class EventChainTests(unittest.TestCase):
    def setUp(self):
        self.book = test_preproduction.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.cli = self.book.root, self.book.cli
        self.book.analyze_all()
        project = Project(self.book.config)
        doc_path = prep.analysis_path(project, "chapter", "arrival")
        arrival = read_json(doc_path)
        arrival["beats"][0].update(event="The traveler investigates the harbor.", tension=3, emotion="calm")
        arrival["beats"].append({**arrival["beats"][0], "id": "b02",
                                 "event": "The harbor search ends; the traveler follows the keeper."})
        write_json(doc_path, arrival)
        doc_path = prep.analysis_path(project, "chapter", "loss")
        loss = read_json(doc_path)
        loss["beats"][0].update(event="The traveler follows the keeper and discovers the loss.", tension=3, emotion="calm")
        write_json(doc_path, loss)
        self.book.volumes()

    def model(self, project, args, prompt, tag):
        self.assertLessEqual(len(prompt), 12000)
        data = json.loads(prompt.splitlines()[-1])
        if data.get("task") == "event_chain":
            ids = [r["id"] for r in data["beats"]]
            def fragment(keys, title, continues=False):
                return {"beat_ids": keys, "continues_previous": continues, "title": title, "importance": 2,
                        "cause": "An investigation", "participants": ["The traveler"],
                        "actions": ["Search"], "discoveries": ["A clue"], "outcome": "A result",
                        "next_link": "The clue motivates following the keeper"}
            if len(ids) == 3:
                return {"events": [fragment(ids[:1], "Harbor investigation"),
                                   fragment(ids[1:], "Following the keeper")]}
            if data["previous"]:
                return {"events": [fragment(ids, "Following the keeper", True)]}
            return {"events": [fragment(ids[:1], "Harbor investigation"),
                               fragment(ids[1:], "Following the keeper")]}
        rows = data["material"]
        if data["movement"] is None:
            key = rows[0].get("id") or rows[0]["evidence"][0]
            return {"findings": [{"axis": "event", "kind": "fact", "evidence": [key], "text": "A transition"}]}
        self.assertIn("event_chain", data)
        return {"theme": "Return", "narration": "Quiet", "uncertainties": [],
                "findings": [dict(rows[0], axis=a) for a in ("event", "reader", "character", "performance")],
                "movements": [dict(subtext="Trust", delivery="Wait", evidence=[m["id"]],
                                   **{"from": m["from"], "through": m["through"]}) for m in data["movement"]]}

    def test_cli_event_chain_separates_same_tension_and_merges_cross_chapter(self):
        with patch("director_synthesis.ask", side_effect=self.model) as model:
            dry = self.cli("build-bible", "--director-model", "--event-chain", "--dry-run")
            model.assert_not_called()
            self.assertGreater(dry["metrics"]["director_event_packets"], 0)
            result = self.cli("build-bible", "--director-model", "--event-chain")
            event_path = self.root / result["artifacts"]["director_events"]
            events = read_json(event_path)["events"]
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]["title"], "Harbor investigation")
            self.assertEqual(events[1]["title"], "Following the keeper")
            self.assertEqual(events[1]["start"][0], "arrival")
            self.assertEqual(events[1]["end"][0], "loss")
            outline = self.root / result["artifacts"]["outline"]
            self.assertLessEqual(len(outline.read_text()), 10000)
            outline_doc = read_json(outline)
            self.assertEqual(outline_doc["event_chain"]["sha256"], file_sha256(event_path))
            self.assertEqual(outline_doc["event_overview"]["count"], 2)
            initial = model.call_count
            repeated = self.cli("build-bible", "--director-model", "--event-chain", "--force")
            self.assertEqual(model.call_count, initial)
            self.assertEqual(repeated["artifacts"]["director_events"], result["artifacts"]["director_events"])
            from director_fixture import reviewed
            approved = reviewed(self.book, repeated)
            brief = (self.root / approved["artifacts"]["director_brief"]).read_text()
            self.assertIn("Harbor investigation", brief)
            self.assertIn("Following the keeper", brief)
            self.assertLess(brief.index("Harbor investigation"), brief.index("旁白"))
            event_path.write_text("{}")
            error = self.cli("approve-bible", "--input", approved["artifacts"]["casting"], status=1)
            self.assertIn("event", error["errors"][0])

    def test_model_packet_rejects_missing_duplicate_and_fake_beat_ids(self):
        from director_events import validate_packet
        good = {"beat_ids": ["a", "b"], "continues_previous": False, "title": "Search", "importance": 2,
                "cause": "", "participants": [], "actions": ["Search"], "discoveries": [],
                "outcome": "", "next_link": ""}
        validate_packet({"events": [good]}, ["a", "b"], False)
        for ids in (["a"], ["a", "a"], ["a", "x"], ["b", "a"]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                validate_packet({"events": [{**good, "beat_ids": ids}]}, ["a", "b"], False)
        with self.assertRaises(ValueError):
            validate_packet({"events": [{**good, "continues_previous": True}]}, ["a", "b"], False)

    def test_model_packet_continuation_keeps_cross_packet_source_order(self):
        from director_events import combine, validate_packet
        rows = [{"id": "a", "at": ["c1", 1, 1]}, {"id": "b", "at": ["c2", 1, 1]}]
        first = {"beat_ids": ["a"], "continues_previous": False, "title": "Search", "importance": 2,
                 "cause": "", "participants": [], "actions": ["Search"], "discoveries": [],
                 "outcome": "", "next_link": ""}
        second = {**first, "beat_ids": ["b"], "continues_previous": True, "outcome": "Found the answer"}
        validate_packet({"events": [first]}, ["a"], False)
        validate_packet({"events": [second]}, ["b"], True)
        events = combine([{"events": [first]}, {"events": [second]}], rows)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["start"], rows[0]["at"])
        self.assertEqual(events[0]["end"], rows[1]["at"])
        self.assertEqual(len(events[0]["fragments"]), 2)
        self.assertEqual(events[0]["fragments"][-1]["outcome"], "Found the answer")

    def test_local_context_never_leaks_event_outcome_or_future_source_spans(self):
        from director_events import local_context
        chain = {"spans": {"a": ["c1", 1, 2], "b": ["c2", 1, 1]},
                 "events": [{"id": "event01", "title": "Future spoiler",
                             "fragments": [{"beat_ids": ["a", "b"], "outcome": "Future spoiler"}]}]}
        context = local_context(chain, "c1", 1, 2, {"a": "Visible search", "b": "Future spoiler"})
        self.assertEqual(len(context), 1)
        self.assertEqual(context[0]["event_id"], "event01")
        self.assertEqual(context[0]["visible_beat"], "Visible search")
        self.assertNotIn("Future spoiler", str(context))
        self.assertEqual(local_context(chain, "c1", 1, 1), [])


    def test_managed_event_packet_is_metered_and_resumed_after_budget_extension(self):
        from execution_control import Ledger
        project = Project(self.book.config)
        args = ["build-bible", "--director-model", "--event-chain", "--director-calls", "1",
                "--approver", "offline editor"]
        with patch("model_client.call_engine", side_effect=lambda text, *a, **k:
                   json.dumps(self.model(project, None, text, ""))) as engine:
            key = self.cli(*args, "--dry-run")["metrics"]["director_batch_sha256"]
            args.extend(["--approved-director-sha256", key])
            paused = self.cli(*args, status=3)
            self.assertEqual(paused["metrics"]["director_nodes"], 1)
            self.assertEqual(engine.call_count, 1)
            self.assertEqual(Ledger(project).usage(key)["calls"], 1)
            amendment = ["batch-amend", "--batch-id", key, "--operation-id", "event-extra",
                         "--approver", "offline editor", "--reason", "fixture", "--add-calls", "10"]
            change = self.cli(*amendment)["metrics"]["change_sha256"]
            self.cli(*amendment, "--approved-change-sha256", change)
            result = self.cli(*args)
            self.assertGreaterEqual(result["metrics"]["director_cache_hits"], 1)
            self.assertEqual(Ledger(project).usage(key)["calls"], engine.call_count)
            self.assertEqual(result["metrics"]["director_events"], 2)

    def test_review_feedback_rekeys_event_nodes_and_keeps_old_artifact(self):
        with patch("director_synthesis.ask", side_effect=self.model) as model:
            first = self.cli("build-bible", "--director-model", "--event-chain")
            old = self.root / first["artifacts"]["director_events"]
            old_hash = file_sha256(old)
            previous_calls = model.call_count
            second = self.cli("build-bible", "--director-model", "--event-chain", "--force",
                              "--event-feedback", "Keep investigation separate from the next goal.")
            self.assertGreater(model.call_count, previous_calls)
            self.assertNotEqual(first["artifacts"]["director_events"], second["artifacts"]["director_events"])
            self.assertEqual(file_sha256(old), old_hash)
            self.assertEqual(read_json(self.root / second["artifacts"]["director_events"])["feedback"],
                             "Keep investigation separate from the next goal.")
            from director_fixture import reviewed
            reviewed(self.book, second)

    def test_reviewed_context_crosses_window_but_respects_evidence_line(self):
        from director_events import local_context, validate_context

        key = "a"*20
        span = ["arrival", 2, 8]
        chain = {"spans": {key: span},
                 "events": [{"id": "PRIVATE_EVENT_ID", "fragments": [
                     {"beat_ids": [key], "outcome": "PRIVATE_OUTCOME"}]}]}
        citations = {key: {"sources": [{"chapter_id": "arrival", "end_line": 4},
                                        {"chapter_id": "arrival", "end_line": 8}]}}
        notes = {key: {"through_line": 4, "so_far": "Keeper saw the harbor.",
                       "goals": [{"speaker": "keeper", "goal": "Ask what happened"}]}}
        validate_context(notes, chain, citations)
        self.assertEqual(local_context(chain, "arrival", 2, 3, approved=notes), [])
        cue, = local_context(chain, "arrival", 4, 6, approved=notes)
        self.assertEqual(cue["start_line"], 4)
        self.assertEqual(cue["end_line"], 6)
        self.assertEqual(cue["so_far"], notes[key]["so_far"])
        self.assertIn("Ask what happened", str(cue))
        self.assertNotIn("PRIVATE", str(cue))
        self.assertEqual(local_context(chain, "arrival", 4, 6, approved={}), [])
        notes[key]["through_line"] = 3
        with self.assertRaisesRegex(ValueError, "evidence"):
            validate_context(notes, chain, citations)
