"""Role-local reads and tamper checks for approved voice-lock shards."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_preproduction as fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from context_builder import ContextBuilder
from pipeline_contract import Project, read_json, sha256, write_json
from preproduction import approved_bible, signature
from voice_catalog import VoiceCatalog, create_catalog


class VoiceCatalogTests(unittest.TestCase):
    def setUp(self):
        self.book = fixture.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.config = self.book.root, self.book.config

    def test_approval_externalizes_all_cast_and_local_validation_loads_only_used_roles(self):
        self.book.approve()
        project = Project(self.config)
        self.assertIsInstance(project.voices, VoiceCatalog)
        self.assertFalse(project.voices.loaded)
        self.assertIn("keeper", project.voices)
        self.assertEqual(len(project.voices), 2)
        self.assertFalse(project.voices.loaded)
        with patch("preproduction.load_chapter", side_effect=AssertionError("global analysis parse")):
            bible, _ = approved_bible(project)
        self.assertEqual(bible["schema_version"], "1.2")
        self.assertEqual(bible["casting"], {})
        self.assertFalse(project.voices.loaded)
        self.book.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
        plan = read_json(project.plan_path(project.chapter("arrival")))
        project.validate_plan(plan, project.chapter("arrival"))
        self.assertEqual(set(project.voices.loaded), {"narrator", "keeper"})
        self.assertEqual(self.book.cli("voice-check", "--chapter", "arrival")["metrics"]["checked"], 2)

    def test_two_hundred_offstage_voice_shards_are_not_opened_by_context_or_validation(self):
        project = Project(self.config)
        voices = {**project.voices, **{f"offstage-{i}": {"id": f"v{i}", "description": "OFFSTAGE " * 500}
                                     for i in range(200)}}
        data = copy.deepcopy(project.data)
        data.pop("voices")
        data.pop("aliases", None)
        data["preproduction"] = {"required": False}
        data["voice_catalog"] = create_catalog(project, voices, project.aliases)
        write_json(self.config, data)
        project = Project(self.config)
        for name, ref in project.voices.index["voices"].items():
            if name.startswith("offstage"):
                (self.root / ref["path"]).unlink()
        prompt, _ = ContextBuilder(project).prepare(project.chapter("arrival"), 1, 2)
        self.assertNotIn("OFFSTAGE", prompt)
        self.assertEqual(set(project.voices.loaded), {"narrator", "keeper"})
        self.book.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
        self.book.cli("voice-check", "--chapter", "arrival")

    def test_selected_voice_tampering_is_detected_even_after_cached_read(self):
        self.book.approve()
        project = Project(self.config)
        self.assertEqual(project.voices["keeper"]["id"], "approved-keeper")
        path = self.root / project.voices.index["voices"]["keeper"]["path"]
        voice = read_json(path)
        voice["id"] = "unreviewed"
        write_json(path, voice)
        with self.assertRaisesRegex(ValueError, "voice lock differs"):
            project.voices["keeper"]
        result = self.book.cli("generate", "--chapter", "arrival", "--dry-run", status=1)
        self.assertIn("voice lock differs", result["errors"][0])

    def test_index_tampering_is_detected_at_project_open(self):
        self.book.approve()
        data = read_json(self.config)
        path = self.root / data["voice_catalog"]["path"]
        index = read_json(path)
        index["aliases"]["stranger"] = "keeper"
        write_json(path, index)
        with self.assertRaisesRegex(ValueError, "index differs"):
            Project(self.config)

    def test_manual_compatibility_project_can_be_indexed_without_changing_plan(self):
        data = read_json(self.config)
        data["preproduction"] = {"required": False}
        write_json(self.config, data)
        imported = self.book.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
        plan_path = self.root / imported["artifacts"]["plan"]
        original = plan_path.read_bytes()
        self.book.cli("index-voices")
        self.assertIsInstance(Project(self.config).voices, VoiceCatalog)
        self.book.cli("validate", "--chapter", "arrival")
        self.book.cli("index-voices")
        self.assertEqual(plan_path.read_bytes(), original)
        self.assertTrue(list((self.root / "artifacts/preproduction/project-history").glob("*.json")))

    def test_legacy_approved_inline_bible_remains_usable(self):
        self.book.approve()
        project = Project(self.config)
        data = project.data
        voices = dict(project.voices)
        aliases = dict(project.aliases)
        data.pop("voice_catalog")
        data.update(voices=voices, aliases=aliases)
        write_json(self.config, data)
        project = Project(self.config)
        path = self.root / data["preproduction"]["bible"]
        bible = read_json(path)
        bible.pop("voice_catalog")
        bible.update(schema_version="1.1", casting=voices, production_sha256=signature(project))
        write_json(path, bible)
        data["preproduction"]["bible_sha256"] = sha256(path.read_bytes())
        write_json(self.config, data)
        self.book.cli("generate", "--chapter", "arrival", "--dry-run")
        self.book.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json")
