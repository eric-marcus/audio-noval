"""Scene direction and historical performance retrieval, with offline synthesis fixtures."""
import copy
import json
import shutil
import unittest
from unittest.mock import patch

import test_preproduction as fixture
import test_render_revision as audio_fixture
from context_builder import ContextBuilder
from fish_audiobook import load_config, plan_runs, run_key
from pipeline_contract import Project, read_json, sha256, validate_schema, write_json
from plan_rework import apply
from scene_direction import MAX_FOCUS_RUNS, focus_runs


def performance(**overrides):
    return {"beat": "turn", "opening_emotion": "warmth", "closing_emotion": "guarded acceptance",
            "tension_start": 1, "tension_end": 3, "pivot_segment": 2,
            "roles": [{"speaker": "Keeper", "subtext": "Invite the traveler in without making a promise",
                       "continuity": "Keep a measured cadence and clear consonants"}], **overrides}


def memories(packet):
    return [item for item in packet["support"] if item["kind"] == "performance_memory"]


class SceneDirectionTests(unittest.TestCase):
    def setUp(self):
        from test_pipeline import offline_routes
        offline_routes(self)
        self.book = fixture.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.config = self.book.root, self.book.config

    def project(self, **changes):
        data = read_json(self.config)
        data.update(changes)
        write_json(self.config, data)
        return Project(self.config)

    def test_generate_requests_scene_direction_with_legacy_cues_and_preserves_lock(self):
        project = self.project(preproduction={"required": False})
        body = read_json(self.root / "input-plan.json")
        body["scenes"][0]["performance"] = performance()
        with patch("model_client.call_with_retries", return_value=json.dumps(body)) as model:
            result = self.book.cli("generate", "--chapter", "arrival")
        self.assertIn("pivot_segment?", model.call_args.args[0])
        self.assertIn("speaker,text,direction?", model.call_args.args[0])
        plan = read_json(self.root / result["artifacts"]["plan"])
        scene = plan["scenes"][0]
        self.assertEqual(scene["performance"]["roles"][0]["speaker"], "keeper")
        self.assertEqual(scene["segments"][1]["text"], body["scenes"][0]["segments"][1]["text"])
        self.assertEqual(plan["voices"]["keeper"]["id"], project.voices["keeper"]["id"])
        self.assertIn("Pivot segment 2", (self.root / result["artifacts"]["review"]).read_text())
        self.assertIn("[Warm and unhurried]", plan_runs(plan, True)[1]["compiled"])

    def test_structured_cue_compiles_locally_and_arc_metadata_does_not_change_run_cache_key(self):
        write_json(self.root / "s3.json", {"compile": {"profile": "s3-pro-free"}})
        self.project(preproduction={"required": False}, render={"provider": "fish", "model": "s3-pro-free", "config": "s3.json"})
        body = read_json(self.root / "input-plan.json")
        scene = body["scenes"][0]
        scene["performance"] = performance()
        scene["segments"][1].pop("direction")
        scene["segments"][1]["delivery"] = {"action": "admit", "focus": "home", "effect": "soft"}
        with patch("model_client.call_with_retries", return_value=json.dumps(body)) as model:
            blocked = self.book.cli("generate", "--chapter", "arrival", status=1)
        self.assertIn("unverified generated S3 delivery", blocked["errors"][0])
        self.assertIn("speaker,text,delivery?", model.call_args.args[0])
        self.assertNotIn("admit", model.call_args.args[0])
        write_json(self.root / "manual.json", body)
        result = self.book.cli("import-plan", "--chapter", "arrival", "--input", "manual.json")
        plan = read_json(self.root / result["artifacts"]["plan"])
        cfg = load_config(self.root / "s3.json")[0]
        rows = plan_runs(plan, cfg["compile"])
        self.assertEqual(rows[1]["compiled"], "[low, reluctant admission] Welcome <soft>home</soft>,")
        self.assertEqual(rows[0]["compiled"], "The harbor was quiet.")
        revised = copy.deepcopy(plan)
        revised["scenes"][0]["performance"]["closing_emotion"] = "resolved"
        self.assertNotEqual(plan, revised)
        get_keys = lambda value: [run_key("s3-pro-free", row["compiled"], value["voices"][row["speaker"]]["id"],
                                          cfg["request"], "en", "s3-pro-free")
                                  for row in plan_runs(value, cfg["compile"])]
        self.assertEqual(get_keys(plan), get_keys(revised))
        validate_schema({"base_plan_sha256": "a" * 64, "allowed": ["sc01#2"],
                         "edits": [{"at": "sc01#2", "anchor": "Welcome", "changes": {"delivery": {"action": "reveal"}}}]},
                        "plan-patch")

    def test_import_rejects_invalid_pivot_and_role_notes(self):
        self.project(preproduction={"required": False})
        body = read_json(self.root / "input-plan.json")
        values = [(performance(pivot_segment=99), "pivot"),
                  (performance(roles=[{"speaker": "unseen", "subtext": "Listen"}]), "roles"),
                  (performance(opening_emotion="  "), "plain text")]
        for data, message in values:
            with self.subTest(data=data):
                body["scenes"][0]["performance"] = data
                write_json(self.root / "input-plan.json", body)
                result = self.book.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json", status=1)
                self.assertIn(message, result["errors"][0])

    def test_speaker_patch_prunes_only_orphaned_role(self):
        project = self.project(preproduction={"required": False})
        data = read_json(self.config)
        data["voices"]["traveler"] = {"id": "approved-traveler"}
        project = self.project(**data)
        body = read_json(self.root / "input-plan.json")
        body["scenes"][0]["performance"] = performance(roles=[
            {"speaker": "Keeper", "subtext": "Greet"}, {"speaker": "narrator", "subtext": "Observe"}])
        write_json(self.root / "input-plan.json", body)
        result = self.book.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
        path = self.root / result["artifacts"]["plan"]
        base = read_json(path)
        digest = sha256(path.read_bytes())
        document = {"base_plan_sha256": digest, "allowed": ["sc01#2"],
                    "edits": [{"at": "sc01#2", "anchor": "Welcome", "changes": {"speaker": "traveler"}}]}
        updated, impact = apply(project, project.chapter("arrival"), base, digest, document)
        self.assertEqual(updated["scenes"][0]["performance"]["roles"], [{"speaker": "narrator", "subtext": "Observe"}])
        self.assertEqual(base["scenes"][0]["performance"]["roles"][0]["speaker"], "keeper")
        self.assertEqual(impact["changed_runs"], ["sc01#2"])

    def test_latest_past_profile_is_retrieved_across_inactive_chapter_without_future_data(self):
        data = read_json(self.config)
        data["chapters"].insert(1, {"id": "interlude", "title": "Interlude", "source": "sources/interlude.txt"})
        (self.root / "sources/interlude.txt").write_text("The keeper grieved.\n")
        write_json(self.config, data)
        self.book.analyze_all()
        path = self.root / "artifacts/preproduction/chapters/interlude.json"
        interlude = read_json(path)
        interlude["characters"] = []
        write_json(path, interlude)
        path = self.root / "artifacts/preproduction/chapters/loss.json"
        later = read_json(path)
        later["characters"][0].update(as_of_line=2, voice_profile="FUTURE_VOICE_MARKER")
        write_json(path, later)
        self.book.volumes()
        draft = self.book.cli("build-bible")
        casting_path = self.root / draft["artifacts"]["casting"]
        casting = read_json(casting_path)
        casting["reviewer"] = "offline sample reviewer"
        write_json(casting_path, casting)
        self.book.cli("approve-bible", "--input", casting_path.relative_to(self.root).as_posix())
        project = Project(self.config)
        prompt, packet = ContextBuilder(project).prepare(project.chapter("loss"), 1, 1)
        self.assertNotIn("FUTURE_VOICE_MARKER", prompt)
        self.assertEqual(len(memories(packet)), 1)
        memory = memories(packet)[0]
        self.assertEqual((memory["speaker"], memory["chapter_id"], memory["basis"]), ("keeper", "arrival", "source_analysis"))
        self.assertEqual(memory["evidence"]["sha256"], sha256((self.root / memory["evidence"]["path"]).read_bytes()))
        self.assertEqual(memory["carry"], "Warm low register; deliberate pace")
        disabled = self.project(context_budget={"max_support_chars": 0})
        _, packet = ContextBuilder(disabled).prepare(disabled.chapter("loss"), 1, 1)
        self.assertEqual(memories(packet), [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required for offline acceptance fixture")
    def test_accepted_previous_audio_memory_follows_source_and_rejects_changed_assets(self):
        rendered_book = audio_fixture.RenderRevisionTests()
        rendered_book.setUp()
        self.addCleanup(rendered_book.doCleanups)
        plan = read_json(rendered_book.path)
        arc = performance()
        arc["roles"][0]["speaker"] = "keeper"
        plan["scenes"][0]["performance"] = arc
        write_json(rendered_book.path, plan)
        rendered, calls = rendered_book.render()
        self.assertGreater(calls, 0)
        approved, _path = rendered_book.promote(rendered)
        config = read_json(rendered_book.config)
        config["chapters"].append({"id": "later", "title": "Later", "source": "sources/later.txt"})
        (rendered_book.root / "sources/later.txt").write_text("The keeper spoke.\n")
        write_json(rendered_book.config, config)
        project = Project(rendered_book.config)
        current_chapter = project.chapter("later")
        prompt, packet = ContextBuilder(project).prepare(current_chapter, 1, 1)
        self.assertEqual(memories(packet)[0]["basis"], "accepted_audio")
        self.assertIn(arc["roles"][0]["continuity"], prompt)
        _, packet = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 1)
        self.assertEqual(memories(packet), [])
        (rendered_book.root / approved["artifacts"]["audio"]).write_bytes(b"changed")
        prompt, packet = ContextBuilder(project).prepare(current_chapter, 1, 1)
        self.assertNotIn(arc["roles"][0]["continuity"], prompt)
        self.assertEqual(packet["omitted"]["stale_performance_memory"], 1)


class SceneFocusTests(unittest.TestCase):
    def test_selective_priorities_and_pivot_mapping(self):
        scenes, rows = [], []
        beats = ["calm", "rise", "turn", "climax", "release"]
        for number, beat in enumerate(beats, 1):
            key = f"sc{number:02d}"
            arc = performance(beat=beat)
            if beat in ("calm", "release"):
                arc.update(tension_end=1, closing_emotion="warmth" if beat == "calm" else "relief")
            segments = [{"speaker": "narrator", "text": "A."}, {"speaker": "keeper", "text": "B."},
                        {"speaker": "keeper", "text": "C."}]
            scenes.append({"id": key, "performance": arc, "segments": segments})
            rows.extend([{"id": f"{key}#1", "status": "ok", "segments": [1]},
                         {"id": f"{key}#2-3", "status": "ok", "segments": [2, 3]}])
        rows[-1]["status"] = "failed"
        targets = focus_runs({"scenes": scenes}, {"scenes": rows})
        self.assertEqual(targets, [{"run_id": "sc04#2-3", "reason": "climax"}, {"run_id": "sc03#2-3", "reason": "turn"},
                                   {"run_id": "sc02#2-3", "reason": "rising_tension"},
                                   {"run_id": "sc05#1", "reason": "emotional_shift"}])

    def test_clamps_dense_chapter_and_skips_plain_legacy_runs(self):
        scenes = [{"id": f"sc{index:02d}", "segments": [{"speaker": "keeper", "text": "Here."}]}
                  for index in range(1, 10)]
        rows = [{"id": f"{scene['id']}#1", "segments": [1]} for scene in scenes]
        self.assertEqual(focus_runs({"scenes": scenes}, {"runs": rows}), [])
        for scene in scenes:
            scene["segments"][0]["delivery"] = {"action": "resolve", "intensity": "strong"}
        targets = focus_runs({"scenes": scenes}, {"runs": rows})
        self.assertEqual(len(targets), MAX_FOCUS_RUNS)
        self.assertEqual(targets[-1], {"run_id": f"sc{MAX_FOCUS_RUNS:02d}#1", "reason": "expressive_delivery"})


if __name__ == "__main__":
    unittest.main()
