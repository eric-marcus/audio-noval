"""Director-only synthesis from source-ordered, bounded chapter analyses."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import director_outline as outline
from context_builder import compact
from pipeline_contract import read_json


def chapter(key, tension=1, emotion="calm"):
    evidence = [{"chapter_id": key, "start_line": 1, "end_line": 1, "quote": "q"}]
    return {
        "beats": [{"id": "first", "event": "meeting", "emotion": emotion,
                   "tension": tension, "evidence": evidence}],
        "characters": [{"name": "speaker", "traits": [], "knowledge": [], "relationships": [],
                        "state_before": "quiet", "state_after": "worried", "voice_profile": "low",
                        "evidence": evidence}],
        "threads": [{"name": "journey", "status": "developing", "note": "leaving", "evidence": evidence}],
    }


class DirectorOutlineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.project = SimpleNamespace(root=root, output=root / "artifacts", id="fixture",
                                       data={"language": "en", "chapters": [{"id": "one"}]})
        self.profiles = {"path": "director/profiles.json", "sha256": "1" * 64}

    def test_multi_anchor_sequence_and_equal_peaks_use_same_order(self):
        doc = chapter("one")
        ref = doc["beats"][0]["evidence"][0]
        late = {**ref, "start_line": 5, "end_line": 5}
        doc["beats"].insert(0, dict(doc["beats"][0], id="last", event="ending", evidence=[late]))
        doc["beats"][1]["evidence"] = [dict(late, start_line=3, end_line=3), ref]
        doc["characters"].append(dict(doc["characters"][0], as_of_line=5,
                                      state_after="early", evidence=[late]))
        result = outline.assemble(self.project, {"one": doc}, [], self.profiles)
        arc = result["narration"]
        self.assertEqual(arc["opening"]["at"], ["one", 1, 3])
        self.assertEqual(arc["peak"], result["movement"][0]["turn"])
        self.assertEqual(arc["ending"]["event"], "ending")
        self.assertEqual(result["characters"][0]["to"][1], "worried")
        self.assertIn("level", arc["direction"])

    def test_stages_follow_shifts_and_thread_payoff(self):
        docs = {str(i): chapter(str(i)) for i in range(15)}
        docs["4"]["threads"][0]["status"] = "resolved"
        docs["12"] = chapter("12", 5, "shock")
        ref = {"path": "interpretation.json", "sha256": "2" * 64}
        self.project.data["language"] = "zh-CN"
        result = outline.assemble(self.project, docs, [], self.profiles, ref)
        self.assertEqual(result["interpretation"], ref)
        self.assertEqual([part["from"] for part in result["movement"]], ["0", "4", "12", "13"])
        self.assertIn("shock", result["narration"]["direction"])
        self.assertIn("开场", result["narration"]["direction"])

    def test_full_chapter_coverage_under_pressure(self):
        docs = {}
        for i in range(40):
            key = f"ch{i}"
            doc = chapter(key, 1 if i % 2 else 5, "情" * 60)
            doc["beats"][0]["event"] = "事" * 150
            doc["characters"] = [dict(doc["characters"][0], name=f"角色{n}", state_before="前" * 100,
                                      state_after="后" * 100, voice_profile="音" * 100) for n in range(30)]
            doc["threads"] = [dict(doc["threads"][0], name=f"伏笔{n}", note="线" * 120) for n in range(30)]
            docs[key] = doc
        result = outline.assemble(self.project, docs, [], self.profiles)
        self.assertLessEqual(len(compact(result)), outline.LIMIT)
        self.assertEqual(result["omitted"]["movement"], 0)
        for key in ("characters", "threads"):
            self.assertGreater(len(result[key]), 0)
            self.assertGreater(result["omitted"][key], 0)
        covered = []
        for part in result["movement"]:
            covered.extend(range(int(part["from"][2:]), int(part["through"][2:]) + 1))
        self.assertEqual(covered, list(range(40)))

    def test_validate_profile_version_and_legacy(self):
        ref = outline.synthesize(self.project, {"one": chapter("one")}, [])
        outline.validate_outline(self.project, ref, [])
        doc = read_json(self.project.root / ref["path"])
        (self.project.root / doc["profiles"]["path"]).write_text("{}")
        with self.assertRaisesRegex(ValueError, "profile"):
            outline.validate_outline(self.project, ref, [])
        del doc["profiles"]
        doc["schema_version"] = "1.0"
        del doc["movement"][0]["entry"], doc["movement"][0]["exit"]
        legacy_ref = outline.publish_outline(self.project, doc)
        outline.validate_outline(self.project, legacy_ref, [])

    def test_missing_tail_is_rejected_even_with_new_file_hash(self):
        self.project.data["chapters"].append({"id": "two"})
        ref = outline.synthesize(self.project, {"one": chapter("one"), "two": chapter("two", 5)}, [])
        doc = read_json(self.project.root / ref["path"])
        doc["movement"].pop()
        incomplete = outline.publish_outline(self.project, doc)
        with self.assertRaisesRegex(ValueError, "missing ending"):
            outline.validate_outline(self.project, incomplete, [])
