"""Unit tests for `tools/file_tools/write_file.py`."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.file_tools.write_file import write_file


class WriteFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_create(self):
        result = write_file("a.txt", "hello", self.workspace)
        self.assertIn("ok: wrote 5 bytes", result)
        self.assertEqual((self.workspace / "a.txt").read_text(), "hello")

    def test_create_overwrites(self):
        (self.workspace / "a.txt").write_text("old content", encoding="utf-8")
        write_file("a.txt", "new", self.workspace)
        self.assertEqual((self.workspace / "a.txt").read_text(), "new")

    def test_append(self):
        write_file("a.txt", "first\n", self.workspace)
        result = write_file("a.txt", "second\n", self.workspace, mode="append")
        self.assertIn("mode=append", result)
        self.assertEqual((self.workspace / "a.txt").read_text(), "first\nsecond\n")

    def test_creates_parent_directories(self):
        write_file("sub/dir/a.txt", "x", self.workspace)
        self.assertTrue((self.workspace / "sub" / "dir" / "a.txt").is_file())

    def test_invalid_mode(self):
        result = write_file("a.txt", "x", self.workspace, mode="nope")
        self.assertIn("error: mode", result)

    def test_path_escape_rejected(self):
        result = write_file("../evil.txt", "x", self.workspace)
        self.assertIn("error: path escapes the workspace", result)

    def test_max_write_size_default(self):
        from tools.file_tools.write_file import DEFAULT_MAX_WRITE_SIZE
        result = write_file("a.txt", "x" * DEFAULT_MAX_WRITE_SIZE, self.workspace)
        self.assertIn("ok:", result)

    def test_max_write_size_rejects_oversized_content(self):
        result = write_file("a.txt", "x" * 101, self.workspace, max_write_size=100)
        self.assertIn("exceeds max_write_size (100 bytes)", result)
        self.assertFalse((self.workspace / "a.txt").is_file())

    def test_max_write_size_invalid_value(self):
        result = write_file("a.txt", "x", self.workspace, max_write_size=0)
        self.assertIn("error: max_write_size must be at least 1", result)


if __name__ == "__main__":
    unittest.main()
