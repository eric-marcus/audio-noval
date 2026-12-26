"""Director archives preserve chronology and can be sampled one role at a time."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from director_profiles import build_profiles, sample_profiles, validate_profiles
from pipeline_contract import read_json


class DirectorProfilesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = SimpleNamespace(
            id="book", root=self.root, output=self.root / "artifacts", aliases={},
            data={"chapters": [{"id": "z"}, {"id": "a"}]},
        )
        self.inputs = [{"path": "a.json", "sha256": "1" * 64}]

        def evidence(chapter, line):
            return {"chapter_id": chapter, "start_line": line, "end_line": line, "quote": "a"}

        def character(chapter, line, state, voice="warm", name="keeper"):
            return {"name": name, "as_of_line": line, "traits": ["patient"], "voice_profile": voice,
                    "state_before": "waiting", "state_after": state, "knowledge": [state],
                    "relationships": ["friend"], "evidence": [evidence(chapter, line)]}

        last = character("z", 1, "chapter end")
        del last["as_of_line"]
        first = character("z", 3, "ready")
        first["evidence"].append(evidence("z", 2))
        self.chapters = {
            "z": {"characters": [last, character("z", 7, "upset", "shaky"), first,
                                 character("z", 4, "curious"), character("z", 4, "waiting", name="guest")],
                  "threads": [{"name": "return", "status": "developing", "note": "grows",
                               "evidence": [evidence("z", 4)]},
                              {"name": "return", "status": "planted", "note": "starts",
                               "evidence": [evidence("z", 5), evidence("z", 2)]}]},
            "a": {"characters": [character("a", 1, "settled")],
                  "threads": [{"name": "return", "status": "resolved", "note": "ends",
                               "evidence": [evidence("a", 1)]}]},
        }
        self.ref = build_profiles(self.project, self.chapters, self.inputs)
        self.index = read_json(self.root / self.ref["path"])

    def test_chronology_state_evidence_and_performance_contrast(self):
        validate_profiles(self.project, self.ref, self.inputs, full=True)
        arc = read_json(self.root / self.index["characters"]["keeper"]["path"])
        self.assertEqual(arc["baseline"], "warm")
        self.assertEqual([s["as_of_line"] for s in arc["stages"]], [3, 4, 7, None, 1])
        self.assertEqual([s["voice_change"] for s in arc["stages"]], [False, False, True, True, False])
        self.assertEqual([e["start_line"] for e in arc["stages"][0]["evidence"]], [2, 3])
        thread = read_json(self.root / self.index["threads"]["return"]["path"])
        self.assertEqual([s["status"] for s in thread["history"]], ["planted", "developing", "resolved"])
        card = sample_profiles(self.project, self.ref, ["keeper"])["keeper"]
        self.assertEqual([s["after"] for s in card["stages"]], ["ready", "upset", "settled"])
        self.assertEqual(card["stages"][1]["knowledge"], ["upset"])
        self.assertEqual(card["stages"][1]["relationships"], ["friend"])
        self.assertEqual(card["stages"][0]["evidence"]["start_line"], 2)

    def test_shard_checks_are_lazy_except_at_approval(self):
        (self.root / self.index["characters"]["guest"]["path"]).write_text("{}")
        validate_profiles(self.project, self.ref, self.inputs)
        self.assertIn("keeper", sample_profiles(self.project, self.ref, ["keeper"]))
        with self.assertRaisesRegex(ValueError, "changed"):
            validate_profiles(self.project, self.ref, self.inputs, full=True)
        with self.assertRaisesRegex(ValueError, "changed"):
            sample_profiles(self.project, self.ref, ["guest"])

    def test_inputs_and_index_are_bound(self):
        self.assertEqual(build_profiles(self.project, self.chapters, self.inputs), self.ref)
        with self.assertRaisesRegex(ValueError, "stale"):
            validate_profiles(self.project, self.ref, [])
        (self.root / self.ref["path"]).write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            validate_profiles(self.project, self.ref, self.inputs)

    def test_approved_aliases_merge_at_sampling_in_source_order(self):
        self.project.aliases = {"guest": "keeper"}
        card = sample_profiles(self.project, self.ref, ["keeper"], limit=10)["keeper"]
        self.assertEqual([stage["as_of_line"] for stage in card["stages"]], [3, 4, 4, 7, None, 1])
        self.assertEqual(len(sample_profiles(self.project, self.ref, ["keeper"], 1)["keeper"]["stages"]), 1)
