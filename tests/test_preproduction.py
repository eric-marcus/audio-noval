"""Evidence, preproduction dependencies and Final Bible approval, all offline."""
import copy
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import audiobook
import preproduction as prep
from pipeline_contract import Project, read_json, sha256, validate_schema, write_json
from director_fixture import reviewed


class PreproductionTests(unittest.TestCase):
    def setUp(self):
        from test_pipeline import offline_routes
        offline_routes(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "book"
        shutil.copytree(ROOT / "examples/minimal", self.root, ignore=shutil.ignore_patterns("artifacts"))
        self.config = self.root / "project.json"
        data = read_json(self.config)
        data["preproduction"] = {"required": True, "bible": "artifacts/preproduction/final_bible.json"}
        data["chapters"][0].update(volume_id="v1", volume_title="Arrival")
        (self.root / "sources/loss.txt").write_text('The keeper grieved.\n"I remember," the keeper said.\n')
        data["chapters"].append({"id": "loss", "title": "Loss", "volume_id": "v2",
                                  "volume_title": "Loss", "source": "sources/loss.txt"})
        write_json(self.config, data)

    def cli(self, command, *options, status=0):
        output = io.StringIO()
        with redirect_stdout(output):
            code = audiobook.main([command, "--project", str(self.config), *options])
        result = json.loads(output.getvalue())
        self.assertEqual(code, status, result)
        validate_schema(result, "result")
        if "result" in result["artifacts"]:
            self.assertEqual(read_json(self.root / result["artifacts"]["result"]), result)
        return result

    def body(self, chapter="arrival"):
        evidence = [{"chapter_id": chapter, "start_line": 1, "end_line": 1,
                     "quote": "The harbor was quiet." if chapter == "arrival" else "The keeper grieved."}]
        return {"summary": "Quiet arrival" if chapter == "arrival" else "Later loss",
                "beats": [{"id": "b01", "event": "Arrival" if chapter == "arrival" else "Loss",
                           "emotion": "calm" if chapter == "arrival" else "grief",
                           "tension": 1 if chapter == "arrival" else 5, "evidence": evidence}],
                "characters": [{"name": "keeper", "aliases": [], "traits": ["patient"],
                                 "state_before": "waiting", "state_after": "welcoming" if chapter == "arrival" else "grieving",
                                 "relationships": ["welcomes the traveler"], "knowledge": ["the traveler arrived"],
                                 "voice_profile": "Warm low register; deliberate pace", "evidence": evidence}],
                "threads": [{"name": "home", "status": "planted", "note": "return motif", "evidence": evidence}],
                "pronunciations": [], "uncertainties": []}

    def analyze_all(self):
        project = Project(self.config)
        for chapter in project.data["chapters"]:
            incoming = self.root / f"incoming-{chapter['id']}.json"
            document = prep.wrap(project, "chapter", chapter["id"], [chapter], self.body(chapter["id"]))
            write_json(incoming, document)
            self.cli("analyze", "--chapter", chapter["id"], "--input", incoming.name)

    def volumes(self):
        project = Project(self.config)
        for volume, chapters in prep.groups(project).items():
            inputs = [prep.load_chapter(project, c)[1] for c in chapters]
            document = prep.wrap(project, "volume", volume, chapters, self.body(chapters[0]["id"]), inputs)
            incoming = self.root / f"incoming-{volume}.json"
            write_json(incoming, document)
            self.cli("summarize-volume", "--volume", volume, "--input", incoming.name)

    def draft(self):
        self.analyze_all()
        self.volumes()
        return self.cli("build-bible")

    def approve(self):
        draft = reviewed(self, self.draft())
        casting_path = self.root / draft["artifacts"]["casting"]
        casting = read_json(casting_path)
        casting["reviewer"] = "human-test-editor"
        casting["voices"]["keeper"]["id"] = "approved-keeper"
        write_json(casting_path, casting)
        return self.cli("approve-bible", "--input", casting_path.relative_to(self.root).as_posix())

    def test_bounded_outline_tracks_extremes_and_end_states_and_rejects_tampering(self):
        self.analyze_all()
        project = Project(self.config)
        path = prep.analysis_path(project, "chapter", "loss")
        doc = read_json(path)
        doc["characters"].extend({**doc["characters"][0], "name": f"support-{i}"} for i in range(300))
        write_json(path, doc)
        self.volumes()
        draft = self.cli("build-bible")
        outline_path = self.root / draft["artifacts"]["outline"]
        self.assertLessEqual(len(outline_path.read_text()), 10_000)
        outline = read_json(outline_path)
        self.assertEqual(outline["narration"]["peak"]["at"], ["loss", 1, 1])
        self.assertEqual(outline["narration"]["opening"]["at"], ["arrival", 1, 1])
        self.assertEqual(outline["characters"][0]["to"], [["loss", 1, 1], "grieving"])
        self.assertGreater(outline["omitted"]["characters"], 0)
        self.assertEqual(outline["threads"][0]["name"], "home")
        outline_path.write_text("{}")
        error = self.cli("approve-bible", "--input", draft["artifacts"]["casting"], status=1)
        self.assertIn("outline changed", error["errors"][0])

    def test_new_projects_require_bible_before_prompt_or_paid_model(self):
        with patch("model_client.call_with_retries") as model:
            result = self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)
        model.assert_not_called()
        self.assertIn("Final Bible required", result["errors"][0])

    def test_analysis_is_available_without_voice_ids(self):
        config = read_json(self.config)
        config["voices"] = {"narrator": {"id": None}}
        config["aliases"] = {}
        write_json(self.config, config)
        result = self.cli("analyze", "--chapter", "arrival", "--dry-run")
        prompt = next((self.root / result["artifacts"]["prompts"]).glob("*.txt")).read_text()
        self.assertIn("L1: The harbor was quiet.", prompt)
        self.assertIn("NEVER a provider voice ID", prompt)

    def test_partial_analysis_resumes_only_validated_chunks(self):
        opening = self.body()
        opening["closing_state"] = {"text": "WAITING_AT_THE_HARBOR",
                                    "evidence": opening["beats"][0]["evidence"]}
        continuation = self.body()
        for field in ("beats", "characters", "threads"):
            for item in continuation[field]:
                item["evidence"] = [{"chapter_id": "arrival", "start_line": 2,
                                     "end_line": 2, "quote": "Welcome home"}]
        with patch("preproduction.ask", side_effect=[opening, ValueError("stop"), continuation]) as ask:
            flags = ["--chapter", "arrival", "--chunk-chars", "22"]
            first = self.cli("analyze", *flags, status=1)
            self.assertIn("stop", first["errors"][0])
            self.cli("analyze", *flags)
            self.assertEqual(ask.call_count, 3)
            prompt = ask.call_args.args[2]
            self.assertEqual(prompt, ask.call_args_list[1].args[2])
            earlier, source = prompt.split("CHAPTER arrival", 1)
            self.assertIn("WAITING_AT_THE_HARBOR", earlier)
            self.assertIn("keeper", earlier)
            self.assertIn("The harbor was quiet.", earlier)
            self.assertNotIn("The harbor was quiet.", source)
        with patch("preproduction.ask", side_effect=[opening, opening]):
            invalid = self.cli("analyze", *flags, "--force", status=1)
            self.assertIn("outside the analysis chunk", invalid["errors"][0])

    def test_model_analysis_has_verified_evidence_and_preserves_original(self):
        original = (self.root / "sources/arrival.txt").read_bytes()
        with patch("model_client.call_with_retries", return_value=json.dumps(self.body())):
            result = self.cli("analyze", "--chapter", "arrival")
        document = read_json(self.root / result["artifacts"]["analysis"])
        validate_schema(document, "analysis")
        self.assertEqual(document["sources"][0]["sha256"], sha256(original))
        self.assertEqual(original, (self.root / "sources/arrival.txt").read_bytes())

    def test_fake_evidence_and_stale_source_are_rejected(self):
        body = self.body()
        body["beats"][0]["evidence"][0]["quote"] = "An invented event."
        with patch("model_client.call_with_retries", return_value=json.dumps(body)):
            result = self.cli("analyze", "--chapter", "arrival", status=1)
        self.assertIn("quote not found", result["errors"][0])
        self.analyze_all()
        (self.root / "sources/arrival.txt").write_text("A rewritten chapter.\n")
        self.assertIn("sources changed", self.cli("summarize-volume", "--volume", "v1", "--dry-run", status=1)["errors"][0])

    def test_complete_bible_has_cross_volume_arcs_and_is_still_a_draft(self):
        result = self.draft()
        bible = read_json(self.root / result["artifacts"]["bible"])
        validate_schema(bible, "bible")
        self.assertEqual(bible["status"], "draft")
        self.assertEqual(list(bible["volumes"]), ["v1", "v2"])
        self.assertEqual(bible["schema_version"], "1.1")
        self.assertEqual(bible["characters"]["keeper"]["profile_refs"], ["arrival", "loss"])
        states = [read_json(self.root / bible["chapters"][chapter]["path"])["characters"][0]["state_after"]
                  for chapter in ("arrival", "loss")]
        self.assertEqual(states, ["welcoming", "grieving"])
        self.assertEqual(set(bible["chapters"]["arrival"]), {"path", "sha256"})
        self.assertNotIn("Quiet arrival", (self.root / result["artifacts"]["bible"]).read_text())
        self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)
        self.assertTrue((self.root / result["artifacts"]["bible_markdown"]).is_file())

    def test_director_interpretation_preview_cache_binding_and_scope(self):
        self.analyze_all()
        self.volumes()
        with patch("model_client.call_with_retries") as model:
            preview = self.cli("build-bible", "--director-model", "--dry-run")
            model.assert_not_called()
            prompt = (self.root / preview["artifacts"]["prompts"] / "part-001.txt").read_text()
            self.assertLessEqual(len(prompt), 12000)
            self.assertIn('"volume","v1"', prompt)
            def answer(text, *args, **kwargs):
                data = json.loads(text.splitlines()[-1])
                if data["movement"] is None:
                    key = next(row["id"] for row in data["material"] if row.get("kind") == "beats")
                    return json.dumps({"findings": [{"kind": "inference", "axis": "reader",
                                                     "text": "Unease", "evidence": [key]}]})
                return json.dumps({"theme": "DIRECTOR_ONLY_THEME", "narration": "Measured pace",
                                   "uncertainties": [], "findings": [
                                       dict(data["material"][i % 2], axis=axis) for i, axis in enumerate(
                                           ("event", "reader", "character", "performance"))],
                                   "movements": [{"from": m["from"], "through": m["through"],
                                                  "subtext": "Unease", "delivery": "Leave room for the response",
                                                  "evidence": [m["id"]]} for m in data["movement"]]})
            model.side_effect = answer
            draft = self.cli("build-bible", "--director-model")
            self.assertEqual(model.call_args.kwargs["duty"], "analysis")
            self.assertEqual(model.call_args_list[0].args[0], prompt)
            rebuilt = self.cli("build-bible", "--director-model", "--force")
            self.assertTrue(rebuilt["metrics"]["director_cache_hit"])
            self.assertEqual(rebuilt["artifacts"]["outline"], draft["artifacts"]["outline"])
            self.assertEqual(model.call_count, 3)
        draft = reviewed(self, draft)
        casting_path = self.root / draft["artifacts"]["casting"]
        casting = read_json(casting_path)
        casting["reviewer"] = "test"
        casting["voices"]["keeper"]["id"] = "approved-keeper"
        write_json(casting_path, casting)
        self.cli("approve-bible", "--input", draft["artifacts"]["casting"])
        from production_batch import director_packet
        project = Project(self.config)
        outline = read_json(self.root / draft["artifacts"]["bible"])["outline"]
        packet = director_packet(project, [project.chapter("arrival")], 3000, outline)
        advice = [item for item in packet["materials"] if item["kind"] == "director_interpretation"]
        self.assertEqual([item["from"] for item in advice], ["arrival"])
        self.assertEqual(advice[0]["delivery"], "Leave room for the response")
        output = self.cli("generate", "--chapter", "arrival", "--dry-run")
        writer = next((self.root / output["artifacts"]["prompts"]).glob("*.txt")).read_text()
        self.assertNotIn("DIRECTOR_ONLY_THEME", writer)
        (self.root / draft["artifacts"]["outline_review"]).write_text("{}")
        denied = self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)
        self.assertIn("interpretation changed", denied["errors"][0])

    def test_director_rejects_invented_movement_before_publication(self):
        self.analyze_all()
        self.volumes()
        body = {"theme": "Home", "narration": "Measured pace", "uncertainties": [],
                "movements": [{"from": "missing", "through": "loss", "subtext": "Unease",
                               "delivery": "Pause"}]}
        with patch("model_client.call_with_retries") as model:
            def answer(text, *args, **kwargs):
                data = json.loads(text.splitlines()[-1])
                if data["movement"] is not None:
                    return json.dumps(body)
                key = next(r["id"] for r in data["material"] if "id" in r)
                return json.dumps({"findings": [{"axis": "event", "kind": "fact", "text": "Arrival",
                                                 "evidence": [key]}]})
            model.side_effect = answer
            error = self.cli("build-bible", "--director-model", status=1)
        self.assertIn("ordered movements", error["errors"][0])
        self.assertFalse(prep.bible_path(Project(self.config)).exists())

    def test_missing_chapter_or_volume_blocks_bible(self):
        self.cli("build-bible", status=1)
        self.analyze_all()
        self.cli("build-bible", status=1)

    def test_approval_locks_cast_and_generator_receives_no_future_chapter(self):
        approved = self.approve()
        result = self.cli("generate", "--chapter", "arrival", "--dry-run")
        prompt = next((self.root / result["artifacts"]["prompts"]).glob("*.txt")).read_text()
        self.assertIn("APPROVED BIBLE", prompt)
        self.assertNotIn("Quiet arrival", prompt)
        self.assertIn('"emotion":"calm"', prompt)
        self.assertNotIn("Later loss", prompt)
        self.assertNotIn("The keeper grieved.", prompt)
        self.assertNotIn("voices", read_json(self.config))
        self.assertEqual(Project(self.config).voices["keeper"]["id"], "approved-keeper")
        imported = self.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
        plan = read_json(self.root / imported["artifacts"]["plan"])
        self.assertEqual(plan["bible_sha256"], approved["metrics"]["bible_sha256"])
        self.cli("validate", "--chapter", "arrival")

    def test_future_voice_profile_is_kept_in_outline_not_global_writer_brief(self):
        config = read_json(self.config)
        config["voices"].pop("keeper")
        config["aliases"] = {}
        write_json(self.config, config)
        self.analyze_all()
        project = Project(self.config)
        for key in ("arrival", "loss"):
            path = prep.analysis_path(project, "chapter", key)
            doc = read_json(path)
            if key == "arrival":
                doc["characters"] = []
            else:
                doc["characters"][0]["voice_profile"] = "FUTURE_PROFILE_ONLY"
            write_json(path, doc)
        self.volumes()
        draft = self.cli("build-bible")
        draft = reviewed(self, draft)
        self.assertIn("FUTURE_PROFILE_ONLY", (self.root / draft["artifacts"]["outline"]).read_text())
        casting_path = self.root / draft["artifacts"]["casting"]
        casting = read_json(casting_path)
        casting["reviewer"] = "fixture"
        casting["voices"]["keeper"]["id"] = "fixture"
        write_json(casting_path, casting)
        self.cli("approve-bible", "--input", draft["artifacts"]["casting"])
        result = self.cli("generate", "--chapter", "arrival", "--dry-run")
        prompt = next((self.root / result["artifacts"]["prompts"]).glob("*.txt")).read_text()
        self.assertIn("keeper", prompt)
        self.assertNotIn("FUTURE_PROFILE_ONLY", prompt)

    def test_missing_voice_review_or_matching_hash_prevents_approval(self):
        result = reviewed(self, self.draft())
        path = self.root / result["artifacts"]["casting"]
        casting = read_json(path)
        self.cli("approve-bible", "--input", path.relative_to(self.root).as_posix(), status=1)
        casting["reviewer"] = "editor"
        casting["voices"]["keeper"]["id"] = None
        write_json(path, casting)
        self.assertIn("human selection", self.cli("approve-bible", "--input", path.relative_to(self.root).as_posix(), status=1)["errors"][0])
        casting["voices"]["keeper"]["id"] = "selected"
        casting["bible_sha256"] = "0" * 64
        write_json(path, casting)
        self.assertIn("current bible SHA", self.cli("approve-bible", "--input", path.relative_to(self.root).as_posix(), status=1)["errors"][0])

    def test_changed_later_chapter_or_settings_invalidates_approved_bible(self):
        self.approve()
        data = read_json(self.config)
        changed = copy.deepcopy(data)
        changed["rules"].append("Unreviewed rule")
        write_json(self.config, changed)
        self.assertIn("project settings", self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)["errors"][0])
        write_json(self.config, data)
        (self.root / "sources/loss.txt").write_text("Changed later events.\n")
        self.assertIn("source text changed", self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)["errors"][0])

    def test_changed_analysis_invalidates_volume_and_bible(self):
        self.approve()
        path = prep.analysis_path(Project(self.config), "chapter", "arrival")
        doc = read_json(path)
        doc["summary"] = "A revised interpretation"
        write_json(path, doc)
        self.assertIn("inputs changed", self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)["errors"][0])

    def test_volume_synthesis_uses_chapter_inputs_and_preserves_evidence(self):
        self.analyze_all()
        with patch("model_client.call_with_retries", return_value=json.dumps(self.body())) as model:
            result = self.cli("summarize-volume", "--volume", "v1")
        self.assertIn("chronologically ordered", model.call_args.args[0])
        document = read_json(self.root / result["artifacts"]["analysis"])
        self.assertEqual(len(document["inputs"]), 1)
        self.assertEqual(document["scope"], "volume")

    def test_volume_hierarchy_batches_and_rejects_quotes_from_unseen_groups(self):
        config = read_json(self.config)
        config["chapters"][1]["volume_id"] = "v1"
        write_json(self.config, config)
        self.analyze_all()
        (self.root / "sources/bell.txt").write_text("A bell rang.\n")
        config["chapters"].append({"id": "bell", "title": "Bell", "volume_id": "v1", "source": "sources/bell.txt"})
        write_json(self.config, config)
        project = Project(self.config)
        bell = self.body()
        bell.update(summary="A bell", characters=[], threads=[])
        bell["beats"] = [{"id": "b01", "event": "Bell", "emotion": "surprise", "tension": 2,
                          "evidence": [{"chapter_id": "bell", "start_line": 1, "end_line": 1, "quote": "A bell rang."}]}]
        incoming = self.root / "incoming-bell.json"
        write_json(incoming, prep.wrap(project, "chapter", "bell", [project.chapter("bell")], bell))
        self.cli("analyze", "--chapter", "bell", "--input", incoming.name)
        with patch("model_client.call_with_retries", side_effect=[json.dumps(self.body()), json.dumps(bell), json.dumps(self.body())]) as model:
            result = self.cli("summarize-volume", "--volume", "v1", "--batch-size", "2")
        self.assertEqual(model.call_count, 3)
        document = read_json(self.root / result["artifacts"]["analysis"])
        self.assertEqual(len(document["sources"]), 3)
        # The second group only saw Bell; a genuine quote from Arrival is
        # still invalid evidence for that intermediate summary.
        with patch("model_client.call_with_retries", side_effect=[json.dumps(self.body()), json.dumps(self.body())]):
            result = self.cli("summarize-volume", "--volume", "v1", "--batch-size", "2", "--force", status=1)
        self.assertIn("invalid evidence", result["errors"][0])

    def test_unresolved_questions_and_pronunciation_require_decisions(self):
        self.analyze_all()
        project = Project(self.config)
        path = prep.analysis_path(project, "chapter", "arrival")
        chapter = read_json(path)
        chapter["uncertainties"] = ["Does keeper refer to a name or a role?"]
        chapter["pronunciations"] = [{"term": "harbor", "note": "Confirm accent for production",
                                      "evidence": chapter["beats"][0]["evidence"]}]
        write_json(path, chapter)
        self.volumes()
        result = reviewed(self, self.cli("build-bible"))
        path = self.root / result["artifacts"]["casting"]
        casting = read_json(path)
        self.assertEqual(len(casting["resolutions"]), 2)
        casting["reviewer"] = "editor"
        expected = casting["resolutions"]
        casting["resolutions"] = []
        write_json(path, casting)
        result = self.cli("approve-bible", "--input", path.relative_to(self.root).as_posix(), status=1)
        self.assertIn("unresolved bible questions", result["errors"][0])
        casting["resolutions"] = [{**item, "decision": "Reviewed and confirmed for this production"} for item in expected]
        write_json(path, casting)
        self.cli("approve-bible", "--input", path.relative_to(self.root).as_posix())

    def test_editing_approved_bible_requires_new_approval(self):
        result = self.approve()
        path = self.root / result["artifacts"]["bible"]
        bible = read_json(path)
        bible["resolutions"].append({"issue": "voice", "decision": "Unreviewed profile"})
        write_json(path, bible)
        self.assertIn("current SHA", self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)["errors"][0])

    def test_index_preserves_utf8_titles_volume_order_and_source_text(self):
        source_dir = self.root / "novel"
        for volume in ("卷2", "卷10"):
            folder = source_dir / volume
            folder.mkdir(parents=True)
            for chapter in ("2-见面", "10-离别"):
                (folder / f"{chapter}.txt").write_text(f"原文 {volume}/{chapter}")
        self.cli("index-sources", "--source-dir", "novel", status=1)
        result = self.cli("index-sources", "--source-dir", "novel", "--force")
        self.assertEqual(result["metrics"]["volumes"], 2)
        chapters = read_json(self.config)["chapters"]
        self.assertEqual([c["volume_title"] for c in chapters], ["卷2", "卷2", "卷10", "卷10"])
        self.assertEqual([c["title"] for c in chapters[:2]], ["2-见面", "10-离别"])
        self.assertEqual((source_dir / "卷2/2-见面.txt").read_text(), "原文 卷2/2-见面")


if __name__ == "__main__":
    unittest.main()
