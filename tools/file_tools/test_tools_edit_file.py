"""Unit tests for `tools/file_tools/edit_file.py`."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.file_tools.edit_file import edit_file


class EditFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        (self.workspace / "f.txt").write_text(
            "alpha\nbeta\ngamma\n", encoding="utf-8"
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_single_hunk(self):
        result = edit_file("f.txt", [{"find": "beta", "replace": "BETA"}], self.workspace)
        self.assertIn("ok: applied 1 edit", result)
        self.assertEqual(
            (self.workspace / "f.txt").read_text(), "alpha\nBETA\ngamma\n"
        )

    def test_multiple_hunks_in_order(self):
        result = edit_file(
            "f.txt",
            [
                {"find": "alpha", "replace": "one"},
                {"find": "gamma", "replace": "three"},
            ],
            self.workspace,
        )
        self.assertIn("applied 2 edit", result)
        self.assertEqual(
            (self.workspace / "f.txt").read_text(), "one\nbeta\nthree\n"
        )

    def test_find_not_found_is_atomic(self):
        result = edit_file(
            "f.txt",
            [{"find": "alpha", "replace": "x"}, {"find": "missing", "replace": "y"}],
            self.workspace,
        )
        self.assertIn("error: edit 1 find text not found", result)
        self.assertEqual((self.workspace / "f.txt").read_text(), "alpha\nbeta\ngamma\n")

    def test_ambiguous_find_is_atomic(self):
        (self.workspace / "f.txt").write_text("dup\ndup\n", encoding="utf-8")
        result = edit_file("f.txt", [{"find": "dup", "replace": "x"}], self.workspace)
        self.assertIn("matches 2 times", result)
        self.assertEqual((self.workspace / "f.txt").read_text(), "dup\ndup\n")

    def test_missing_file(self):
        result = edit_file("nope.txt", [{"find": "a", "replace": "b"}], self.workspace)
        self.assertIn("error: no such file", result)

    def test_path_escape_rejected(self):
        result = edit_file("../evil.txt", [{"find": "a", "replace": "b"}],
                           self.workspace)
        self.assertIn("error: path escapes the workspace", result)

    def test_empty_edits(self):
        result = edit_file("f.txt", [], self.workspace)
        self.assertIn("error", result)

    def test_max_hunks_rejects_too_many_edits(self):
        edits = [
            {"find": "alpha", "replace": "one"},
            {"find": "gamma", "replace": "three"},
        ]
        result = edit_file("f.txt", edits, self.workspace, max_hunks=1)
        self.assertIn("2 hunks exceeds max_hunks (1)", result)
        self.assertEqual((self.workspace / "f.txt").read_text(), "alpha\nbeta\ngamma\n")

    def test_max_hunks_invalid_value(self):
        result = edit_file(
            "f.txt", [{"find": "a", "replace": "b"}], self.workspace, max_hunks=0
        )
        self.assertIn("error: max_hunks must be at least 1", result)


if __name__ == "__main__":
    unittest.main()
