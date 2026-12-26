"""Workspace book directories, path normalization and missing-source errors."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import audiobook
from pipeline_contract import Project, local_path, read_json, validate_schema, write_json


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def cli(self, argv):
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = audiobook.main(argv)
        result = json.loads(stream.getvalue())
        validate_schema(result, "result")
        return code, result

    def init_book(self, book_id, title="Book"):
        code, result = self.cli(["init-book", "--id", book_id, "--title", title, "--root", str(self.root)])
        self.assertEqual(code, 0, result)
        return result

    def test_init_book_creates_workspace_directory_and_init_stays_compatible(self):
        result = self.init_book("book-a", "Book A")
        config = Path(result["artifacts"]["project"])
        self.assertEqual(config.parent, self.root / "books" / "book-a")
        self.assertTrue(config.is_file())
        project = Project(config)
        self.assertEqual(project.id, "book-a")
        self.assertEqual(project.output, self.root / "books" / "book-a" / "artifacts")
        self.assertTrue((self.root / "books" / "book-a" / "sources" / "chapter-001.txt").is_file())
        # The standalone init entry point keeps working at an arbitrary directory.
        code, result = self.cli(["init", str(self.root / "standalone"), "--id", "sb", "--title", "SB"])
        self.assertEqual(code, 0, result)
        self.assertTrue((self.root / "standalone" / "project.json").is_file())

    def test_two_books_keep_sources_plans_and_receipts_independent(self):
        for book_id in ("book-a", "book-b"):
            self.init_book(book_id)
        a = Project(self.root / "books" / "book-a" / "project.json")
        b = Project(self.root / "books" / "book-b" / "project.json")
        self.assertNotEqual(a.output, b.output)
        # Distinct sources never cross book boundaries.
        (self.root / "books/book-a/sources/chapter-001.txt").write_text("Book A source.\n")
        (self.root / "books/book-b/sources/chapter-001.txt").write_text("Book B source.\n")
        self.assertEqual(a.source(a.chapter("chapter-001"))[1], "Book A source.\n")
        self.assertEqual(b.source(b.chapter("chapter-001"))[1], "Book B source.\n")
        self.assertNotEqual(a.source(a.chapter("chapter-001"))[1], b.source(b.chapter("chapter-001"))[1])
        # Plans resolve under each book's own artifacts directory.
        self.assertEqual(a.plan_path(a.chapter("chapter-001")).parent,
                         self.root / "books" / "book-a" / "artifacts" / "chapter-001")
        self.assertEqual(b.plan_path(b.chapter("chapter-001")).parent,
                         self.root / "books" / "book-b" / "artifacts" / "chapter-001")
        # Command receipts are persisted in each book's own results directory.
        self.cli(["inspect", "--project", str(a.path)])
        self.cli(["inspect", "--project", str(b.path)])
        # A random init-book-<uuid> filename may contain either substring.
        for book in (a, b):
            receipts = list((book.output / "results").glob("*.json"))
            self.assertEqual({read_json(path)["operation"] for path in receipts}, {"init-book", "inspect"})
            for path in receipts:
                record = read_json(path)
                self.assertEqual(record["project_id"], book.id)
                self.assertEqual((book.root / record["artifacts"]["result"]).resolve(), path)
                if record["operation"] == "init-book":
                    self.assertEqual(Path(record["artifacts"]["project"]), book.path)

    def test_missing_source_reports_clear_error(self):
        result = self.init_book("book-a")
        config = Path(result["artifacts"]["project"])
        (self.root / "books/book-a/sources/chapter-001.txt").unlink()
        data = read_json(config)
        data["preproduction"]["required"] = False
        write_json(config, data)
        code, result = self.cli(["generate", "--project", str(config), "--chapter", "chapter-001", "--dry-run"])
        self.assertEqual(code, 1, result)
        self.assertTrue(any("missing source file" in e for e in result["errors"]))
        self.assertIn("chapter-001", result["errors"][0])

    def test_local_path_resolves_symlinked_root_before_comparison(self):
        real = self.root / "real"
        real.mkdir()
        link = self.root / "link"
        link.symlink_to(real, target_is_directory=True)
        resolved = local_path(link, "sources/x.txt")
        self.assertEqual(resolved, real.resolve() / "sources/x.txt")
        self.assertTrue(resolved.is_relative_to(real.resolve()))


if __name__ == "__main__":
    unittest.main()
