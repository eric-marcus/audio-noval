"""Book-independent ingestion, optional ranges and bounded technical tests."""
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
import test_preproduction as fixtures
from pipeline_contract import Project, read_json, validate_schema, write_json
from director_fixture import reviewed


class SourceWorkflowTests(unittest.TestCase):
    def setUp(self):
        from test_pipeline import offline_routes
        offline_routes(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "book"
        shutil.copytree(ROOT / "examples/minimal", self.root, ignore=shutil.ignore_patterns("artifacts"))
        self.config = self.root / "project.json"
        data = read_json(self.config)
        data["preproduction"] = {"required": True}
        write_json(self.config, data)

    def cli(self, command, *options, status=0):
        output = io.StringIO()
        with redirect_stdout(output):
            code = audiobook.main([command, "--project", str(self.config), *options])
        result = json.loads(output.getvalue())
        self.assertEqual(code, status, result)
        validate_schema(result, "result")
        return result

    def source(self, raw=None):
        raw = raw or '\ufeff書名\r\n介紹\r\n第1章 起點\r\n原句。\r\n第一卷（完）\r\n第2章 番外\r\n尾聲。'.encode()
        (self.root / "full.txt").write_bytes(raw)
        return raw

    def casting(self):
        doc = {"method": "mcp-recommended", "note": "Public library recommendation for an offline test",
               "voices": {"narrator": {"id": "narrator-example"}, "keeper": {"id": "keeper-example"}}, "aliases": {"Keeper": "keeper"}}
        write_json(self.root / "casting.json", doc)
        return doc

    def test_numbered_notes_extras_and_line_overrides(self):
        import hashlib
        raw = self.source(('第91章 早\n甲\n第92章 上架感言\n信\n第93章\n乙\n（第三卷完）\n'
                           '第94章 远山番外\n丙\n更新通知\n信\n第95章 番外\n丁').encode())
        options = ('--input','full.txt','--source-overrides','map.json')
        write_json(self.root/'map.json', {'sha256':'stale','lines':{'10':'author_note'}})
        self.cli('split-source', *options, '--apply', status=1)
        mapping = {'sha256':hashlib.sha256(raw).hexdigest(),'lines':{'10':'author_note'}}
        write_json(self.root/'map.json', dict(mapping, expected_counts={'extra':1}))
        self.cli('split-source', *options, '--apply', status=1)
        write_json(self.root/'map.json', dict(mapping, expected_counts={'extra':2, 'author_note':2}))
        result = self.cli('split-source', *options, '--apply')
        directory = self.root/'sources/chapters'
        segments = read_json(directory/'source-map.json')['segments']
        self.assertEqual([r['kind'] for r in segments],
                         ['chapter','author_note','chapter','closure','extra','author_note','extra'])
        self.assertEqual(b''.join((directory/r['path']).read_bytes() for r in segments), raw)
        self.assertEqual(result['metrics']['number_gaps'], [])
        self.assertTrue(segments[2]['missing_title'])
        self.assertEqual(segments[2]['production_index'], 2)
        self.assertEqual([r['number'] for r in segments if 'chapter_id' in r], ['91','93','94','95'])

    def test_split_preview_is_nonmutating_and_apply_reconstructs_exact_bytes(self):
        raw = self.source()
        previous = self.config.read_bytes()
        result = self.cli("split-source", "--input", "full.txt")
        self.assertEqual((result["status"], result["metrics"]["chapters"], result["metrics"]["volumes"]), ("dry_run", 2, 0))
        self.assertEqual(previous, self.config.read_bytes())
        self.assertFalse((self.root / "sources/chapters").exists())
        result = self.cli("split-source", "--input", "full.txt", "--apply")
        mapping = read_json(self.root / result["artifacts"]["source_map"])
        chunks = [(self.root / "sources/chapters" / c["path"]).read_bytes() for c in mapping["segments"]]
        self.assertEqual(b"".join(chunks), raw)
        chapters = Project(self.config).data["chapters"]
        self.assertTrue(all("volume_id" not in c for c in chapters))
        self.assertNotIn("第一卷（完）", (self.root / chapters[0]["source"]).read_text())
        self.assertEqual((self.root / "full.txt").read_bytes(), raw)
        self.cli("split-source", "--input", "full.txt", "--apply", status=1)

    def test_bom_at_first_heading_and_no_final_newline_roundtrip(self):
        raw = self.source('\ufeff第1章 開始\r\n甲\r\n第2章 結束\r\n乙'.encode())
        self.cli("split-source", "--input", "full.txt", "--apply")
        chapters = Project(self.config).data["chapters"]
        self.assertEqual(b"".join((self.root / c["source"]).read_bytes() for c in chapters), raw)

    def test_ambiguous_contents_and_number_gaps_fail_before_catalog_mutation(self):
        self.source('第1章 A\n第2章 B\n第1章 A\n原文\n'.encode())
        previous = self.config.read_bytes()
        self.assertIn("duplicate", self.cli("split-source", "--input", "full.txt", "--apply", status=1)["errors"][0])
        self.source('第1章 A\n原文\n第3章 C\n原文\n'.encode())
        self.assertTrue(self.cli("split-source", "--input", "full.txt")["metrics"]["number_gaps"])
        self.cli("split-source", "--input", "full.txt", "--apply", status=1)
        self.assertEqual(previous, self.config.read_bytes())
        self.cli("split-source", "--input", "full.txt", "--apply", "--allow-number-gaps")

    def test_volume_reset_preserves_heading_bytes_and_checks_local_sequence(self):
        raw = self.source("﻿前言\r\n第一卷 初见\r\n序\r\n第一章 登船\r\n甲\r\n第二章 风\r\n乙\r\n第二卷：重逢\r\n第１章 归来\r\n尾".encode())
        preview = self.cli("split-source", "--input", "full.txt")["metrics"]
        self.assertEqual(preview["volumes"], 2)
        self.assertEqual(preview["volume_preview"][0]["chapter_numbers"], ["一", "二"])
        self.assertFalse((self.root / "sources/chapters").exists())
        result = self.cli("split-source", "--input", "full.txt", "--apply")
        path = self.root / result["artifacts"]["source_map"]
        self.assertEqual(b"".join((path.parent / s["path"]).read_bytes() for s in read_json(path)["segments"]), raw)
        chapters = Project(self.config).data["chapters"]
        self.assertEqual(chapters[-1]["volume_title"], "第二卷：重逢")
        self.assertEqual(len({c["id"] for c in chapters}), 3)
        for item in ("第一卷\n第一章\n第1章", "第一卷\n第二卷\n第一章", "第一卷\n第一章\n第一卷\n第一章"):
            self.source(item.encode())
            self.cli("split-source", "--input", "full.txt", status=1)

    def test_flat_index_does_not_invent_volumes(self):
        result = self.cli("index-sources", "--source-dir", "sources", "--force")
        self.assertEqual(result["metrics"]["volumes"], 0)
        self.assertTrue(all("volume_id" not in c for c in Project(self.config).data["chapters"]))

    def test_test_import_is_scoped_marked_and_cannot_become_production_approval(self):
        self.source()
        self.cli("split-source", "--input", "full.txt", "--apply")
        self.casting()
        self.cli("set-workflow", "--mode", "test", "--from-chapter", "chapter-0001", "--to-chapter", "chapter-0001", "--input", "casting.json")
        write_json(self.root / "chapter-plan.json", {"title": "起點", "summary": "原句", "language": "en",
                   "scenes": [{"id": "sc01", "segments": [{"speaker": "narrator", "text": "原句。"}]}]})
        imported = self.cli("import-plan", "--chapter", "chapter-0001", "--input", "chapter-plan.json")
        plan = read_json(self.root / imported["artifacts"]["plan"])
        self.assertEqual(plan["workflow"]["mode"], "test")
        self.assertNotIn("bible_sha256", plan)
        self.cli("validate", "--chapter", "chapter-0001")
        self.assertEqual(self.cli("render", "--chapter", "chapter-0001", "--dry-run")["metrics"]["model"], "s3-pro-free")
        with patch("model_client.call_with_retries") as model:
            self.cli("generate", "--chapter", "chapter-0002", "--dry-run", status=1)
        model.assert_not_called()
        self.cli("build-bible", status=1)
        self.cli("deliver", "--chapter", "chapter-0001", "--run-dir", "none", "--input", "none", status=1)
        self.cli("set-workflow", "--mode", "production")
        self.assertIn("test plan", self.cli("validate", "--chapter", "chapter-0001", status=1)["errors"][0])
        self.assertIn("Final Bible required", self.cli("generate", "--chapter", "chapter-0001", "--dry-run", status=1)["errors"][0])

    def test_test_rejects_paid_model_and_changed_casting_before_any_call(self):
        self.casting()
        self.cli("set-workflow", "--mode", "test", "--from-chapter", "arrival", "--to-chapter", "arrival", "--input", "casting.json")
        data = read_json(self.config)
        data["render"]["model"] = "s3-pro"
        write_json(self.config, data)
        self.assertIn("only permits", self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)["errors"][0])
        data["render"]["model"] = "s3-pro-free"
        write_json(self.config, data)
        casting = read_json(self.root / "casting.json")
        casting["note"] = "Changed recommendation"
        write_json(self.root / "casting.json", casting)
        self.assertIn("provenance changed", self.cli("import-plan", "--chapter", "arrival", "--input", "input-plan.json", status=1)["errors"][0])

    def test_test_mode_uses_local_evidence_without_whole_book_bible(self):
        self.casting()
        self.cli("set-workflow", "--mode", "test", "--from-chapter", "arrival", "--to-chapter", "arrival", "--input", "casting.json")
        project = Project(self.config)
        body = fixtures.PreproductionTests.body(self)
        incoming = prep.wrap(project, "chapter", "arrival", [project.chapter("arrival")], body)
        write_json(self.root / "analysis.json", incoming)
        self.cli("analyze", "--chapter", "arrival", "--input", "analysis.json")
        result = self.cli("generate", "--chapter", "arrival", "--dry-run")
        prompt = next((self.root / result["artifacts"]["prompts"]).glob("*.txt")).read_text()
        self.assertIn("TECHNICAL TEST", prompt)
        self.assertIn('"emotion":"calm"', prompt)
        self.assertNotIn("APPROVED BIBLE", prompt)


class RangeWorkflowTests(unittest.TestCase):
    setUp = fixtures.PreproductionTests.setUp
    cli = fixtures.PreproductionTests.cli
    body = fixtures.PreproductionTests.body
    analyze_all = fixtures.PreproductionTests.analyze_all

    def unvolumed(self):
        data = read_json(self.config)
        for chapter in data["chapters"]:
            chapter.pop("volume_id", None)
            chapter.pop("volume_title", None)
        write_json(self.config, data)

    def approve_draft(self, result):
        result = reviewed(self, result)
        path = self.root / result["artifacts"]["casting"]
        casting = read_json(path)
        casting["reviewer"] = "test-editor"
        casting["voices"]["keeper"]["id"] = "approved-keeper"
        write_json(path, casting)
        self.cli("approve-bible", "--input", path.relative_to(self.root).as_posix())
        self.cli("generate", "--chapter", "arrival", "--dry-run")

    def test_unvolumed_production_bible_works_without_fake_book_volume(self):
        self.unvolumed()
        self.analyze_all()
        result = self.cli("build-bible")
        bible = read_json(self.root / result["artifacts"]["bible"])
        self.assertEqual(bible["volumes"], {})
        self.approve_draft(result)

    def test_range_is_distinct_from_volume_and_hashes_survive_approval(self):
        self.unvolumed()
        self.analyze_all()
        with patch("model_client.call_with_retries", return_value=json.dumps(self.body())):
            result = self.cli("summarize-range", "--range-id", "opening", "--from-chapter", "arrival", "--to-chapter", "loss")
        document = read_json(self.root / result["artifacts"]["analysis"])
        self.assertEqual(document["scope"], "range")
        self.assertEqual(len(document["sources"]), 2)
        result = self.cli("build-bible")
        bible = read_json(self.root / result["artifacts"]["bible"])
        self.assertEqual(bible["volumes"], {})
        self.assertEqual(list(bible["ranges"]), ["opening"])
        self.approve_draft(result)
        project = Project(self.config)
        self.assertEqual(list(prep.ranges(project)), ["opening"])
        path = prep.analysis_path(project, "range", "opening")
        document["summary"] = "Changed range"
        write_json(path, document)
        self.assertIn("inputs changed", self.cli("generate", "--chapter", "arrival", "--dry-run", status=1)["errors"][0])

    def test_invalid_range_does_not_call_model(self):
        with patch("model_client.call_with_retries") as model:
            self.cli("summarize-range", "--range-id", "../bad", "--from-chapter", "arrival", "--to-chapter", "loss", status=1)
            self.cli("summarize-range", "--range-id", "opening", "--from-chapter", "loss", "--to-chapter", "arrival", status=1)
        model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
