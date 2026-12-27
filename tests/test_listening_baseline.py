"""Production listening guidance and immutable, cheap-to-reuse review evidence."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


class ListeningBaselineTests(unittest.TestCase):
    def baseline(self):
        self.assertIsNotNone(importlib.util.find_spec("listening_baseline"),
                             "listening evidence must be available to production")
        import listening_baseline
        return listening_baseline

    def test_report_reconstructs_original_and_relistened_evidence(self):
        data = self.baseline().report()
        r1, r2, r3 = data["rounds"]
        self.assertEqual(r1["votes"], {"controlled": 61, "plain": 3, "tie": 30, "uncertain": 2})
        self.assertEqual(r1["source_kind"], "documented_aggregate")
        self.assertEqual(r2["votes"], {"edited": 8})
        self.assertEqual(r2["unresolved_ratings"], 2)
        self.assertEqual(r2["source_kind"], "documented_aggregate")
        self.assertEqual(r3["source_kind"], "verified_archive")
        self.assertEqual(r3["recordings"], 48)
        self.assertEqual(r3["votes"], 48)
        self.assertEqual(r3["relisten_pairs"], 6)
        self.assertEqual(r3["initial_conflicts"], 17)
        self.assertEqual(r3["remaining_conflicts"], 8)
        self.assertEqual(r3["remaining_comparisons"], 12)
        self.assertEqual(r3["initial_candidates"], 1)
        self.assertEqual({(r["line"], r["edge"], r["version"]) for r in r3["candidates"]},
                         {(0, "AB", "B"), (5, "AB", "B"), (2, "CD", "D"),
                          (4, "AC", "C"), (4, "BD", "D")})
        self.assertEqual(r3["scores"]["AB"]["votes"], {"A": 3, "B": 8, "tie": 1, "uncertain": 0})
        self.assertNotIn("AD", r3["scores"])
        self.assertTrue(data["advisory_only"])

    def test_report_rejects_tampered_archive(self):
        module = self.baseline()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(__file__).resolve().parents[1] / "examples" / "listening" / "round3"
            copy = Path(tmp) / "round3"
            shutil.copytree(src, copy)
            ballot = copy / "review-imported.json"
            doc = json.loads(ballot.read_text())
            doc["pairs"][0]["preferred"] = "tie"
            ballot.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash|SHA"):
                module.report(archive=copy)

    def test_writer_guidance_conditions_control_and_particle_advice(self):
        module = self.baseline()
        plain = module.writer_guidance({}, particles=False)
        self.assertIn("plain", plain)
        self.assertIn("bad news", plain)
        self.assertIn("comfort", plain)
        self.assertIn("keep dialogue verbatim", plain)
        for control in ("fast", "urgent", "warn", "soft", "嘛"):
            self.assertNotIn(control, plain)
        scoped = module.writer_guidance({"narrator": {"effect": ["fast"], "action": []},
                                         "character": {"effect": [], "action": ["urgent"]}},
                                        particles=True)
        self.assertIn("speaker", scoped)
        self.assertIn("fast", scoped)
        self.assertIn("urgent", scoped)
        self.assertNotIn("warn", scoped)
        self.assertNotIn("soft", scoped)
        self.assertIn("嘛", scoped)
        self.assertIn("rare", scoped)
        self.assertIn("stack", scoped)
        self.assertLessEqual(len(scoped), 1000)

    def test_guidance_does_not_expose_examples_or_enable_unverified_tags(self):
        module = self.baseline()
        allowed = {"x": {"effect": ["soft", "fast", "slow"], "action": ["warn", "urgent", "recover"]}}
        guidance = module.writer_guidance(allowed, particles=True)
        self.assertIn("warn", guidance)
        self.assertIn("fast", guidance)
        self.assertIn("urgent", guidance)
        self.assertNotIn("slow", guidance)
        self.assertNotIn("recover", guidance)
        self.assertIn("not a universal", guidance)
        self.assertLessEqual(len(guidance), 1000)
        for method in (module.director_guidance, module.review_guidance):
            result = method()
            for item in ("[fast]", "[warn]", "快上车", "别碰"):
                self.assertNotIn(item, result)
            self.assertLessEqual(len(result), 600)


if __name__ == "__main__":
    unittest.main()
